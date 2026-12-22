"""Motor determinístico de manutenção (arts. 30 e 31), inadimplência e cancelamento ANS."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from saude_br.ans.engine import _URL_ANS, _URL_LEI_9656, _nip_steps
from saude_br.ans.models import (
    AnsStatus,
    AvaliarManutencaoRescisaoAnsInput,
    AvaliarManutencaoRescisaoAnsResult,
)
from saude_br.core.citations import ActionStep, LegalCitation, StatutoryDeadline
from saude_br.core.params import AnsManutencaoRescisao, load_params

_URL_STJ_TEMAS = "https://processo.stj.jus.br/repetitivos/temas_repetitivos/"


def _manutencao_steps() -> list[ActionStep]:
    steps = _nip_steps()
    steps.append(
        ActionStep(
            ordem=4,
            canal="Portal direitos-br (Direitos Trabalhistas / CLT)",
            acao=(
                "Para dúvidas sobre verbas rescisórias, aviso prévio, modalidade de demissão "
                "ou aposentadoria na CLT/INSS, consulte o portal irmão direitos-br."
            ),
            documentos_sugeridos=[
                "Termo de rescisão ou carta de concessão (anonimizados)",
            ],
            url_oficial="https://vstiago.github.io/direitos-br/",
        )
    )
    return steps


def _citacoes_manutencao() -> list[LegalCitation]:
    return [
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 13, parágrafo único, II; arts. 30 e 31",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Disciplina rescisão por inadimplência (>60 dias com notificação até o 50º dia) "
                "e manutenção do plano para demitidos sem justa causa e aposentados."
            ),
        ),
        LegalCitation(
            norma="RN ANS nº 488/2022",
            dispositivo="Manutenção de ex-empregados demitidos e aposentados",
            url_oficial=_URL_ANS,
            resumo=(
                "Regulamenta comunicação inequívoca do empregador, prazo de opção de 30 dias "
                "e condições de permanência."
            ),
        ),
        LegalCitation(
            norma="RN ANS nº 561/2022",
            dispositivo="Cancelamento ou exclusão a pedido do beneficiário",
            url_oficial=_URL_ANS,
            resumo=(
                "Garante efeito imediato, comprovante obrigatório e veda condicionar o "
                "cancelamento à quitação prévia de débitos."
            ),
        ),
        LegalCitation(
            norma="RN ANS nº 593/2023",
            dispositivo="Notificação prévia por inadimplência",
            url_oficial=_URL_ANS,
            resumo=(
                "Define regras e meios válidos de notificação por atraso no pagamento antes "
                "de eventual exclusão ou rescisão."
            ),
        ),
        LegalCitation(
            norma="STJ Temas 989 e 1.082",
            dispositivo="Coparticipação/franquia e vedação de rescisão em tratamento grave",
            url_oficial=_URL_STJ_TEMAS,
            resumo=(
                "Tema 989 exclui coparticipação/franquia como contribuição dos arts. 30/31; "
                "Tema 1.082 veda rescisão unilateral durante internação ou tratamento de "
                "doença grave até a alta médica."
            ),
        ),
    ]


def _avaliar_demitido_aposentado(
    inp: AvaliarManutencaoRescisaoAnsInput,
    cfg: AnsManutencaoRescisao,
) -> tuple[
    AnsStatus,
    bool,
    int | None,
    bool,
    int | None,
    int | None,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    alertas: list[str] = []
    criterios: list[str] = []
    pendencias: list[str] = []
    prazos: list[StatutoryDeadline] = []

    if inp.tipo_desligamento in {"demissao_justa_causa", "pedido_demissao"}:
        motivo = (
            "demissão por justa causa"
            if inp.tipo_desligamento == "demissao_justa_causa"
            else "pedido de demissão"
        )
        pendencias.append(
            f"Os arts. 30 e 31 da Lei nº 9.656/1998 não se aplicam a {motivo} "
            "(exigem demissão sem justa causa ou aposentadoria)."
        )
        alertas.append(
            "Alternativa: avalie a portabilidade especial por perda de vínculo em até 60 dias "
            "da ciência (RN ANS nº 438/2018)."
        )
        return (
            "nao_aplicavel",
            False,
            None,
            False,
            None,
            None,
            alertas,
            criterios,
            pendencias,
            f"Manutenção dos arts. 30/31 não aplicável em caso de {motivo}.",
            prazos,
        )

    prazo_opcao = cfg.prazo_opcao_beneficiario_dias
    dias_restantes: int | None
    prazos.append(
        StatutoryDeadline(
            descricao="Prazo para opção de manutenção após comunicação inequívoca do empregador",
            prazo_quantidade=prazo_opcao,
            unidade="dias_corridos",
            base_legal="Lei nº 9.656/1998, arts. 30 e 31; RN ANS nº 488/2022",
        )
    )

    if inp.houve_comunicacao_inequivoca:
        dias_restantes = prazo_opcao - inp.dias_desde_comunicacao_empregador
        if inp.dias_desde_comunicacao_empregador > prazo_opcao:
            excesso = inp.dias_desde_comunicacao_empregador - prazo_opcao
            pendencias.append(
                f"Prazo legal de opção ({prazo_opcao} dias) expirado há {excesso} dia(s)."
            )
            alertas.append(
                "Prazo de 30 dias após comunicação inequívoca esgotado (avaliar portabilidade "
                "especial em até 60 dias da perda do vínculo — RN ANS nº 438/2018)."
            )
        else:
            criterios.append(
                f"Dentro do prazo legal de opção de {prazo_opcao} dias "
                f"({dias_restantes} dia(s) restante(s))."
            )
    else:
        dias_restantes = None
        alertas.append(
            "Sem comunicação inequívoca do empregador, o prazo decadencial de 30 dias ainda "
            "não iniciou a contagem (RN ANS nº 488/2022)."
        )

    if inp.contribuicao_apenas_coparticipacao_ou_franquia:
        alertas.append(
            "STJ Tema 989: valores pagos exclusivamente a título de coparticipação ou franquia "
            "não caracterizam contribuição à mensalidade para fins dos arts. 30 e 31 da Lei "
            "nº 9.656/1998 (art. 30, § 6º)."
        )
        pendencias.append(
            "Não há contribuição à mensalidade (apenas coparticipação/franquia — STJ Tema 989)."
        )

    if inp.meses_contribuicao_titular == 0:
        pendencias.append(
            "Exige contribuição do titular ao pagamento da mensalidade do plano "
            "(0 meses informado)."
        )

    if inp.admitido_novo_emprego_com_plano:
        alertas.append(
            "CAUSA DE EXTINÇÃO: admissão em novo emprego com oferta de plano de saúde encerra "
            "o direito à manutenção (Lei nº 9.656/1998, art. 30, § 5º / art. 31, § 2º)."
        )
        pendencias.append("Direito extinto em razão de admissão em novo emprego com plano.")

    if inp.assume_pagamento_integral:
        criterios.append("Titular assume o pagamento integral da mensalidade.")
    else:
        pendencias.append(
            "Titular precisa assumir o pagamento integral da mensalidade "
            "(cota do empregado + cota do empregador)."
        )

    ineligible_hard = (
        inp.contribuicao_apenas_coparticipacao_ou_franquia
        or inp.meses_contribuicao_titular == 0
        or inp.admitido_novo_emprego_com_plano
    )

    tempo_meses: int | None = None
    vitalicia = False
    apos_vit_min_meses = cfg.aposentado_vitalicio_min_anos * 12

    if not ineligible_hard:
        if inp.tipo_desligamento == "demissao_sem_justa_causa":
            raw_tempo = (
                Decimal(inp.meses_contribuicao_titular) * Decimal(cfg.demitido_fracao_numerador)
            ) / Decimal(cfg.demitido_fracao_denominador)
            rounded = int(raw_tempo.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            tempo_meses = min(cfg.demitido_max_meses, max(cfg.demitido_min_meses, rounded))
            criterios.append(
                f"Demissão sem justa causa com {inp.meses_contribuicao_titular} mês(es) de "
                f"contribuição: permanência estimada de {tempo_meses} mês(es) (1/3 do período, "
                f"mín. {cfg.demitido_min_meses} e máx. {cfg.demitido_max_meses} meses)."
            )
            prazos.append(
                StatutoryDeadline(
                    descricao="Tempo estimado de permanência no plano (art. 30)",
                    prazo_quantidade=tempo_meses,
                    unidade="meses",
                    base_legal="Lei nº 9.656/1998, art. 30, § 1º",
                )
            )
        else:
            if inp.meses_contribuicao_titular >= apos_vit_min_meses:
                vitalicia = True
                tempo_meses = None
                criterios.append(
                    f"Aposentadoria com {inp.meses_contribuicao_titular} meses "
                    f"(>= {cfg.aposentado_vitalicio_min_anos} anos): direito à permanência "
                    "por prazo indeterminado (vitalícia)."
                )
            else:
                tempo_meses = inp.meses_contribuicao_titular
                criterios.append(
                    f"Aposentadoria com {inp.meses_contribuicao_titular} mês(es) "
                    f"(< {cfg.aposentado_vitalicio_min_anos} anos): permanência proporcional "
                    f"1:1 de {tempo_meses} mês(es)."
                )
                prazos.append(
                    StatutoryDeadline(
                        descricao="Tempo estimado de permanência no plano (art. 31)",
                        prazo_quantidade=tempo_meses,
                        unidade="meses",
                        base_legal="Lei nº 9.656/1998, art. 31",
                    )
                )

    status: AnsStatus
    if ineligible_hard:
        status = "nao_aplicavel"
        elegivel = False
        if inp.admitido_novo_emprego_com_plano:
            resumo = "Manutenção extinta devido à admissão em novo emprego com plano de saúde."
        elif inp.contribuicao_apenas_coparticipacao_ou_franquia:
            resumo = (
                "Não elegível: coparticipação/franquia não conta como contribuição (STJ Tema 989)."
            )
        else:
            resumo = "Não elegível: exige contribuição efetiva do titular à mensalidade."
    elif pendencias:
        status = "elegivel_com_ressalvas"
        elegivel = False
        resumo = f"Elegível com ressalva(s): {len(pendencias)} pendência(s) identificada(s)."
    else:
        status = "direito_configurado"
        elegivel = True
        if vitalicia:
            resumo = (
                "Direito à manutenção vitalícia configurado (aposentado com 10 anos ou mais "
                "de contribuição — art. 31)."
            )
        else:
            art = "art. 30" if inp.tipo_desligamento == "demissao_sem_justa_causa" else "art. 31"
            resumo = (
                f"Direito à manutenção configurado por {tempo_meses} mês(es) ({art} da Lei "
                "nº 9.656/1998)."
            )

    return (
        status,
        elegivel,
        tempo_meses,
        vitalicia,
        prazo_opcao,
        dias_restantes,
        alertas,
        criterios,
        pendencias,
        resumo,
        prazos,
    )


def _avaliar_inadimplencia_rescisao(
    inp: AvaliarManutencaoRescisaoAnsInput,
    cfg: AnsManutencaoRescisao,
) -> tuple[
    AnsStatus,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    alertas: list[str] = []
    criterios: list[str] = []
    pendencias: list[str] = []
    lim_dias = cfg.inadimplencia_limite_dias
    janela_meses = cfg.inadimplencia_janela_meses
    notif_dia = cfg.inadimplencia_notificacao_ate_dia

    prazos = [
        StatutoryDeadline(
            descricao=(
                f"Limite de inadimplência nos últimos {janela_meses} meses "
                f"(rescisão somente se superior a {lim_dias} dias)"
            ),
            prazo_quantidade=lim_dias,
            unidade="dias_corridos",
            base_legal="Lei nº 9.656/1998, art. 13, parágrafo único, II",
        ),
        StatutoryDeadline(
            descricao="Prazo máximo para notificação prévia do consumidor",
            prazo_quantidade=notif_dia,
            unidade="dias_corridos",
            base_legal="Lei nº 9.656/1998, art. 13, parágrafo único, II; RN ANS nº 593/2023",
        ),
    ]

    if inp.tipo_contrato_rescisao == "individual_familiar":
        criterios.append(
            "Contrato individual/familiar: sujeito integralmente ao art. 13, parágrafo único, II, "
            "da Lei nº 9.656/1998 e à RN ANS nº 593/2023."
        )
    elif inp.tipo_contrato_rescisao == "coletivo_adesao":
        alertas.append(
            "Contrato coletivo por adesão: aplicam-se as regras contratuais e as garantias de "
            "notificação prévia da RN ANS nº 593/2023 para cobrança individualizada."
        )
    else:
        alertas.append(
            "Contrato coletivo empresarial: regido pelas cláusulas contratuais de "
            "rescisão/suspensão; quando houver cobrança individual direta ao beneficiário, "
            "observam-se as regras de notificação da RN ANS nº 593/2023."
        )

    dias_excedidos = inp.dias_inadimplencia_ultimos_12m > lim_dias
    notif_ok = inp.notificacao_previa_valida and inp.notificacao_ate_50_dia

    if inp.em_internacao_ou_tratamento_doenca_grave:
        alertas.append(
            "VEDAÇÃO JUDICIAL (STJ Tema 1.082): é proibido o cancelamento/rescisão unilateral "
            "do plano enquanto o beneficiário estiver em internação ou tratamento de doença grave "
            "para garantir a sobrevivência ou incolumidade física, até a alta médica, "
            "independentemente da inadimplência ou modalidade contratual."
        )
        pendencias.append(
            "STJ Tema 1.082 impede a rescisão unilateral até a alta médica da internação "
            "ou tratamento."
        )
        return (
            "atencao_ou_indicio_abusividade",
            False,
            alertas,
            criterios,
            pendencias,
            "Rescisão unilateral vedada: beneficiário em internação ou tratamento de doença "
            "grave (STJ Tema 1.082).",
            prazos,
        )

    if not dias_excedidos:
        pendencias.append(
            f"Inadimplência de {inp.dias_inadimplencia_ultimos_12m} dia(s) não é superior ao "
            f"limite legal de {lim_dias} dias, consecutivos ou não, nos últimos "
            f"{janela_meses} meses."
        )
        if not notif_ok:
            alertas.append(
                f"Para eventual rescisão futura, a operadora deve enviar notificação prévia "
                f"válida até o {notif_dia}º dia de inadimplência (RN ANS nº 593/2023)."
            )
        if inp.tipo_contrato_rescisao == "individual_familiar":
            return (
                "atencao_ou_indicio_abusividade",
                False,
                alertas,
                criterios,
                pendencias,
                f"Rescisão unilateral por inadimplência não autorizada: "
                f"{inp.dias_inadimplencia_ultimos_12m} dia(s) <= {lim_dias} dias "
                "(art. 13, p.u., II).",
                prazos,
            )
        return (
            "elegivel_com_ressalvas",
            False,
            alertas,
            criterios,
            pendencias,
            f"Inadimplência de {inp.dias_inadimplencia_ultimos_12m} dia(s) (<= {lim_dias} dias): "
            "verifique cláusula contratual e notificação prévia (RN ANS nº 593/2023).",
            prazos,
        )

    criterios.append(
        f"Inadimplência ({inp.dias_inadimplencia_ultimos_12m} dias) superior a {lim_dias} dias, "
        f"consecutivos ou não, nos últimos {janela_meses} meses."
    )

    if not notif_ok:
        if not inp.notificacao_previa_valida:
            pendencias.append(
                "Ausência de notificação prévia válida com comprovação de ciência "
                "(RN ANS nº 593/2023)."
            )
        if not inp.notificacao_ate_50_dia:
            pendencias.append(
                f"Notificação não realizada até o {notif_dia}º dia de inadimplência "
                "(RN ANS nº 593/2023)."
            )
        return (
            "atencao_ou_indicio_abusividade",
            False,
            alertas,
            criterios,
            pendencias,
            "Indício de irregularidade: rescisão por inadimplência exige notificação prévia "
            f"válida até o {notif_dia}º dia (RN ANS nº 593/2023).",
            prazos,
        )

    criterios.append(
        f"Notificação prévia válida entregue até o {notif_dia}º dia de inadimplência "
        "(RN ANS nº 593/2023)."
    )
    return (
        "regular",
        True,
        alertas,
        criterios,
        pendencias,
        f"Requisitos formais de rescisão por inadimplência atendidos (> {lim_dias} dias com "
        f"notificação até o {notif_dia}º dia).",
        prazos,
    )


def _avaliar_cancelamento_pedido(
    inp: AvaliarManutencaoRescisaoAnsInput,
) -> tuple[
    AnsStatus,
    bool,
    list[str],
    list[str],
    list[str],
    str,
    list[StatutoryDeadline],
]:
    alertas: list[str] = [
        "A RN ANS nº 561/2022 aplica-se diretamente a planos individuais/familiares e coletivos "
        "por adesão; em planos coletivos empresariais, o pedido é encaminhado pelo empregador "
        "(ou diretamente à operadora se o empregador não comunicar em 30 dias)."
    ]
    criterios: list[str] = [
        f"Solicitação de cancelamento via canal '{inp.canal_solicitacao}' tem efeito imediato "
        "e irretratável após ciência (RN ANS nº 561/2022)."
    ]
    pendencias: list[str] = []
    prazos = [
        StatutoryDeadline(
            descricao="Efeito do cancelamento a pedido do beneficiário (imediato)",
            prazo_quantidade=0,
            unidade="dias_corridos",
            base_legal="RN ANS nº 561/2022",
        ),
        StatutoryDeadline(
            descricao="Prazo para operadora fornecer comprovante definitivo de cancelamento",
            prazo_quantidade=10,
            unidade="dias_uteis",
            base_legal="RN ANS nº 561/2022",
        ),
    ]

    if inp.operadora_emitiu_comprovante:
        criterios.append("Operadora emitiu comprovante/protocolo do pedido de cancelamento.")
    else:
        pendencias.append(
            "Operadora deve fornecer protocolo imediato e comprovante de cancelamento em até "
            "10 dias úteis (RN ANS nº 561/2022)."
        )

    if inp.operadora_condicionou_a_quitacao:
        pendencias.append(
            "PRÁTICA ABUSIVA: é vedado condicionar o cancelamento do plano à quitação prévia "
            "de mensalidades em atraso ou multas (RN ANS nº 561/2022)."
        )
        alertas.append(
            "Débitos anteriores permanecem cobráveis por vias regulares, mas NÃO podem impedir "
            "o cancelamento imediato."
        )
    else:
        criterios.append("Cancelamento não condicionado à quitação prévia de mensalidades.")

    if pendencias:
        return (
            "atencao_ou_indicio_abusividade",
            False,
            alertas,
            criterios,
            pendencias,
            f"{len(pendencias)} irregularidade(s) identificada(s) no cancelamento a pedido "
            "(RN ANS nº 561/2022).",
            prazos,
        )

    return (
        "regular",
        True,
        alertas,
        criterios,
        pendencias,
        "Cancelamento a pedido regular segundo a RN ANS nº 561/2022 (efeito imediato, com "
        "comprovante e sem condicionamento a quitação).",
        prazos,
    )


def avaliar_manutencao_rescisao_ans(
    inp: AvaliarManutencaoRescisaoAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AvaliarManutencaoRescisaoAnsResult:
    """Avalia manutenção (arts. 30-31), inadimplência (RN 593/Tema 1.082) e cancelamento."""
    params = load_params(competencia, reference_date=reference_date)
    cfg = params.ans.manutencao_rescisao

    tempo_meses: int | None = None
    vitalicia = False
    prazo_opcao: int | None = None
    dias_restantes: int | None = None

    if inp.modo == "demitido_aposentado":
        (
            status,
            elegivel,
            tempo_meses,
            vitalicia,
            prazo_opcao,
            dias_restantes,
            alertas,
            criterios,
            pendencias,
            resumo,
            prazos,
        ) = _avaliar_demitido_aposentado(inp, cfg)
    elif inp.modo == "inadimplencia_rescisao":
        status, elegivel, alertas, criterios, pendencias, resumo, prazos = (
            _avaliar_inadimplencia_rescisao(inp, cfg)
        )
    else:
        status, elegivel, alertas, criterios, pendencias, resumo, prazos = (
            _avaliar_cancelamento_pedido(inp)
        )

    return AvaliarManutencaoRescisaoAnsResult(
        status=status,
        modo=inp.modo,
        elegivel_ou_regular=elegivel,
        tempo_permanencia_meses=tempo_meses,
        permanencia_vitalicia=vitalicia,
        prazo_opcao_dias=prazo_opcao,
        dias_restantes_opcao=dias_restantes,
        alertas=alertas,
        criterios_atendidos=criterios,
        pendencias=pendencias,
        resumo=resumo,
        prazos_legais=prazos,
        passos_praticos=_manutencao_steps(),
        citacoes=_citacoes_manutencao(),
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_manutencao_rescisao_ans"]
