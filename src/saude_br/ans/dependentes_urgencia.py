"""Motor determinístico: RN/filho adotivo (30d) e urgência/emergência em carência/CPT."""

from __future__ import annotations

from datetime import date, timedelta

from saude_br.ans.engine import _URL_ANS, _URL_LEI_9656, _nip_steps
from saude_br.ans.models import (
    AnsStatus,
    AvaliarRnUrgenciaCarenciaAnsInput,
    AvaliarRnUrgenciaCarenciaAnsResult,
)
from saude_br.core.citations import LegalCitation, StatutoryDeadline
from saude_br.core.params import AnsDependentesUrgencia, load_params

_URL_STJ = "https://www.stj.jus.br/"


def _citacoes_dependentes_urgencia() -> list[LegalCitation]:
    return [
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 12, III, 'a' e 'b' (recém-nascido)",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Garante cobertura assistencial ao recém-nascido nos primeiros 30 dias após "
                "o parto e inscrição isenta de nova carência se feita em até 30 dias."
            ),
        ),
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 12, VII (filho adotivo)",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Assegura a inscrição de filho adotivo menor de 12 anos aproveitando os "
                "períodos de carência já cumpridos pelo adotante (prazo de 30 dias)."
            ),
        ),
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 35-C (urgência e emergência)",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Torna obrigatória a cobertura de emergência e urgência (incluindo "
                "complicações gestacionais e acidentes pessoais)."
            ),
        ),
        LegalCitation(
            norma="Resolução CONSU nº 13/1998",
            dispositivo="Urgência/emergência em carência/CPT e remoção ao SUS",
            url_oficial=_URL_ANS,
            resumo=(
                "Limita o atendimento ambulatorial de urgência/emergência a 12 horas em "
                "carência/CPT ou plano ambulatorial, com obrigação de remoção segura ao SUS."
            ),
        ),
        LegalCitation(
            norma="STJ Súmula nº 597",
            dispositivo="Abusividade de carência superior a 24h em urgência/emergência",
            url_oficial=_URL_STJ,
            resumo=(
                "A cláusula contratual que estabelece prazo de carência superior a 24 horas "
                "para casos de urgência ou emergência é abusiva."
            ),
        ),
    ]


def _compute_data_limite(
    data_evento: date | None, prazo_dias: int
) -> tuple[date | None, str | None]:
    if data_evento is None:
        return None, None
    limite = data_evento + timedelta(days=prazo_dias)
    return limite, limite.isoformat()


