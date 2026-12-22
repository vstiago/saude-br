"""Motor determinístico para direitos de acesso ao prontuário médico (Lei 13.787 e LGPD)."""

from __future__ import annotations

from datetime import date

from saude_br.core.citations import LegalCitation
from saude_br.core.params import load_params
from saude_br.paciente.models import (
    AcessoProntuarioInput,
    AcessoProntuarioResult,
    StatusAcessoProntuario,
)

_CIT_LEI_13787 = LegalCitation(
    norma="Lei nº 13.787/2018",
    dispositivo="Art. 6º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13787.htm",
    resumo=(
        "Estabelece o prazo mínimo de 20 anos, a partir do último registro, para guarda "
        "obrigatória de prontuários de paciente (em meio físico ou eletrônico)."
    ),
)

_CIT_LGPD = LegalCitation(
    norma="LGPD — Lei nº 13.709/2018",
    dispositivo="Art. 19, incisos I e II",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
    resumo=(
        "Assegura acesso aos dados pessoais mediante declaração simplificada (formato imediato) "
        "ou declaração completa em até 15 dias contados da data do requerimento."
    ),
)

_CIT_CFM = LegalCitation(
    norma="Resolução CFM nº 1.821/2007 e Parecer CFM nº 3/2014",
    dispositivo="Guarda, sigilo e acesso por sucessores/familiares",
    url_oficial="https://portal.cfm.org.br/",
    resumo=(
        "Regulamenta a guarda de prontuários e a liberação de cópias ao paciente, representante "
        "legal ou, após óbito, a sucessores/parentes até o 4º grau na ordem de vocação hereditária."
    ),
)


