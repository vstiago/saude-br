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
_URL_LEI_13732 = "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/L13732.htm"
_URL_LEI_14063 = "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2020/lei/L14063.htm"
_URL_VALIDAR_ITI = "https://validar.iti.gov.br"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)
_URL_ANVISA_ATENDIMENTO = "https://www.gov.br/anvisa/pt-br/canais_atendimento"

_TIPOS_NOTIFICACAO_NUMERADA: frozenset[TipoReceita] = frozenset(
    {
        "notificacao_a_amarela",
        "notificacao_b1_b2_azul",
        "retinoide_c2",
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
            "(5 ampolas para injetáveis) para Lista A (arts. 41 e 43: 30 dias), "
            "Lista B1/B2 (arts. 45 e 46: 60 dias; B2 sujeita à RDC ANVISA nº 58/2007, 30 dias), "
            "retinoides C2 (art. 50: 30 dias e termo de consentimento) e controle especial C1 "
            "(art. 52, § 1º e art. 59: 60 dias ou até 6 meses para "
            "anticonvulsivantes/antiparkinsonianos)."
        ),
    ),
    LegalCitation(
        norma="RDC ANVISA nº 471/2021",
        dispositivo="Arts. 6º e 8º (receita de antimicrobianos)",
        url_oficial=_URL_RDC_471,
        resumo=(
            "Fixa validade de 10 dias com retenção de via (art. 6º) e prevê tratamento prolongado "
            "de até 90 dias com dispensação parcial por período de 30 dias (art. 8º, § 1º)."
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
        dispositivo="Assinaturas eletrônicas em prescrições e atos de saúde",
        url_oficial=_URL_LEI_14063,
        resumo=(
            "Disciplina o uso de assinatura eletrônica qualificada (ICP-Brasil) em receitas "
            "digitais de medicamentos controlados e antimicrobianos."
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

    validade_dias: int | None
    quantidade_maxima_tratamento_dias: int | None = None
    retencao_via_obrigatoria: bool
    exige_assinatura_icp_brasil: bool
    validade_nacional_outra_uf = True

    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []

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
                "com possibilidade de dispensação parcial a cada 30 dias "
                "(RDC ANVISA nº 471/2021, art. 8º, § 1º)."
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
        quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_lista_b
        criterios.append(
            f"Notificação de Receita B1/B2 (azul) com retenção obrigatória, validade de "
            f"{validade_dias} dias (Portaria SVS/MS nº 344/1998, art. 45) e limite geral de até "
            f"{quantidade_maxima_tratamento_dias} dias de tratamento ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 46)."
        )
        alertas.append(
            "Atenção para Lista B2 (anorexígenos): aplicam-se regras específicas e limite "
            "administrativo de até 30 dias conforme RDC ANVISA nº 58/2007."
        )
    elif inp.tipo_receita == "notificacao_a_amarela":
        validade_dias = rp.validade_notificacao_a_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_lista_a
        criterios.append(
            f"Notificação de Receita A (amarela) com retenção obrigatória, validade de "
            f"{validade_dias} dias (Portaria SVS/MS nº 344/1998, art. 41) e limite máximo de até "
            f"{quantidade_maxima_tratamento_dias} dias de tratamento ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 43)."
        )
    elif inp.tipo_receita == "retinoide_c2":
        validade_dias = rp.validade_retinoide_c2_dias
        retencao_via_obrigatoria = True
        exige_assinatura_icp_brasil = True
        quantidade_maxima_tratamento_dias = rp.max_dias_tratamento_retinoide_c2
        criterios.append(
            f"Notificação de Receita Especial para retinoides (Lista C2) com retenção "
            f"obrigatória, validade de {validade_dias} dias e limite de até "
            f"{quantidade_maxima_tratamento_dias} dias de tratamento ou 5 ampolas "
            "(Portaria SVS/MS nº 344/1998, art. 50)."
        )
        alertas.append(
            "Documento administrativo adicional: retinoides da Lista C2 exigem termo de "
            "consentimento pós-informação previsto na Portaria SVS/MS nº 344/1998."
        )
    elif inp.tipo_receita == "farmacia_popular_geral":
        validade_dias = rp.validade_farmacia_popular_geral_dias
        retencao_via_obrigatoria = False
        exige_assinatura_icp_brasil = True
        criterios.append(
            f"Receita para Programa Farmácia Popular (geral) com validade de {validade_dias} dias, "
            "sem retenção da via original (apresentação e cópia/registro no PFPB)."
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
        dias_restantes_ou_vencidos = validade_dias - inp.dias_desde_emissao
        if inp.dias_desde_emissao > validade_dias:
            vencida = True
            dias_atraso = -dias_restantes_ou_vencidos
            pendencias.append(
                f"Receita vencida há {dias_atraso} dia(s): decorridos {inp.dias_desde_emissao} "
                f"dia(s) frente ao limite legal de {validade_dias} dia(s)."
            )
        else:
            criterios.append(
                f"Dentro do prazo legal de validade ({inp.dias_desde_emissao} de "
                f"{validade_dias} dia(s); restam {dias_restantes_ou_vencidos} dia(s))."
            )

    formato_invalido = False
    if inp.formato_receita == "digital_sem_icp_brasil":
        if exige_assinatura_icp_brasil or retencao_via_obrigatoria:
            formato_invalido = True
            pendencias.append(
                "Formato digital sem assinatura qualificada ICP-Brasil inválido para este tipo "
                "de receita (Lei nº 14.063/2020). Solicite nova via assinada com certificado "
                "ICP-Brasil (verificável em validar.iti.gov.br) ou receita física válida."
            )
        else:
            alertas.append(
                "Receita digital sem assinatura ICP-Brasil pode ser recusada por alguns "
                "estabelecimentos, pelo SUS ou pelo Farmácia Popular; recomenda-se "
                "assinatura qualificada verificável em validar.iti.gov.br."
            )
    elif inp.formato_receita == "digital_icp_brasil":
        criterios.append(
            "Formato digital com assinatura qualificada ICP-Brasil informado "
            "(Lei nº 14.063/2020; validação em validar.iti.gov.br)."
        )
        if inp.tipo_receita in _TIPOS_NOTIFICACAO_NUMERADA:
            alertas.append(
                "Atenção: notificações numeradas (listas A, B1/B2 e retinoide C2) possuem "
                "exigências específicas de talonário físico/numeração SNCR conforme normas "
                "vigentes da ANVISA. Confirme previamente a aceitação da via digital na "
                "farmácia antes da compra ou viagem."
            )
    else:
        criterios.append("Formato físico informado.")

    if inp.uso_em_outra_uf:
        criterios.append(
            "Validade nacional garantida pela Lei nº 13.732/2018 em todo o território "
            "nacional, inclusive para medicamentos sujeitos a controle sanitário especial "
            "e notificações de receita."
        )
        alertas.append(
            "Uso em outra UF: confirme previamente os procedimentos locais de escrituração "
            "e conferência na farmácia dispensadora (Lei nº 13.732/2018)."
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
        resumo = (
            f"{label} com FORMATO INVÁLIDO{extra_vencida}: exige assinatura digital ICP-Brasil "
            "ou via física conforme Lei nº 14.063/2020."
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

    if status == "formato_invalido":
        acao_p1 = (
            "Solicite nova receita ao profissional prescritor em formato físico válido "
            "ou digital com assinatura qualificada ICP-Brasil"
            + (" (a via atual também está vencida)." if vencida else ".")
        )
        passos = [
            ActionStep(
                ordem=1,
                canal="Profissional Prescritor / Unidade de Saúde",
                acao=acao_p1,
                documentos_sugeridos=["Documento oficial de identificação"],
            ),
            ActionStep(
                ordem=2,
                canal="Validador de Assinaturas Digitais ITI",
                acao=(
                    "Ao receber uma nova receita digital, confira a validade criptográfica da "
                    "assinatura qualificada ICP-Brasil antes de se deslocar à farmácia."
                ),
                documentos_sugeridos=["Arquivo PDF original da prescrição digital"],
                url_oficial=_URL_VALIDAR_ITI,
            ),
            ActionStep(
                ordem=3,
                canal="Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
                acao=(
                    "Para dúvidas administrativas sobre exigências de validade e aceitação de "
                    "receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a "
                    "Vigilância Sanitária municipal/estadual ou o OuvSUS 136."
                ),
                documentos_sugeridos=["Descrição administrativa do tipo de receituário"],
                url_oficial=_URL_OUVSUS,
            ),
            ActionStep(
                ordem=4,
                canal="ANVISA — Canais de Atendimento",
                acao=(
                    "Consulte orientações regulatórias atualizadas sobre talonários, notificações "
                    "de receita e integração ao SNCR."
                ),
                url_oficial=_URL_ANVISA_ATENDIMENTO,
            ),
        ]
    elif status == "vencida":
        passos = [
            ActionStep(
                ordem=1,
                canal="Profissional Prescritor / Unidade de Saúde",
                acao=(
                    "A receita está vencida; solicite nova prescrição ou renovação "
                    "administrativa antes de se deslocar à farmácia ou unidade SUS."
                ),
                documentos_sugeridos=[
                    "Documento oficial de identificação",
                    "Receita anterior apenas para consulta presencial",
                ],
            ),
            ActionStep(
                ordem=2,
                canal="Validador de Assinaturas Digitais ITI",
                acao=(
                    "Se a nova receita for digital, confira a validade criptográfica da "
                    "assinatura qualificada ICP-Brasil antes de se deslocar à farmácia."
                ),
                documentos_sugeridos=["Arquivo PDF original da prescrição digital"],
                url_oficial=_URL_VALIDAR_ITI,
            ),
            ActionStep(
                ordem=3,
                canal="Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
                acao=(
                    "Para dúvidas administrativas sobre exigências de validade e aceitação de "
                    "receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a "
                    "Vigilância Sanitária municipal/estadual ou o OuvSUS 136."
                ),
                documentos_sugeridos=["Descrição administrativa do tipo de receituário"],
                url_oficial=_URL_OUVSUS,
            ),
            ActionStep(
                ordem=4,
                canal="ANVISA — Canais de Atendimento",
                acao=(
                    "Consulte orientações regulatórias atualizadas sobre talonários, notificações "
                    "de receita e integração ao SNCR."
                ),
                url_oficial=_URL_ANVISA_ATENDIMENTO,
            ),
        ]
    else:
        passos = [
            ActionStep(
                ordem=1,
                canal="Farmácia / Drogaria ou Unidade Dispensadora SUS",
                acao=(
                    "Apresente a receita completa na farmácia ou unidade SUS para conferência "
                    "administrativa de validade, retenção de via e regras locais de escrituração."
                ),
                documentos_sugeridos=[
                    "Receita médica (física ou arquivo digital original)",
                    "Documento oficial de identificação",
                ],
            ),
            ActionStep(
                ordem=2,
                canal="Validador de Assinaturas Digitais ITI",
                acao=(
                    "Se a receita for digital, confira a validade criptográfica da assinatura "
                    "qualificada ICP-Brasil antes de se deslocar à farmácia."
                ),
                documentos_sugeridos=["Arquivo PDF original da prescrição digital"],
                url_oficial=_URL_VALIDAR_ITI,
            ),
            ActionStep(
                ordem=3,
                canal="Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
                acao=(
                    "Em caso de recusa administrativa indevida de receita válida (por exemplo, "
                    "emitida em outra UF conforme Lei nº 13.732/2018), registre manifestação na "
                    "Vigilância Sanitária municipal/estadual ou no OuvSUS 136."
                ),
                documentos_sugeridos=[
                    "Registro da data e local da recusa",
                    "Cópia ou descrição administrativa do tipo de receituário",
                ],
                url_oficial=_URL_OUVSUS,
            ),
            ActionStep(
                ordem=4,
                canal="ANVISA — Canais de Atendimento",
                acao=(
                    "Consulte orientações regulatórias atualizadas sobre talonários, notificações "
                    "de receita e integração ao SNCR."
                ),
                url_oficial=_URL_ANVISA_ATENDIMENTO,
            ),
        ]

    return ValidarReceitaResult(
        status=status,
        tipo_receita=inp.tipo_receita,
        receita_valida=receita_valida,
        validade_dias=validade_dias,
        dias_restantes_ou_vencidos=dias_restantes_ou_vencidos,
        data_limite_iso=data_limite_iso,
        quantidade_maxima_tratamento_dias=quantidade_maxima_tratamento_dias,
        retencao_via_obrigatoria=retencao_via_obrigatoria,
        validade_nacional_outra_uf=validade_nacional_outra_uf,
        exige_assinatura_icp_brasil=exige_assinatura_icp_brasil,
        criterios_atendidos=criterios,
        alertas=alertas,
        pendencias=pendencias,
        resumo=resumo,
        passos_praticos=passos,
        citacoes=list(_RECEITAS_CITATIONS),
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["validar_receita_administrativa"]
