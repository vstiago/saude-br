"""Motor determinístico: reembolso, coparticipação/franquia e descredenciamento hospitalar ANS."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from saude_br.ans.engine import _URL_ANS, _URL_LEI_9656, _nip_steps
from saude_br.ans.models import (
    AnsStatus,
    AvaliarReembolsoDescredenciamentoAnsInput,
    AvaliarReembolsoDescredenciamentoAnsResult,
)
from saude_br.core.citations import LegalCitation, StatutoryDeadline
from saude_br.core.money import format_brl, format_brl_from_cents, quantize_brl, to_cents
from saude_br.core.params import AnsReembolsoRede, load_params


def _citacoes_reembolso_rede() -> list[LegalCitation]:
    return [
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 12, VI (reembolso) e art. 17, §§ 1º e 2º (descredenciamento)",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Reembolso contratual ou integral em urgência/emergência sem rede; "
                "aviso prévio de 30 dias, substituto equivalente e manutenção da internação "
                "até a alta médica."
            ),
        ),
        LegalCitation(
            norma="Resolução CONSU nº 8/1998",
            dispositivo="Art. 2º, VI e VII (coparticipação e franquia)",
            url_oficial=_URL_ANS,
            resumo=(
                "Veda financiamento integral do procedimento pelo beneficiário e cobrança "
                "de fator moderador percentual em internações (salvo psiquiátrica após "
                "o 30º dia)."
            ),
        ),
        LegalCitation(
            norma="RN ANS nº 566/2022",
            dispositivo="Garantia de atendimento e indisponibilidade de rede",
            url_oficial=_URL_ANS,
            resumo=(
                "Assegura atendimento em rede não credenciada ou reembolso integral em até "
                "30 dias corridos quando os prazos máximos não forem cumpridos."
            ),
        ),
        LegalCitation(
            norma="RN ANS nº 585/2023",
            dispositivo="Alteração de rede hospitalar e portabilidade especial",
            url_oficial=_URL_ANS,
            resumo=(
                "Exige comunicação prévia e substituto equivalente no mesmo município ou "
                "limítrofe; abre portabilidade especial sem faixa de preço compatível por "
                "180 dias."
            ),
        ),
    ]


def _avaliar_reembolso(
    inp: AvaliarReembolsoDescredenciamentoAnsInput,
    cfg: AnsReembolsoRede,
) -> tuple[
    AnsStatus,
    bool,
    str | None,
    str | None,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    prazo_dias = cfg.reembolso_prazo_dias_corridos
    prazo_excedido = inp.dias_corridos_desde_protocolo > prazo_dias
    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    reembolso_brl: str | None = None
    diferenca_brl: str | None = None

    prazos = [
        StatutoryDeadline(
            descricao="Prazo máximo para pagamento do reembolso",
            prazo_quantidade=prazo_dias,
            unidade="dias_corridos",
            base_legal="Lei nº 9.656/1998, art. 12, VI; RN ANS nº 566/2022",
        ),
    ]

    if prazo_excedido:
        excesso = inp.dias_corridos_desde_protocolo - prazo_dias
        alertas.append(
            f"Prazo legal de {prazo_dias} dias corridos para pagamento do reembolso "
            f"excedido em {excesso} dia(s)."
        )
    else:
        restantes = prazo_dias - inp.dias_corridos_desde_protocolo
        criterios.append(
            f"Prazo legal de reembolso em curso/cumprido "
            f"({inp.dias_corridos_desde_protocolo}/{prazo_dias} dias corridos; "
            f"{restantes} dia(s) restante(s))."
        )

    if inp.motivo_reembolso in {"indisponibilidade_rede_rn566", "urgencia_emergencia_sem_rede"}:
        motivo_label = (
            "indisponibilidade de rede (RN ANS nº 566/2022)"
            if inp.motivo_reembolso == "indisponibilidade_rede_rn566"
            else "urgência ou emergência sem rede disponível (Lei nº 9.656/1998, art. 12, VI)"
        )
        criterios.append(
            f"Direito a reembolso integral obrigatório por {motivo_label}, "
            "sem aplicação de tabela contratual."
        )
        if inp.valor_pago_brl is not None:
            pago_cents = to_cents(inp.valor_pago_brl)
            reembolso_brl = format_brl_from_cents(pago_cents)
            diferenca_brl = format_brl_from_cents(0)
            criterios.append(
                f"Valor integral estimado para reembolso: {reembolso_brl} "
                f"(diferença não reembolsada: {diferenca_brl})."
            )
        else:
            pendencias.append(
                "Informe o valor efetivamente pago ('valor_pago_brl') para calcular o "
                "reembolso integral em reais."
            )

        if prazo_excedido:
            return (
                "atencao_ou_indicio_abusividade",
                False,
                reembolso_brl,
                diferenca_brl,
                True,
                criterios,
                alertas,
                pendencias,
                f"Indício de irregularidade: reembolso integral obrigatório ({motivo_label}) "
                f"com prazo de {prazo_dias} dias corridos excedido.",
                prazos,
            )
        resumo = (
            f"Reembolso integral obrigatório configurado por {motivo_label}: {reembolso_brl}."
            if reembolso_brl is not None
            else f"Reembolso integral obrigatório configurado por {motivo_label}."
        )
        return (
            "direito_configurado",
            True,
            reembolso_brl,
            diferenca_brl,
            False,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        )

    # Livre escolha contratual
    if (
        inp.valor_unidade_servico_brl is not None
        and inp.multiplo_reembolso is not None
        and inp.quantidade_us is not None
    ):
        valor_tabela = inp.valor_unidade_servico_brl * inp.multiplo_reembolso * inp.quantidade_us
        tabela_cents = to_cents(valor_tabela)
        tabela_brl = format_brl_from_cents(tabela_cents)
        criterios.append(
            f"Cálculo pela tabela contratual (US x múltiplo x quantidade): {tabela_brl}."
        )
        if inp.valor_pago_brl is not None:
            pago_cents = to_cents(inp.valor_pago_brl)
            reembolso_cents = min(pago_cents, tabela_cents)
            diferenca_cents = pago_cents - reembolso_cents
            reembolso_brl = format_brl_from_cents(reembolso_cents)
            diferenca_brl = format_brl_from_cents(diferenca_cents)
            if pago_cents > tabela_cents:
                alertas.append(
                    f"Na livre escolha contratual, o reembolso é limitado à tabela do contrato "
                    f"({reembolso_brl}); diferença não reembolsada estimada em {diferenca_brl}."
                )
            else:
                criterios.append(
                    f"Valor pago ({format_brl_from_cents(pago_cents)}) está dentro do teto "
                    f"da tabela contratual ({tabela_brl})."
                )
        else:
            reembolso_brl = tabela_brl
            pendencias.append(
                "Informe 'valor_pago_brl' para apurar eventual diferença não reembolsada "
                "em relação ao teto da tabela."
            )
    else:
        pendencias.append(
            "Para calcular o reembolso de livre escolha pela tabela contratual, informe "
            "'valor_unidade_servico_brl', 'multiplo_reembolso' e 'quantidade_us'."
        )

    if prazo_excedido:
        return (
            "atencao_ou_indicio_abusividade",
            False,
            reembolso_brl,
            diferenca_brl,
            True,
            criterios,
            alertas,
            pendencias,
            f"Indício de irregularidade: prazo de {prazo_dias} dias corridos para "
            "reembolso contratual excedido.",
            prazos,
        )
    if pendencias:
        return (
            "elegivel_com_ressalvas",
            True,
            reembolso_brl,
            diferenca_brl,
            False,
            criterios,
            alertas,
            pendencias,
            "Reembolso por livre escolha contratual dentro do prazo, com dados pendentes "
            "para fechamento do cálculo.",
            prazos,
        )
    return (
        "regular",
        True,
        reembolso_brl,
        diferenca_brl,
        False,
        criterios,
        alertas,
        pendencias,
        f"Reembolso por livre escolha contratual estimado em {reembolso_brl} "
        f"(dentro do prazo de {prazo_dias} dias corridos).",
        prazos,
    )


def _avaliar_coparticipacao_franquia(
    inp: AvaliarReembolsoDescredenciamentoAnsInput,
) -> tuple[
    AnsStatus,
    bool,
    str | None,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    pct_str: str | None = None

    if inp.valor_procedimento_brl is not None and inp.valor_coparticipacao_cobrado_brl is not None:
        proc = inp.valor_procedimento_brl
        copart = inp.valor_coparticipacao_cobrado_brl
        pct = quantize_brl((copart * Decimal("100")) / proc)
        pct_str = str(pct)
        if copart >= proc:
            alertas.append(
                f"INDÍCIO DE ABUSIVIDADE (Resolução CONSU nº 8/1998, art. 2º, VII): "
                f"coparticipação/franquia ({format_brl(copart)}) igual ou superior ao valor do "
                f"procedimento ({format_brl(proc)} — {pct_str}%), caracterizando financiamento "
                "integral vedado."
            )
        else:
            criterios.append(
                f"Coparticipação/franquia ({format_brl(copart)}) representa {pct_str}% do "
                f"valor do procedimento ({format_brl(proc)}), abaixo do financiamento integral."
            )
    else:
        pendencias.append(
            "Informe 'valor_procedimento_brl' e 'valor_coparticipacao_cobrado_brl' para "
            "auditar o percentual efetivo cobrado."
        )

    if inp.internacao_cobranca_percentual:
        alertas.append(
            "INDÍCIO DE ABUSIVIDADE (Resolução CONSU nº 8/1998, art. 2º, VI): é vedada a "
            "cobrança de fator moderador em percentual nas internações, salvo em internação "
            "psiquiátrica após o 30º dia."
        )
    else:
        criterios.append(
            "Sem cobrança de fator moderador em percentual em internação "
            "(Resolução CONSU nº 8/1998, art. 2º, VI)."
        )

    if not inp.possui_teto_contratual_claro:
        alertas.append(
            "Falta de clareza ou de teto financeiro contratual expõe o beneficiário a "
            "cobrança imprevisível e pode configurar prática abusiva "
            "(CDC, art. 6º, III; Resolução CONSU nº 8/1998)."
        )
    else:
        criterios.append(
            "Contrato prevê teto financeiro ou regra clara de coparticipação/franquia."
        )

    if alertas:
        return (
            "atencao_ou_indicio_abusividade",
            False,
            pct_str,
            criterios,
            alertas,
            pendencias,
            f"{len(alertas)} alerta(s) identificado(s) na auditoria de coparticipação/franquia "
            "(Resolução CONSU nº 8/1998).",
            [],
        )
    if pendencias:
        return (
            "elegivel_com_ressalvas",
            True,
            pct_str,
            criterios,
            alertas,
            pendencias,
            "Sem alerta contratual informado; informe valores do procedimento e da "
            "coparticipação para calcular o percentual exato.",
            [],
        )
    return (
        "regular",
        True,
        pct_str,
        criterios,
        alertas,
        pendencias,
        f"Coparticipação/franquia regular segundo os parâmetros informados "
        f"({pct_str}% do procedimento).",
        [],
    )


def _avaliar_descredenciamento_hospitalar(
    inp: AvaliarReembolsoDescredenciamentoAnsInput,
    cfg: AnsReembolsoRede,
) -> tuple[
    AnsStatus,
    bool,
    bool,
    int,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    aviso_dias = cfg.descredenciamento_aviso_previo_dias
    port_dias = cfg.descredenciamento_portabilidade_especial_dias
    criterios: list[str] = []
    alertas: list[str] = []
    pendencias: list[str] = []

    prazos = [
        StatutoryDeadline(
            descricao="Aviso prévio mínimo da operadora para descredenciamento hospitalar",
            prazo_quantidade=aviso_dias,
            unidade="dias_corridos",
            base_legal="Lei nº 9.656/1998, art. 17, § 1º; RN ANS nº 585/2023",
        ),
        StatutoryDeadline(
            descricao="Prazo para portabilidade especial por descredenciamento hospitalar",
            prazo_quantidade=port_dias,
            unidade="dias_corridos",
            base_legal="RN ANS nº 585/2023",
        ),
    ]

    if inp.dias_aviso_previo_operadora >= aviso_dias:
        criterios.append(
            f"Aviso prévio da operadora cumprido "
            f"({inp.dias_aviso_previo_operadora} >= {aviso_dias} dias — "
            "Lei nº 9.656/1998, art. 17, § 1º)."
        )
    else:
        alertas.append(
            f"Aviso prévio insuficiente: operadora comunicou com "
            f"{inp.dias_aviso_previo_operadora} dia(s), abaixo do mínimo legal de "
            f"{aviso_dias} dias (Lei nº 9.656/1998, art. 17, § 1º)."
        )

    if inp.substituto_equivalente_informado:
        criterios.append(
            "Operadora informou hospital substituto equivalente "
            "(Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023)."
        )
    else:
        alertas.append(
            "Ausência de indicação de hospital substituto equivalente pela operadora "
            "(Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023)."
        )

    if inp.substituto_mesmo_municipio_ou_limitrofe:
        criterios.append(
            "Prestador substituto localizado no mesmo município ou município limítrofe "
            "(RN ANS nº 585/2023)."
        )
    else:
        alertas.append(
            "Prestador substituto fora do mesmo município ou limítrofe em desacordo com "
            "a regra de equivalência geográfica (RN ANS nº 585/2023)."
        )

    if inp.beneficiario_internado_no_hospital:
        criterios.append(
            "OBRIGAÇÃO DE MANUTENÇÃO DA INTERNAÇÃO ATÉ A ALTA MÉDICA sob responsabilidade "
            "integral da operadora (Lei nº 9.656/1998, art. 17, § 2º)."
        )
        alertas.append(
            "Beneficiário internado no hospital descredenciado: a operadora NÃO pode "
            "interromper a internação nem cobrar diferença até a alta médica definitiva "
            "(art. 17, § 2º)."
        )

    dias_restantes_port = port_dias - inp.dias_desde_descredenciamento
    port_disponivel = inp.dias_desde_descredenciamento <= port_dias
    if port_disponivel:
        criterios.append(
            f"Portabilidade especial (RN ANS nº 585/2023) disponível por mais "
            f"{dias_restantes_port} dia(s), sem exigência de faixa de preço compatível "
            "(consulte avaliar_carencias_e_portabilidade_ans)."
        )
    else:
        excesso_port = inp.dias_desde_descredenciamento - port_dias
        pendencias.append(
            f"Prazo de {port_dias} dias para portabilidade especial por descredenciamento "
            f"hospitalar (RN ANS nº 585/2023) expirado há {excesso_port} dia(s)."
        )

    irregular_rede = (
        inp.dias_aviso_previo_operadora < aviso_dias
        or not inp.substituto_equivalente_informado
        or not inp.substituto_mesmo_municipio_ou_limitrofe
    )

    if irregular_rede:
        return (
            "atencao_ou_indicio_abusividade",
            False,
            port_disponivel,
            dias_restantes_port,
            criterios,
            alertas,
            pendencias,
            "Indício de irregularidade no descredenciamento hospitalar "
            "(Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023).",
            prazos,
        )
    if inp.beneficiario_internado_no_hospital:
        return (
            "direito_configurado",
            True,
            port_disponivel,
            dias_restantes_port,
            criterios,
            alertas,
            pendencias,
            "Direito à manutenção da internação até a alta médica sob responsabilidade "
            "integral da operadora (Lei nº 9.656/1998, art. 17, § 2º).",
            prazos,
        )
    resumo = (
        f"Requisitos formais do descredenciamento hospitalar atendidos; "
        f"portabilidade especial RN 585/2023 disponível ({dias_restantes_port} dia(s) restante(s))."
        if port_disponivel
        else "Requisitos formais do descredenciamento hospitalar atendidos."
    )
    return (
        "regular",
        True,
        port_disponivel,
        dias_restantes_port,
        criterios,
        alertas,
        pendencias,
        resumo,
        prazos,
    )


def avaliar_reembolso_descredenciamento_ans(
    inp: AvaliarReembolsoDescredenciamentoAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AvaliarReembolsoDescredenciamentoAnsResult:
    """Audita reembolso (30d/integral), coparticipação/franquia e descredenciamento RN 585."""
    params = load_params(competencia, reference_date=reference_date)
    cfg = params.ans.reembolso_rede

    reembolso_brl: str | None = None
    diferenca_brl: str | None = None
    pct_copart: str | None = None
    prazo_excedido: bool | None = None
    port_disponivel: bool | None = None
    dias_restantes_port: int | None = None

    if inp.modo == "reembolso":
        (
            status,
            regular,
            reembolso_brl,
            diferenca_brl,
            prazo_excedido,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_reembolso(inp, cfg)
    elif inp.modo == "coparticipacao_franquia":
        (
            status,
            regular,
            pct_copart,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_coparticipacao_franquia(inp)
    else:
        (
            status,
            regular,
            port_disponivel,
            dias_restantes_port,
            criterios,
            alertas,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_descredenciamento_hospitalar(inp, cfg)

    return AvaliarReembolsoDescredenciamentoAnsResult(
        status=status,
        modo=inp.modo,
        regular=regular,
        valor_reembolso_estimado_brl=reembolso_brl,
        diferenca_nao_reembolsada_brl=diferenca_brl,
        percentual_coparticipacao=pct_copart,
        prazo_reembolso_excedido=prazo_excedido,
        portabilidade_especial_rn585_disponivel=port_disponivel,
        dias_restantes_portabilidade_rn585=dias_restantes_port,
        criterios_atendidos=criterios,
        alertas=alertas,
        pendencias=pendencias,
        resumo=resumo,
        prazos_legais=prazos,
        passos_praticos=_nip_steps(),
        citacoes=_citacoes_reembolso_rede(),
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_reembolso_descredenciamento_ans"]