def avaliar_acesso_prontuario(
    inp: AcessoProntuarioInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AcessoProntuarioResult:
    """Avalia direito de acesso, guarda mínima e prazos legais sobre prontuário médico."""
    params = load_params(competencia, reference_date=reference_date)
    pr = params.prontuario
    guarda_anos = pr.guarda_minima_anos
    lgpd_dias = pr.lgpd_prazo_declaracao_completa_dias

    dentro_prazo_guarda = inp.anos_desde_ultimo_registro < guarda_anos
    prazo_lgpd_excedido = inp.dias_corridos_desde_pedido > lgpd_dias

    criterios: list[str] = []
    alertas: list[str] = []
    passos: list[str] = []

    if inp.perfil_solicitante == "proprio_paciente":
        acesso_garantido = True
        criterios.append(
            "Titular do prontuário: acesso direto e incondicional garantido "
            "(LGPD art. 19 e dever ético de disponibilização de cópia)."
        )
    elif inp.perfil_solicitante == "representante_legal":
        acesso_garantido = True
        criterios.append(
            "Representante legal ou procurador com poderes específicos: acesso assegurado "
            "mediante apresentação presencial de documento comprobatório."
        )
    elif inp.perfil_solicitante == "familiar_paciente_falecido":
        acesso_garantido = True
        criterios.append(
            "Familiar/sucessor de paciente falecido: acesso assegurado aos sucessores e parentes "
            "até o 4º grau na ordem de vocação hereditária (Parecer CFM nº 3/2014 e proteção de "
            "sigilo e interesse legítimo)."
        )
        alertas.append(
            "A unidade pode exigir comprovação de óbito e vínculo sucessório/parentesco "
            "(apresentar exclusivamente no atendimento presencial ou canal seguro da instituição)."
        )
    else:
        acesso_garantido = False
        alertas.append(
            "Sigilo médico e LGPD: terceiro sem procuração ou vínculo legal comprovado não tem "
            "direito de acessar o prontuário de outra pessoa."
        )

    if dentro_prazo_guarda:
        criterios.append(
            f"Dentro do prazo mínimo obrigatório de guarda ({inp.anos_desde_ultimo_registro} "
            f"de {guarda_anos} anos — Lei nº 13.787/2018, art. 6º)."
        )
    else:
        alertas.append(
            f"Prazo mínimo legal de guarda cumprido ({inp.anos_desde_ultimo_registro} anos >= "
            f"{guarda_anos} anos — Lei nº 13.787/2018, art. 6º). O descarte/eliminação pode ter "
            "ocorrido regularmente; contudo, se o arquivo ainda existir, o acesso ao titular "
            "ou autorizado permanece assegurado."
        )

    if acesso_garantido:
        if prazo_lgpd_excedido:
            alertas.append(
                f"Prazo legal da LGPD excedido ({inp.dias_corridos_desde_pedido} dias > "
                f"{lgpd_dias} dias para declaração completa — LGPD art. 19, II; formato "
                "simplificado deve ser imediato)."
            )
        else:
            criterios.append(
                f"Pedido dentro do prazo legal da LGPD para declaração completa "
                f"({inp.dias_corridos_desde_pedido}/{lgpd_dias} dias — art. 19, II; "
                "formato simplificado é imediato)."
            )

    if inp.retencao_por_inadimplencia:
        alertas.append(
            "RECUSA GRAVE: é vedada a retenção de prontuário, laudos ou exames por dívida "
            "ou inadimplência financeira do paciente."
        )

    if inp.houve_recusa_ou_cobranca_abusiva:
        alertas.append(
            "Recusa injustificada ou cobrança abusiva é irregular: admite-se apenas ressarcimento "
            "de custo razoável de reprodução em cópia física, nunca cobrança impeditiva ou "
            "bloqueio da via digital."
        )

    status: StatusAcessoProntuario
    if not acesso_garantido:
        status = "negado_sigilo"
        resumo = (
            "Acesso negado por proteção de sigilo médico e LGPD: terceiro sem procuração ou "
            "vínculo legal não pode obter cópia de prontuário alheio."
        )
        passos.extend(
            [
                "Somente o titular, representante legal com procuração/vínculo formal ou "
                "sucessores legais (em caso de óbito) podem solicitar cópia do prontuário.",
                "Regularize eventual procuração com poderes específicos antes de renovar o pedido "
                "diretamente à instituição (não envie documentos por canais públicos).",
            ]
        )
    else:
        if inp.retencao_por_inadimplencia or inp.houve_recusa_ou_cobranca_abusiva:
            status = "recusa_irregular"
            if inp.retencao_por_inadimplencia:
                resumo = (
                    "Recusa irregular grave: é vedada a retenção de prontuário ou exames por "
                    "inadimplência. Exija entrega formal com protocolo."
                )
            else:
                resumo = (
                    "Recusa ou cobrança abusiva irregular: o acesso ao prontuário é direito "
                    "assegurado (admite-se apenas custo razoável de cópia física, sem bloquear "
                    "a via digital)."
                )
        elif prazo_lgpd_excedido:
            status = "prazo_excedido"
            resumo = (
                f"Prazo legal da LGPD excedido ({inp.dias_corridos_desde_pedido} dias > "
                f"{lgpd_dias} dias para declaração completa — art. 19, II). "
                "Solicite resposta imediata com protocolo."
            )
        elif not dentro_prazo_guarda:
            status = "fora_prazo_guarda"
            resumo = (
                f"Prazo mínimo obrigatório de guarda de {guarda_anos} anos cumprido "
                "(Lei nº 13.787/2018, art. 6º): eliminação pode ter ocorrido, mas se o registro "
                "ainda existir o acesso permanece garantido."
            )
        else:
            status = "direito_assegurado"
            resumo = (
                f"Direito de acesso ao prontuário assegurado (guarda mínima de {guarda_anos} anos "
                f"pela Lei nº 13.787/2018; resposta completa em até {lgpd_dias} dias pela LGPD, "
                "art. 19, II)."
            )

        passos.append(
            "Formalize o pedido por escrito ao setor de prontuários/SAME ou ao Encarregado de "
            "Dados (DPO) da unidade, guardando o número de protocolo e a data da solicitação."
        )
        if inp.tipo_servico == "sus_publico":
            passos.append(
                f"Em caso de atraso ou negativa no SUS, registre reclamação na Ouvidoria da "
                f"unidade e no Disque Saúde / OuvSUS {params.falta_sus.ouvidoria_sus_telefone}."
            )
        else:
            passos.append(
                "Em clínica ou hospital privado, registre reclamação na Ouvidoria da instituição "
                "e no Procon (em especial diante de cobrança abusiva ou retenção por dívida)."
            )
        passos.extend(
            [
                "Diante de recusa injustificada ou impedimento ético, protocole denúncia no "
                "Conselho Regional de Medicina (CRM) da UF com cópia do protocolo do pedido.",
                "Em descumprimento dos prazos ou direitos do titular pela LGPD, registre demanda "
                "junto à Autoridade Nacional de Proteção de Dados (ANPD).",
                "Persistindo a recusa ou demora relevante, procure a Defensoria Pública (DPE/DPU) "
                "ou o Ministério Público para garantia do acesso.",
            ]
        )

    citacoes = [_CIT_LEI_13787, _CIT_LGPD, _CIT_CFM]
    if inp.tipo_servico == "sus_publico":
        citacoes.append(
            LegalCitation(
                norma="Lei nº 13.460/2017",
                dispositivo="Art. 16 — Ouvidoria-Geral do SUS (Disque 136)",
                url_oficial=(
                    "https://www.gov.br/pt-br/servicos/"
                    "cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
                ),
                resumo="Canal oficial de reclamação, acompanhamento e resposta ao usuário do SUS.",
            )
        )

    return AcessoProntuarioResult(
        status=status,
        acesso_garantido=acesso_garantido,
        guarda_minima_anos=guarda_anos,
        dentro_prazo_guarda=dentro_prazo_guarda,
        lgpd_prazo_dias=lgpd_dias,
        prazo_lgpd_excedido=prazo_lgpd_excedido,
        criterios_atendidos=criterios,
        alertas=alertas,
        passos_praticos=passos,
        resumo=resumo,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_acesso_prontuario"]
