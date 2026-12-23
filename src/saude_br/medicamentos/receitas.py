"""Validador administrativo determinístico de regras e validade de receitas e controlados."""

from __future__ import annotations

from datetime import date, timedelta

from saude_br.core.citations import ActionStep, LegalCitation
from saude_br.core.params import load_params
from saude_br.medicamentos.models import (
    StatusValidacaoReceita,
    TipoReceita,
    ValidarReceitaInput,
    ValidarReceitaResult,
)

_URL_PORTARIA_344 = "https://bvsms.saude.gov.br/bvs/saudelegis/svs/1998/prt0344_12_05_1998_rep.html"
_URL_RDC_471 = "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados"
_URL_RDC_11_TALIDOMIDA = (
    "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/h/hanseniase/talidomida"
)
_URL_LEI_9965 = "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l9965.htm"
_URL_IN_360_GLP1 = (
    "https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2025/"
    "entra-em-vigor-norma-que-preve-retencao-de-receita-para-medicamentos-agonistas-glp-1"
)
_URL_RDC_58_689 = (
    "https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2022/"
    "anvisa-regulamenta-validade-dos-receituarios-de-anorexigenos"
)
_URL_PFPB_LEG = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao"
_URL_LEI_13732 = "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/L13732.htm"
_URL_LEI_14063 = "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2020/lei/L14063.htm"
_URL_VALIDAR_ITI = "https://validar.iti.gov.br"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)
_URL_ANVISA_ATENDIMENTO = "https://www.gov.br/anvisa/pt-br/canais_atendimento"

_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998

_TIPOS_NOTIFICACAO_NUMERADA: frozenset[TipoReceita] = frozenset(
    {
        "notificacao_a_amarela",
        "notificacao_b1_b2_azul",
        "retinoide_c2",
        "lista_c3",
    }
)

_TIPOS_COM_USO_PROLONGADO: frozenset[TipoReceita] = frozenset(
    {
        "antimicrobiano",
        "controle_especial_c1",
    }
)

_LABELS_TIPO: dict[TipoReceita, str] = {
    "simples": "receita simples",
    "antimicrobiano": "receita de antimicrobiano",
    "controle_especial_c1": "receita de controle especial (Lista C1)",
    "notificacao_b1_b2_azul": "notificação de receita B1/B2 (azul)",
    "notificacao_a_amarela": "notificação de receita A (amarela)",
    "retinoide_c2": "notificação de receita especial para retinoides (Lista C2)",
    "lista_c3": "notificação de receita de talidomida (Lista C3)",
    "lista_c5": "receita de controle especial para anabolizantes (Lista C5)",
    "retencao_glp1": "receita de agonista GLP-1 com retenção",
    "farmacia_popular_geral": "receita para Farmácia Popular (geral)",
    "farmacia_popular_anticoncepcional": "receita para Farmácia Popular (anticoncepcional)",
}

_RECEITAS_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="Portaria SVS/MS nº 344/1998",
        dispositivo="Arts. 41, 43, 45, 46, 50, 52 (§ 1º) e 59 (notificações e controle especial)",
        url_oficial=_URL_PORTARIA_344,
        resumo=(
            "Define validade de 30 dias, retenção de via e limites máximos de quantidade "
            "(5 ampolas para injetáveis) para Lista A (arts. 41 e 43: 30 dias; em outra UF exige "
            "receita médica com justificativa do uso), Lista B1/B2 (arts. 45 e 46: 60 dias para "
            "B1; B2 sujeita à RDC ANVISA nº 58/2007, 30 dias), retinoides C2 (art. 50: "
            "notificação especial branca, 30 dias, 5 ampolas e termo de consentimento "
            "pós-informação) e controle especial C1 (art. 52, § 1º e art. 59: 60 dias ou até "
            "6 meses para anticonvulsivantes/antiparkinsonianos)."
        ),
    ),
    LegalCitation(
        norma="RDC ANVISA nº 471/2021",
        dispositivo="Arts. 6º e 9º (receita de antimicrobianos)",
        url_oficial=_URL_RDC_471,
        resumo=(
            "Fixa validade de 10 dias com retenção de via (art. 6º) e prevê tratamento prolongado "
            "de até 90 dias com indicação de uso contínuo e dispensação para cada 30 dias "
            "(art. 9º, § 1º)."
        ),
    ),
    LegalCitation(
        norma="Lei nº 13.732/2018",
        dispositivo="Art. 1º (altera Lei nº 5.991/1973, art. 35, parágrafo único)",
        url_oficial=_URL_LEI_13732,
        resumo=(
            "Estabelece validade em todo o território nacional das receitas de medicamentos, "
            "inclusive sujeitos a controle sanitário especial."
        ),
    ),
    LegalCitation(
        norma="Lei nº 14.063/2020",
        dispositivo="Arts. 13, 14 e 15 (altera Lei nº 5.991/1973, art. 35, §§ 1º a 3º)",
        url_oficial=_URL_LEI_14063,
        resumo=(
            "Exige assinatura eletrônica qualificada (ICP-Brasil) em prescrições de medicamentos "
            "sujeitos a controle especial em meio eletrônico (art. 13) e disciplina assinaturas "
            "eletrônicas avançada/qualificada nos demais documentos de saúde (art. 14)."
        ),
    ),
]


