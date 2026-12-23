"""Motor determinístico unificado: ANVISA + CMED + RENAME + Farmácia Popular."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections.abc import Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal, cast

from saude_br.core.citations import ActionStep, LegalCitation
from saude_br.core.money import format_brl_from_cents, to_cents
from saude_br.core.params import (
    ClasseRegulatoriaControlado,
    load_controlados_antimicrobianos,
    load_farmacia_popular_elenco,
    load_icms_uf,
)
from saude_br.medicamentos.controlados import (
    CONTROLADOS_FLAGS_MASK,
    CONTROLADOS_FLAGS_VERSION,
    FLAG_ANTIMICROBIANO,
    FLAG_CONTROLADO_LISTA_A,
    FLAG_CONTROLADO_LISTA_B1,
    FLAG_CONTROLADO_LISTA_B2,
    FLAG_CONTROLADO_LISTA_C1,
    FLAG_CONTROLADO_LISTA_C2,
    FLAG_CONTROLADO_LISTA_C3,
    FLAG_CONTROLADO_LISTA_C5,
    FLAG_RETENCAO_GLP1,
    build_substance_class_map,
    classificar_receita_medicamento,
    classify_dcb_matches,
    flags_from_classes,
    validate_flags_int,
)
from saude_br.medicamentos.models import (
    AuditarPrecoCmedInput,
    AuditarPrecoCmedResult,
    ConsultarMedicamentoInput,
    ConsultarMedicamentoResult,
    MedicamentoMatchItem,
)

FLAG_FARMACIA_POPULAR = 1
FLAG_RENAME_CBAF = 2
FLAG_RENAME_CESAF = 4
FLAG_RENAME_CEAF = 8
FLAG_TEM_GENERICO = 16
FLAG_TEM_PRECO_CMED = 32

_URL_ANVISA = "https://dados.anvisa.gov.br/dados/"
_URL_CMED = (
    "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos/precos-de-medicamentos"
)
_URL_PFPB = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular"
_URL_PROCON = "https://www.consumidor.gov.br/"

_MEDS_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="ANVISA — Dados Abertos de Medicamentos e Lei nº 9.787/1999",
        dispositivo="Registro sanitário, genéricos e similares",
        url_oficial=_URL_ANVISA,
        resumo="Identificação regulatória de princípios ativos (DCB) e equivalentes registrados.",
    ),
    LegalCitation(
        norma="CMED/ANVISA — Preço Máximo ao Consumidor (PMC) e PMVG",
        dispositivo="Tabela de preços-teto por alíquota de ICMS",
        url_oficial=_URL_CMED,
        resumo="Limites legais de venda no varejo (PMC) e em compras públicas/CAP (PMVG).",
    ),
    LegalCitation(
        norma="Portarias GM/MS nº 6.613/2025 e nº 12.091/2026 (PFPB)",
        dispositivo="41 itens 100% gratuitos",
        url_oficial=_URL_PFPB,
        resumo="Elenco gratuito do Programa Farmácia Popular mediante receita válida.",
    ),
]


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _trigrams(text: str) -> set[str]:
    padded = f"  {text}  "
    if len(padded) < 3:
        return {padded}
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def _score_candidate(query_norm: str, pa_norm: str, aliases: Sequence[str]) -> int:
    candidates = [pa_norm, *aliases]
    best = 0
    q_tokens = set(query_norm.split())
    q_tri = _trigrams(query_norm)
    for cand in candidates:
        if not cand:
            continue
        if cand == query_norm:
            return 100
        if cand.startswith(query_norm):
            best = max(best, 92)
            continue
        if query_norm in cand:
            best = max(best, 84)
            continue
        c_tokens = set(cand.split())
        if q_tokens and q_tokens.issubset(c_tokens):
            best = max(best, 78)
            continue
        c_tri = _trigrams(cand)
        union = len(q_tri | c_tri)
        if union > 0:
            jaccard = round((len(q_tri & c_tri) / union) * 100)
            if jaccard >= 25:
                best = max(best, min(75, jaccard))
    return best


def search_meds_index(
    consulta: str,
    index_items: Sequence[Sequence[Any]],
    *,
    limite: int = 10,
) -> list[tuple[int, Sequence[Any]]]:
    """Busca determinística/fuzzy no índice global `[pa_norm, pa_label, aliases, shard, flags]`."""
    q_norm = _fold(consulta)
    if len(q_norm) < 2:
        return []
    scored: list[tuple[int, Sequence[Any]]] = []
    for entry in index_items:
        pa_norm = str(entry[0])
        aliases = [str(a) for a in entry[2]] if len(entry) > 2 and entry[2] else []
        score = _score_candidate(q_norm, pa_norm, aliases)
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1][0])))
    return scored[:limite]


def resolve_pmc_for_uf(
    pmc_by_icms_cents: dict[str, int],
    uf: str,
) -> tuple[int | None, str | None]:
    """Resolve o PMC em centavos para a alíquota interna de ICMS da UF (exata ou mais próxima)."""
    if not pmc_by_icms_cents:
        return None, None
    icms_table = load_icms_uf()
    entry = icms_table.ufs[uf.upper()]
    target_key = entry.cmed_aliquota_coluna
    if target_key in pmc_by_icms_cents:
        return pmc_by_icms_cents[target_key], target_key
    target_dec = Decimal(target_key)
    nearest_key = min(
        pmc_by_icms_cents.keys(),
        key=lambda k: (abs(Decimal(k) - target_dec), Decimal(k)),
    )
    return pmc_by_icms_cents[nearest_key], nearest_key


def _builtin_pfpb_index() -> list[list[Any]]:
    """Índice mínimo fallback quando catálogo ANVISA/CMED completo não está montado."""
    elenco = load_farmacia_popular_elenco()
    seen: set[str] = set()
    rows: list[list[Any]] = []
    for item in elenco.itens:
        norm = _fold(item.principio_ativo_norm)
        if norm in seen:
            continue
        seen.add(norm)
        shard = norm[0] if norm and "A" <= norm[0] <= "Z" else "0"
        rows.append([norm, item.principio_ativo, [], shard, FLAG_FARMACIA_POPULAR])
    return rows


def _query_sqlite_index(sqlite_path: Path, consulta: str) -> list[list[Any]]:
    q_norm = _fold(consulta)
    like_pat = f"%{q_norm}%"
    conn = sqlite3.connect(str(sqlite_path))
    try:
        rows: dict[str, dict[str, Any]] = {}
        cur = conn.execute(
            "SELECT principio_ativo_norm, principio_ativo, nome_produto_norm, categoria_norm "
            "FROM anvisa_medicamentos "
            "WHERE principio_ativo_norm LIKE ? OR nome_produto_norm LIKE ? LIMIT 200",
            (like_pat, like_pat),
        )
        for pa_norm, pa_label, nome_norm, cat_norm in cur.fetchall():
            b = rows.setdefault(
                pa_norm,
                {"label": pa_label, "aliases": set(), "flags": 0},
            )
            if nome_norm:
                b["aliases"].add(nome_norm)
            if "GENERIC" in str(cat_norm):
                b["flags"] |= FLAG_TEM_GENERICO

        cur_cmed = conn.execute(
            "SELECT substancia_norm, substancia, produto_norm FROM cmed_precos "
            "WHERE substancia_norm LIKE ? OR produto_norm LIKE ? LIMIT 200",
            (like_pat, like_pat),
        )
        for sub_norm, sub_label, prod_norm in cur_cmed.fetchall():
            b = rows.setdefault(
                sub_norm,
                {"label": sub_label, "aliases": set(), "flags": 0},
            )
            if prod_norm:
                b["aliases"].add(prod_norm)
            b["flags"] |= FLAG_TEM_PRECO_CMED

        ctrl_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='anvisa_controlados'"
        ).fetchone()
        sqlite_ctrl_map: dict[str, ClasseRegulatoriaControlado] = {}
        if ctrl_exists:
            valid_classes = {
                "lista_a",
                "lista_b1",
                "lista_b2",
                "lista_c1",
                "lista_c2",
                "lista_c3",
                "lista_c5",
                "antimicrobiano",
                "retencao_glp1",
            }
            for sub_norm, cls_name in conn.execute(
                "SELECT substancia_norm, classe_regulatoria FROM anvisa_controlados"
            ).fetchall():
                cls_str = str(cls_name)
                if cls_str in valid_classes:
                    sqlite_ctrl_map[str(sub_norm)] = cast(ClasseRegulatoriaControlado, cls_str)

        out: list[list[Any]] = []
        for pa_norm in sorted(rows.keys()):
            b = rows[pa_norm]
            if sqlite_ctrl_map:
                _, matched_classes = classify_dcb_matches(pa_norm, sqlite_ctrl_map)
                b["flags"] |= flags_from_classes(matched_classes)
            shard = pa_norm[0] if pa_norm and "A" <= pa_norm[0] <= "Z" else "0"
            out.append([pa_norm, b["label"], sorted(b["aliases"])[:12], shard, b["flags"]])
        return out
    finally:
        conn.close()


def _load_detail_from_sqlite(sqlite_path: Path, pa_norm: str) -> dict[str, Any]:
    conn = sqlite3.connect(str(sqlite_path))
    try:
        anvisa = [
            [r[0], r[1], r[2], r[3], r[4], r[5]]
            for r in conn.execute(
                "SELECT nome_produto, categoria_regulatoria, numero_registro, "
                "empresa_detentora, classe_terapeutica, situacao_registro "
                "FROM anvisa_medicamentos WHERE principio_ativo_norm = ? LIMIT 50",
                (pa_norm,),
            ).fetchall()
        ]
        cmed = [
            [r[0], r[1], r[2], r[3], r[4], json.loads(r[5]), r[6], r[7], r[8], r[9]]
            for r in conn.execute(
                "SELECT produto, apresentacao, laboratorio, numero_registro, pf_0_cents, "
                "pmc_json, pmvg_0_cents, cap, confaz_87, tarja "
                "FROM cmed_precos WHERE substancia_norm = ? LIMIT 50",
                (pa_norm,),
            ).fetchall()
        ]
        rename = [
            [r[0], r[1], r[2]]
            for r in conn.execute(
                "SELECT componente, apresentacao, anexo FROM rename_itens WHERE dcb_norm = ?",
                (pa_norm,),
            ).fetchall()
        ]
        return {"a": anvisa, "c": cmed, "r": rename}
    finally:
        conn.close()


def consultar_medicamento_unificado(
    inp: ConsultarMedicamentoInput,
    *,
    index_items: Sequence[Sequence[Any]] | None = None,
    shard_loader: Callable[[str], dict[str, Any] | None] | None = None,
    sqlite_path: Path | None = None,
) -> ConsultarMedicamentoResult:
    """Cruza ANVISA, CMED (PMC por UF/ICMS), RENAME e Farmácia Popular em 1 busca."""
    icms_info = load_icms_uf().ufs[inp.uf]
    q_norm = _fold(inp.consulta)

    if index_items is not None:
        source_index: Sequence[Sequence[Any]] = index_items
    elif sqlite_path is not None and sqlite_path.exists():
        source_index = _query_sqlite_index(sqlite_path, inp.consulta)
    else:
        source_index = _builtin_pfpb_index()

    matches = search_meds_index(inp.consulta, source_index, limite=inp.limite)
    ctrl_table = load_controlados_antimicrobianos()
    ctrl_sub_map = build_substance_class_map(ctrl_table)
    resultados: list[MedicamentoMatchItem] = []

    for score, entry in matches:
        pa_norm = str(entry[0])
        pa_label = str(entry[1])
        shard_key = str(entry[3])
        flags = validate_flags_int(entry[4])

        detail: dict[str, Any] | None = None
        if shard_loader is not None:
            shard_payload = shard_loader(shard_key)
            if shard_payload is not None:
                items_map = shard_payload.get("items", {})
                if isinstance(items_map, dict):
                    raw_d = items_map.get(pa_norm)
                    if isinstance(raw_d, dict):
                        detail = raw_d
        elif sqlite_path is not None and sqlite_path.exists():
            detail = _load_detail_from_sqlite(sqlite_path, pa_norm)

        genericos: list[str] = []
        similares: list[str] = []
        pmc_uf_brl: str | None = None
        pmc_aliq: str | None = None
        pmvg_0_brl: str | None = None
        rename_comps: list[str] = []

        if detail is not None:
            for a in detail.get("a", []):
                cat_norm = _fold(str(a[1]))
                if "GENERIC" in cat_norm and len(genericos) < 8:
                    genericos.append(str(a[0]))
                elif "SIMILAR" in cat_norm and len(similares) < 8:
                    similares.append(str(a[0]))
            cmed_list = detail.get("c", [])
            if cmed_list:
                pmc_map = {str(k): int(v) for k, v in dict(cmed_list[0][5]).items()}
                pmc_cents, used_aliq = resolve_pmc_for_uf(pmc_map, inp.uf)
                if pmc_cents is not None:
                    pmc_uf_brl = format_brl_from_cents(pmc_cents)
                    pmc_aliq = f"{used_aliq}%"
                pmvg_raw = cmed_list[0][6]
                if pmvg_raw is not None:
                    pmvg_0_brl = format_brl_from_cents(int(pmvg_raw))
            rename_comps = sorted({str(r[0]) for r in detail.get("r", [])})

        resultados.append(
            MedicamentoMatchItem(
                principio_ativo=pa_label,
                principio_ativo_norm=pa_norm,
                shard_key=shard_key,
                score=score,
                farmacia_popular_gratuito=bool(flags & FLAG_FARMACIA_POPULAR),
                rename_cbaf=bool(flags & FLAG_RENAME_CBAF),
                rename_cesaf=bool(flags & FLAG_RENAME_CESAF),
                rename_ceaf=bool(flags & FLAG_RENAME_CEAF),
                tem_generico=bool(flags & FLAG_TEM_GENERICO),
                tem_preco_cmed=bool(flags & FLAG_TEM_PRECO_CMED),
                genericos_amostra=genericos,
                similares_amostra=similares,
                pmc_uf_brl=pmc_uf_brl,
                pmc_aliquota_usada=pmc_aliq,
                pmvg_0_brl=pmvg_0_brl,
                rename_componentes=rename_comps,
                classificacao_receita=classificar_receita_medicamento(
                    pa_norm,
                    flags,
                    table=ctrl_table,
                    substance_map=ctrl_sub_map,
                ),
            )
        )

    resumo = (
        f"{len(resultados)} resultado(s) encontrado(s) para '{q_norm}' "
        f"(UF {inp.uf}, ICMS modal {icms_info.aliquota_pct}%)."
        if resultados
        else f"Nenhum princípio ativo ou marca encontrada para '{q_norm}'."
    )
    return ConsultarMedicamentoResult(
        consulta_normalizada=q_norm,
        uf=inp.uf,
        icms_uf_pct=str(icms_info.aliquota_pct),
        resultados=resultados,
        total_encontrados=len(resultados),
        resumo=resumo,
        citacoes=list(_MEDS_CITATIONS),
    )


def auditar_preco_cmed(
    inp: AuditarPrecoCmedInput,
    *,
    index_items: Sequence[Sequence[Any]] | None = None,
    shard_loader: Callable[[str], dict[str, Any] | None] | None = None,
    sqlite_path: Path | None = None,
) -> AuditarPrecoCmedResult:
    """Compara o preço cobrado na farmácia com o teto regulado CMED (PMC/PMVG) em centavos."""
    q_norm = _fold(inp.consulta)
    cobrado_cents = to_cents(inp.preco_cobrado)
    tipo_teto: Literal["PMC", "PMVG"] = "PMVG" if inp.compra_publica_pmvg else "PMC"

    teto_cents: int | None = None
    aliquota_usada: str | None = None

    if inp.pmc_teto_override is not None:
        teto_cents = to_cents(inp.pmc_teto_override)
        aliquota_usada = f"{load_icms_uf().ufs[inp.uf].cmed_aliquota_coluna}%"
    else:
        search_res = consultar_medicamento_unificado(
            ConsultarMedicamentoInput(consulta=inp.consulta, uf=inp.uf, limite=1),
            index_items=index_items,
            shard_loader=shard_loader,
            sqlite_path=sqlite_path,
        )
        if search_res.resultados:
            top = search_res.resultados[0]
            if inp.compra_publica_pmvg and top.pmvg_0_brl:
                raw = top.pmvg_0_brl.replace("R$", "").strip().replace(".", "").replace(",", ".")
                teto_cents = to_cents(raw)
                aliquota_usada = "0%"
            elif not inp.compra_publica_pmvg and top.pmc_uf_brl:
                raw = top.pmc_uf_brl.replace("R$", "").strip().replace(".", "").replace(",", ".")
                teto_cents = to_cents(raw)
                aliquota_usada = top.pmc_aliquota_usada

    passos = [
        ActionStep(
            ordem=1,
            canal="Farmácia / Estabelecimento",
            acao=(
                "Conferir a apresentação exata (concentração e quantidade de comprimidos/mL) "
                "na nota fiscal e comparar com a lista oficial vigente da CMED."
            ),
            documentos_sugeridos=["Nota/cupom fiscal", "Embalagem ou registro ANVISA"],
        ),
        ActionStep(
            ordem=2,
            canal="CMED / ANVISA e Procon",
            acao=(
                "Em caso de cobrança acima do teto permitido, registrar denúncia à Secretaria "
                "Executiva da CMED e ao Procon estadual/municipal (ou consumidor.gov.br)."
            ),
            documentos_sugeridos=["Cupom fiscal legível", "Print ou foto da tabela CMED"],
            url_oficial=_URL_PROCON,
        ),
    ]

    if teto_cents is None:
        return AuditarPrecoCmedResult(
            status="sem_referencia_cmed",
            consulta_normalizada=q_norm,
            uf=inp.uf,
            tipo_teto=tipo_teto,
            preco_cobrado_brl=format_brl_from_cents(cobrado_cents),
            resumo=(
                f"Não foi localizada referência de {tipo_teto} CMED no catálogo local para "
                f"'{q_norm}'. Verifique a apresentação exata ou sincronize o snapshot mensal."
            ),
            passos_praticos=passos,
            citacoes=list(_MEDS_CITATIONS),
        )

    diff_cents = cobrado_cents - teto_cents
    if diff_cents > 0:
        pct = (Decimal(diff_cents) * Decimal("100") / Decimal(teto_cents)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return AuditarPrecoCmedResult(
            status="acima_do_teto",
            consulta_normalizada=q_norm,
            uf=inp.uf,
            tipo_teto=tipo_teto,
            aliquota_icms_usada=aliquota_usada,
            preco_cobrado_brl=format_brl_from_cents(cobrado_cents),
            teto_cmed_brl=format_brl_from_cents(teto_cents),
            diferenca_brl=format_brl_from_cents(diff_cents),
            percentual_acima=str(pct),
            resumo=(
                f"Preço cobrado ({format_brl_from_cents(cobrado_cents)}) está "
                f"{format_brl_from_cents(diff_cents)} ({pct}%) ACIMA do teto {tipo_teto} "
                f"({format_brl_from_cents(teto_cents)}) para UF {inp.uf}."
            ),
            passos_praticos=passos,
            citacoes=list(_MEDS_CITATIONS),
        )

    return AuditarPrecoCmedResult(
        status="dentro_do_teto",
        consulta_normalizada=q_norm,
        uf=inp.uf,
        tipo_teto=tipo_teto,
        aliquota_icms_usada=aliquota_usada,
        preco_cobrado_brl=format_brl_from_cents(cobrado_cents),
        teto_cmed_brl=format_brl_from_cents(teto_cents),
        diferenca_brl=format_brl_from_cents(diff_cents),
        percentual_acima="0.00",
        resumo=(
            f"Preço cobrado ({format_brl_from_cents(cobrado_cents)}) está DENTRO do teto "
            f"{tipo_teto} ({format_brl_from_cents(teto_cents)}) para UF {inp.uf}."
        ),
        passos_praticos=passos[:1],
        citacoes=list(_MEDS_CITATIONS),
    )


__all__ = [
    "CONTROLADOS_FLAGS_MASK",
    "CONTROLADOS_FLAGS_VERSION",
    "FLAG_ANTIMICROBIANO",
    "FLAG_CONTROLADO_LISTA_A",
    "FLAG_CONTROLADO_LISTA_B1",
    "FLAG_CONTROLADO_LISTA_B2",
    "FLAG_CONTROLADO_LISTA_C1",
    "FLAG_CONTROLADO_LISTA_C2",
    "FLAG_CONTROLADO_LISTA_C3",
    "FLAG_CONTROLADO_LISTA_C5",
    "FLAG_FARMACIA_POPULAR",
    "FLAG_RENAME_CBAF",
    "FLAG_RENAME_CEAF",
    "FLAG_RENAME_CESAF",
    "FLAG_RETENCAO_GLP1",
    "FLAG_TEM_GENERICO",
    "FLAG_TEM_PRECO_CMED",
    "auditar_preco_cmed",
    "classificar_receita_medicamento",
    "consultar_medicamento_unificado",
    "resolve_pmc_for_uf",
    "search_meds_index",
]
