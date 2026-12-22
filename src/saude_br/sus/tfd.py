"""Motor determinístico para elegibilidade ao TFD no SUS (Portaria SAS/MS nº 55/1999)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from saude_br.core.citations import ActionStep, LegalCitation
from saude_br.core.params import load_params
from saude_br.sus.models import (
    AvaliarTfdSusInput,
    AvaliarTfdSusResult,
    SusStatus,
)

_URL_PORTARIA_55 = "https://bvsms.saude.gov.br/bvs/saudelegis/sas/1999/prt0055_24_02_1999.html"
_URL_LEI_8080 = "https://www.planalto.gov.br/ccivil_03/leis/l8080.htm"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)
_URL_DPE = "https://www.gov.br/pt-br/servicos/obter-assistencia-juridica-gratuita"


def _format_distancia_km(value: Decimal) -> str:
    """Formata distância em km sem arredondar (mínimo 2 casas, sem zeros excedentes)."""
    if value == 0:
        return "0.00"
    raw = format(value, "f")
    if "." in raw:
        int_part, frac_part = raw.split(".", 1)
        frac_part = frac_part.rstrip("0")
    else:
        int_part, frac_part = raw, ""
    int_part = int_part.lstrip("0") or "0"
    if len(frac_part) < 2:
        frac_part = frac_part.ljust(2, "0")
    return f"{int_part}.{frac_part}"


def avaliar_tfd_sus(
    inp: AvaliarTfdSusInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AvaliarTfdSusResult:
    """Avalia elegibilidade administrativa ao TFD (Portaria SAS/MS nº 55/1999)."""
    params = load_params(competencia, reference_date=reference_date)
    tfd = params.tfd
    dist_min_km = tfd.distancia_minima_km
    dist_str = _format_distancia_km(inp.distancia_km)
    distancia_atendida = inp.distancia_km > Decimal(dist_min_km)

    criterios: list[str] = []
    pendencias: list[str] = []
    alertas: list[str] = []

    if distancia_atendida:
        criterios.append(
            f"Distância informada ({dist_str} km) superior ao mínimo legal de "
            f"{dist_min_km} km (Portaria SAS/MS nº 55/1999, art. 1º, § 1º)."
        )
    else:
        pendencias.append(
            f"Distância informada ({dist_str} km) não supera o mínimo legal de {dist_min_km} km "
            f"(exige-se estritamente > {dist_min_km} km pela Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 1º)."
        )
        alertas.append(
            "Exceções para distâncias iguais ou inferiores a 50 km podem existir em normas "
            "municipais/estaduais, pactuação regional ou via Defensoria Pública (DPE/MP)."
        )

    if inp.atendimento_em_unidade_sus_ou_conveniada:
        criterios.append(
            "Atendimento previsto em unidade da rede pública SUS ou conveniada/contratada "
            "(Portaria SAS/MS nº 55/1999)."
        )
    else:
        pendencias.append(
            "Atendimento particular fora da rede SUS/conveniada não é coberto pelo TFD "
            "(Portaria SAS/MS nº 55/1999, art. 1º)."
        )

    if inp.meios_tratamento_esgotados_municipio_origem:
        criterios.append(
            "Meios de tratamento esgotados no município de origem "
            "(Portaria SAS/MS nº 55/1999, art. 1º)."
        )
    else:
        pendencias.append(
            "TFD exige esgotamento prévio de todos os meios de tratamento na rede do "
            "município de origem (Portaria SAS/MS nº 55/1999, art. 1º)."
        )

    if inp.possui_agendamento_ou_referencia_sus:
        criterios.append("Agendamento ou referência formal em unidade SUS de destino confirmado.")
    else:
        pendencias.append(
            "Apresentar comprovante de agendamento ou encaminhamento/referência formal da "
            "rede SUS na unidade de destino."
        )

    acompanhante_elegivel = (
        inp.necessita_acompanhante and inp.possui_justificativa_medica_acompanhante
    )
    if inp.necessita_acompanhante:
        if inp.possui_justificativa_medica_acompanhante:
            criterios.append(
                "Acompanhante elegível: necessidade informada com justificativa médica da "
                "impossibilidade de deslocamento desacompanhado (Portaria SAS/MS nº 55/1999, "
                "art. 7º)."
            )
        else:
            pendencias.append(
                "Acompanhante sem justificativa médica: a Portaria SAS/MS nº 55/1999 (art. 7º) "
                "exige indicação médica da impossibilidade de viagem desacompanhada."
            )
            alertas.append(
                "Atenção: crianças/adolescentes (ECA), pessoas idosas (60+ anos) e pessoas com "
                "deficiência possuem proteção legal reforçada para acompanhante; solicite o "
                "registro expresso no laudo TFD."
            )
    elif inp.possui_justificativa_medica_acompanhante:
        alertas.append(
            "Justificativa médica para acompanhante informada, mas a indicação de necessidade "
            "de acompanhante está desmarcada."
        )

    if inp.modal_transporte_indicado == "aereo":
        alertas.append(
            "Modal aéreo no TFD exige justificativa médica estrita e autorização prévia da "
            "comissão/gestor estadual (Portaria SAS/MS nº 55/1999)."
        )

    criterios_materiais_ok = (
        inp.atendimento_em_unidade_sus_ou_conveniada
        and distancia_atendida
        and inp.meios_tratamento_esgotados_municipio_origem
    )

    beneficios: list[str] = []
    if criterios_materiais_ok:
        if inp.modal_transporte_indicado == "terrestre":
            beneficios.append(
                "Transporte de ida e volta (modal terrestre — passagens ou veículo sanitário "
                "pactuado)."
            )
        elif inp.modal_transporte_indicado == "fluvial":
            beneficios.append(
                "Transporte de ida e volta (modal fluvial — passagens ou embarcação pactuada)."
            )
        else:
            beneficios.append(
                "Transporte de ida e volta (modal aéreo — sujeito a justificativa médica "
                "estrita e autorização prévia estadual/comissão)."
            )
        if inp.necessita_pernoite:
            beneficios.append(
                "Ajuda de custo para alimentação (regime com pernoite, conforme tabela "
                "municipal/estadual pactuada)."
            )
            beneficios.append(
                "Ajuda de custo para pernoite/hospedagem (conforme tabela municipal/estadual "
                "pactuada)."
            )
        else:
            beneficios.append(
                "Ajuda de custo para alimentação (regime bate-volta, sem pernoite, conforme "
                "tabela municipal/estadual pactuada)."
            )
        if acompanhante_elegivel:
            ext_pernoite = " e pernoite" if inp.necessita_pernoite else ""
            beneficios.append(
                f"Extensão dos benefícios de transporte, alimentação{ext_pernoite} para 1 "
                "acompanhante (Portaria SAS/MS nº 55/1999, art. 7º)."
            )

    documentos: list[str] = [
        "Laudo / formulário TFD preenchido e assinado pelo médico da rede SUS",
        "Comprovante de agendamento ou referência formal na unidade SUS de destino",
        (
            "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde "
            "(apresentar apenas presencialmente na SMS/SES)"
        ),
        (
            "Comprovante de residência no município de origem "
            "(apresentar apenas presencialmente na SMS/SES)"
        ),
    ]
    if inp.necessita_acompanhante:
        documentos.append(
            "Justificativa médica atestando a impossibilidade de deslocamento sem acompanhante "
            "(Portaria SAS/MS nº 55/1999, art. 7º)"
        )
    if inp.modal_transporte_indicado == "aereo":
        documentos.append(
            "Autorização prévia da comissão/gestor estadual e justificativa médica específica "
            "para modal aéreo"
        )

    status: SusStatus
    if not inp.atendimento_em_unidade_sus_ou_conveniada:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            "Solicitação fora dos critérios do TFD: o programa cobre apenas atendimento em "
            "unidade da rede pública SUS ou conveniada (Portaria SAS/MS nº 55/1999)."
        )
    elif not distancia_atendida:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            f"Solicitação fora do critério geral de distância do TFD ({dist_str} km; "
            f"exige-se estritamente > {dist_min_km} km pela Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 1º)."
        )
    elif not inp.meios_tratamento_esgotados_municipio_origem:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            "Solicitação fora dos critérios do TFD: é necessário esgotar os meios de "
            "tratamento disponíveis no município de origem (Portaria SAS/MS nº 55/1999, art. 1º)."
        )
    elif not inp.possui_agendamento_ou_referencia_sus:
        status = "requer_documentacao"
        elegivel = False
        resumo = (
            f"Requisitos materiais do TFD atendidos ({dist_str} km > {dist_min_km} km), "
            "mas há pendência documental: apresente agendamento ou referência formal da rede SUS."
        )
    elif inp.necessita_acompanhante and not inp.possui_justificativa_medica_acompanhante:
        status = "direito_configurado"
        elegivel = True
        resumo = (
            f"Paciente elegível ao TFD ({dist_str} km > {dist_min_km} km; modal "
            f"{inp.modal_transporte_indicado}), porém a extensão ao acompanhante depende de "
            "justificativa médica (art. 7º)."
        )
    else:
        status = "direito_configurado"
        elegivel = True
        comp_txt = " com acompanhante elegível" if acompanhante_elegivel else ""
        resumo = (
            f"Elegível ao TFD no SUS ({dist_str} km > {dist_min_km} km; modal "
            f"{inp.modal_transporte_indicado}{comp_txt})."
        )

    passos = [
        ActionStep(
            ordem=1,
            canal="Secretaria Municipal ou Estadual de Saúde (SMS/SES — setor TFD)",
            acao=(
                "Solicitar abertura do processo de TFD antes da viagem com laudo médico e "
                "agendamento na rede SUS, exigindo protocolo escrito."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PORTARIA_55,
        ),
        ActionStep(
            ordem=2,
            canal=f"Ouvidoria-Geral do SUS — Disque {tfd.ouvidoria_sus_telefone}",
            acao=(
                "Em caso de negativa, demora injustificada ou ausência de transporte/ajuda "
                "de custo, registrar manifestação formal com número de protocolo."
            ),
            documentos_sugeridos=["Protocolo da SMS/SES", "Comprovante do agendamento SUS"],
            url_oficial=_URL_OUVSUS,
        ),
        ActionStep(
            ordem=3,
            canal="Defensoria Pública (DPE/DPU) ou Ministério Público",
            acao=(
                "Havendo risco à continuidade do tratamento, negativa de acompanhante protegido "
                "por lei ou necessidade de exceção regional, buscar orientação jurídica gratuita."
            ),
            documentos_sugeridos=[
                "Negativa escrita ou protocolo do Disque 136",
                "Laudo médico TFD e comprovante de agendamento",
            ],
            url_oficial=_URL_DPE,
        ),
    ]

    citacoes = [
        LegalCitation(
            norma="Portaria SAS/MS nº 55/1999",
            dispositivo="Art. 1º, § 1º (distância > 50 km) e art. 7º (acompanhante)",
            url_oficial=_URL_PORTARIA_55,
            resumo=(
                "Regulamenta o Tratamento Fora de Domicílio (TFD) no SUS: transporte, "
                "alimentação, pernoite e extensão a acompanhante com justificativa médica."
            ),
        ),
        LegalCitation(
            norma="CF/1988 e Lei nº 8.080/1990",
            dispositivo="CF/1988, art. 196; diretrizes de integralidade e regionalização do SUS",
            url_oficial=_URL_LEI_8080,
            resumo=(
                "Assegura acesso universal e integral à assistência à saúde mediante "
                "pactuação intermunicipal e interestadual."
            ),
        ),
        LegalCitation(
            norma="Lei nº 13.460/2017",
            dispositivo="Art. 16 — Ouvidoria-Geral do SUS (Disque 136)",
            url_oficial=_URL_OUVSUS,
            resumo="Garante canal oficial de reclamação, acompanhamento e resposta ao usuário.",
        ),
    ]

    return AvaliarTfdSusResult(
        status=status,
        elegivel=elegivel,
        distancia_km=dist_str,
        distancia_minima_km=dist_min_km,
        distancia_atendida=distancia_atendida,
        acompanhante_elegivel=acompanhante_elegivel,
        beneficios_previstos=beneficios,
        documentos_exigidos=documentos,
        criterios_atendidos=criterios,
        pendencias=pendencias,
        alertas=alertas,
        resumo=resumo,
        passos_praticos=passos,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_tfd_sus"]
