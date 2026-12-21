"""Motores determinísticos de auditoria de planos de saúde privados (ANS)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from saude_br.ans.models import (
    AnsStatus,
    CarenciasPortabilidadeAnsInput,
    CarenciasPortabilidadeAnsResult,
    PrazosCoberturaAnsInput,
    PrazosCoberturaAnsResult,
    ReajustePlanoSaudeInput,
    ReajustePlanoSaudeResult,
)
from saude_br.core.citations import ActionStep, LegalCitation, StatutoryDeadline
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

    return PrazosCoberturaAnsResult(
        status=status,
        prazo_maximo_rn566_dias_uteis=max_wait,
        prazo_resposta_rn623_dias_uteis=resp_days,
        prazo_rn566_excedido=wait_exceeded,
        prazo_rn623_excedido=resp_exceeded,
        criterios_adi7265_atendidos=atendidos,
        criterios_adi7265_pendentes=pendentes,
        direitos=direitos,
        ressalvas=ressalvas,
        resumo=resumo,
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


__all__ = [
    "auditar_reajuste_plano_saude",
    "avaliar_carencias_e_portabilidade_ans",
    "avaliar_prazos_e_cobertura_ans",
]