def _upper_first(text: str) -> str:
    if not text:
        return ""
    return text[0].upper() + text[1:]


def validar_receita_administrativa(
    inp: ValidarReceitaInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> ValidarReceitaResult:
    """Valida regras administrativas e prazos legais de receitas sem análise clínica."""
    params = load_params(competencia, reference_date=reference_date)
    rp = params.receitas
    ouvidoria_tel = params.falta_sus.ouvidoria_sus_telefone
    if reference_date is not None and (
        reference_date.year < _MIN_SAFE_YEAR or reference_date.year > _MAX_SAFE_YEAR
    ):
        raise ValueError(
            f"reference_date deve estar entre os anos {_MIN_SAFE_YEAR} e {_MAX_SAFE_YEAR}."
        )

    if inp.data_emissao is None:
        dias_efetivos = 0 if inp.dias_desde_emissao is None else inp.dias_desde_emissao
    elif inp.dias_desde_emissao is None:
        if reference_date is None:
            raise ValueError(
                "Informe 'reference_date' ou 'dias_desde_emissao' ao fornecer 'data_emissao'."
            )
        diff_days = (reference_date - inp.data_emissao).days
        if diff_days < 0:
            raise ValueError(
                f"data_emissao ({inp.data_emissao.isoformat()}) não pode ser futura em relação "
                f"à data de referência ({reference_date.isoformat()})."
            )
        if diff_days > 3650:
            raise ValueError(
                f"data_emissao ({inp.data_emissao.isoformat()}) excede o limite de 3650 dias "
                f"em relação à data de referência ({reference_date.isoformat()})."
            )
        dias_efetivos = diff_days
    elif reference_date is not None:
        diff_days = (reference_date - inp.data_emissao).days
        if diff_days < 0:
            raise ValueError(
                f"data_emissao ({inp.data_emissao.isoformat()}) não pode ser futura em relação "
                f"à data de referência ({reference_date.isoformat()})."
            )
        if inp.dias_desde_emissao != diff_days:
            raise ValueError(
                f"Inconsistência entre 'data_emissao' ({inp.data_emissao.isoformat()}) e "
                f"'dias_desde_emissao' ({inp.dias_desde_emissao}): diferença até "
                f"{reference_date.isoformat()} é de {diff_days} dia(s)."
            )
        dias_efetivos = diff_days
    else:
        dias_efetivos = inp.dias_desde_emissao

    validade_dias: int | None
    quantidade_maxima_tratamento_dias: int | None = None
    guarda_farmacia_anos: int | None = None
    retencao_via_obrigatoria: bool
    exige_assinatura_icp_brasil: bool
    validade_nacional_outra_uf = True

    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    citacoes: list[LegalCitation] = list(_RECEITAS_CITATIONS)

    if inp.tipo_receita == "simples":
        validade_dias = None
        retencao_via_obrigatoria = False
        exige_assinatura_icp_brasil = False
        criterios.append(
            "Receita simples sem prazo fixo federal único de validade; para Farmácia Popular "
            f"aplica-se limite de {rp.validade_farmacia_popular_geral_dias} dias e no SUS "
            "devem ser observadas as regras locais da unidade dispensadora."
        )
    elif inp.tipo_receita == "antimicrobiano":
        validade_dias = rp.validade_antimicrobiano_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        criterios.append(
            f"Antimicrobiano sujeito a retenção de via e validade de {validade_dias} dias "
            "a partir da emissão (RDC ANVISA nº 471/2021, art. 6º)."
        )
        if inp.uso_prolongado_ou_anticonvulsivante:
            quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_antimicrobiano_continuo
            criterios.append(
                "Uso prolongado sinalizado: até "
                f"{quantidade_maxima_tratamento_dias} dias de tratamento por receita, "
                "com indicação de uso contínuo e dispensação parcial para cada 30 dias "
                "(RDC ANVISA nº 471/2021, art. 9º, § 1º)."
            )
    elif inp.tipo_receita == "controle_especial_c1":
        validade_dias = rp.validade_controle_especial_c1_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = (
            rp.max_dias_tratamento_anticonvulsivante_c1
            if inp.uso_prolongado_ou_anticonvulsivante
            else rp.max_dias_tratamento_c1
        )
        criterios.append(
            f"Receita de controle especial (Lista C1) emitida em 2 vias com retenção e "
            f"validade de {validade_dias} dias em todo o território nacional "
            "(Portaria SVS/MS nº 344/1998, art. 52, § 1º)."
        )
        if inp.uso_prolongado_ou_anticonvulsivante:
            criterios.append(
                "Tratamento anticonvulsivante/antiparkinsoniano sinalizado: limite "
                f"administrativo ampliado para até {quantidade_maxima_tratamento_dias} dias "
                "(Portaria SVS/MS nº 344/1998, art. 59)."
            )
        else:
            criterios.append(
                f"Limite administrativo padrão de até {quantidade_maxima_tratamento_dias} dias "
                "de tratamento (Portaria SVS/MS nº 344/1998, art. 59)."
            )
    elif inp.tipo_receita == "notificacao_b1_b2_azul":
        validade_dias = rp.validade_notificacao_b_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = None
        criterios.append(
            f"Notificação de Receita B1/B2 (azul) com retenção obrigatória e validade de "
            f"{validade_dias} dias (Portaria SVS/MS nº 344/1998, art. 45). Limite de quantidade: "
            f"Lista B1 até {rp.max_dias_tratamento_lista_b} dias ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 46); Lista B2 (anorexígenos) até "
            f"{rp.max_dias_tratamento_lista_b2} dias "
            "(RDC ANVISA nº 58/2007, art. 1º, § 2º, com redação da RDC ANVISA nº 689/2022)."
        )
        alertas.append(
            "Atenção para Lista B2 (anorexígenos): limite administrativo de até "
            f"{rp.max_dias_tratamento_lista_b2} dias e regras específicas conforme "
            "RDC ANVISA nº 58/2007 (alterada pela RDC ANVISA nº 689/2022)."
        )
        citacoes.append(
            LegalCitation(
                norma="RDC ANVISA nº 58/2007 (alterada pela RDC ANVISA nº 689/2022)",
                dispositivo="Art. 1º, § 2º (receituários de anorexígenos — Lista B2)",
                url_oficial=_URL_RDC_58_689,
                resumo=(
                    "Dispõe sobre o controle de medicamentos anorexígenos (Lista B2), com limite "
                    f"administrativo de até {rp.max_dias_tratamento_lista_b2} dias de tratamento "
                    "por Notificação de Receita B2."
                ),
            )
        )
    elif inp.tipo_receita == "notificacao_a_amarela":
        validade_dias = rp.validade_notificacao_a_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_lista_a
        criterios.append(
            f"Notificação de Receita A (amarela) com retenção obrigatória, validade de "
            f"{validade_dias} dias (Portaria SVS/MS nº 344/1998, art. 41; aquisição em outra UF "
            "exige receita médica com justificativa do uso) e limite máximo de até "
            f"{quantidade_maxima_tratamento_dias} dias de tratamento ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 43)."
        )
    elif inp.tipo_receita == "retinoide_c2":
        validade_dias = rp.validade_retinoide_c2_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_retinoide_c2
        criterios.append(
            f"Notificação de Receita Especial branca para retinoides (Lista C2) com retenção "
            f"obrigatória, validade de {validade_dias} dias e limite de até "
            f"{quantidade_maxima_tratamento_dias} dias de tratamento ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 50)."
        )
        alertas.append(
            "Documento administrativo adicional: retinoides da Lista C2 exigem termo de "
            "consentimento pós-informação previsto na Portaria SVS/MS nº 344/1998 (art. 50)."
        )
    elif inp.tipo_receita == "lista_c3":
        validade_dias = rp.validade_lista_c3_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        criterios.append(
            f"Notificação de Receita de Talidomida (Lista C3, Anexo VI) com retenção obrigatória "
            f"e validade de {validade_dias} dias a contar da emissão; dispensação exclusiva em "
            "unidade pública credenciada (SUS) "
            "(Portaria SVS/MS nº 344/1998 e RDC ANVISA nº 11/2011)."
        )
        alertas.append(
            "Dispensação exclusiva em unidade pública credenciada pelo SUS com Notificação de "
            "Receita de Talidomida (Anexo VI da RDC ANVISA nº 11/2011) e termo obrigatório."
        )
        citacoes.append(
            LegalCitation(
                norma="RDC ANVISA nº 11/2011",
                dispositivo="Anexo VI (Notificação de Receita de Talidomida — Lista C3)",
                url_oficial=_URL_RDC_11_TALIDOMIDA,
                resumo=(
                    f"Disciplina controle especial de talidomida (Lista C3), com validade de "
                    f"{validade_dias} dias a contar da emissão e dispensação exclusiva em unidade "
                    "pública credenciada (SUS)."
                ),
            )
        )
    elif inp.tipo_receita == "lista_c5":
        validade_dias = rp.validade_lista_c5_dias
        guarda_farmacia_anos = rp.guarda_farmacia_lista_c5_anos
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        criterios.append(
            f"Receita de controle especial (Lista C5 — anabolizantes) com retenção e validade de "
            f"{validade_dias} dias, e guarda na farmácia por {guarda_farmacia_anos} anos "
            "(Portaria SVS/MS nº 344/1998 e Lei nº 9.965/2000)."
        )
        alertas.append(
            "Exigência documental (Lei nº 9.965/2000, art. 1º, parágrafo único): exige CID e "
            "identificação completa do prescritor e do paciente, com retenção e guarda na "
            f"farmácia por {guarda_farmacia_anos} anos."
        )
        citacoes.append(
            LegalCitation(
                norma="Lei nº 9.965/2000",
                dispositivo="Art. 1º, parágrafo único (anabolizantes — Lista C5)",
                url_oficial=_URL_LEI_9965,
                resumo=(
                    "Restringe a dispensação de esteroides/peptídeos anabolizantes (Lista C5) com "
                    f"retenção de receita (validade de {validade_dias} dias), guarda na farmácia "
                    f"por {guarda_farmacia_anos} anos, exigência de CID e identificação."
                ),
            )
        )
    elif inp.tipo_receita == "retencao_glp1":
        validade_dias = rp.validade_retencao_glp1_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        criterios.append(
            "Agonistas GLP-1 previstos na IN ANVISA nº 360/2025 (semaglutida, liraglutida, "
            "dulaglutida, tirzepatida, lixisenatida): receita em 2 vias com retenção da 2ª via "
            f"e validade de {validade_dias} dias a contar da emissão (RDC ANVISA nº 973/2025 e "
            "IN ANVISA nº 360/2025, art. 2º, § 1º — em vigor desde 23/06/2025)."
        )
        criterios.append(
            "Nota regulatória: exenatida não integra a lista publicada de 5 substâncias da "
            "IN ANVISA nº 360/2025 (art. 2º) por ausência de registro sanitário válido no Brasil."
        )
        citacoes.append(
            LegalCitation(
                norma="IN ANVISA nº 360/2025",
                dispositivo="Art. 2º, § 1º (em vigor desde 23/06/2025 — agonistas GLP-1)",
                url_oficial=_URL_IN_360_GLP1,
                resumo=(
                    "Estabelece receita em 2 vias com retenção da 2ª via e validade de "
                    f"{validade_dias} dias para as 5 substâncias listadas (semaglutida, "
                    "liraglutida, dulaglutida, tirzepatida, lixisenatida); exenatida não consta "
                    "na lista publicada."
                ),
            )
        )
        citacoes.append(
            LegalCitation(
                norma="RDC ANVISA nº 973/2025",
                dispositivo="Altera a RDC ANVISA nº 471/2021 (retenção de agonistas GLP-1)",
                url_oficial=_URL_RDC_471,
                resumo=(
                    "Institui a retenção de receita em 2 vias para medicamentos agonistas GLP-1 "
                    "regulamentada pela IN ANVISA nº 360/2025."
                ),
            )
        )
    elif inp.tipo_receita == "farmacia_popular_geral":
        validade_dias = rp.validade_farmacia_popular_geral_dias
        retencao_via_obrigatoria = False
        exige_assinatura_icp_brasil = True
        criterios.append(
            f"Receita para Programa Farmácia Popular (geral) com validade de {validade_dias} dias, "
            "sem retenção da via original (apresentação e cópia/registro no PFPB)."
        )
        citacoes.append(
            LegalCitation(
                norma="Programa Farmácia Popular do Brasil (PFPB)",
                dispositivo=(
                    "PRC GM/MS nº 5/2017, Anexo LXXVII-A "
                    "(Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)"
                ),
                url_oficial=_URL_PFPB_LEG,
                resumo=(
                    "Estabelece prazos administrativos de validade das receitas no PFPB "
                    f"({rp.validade_farmacia_popular_geral_dias} dias para uso geral e "
                    f"{rp.validade_farmacia_popular_anticoncepcional_dias} dias para "
                    "anticoncepcionais)."
                ),
            )
        )
    else:
        validade_dias = rp.validade_farmacia_popular_anticoncepcional_dias
        retencao_via_obrigatoria = False
        exige_assinatura_icp_brasil = True
        criterios.append(
            "Receita para Programa Farmácia Popular (anticoncepcionais) com validade de "
            f"{validade_dias} dias, sem retenção da via original "
            "(apresentação e cópia/registro no PFPB)."
        )
        citacoes.append(
            LegalCitation(
                norma="Programa Farmácia Popular do Brasil (PFPB)",
                dispositivo=(
                    "PRC GM/MS nº 5/2017, Anexo LXXVII-A "
                    "(Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)"
                ),
                url_oficial=_URL_PFPB_LEG,
                resumo=(
                    "Estabelece prazos administrativos de validade das receitas no PFPB "
                    f"({rp.validade_farmacia_popular_geral_dias} dias para uso geral e "
                    f"{rp.validade_farmacia_popular_anticoncepcional_dias} dias para "
                    "anticoncepcionais)."
                ),
            )
        )

    if (
        inp.uso_prolongado_ou_anticonvulsivante
        and inp.tipo_receita not in _TIPOS_COM_USO_PROLONGADO
    ):
        alertas.append(
            "Observação: a opção de uso prolongado/anticonvulsivante não altera o prazo de "
            "validade ou o limite administrativo para este tipo de receita (aplica-se apenas "
            "a antimicrobianos e controle especial Lista C1)."
        )

    data_limite_iso: str | None = None
    dias_restantes_ou_vencidos: int | None = None
    vencida = False

    if validade_dias is not None:
        if inp.data_emissao is not None:
            data_limite_iso = (inp.data_emissao + timedelta(days=validade_dias)).isoformat()
        dias_restantes_ou_vencidos = validade_dias - dias_efetivos
        if dias_efetivos > validade_dias:
            vencida = True
            dias_atraso = -dias_restantes_ou_vencidos
            pendencias.append(
                f"Receita vencida há {dias_atraso} dia(s): decorridos {dias_efetivos} "
                f"dia(s) frente ao limite legal de {validade_dias} dia(s)."
            )
        else:
            criterios.append(
                f"Dentro do prazo legal de validade ({dias_efetivos} de "
                f"{validade_dias} dia(s); restam {dias_restantes_ou_vencidos} dia(s))."
            )

    formato_invalido = False
    if inp.formato_receita == "digital_sem_icp_brasil":
        if exige_assinatura_icp_brasil or retencao_via_obrigatoria:
            formato_invalido = True
            pendencia_fmt = (
                "Formato digital sem assinatura qualificada ICP-Brasil inválido para este tipo "
                "de receita (Lei nº 14.063/2020, arts. 13 e 14). Solicite nova via assinada com "
                "certificado ICP-Brasil (verificável em validar.iti.gov.br) ou receita física "
                "válida."
            )
            if inp.tipo_receita in _TIPOS_NOTIFICACAO_NUMERADA:
                pendencia_fmt += (
                    " Ressalva para notificações numeradas (listas A, B1/B2, retinoide C2 e "
                    "talidomida C3): há exigências específicas de talonário físico/numeração SNCR "
                    "conforme normas vigentes da ANVISA; confirme previamente a aceitação da via "
                    "digital."
                )
            pendencias.append(pendencia_fmt)
        else:
            alertas.append(
                "Receita digital sem assinatura ICP-Brasil pode ser recusada por alguns "
                "estabelecimentos, pelo SUS ou pelo Farmácia Popular; recomenda-se "
                "assinatura qualificada verificável em validar.iti.gov.br."
            )
    elif inp.formato_receita == "digital_icp_brasil":
        criterios.append(
            "Formato digital com assinatura qualificada ICP-Brasil informado "
            "(Lei nº 14.063/2020, arts. 13 e 14; validação em validar.iti.gov.br)."
        )
        if inp.tipo_receita in _TIPOS_NOTIFICACAO_NUMERADA:
            if inp.tipo_receita == "lista_c3":
                alertas.append(
                    "Atenção: Notificação de Receita de Talidomida (Lista C3, Anexo VI da "
                    "RDC ANVISA nº 11/2011) possui exigências específicas de talonário "
                    "físico/numeração SNCR conforme normas vigentes da ANVISA. Confirme "
                    "previamente a aceitação da via digital na unidade pública credenciada "
                    "no SUS antes da retirada ou viagem."
                )
            else:
                alertas.append(
                    "Atenção: notificações numeradas (listas A, B1/B2, retinoide C2 e talidomida "
                    "C3) possuem exigências específicas de talonário físico/numeração SNCR "
                    "conforme normas vigentes da ANVISA. Confirme previamente a aceitação da via "
                    "digital na farmácia antes da compra ou viagem."
                )
    else:
        criterios.append("Formato físico informado.")

    if inp.uso_em_outra_uf:
        local_disp = (
            "unidade pública credenciada no SUS"
            if inp.tipo_receita == "lista_c3"
            else "farmácia dispensadora"
        )
        if vencida or formato_invalido:
            criterios.append(
                "Uma vez regularizada com nova receita válida, aplica-se a abrangência nacional "
                "garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para "
                "medicamentos sujeitos a controle sanitário especial e notificações de receita."
            )
            alertas.append(
                "Uso em outra UF: somente após regularizar com nova receita válida, confirme "
                f"previamente os procedimentos locais de escrituração na {local_disp} "
                "(Lei nº 13.732/2018)."
            )
        else:
            criterios.append(
                "Validade nacional garantida pela Lei nº 13.732/2018 em todo o território "
                "nacional, inclusive para medicamentos sujeitos a controle sanitário especial "
                "e notificações de receita."
            )
            alertas.append(
                "Uso em outra UF: confirme previamente os procedimentos locais de escrituração "
                f"e conferência na {local_disp} (Lei nº 13.732/2018)."
            )
        if inp.tipo_receita == "notificacao_a_amarela":
            alertas.append(
                "Notificação de Receita A (amarela) em outra UF: conforme Portaria SVS/MS "
                "nº 344/1998, art. 41, a aquisição exige receita médica com justificativa do uso."
            )

    status: StatusValidacaoReceita
    if formato_invalido:
        status = "formato_invalido"
        receita_valida = False
    elif vencida:
        status = "vencida"
        receita_valida = False
    elif alertas:
        status = "regular_com_ressalvas"
        receita_valida = True
    else:
        status = "valida"
        receita_valida = True

    label = _upper_first(_LABELS_TIPO[inp.tipo_receita])
    if status == "formato_invalido":
        extra_vencida = (
            f" e também VENCIDA há {-dias_restantes_ou_vencidos} dia(s)"
            if vencida and dias_restantes_ou_vencidos is not None
            else ""
        )
        extra_sncr = (
            " (além das exigências de talonário físico/numeração SNCR da ANVISA)"
            if inp.tipo_receita in _TIPOS_NOTIFICACAO_NUMERADA
            else ""
        )
        resumo = (
            f"{label} com FORMATO INVÁLIDO{extra_vencida}: exige assinatura digital ICP-Brasil "
            f"ou via física conforme Lei nº 14.063/2020{extra_sncr}."
        )
    elif status == "vencida":
        assert dias_restantes_ou_vencidos is not None
        resumo = (
            f"{label} VENCIDA há {-dias_restantes_ou_vencidos} dia(s) "
            f"(prazo legal: {validade_dias} dias)."
        )
    elif status == "regular_com_ressalvas":
        prazo_txt = (
            f"prazo de {validade_dias} dias"
            if validade_dias is not None
            else "sem prazo fixo federal"
        )
        resumo = (
            f"{label} REGULAR COM RESSALVAS ({prazo_txt}): "
            f"{len(alertas)} alerta(s) administrativo(s) a conferir antes da dispensação."
        )
    else:
        prazo_txt = (
            f"dentro da validade de {validade_dias} dias"
            if validade_dias is not None
            else "sem prazo fixo federal único"
        )
        resumo = f"{label} VÁLIDA ({prazo_txt})."

    is_c3 = inp.tipo_receita == "lista_c3"
    destino_iti = "à unidade pública credenciada no SUS" if is_c3 else "à farmácia"
    passos_raw: list[tuple[str, str, list[str], str | None]] = []
    if status == "formato_invalido":
        if is_c3:
            extra_p1_sncr = (
                " Para talidomida (Lista C3), confirme exigências de talonário físico/numeração "
                "SNCR na unidade pública credenciada no SUS."
            )
        elif inp.tipo_receita in _TIPOS_NOTIFICACAO_NUMERADA:
            extra_p1_sncr = (
                " Para notificações numeradas, confirme exigências de talonário físico/numeração "
                "SNCR na farmácia."
            )
        else:
            extra_p1_sncr = ""
        acao_p1 = (
            "Solicite nova receita ao profissional prescritor em formato físico válido "
            "ou digital com assinatura qualificada ICP-Brasil"
            + (" (a via atual também está vencida)." if vencida else ".")
            + extra_p1_sncr
        )
        passos_raw.append(
            (
                "Profissional Prescritor / Unidade de Saúde",
                acao_p1,
                ["Documento oficial de identificação"],
                None,
            )
        )
        passos_raw.append(
            (
                "Validador de Assinaturas Digitais ITI",
                (
                    "Ao receber uma nova receita digital, confira a validade criptográfica da "
                    f"assinatura qualificada ICP-Brasil antes de se deslocar {destino_iti}."
                ),
                ["Arquivo PDF original da prescrição digital"],
                _URL_VALIDAR_ITI,
            )
        )
        passos_raw.append(
            (
                f"Ouvidoria-Geral do SUS (Disque {ouvidoria_tel}) / Vigilância Sanitária local",
                (
                    "Para dúvidas administrativas sobre exigências de validade e aceitação de "
                    "receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a "
                    f"Vigilância Sanitária municipal/estadual ou o OuvSUS {ouvidoria_tel}."
                ),
                ["Descrição administrativa do tipo de receituário"],
                _URL_OUVSUS,
            )
        )
    elif status == "vencida":
        destino_venc = (
            "à unidade pública credenciada no SUS" if is_c3 else "à farmácia ou unidade SUS"
        )
        passos_raw.append(
            (
                "Profissional Prescritor / Unidade de Saúde",
                (
                    "A receita está vencida; solicite nova prescrição ou renovação "
                    f"administrativa antes de se deslocar {destino_venc}."
                ),
                [
                    "Documento oficial de identificação",
                    "Receita anterior apenas para consulta presencial",
                ],
                None,
            )
        )
        if inp.formato_receita != "fisica":
            passos_raw.append(
                (
                    "Validador de Assinaturas Digitais ITI",
                    (
                        "Se a nova receita for digital, confira a validade criptográfica da "
                        f"assinatura qualificada ICP-Brasil antes de se deslocar {destino_iti}."
                    ),
                    ["Arquivo PDF original da prescrição digital"],
                    _URL_VALIDAR_ITI,
                )
            )
        passos_raw.append(
            (
                f"Ouvidoria-Geral do SUS (Disque {ouvidoria_tel}) / Vigilância Sanitária local",
                (
                    "Para dúvidas administrativas sobre exigências de validade e aceitação de "
                    "receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a "
                    f"Vigilância Sanitária municipal/estadual ou o OuvSUS {ouvidoria_tel}."
                ),
                ["Descrição administrativa do tipo de receituário"],
                _URL_OUVSUS,
            )
        )
    else:
        if is_c3:
            passos_raw.append(
                (
                    "Unidade pública credenciada no SUS",
                    (
                        "Apresente a Notificação de Receita de Talidomida (Anexo VI) completa "
                        "e o termo obrigatório na unidade pública credenciada no SUS para "
                        "conferência administrativa de validade e retirada."
                    ),
                    [
                        "Notificação de Receita de Talidomida (física ou arquivo digital original)",
                        "Documento oficial de identificação",
                    ],
                    None,
                )
            )
        else:
            passos_raw.append(
                (
                    "Farmácia / Drogaria ou Unidade Dispensadora SUS",
                    (
                        "Apresente a receita completa na farmácia ou unidade SUS para conferência "
                        "administrativa de validade, retenção de via e regras locais de "
                        "escrituração."
                    ),
                    [
                        "Receita médica (física ou arquivo digital original)",
                        "Documento oficial de identificação",
                    ],
                    None,
                )
            )
        if inp.formato_receita != "fisica":
            passos_raw.append(
                (
                    "Validador de Assinaturas Digitais ITI",
                    (
                        "Confira a validade criptográfica da assinatura qualificada ICP-Brasil "
                        f"antes de se deslocar {destino_iti}."
                    ),
                    ["Arquivo PDF original da prescrição digital"],
                    _URL_VALIDAR_ITI,
                )
            )
        passos_raw.append(
            (
                f"Ouvidoria-Geral do SUS (Disque {ouvidoria_tel}) / Vigilância Sanitária local",
                (
                    "Em caso de recusa administrativa indevida de receita válida (por exemplo, "
                    "emitida em outra UF conforme Lei nº 13.732/2018), registre manifestação na "
                    f"Vigilância Sanitária municipal/estadual ou no OuvSUS {ouvidoria_tel}."
                ),
                [
                    "Registro da data e local da recusa",
                    "Cópia ou descrição administrativa do tipo de receituário",
                ],
                _URL_OUVSUS,
            )
        )

    passos_raw.append(
        (
            "ANVISA — Canais de Atendimento",
            (
                "Consulte orientações regulatórias atualizadas sobre talonários, notificações "
                "de receita e integração ao SNCR."
            ),
            [],
            _URL_ANVISA_ATENDIMENTO,
        )
    )

    passos = [
        ActionStep(
            ordem=idx,
            canal=canal,
            acao=acao,
            documentos_sugeridos=docs,
            url_oficial=url,
        )
        for idx, (canal, acao, docs, url) in enumerate(passos_raw, start=1)
    ]

    return ValidarReceitaResult(
        status=status,
        tipo_receita=inp.tipo_receita,
        receita_valida=receita_valida,
        validade_dias=validade_dias,
        dias_restantes_ou_vencidos=dias_restantes_ou_vencidos,
        data_limite_iso=data_limite_iso,
        quantidade_maxima_tratamento_dias=quantidade_maxima_tratamento_dias,
        guarda_farmacia_anos=guarda_farmacia_anos,
        retencao_via_obrigatoria=retencao_via_obrigatoria,
        validade_nacional_outra_uf=validade_nacional_outra_uf,
        exige_assinatura_icp_brasil=exige_assinatura_icp_brasil,
        criterios_atendidos=criterios,
        alertas=alertas,
        pendencias=pendencias,
        resumo=resumo,
        passos_praticos=passos,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["validar_receita_administrativa"]
