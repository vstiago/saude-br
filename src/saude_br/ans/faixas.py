"""Auditor determinístico de tabelas de faixas etárias ANS (RN 563/2022 e CONSU 6/1998)."""

from __future__ import annotations

from datetime import date

from saude_br.ans.engine import _URL_ANS, _URL_LEI_9656, _nip_steps
from saude_br.ans.models import (
    AnsStatus,
    AuditarFaixasEtariasAnsInput,
    AuditarFaixasEtariasAnsResult,
    FaixaEtariaAuditoriaItem,
)
from saude_br.core.citations import LegalCitation
from saude_br.core.money import format_brl_from_cents, from_cents, to_cents
from saude_br.core.params import load_params

_URL_LEI_10741 = "https://www.planalto.gov.br/ccivil_03/leis/2003/l10.741.htm"
_URL_STJ_TEMAS = "https://processo.stj.jus.br/repetitivos/temas_repetitivos/"


def _div_half_up_int(numerator: int, denominator: int) -> int:
    """Divisão inteira com arredondamento ROUND_HALF_UP (paridade exata com divHalfUpBigInt)."""
    if denominator <= 0:
        raise ValueError("Divisor deve ser positivo.")
    if numerator == 0:
        return 0
    negative = numerator < 0
    abs_num = -numerator if negative else numerator
    q, r = divmod(abs_num, denominator)
    rounded = q + 1 if r * 2 >= denominator else q
    return -rounded if negative else rounded


def _ratio_scale2(num: int, den: int) -> str:
    return str(from_cents(_div_half_up_int(num * 100, den)))


def _pct_change_scale2(cur: int, base: int) -> str:
    return str(from_cents(_div_half_up_int((cur - base) * 10000, base)))


