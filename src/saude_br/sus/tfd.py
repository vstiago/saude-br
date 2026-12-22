"""Motor determinístico para elegibilidade ao TFD no SUS (PRC SAES/MS nº 1/2022)."""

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
    """Avalia elegibilidade administrativa ao TFD (PRC SAES/MS nº 1/2022, Cap. II)."""
    params = load_params(competencia, reference_date=reference_date)
    tfd = params.tfd
    dist_min_km = tfd.distancia_minima_km
    dist_str = _format_distancia_km(inp.distancia_km)
    distancia_atendida = inp.distancia_km >= Decimal(dist_min_km)

    criterios: list[str] = []
    pendencias: list[str] = []
    alertas: list[str] = []

    if distancia_atendida:
        criterios.append(
            f"Distância informada ({dist_str} km) atende ao mínimo legal de {dist_min_km} km "
            "(PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 5º)."
        )
    else:
        pendencias.append(
            f"Distância informada ({dist_str} km) inferior ao mínimo legal de {dist_min_km} km "
            f"(vedado TFD para deslocamentos menores que {dist_min_km} km pela PRC SAES/MS "
            "nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )
        alertas.append(
            f"Exceções para distâncias inferiores a {dist_min_km} km podem existir em normas "
            "municipais/estaduais, pactuação regional (transporte sanitário eletivo — Resolução "
            "CIT nº 13/2017) ou via Defensoria Pública (DPE/MP)."
        )

    if inp.deslocamento_regiao_metropolitana:
        pendencias.append(
            "Deslocamento em região metropolitana não é coberto pelo TFD federal "
            "(PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 5º)."
        )
        alertas.append(
            "Para deslocamentos dentro de regiões metropolitanas, verifique o transporte "
            "sanitário eletivo municipal/regional pactuado junto à SMS/SES "
            "(Resolução CIT nº 13/2017)."
        )
    else:
        criterios.append(
            "Deslocamento fora de região metropolitana (PRC SAES/MS nº 1/2022, art. 135, § 5º; "
            "origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )

    if inp.atendimento_em_unidade_sus_ou_conveniada:
        criterios.append(
            "Atendimento previsto em unidade da rede pública SUS ou conveniada/contratada "
            "(PRC SAES/MS nº 1/2022, art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 2º)."
        )
    else:
        pendencias.append(
            "Atendimento particular fora da rede SUS/conveniada/contratada não é coberto pelo "
            "TFD (PRC SAES/MS nº 1/2022, art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, "
            "art. 1º, § 2º)."
        )

    if inp.meios_tratamento_esgotados_municipio_origem:
        criterios.append(
            "Meios de tratamento esgotados no município de origem (PRC SAES/MS nº 1/2022, "
            "art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º)."
        )
    else:
        pendencias.append(
            "TFD exige esgotamento prévio de todos os meios de tratamento na rede do "
            "município de origem (PRC SAES/MS nº 1/2022, art. 135, § 1º; origem: "
            "Portaria SAS/MS nº 55/1999, art. 1º, § 1º)."
        )

    if inp.possui_agendamento_ou_referencia_sus:
        criterios.append("Agendamento ou referência formal em unidade SUS de destino confirmado.")
    else:
        pendencias.append(
            "Apresentar comprovante de agendamento ou encaminhamento/referência formal da "
            "rede SUS na unidade de destino."
        )

    criterios_materiais_ok = (
        inp.atendimento_em_unidade_sus_ou_conveniada
        and not inp.deslocamento_regiao_metropolitana
        and distancia_atendida
        and inp.meios_tratamento_esgotados_municipio_origem
    )
    acompanhante_elegivel = (
        criterios_materiais_ok
        and inp.necessita_acompanhante
        and inp.possui_justificativa_medica_acompanhante
    )
    if inp.necessita_acompanhante:
        if inp.possui_justificativa_medica_acompanhante:
            if criterios_materiais_ok:
                criterios.append(
                    "Acompanhante elegível: necessidade informada com indicação médica da "
                    "impossibilidade de deslocamento desacompanhado (Portaria SAS/MS nº 55/1999, "
                    "art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)."
                )
            else:
                criterios.append(
                    "Indicação médica para acompanhante informada (análise condicionada ao "
                    "atendimento dos critérios principais do TFD — Portaria SAS/MS nº 55/1999, "
                    "art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)."
                )
        else:
            pendencias.append(
                "Acompanhante sem justificativa médica: a Portaria SAS/MS nº 55/1999, art. 7º "
                "(consolidada na PRC SAES/MS nº 1/2022, Capítulo II) exige indicação médica "
                "esclarecendo a impossibilidade de viajar desacompanhado."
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
            "Modal aéreo no TFD exige justificativa médica estrita e análise/autorização "
            "rigorosa prévia do gestor estadual (PRC SAES/MS nº 1/2022, art. 138, "
            "parágrafo único; origem: Portaria SAS/MS nº 55/1999, art. 4º)."
        )

    alertas.append(
        "Nota normativa: a Lei nº 15.390/2026 incorporou o TFD à Lei nº 8.080/1990 em transição "
        f"para 2027, mantendo a vedação para deslocamentos inferiores a {dist_min_km} km e em "
        "regiões metropolitanas."
    )

    beneficios: list[str] = []
    if criterios_materiais_ok:
        if inp.modal_transporte_indicado == "terrestre":
            beneficios.append(
                "Transporte de ida e volta (modal terrestre — passagens ou veículo sanitário "
                "pactuado; PRC SAES/MS nº 1/2022, art. 138; origem: Portaria SAS/MS nº 55/1999, "
                "art. 4º)."
            )
        elif inp.modal_transporte_indicado == "fluvial":
            beneficios.append(
                "Transporte de ida e volta (modal fluvial — passagens ou embarcação pactuada; "
                "PRC SAES/MS nº 1/2022, art. 138; origem: Portaria SAS/MS nº 55/1999, art. 4º)."
            )
        else:
            beneficios.append(
                "Transporte de ida e volta (modal aéreo — sujeito a análise rigorosa, "
                "justificativa médica estrita e autorização prévia estadual; PRC SAES/MS "
                "nº 1/2022, art. 138, parágrafo único; origem: Portaria SAS/MS nº 55/1999, "
                "art. 4º)."
            )
        if inp.necessita_pernoite:
            beneficios.append(
                "Ajuda de custo para alimentação (regime com pernoite, vedada diária para "
                "paciente internado/hospitalizado — PRC SAES/MS nº 1/2022, art. 135, § 4º e "
                "art. 138; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 4º e art. 4º)."
            )
            beneficios.append(
                "Ajuda de custo para pernoite/hospedagem (vedada diária para paciente "
                "internado/hospitalizado — PRC SAES/MS nº 1/2022, art. 135, § 4º e art. 138; "
                "origem: Portaria SAS/MS nº 55/1999, art. 1º, § 4º e art. 4º)."
            )
        else:
            beneficios.append(
                "Ajuda de custo para alimentação (regime bate-volta, apenas passagem e "
                "alimentação sem pernoite — PRC SAES/MS nº 1/2022, art. 142)."
            )
        if acompanhante_elegivel:
            ext_pernoite = " e pernoite" if inp.necessita_pernoite else ""
            beneficios.append(
                f"Extensão dos benefícios de transporte, alimentação{ext_pernoite} para 1 "
                "acompanhante (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na "
                "PRC SAES/MS nº 1/2022, Capítulo II)."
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
            "(Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, "
            "Capítulo II)"
        )
    if inp.modal_transporte_indicado == "aereo":
        documentos.append(
            "Autorização prévia da comissão/gestor estadual e justificativa médica específica "
            "para modal aéreo (PRC SAES/MS nº 1/2022, art. 138, parágrafo único)"
        )

    status: SusStatus
    if not inp.atendimento_em_unidade_sus_ou_conveniada:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            "Solicitação fora dos critérios do TFD: o programa cobre apenas atendimento em "
            "unidade da rede pública SUS ou conveniada/contratada (PRC SAES/MS nº 1/2022, "
            "art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 2º)."
        )
    elif inp.deslocamento_regiao_metropolitana:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            "Solicitação fora dos critérios do TFD: é vedado o pagamento de TFD em deslocamentos "
            "dentro de regiões metropolitanas (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: "
            "Portaria SAS/MS nº 55/1999, art. 1º, § 5º). Verifique transporte sanitário eletivo "
            "municipal/regional (Resolução CIT nº 13/2017)."
        )
    elif not distancia_atendida:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            f"Solicitação fora do critério geral de distância do TFD ({dist_str} km; "
            f"vedados deslocamentos < {dist_min_km} km pela PRC SAES/MS nº 1/2022, "
            "art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )
    elif not inp.meios_tratamento_esgotados_municipio_origem:
        status = "fora_do_elenco_ou_criterio"
        elegivel = False
        resumo = (
            "Solicitação fora dos critérios do TFD: é necessário esgotar os meios de "
            "tratamento disponíveis no município de origem (PRC SAES/MS nº 1/2022, "
            "art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º)."
        )
    elif not inp.possui_agendamento_ou_referencia_sus:
        status = "requer_documentacao"
        elegivel = False
        resumo = (
            f"Requisitos materiais do TFD atendidos ({dist_str} km >= {dist_min_km} km), "
            "mas há pendência documental: apresente agendamento ou referência formal da rede SUS."
        )
    elif inp.necessita_acompanhante and not inp.possui_justificativa_medica_acompanhante:
        status = "direito_configurado"
        elegivel = True
        resumo = (
            f"Paciente elegível ao TFD ({dist_str} km >= {dist_min_km} km; modal "
            f"{inp.modal_transporte_indicado}), porém a extensão ao acompanhante depende de "
            "justificativa médica (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na "
            "PRC SAES/MS nº 1/2022, Capítulo II)."
        )
    else:
        status = "direito_configurado"
        elegivel = True
        comp_txt = " com acompanhante elegível" if acompanhante_elegivel else ""
        resumo = (
            f"Elegível ao TFD no SUS ({dist_str} km >= {dist_min_km} km; modal "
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
            norma="PRC SAES/MS nº 1/2022 (origem: Portaria SAS/MS nº 55/1999)",
            dispositivo=(
                f"Capítulo II, arts. 135 (§§ 1º, 2º, 4º e 5º), 138 e 142 "
                f"(distância >= {dist_min_km} km e vedação em região metropolitana); "
                "Portaria SAS/MS nº 55/1999, art. 7º (acompanhante)"
            ),
            url_oficial=_URL_PORTARIA_55,
            resumo=(
                "Consolida as regras federais do Tratamento Fora de Domicílio (TFD) no SUS: "
                "esgotamento de meios na origem, atendimento exclusivo na rede SUS/conveniada, "
                "vedação para deslocamentos inferiores ao mínimo ou em regiões metropolitanas, "
                "despesas de transporte/alimentação/pernoite, vedação de diária para paciente "
                "internado e acompanhante com indicação médica."
            ),
        ),
        LegalCitation(
            norma="CF/1988, Lei nº 8.080/1990 e Lei nº 15.390/2026",
            dispositivo=(
                "CF/1988, art. 196; Lei nº 8.080/1990 (diretrizes de integralidade e "
                "regionalização; incorporação do TFD pela Lei nº 15.390/2026)"
            ),
            url_oficial=_URL_LEI_8080,
            resumo=(
                "Assegura acesso universal e integral à assistência à saúde mediante "
                "pactuação intermunicipal e interestadual, com incorporação legal do TFD em "
                "transição para 2027."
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
