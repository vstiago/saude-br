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

_URL_PRC_SAES_1_2022 = (
    "https://www.in.gov.br/en/web/dou/-/"
    "portaria-de-consolidacao-n-1-de-22-de-fevereiro-de-2022-389846459"
)
_URL_LEI_15390_2026 = "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2026/lei/l15390.htm"
_URL_RESOLUCAO_CIT_1_2021 = (
    "https://www.gov.br/saude/pt-br/acesso-a-informacao/gestao-do-sus/"
    "articulacao-interfederativa/cit/resolucoes/2021/"
    "resolucao-consolidacao-cit-01-2021.pdf"
)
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
    ouvidoria_tel = tfd.ouvidoria_sus_telefone
    dist_str = _format_distancia_km(inp.distancia_km)
    distancia_atendida = inp.distancia_km >= Decimal(dist_min_km)

    rede_sus_ok = (
        not tfd.exige_atendimento_rede_sus
    ) or inp.atendimento_em_unidade_sus_ou_conveniada
    meios_ok = (
        not tfd.exige_esgotamento_meios_origem
    ) or inp.meios_tratamento_esgotados_municipio_origem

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
            "CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021) ou via Defensoria "
            "Pública (DPE/MP)."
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
            "(Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021)."
        )
    else:
        criterios.append(
            "Deslocamento fora de região metropolitana (PRC SAES/MS nº 1/2022, art. 135, § 5º; "
            "origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )

    if not tfd.exige_atendimento_rede_sus:
        criterios.append(
            "Exigência de atendimento exclusivo em rede SUS/conveniada flexibilizada pelos "
            "parâmetros da competência."
        )
    elif inp.atendimento_em_unidade_sus_ou_conveniada:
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

    if not tfd.exige_esgotamento_meios_origem:
        criterios.append(
            "Exigência de esgotamento prévio de meios no município de origem flexibilizada "
            "pelos parâmetros da competência."
        )
    elif inp.meios_tratamento_esgotados_municipio_origem:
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
        rede_sus_ok
        and not inp.deslocamento_regiao_metropolitana
        and distancia_atendida
        and meios_ok
    )
    elegivel = criterios_materiais_ok and inp.possui_agendamento_ou_referencia_sus
    acompanhante_elegivel = (
        elegivel and inp.necessita_acompanhante and inp.possui_justificativa_medica_acompanhante
    )

    if criterios_materiais_ok:
        if inp.necessita_acompanhante:
            if inp.possui_justificativa_medica_acompanhante:
                if elegivel:
                    criterios.append(
                        "Acompanhante elegível: necessidade informada com indicação médica da "
                        "impossibilidade de deslocamento desacompanhado (Portaria SAS/MS "
                        "nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)."
                    )
                else:
                    criterios.append(
                        "Indicação médica para acompanhante informada (análise condicionada à "
                        "regularização do agendamento/referência SUS — Portaria SAS/MS nº 55/1999, "
                        "art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)."
                    )
            else:
                pendencias.append(
                    "Acompanhante sem justificativa médica: a Portaria SAS/MS nº 55/1999, art. 7º "
                    "(consolidada na PRC SAES/MS nº 1/2022, Capítulo II) exige indicação médica "
                    "esclarecendo a impossibilidade de viajar desacompanhado."
                )
                alertas.append(
                    "Atenção: crianças/adolescentes (ECA), pessoas idosas (60+ anos) e pessoas "
                    "com deficiência possuem proteção legal reforçada para acompanhante; solicite "
                    "o registro expresso no laudo TFD."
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
        "Nota normativa: a Lei nº 15.390/2026 (DOU 16/04/2026, vigência em 16/04/2027) incorpora "
        "o TFD à Lei nº 8.080/1990 (arts. 19-X e 19-Y), mantendo a vedação para deslocamentos "
        f"inferiores a {dist_min_km} km e dentro da mesma região metropolitana "
        "(art. 19-X, § 5º)."
    )

    beneficios: list[str] = []
    if elegivel:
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

    if criterios_materiais_ok:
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
    elif inp.deslocamento_regiao_metropolitana or not distancia_atendida:
        documentos = [
            "Comprovante de agendamento ou encaminhamento da rede SUS",
            (
                "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde "
                "(apresentar apenas presencialmente na SMS/SES)"
            ),
            (
                "Comprovante de residência no município de origem "
                "(apresentar apenas presencialmente na SMS/SES)"
            ),
        ]
    else:
        documentos = [
            "Encaminhamento ou avaliação médica da rede pública SUS",
            (
                "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde "
                "(apresentar apenas presencialmente na SMS/SES)"
            ),
            (
                "Comprovante de residência no município de origem "
                "(apresentar apenas presencialmente na SMS/SES)"
            ),
        ]

    status: SusStatus
    if not rede_sus_ok:
        status = "fora_do_elenco_ou_criterio"
        resumo = (
            "Solicitação fora dos critérios do TFD: o programa cobre apenas atendimento em "
            "unidade da rede pública SUS ou conveniada/contratada (PRC SAES/MS nº 1/2022, "
            "art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 2º)."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Unidade Básica de Saúde (UBS) ou Central de Regulação Municipal (SMS)",
            acao=(
                "Para acesso ao TFD, solicite encaminhamento e atendimento pela rede pública "
                "SUS ou conveniada/contratada antes de requerer o benefício."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PRC_SAES_1_2022,
        )
    elif inp.deslocamento_regiao_metropolitana:
        status = "fora_do_elenco_ou_criterio"
        resumo = (
            "Solicitação fora dos critérios do TFD: é vedado o pagamento de TFD em deslocamentos "
            "dentro de regiões metropolitanas (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: "
            "Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal de Saúde (SMS — Transporte Sanitário Eletivo)",
            acao=(
                "Verificar disponibilidade de transporte sanitário eletivo municipal/regional "
                "(Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021) ou "
                "pactuação local, já que não se enquadra no TFD federal."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_RESOLUCAO_CIT_1_2021,
        )
    elif not distancia_atendida:
        status = "fora_do_elenco_ou_criterio"
        resumo = (
            f"Solicitação fora do critério geral de distância do TFD ({dist_str} km; "
            f"vedados deslocamentos < {dist_min_km} km pela PRC SAES/MS nº 1/2022, "
            "art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º)."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal de Saúde (SMS — Transporte Sanitário Eletivo)",
            acao=(
                "Verificar disponibilidade de transporte sanitário eletivo municipal/regional "
                "(Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021) ou "
                "norma local para deslocamentos inferiores ao mínimo federal."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_RESOLUCAO_CIT_1_2021,
        )
    elif not meios_ok:
        status = "fora_do_elenco_ou_criterio"
        resumo = (
            "Solicitação fora dos critérios do TFD: é necessário esgotar os meios de "
            "tratamento disponíveis no município de origem (PRC SAES/MS nº 1/2022, "
            "art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º)."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal de Saúde (SMS — Regulação Municipal)",
            acao=(
                "Confirmar na rede municipal se há oferta do tratamento no próprio município "
                "ou obter declaração de esgotamento dos meios locais antes de solicitar TFD."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PRC_SAES_1_2022,
        )
    elif not inp.possui_agendamento_ou_referencia_sus:
        status = "requer_documentacao"
        resumo = (
            f"Requisitos materiais do TFD atendidos ({dist_str} km >= {dist_min_km} km), "
            "mas há pendência documental: apresente agendamento ou referência formal da rede SUS "
            "antes de confirmar elegibilidade e benefícios."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal ou Estadual de Saúde (SMS/SES — setor TFD)",
            acao=(
                "Obter primeiro o comprovante de agendamento ou referência formal na rede SUS "
                "e, em seguida, solicitar abertura do processo de TFD exigindo protocolo escrito."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PRC_SAES_1_2022,
        )
    elif inp.necessita_acompanhante and not inp.possui_justificativa_medica_acompanhante:
        status = "direito_configurado"
        resumo = (
            f"Paciente elegível ao TFD ({dist_str} km >= {dist_min_km} km; modal "
            f"{inp.modal_transporte_indicado}), porém a extensão ao acompanhante depende de "
            "justificativa médica (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na "
            "PRC SAES/MS nº 1/2022, Capítulo II)."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal ou Estadual de Saúde (SMS/SES — setor TFD)",
            acao=(
                "Solicitar abertura do processo de TFD antes da viagem com laudo médico e "
                "agendamento na rede SUS, exigindo protocolo escrito."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PRC_SAES_1_2022,
        )
    else:
        status = "direito_configurado"
        comp_txt = " com acompanhante elegível" if acompanhante_elegivel else ""
        resumo = (
            f"Elegível ao TFD no SUS ({dist_str} km >= {dist_min_km} km; modal "
            f"{inp.modal_transporte_indicado}{comp_txt})."
        )
        passo_1 = ActionStep(
            ordem=1,
            canal="Secretaria Municipal ou Estadual de Saúde (SMS/SES — setor TFD)",
            acao=(
                "Solicitar abertura do processo de TFD antes da viagem com laudo médico e "
                "agendamento na rede SUS, exigindo protocolo escrito."
            ),
            documentos_sugeridos=documentos,
            url_oficial=_URL_PRC_SAES_1_2022,
        )

    doc_dpe_laudo = (
        "Laudo médico TFD e comprovante de agendamento"
        if criterios_materiais_ok
        else "Encaminhamento/laudo médico e comprovante de agendamento"
    )
    passos = [
        passo_1,
        ActionStep(
            ordem=2,
            canal=f"Ouvidoria-Geral do SUS — Disque {ouvidoria_tel}",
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
                f"Negativa escrita ou protocolo do Disque {ouvidoria_tel}",
                doc_dpe_laudo,
            ],
            url_oficial=_URL_DPE,
        ),
    ]

    citacoes = [
        LegalCitation(
            norma="PRC SAES/MS nº 1/2022 (origem: Portaria SAS/MS nº 55/1999)",
            dispositivo=(
                f"Capítulo II, arts. 135 (§§ 1º, 2º, 4º e 5º), 138 (e parágrafo único) e 142 "
                f"(distância >= {dist_min_km} km e vedação em região metropolitana); "
                "Portaria SAS/MS nº 55/1999, art. 7º (acompanhante)"
            ),
            url_oficial=_URL_PRC_SAES_1_2022,
            resumo=(
                "Consolida as regras federais do Tratamento Fora de Domicílio (TFD) no SUS: "
                "esgotamento de meios na origem, atendimento exclusivo na rede SUS/conveniada, "
                "vedação para deslocamentos inferiores ao mínimo ou em regiões metropolitanas, "
                "despesas de transporte/alimentação/pernoite, vedação de diária para paciente "
                "internado, regime bate-volta (art. 142) e acompanhante com indicação médica."
            ),
        ),
        LegalCitation(
            norma="Lei nº 15.390/2026 (altera Lei nº 8.080/1990)",
            dispositivo=(
                f"Capítulo IX, arts. 19-X (esp. § 5º: >= {dist_min_km} km e vedação na mesma "
                "região metropolitana) e 19-Y; vigência em 16/04/2027 (DOU 16/04/2026)"
            ),
            url_oficial=_URL_LEI_15390_2026,
            resumo=(
                "Incorpora o TFD à Lei Orgânica da Saúde (Lei nº 8.080/1990), com vigência a "
                "partir de 16/04/2027, mantendo a vedação para deslocamentos inferiores ao "
                "mínimo legal e dentro da mesma região metropolitana."
            ),
        ),
    ]
    if not distancia_atendida or inp.deslocamento_regiao_metropolitana:
        citacoes.append(
            LegalCitation(
                norma=(
                    "Resolução CIT nº 13/2017 "
                    "(consolidada na Resolução de Consolidação CIT nº 1/2021)"
                ),
                dispositivo="Diretrizes do Transporte Sanitário Eletivo no âmbito do SUS",
                url_oficial=_URL_RESOLUCAO_CIT_1_2021,
                resumo=(
                    "Orienta a oferta pactuada de transporte sanitário eletivo municipal/regional "
                    "para deslocamentos não abrangidos pelo TFD federal (região metropolitana ou "
                    "distância inferior ao mínimo)."
                ),
            )
        )
    citacoes.append(
        LegalCitation(
            norma="Lei nº 13.460/2017",
            dispositivo=f"Art. 16 — Ouvidoria-Geral do SUS (Disque {ouvidoria_tel})",
            url_oficial=_URL_OUVSUS,
            resumo="Garante canal oficial de reclamação, acompanhamento e resposta ao usuário.",
        )
    )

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