def auditar_faixas_etarias_ans(
    inp: AuditarFaixasEtariasAnsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AuditarFaixasEtariasAnsResult:
    """Audita tabela completa de 10 faixas (RN 563/2022) ou 7 faixas (CONSU nº 6/1998)."""
    params = load_params(competencia, reference_date=reference_date)
    ans = params.ans

    is_rn563 = inp.regime == "rn563_10_faixas"
    labels = ans.rn563_faixas if is_rn563 else ans.consu6_faixas
    max_razao_dec = ans.rn563_max_razao_10a_1a if is_rn563 else ans.consu6_max_razao_7a_1a
    max_razao_cents = to_cents(max_razao_dec)
    limite_razao_str = str(from_cents(max_razao_cents))

    valores_cents = [to_cents(v) for v in inp.valores_faixas]
    n_faixas = len(valores_cents)
    v1 = valores_cents[0]
    v_last = valores_cents[-1]

    violacoes: list[str] = []

    # 1. Regra da razão máxima (6x) — comparação exata sem viés de arredondamento.
    teto_6x_cents = (v1 * max_razao_cents) // 100
    razao_ultima_str = _ratio_scale2(v_last, v1)
    if v_last * 100 > v1 * max_razao_cents:
        detalhe_exato = (
            f" (comparação exata em centavos: {format_brl_from_cents(v_last)} > "
            f"teto de {format_brl_from_cents(teto_6x_cents)})"
            if razao_ultima_str == limite_razao_str
            else ""
        )
        if is_rn563:
            violacoes.append(
                f"RN 563/2022 (art. 3º, I): 10ª faixa ({labels[-1]}) equivale a "
                f"{razao_ultima_str}x a 1ª faixa ({labels[0]}), acima do limite legal de "
                f"{max_razao_dec}x{detalhe_exato}."
            )
        else:
            violacoes.append(
                f"CONSU nº 6/1998: 7ª faixa ({labels[-1]}) equivale a {razao_ultima_str}x "
                f"a 1ª faixa ({labels[0]}), acima do limite legal de "
                f"{max_razao_dec}x{detalhe_exato}."
            )

    # 2. Regra geométrica RN 563 (art. 3º, II) + STJ Tema 1.016: v10 * v1 > v7 * v7.
    var_1_7_str: str | None = None
    var_7_10_str: str | None = None
    if is_rn563:
        v7 = valores_cents[6]
        teto_geom_cents = (v7 * v7) // v1
        var_1_7_str = _pct_change_scale2(v7, v1)
        var_7_10_str = _pct_change_scale2(v_last, v7)
        if v_last * v1 > v7 * v7:
            detalhe_geom = (
                f" (comparação exata em centavos: {format_brl_from_cents(v_last)} > "
                f"teto de {format_brl_from_cents(teto_geom_cents)})"
                if var_7_10_str == var_1_7_str
                else ""
            )
            violacoes.append(
                f"RN 563/2022 (art. 3º, II) e STJ Tema 1.016: variação acumulada geométrica "
                f"7ª→10ª ({var_7_10_str}%) excede a variação 1ª→7ª ({var_1_7_str}%){detalhe_geom}."
            )
        teto_ultima_cents = min(teto_6x_cents, teto_geom_cents)
    else:
        teto_ultima_cents = teto_6x_cents

    # 3. Verificação de monotonicidade (nenhuma faixa inferior à anterior).
    for idx in range(1, n_faixas):
        if valores_cents[idx] < valores_cents[idx - 1]:
            violacoes.append(
                f"Inconsistência na tabela: {idx + 1}ª faixa ({labels[idx]}: "
                f"{format_brl_from_cents(valores_cents[idx])}) é inferior à {idx}ª faixa "
                f"({labels[idx - 1]}: {format_brl_from_cents(valores_cents[idx - 1])})."
            )

    # 4. Vedação de reajuste por mudança de faixa etária para pessoa idosa (60+).
    if inp.reajuste_por_idade_aplicado and inp.idade_beneficiario is not None:
        if inp.idade_beneficiario >= ans.estatuto_idoso_idade_vedacao:
            violacoes.append(
                f"VEDAÇÃO LEGAL: reajuste por mudança de faixa etária a partir de "
                f"{ans.estatuto_idoso_idade_vedacao} anos é proibido pelo Estatuto da Pessoa Idosa "
                "(Lei nº 10.741/2003, art. 15, § 3º / STF Tema 381)."
            )
        if (
            not is_rn563
            and inp.idade_beneficiario > ans.consu6_idade_vedacao_apos_10_anos
            and inp.anos_no_plano_pre2004 is not None
            and inp.anos_no_plano_pre2004 > 10
        ):
            violacoes.append(
                f"VEDAÇÃO ESPECÍFICA (CONSU nº 6/1998): beneficiário com mais de "
                f"{ans.consu6_idade_vedacao_apos_10_anos} anos e mais de 10 anos de "
                "participação no plano não pode sofrer reajuste por faixa etária "
                "(Lei nº 9.656/1998, art. 15, parágrafo único)."
            )

    # 5. Excesso estimado na última faixa e conforme faixa_atual_indice declarada.
    excesso_ultima_cents = max(0, v_last - teto_ultima_cents)
    if inp.faixa_atual_indice is None or inp.faixa_atual_indice == n_faixas:
        excesso_mensal_cents = excesso_ultima_cents
    else:
        excesso_mensal_cents = 0
    excesso_anual_cents = excesso_mensal_cents * 12

    teto_ultima_brl = format_brl_from_cents(teto_ultima_cents)
    excesso_ultima_brl = format_brl_from_cents(excesso_ultima_cents)

    tabela: list[FaixaEtariaAuditoriaItem] = []
    for idx, val_cents in enumerate(valores_cents):
        is_last = idx == n_faixas - 1
        var_ant = _pct_change_scale2(val_cents, valores_cents[idx - 1]) if idx > 0 else None
        tabela.append(
            FaixaEtariaAuditoriaItem(
                indice=idx + 1,
                rotulo=labels[idx],
                valor_informado_brl=format_brl_from_cents(val_cents),
                variacao_anterior_pct=var_ant,
                razao_sobre_primeira=_ratio_scale2(val_cents, v1),
                teto_legal_referencia_brl=teto_ultima_brl if is_last else None,
                excesso_mensal_brl=excesso_ultima_brl if is_last else None,
            )
        )

    status: AnsStatus = "atencao_ou_indicio_abusividade" if violacoes else "regular"
    regime_label = "RN 563/2022 (10 faixas)" if is_rn563 else "CONSU nº 6/1998 (7 faixas)"
    if violacoes:
        resumo = (
            f"{len(violacoes)} alerta(s) identificado(s) na auditoria das faixas etárias "
            f"({regime_label})."
        )
    else:
        resumo = (
            f"Tabela de faixas etárias ({regime_label}) regular: razão última/1ª de "
            f"{razao_ultima_str}x (limite {limite_razao_str}x)."
        )

    citacoes = [
        LegalCitation(
            norma="RN ANS nº 563/2022",
            dispositivo="Art. 3º, I e II (10 faixas etárias)",
            url_oficial=_URL_ANS,
            resumo=(
                "Define 10 faixas (0-18 a 59+), razão máxima 6x e variação acumulada "
                "7ª→10ª não superior à variação 1ª→7ª."
            ),
        ),
        LegalCitation(
            norma="Resolução CONSU nº 6/1998",
            dispositivo="7 faixas etárias (contratos pré-2004)",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Regula 7 faixas etárias (0-17 a 70+) para contratos firmados até 2003, "
                "observada a razão máxima de 6x entre a última e a primeira faixa."
            ),
        ),
        LegalCitation(
            norma="STJ Temas 952 e 1.016",
            dispositivo="Reajuste por mudança de faixa etária",
            url_oficial=_URL_STJ_TEMAS,
            resumo=(
                "Estabelece requisitos de validade contratual, vedação de percentuais "
                "desarrazoados e aplicação da fórmula geométrica da RN 563."
            ),
        ),
        LegalCitation(
            norma="Lei nº 10.741/2003 (Estatuto da Pessoa Idosa) e STF Tema 381",
            dispositivo="Art. 15, § 3º",
            url_oficial=_URL_LEI_10741,
            resumo=(
                "Veda discriminação da pessoa idosa nos planos de saúde mediante cobrança "
                "de valores diferenciados em razão da idade (>= 60 anos)."
            ),
        ),
        LegalCitation(
            norma="Lei nº 9.656/1998",
            dispositivo="Art. 15, parágrafo único",
            url_oficial=_URL_LEI_9656,
            resumo=(
                "Veda reajuste por mudança de faixa etária para consumidor com mais de 60 anos "
                "e mais de 10 anos de participação no plano."
            ),
        ),
    ]

    return AuditarFaixasEtariasAnsResult(
        status=status,
        regime=inp.regime,
        razao_ultima_primeira=razao_ultima_str,
        limite_razao_ultima_primeira=limite_razao_str,
        variacao_1a_7a_pct=var_1_7_str,
        variacao_7a_10a_pct=var_7_10_str,
        teto_ultima_faixa_brl=teto_ultima_brl,
        excesso_mensal_estimado_brl=format_brl_from_cents(excesso_mensal_cents),
        excesso_anual_estimado_brl=format_brl_from_cents(excesso_anual_cents),
        tabela_faixas=tabela,
        violacoes_detectadas=violacoes,
        resumo=resumo,
        passos_praticos=_nip_steps(),
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["auditar_faixas_etarias_ans"]
