"""Motor determinístico para Farmácia Popular (41 itens), RENAME/CEAF e Falta no SUS."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import urllib.parse
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    LegalCitation,
    StatutoryDeadline,
)
from saude_br.core.money import format_brl, quantize_brl
from saude_br.core.params import (
    PcdtChecklistEntry,
    PcdtMeta,
    load_farmacia_popular_elenco,
    load_params,
    load_pcdt_lme_checklists,
)
from saude_br.sus.conitec import match_conitec_para_rename
from saude_br.sus.models import (
    AcessoRenameFaltaSusInput,
    AcessoRenameFaltaSusResult,
    BuscarFarmaciasPfpbInput,
    BuscarFarmaciasPfpbResult,
    ConitecPcdtItem,
    ConsultarChecklistPcdtInput,
    ConsultarChecklistPcdtResult,
    FarmaciaCredenciadaItem,
    FarmaciaPopularInput,
    FarmaciaPopularResult,
    PcdtChecklistItemResult,
    SusStatus,
)

_URL_PFPB = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular"
_URL_PFPB_LEG = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao"
_URL_DIGNIDADE = (
    "https://www.gov.br/saude/pt-br/campanhas-da-saude/2024/programa-dignidade-menstrual"
)
_URL_MEU_SUS = "https://meususdigital.saude.gov.br/"
_URL_RENAME = "https://www.gov.br/saude/pt-br/composicao/sectics/daf/rename"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)
_URL_STF_T1234 = (
    "https://portal.stf.jus.br/jurisprudenciaRepercussao/"
    "verAndamentoProcesso.asp?classeProcesso=RE&incidente=6335939&numeroProcesso=1366243&numeroTema=1234"
)
_URL_LEI_8080 = "https://www.planalto.gov.br/ccivil_03/leis/l8080.htm"


def avaliar_farmacia_popular(
    inp: FarmaciaPopularInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> FarmaciaPopularResult:
    """Avalia gratuidade (41 itens), fraldas, Dignidade Menstrual, validade e procuração."""
    params = load_params(competencia, reference_date=reference_date)
    fp = params.farmacia_popular
    sm = params.salario_minimo.valor
    ref_date = reference_date or params.meta.effective_from

    criterios: list[str] = []
    pendencias: list[str] = []
    prazos: list[StatutoryDeadline] = []

    if inp.cpf_regular:
        criterios.append("CPF regular perante a Receita Federal.")
    else:
        pendencias.append("CPF regular é obrigatório para retirada no Farmácia Popular.")

    tipo = inp.tipo_solicitacao
    if tipo == "fralda_geriatrica":
        chave_ind = "incontinencia_fraldas"
    elif tipo == "dignidade_menstrual":
        chave_ind = "dignidade_menstrual"
    elif tipo == "diabetes_dcv_dapagliflozina":
        chave_ind = "diabetes_dcv"
    elif tipo == "anticoncepcional":
        chave_ind = "anticoncepcao"
    else:
        chave_ind = inp.indicacao_clinica

    elenco = load_farmacia_popular_elenco()
    itens_rel = [
        f"{item.principio_ativo} ({item.apresentacao})"
        for item in elenco.itens
        if item.indicacao == chave_ind
    ]

    fora_criterio = False
    validade_dias = fp.validade_receita_geral_dias
    doc_valido = False
    quantidade_orient = (
        f"Conforme prescrição médica (retirada a cada {fp.intervalo_dispensacao_medicamento_dias} "
        "dias no limite do programa)."
    )

    if tipo == "dignidade_menstrual":
        validade_dias = fp.validade_autorizacao_dignidade_dias
        doc_valido = (
            inp.possui_autorizacao_meu_sus and inp.dias_desde_emissao_autorizacao <= validade_dias
        )
        quantidade_orient = (
            f"Até {fp.dignidade_absorventes_por_ciclo_duplo} absorventes gratuitos por ciclo duplo "
            f"({fp.dignidade_intervalo_renovacao_dias} dias)."
        )
        limite_geral = fp.dignidade_renda_per_capita_geral
        limite_est = quantize_brl(sm * fp.dignidade_renda_per_capita_estudante_fracao_sm)
        membros = Decimal(inp.numero_membros_familia)
        if not inp.pessoa_que_menstrua:
            fora_criterio = True
            pendencias.append("Programa atende exclusivamente pessoas que menstruam.")
        if inp.idade < fp.dignidade_idade_min or inp.idade > fp.dignidade_idade_max:
            fora_criterio = True
            pendencias.append(
                f"Idade fora da faixa de {fp.dignidade_idade_min} a {fp.dignidade_idade_max} anos."
            )
        if inp.situacao_rua:
            criterios.append("Situação de rua informada: dispensa limite de renda.")
        elif inp.renda_familiar_total <= limite_geral * membros:
            criterios.append(f"Renda per capita compatível (<= {format_brl(limite_geral)}).")
            if not inp.cadunico_ativo:
                pendencias.append("CadÚnico ativo obrigatório para emitir autorização.")
        elif inp.estudante_rede_publica and inp.renda_familiar_total <= limite_est * membros:
            criterios.append(f"Estudante da rede pública (<= 1/2 SM = {format_brl(limite_est)}).")
            if not inp.cadunico_ativo:
                pendencias.append("CadÚnico ativo obrigatório para estudante da rede pública.")
        else:
            fora_criterio = True
            pendencias.append(
                f"Renda per capita acima de {format_brl(limite_geral)} (geral) "
                f"e {format_brl(limite_est)} (estudante rede pública)."
            )
        if not inp.possui_autorizacao_meu_sus:
            pendencias.append("Emitir autorização no Meu SUS Digital ou em UBS.")
        elif inp.dias_desde_emissao_autorizacao > validade_dias:
            pendencias.append(
                f"Autorização com {inp.dias_desde_emissao_autorizacao} dias excedeu "
                f"a validade de {validade_dias} dias."
            )
        else:
            criterios.append("Autorização do Programa Dignidade Menstrual dentro da validade.")
        prazos.append(
            StatutoryDeadline(
                descricao="Validade da autorização Dignidade Menstrual",
                prazo_quantidade=validade_dias,
                unidade="dias_corridos",
                data_limite=(
                    ref_date + timedelta(days=validade_dias - inp.dias_desde_emissao_autorizacao)
                    if inp.possui_autorizacao_meu_sus
                    else None
                ),
                base_legal="Decreto nº 11.432/2023 e Portaria Interministerial nº 729/2023",
            )
        )
    else:
        if tipo == "anticoncepcional":
            validade_dias = fp.validade_receita_anticoncepcional_dias
        elif tipo == "fralda_geriatrica":
            validade_dias = fp.validade_receita_fralda_dias
            quantidade_orient = (
                f"Até {fp.fralda_max_unidades_dia} fraldas/dia "
                f"(retirada máxima de {fp.fralda_max_unidades_por_retirada} a cada "
                f"{fp.fralda_intervalo_retirada_dias} dias)."
            )
            if inp.idade >= fp.fralda_idade_minima:
                criterios.append(f"Idade >= {fp.fralda_idade_minima} anos atendida.")
            elif inp.pcd_com_laudo:
                criterios.append("PcD com laudo/prescrição informada.")
            else:
                fora_criterio = True
                pendencias.append(
                    f"Fralda geriátrica exige idade >= {fp.fralda_idade_minima} anos "
                    "ou PcD com laudo."
                )
        elif tipo == "diabetes_dcv_dapagliflozina":
            criterios.append(
                "Dapagliflozina 10 mg gratuita para diabetes tipo 2 com doença cardiovascular."
            )
        elif inp.indicacao_clinica == "outra_fora_elenco":
            fora_criterio = True
            pendencias.append("Indicação fora dos 41 itens gratuitos do Farmácia Popular.")
        else:
            criterios.append(
                f"Indicação '{inp.indicacao_clinica}' integra o elenco de "
                f"{fp.total_itens_gratuitos} itens gratuitos."
            )

        doc_valido = (
            inp.possui_receita_valida
            and inp.origem_receita != "sem_receita"
            and inp.dias_desde_emissao_receita <= validade_dias
        )
        if not inp.possui_receita_valida or inp.origem_receita == "sem_receita":
            pendencias.append("Receita médica/odontológica válida (SUS ou particular) obrigatória.")
        elif inp.dias_desde_emissao_receita > validade_dias:
            pendencias.append(
                f"Receita emitida há {inp.dias_desde_emissao_receita} dias excedeu "
                f"a validade de {validade_dias} dias."
            )
        else:
            criterios.append(
                f"Receita dentro da validade ({inp.dias_desde_emissao_receita}/"
                f"{validade_dias} dias)."
            )

        if inp.retirada_por_terceiro:
            if inp.possui_procuracao_ou_responsavel_legal:
                criterios.append("Procuração ou comprovação de responsabilidade legal informada.")
            else:
                pendencias.append(
                    "Retirada por terceiro exige procuração pública ou particular "
                    "(com firma reconhecida/assinatura eletrônica) ou vínculo legal."
                )

        prazos.append(
            StatutoryDeadline(
                descricao="Validade da receita no Farmácia Popular",
                prazo_quantidade=validade_dias,
                unidade="dias_corridos",
                data_limite=(
                    ref_date + timedelta(days=validade_dias - inp.dias_desde_emissao_receita)
                    if inp.possui_receita_valida and inp.origem_receita != "sem_receita"
                    else None
                ),
                base_legal=fp.legal_basis,
            )
        )

    status: SusStatus
    if fora_criterio:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        gratuidade = 0
        resumo = "Solicitação fora do elenco gratuito ou critérios objetivos do programa."
    elif pendencias:
        status = "requer_documentacao"
        elegivel = False
        gratuidade = 100
        resumo = "Item 100% gratuito no programa, mas há pendência documental antes da retirada."
    else:
        status = "direito_configurado"
        elegivel = True
        gratuidade = 100
        resumo = (
            f"Retirada gratuita configurada (100% gratuito — {fp.total_itens_gratuitos} itens "
            "no Farmácia Popular)."
        )

    passos = [
        ActionStep(
            ordem=1,
            canal="Farmácia credenciada (Aqui Tem Farmácia Popular)",
            acao=(
                "Apresentar documento oficial com foto, CPF e "
                + (
                    "autorização do Meu SUS Digital."
                    if tipo == "dignidade_menstrual"
                    else f"receita válida (até {validade_dias} dias)."
                )
            ),
            documentos_sugeridos=["Documento com foto e CPF", "Receita/Autorização vigente"],
            url_oficial=_URL_PFPB,
        ),
        ActionStep(
            ordem=2,
            canal="Ouvidoria SUS — Disque 136",
            acao="Em caso de recusa indevida ou falta de item, registrar protocolo no 136.",
            documentos_sugeridos=["Receita original", "Comprovante do atendimento"],
            url_oficial=_URL_MEU_SUS if tipo == "dignidade_menstrual" else _URL_PFPB_LEG,
        ),
    ]
    citacoes = [
        LegalCitation(
            norma="Portarias GM/MS nº 6.613/2025 e nº 12.091/2026",
            dispositivo="Anexo LXXVII-A da PRC GM/MS nº 5/2017 — 41 itens gratuitos",
            url_oficial=_URL_PFPB_LEG,
            resumo=f"Gratuidade integral e validade de receita de {validade_dias} dias.",
        ),
    ]
    if tipo == "dignidade_menstrual":
        citacoes.append(
            LegalCitation(
                norma="Lei nº 14.214/2021 e Decreto nº 11.432/2023",
                dispositivo="Programa Dignidade Menstrual",
                url_oficial=_URL_DIGNIDADE,
                resumo="Absorventes higiênicos gratuitos via Farmácia Popular.",
            )
        )

    return FarmaciaPopularResult(
        status=status,
        elegivel=elegivel,
        gratuidade_percentual=gratuidade,
        total_itens_gratuitos_programa=fp.total_itens_gratuitos,
        validade_documento_dias=validade_dias,
        documento_dentro_validade=doc_valido,
        quantidade_orientativa=quantidade_orient,
        itens_relacionados=itens_rel,
        resumo=resumo,
        criterios_atendidos=criterios,
        pendencias=pendencias,
        prazos_legais=prazos,
        passos_praticos=passos,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


def avaliar_acesso_rename_e_falta_sus(
    inp: AcessoRenameFaltaSusInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
    conitec_payload: Mapping[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> AcessoRenameFaltaSusResult:
    """Roteia retirada RENAME (CBAF/CESAF/CEAF/LME) e escalonamento em falta no SUS (STF)."""
    params = load_params(competencia, reference_date=reference_date)
    rn = params.rename
    fs = params.falta_sus
    sm = params.salario_minimo.valor

    teto_federal_anual = quantize_brl(sm * Decimal(fs.stf_t1234_competencia_federal_sm_anual))
    teto_juizado = quantize_brl(sm * Decimal(fs.juizado_fazenda_limite_sm))
    cabe_juizado = inp.custo_anual_estimado <= teto_juizado
    elegivel_defensoria = inp.renda_familiar_sm <= Decimal(fs.defensoria_renda_referencia_sm)

    docs = [
        "Documento oficial com foto e CPF (ou Cartão SUS)",
        "Prescrição médica/odontológica legível com princípio ativo (DCB)",
    ]
    pendencias: list[str] = []
    prazos: list[StatutoryDeadline] = []
    exige_lme = False
    lme_valido: bool | None = None
    comp_jud: str | None = None

    if not inp.consta_na_rename or inp.componente_suspeito == "nao_incorporado":
        componente = "nao_incorporado_conitec"
        nome_comp = "Medicamento não incorporado à RENAME / fora do PCDT"
        ente_fin = "Excepcional: STF Tema 1.234 (SV 60) ou Tema 500 (sem registro ANVISA)"
        local_ret = "Exige negativa administrativa escrita antes de eventual ação judicial"
        docs.extend(
            [
                "Relatório médico circunstanciado (ineficácia das alternativas RENAME)",
                "Negativa administrativa formal da Secretaria de Saúde",
            ]
        )
        prazos.append(
            StatutoryDeadline(
                descricao="Prazo máximo de análise na CONITEC (+90d prorrogação)",
                prazo_quantidade=rn.conitec_prazo_analise_dias,
                unidade="dias_corridos",
                base_legal="Lei nº 8.080/1990, art. 19-R",
            )
        )
        if not inp.possui_registro_anvisa:
            status: SusStatus = "fora_do_elenco_ou_criterio"
            comp_jud = "Justiça Federal (União — STF Tema 500)"
            pendencias.append(
                "Sem registro na ANVISA: fornecimento restrito aos critérios excepcionais "
                "do Tema 500."
            )
        else:
            status = "via_judicial_excepcional"
            comp_jud = (
                "Justiça Federal (União — >= 210 SM anuais, SV 60)"
                if inp.custo_anual_estimado >= teto_federal_anual
                else "Justiça Estadual (Estado/Município — < 210 SM anuais, SV 60)"
            )
            pendencias.append(
                "Medicamento fora da RENAME exige 6 requisitos cumulativos da SV 61 (STF Tema 6)."
            )
        resumo = f"Não incorporado à RENAME. Competência indicativa: {comp_jud}."
    elif inp.tratamento_oncologico or inp.componente_suspeito == "oncologia_cacon_unacon":
        componente = "oncologia_cacon_unacon"
        nome_comp = "Assistência Oncológica no SUS (CACON / UNACON)"
        ente_fin = "Ministério da Saúde (APAC) + gestores estadual/municipal"
        local_ret = "Hospital habilitado em Oncologia (CACON/UNACON)"
        prazos.extend(
            [
                StatutoryDeadline(
                    descricao="Exames diagnósticos oncológicos",
                    prazo_quantidade=fs.oncologia_prazo_diagnostico_dias,
                    unidade="dias_corridos",
                    base_legal="Lei nº 13.896/2019 (Lei dos 30 Dias)",
                ),
                StatutoryDeadline(
                    descricao="Início do primeiro tratamento após laudo",
                    prazo_quantidade=fs.oncologia_prazo_inicio_tratamento_dias,
                    unidade="dias_corridos",
                    base_legal="Lei nº 12.732/2012 (Lei dos 60 Dias)",
                ),
            ]
        )
        status = (
            "via_administrativa_ou_judicial"
            if inp.houve_falta_ou_negativa
            else "direito_configurado"
        )
        resumo = "Assistência oncológica via CACON/UNACON com prazos legais de 30d e 60d."
    elif inp.componente_suspeito == "ceaf_especializado" or inp.grupo_ceaf != "nao_informado":
        if inp.grupo_ceaf == "grupo_3":
            componente = "ceaf_3"
            nome_comp = "CEAF — Grupo 3 (Atenção Básica / REMUME)"
            ente_fin = "Tripartite (União, Estado e Município)"
            local_ret = "UBS ou Farmácia Básica Municipal"
        else:
            exige_lme = True
            componente = (
                f"ceaf_{inp.grupo_ceaf.removeprefix('grupo_')}"
                if inp.grupo_ceaf != "nao_informado"
                else "ceaf"
            )
            nome_comp = f"CEAF — Componente Especializado ({inp.grupo_ceaf})"
            ente_fin = "Ministério da Saúde (1A/1B) ou Estado/DF (2)"
            local_ret = "Farmácia de Alto Custo estadual (CEAF)"
            lme_valido = (
                inp.possui_lme_preenchido
                and inp.dias_desde_emissao_lme <= rn.lme_validade_protocolo_dias
            )
            docs.extend(["LME preenchido e assinado", "Exames exigidos no PCDT", "TCLE assinado"])
            prazos.extend(
                [
                    StatutoryDeadline(
                        descricao="Validade do LME para protocolar no CEAF",
                        prazo_quantidade=rn.lme_validade_protocolo_dias,
                        unidade="dias_corridos",
                        base_legal="PRC GM/MS nº 2/2017",
                    ),
                    StatutoryDeadline(
                        descricao="Vigência da autorização LME",
                        prazo_quantidade=rn.lme_vigencia_autorizacao_meses,
                        unidade="meses",
                        base_legal="Portaria GM/MS nº 13/2020",
                    ),
                ]
            )
            if not inp.possui_lme_preenchido:
                pendencias.append("LME preenchido é obrigatório para abertura no CEAF.")
            elif inp.dias_desde_emissao_lme > rn.lme_validade_protocolo_dias:
                pendencias.append("LME excedeu validade de 90 dias para protocolo.")
            if not inp.possui_exames_pcdt:
                pendencias.append("Anexar exames exigidos no PCDT.")
            if not inp.possui_tcle:
                pendencias.append("Anexar TCLE assinado quando previsto no PCDT.")
        status = (
            "via_administrativa_ou_judicial"
            if inp.houve_falta_ou_negativa
            else ("requer_documentacao" if pendencias else "direito_configurado")
        )
        resumo = f"Roteado para {nome_comp}."
    elif inp.componente_suspeito == "cesaf_estrategico":
        componente = "cesaf"
        nome_comp = "CESAF — Componente Estratégico"
        ente_fin = "Ministério da Saúde (compra centralizada)"
        local_ret = "Serviço de referência (CTA/SAE, vigilância ou UBS)"
        status = (
            "via_administrativa_ou_judicial"
            if inp.houve_falta_ou_negativa
            else "direito_configurado"
        )
        resumo = "Roteado para o Componente Estratégico (CESAF)."
    elif inp.componente_suspeito == "hospitalar":
        componente = "hospitalar_aih"
        nome_comp = "Assistência Farmacêutica Hospitalar"
        ente_fin = "Financiamento vinculado ao procedimento hospitalar SUS"
        local_ret = "Farmácia hospitalar interna durante atendimento/internação"
        status = (
            "via_administrativa_ou_judicial"
            if inp.houve_falta_ou_negativa
            else "direito_configurado"
        )
        resumo = "Fornecimento integral pelo hospital durante a internação/hospital-dia."
    else:
        componente = "cbaf"
        nome_comp = "CBAF — Componente Básico (Atenção Primária)"
        ente_fin = "Tripartite (União, Estados e Municípios)"
        local_ret = "UBS ou Farmácia Básica Municipal (conferir REMUME local)"
        status = (
            "via_administrativa_ou_judicial"
            if inp.houve_falta_ou_negativa
            else "direito_configurado"
        )
        resumo = f"Roteado para o Componente Básico ({rn.edicao_rename}): retirada na UBS."

    if not inp.possui_prescricao_dcb:
        pendencias.append("Prescrição com princípio ativo (DCB) é obrigatória no SUS.")
        if status == "direito_configurado":
            status = "requer_documentacao"

    if inp.houve_falta_ou_negativa:
        if not inp.possui_negativa_escrita:
            pendencias.append(
                "Solicitar comprovante escrito da falta ou negativa com data e carimbo."
            )
        prazos.append(
            StatutoryDeadline(
                descricao="Prazo de resposta da Ouvidoria SUS — Disque 136 (+30d)",
                prazo_quantidade=fs.ouvidoria_prazo_resposta_dias,
                unidade="dias_corridos",
                base_legal="Lei nº 13.460/2017, art. 16",
            )
        )
        resumo += (
            f" Diante da falta/negativa, registre protocolo no Disque {fs.ouvidoria_sus_telefone} "
            "e procure a Defensoria Pública (DPE/DPU)."
        )

    passos = [
        ActionStep(
            ordem=1,
            canal="Secretaria Municipal/Estadual de Saúde ou OuvSUS 136",
            acao=(
                "Confirmar disponibilidade/estoque e registrar protocolo formal da falta/negativa."
            ),
            documentos_sugeridos=docs,
            url_oficial=_URL_OUVSUS,
        ),
        ActionStep(
            ordem=2,
            canal="Defensoria Pública (DPE/DPU) ou Juizado Especial (até 60 SM)",
            acao=(
                "Em caso de demora ou negativa de item essencial, buscar tutela de urgência "
                "(gratuidade pela Defensoria conforme renda/vulnerabilidade)."
            ),
            documentos_sugeridos=["Protocolo de negativa", "Laudo/receita DCB atualizada"],
            url_oficial=_URL_STF_T1234,
        ),
    ]
    citacoes = [
        LegalCitation(
            norma="Lei nº 8.080/1990 e Portaria GM/MS nº 6.212/2024",
            dispositivo="RENAME 2024 e Assistência Farmacêutica no SUS",
            url_oficial=_URL_RENAME,
            resumo="Divisão entre CBAF, CESAF, CEAF e prazo de incorporação na CONITEC.",
        ),
        LegalCitation(
            norma="STF Súmulas Vinculantes nº 60 e nº 61 (Temas 1.234 e 6)",
            dispositivo="Competência Federal >= 210 SM anuais e requisitos para não incorporados",
            url_oficial=_URL_STF_T1234,
            resumo="Define competência jurisdicional e fluxo administrativo obrigatório.",
        ),
        LegalCitation(
            norma="Leis nº 12.732/2012 e nº 13.896/2019",
            dispositivo="Prazos oncológicos de 60 e 30 dias",
            url_oficial=_URL_LEI_8080,
            resumo="Garantia de diagnóstico em 30d e início do tratamento em 60d.",
        ),
    ]

    checklist_pcdt: PcdtChecklistItemResult | None = None
    checklist_titulo: str | None = None
    if inp.pcdt_slug:
        slug_norm = inp.pcdt_slug.strip().lower()
        catalog = load_pcdt_lme_checklists()
        entry = next((p for p in catalog.pcdts if p.slug == slug_norm), None)
        if entry is not None:
            checklist_titulo = entry.titulo
            checklist_pcdt = _build_pcdt_checklist_item(entry, catalog.meta, inp.tipo_solicitacao)
            for doc_item in (*entry.documentos_especificos, *entry.exames_previstos_protocolo):
                if doc_item not in docs:
                    docs.append(doc_item)
            citacoes.append(
                LegalCitation(
                    norma=entry.portaria_oficial,
                    dispositivo=f"PCDT — {entry.titulo}",
                    url_oficial=entry.url_oficial,
                    resumo="Requisitos estritamente administrativos/documentais do CEAF.",
                )
            )

    conitec_matches: list[ConitecPcdtItem] = []
    nota_conitec: str | None = None
    conitec_query: str | None = None
    conitec_extra_queries: list[str] = []
    if inp.medicamento_ou_tecnologia and inp.medicamento_ou_tecnologia.strip():
        conitec_query = inp.medicamento_ou_tecnologia.strip()
    elif checklist_titulo:
        conitec_query = checklist_titulo
        m_paren = re.fullmatch(r"^(.*?)\s*\(([^()]+)\)\s*$", checklist_titulo.strip())
        if m_paren:
            base_title = m_paren.group(1).strip()
            acronym = m_paren.group(2).strip()
            if len(base_title) >= 2:
                conitec_extra_queries.append(base_title)
            if len(acronym) >= 2:
                conitec_extra_queries.append(acronym)
    elif inp.pcdt_slug and inp.pcdt_slug.strip():
        conitec_query = inp.pcdt_slug.strip().replace("_", " ")

    if conitec_query and (conitec_payload is not None or sqlite_path is not None):
        conitec_matches, fonte_conitec = match_conitec_para_rename(
            conitec_query,
            extra_queries=conitec_extra_queries,
            conitec_payload=conitec_payload,
            sqlite_path=sqlite_path,
            limite=5,
        )
        if fonte_conitec:
            if conitec_matches:
                statuses_str = ", ".join(sorted({m.status_recomendacao for m in conitec_matches}))
                prioridade_txt = (
                    " O checklist detalhado de LME acima permanece como referência prioritária "
                    "para abertura/renovação no CEAF."
                    if checklist_pcdt is not None
                    else ""
                )
                nota_conitec = (
                    f"{len(conitec_matches)} registro(s) oficial(is) CONITEC localizado(s) "
                    f"para '{conitec_query}' (status: {statuses_str}). Metadados estritamente "
                    "regulatórios — confirme a portaria vigente no portal da CONITEC."
                    f"{prioridade_txt}"
                )
            else:
                nota_conitec = (
                    f"Nenhum registro oficial CONITEC localizado por correspondência exata ou "
                    f"de termo para '{conitec_query}' no índice local. Confirme eventuais "
                    "atualizações diretamente no portal da CONITEC."
                )

    return AcessoRenameFaltaSusResult(
        status=status,
        componente_rename=componente,
        nome_componente=nome_comp,
        ente_financiador=ente_fin,
        local_retirada=local_ret,
        exige_lme=exige_lme,
        lme_valido=lme_valido,
        competencia_judicial_sugerida=comp_jud,
        teto_competencia_federal_anual_brl=format_brl(teto_federal_anual),
        cabe_juizado_60sm=cabe_juizado,
        elegivel_defensoria_referencia=elegivel_defensoria,
        documentos_exigidos=docs,
        checklist_pcdt=checklist_pcdt,
        conitec_matches=conitec_matches,
        nota_conitec=nota_conitec,
        resumo=resumo,
        pendencias=pendencias,
        prazos_legais=prazos,
        passos_praticos=passos,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


AVISO_ESTOQUE_RECEITA_PFPB = (
    "Confirme disponibilidade de estoque diretamente na farmácia antes de ir. "
    "Leve documento oficial com foto e CPF, além de receita médica válida "
    "(ou autorização do Meu SUS Digital para Dignidade Menstrual)."
)

_PFPB_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="Programa Farmácia Popular do Brasil (PFPB) — Ministério da Saúde",
        dispositivo="Publicações oficiais de farmácias credenciadas",
        url_oficial=f"{_URL_PFPB}/publicacoes",
        resumo=(
            "Relação mensal de farmácias e drogarias privadas credenciadas no "
            "Aqui Tem Farmácia Popular (excluindo descredenciadas)."
        ),
    ),
]


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _query_pfpb_shard(
    shard_data: dict[str, Any], inp: BuscarFarmaciasPfpbInput
) -> tuple[int, list[FarmaciaCredenciadaItem]]:
    uf = str(shard_data.get("uf", inp.uf)).upper()
    municipios: list[str] = list(shard_data.get("municipios", []))
    bairros: list[str] = list(shard_data.get("bairros", []))
    rows: list[list[Any]] = list(shard_data.get("rows", []))

    mun_filter = _fold(inp.municipio) if inp.municipio else ""
    nome_filter = _fold(inp.busca_nome) if inp.busca_nome else ""

    matches: list[FarmaciaCredenciadaItem] = []
    for r in rows:
        mun_idx = int(r[2])
        mun_name = municipios[mun_idx] if mun_idx < len(municipios) else ""
        if mun_filter and mun_filter not in _fold(mun_name):
            continue
        nome_fantasia = str(r[1])
        if nome_filter and nome_filter not in _fold(nome_fantasia):
            continue
        bairro_idx = int(r[3])
        bairro_name = bairros[bairro_idx] if bairro_idx < len(bairros) else ""
        matches.append(
            FarmaciaCredenciadaItem(
                cnpj=str(r[0]),
                nome_fantasia=nome_fantasia,
                uf=uf,
                municipio=mun_name,
                bairro=bairro_name,
                endereco=str(r[4]),
                cep=str(r[5]),
                telefone=str(r[6]),
            )
        )
    matches.sort(key=lambda item: (_fold(item.municipio), _fold(item.nome_fantasia)))
    return len(matches), matches[: inp.limite]


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _query_pfpb_sqlite(
    sqlite_path: Path, inp: BuscarFarmaciasPfpbInput
) -> tuple[int, list[FarmaciaCredenciadaItem]] | None:
    if not sqlite_path.exists():
        return None
    ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pfpb_farmacias'"
        ).fetchone()
        if not exists:
            return None
        where = ["uf = ?"]
        params: list[Any] = [inp.uf]
        if inp.municipio:
            where.append("municipio_norm LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(_fold(inp.municipio))}%")
        if inp.busca_nome:
            where.append("nome_norm LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(_fold(inp.busca_nome))}%")
        clause = " AND ".join(where)
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM pfpb_farmacias WHERE {clause}", params).fetchone()[
                0
            ]
        )
        rows = conn.execute(
            f"SELECT cnpj, nome_fantasia, uf, municipio, bairro, endereco, cep, telefone "
            f"FROM pfpb_farmacias WHERE {clause} "
            f"ORDER BY municipio_norm, nome_norm LIMIT ?",
            [*params, inp.limite],
        ).fetchall()
    finally:
        conn.close()
    items = [
        FarmaciaCredenciadaItem(
            cnpj=str(r[0]),
            nome_fantasia=str(r[1]),
            uf=str(r[2]),
            municipio=str(r[3]),
            bairro=str(r[4]),
            endereco=str(r[5]),
            cep=str(r[6]),
            telefone=str(r[7]),
        )
        for r in rows
    ]
    return total, items


def buscar_farmacias_credenciadas_pfpb(
    inp: BuscarFarmaciasPfpbInput,
    *,
    shard_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> BuscarFarmaciasPfpbResult:
    """Busca farmácias credenciadas no Aqui Tem Farmácia Popular por UF/município (Zero-PII)."""
    if shard_data is not None:
        total, items = _query_pfpb_shard(shard_data, inp)
        fonte = "shard_local"
    elif sqlite_path is not None:
        sq_res = _query_pfpb_sqlite(sqlite_path, inp)
        if sq_res is None:
            total, items, fonte = 0, [], "catalogo_nao_baixado"
        else:
            total, items = sq_res
            fonte = "sqlite_local"
    else:
        total, items, fonte = 0, [], "catalogo_nao_baixado"

    return BuscarFarmaciasPfpbResult(
        uf=inp.uf,
        total_encontradas=total,
        farmacias=items,
        fonte_dados=fonte,
        aviso_estoque_e_receita=AVISO_ESTOQUE_RECEITA_PFPB,
        citacoes=list(_PFPB_CITATIONS),
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def _build_printable_pcdt_checklist(
    entry: PcdtChecklistEntry,
    meta: PcdtMeta,
    tipo_solicitacao: Literal["abertura", "renovacao"],
) -> str:
    tipo_label = "Renovação" if tipo_solicitacao == "renovacao" else "Abertura de protocolo"
    lines: list[str] = [
        f"CHECKLIST DOCUMENTAL CEAF / ALTO CUSTO — {entry.titulo} ({tipo_label})",
        f"Referência normativa: {entry.portaria_oficial}",
        f"Fonte oficial: {entry.url_oficial}",
        (
            f"Validade do LME para protocolar: {meta.lme_validade_protocolo_dias} dias | "
            f"Vigência: {meta.lme_vigencia_meses} meses"
        ),
        (
            f"Validade orientativa de exames: até {entry.validade_exames_meses} meses "
            "(confirmar regra estadual)"
        ),
        "",
        "Documentos base (CEAF):",
    ]
    for doc in meta.documentos_base_ceaf:
        lines.append(f"[ ] {doc}")
    if tipo_solicitacao == "renovacao":
        lines.extend(["", "Documentos para renovação:"])
        for doc in entry.documentos_renovacao:
            lines.append(f"[ ] {doc}")
    else:
        lines.extend(["", "Documentos específicos do protocolo:"])
        for doc in entry.documentos_especificos:
            lines.append(f"[ ] {doc}")
        lines.extend(["", "Laudos e exames previstos na portaria:"])
        for doc in entry.exames_previstos_protocolo:
            lines.append(f"[ ] {doc}")
    if entry.observacoes_administrativas:
        lines.extend(["", "Observações administrativas:"])
        for obs in entry.observacoes_administrativas:
            lines.append(f"- {obs}")
    lines.extend(["", f"Aviso: {meta.aviso_etico}"])
    return "\n".join(lines)


def _build_pcdt_checklist_item(
    entry: PcdtChecklistEntry,
    meta: PcdtMeta,
    tipo_solicitacao: Literal["abertura", "renovacao"],
) -> PcdtChecklistItemResult:
    return PcdtChecklistItemResult(
        slug=entry.slug,
        titulo=entry.titulo,
        grupo_ceaf_predominante=entry.grupo_ceaf_predominante,
        portaria_oficial=entry.portaria_oficial,
        orgao_emissor=entry.orgao_emissor,
        url_oficial=entry.url_oficial,
        exige_tcle=entry.exige_tcle,
        validade_exames_meses=entry.validade_exames_meses,
        tipo_solicitacao=tipo_solicitacao,
        documentos_base_ceaf=list(meta.documentos_base_ceaf),
        documentos_especificos=list(entry.documentos_especificos),
        exames_previstos_protocolo=list(entry.exames_previstos_protocolo),
        documentos_renovacao=list(entry.documentos_renovacao),
        observacoes_administrativas=list(entry.observacoes_administrativas),
        checklist_imprimivel_texto=_build_printable_pcdt_checklist(entry, meta, tipo_solicitacao),
    )


def consultar_checklist_lme_pcdt(
    inp: ConsultarChecklistPcdtInput,
) -> ConsultarChecklistPcdtResult:
    """Consulta checklists estritamente administrativos de LME/exames por PCDT (CEAF)."""
    catalog = load_pcdt_lme_checklists()
    slug_norm = inp.pcdt_slug.strip().lower() if inp.pcdt_slug else ""
    consulta_norm = _fold(inp.consulta) if inp.consulta else ""

    if slug_norm:
        matched = [p for p in catalog.pcdts if p.slug == slug_norm]
    elif consulta_norm:
        matched = [
            p
            for p in catalog.pcdts
            if consulta_norm in _fold(p.titulo) or consulta_norm in _fold(p.slug)
        ]
    else:
        matched = list(catalog.pcdts)

    matched.sort(key=lambda p: p.slug)
    items = [_build_pcdt_checklist_item(p, catalog.meta, inp.tipo_solicitacao) for p in matched]
    total = len(items)
    resumo = (
        f"{total} checklist(s) documental(is) de LME/PCDT encontrado(s) ({inp.tipo_solicitacao})."
        if total > 0
        else "Nenhum checklist PCDT encontrado para os filtros informados."
    )
    return ConsultarChecklistPcdtResult(
        versao_catalogo=catalog.meta.versao,
        fonte_geral=catalog.meta.fonte_geral,
        aviso_etico=catalog.meta.aviso_etico,
        tipo_solicitacao=inp.tipo_solicitacao,
        lme_validade_protocolo_dias=catalog.meta.lme_validade_protocolo_dias,
        lme_vigencia_meses=catalog.meta.lme_vigencia_meses,
        total_encontrados=total,
        checklists=items,
        resumo=resumo,
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


__all__ = [
    "AVISO_ESTOQUE_RECEITA_PFPB",
    "avaliar_acesso_rename_e_falta_sus",
    "avaliar_farmacia_popular",
    "buscar_farmacias_credenciadas_pfpb",
    "consultar_checklist_lme_pcdt",
]