def _avaliar_inclusao_rn(
    inp: AvaliarRnUrgenciaCarenciaAnsInput,
    cfg: AnsDependentesUrgencia,
) -> tuple[
    AnsStatus,
    bool,
    int,
    int,
    str | None,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    prazo_dias = cfg.inclusao_rn_prazo_dias
    cob_dias = cfg.cobertura_rn_pos_parto_dias
    data_limite_cob, _ = _compute_data_limite(inp.data_evento_parto_ou_adocao, cob_dias)
    data_limite_inc, data_limite_iso = _compute_data_limite(
        inp.data_evento_parto_ou_adocao, prazo_dias
    )
    dias_restantes = prazo_dias - inp.dias_desde_evento

    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    prazos = [
        StatutoryDeadline(
            descricao="Cobertura assistencial automática do recém-nascido pós-parto",
            prazo_quantidade=cob_dias,
            unidade="dias_corridos",
            data_limite=data_limite_cob,
            base_legal="Lei nº 9.656/1998, art. 12, III, 'a'",
        ),
        StatutoryDeadline(
            descricao="Prazo para inclusão do recém-nascido sem nova carência",
            prazo_quantidade=prazo_dias,
            unidade="dias_corridos",
            data_limite=data_limite_inc,
            base_legal="Lei nº 9.656/1998, art. 12, III, 'b'",
        ),
    ]

    if not inp.possui_segmentacao_hospitalar_obstetricia:
        pendencias.append(
            "A cobertura automática nos primeiros 30 dias e a inclusão isenta de nova carência "
            "(Lei nº 9.656/1998, art. 12, III, 'a' e 'b') exigem plano com segmentação "
            "hospitalar com obstetrícia."
        )
        alertas.append(
            "Sem segmentação obstétrica, avalie a inclusão contratual ordinária ou atendimento "
            "imediato pelo SUS."
        )
        return (
            "nao_aplicavel",
            False,
            prazo_dias,
            dias_restantes,
            data_limite_iso,
            False,
            criterios,
            alertas,
            pendencias,
            "Regra especial de recém-nascido não aplicável: plano sem segmentação hospitalar "
            "com obstetrícia.",
            prazos,
        )

    criterios.append(
        "Plano possui segmentação hospitalar com obstetrícia (Lei nº 9.656/1998, art. 12, III)."
    )
    if inp.dias_desde_evento <= cob_dias:
        criterios.append(
            f"Nos primeiros {cob_dias} dias após o parto, a cobertura assistencial do "
            "recém-nascido é automática pelo plano do titular (art. 12, III, 'a')."
        )

    if inp.dias_desde_evento <= prazo_dias:
        criterios.append(
            f"Dentro do prazo legal de {prazo_dias} dias para inclusão como dependente "
            f"({dias_restantes} dia(s) restante(s))."
        )
        if inp.carencia_parto_titular_cumprida:
            criterios.append(
                "Carência de parto do titular cumprida: inscrição do recém-nascido garantida "
                "sem novo período de carência (art. 12, III, 'b')."
            )
            return (
                "direito_configurado",
                True,
                prazo_dias,
                dias_restantes,
                data_limite_iso,
                True,
                criterios,
                alertas,
                pendencias,
                f"Direito configurado: inclusão do recém-nascido garantida sem nova carência "
                f"({dias_restantes} dia(s) restante(s) no prazo de {prazo_dias} dias).",
                prazos,
            )

        pendencias.append("Carência de parto (300 dias) do titular ainda não cumprida.")
        alertas.append(
            "O recém-nascido aproveita a carência já cumprida pelo titular e cumpre apenas o "
            "período restante da cobertura obstétrica (art. 12, III, 'b'), ressalvado "
            "atendimento de urgência/emergência após 24h."
        )
        return (
            "elegivel_com_ressalvas",
            True,
            prazo_dias,
            dias_restantes,
            data_limite_iso,
            False,
            criterios,
            alertas,
            pendencias,
            f"Inclusão do recém-nascido garantida no prazo de {prazo_dias} dias, herdando "
            "apenas a carência remanescente do titular (art. 12, III, 'b').",
            prazos,
        )

    excesso = inp.dias_desde_evento - prazo_dias
    pendencias.append(
        f"Prazo legal de {prazo_dias} dias após o nascimento expirado há {excesso} dia(s)."
    )
    alertas.append(
        "Após o prazo de 30 dias, a operadora pode exigir novas carências contratuais para o "
        "recém-nascido (salvo cláusula mais benéfica ou urgência/emergência após 24h)."
    )
    return (
        "elegivel_com_ressalvas",
        False,
        prazo_dias,
        dias_restantes,
        data_limite_iso,
        False,
        criterios,
        alertas,
        pendencias,
        f"Prazo de {prazo_dias} dias expirado há {excesso} dia(s): inclusão fora da janela "
        "de isenção de nova carência (art. 12, III, 'b').",
        prazos,
    )


def _avaliar_inclusao_adotivo(
    inp: AvaliarRnUrgenciaCarenciaAnsInput,
    cfg: AnsDependentesUrgencia,
) -> tuple[
    AnsStatus,
    bool,
    int,
    int,
    str | None,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    prazo_dias = cfg.inclusao_adotivo_prazo_dias
    idade_max = cfg.inclusao_adotivo_idade_max_anos
    data_limite, data_limite_iso = _compute_data_limite(inp.data_evento_parto_ou_adocao, prazo_dias)
    dias_restantes = prazo_dias - inp.dias_desde_evento

    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    prazos = [
        StatutoryDeadline(
            descricao="Prazo para inclusão de filho adotivo aproveitando carências do titular",
            prazo_quantidade=prazo_dias,
            unidade="dias_corridos",
            data_limite=data_limite,
            base_legal="Lei nº 9.656/1998, art. 12, VII",
        ),
    ]

    if inp.idade_filho_adotivo_anos is not None and inp.idade_filho_adotivo_anos >= idade_max:
        pendencias.append(
            f"Idade informada ({inp.idade_filho_adotivo_anos} anos) não atende ao requisito "
            f"legal de ser menor de {idade_max} anos (Lei nº 9.656/1998, art. 12, VII)."
        )
        alertas.append(
            "Para dependente com 12 anos ou mais, a inclusão segue as regras contratuais "
            "ordinárias, podendo haver cumprimento de carências."
        )
        return (
            "nao_aplicavel",
            False,
            prazo_dias,
            dias_restantes,
            data_limite_iso,
            False,
            criterios,
            alertas,
            pendencias,
            f"Regra especial do art. 12, VII não aplicável: filho adotivo com "
            f"{inp.idade_filho_adotivo_anos} anos (exige menor de {idade_max} anos).",
            prazos,
        )

    if inp.idade_filho_adotivo_anos is None:
        pendencias.append(
            f"Confirme que o filho adotivo tem idade estritamente inferior a {idade_max} anos "
            "(Lei nº 9.656/1998, art. 12, VII)."
        )
    else:
        criterios.append(
            f"Idade atendida ({inp.idade_filho_adotivo_anos} ano(s) < {idade_max} anos — "
            "art. 12, VII)."
        )

    if inp.dias_desde_evento <= prazo_dias:
        criterios.append(
            f"Dentro do prazo legal de {prazo_dias} dias da adoção "
            f"({dias_restantes} dia(s) restante(s))."
        )
    else:
        excesso = inp.dias_desde_evento - prazo_dias
        pendencias.append(
            f"Prazo legal de {prazo_dias} dias após a adoção expirado há {excesso} dia(s)."
        )
        alertas.append(
            "Fora do prazo de 30 dias, a operadora pode exigir novas carências contratuais "
            "(salvo cláusula contratual mais benéfica)."
        )

    if not pendencias:
        criterios.append(
            "Inclusão garantida aproveitando os períodos de carência já cumpridos pelo "
            "beneficiário adotante (art. 12, VII)."
        )
        return (
            "direito_configurado",
            True,
            prazo_dias,
            dias_restantes,
            data_limite_iso,
            True,
            criterios,
            alertas,
            pendencias,
            "Direito configurado: inclusão de filho adotivo garantida aproveitando as "
            f"carências já cumpridas pelo adotante ({dias_restantes} dia(s) restante(s)).",
            prazos,
        )

    if inp.dias_desde_evento > prazo_dias:
        excesso = inp.dias_desde_evento - prazo_dias
        resumo = (
            f"Prazo de {prazo_dias} dias da adoção expirado há {excesso} dia(s): "
            "sujeito a pendência(s)."
        )
    else:
        resumo = (
            f"Elegível com ressalva: confirme que o filho adotivo é menor de {idade_max} anos "
            "(art. 12, VII)."
        )
    return (
        "elegivel_com_ressalvas",
        False,
        prazo_dias,
        dias_restantes,
        data_limite_iso,
        False,
        criterios,
        alertas,
        pendencias,
        resumo,
        prazos,
    )


def _avaliar_urgencia_carencia_cpt(
    inp: AvaliarRnUrgenciaCarenciaAnsInput,
    cfg: AnsDependentesUrgencia,
    car_urg_horas: int,
) -> tuple[
    AnsStatus,
    bool,
    bool,
    int | None,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    limite_12h = cfg.urgencia_limite_ambulatorial_horas
    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    prazos = [
        StatutoryDeadline(
            descricao="Carência máxima para atendimento de urgência e emergência",
            prazo_quantidade=car_urg_horas,
            unidade="horas",
            base_legal="Lei nº 9.656/1998, art. 12, V, 'c'; STJ Súmula nº 597",
        ),
    ]

    horas_efetivas = max(inp.horas_desde_contratacao, inp.dias_desde_contratacao * 24)
    if horas_efetivas < car_urg_horas:
        faltam = car_urg_horas - horas_efetivas
        pendencias.append(
            f"Carência máxima de {car_urg_horas} horas para urgência/emergência ainda em curso "
            f"(faltam {faltam} hora(s))."
        )
        alertas.append(
            "EMERGÊNCIA IMEDIATA: em risco de morte ou sofrimento agudo, acione o SAMU (192), "
            "Bombeiros (193) ou procure a UPA/pronto-socorro SUS imediatamente."
        )
        alertas.append(
            "STJ Súmula nº 597: é abusiva a cláusula contratual que fixa prazo superior a "
            "24 horas para cobertura de urgência e emergência."
        )
        return (
            "pendente_prazo",
            False,
            False,
            None,
            False,
            criterios,
            alertas,
            pendencias,
            f"Carência inicial de {car_urg_horas}h em curso (faltam {faltam}h). "
            "Em emergência real, acione o SAMU 192 imediatamente.",
            prazos,
        )

    criterios.append(
        f"Carência máxima de {car_urg_horas} horas para urgência/emergência já cumprida "
        f"(tempo efetivo considerado: {horas_efetivas} h; Lei nº 9.656/1998, art. 12, V, 'c'; "
        "STJ Súmula nº 597)."
    )

    if not inp.em_carencia_geral_ou_cpt:
        criterios.append(
            "Sem carência geral ou CPT vigente: cobertura integral obrigatória conforme a "
            "segmentação contratada (Lei nº 9.656/1998, art. 35-C)."
        )
        if inp.operadora_limitou_12h_ou_negou:
            alertas.append(
                "INDÍCIO DE ABUSIVIDADE: fora de carência/CPT e após 24h, a operadora não pode "
                "negar nem limitar o atendimento de urgência/emergência a 12 horas."
            )
            return (
                "atencao_ou_indicio_abusividade",
                True,
                True,
                None,
                False,
                criterios,
                alertas,
                pendencias,
                "Indício de abusividade: negativa ou limitação a 12h em atendimento fora de "
                "carência/CPT (art. 35-C).",
                prazos,
            )
        return (
            "direito_configurado",
            True,
            True,
            None,
            False,
            criterios,
            alertas,
            pendencias,
            "Cobertura integral obrigatória configurada conforme a segmentação do plano "
            "(fora de carência/CPT).",
            prazos,
        )

    if inp.motivo_urgencia in {"acidente_pessoal", "complicacao_gestacional"}:
        is_gestacional = inp.motivo_urgencia == "complicacao_gestacional"
        motivo_label = "complicação gestacional" if is_gestacional else "acidente pessoal"
        tem_segmentacao_integral = inp.possui_segmentacao_hospitalar and (
            inp.possui_segmentacao_hospitalar_obstetricia if is_gestacional else True
        )
        seg_label = "plano hospitalar com obstetrícia" if is_gestacional else "plano hospitalar"
        if tem_segmentacao_integral:
            criterios.append(
                f"Art. 35-C da Lei nº 9.656/1998: {motivo_label} após 24h em {seg_label} "
                f"tem cobertura integral obrigatória, sem limite de {limite_12h} horas."
            )
            if inp.operadora_limitou_12h_ou_negou:
                alertas.append(
                    f"INDÍCIO DE ABUSIVIDADE: operadora limitou a {limite_12h}h ou negou cobertura "
                    f"em caso de {motivo_label} com direito à cobertura integral "
                    "(art. 35-C / STJ Súmula nº 597)."
                )
                return (
                    "atencao_ou_indicio_abusividade",
                    True,
                    True,
                    None,
                    False,
                    criterios,
                    alertas,
                    pendencias,
                    f"Indício de abusividade: {motivo_label} em {seg_label} após 24h exige "
                    f"cobertura integral, sem teto de {limite_12h}h.",
                    prazos,
                )
            return (
                "direito_configurado",
                True,
                True,
                None,
                False,
                criterios,
                alertas,
                pendencias,
                f"Cobertura integral obrigatória configurada para {motivo_label} "
                f"(art. 35-C, Lei nº 9.656/1998; sem limite de {limite_12h}h).",
                prazos,
            )

        prazos.append(
            StatutoryDeadline(
                descricao="Limite de estabilização ambulatorial em urgência/emergência",
                prazo_quantidade=limite_12h,
                unidade="horas",
                base_legal="Resolução CONSU nº 13/1998",
            )
        )
        if not inp.possui_segmentacao_hospitalar:
            criterios.append(
                f"Plano sem segmentação hospitalar (ambulatorial): atendimento garantido por até "
                f"{limite_12h} horas para estabilização clínica."
            )
            resumo_parcial = (
                "Plano sem segmentação hospitalar: garantia de estabilização por até "
                f"{limite_12h}h e obrigação de remoção segura para o SUS (CONSU nº 13/1998)."
            )
        else:
            criterios.append(
                "Plano hospitalar sem segmentação obstétrica: em complicação gestacional durante "
                f"carência/CPT, há garantia de estabilização por até {limite_12h} horas "
                "(Resolução CONSU nº 13/1998)."
            )
            resumo_parcial = (
                "Plano sem segmentação obstétrica: em complicação gestacional, garantia de "
                f"estabilização por até {limite_12h}h e obrigação de remoção segura para o SUS "
                "(CONSU nº 13/1998)."
            )
        if is_gestacional:
            alertas.append(
                "ATENÇÃO (urgência obstétrica / risco iminente de vida): em emergência "
                "obstétrica com risco à gestante ou ao bebê, o atendimento imediato para "
                "estabilização não pode ser recusado; havendo necessidade de internação "
                "obstétrica não coberta, a operadora deve garantir remoção segura ao SUS ou, "
                "na impossibilidade clínica de transferência, manter suporte vital até "
                "estabilização."
            )
        alertas.append(
            f"Resolução CONSU nº 13/1998: encerradas as {limite_12h} horas ou havendo necessidade "
            "de internação, a operadora tem obrigação de remoção segura (ambulância e equipe "
            "habilitada) para unidade pública (SUS)."
        )
        alertas.append(
            "STJ Súmula nº 597: é abusiva a cláusula contratual de carência superior a 24 horas "
            "para casos de urgência e emergência."
        )
        if inp.operadora_limitou_12h_ou_negou:
            alertas.append(
                f"Verifique se houve negativa antes de completar as {limite_12h} horas ou recusa "
                "de remoção segura para o SUS; em qualquer desses casos, registre NIP na ANS."
            )
        return (
            "elegivel_com_ressalvas",
            True,
            False,
            limite_12h,
            True,
            criterios,
            alertas,
            pendencias,
            resumo_parcial,
            prazos,
        )

    prazos.append(
        StatutoryDeadline(
            descricao=(
                "Limite de estabilização ambulatorial em urgência/emergência durante carência/CPT"
            ),
            prazo_quantidade=limite_12h,
            unidade="horas",
            base_legal="Resolução CONSU nº 13/1998",
        )
    )
    criterios.append(
        f"Em carência geral ou CPT após 24h, é obrigatório o atendimento ambulatorial de "
        f"urgência/emergência por até {limite_12h} horas (Resolução CONSU nº 13/1998)."
    )
    alertas.append(
        f"Resolução CONSU nº 13/1998: se houver necessidade de internação ou ultrapassadas "
        f"{limite_12h} horas, a operadora deve garantir remoção segura às suas expensas até "
        "unidade do SUS."
    )
    alertas.append(
        "STJ Súmula nº 597: cláusula contratual de carência superior a 24 horas para "
        "urgência/emergência é abusiva."
    )
    if inp.operadora_limitou_12h_ou_negou:
        alertas.append(
            f"Verifique se a operadora recusou o atendimento antes das {limite_12h} horas ou "
            "deixou de prover remoção segura ao SUS; se sim, registre NIP na ANS imediatamente."
        )
    return (
        "elegivel_com_ressalvas",
        True,
        False,
        limite_12h,
        True,
        criterios,
        alertas,
        pendencias,
        f"Em carência/CPT após 24h: garantia de até {limite_12h}h de atendimento ambulatorial "
        "e remoção segura para o SUS (CONSU nº 13/1998).",
        prazos,
    )


def avaliar_rn_e_urgencia_carencia_ans(
    inp: AvaliarRnUrgenciaCarenciaAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AvaliarRnUrgenciaCarenciaAnsResult:
    """Avalia inclusão de RN/filho adotivo (30d) e urgência/emergência em carência ou CPT."""
    params = load_params(competencia, reference_date=reference_date)
    cfg = params.ans.dependentes_urgencia
    car_urg_horas = params.ans.carencias.urgencia_emergencia_horas

    prazo_limite_dias: int | None = None
    dias_restantes: int | None = None
    data_limite_iso: str | None = None
    cobertura_integral: bool | None = None
    limite_ambulatorial_horas: int | None = None
    remocao_sus = False

    if inp.modo == "inclusao_recem_nascido":
        (
            status,
            direito_configurado,
            prazo_limite_dias,
            dias_restantes,
            data_limite_iso,
            cobertura_integral,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_inclusao_rn(inp, cfg)
    elif inp.modo == "inclusao_filho_adotivo":
        (
            status,
            direito_configurado,
            prazo_limite_dias,
            dias_restantes,
            data_limite_iso,
            cobertura_integral,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_inclusao_adotivo(inp, cfg)
    else:
        (
            status,
            direito_configurado,
            cobertura_integral,
            limite_ambulatorial_horas,
            remocao_sus,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_urgencia_carencia_cpt(inp, cfg, car_urg_horas)

    return AvaliarRnUrgenciaCarenciaAnsResult(
        status=status,
        modo=inp.modo,
        direito_configurado=direito_configurado,
        prazo_limite_dias=prazo_limite_dias,
        dias_restantes_ou_excedidos=dias_restantes,
        data_limite_iso=data_limite_iso,
        cobertura_integral_obrigatoria=cobertura_integral,
        limite_ambulatorial_horas=limite_ambulatorial_horas,
        obrigacao_remocao_segura_sus=remocao_sus,
        criterios_atendidos=criterios,
        alertas=alertas,
        pendencias=pendencias,
        resumo=resumo,
        prazos_legais=prazos,
        passos_praticos=_nip_steps(),
        citacoes=_citacoes_dependentes_urgencia(),
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_rn_e_urgencia_carencia_ans"]
