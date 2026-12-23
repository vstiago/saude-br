"""Motores determinísticos de auditoria de planos de saúde privados (ANS)."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import urllib.parse
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from saude_br.ans.models import (
    AnsStatus,
    CarenciasPortabilidadeAnsInput,
    CarenciasPortabilidadeAnsResult,
    ConsultarRolAnsInput,
    ConsultarRolAnsResult,
    PrazosCoberturaAnsInput,
    PrazosCoberturaAnsResult,
    ReajustePlanoSaudeInput,
    ReajustePlanoSaudeResult,
    RolAnsProcedimentoItem,
    RolAnsVerificacaoResult,
)
from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    LegalCitation,
    StatutoryDeadline,
)
from saude_br.core.params import AnsPrazosRn566, AnsRn623, load_params

_URL_ANS = "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1"
_URL_LEI_9656 = "https://www.planalto.gov.br/ccivil_03/leis/l9656.htm"
_URL_REAJUSTE_ANS = (
    "https://www.gov.br/ans/pt-br/assuntos/noticias/beneficiario/"
    "ans-define-teto-de-5-11-para-reajuste-de-planos-de-saude-individuais-familiares"
)
_URL_STF_ADI7265 = (
    "https://noticias.stf.jus.br/postsnoticias/"
    "stf-fixa-criterios-para-que-planos-de-saude-cubram-tratamentos-fora-da-lista-da-ans/"
)

_Q2 = Decimal("0.01")


def _nip_steps() -> list[ActionStep]:
    return [
        ActionStep(
            ordem=1,
            canal="Operadora do Plano de Saúde (SAC / Digital)",
            acao=(
                "Exigir número de protocolo e justificativa/memória de cálculo por escrito "
                "(RN 623/2024 em negativas assistenciais)."
            ),
            documentos_sugeridos=["Boleto/aviso de reajuste ou pedido médico", "Protocolo SAC"],
        ),
        ActionStep(
            ordem=2,
            canal="ANS — Disque ANS (0800 701 9656) / NIP",
            acao=(
                "Registrar Notificação de Intermediação Preliminar (NIP) na ANS anexando "
                "o protocolo e documentos comprobatórios."
            ),
            documentos_sugeridos=["Protocolo da operadora", "Comprovante/negativa"],
            url_oficial=_URL_ANS,
        ),
        ActionStep(
            ordem=3,
            canal="Procon / Defensoria Pública / Juizado Especial",
            acao=(
                "Persistindo a irregularidade, buscar revisão/tutela de urgência e eventual "
                "devolução de valores ou reembolso integral (30 dias)."
            ),
            documentos_sugeridos=["Resposta da NIP", "Contrato e comprovantes"],
        ),
    ]


def auditar_reajuste_plano_saude(
    inp: ReajustePlanoSaudeInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> ReajustePlanoSaudeResult:
    """Audita teto anual ANS individual/familiar e regras etárias da RN 563 / Tema 1.016 STJ."""
    params = load_params(competencia, reference_date=reference_date)
    ans = params.ans
    violacoes: list[str] = []
    teto_pct: Decimal | None = None
    excesso_pp: Decimal | None = None

    if inp.tipo_plano == "individual_familiar":
        if inp.periodo_referencia not in ans.historico_tetos:
            validos = ", ".join(sorted(ans.historico_tetos))
            raise ValueError(
                f"Período de referência ANS desconhecido: '{inp.periodo_referencia}'. "
                f"Períodos disponíveis: {validos}."
            )
        teto_pct = ans.historico_tetos[inp.periodo_referencia]
        diff = (inp.percentual_aplicado - teto_pct).quantize(_Q2, rounding=ROUND_HALF_UP)
        excesso_pp = diff
        if diff > 0:
            violacoes.append(
                f"Reajuste anual ({inp.percentual_aplicado}%) excede o teto ANS de "
                f"{teto_pct}% ({inp.periodo_referencia}) em {diff} ponto(s) percentual(is)."
            )
    else:
        pool_msg = (
            " Contratos coletivos com menos de 30 vidas integram obrigatoriamente o "
            "agrupamento único (pool de risco) da operadora."
            if inp.vidas_no_contrato is not None and inp.vidas_no_contrato < 30
            else ""
        )
        if inp.percentual_aplicado >= Decimal("20.00"):
            violacoes.append(
                f"Reajuste coletivo elevado ({inp.percentual_aplicado}%): embora não exista teto "
                "numérico ANS, é direito exigir demonstração atuarial/sinistralidade detalhada."
                + pool_msg
            )

    # Estatuto da Pessoa Idosa / Tema 381 STF
    if (
        inp.reajuste_por_idade_aplicado
        and inp.idade_beneficiario is not None
        and inp.idade_beneficiario >= ans.estatuto_idoso_idade_vedacao
    ):
        violacoes.append(
            f"VEDAÇÃO LEGAL: reajuste por mudança de faixa etária a partir de "
            f"{ans.estatuto_idoso_idade_vedacao} anos é proibido pelo Estatuto da Pessoa Idosa "
            "(Lei nº 10.741/2003, art. 15, § 3º / STF Tema 381)."
        )

    # RN 563/2022 + Tema 1.016/STJ (fórmula geométrica)
    razao_str: str | None = None
    var_1_7_str: str | None = None
    var_7_10_str: str | None = None
    if (
        inp.valor_primeira_faixa is not None
        and inp.valor_decima_faixa is not None
        and not inp.contrato_anterior_2004
    ):
        razao = (inp.valor_decima_faixa / inp.valor_primeira_faixa).quantize(
            _Q2, rounding=ROUND_HALF_UP
        )
        razao_str = str(razao)
        if razao > ans.rn563_max_razao_10a_1a:
            violacoes.append(
                f"RN 563/2022 (art. 3º, I): 10ª faixa (59+) equivale a {razao}x a 1ª faixa "
                f"(0-18), acima do limite legal de {ans.rn563_max_razao_10a_1a}x."
            )
        if inp.valor_setima_faixa is not None:
            v1 = inp.valor_primeira_faixa
            v7 = inp.valor_setima_faixa
            v10 = inp.valor_decima_faixa
            var_1_7 = ((v7 / v1 - Decimal("1")) * Decimal("100")).quantize(
                _Q2, rounding=ROUND_HALF_UP
            )
            var_7_10 = ((v10 / v7 - Decimal("1")) * Decimal("100")).quantize(
                _Q2, rounding=ROUND_HALF_UP
            )
            var_1_7_str = str(var_1_7)
            var_7_10_str = str(var_7_10)
            if v10 * v1 > v7 * v7:
                violacoes.append(
                    f"RN 563/2022 (art. 3º, II) e STJ Tema 1.016: variação acumulada geométrica "
                    f"7ª→10ª ({var_7_10}%) excede a variação 1ª→7ª ({var_1_7}%)."
                )

    status: AnsStatus = "atencao_ou_indicio_abusividade" if violacoes else "regular"
    if violacoes:
        resumo = f"{len(violacoes)} alerta(s) identificado(s) na auditoria do reajuste."
    elif inp.tipo_plano == "individual_familiar":
        resumo = (
            f"Reajuste de {inp.percentual_aplicado}% dentro do teto ANS de {teto_pct}% "
            f"({inp.periodo_referencia})."
        )
    else:
        resumo = (
            f"Plano coletivo ({inp.percentual_aplicado}%): sem teto ANS; guarde memória de "
            "cálculo de sinistralidade e VCMH."
        )

    citacoes = [
        LegalCitation(
            norma="ANS — Teto Anual de Planos Individuais e Familiares",
            dispositivo=f"Período {inp.periodo_referencia}",
            url_oficial=_URL_REAJUSTE_ANS,
            resumo="Teto de 5,11% para maio/2026 a abril/2027 (anterior: 6,06% em 2025/2026).",
        ),
        LegalCitation(
            norma="RN ANS nº 563/2022, STJ Temas 952/1.016 e Estatuto da Pessoa Idosa",
            dispositivo="10 faixas etárias, razão máxima 6x e vedação >= 60 anos",
            url_oficial=_URL_LEI_9656,
            resumo="Variação acumulada geométrica 7ª→10ª não pode superar 1ª→7ª.",
        ),
    ]

    return ReajustePlanoSaudeResult(
        status=status,
        tipo_plano=inp.tipo_plano,
        periodo_referencia=inp.periodo_referencia,
        teto_ans_pct=str(teto_pct) if teto_pct is not None else None,
        percentual_aplicado=str(inp.percentual_aplicado.quantize(_Q2, rounding=ROUND_HALF_UP)),
        excesso_sobre_teto_pp=str(excesso_pp) if excesso_pp is not None else None,
        razao_10a_1a=razao_str,
        variacao_1a_7a_pct=var_1_7_str,
        variacao_7a_10a_pct=var_7_10_str,
        violacoes_detectadas=violacoes,
        resumo=resumo,
        nota_fiscalizacao_ans=(
            f"{params.monitoramento_normativo.rn_ans_659_2025.norma}: "
            f"{params.monitoramento_normativo.rn_ans_659_2025.resumo}"
        ),
        passos_praticos=_nip_steps(),
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


def _max_wait_days(categoria: str, p: AnsPrazosRn566) -> int:
    return {
        "urgencia_emergencia": p.urgencia_emergencia_dias_uteis,
        "laboratorio_analises_clinicas": p.laboratorio_analises_clinicas_dias_uteis,
        "consulta_basica": p.consulta_basica_dias_uteis,
        "consulta_odontologica": p.consulta_odontologica_dias_uteis,
        "terapias_multidisciplinares": p.terapias_multidisciplinares_dias_uteis,
        "exames_diagnostico_terapia_ambulatorial": (
            p.exames_diagnostico_terapia_ambulatorial_dias_uteis
        ),
        "hospital_dia": p.hospital_dia_dias_uteis,
        "consulta_especialidade": p.consulta_especialidade_dias_uteis,
        "procedimento_alta_complexidade": p.procedimento_alta_complexidade_dias_uteis,
        "internacao_eletiva": p.internacao_eletiva_dias_uteis,
    }[categoria]


def _rn623_days(categoria: str, r: AnsRn623) -> int:
    if categoria == "urgencia_emergencia":
        return r.resposta_urgencia_dias_uteis
    if categoria in {"procedimento_alta_complexidade", "internacao_eletiva"}:
        return r.resposta_alta_complexidade_internacao_dias_uteis
    return r.resposta_assistencial_geral_dias_uteis


def avaliar_prazos_e_cobertura_ans(
    inp: PrazosCoberturaAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
    rol_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> PrazosCoberturaAnsResult:
    """Avalia RN 566/2022, RN 623/2024 e cobertura extra-rol (Lei 14.454/2022 + ADI 7.265)."""
    params = load_params(competencia, reference_date=reference_date)
    ans = params.ans
    max_wait = _max_wait_days(inp.categoria_atendimento, ans.prazos_rn566)
    resp_days = _rn623_days(inp.categoria_atendimento, ans.rn623)
    wait_exceeded = inp.dias_uteis_espera > max_wait
    resp_exceeded = inp.dias_uteis_sem_resposta_operadora > resp_days

    adi_checks = [
        (inp.prescricao_profissional_habilitado, "Prescrição por médico ou dentista habilitado"),
        (
            inp.sem_negativa_expressa_ou_par_ans,
            "Inexistência de negativa expressa da ANS ou PAR pendente",
        ),
        (
            inp.sem_alternativa_adequada_no_rol,
            "Ausência de alternativa terapêutica adequada no Rol ANS",
        ),
        (
            inp.evidencia_cientifica_alto_nivel,
            "Eficácia e segurança apoiadas em evidência científica de alto nível",
        ),
        (inp.registro_anvisa, "Registro válido do medicamento/tecnologia na ANVISA"),
    ]
    atendidos = sum(1 for ok, _ in adi_checks if ok)
    pendentes = [label for ok, label in adi_checks if not ok]

    direitos: list[str] = []
    ressalvas: list[str] = []
    prazos = [
        StatutoryDeadline(
            descricao=f"Prazo máximo de atendimento ({inp.categoria_atendimento})",
            prazo_quantidade=max_wait,
            unidade="dias_uteis",
            base_legal="RN ANS nº 566/2022",
        ),
        StatutoryDeadline(
            descricao="Prazo máximo para resposta conclusiva da operadora",
            prazo_quantidade=resp_days,
            unidade="dias_uteis",
            base_legal="RN ANS nº 623/2024",
        ),
    ]

    status: AnsStatus
    if not inp.plano_segmentacao_compativel:
        status = "nao_aplicavel"
        ressalvas.append("Segmentação do plano incompatível com a categoria assistencial.")
        resumo = "Segmentação contratada incompatível com o atendimento solicitado."
    elif inp.categoria_atendimento != "urgencia_emergencia" and not inp.carencia_cumprida:
        status = "nao_aplicavel"
        ressalvas.append(
            "Carência contratual pendente para eletivo (urgência/emergência tem teto de 24h)."
        )
        resumo = "Carência contratual ainda não cumprida para procedimento eletivo."
    elif inp.tipo_demanda == "prazo_atendimento":
        if wait_exceeded:
            status = "direito_configurado"
            prazos.append(
                StatutoryDeadline(
                    descricao="Prazo para reembolso integral em indisponibilidade de rede",
                    prazo_quantidade=ans.reembolso_indisponibilidade_dias_corridos,
                    unidade="dias_corridos",
                    base_legal="RN ANS nº 566/2022",
                )
            )
            direitos.extend(
                [
                    f"Prazo RN 566/2022 ({max_wait} dias úteis) excedido.",
                    "Direito a prestador não credenciado ou reembolso integral em até 30 dias.",
                ]
            )
            resumo = (
                f"Prazo máximo ANS ({max_wait} dias úteis) excedido: direito à garantia "
                "imediata ou reembolso integral em 30 dias."
            )
        else:
            status = "pendente_prazo"
            direitos.append(f"Dentro do teto da RN 566/2022 ({max_wait} dias úteis).")
            resumo = f"Espera ({inp.dias_uteis_espera} d.u.) dentro do prazo de {max_wait} d.u."
    elif inp.tipo_demanda == "negativa_cobertura_rol":
        if inp.prescricao_profissional_habilitado:
            status = "direito_configurado"
            direitos.extend(
                [
                    "Cobertura obrigatória pelo Rol ANS (Lei nº 9.656/1998).",
                    "Operadora deve fornecer negativa por escrito apontando DUT/cláusula (RN 623).",
                ]
            )
            resumo = "Negativa de item no Rol ANS: registre NIP (0800 701 9656)."
        else:
            status = "elegivel_com_ressalvas"
            ressalvas.append("Exige prescrição de médico ou odontólogo habilitado.")
            resumo = "Exige prescrição habilitada para exigir cobertura."
    else:
        if atendidos == 5:
            status = "direito_configurado"
            direitos.append(
                "Todos os 5 critérios cumulativos da ADI 7.265/STF (Lei nº 14.454/2022) atendidos."
            )
            resumo = "Cobertura extra-rol configurada segundo os 5 requisitos da ADI 7.265/STF."
        else:
            status = "elegivel_com_ressalvas"
            ressalvas.append(
                f"Faltam {len(pendentes)} requisito(s) cumulativo(s) da ADI 7.265/STF."
            )
            resumo = f"Extra-rol: {atendidos}/5 requisitos da ADI 7.265/STF atendidos."

    if resp_exceeded:
        direitos.append(
            f"Resposta da operadora excedeu o prazo da RN 623/2024 ({resp_days} dias úteis)."
        )

    citacoes = [
        LegalCitation(
            norma="RN ANS nº 566/2022 e nº 623/2024",
            dispositivo="Prazos máximos de atendimento e resposta formal",
            url_oficial=_URL_ANS,
            resumo="Garante atendimento em 0 a 21 d.u. e resposta em 0, 5 ou 10 d.u.",
        ),
        LegalCitation(
            norma="Lei nº 14.454/2022 e STF ADI 7.265",
            dispositivo="Cobertura fora do Rol da ANS",
            url_oficial=_URL_STF_ADI7265,
            resumo="5 critérios cumulativos para cobertura excepcional de tratamento fora do Rol.",
        ),
    ]

    rol_verif: RolAnsVerificacaoResult | None = None
    if inp.codigo_tuss_ou_procedimento and len(inp.codigo_tuss_ou_procedimento.strip()) >= 2:
        rol_verif = _verify_rol_ans(
            inp.codigo_tuss_ou_procedimento.strip(),
            inp.segmentacao_plano,
            rol_data=rol_data,
            sqlite_path=sqlite_path,
        )
        if rol_verif.encontrado_no_rol and rol_verif.procedimento_principal is not None:
            proc_item = rol_verif.procedimento_principal
            direitos.append(
                f"Procedimento localizado no Rol ANS ({proc_item.codigo_tuss or 'sem TUSS'}): "
                f"{proc_item.procedimento}."
            )
            if rol_verif.possui_dut:
                ressalvas.append(
                    f"Sujeito à Diretriz de Utilização (DUT {proc_item.dut}) — "
                    "a operadora deve seguir os critérios da RN vigente."
                )
            if rol_verif.compativel_com_segmentacao is False:
                ressalvas.append(
                    f"Segmentação '{inp.segmentacao_plano}' não consta nas segmentações "
                    f"cobertas do item ({', '.join(proc_item.segmentacoes)})."
                )
        elif rol_verif.fonte_dados != "catalogo_nao_baixado" and rol_verif.encaminhamento_extra_rol:
            ressalvas.append(rol_verif.encaminhamento_extra_rol)

    return PrazosCoberturaAnsResult(
        status=status,
        prazo_maximo_rn566_dias_uteis=max_wait,
        prazo_resposta_rn623_dias_uteis=resp_days,
        prazo_rn566_excedido=wait_exceeded,
        prazo_rn623_excedido=resp_exceeded,
        criterios_adi7265_atendidos=atendidos,
        criterios_adi7265_pendentes=pendentes,
        rol_ans_verificacao=rol_verif,
        direitos=direitos,
        ressalvas=ressalvas,
        resumo=resumo,
        nota_fiscalizacao_ans=(
            f"{params.monitoramento_normativo.rn_ans_659_2025.norma}: "
            f"{params.monitoramento_normativo.rn_ans_659_2025.resumo}"
        ),
        prazos_legais=prazos,
        passos_praticos=_nip_steps(),
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


def avaliar_carencias_e_portabilidade_ans(
    inp: CarenciasPortabilidadeAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> CarenciasPortabilidadeAnsResult:
    """Avalia tetos legais de carência (Lei 9.656/98) e portabilidade (RN 438 / RN 585)."""
    params = load_params(competencia, reference_date=reference_date)
    car = params.ans.carencias
    port = params.ans.portabilidade

    criterios: list[str] = []
    pendencias: list[str] = []
    prazos: list[StatutoryDeadline] = []

    if inp.modo == "carencia":
        if inp.tipo_procedimento_carencia == "urgencia_emergencia":
            cumprida = inp.horas_desde_contratacao >= car.urgencia_emergencia_horas
            label = f"{car.urgencia_emergencia_horas} horas"
            prazos.append(
                StatutoryDeadline(
                    descricao="Carência máxima de urgência e emergência",
                    prazo_quantidade=car.urgencia_emergencia_horas,
                    unidade="horas",
                    base_legal="Lei nº 9.656/1998, art. 12, V, c",
                )
            )
        elif inp.tipo_procedimento_carencia == "parto_a_termo":
            cumprida = inp.dias_desde_contratacao >= car.parto_a_termo_dias
            label = f"{car.parto_a_termo_dias} dias"
            prazos.append(
                StatutoryDeadline(
                    descricao="Carência máxima para parto a termo",
                    prazo_quantidade=car.parto_a_termo_dias,
                    unidade="dias_corridos",
                    base_legal="Lei nº 9.656/1998, art. 12, V, a",
                )
            )
        elif inp.tipo_procedimento_carencia == "cpt_preexistente":
            max_dias = car.cpt_meses * 30
            cumprida = inp.dias_desde_contratacao >= max_dias
            label = f"{car.cpt_meses} meses (CPT)"
            prazos.append(
                StatutoryDeadline(
                    descricao="Prazo máximo de Cobertura Parcial Temporária (CPT)",
                    prazo_quantidade=car.cpt_meses,
                    unidade="meses",
                    base_legal="Lei nº 9.656/1998, art. 11",
                )
            )
        else:
            cumprida = inp.dias_desde_contratacao >= car.geral_dias
            label = f"{car.geral_dias} dias"
            prazos.append(
                StatutoryDeadline(
                    descricao="Carência máxima para consultas, exames e internações",
                    prazo_quantidade=car.geral_dias,
                    unidade="dias_corridos",
                    base_legal="Lei nº 9.656/1998, art. 12, V, b",
                )
            )

        if cumprida:
            criterios.append(f"Teto legal de carência ({label}) já cumprido.")
        else:
            pendencias.append(f"Carência máxima legal ({label}) ainda em curso.")

        return CarenciasPortabilidadeAnsResult(
            status="direito_configurado" if cumprida else "pendente_prazo",
            elegivel=cumprida,
            carencia_maxima_legal=label,
            criterios_atendidos=criterios,
            pendencias=pendencias,
            resumo=(
                f"Carência legal ({label}) cumprida."
                if cumprida
                else f"Carência legal ({label}) ainda não cumprida."
            ),
            prazos_legais=prazos,
            passos_praticos=_nip_steps(),
            citacoes=[
                LegalCitation(
                    norma="Lei nº 9.656/1998",
                    dispositivo="Art. 11 e art. 12, V (tetos de carência)",
                    url_oficial=_URL_LEI_9656,
                    resumo="24h urgência, 180d geral, 300d parto a termo e 24 meses CPT.",
                )
            ],
            versao_parametros=params.meta.version,
            provisional=params.meta.provisional,
        )

    # Modo portabilidade (RN 438/2018 e RN 585/2023)
    excecao_especial = False
    exige_faixa = True
    perm_min: int | None = None

    if inp.descredenciamento_hospital_rn585:
        excecao_especial = True
        exige_faixa = False
        if inp.dias_desde_descredenciamento <= port.descredenciamento_hospitalar_rn585_dias:
            criterios.append(
                "Portabilidade por descredenciamento hospitalar (RN 585/2023) dentro de 180 dias."
            )
        else:
            pendencias.append("Prazo de 180 dias após descredenciamento hospitalar expirado.")
    elif inp.perda_vinculo_ou_extincao:
        excecao_especial = True
        exige_faixa = False
        if inp.dias_desde_ciencia_perda_vinculo <= port.perda_vinculo_prazo_dias:
            criterios.append(
                "Portabilidade por perda de vínculo/extinção do contrato dentro de 60 dias."
            )
        else:
            pendencias.append("Prazo de 60 dias desde a ciência da perda de vínculo expirado.")
    else:
        if inp.primeira_portabilidade:
            perm_min = (
                port.primeira_permanencia_com_cpt_anos
                if inp.cumpriu_cpt
                else port.primeira_permanencia_anos
            )
        else:
            perm_min = (
                port.subsequente_ampliacao_permanencia_anos
                if inp.ampliou_cobertura_na_anterior
                else port.subsequente_permanencia_anos
            )
        if inp.anos_no_plano_origem >= Decimal(perm_min):
            criterios.append(
                f"Permanência atendida ({inp.anos_no_plano_origem} >= {perm_min} ano(s))."
            )
        else:
            pendencias.append(
                f"Permanência mínima exigida: {perm_min} ano(s) "
                f"(atual: {inp.anos_no_plano_origem})."
            )

    if not excecao_especial and not inp.plano_ativo_e_adimplente:
        pendencias.append("Plano de origem precisa estar ativo e com mensalidades em dia.")
    if not inp.pos_1999_ou_adaptado and not inp.perda_vinculo_ou_extincao:
        pendencias.append("Contrato deve ser pós-01/01/1999 ou adaptado à Lei nº 9.656/1998.")

    prazos.extend(
        [
            StatutoryDeadline(
                descricao="Validade do relatório de compatibilidade do Guia ANS",
                prazo_quantidade=port.validade_relatorio_guia_ans_dias,
                unidade="dias_corridos",
                base_legal="RN ANS nº 438/2018, art. 14",
            ),
            StatutoryDeadline(
                descricao="Prazo de resposta da operadora de destino",
                prazo_quantidade=port.resposta_operadora_destino_dias,
                unidade="dias_corridos",
                base_legal="RN ANS nº 438/2018, art. 17",
            ),
            StatutoryDeadline(
                descricao="Prazo para cancelar o plano antigo após aceite",
                prazo_quantidade=port.cancelamento_plano_origem_dias,
                unidade="dias_corridos",
                base_legal="RN ANS nº 438/2018, art. 18",
            ),
        ]
    )

    elegivel = len(pendencias) == 0
    return CarenciasPortabilidadeAnsResult(
        status="direito_configurado" if elegivel else "elegivel_com_ressalvas",
        elegivel=elegivel,
        permanencia_minima_exigida_anos=perm_min,
        exige_faixa_preco_compativel=exige_faixa,
        criterios_atendidos=criterios,
        pendencias=pendencias,
        resumo=(
            "Requisitos objetivos para portabilidade de carências atendidos."
            if elegivel
            else "Há pendência(s) para exercer a portabilidade de carências."
        ),
        prazos_legais=prazos,
        passos_praticos=_nip_steps(),
        citacoes=[
            LegalCitation(
                norma="RN ANS nº 438/2018 e RN ANS nº 585/2023",
                dispositivo="Portabilidade ordinária, perda de vínculo e descredenciamento",
                url_oficial=_URL_ANS,
                resumo="Dispensa nova carência para coberturas equivalentes entre planos.",
            )
        ],
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


_DIGITS_ONLY_RE = re.compile(r"\D+")
_ROL_ANS_URL = "https://www.gov.br/ans/pt-br/acesso-a-informacao/perfil-do-setor/dados-abertos-1"
_ROL_ANS_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="RN ANS nº 465/2021 (Rol de Procedimentos e Eventos em Saúde)",
        dispositivo="Anexo I (cobertura obrigatória) e Anexo II (DUT)",
        url_oficial=_ROL_ANS_URL,
        resumo=(
            "Define cobertura mínima obrigatória por segmentação assistencial e diretrizes "
            "de utilização (DUT)."
        ),
    ),
    LegalCitation(
        norma="Lei nº 14.454/2022 e STF ADI 7.265",
        dispositivo="Critérios para cobertura excepcional fora do Rol",
        url_oficial=_URL_STF_ADI7265,
        resumo="5 critérios cumulativos quando o procedimento não consta no Rol ANS.",
    ),
]


def _fold_ans(value: str) -> str:
    nfkd = unicodedata.normalize("NFKD", value)
    ascii_only = nfkd.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _query_rol_ans_dict(
    rol_data: dict[str, Any],
    inp: ConsultarRolAnsInput,
) -> tuple[int, list[RolAnsProcedimentoItem], str | None]:
    grupos = list(rol_data.get("grupos") or [])
    subgrupos = list(rol_data.get("subgrupos") or [])
    versao_rol = str(rol_data.get("versao_rol")) if rol_data.get("versao_rol") else None
    needle = _fold_ans(inp.consulta)
    digits = _DIGITS_ONLY_RE.sub("", inp.consulta)
    is_tuss_query = (
        bool(digits) and len(digits) >= 4 and len(digits) == len(needle.replace(" ", ""))
    )
    tuss_padded = digits.zfill(8) if is_tuss_query and len(digits) <= 8 else digits

    matches: list[tuple[int, str, RolAnsProcedimentoItem]] = []
    for r in rol_data.get("rows") or []:
        codigo_tuss = str(r[0] or "")
        procedimento = str(r[1] or "")
        seg_csv = str(r[2] or "")
        seg_list = [s for s in seg_csv.split(",") if s]
        dut = str(r[3] or "")
        if inp.segmentacao != "todas" and inp.segmentacao not in seg_list:
            continue
        if inp.apenas_com_dut and not dut:
            continue
        proc_norm = _fold_ans(procedimento)
        tuss_exact = bool(tuss_padded) and codigo_tuss == tuss_padded
        tuss_sub = bool(digits) and len(digits) >= 4 and digits in codigo_tuss
        proc_hit = needle in proc_norm
        if not (tuss_exact or tuss_sub or proc_hit):
            continue
        g_idx = int(r[4]) if len(r) > 4 else -1
        sg_idx = int(r[5]) if len(r) > 5 else -1
        item = RolAnsProcedimentoItem(
            codigo_tuss=codigo_tuss,
            procedimento=procedimento,
            segmentacoes=seg_list,
            dut=dut,
            grupo=str(grupos[g_idx]) if 0 <= g_idx < len(grupos) else "",
            subgrupo=str(subgrupos[sg_idx]) if 0 <= sg_idx < len(subgrupos) else "",
            vigencia=str(r[6] or "") if len(r) > 6 else "",
            rn_alteracao=str(r[7] or "") if len(r) > 7 else "",
        )
        rank = 0 if tuss_exact else 1
        matches.append((rank, proc_norm, item))

    matches.sort(key=lambda t: (t[0], t[1], t[2].codigo_tuss))
    total = len(matches)
    return total, [t[2] for t in matches[: inp.limite]], versao_rol


def _query_rol_ans_sqlite(
    sqlite_path: Path,
    inp: ConsultarRolAnsInput,
) -> tuple[int, list[RolAnsProcedimentoItem], str | None] | None:
    if not sqlite_path.exists():
        return None
    uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rol_ans'"
        ).fetchone()
        if not tbl:
            return None
        meta_row = conn.execute("SELECT value FROM meta WHERE key='versao_rol'").fetchone()
        versao_rol = str(meta_row[0]) if meta_row and meta_row[0] else None

        needle = _fold_ans(inp.consulta)
        digits = _DIGITS_ONLY_RE.sub("", inp.consulta)
        is_tuss_query = (
            bool(digits) and len(digits) >= 4 and len(digits) == len(needle.replace(" ", ""))
        )
        tuss_padded = digits.zfill(8) if is_tuss_query and len(digits) <= 8 else digits

        where = ["(procedimento_norm LIKE ? ESCAPE '\\' OR codigo_tuss LIKE ? ESCAPE '\\')"]
        params_sql: list[Any] = [
            f"%{_escape_like(needle)}%",
            f"%{_escape_like(digits)}%" if len(digits) >= 4 else "__NO_TUSS_MATCH__",
        ]
        if inp.segmentacao != "todas":
            where.append("(',' || segmentacoes || ',') LIKE ?")
            params_sql.append(f"%,{inp.segmentacao},%")
        if inp.apenas_com_dut:
            where.append("dut <> ''")

        where_sql = " AND ".join(where)
        count_row = conn.execute(
            f"SELECT COUNT(*) FROM rol_ans WHERE {where_sql}",
            params_sql,
        ).fetchone()
        total = int(count_row[0]) if count_row else 0

        rows = conn.execute(
            f"""
            SELECT codigo_tuss, procedimento, segmentacoes, dut, grupo, subgrupo,
                   vigencia, rn_alteracao
            FROM rol_ans
            WHERE {where_sql}
            ORDER BY CASE WHEN codigo_tuss = ? THEN 0 ELSE 1 END,
                     procedimento_norm, codigo_tuss
            LIMIT ?
            """,
            [*params_sql, tuss_padded or "__NO_TUSS__", inp.limite],
        ).fetchall()
        items = [
            RolAnsProcedimentoItem(
                codigo_tuss=str(r[0] or ""),
                procedimento=str(r[1] or ""),
                segmentacoes=[s for s in str(r[2] or "").split(",") if s],
                dut=str(r[3] or ""),
                grupo=str(r[4] or ""),
                subgrupo=str(r[5] or ""),
                vigencia=str(r[6] or ""),
                rn_alteracao=str(r[7] or ""),
            )
            for r in rows
        ]
        return total, items, versao_rol
    finally:
        conn.close()


def consultar_rol_ans_tuss(
    inp: ConsultarRolAnsInput,
    *,
    rol_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> ConsultarRolAnsResult:
    """Pesquisa offline no índice do Rol de Procedimentos ANS (TUSS / segmentações / DUT)."""
    if rol_data is not None:
        total, items, versao_rol = _query_rol_ans_dict(rol_data, inp)
        fonte = "catalogo_local"
    elif sqlite_path is not None:
        sq_res = _query_rol_ans_sqlite(sqlite_path, inp)
        if sq_res is None:
            total, items, versao_rol, fonte = 0, [], None, "catalogo_nao_baixado"
        else:
            total, items, versao_rol = sq_res
            fonte = "sqlite_local"
    else:
        total, items, versao_rol, fonte = 0, [], None, "catalogo_nao_baixado"

    if fonte == "catalogo_nao_baixado":
        resumo = (
            "Índice offline do Rol ANS/TUSS ainda não baixado neste ambiente. "
            "Use `saude-br sync` ou carregue o arquivo local."
        )
    elif total > 0:
        resumo = (
            f"{total} procedimento(s) encontrado(s) no Rol ANS "
            f"(exibindo {len(items)}, versão: {versao_rol or 'não informada'})."
        )
    else:
        resumo = (
            "Nenhum procedimento localizado no Rol ANS para a busca informada. "
            "Se não constar no Rol, avalie os 5 critérios da ADI 7.265 / Lei 14.454/2022."
        )

    return ConsultarRolAnsResult(
        consulta=inp.consulta,
        segmentacao_filtrada=inp.segmentacao,
        apenas_com_dut=inp.apenas_com_dut,
        versao_rol=versao_rol,
        fonte_dados=fonte,
        total_encontrados=total,
        procedimentos=items,
        resumo=resumo,
        citacoes=list(_ROL_ANS_CITATIONS),
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def _verify_rol_ans(
    termo: str,
    segmentacao_plano: str,
    *,
    rol_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> RolAnsVerificacaoResult:
    res = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta=termo, limite=5),
        rol_data=rol_data,
        sqlite_path=sqlite_path,
    )
    if res.fonte_dados == "catalogo_nao_baixado":
        return RolAnsVerificacaoResult(
            termo_consultado=termo,
            encontrado_no_rol=False,
            fonte_dados=res.fonte_dados,
            versao_rol=res.versao_rol,
            encaminhamento_extra_rol=None,
        )
    if not res.procedimentos:
        return RolAnsVerificacaoResult(
            termo_consultado=termo,
            encontrado_no_rol=False,
            fonte_dados=res.fonte_dados,
            versao_rol=res.versao_rol,
            encaminhamento_extra_rol=(
                "Procedimento não localizado no Rol ANS consultado: avalie os 5 critérios "
                "cumulativos da ADI 7.265/STF e Lei nº 14.454/2022 para cobertura extra-rol."
            ),
        )
    principal = res.procedimentos[0]
    compat: bool | None = None
    if segmentacao_plano != "nao_informada":
        compat = segmentacao_plano in principal.segmentacoes
    return RolAnsVerificacaoResult(
        termo_consultado=termo,
        encontrado_no_rol=True,
        fonte_dados=res.fonte_dados,
        versao_rol=res.versao_rol,
        procedimento_principal=principal,
        possui_dut=bool(principal.dut),
        compativel_com_segmentacao=compat,
        encaminhamento_extra_rol=None,
    )


__all__ = [
    "auditar_reajuste_plano_saude",
    "avaliar_carencias_e_portabilidade_ans",
    "avaliar_prazos_e_cobertura_ans",
    "consultar_rol_ans_tuss",
]
