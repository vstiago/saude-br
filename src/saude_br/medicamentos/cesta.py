"""Planejador determinístico offline de cesta de medicamentos e economia SUS/PFPB/Genéricos."""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from saude_br.core.catalog_store import get_sqlite_path
from saude_br.core.citations import LegalCitation
from saude_br.core.money import format_brl_from_cents, to_cents
from saude_br.core.params import load_farmacia_popular_elenco, load_icms_uf
from saude_br.medicamentos.engine import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_RENAME_CEAF,
    FLAG_RENAME_CESAF,
    FLAG_TEM_GENERICO,
    _builtin_pfpb_index,
    _fold,
)
from saude_br.medicamentos.models import (
    VALID_UF_SET,
    BaseCalculoEconomiaCesta,
    CanalRetirada,
    CorrespondenciaApresentacaoCesta,
    ItemCestaMedicamentoInput,
    ItemCestaMedicamentoResult,
    PlanejarCestaMedicamentosInput,
    PlanejarCestaMedicamentosResult,
    ReferenciaFonteCesta,
    RoteiroCanalItem,
)

_URL_CMED = (
    "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos/precos-de-medicamentos"
)
_URL_RENAME = "https://www.gov.br/saude/pt-br/composicao/sectics/daf/rename"
_URL_PFPB = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular"
_URL_LEI_9787 = "https://www.planalto.gov.br/ccivil_03/leis/l9787.htm"

AVISO_NAO_SUBSTITUICAO = (
    "Esta ferramenta NÃO sugere substituição terapêutica entre princípios ativos diferentes. "
    "A comparação de genéricos considera exclusivamente medicamentos registrados com o mesmo "
    "princípio ativo (DCB) e apresentação equivalente. Qualquer troca entre medicamento de "
    "marca, similar ou genérico deve ser confirmada com o prescritor ou farmacêutico "
    "responsável (Lei nº 9.787/1999)."
)

CESTA_CITATIONS: tuple[LegalCitation, ...] = (
    LegalCitation(
        norma="CMED/ANVISA — Preço Máximo ao Consumidor (PMC) e PMVG",
        dispositivo="Tabelas de preços-teto por UF/alíquota de ICMS",
        url_oficial=_URL_CMED,
        resumo=(
            "Define o teto legal máximo de venda no varejo (PMC) por alíquota de ICMS da UF; "
            "não representa preço mínimo ou obrigatório de mercado."
        ),
    ),
    LegalCitation(
        norma="RENAME 2024 (Portaria GM/MS nº 6.212/2024)",
        dispositivo="Anexos CBAF, CESAF e CEAF",
        url_oficial=_URL_RENAME,
        resumo=(
            "Relação Nacional de Medicamentos Essenciais que orienta a dispensação gratuita "
            "no SUS conforme o componente da assistência farmacêutica."
        ),
    ),
    LegalCitation(
        norma=(
            "Programa Farmácia Popular do Brasil (Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)"
        ),
        dispositivo="Anexo LXXVII-A da PRC GM/MS nº 5/2017 — 41 itens 100% gratuitos",
        url_oficial=_URL_PFPB,
        resumo=(
            "Assegura gratuidade integral em farmácias credenciadas mediante receita válida, "
            "documento oficial com foto e CPF."
        ),
    ),
    LegalCitation(
        norma="Lei nº 9.787/1999",
        dispositivo=(
            "Art. 1º (insere art. 3º, XX a XXV, na Lei nº 6.360/1976) e Art. 3º (DCB/DCI no SUS)"
        ),
        url_oficial=_URL_LEI_9787,
        resumo=(
            "Define medicamentos genéricos, similares e de referência e critérios de "
            "bioequivalência (art. 1º, que altera a Lei nº 6.360/1976, art. 3º, XX a XXV), "
            "e exige o uso da DCB/DCI nas aquisições e prescrições no âmbito do SUS (art. 3º)."
        ),
    ),
)

ROTEIRO_CANAL_ORDEM: tuple[CanalRetirada, ...] = (
    "Farmácia Credenciada PFPB",
    "UBS / CBAF",
    "CEAF / LME",
    "CESAF",
    "Varejo",
    "Não encontrado",
)

_CANAL_ORIENTACOES: dict[CanalRetirada, str] = {
    "Farmácia Credenciada PFPB": (
        "Retirada gratuita em drogarias credenciadas do Programa Farmácia Popular mediante "
        "receita dentro da validade, documento oficial com foto e CPF."
    ),
    "UBS / CBAF": (
        "Dispensação gratuita na farmácia da UBS/posto municipal (Componente Básico da "
        "Assistência Farmacêutica), com receita válida e identificação/CNS."
    ),
    "CEAF / LME": (
        "Solicitação gratuita na farmácia estadual de alto custo (Componente Especializado) "
        "via processo administrativo com LME e exames previstos no PCDT aplicável."
    ),
    "CESAF": (
        "Acesso gratuito via programas estratégicos do SUS (Componente Estratégico), em unidade "
        "de referência indicada pela rede municipal/estadual de saúde."
    ),
    "Varejo": (
        "Sem canal público gratuito identificado neste catálogo. Confirme com o prescritor ou "
        "farmacêutico opções genéricas do mesmo princípio ativo (Lei nº 9.787/1999) e confira "
        "o teto legal PMC da UF na nota fiscal."
    ),
    "Não encontrado": (
        "Item não localizado no catálogo offline atual. Confira a grafia do princípio ativo "
        "ou sincronize o snapshot mensal ANVISA/CMED/RENAME."
    ),
}

# Captura força/concentração com denominador numérico opcional (ex.: 500 MG/5 ML, 100 UI/ML),
# ignorando volume de embalagem isolado (ex.: FR 150 ML).
_DOSE_TOKEN_RE = re.compile(
    r"(?<![A-Z0-9])([0-9]+(?:[.,][0-9]+)?)\s*(MCG|MG|UI|G)"
    r"(?:\s*/\s*(?:([0-9]+(?:[.,][0-9]+)?)\s*)?(ML|L))?(?![A-Z])"
)
_COMBO_SLASH_RE = re.compile(r"[A-Z]\s*/\s*[A-Z]")
_PLUS_SPACING_RE = re.compile(r"\s*\+\s*")
_NUMERIC_RATE_KEY_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_ZERO_CENTS = 0

_SALT_AND_CONNECTOR_TOKENS: frozenset[str] = frozenset(
    {
        "ACETATO",
        "BESILATO",
        "BROMETO",
        "CALCICA",
        "CALCICO",
        "CITRATO",
        "CLORIDRATO",
        "DA",
        "DE",
        "DIIDROCLORETO",
        "DIPROPIONATO",
        "DO",
        "ENANTATO",
        "FOSFATO",
        "FUMARATO",
        "HEMITARTARATO",
        "MALEATO",
        "MESILATO",
        "POTASSICA",
        "POTASSICO",
        "SODICA",
        "SODICO",
        "SODIO",
        "SUCCINATO",
        "SULFATO",
        "TARTARATO",
        "VALERATO",
    }
)


def _normalize_dose_number(raw: str) -> str:
    norm = raw.replace(",", ".")
    if "." in norm:
        int_part, frac_part = norm.split(".", 1)
        int_part = int_part.lstrip("0") or "0"
        frac_part = frac_part.rstrip("0")
        return f"{int_part}.{frac_part}" if frac_part else int_part
    return norm.lstrip("0") or "0"


def _extract_dose_tokens(folded_text: str) -> frozenset[str]:
    tokens: set[str] = set()
    for match in _DOSE_TOKEN_RE.finditer(folded_text):
        num = _normalize_dose_number(match.group(1))
        unit = match.group(2)
        denom_raw = match.group(3)
        denom_unit = match.group(4)
        if denom_unit:
            if denom_raw:
                denom_num = _normalize_dose_number(denom_raw)
                denom = denom_unit if denom_num == "1" else f"{denom_num}{denom_unit}"
            else:
                denom = denom_unit
            tokens.add(f"{num}{unit}/{denom}")
        else:
            tokens.add(f"{num}{unit}")
    return frozenset(tokens)


def _strip_dose_tokens(folded_text: str) -> str:
    cleaned = _DOSE_TOKEN_RE.sub(" ", folded_text)
    return " ".join(cleaned.split())


def _normalize_ingredient_key(folded_text: str) -> str:
    stripped = _strip_dose_tokens(folded_text)
    spaced = _PLUS_SPACING_RE.sub(" + ", stripped)
    return " ".join(spaced.split())


def _is_combo_key(key: str) -> bool:
    return "+" in key or bool(_COMBO_SLASH_RE.search(key))


def _resolve_strict_cesta_matches(
    consulta_norm: str,
    index_items: Sequence[Sequence[Any]],
) -> tuple[list[tuple[int, Sequence[Any]]], bool]:
    """Resolve itens da cesta por correspondência estrita (zero fuzzy/trigram).

    Retorna `(matches_ordenados, usou_nucleo_sem_sal)`.
    """
    q_key = _normalize_ingredient_key(consulta_norm)
    if len(q_key) < 2:
        return [], False
    q_is_combo = _is_combo_key(q_key)
    q_tokens = frozenset(tok for tok in q_key.split() if tok)
    q_has_salt = bool(q_tokens & _SALT_AND_CONNECTOR_TOKENS)

    exact_matches: list[tuple[int, Sequence[Any]]] = []
    core_matches: list[tuple[int, Sequence[Any]]] = []

    for entry in index_items:
        if not isinstance(entry, (list, tuple)) or len(entry) < 5:
            raise ValueError(
                "Entrada de índice de medicamentos inválida: mínimo 5 campos esperados."
            )
        pa_norm = _fold(str(entry[0]))
        pa_key = _normalize_ingredient_key(pa_norm)
        raw_aliases = entry[2] if isinstance(entry[2], (list, tuple)) else []
        alias_keys = [_normalize_ingredient_key(_fold(str(a))) for a in raw_aliases if a]

        cand_exact = False
        for cand_key in (pa_key, *alias_keys):
            if not cand_key or _is_combo_key(cand_key) != q_is_combo:
                continue
            if cand_key == q_key:
                cand_exact = True
                break
        if cand_exact:
            exact_matches.append((100, entry))
            continue

        # Tier 2: monofármaco sem sal especificado na consulta -> núcleo exato igual.
        if not q_is_combo and not q_has_salt and pa_key and not _is_combo_key(pa_key) and q_tokens:
            pa_core_tokens = frozenset(
                tok for tok in pa_key.split() if tok and tok not in _SALT_AND_CONNECTOR_TOKENS
            )
            if pa_core_tokens and pa_core_tokens == q_tokens:
                core_matches.append((90, entry))

    if exact_matches:
        exact_matches.sort(key=lambda pair: _fold(str(pair[1][0])))
        return exact_matches[:5], False
    if core_matches:
        core_matches.sort(key=lambda pair: _fold(str(pair[1][0])))
        return core_matches[:5], True
    return [], False


def _load_pfpb_dose_map() -> dict[str, set[frozenset[str]]]:
    elenco = load_farmacia_popular_elenco()
    out: dict[str, set[frozenset[str]]] = {}
    for item in elenco.itens:
        if item.tipo != "medicamento":
            continue
        pa_norm = _fold(item.principio_ativo_norm)
        doses = _extract_dose_tokens(_fold(item.apresentacao))
        if doses:
            out.setdefault(pa_norm, set()).add(doses)
    return out


def _escape_sql_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_valid_anvisa_status(raw_status: Any) -> bool:
    sit_norm = _fold(str(raw_status)) if raw_status is not None else ""
    return not sit_norm or sit_norm.startswith("VALID") or sit_norm.startswith("ATIV")


def _validate_int_cents(raw: Any, label: str) -> int:
    if isinstance(raw, (bool, float)) or not isinstance(raw, int):
        raise ValueError(f"Preço em centavos inválido para {label}: esperado int.")
    if raw < 0:
        raise ValueError(f"Preço em centavos negativo inválido para {label}: {raw}.")
    return raw


def _parse_pmc_map_strict(raw_map: Any) -> dict[str, int]:
    if not isinstance(raw_map, Mapping):
        raise ValueError("Mapa PMC por ICMS inválido no catálogo CMED: esperado objeto.")
    parsed: dict[str, int] = {}
    for raw_key, raw_val in raw_map.items():
        if not isinstance(raw_key, str) or not _NUMERIC_RATE_KEY_RE.fullmatch(raw_key):
            raise ValueError(f"Chave de alíquota ICMS inválida no catálogo CMED: {raw_key!r}.")
        if raw_val is None:
            continue
        cents = _validate_int_cents(raw_val, f"pmc[{raw_key}]")
        if cents > 0:
            parsed[raw_key] = cents
    return parsed


def _resolve_pmc_exact(pmc_map: dict[str, int], uf: str) -> tuple[int | None, str | None]:
    if not pmc_map:
        return None, None
    icms_table = load_icms_uf()
    if uf not in icms_table.ufs:
        raise ValueError(f"UF inválida: '{uf}'.")
    target_key = icms_table.ufs[uf].cmed_aliquota_coluna
    if target_key in pmc_map:
        return pmc_map[target_key], target_key
    target_dec = Decimal(target_key)
    nearest_key = min(
        pmc_map.keys(),
        key=lambda k: (abs(Decimal(k) - target_dec), Decimal(k)),
    )
    return pmc_map[nearest_key], nearest_key


def _rename_flag_for_component(componente: str) -> int:
    comp = componente.upper()
    if comp.startswith("CBAF"):
        return FLAG_RENAME_CBAF
    if comp.startswith("CESAF"):
        return FLAG_RENAME_CESAF
    if comp.startswith("CEAF"):
        return FLAG_RENAME_CEAF
    return 0


def _query_sqlite_index_enriched(sqlite_path: Path, consulta: str) -> list[list[Any]]:
    q_norm = _fold(consulta)
    base_norm = _normalize_ingredient_key(q_norm)
    terms: list[str] = []
    if q_norm:
        terms.append(q_norm)
    if base_norm and base_norm != q_norm and len(base_norm) >= 2:
        terms.append(base_norm)
    if base_norm and not _is_combo_key(base_norm):
        core_tokens = [
            tok for tok in base_norm.split() if tok and tok not in _SALT_AND_CONNECTOR_TOKENS
        ]
        core_term = " ".join(core_tokens)
        if core_term and core_term not in terms and len(core_term) >= 2:
            terms.append(core_term)

    pfpb_norms = {
        _fold(item.principio_ativo_norm)
        for item in load_farmacia_popular_elenco().itens
        if item.tipo == "medicamento"
    }

    ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        rows: dict[str, dict[str, Any]] = {}
        for term in terms:
            like_pat = f"%{_escape_sql_like(term)}%"
            for pa_norm, pa_label, nome_norm, cat_norm in conn.execute(
                "SELECT principio_ativo_norm, principio_ativo, nome_produto_norm, categoria_norm "
                "FROM anvisa_medicamentos "
                "WHERE principio_ativo_norm LIKE ? ESCAPE '\\' "
                "OR nome_produto_norm LIKE ? ESCAPE '\\' "
                "ORDER BY principio_ativo_norm, nome_produto_norm, numero_registro "
                "LIMIT 200",
                (like_pat, like_pat),
            ).fetchall():
                b = rows.setdefault(
                    str(pa_norm),
                    {"label": str(pa_label), "aliases": set(), "flags": 0},
                )
                if nome_norm:
                    b["aliases"].add(str(nome_norm))
                if "GENERIC" in str(cat_norm):
                    b["flags"] |= FLAG_TEM_GENERICO

            for sub_norm, sub_label, prod_norm in conn.execute(
                "SELECT substancia_norm, substancia, produto_norm "
                "FROM cmed_precos "
                "WHERE substancia_norm LIKE ? ESCAPE '\\' "
                "OR produto_norm LIKE ? ESCAPE '\\' "
                "ORDER BY substancia_norm, produto_norm, numero_registro "
                "LIMIT 200",
                (like_pat, like_pat),
            ).fetchall():
                b = rows.setdefault(
                    str(sub_norm),
                    {"label": str(sub_label), "aliases": set(), "flags": 0},
                )
                if prod_norm:
                    b["aliases"].add(str(prod_norm))
                b["flags"] |= 32

            for dcb_norm, dcb_label, componente in conn.execute(
                "SELECT dcb_norm, dcb, componente FROM rename_itens "
                "WHERE dcb_norm LIKE ? ESCAPE '\\' "
                "ORDER BY dcb_norm, componente, apresentacao "
                "LIMIT 200",
                (like_pat,),
            ).fetchall():
                b = rows.setdefault(
                    str(dcb_norm),
                    {"label": str(dcb_label), "aliases": set(), "flags": 0},
                )
                b["flags"] |= _rename_flag_for_component(str(componente))

        for pa_norm in list(rows.keys()):
            if _fold(pa_norm) in pfpb_norms:
                rows[pa_norm]["flags"] |= FLAG_FARMACIA_POPULAR

        for pfpb_norm in pfpb_norms:
            if any(term in pfpb_norm for term in terms) and pfpb_norm not in rows:
                rows[pfpb_norm] = {
                    "label": pfpb_norm.title(),
                    "aliases": set(),
                    "flags": FLAG_FARMACIA_POPULAR,
                }

        out: list[list[Any]] = []
        for pa_norm in sorted(rows.keys()):
            b = rows[pa_norm]
            shard = pa_norm[0] if pa_norm and "A" <= pa_norm[0] <= "Z" else "0"
            out.append([pa_norm, b["label"], sorted(b["aliases"])[:12], shard, b["flags"]])
        return out
    finally:
        conn.close()


def _load_detail_from_sqlite_cesta(sqlite_path: Path, pa_norm: str) -> dict[str, Any]:
    """Lê detalhe no formato exato dos shards JSON (10 campos em `c`, sem atalho SQLite)."""
    ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        anvisa = [
            [r[0], r[1], r[2], r[3], r[4], r[5]]
            for r in conn.execute(
                "SELECT nome_produto, categoria_regulatoria, numero_registro, "
                "empresa_detentora, classe_terapeutica, situacao_registro "
                "FROM anvisa_medicamentos WHERE principio_ativo_norm = ? "
                "ORDER BY nome_produto, numero_registro LIMIT 100",
                (pa_norm,),
            ).fetchall()
        ]
        cmed = [
            [r[0], r[1], r[2], r[3], r[4], json.loads(r[5]), r[6], r[7], r[8], r[9]]
            for r in conn.execute(
                "SELECT produto, apresentacao, laboratorio, numero_registro, pf_0_cents, "
                "pmc_json, pmvg_0_cents, cap, confaz_87, tarja "
                "FROM cmed_precos WHERE substancia_norm = ? "
                "ORDER BY apresentacao, produto, numero_registro LIMIT 100",
                (pa_norm,),
            ).fetchall()
        ]
        rename = [
            [r[0], r[1], r[2]]
            for r in conn.execute(
                "SELECT componente, apresentacao, anexo FROM rename_itens "
                "WHERE dcb_norm = ? ORDER BY componente, apresentacao, anexo",
                (pa_norm,),
            ).fetchall()
        ]
        return {"a": anvisa, "c": cmed, "r": rename}
    finally:
        conn.close()


def _resolve_channels(
    *,
    pfpb: bool,
    cbaf: bool,
    cesaf: bool,
    ceaf: bool,
) -> tuple[CanalRetirada, list[CanalRetirada]]:
    canais: list[CanalRetirada] = []
    if pfpb:
        canais.append("Farmácia Credenciada PFPB")
    if cbaf:
        canais.append("UBS / CBAF")
    if cesaf:
        canais.append("CESAF")
    if ceaf:
        canais.append("CEAF / LME")
    if not canais:
        return "Varejo", ["Varejo"]
    return canais[0], canais


def _extract_cmed_comparison(
    detail: dict[str, Any] | None,
    q_doses: frozenset[str],
    uf: str,
) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "apresentacao_referencia": None,
        "apresentacao_correspondencia": "indisponivel",
        "pmc_referencia_produto": None,
        "pmc_aliquota_usada": None,
        "pmc_unitario_cents": None,
        "menor_generico_produto": None,
        "menor_generico_laboratorio": None,
        "menor_generico_unitario_cents": None,
        "tem_generico_em_cmed": False,
        "observacao": None,
    }
    if detail is None:
        return empty

    generic_regs: set[str] = set()
    anvisa_rows = detail.get("a", [])
    if not isinstance(anvisa_rows, list):
        raise ValueError("Campo 'a' inválido no shard de medicamentos: esperado lista.")
    for a in anvisa_rows:
        if not isinstance(a, (list, tuple)) or len(a) < 3:
            raise ValueError("Registro ANVISA inválido no shard de medicamentos.")
        if len(a) > 5 and not _is_valid_anvisa_status(a[5]):
            continue
        cat_norm = _fold(str(a[1]))
        reg = str(a[2]).strip()
        if "GENERIC" in cat_norm and reg:
            generic_regs.add(reg)

    cmed_raw = detail.get("c", [])
    if not isinstance(cmed_raw, list):
        raise ValueError("Campo 'c' inválido no shard de medicamentos: esperado lista.")
    if not cmed_raw:
        return empty

    candidates: list[dict[str, Any]] = []
    for row in cmed_raw:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            raise ValueError("Registro CMED inválido no shard de medicamentos.")
        pmc_map = _parse_pmc_map_strict(row[5])
        pmc_cents, used_aliq = _resolve_pmc_exact(pmc_map, uf)
        if pmc_cents is None or used_aliq is None:
            continue
        produto = str(row[0]).strip()
        apresentacao = str(row[1]).strip()
        apresentacao_norm = _fold(apresentacao)
        laboratorio = str(row[2]).strip()
        numero_registro = str(row[3]).strip()
        is_generic = bool(numero_registro) and numero_registro in generic_regs
        candidates.append(
            {
                "produto": produto,
                "produto_norm": _fold(produto),
                "apresentacao": apresentacao,
                "apresentacao_norm": apresentacao_norm,
                "dose_tokens": _extract_dose_tokens(apresentacao_norm),
                "laboratorio": laboratorio,
                "numero_registro": numero_registro,
                "pmc_cents": pmc_cents,
                "aliquota_usada": f"{used_aliq}%",
                "is_generic": is_generic,
            }
        )

    if not candidates:
        return empty

    correspondencia: CorrespondenciaApresentacaoCesta
    if q_doses:
        dose_matched = [c for c in candidates if c["dose_tokens"] == q_doses]
        if not dose_matched:
            return {
                **empty,
                "apresentacao_correspondencia": "concentracao_nao_encontrada",
                "observacao": (
                    "Concentração/apresentação informada na consulta não foi localizada nas "
                    "entradas CMED deste princípio ativo; preços omitidos para evitar comparação "
                    "entre concentrações distintas."
                ),
            }
        filtered = dose_matched
        correspondencia = "exata_concentracao"
    else:
        filtered = candidates
        correspondencia = "principio_ativo"

    by_pres: dict[str, list[dict[str, Any]]] = {}
    for row in filtered:
        by_pres.setdefault(row["apresentacao_norm"], []).append(row)

    pres_key = min(
        by_pres.keys(),
        key=lambda pk: (not any(r["is_generic"] for r in by_pres[pk]), pk),
    )
    group = by_pres[pres_key]

    pmc_ref = max(
        group,
        key=lambda r: (r["pmc_cents"], r["produto_norm"], r["numero_registro"]),
    )
    generic_group = [r for r in group if r["is_generic"]]
    menor_gen: dict[str, Any] | None = None
    if generic_group:
        menor_gen = min(
            generic_group,
            key=lambda r: (r["pmc_cents"], r["produto_norm"], r["numero_registro"]),
        )

    return {
        "apresentacao_referencia": pmc_ref["apresentacao"] or None,
        "apresentacao_correspondencia": correspondencia,
        "pmc_referencia_produto": pmc_ref["produto"] or None,
        "pmc_aliquota_usada": pmc_ref["aliquota_usada"],
        "pmc_unitario_cents": int(pmc_ref["pmc_cents"]),
        "menor_generico_produto": menor_gen["produto"] if menor_gen is not None else None,
        "menor_generico_laboratorio": (
            menor_gen["laboratorio"] or None if menor_gen is not None else None
        ),
        "menor_generico_unitario_cents": (
            int(menor_gen["pmc_cents"]) if menor_gen is not None else None
        ),
        "tem_generico_em_cmed": menor_gen is not None,
        "observacao": None,
    }


def _evaluate_single_item(
    idx: int,
    item: ItemCestaMedicamentoInput,
    uf: str,
    meses_projecao: int,
    *,
    index_items: Sequence[Sequence[Any]] | None,
    shard_loader: Callable[[str], dict[str, Any] | None] | None,
    sqlite_path: Path | None,
    pfpb_dose_map: Mapping[str, set[frozenset[str]]],
) -> tuple[ItemCestaMedicamentoResult, dict[str, int | bool | None]]:
    q_norm = _fold(item.consulta)
    q_doses = _extract_dose_tokens(q_norm)
    caixas = item.caixas_por_mes
    pago_unit_cents: int | None = (
        to_cents(item.preco_referencia_pago_brl)
        if item.preco_referencia_pago_brl is not None
        else None
    )

    use_sqlite = index_items is None and sqlite_path is not None and sqlite_path.exists()
    if index_items is not None:
        source_index: Sequence[Sequence[Any]] = index_items
    elif use_sqlite and sqlite_path is not None:
        source_index = _query_sqlite_index_enriched(sqlite_path, item.consulta)
    else:
        source_index = _builtin_pfpb_index()

    matches, used_core_without_salt = _resolve_strict_cesta_matches(q_norm, source_index)
    observacoes: list[str] = []

    if not matches:
        ref_unit_cents = pago_unit_cents
        ref_fonte: ReferenciaFonteCesta = (
            "preco_pago" if pago_unit_cents is not None else "indisponivel"
        )
        custo_pago_mes = pago_unit_cents * caixas if pago_unit_cents is not None else None
        observacoes.append(
            "Medicamento não localizado com correspondência exata no catálogo offline; "
            "não tratado como gratuito."
        )
        result = ItemCestaMedicamentoResult(
            indice=idx,
            consulta=item.consulta,
            consulta_normalizada=q_norm,
            status="nao_encontrado",
            caixas_por_mes=caixas,
            preco_referencia_pago_brl=(
                format_brl_from_cents(pago_unit_cents) if pago_unit_cents is not None else None
            ),
            referencia_fonte=ref_fonte,
            canal_principal="Não encontrado",
            canais_disponiveis=["Não encontrado"],
            custo_mensal_referencia_pago_brl=(
                format_brl_from_cents(custo_pago_mes) if custo_pago_mes is not None else None
            ),
            custo_projetado_referencia_pago_brl=(
                format_brl_from_cents(custo_pago_mes * meses_projecao)
                if custo_pago_mes is not None
                else None
            ),
            custo_mensal_menor_generico_brl=None,
            custo_projetado_menor_generico_brl=None,
            custo_mensal_sus_pfpb_brl=(
                format_brl_from_cents(custo_pago_mes) if custo_pago_mes is not None else None
            ),
            custo_projetado_sus_pfpb_brl=(
                format_brl_from_cents(custo_pago_mes * meses_projecao)
                if custo_pago_mes is not None
                else None
            ),
            economia_mensal_generico_brl=(
                format_brl_from_cents(_ZERO_CENTS) if ref_unit_cents is not None else None
            ),
            economia_projetada_generico_brl=(
                format_brl_from_cents(_ZERO_CENTS) if ref_unit_cents is not None else None
            ),
            economia_mensal_sus_pfpb_brl=(
                format_brl_from_cents(_ZERO_CENTS) if ref_unit_cents is not None else None
            ),
            economia_projetada_sus_pfpb_brl=(
                format_brl_from_cents(_ZERO_CENTS) if ref_unit_cents is not None else None
            ),
            observacoes=observacoes,
        )
        return result, {
            "found": False,
            "free": False,
            "has_gen_flag": False,
            "has_gen_priced": False,
            "has_pmc": False,
            "has_paid": pago_unit_cents is not None,
            "above_pmc": False,
            "excluded_cost": pago_unit_cents is None,
            "ref_fonte_paid": pago_unit_cents is not None,
            "ref_fonte_pmc": False,
            "pago_mes": custo_pago_mes,
            "pmc_mes": None,
            "ref_base_mes": custo_pago_mes,
            "gen_scenario_mes": custo_pago_mes,
            "sus_scenario_mes": custo_pago_mes,
            "econ_gen_mes": _ZERO_CENTS if ref_unit_cents is not None else None,
            "econ_sus_mes": _ZERO_CENTS if ref_unit_cents is not None else None,
        }

    top_score, top_entry = matches[0]
    raw_flags = top_entry[4]
    if isinstance(raw_flags, bool) or not isinstance(raw_flags, int) or raw_flags < 0:
        raise ValueError("Flags de catálogo inválidas: esperado inteiro não negativo.")
    pa_norm = str(top_entry[0])
    pa_label = str(top_entry[1])
    shard_key = str(top_entry[3])
    flags = raw_flags

    if used_core_without_salt:
        observacoes.append(
            f"Sal não especificado na consulta; confirme com o prescritor ou farmacêutico "
            f"se a prescrição corresponde exatamente a '{pa_label}'."
        )

    outros_principios = [
        str(entry[1]) for _, entry in matches[1:] if _fold(str(entry[0])) != _fold(pa_norm)
    ]
    if outros_principios:
        observacoes.append(
            "A consulta correspondeu a outros princípios ativos; não houve substituição entre "
            "princípios ativos diferentes."
        )

    detail: dict[str, Any] | None = None
    if shard_loader is not None:
        shard_payload = shard_loader(shard_key)
        if shard_payload is not None:
            if not isinstance(shard_payload, dict):
                raise ValueError(f"Shard '{shard_key}' inválido: esperado objeto.")
            items_map = shard_payload.get("items", {})
            if not isinstance(items_map, dict):
                raise ValueError(f"Campo 'items' inválido no shard '{shard_key}'.")
            raw_d = items_map.get(pa_norm)
            if raw_d is not None:
                if not isinstance(raw_d, dict):
                    raise ValueError(f"Detalhe inválido para '{pa_norm}' no shard '{shard_key}'.")
                detail = raw_d
    elif use_sqlite and sqlite_path is not None:
        detail = _load_detail_from_sqlite_cesta(sqlite_path, pa_norm)

    cmed_info = _extract_cmed_comparison(detail, q_doses, uf)
    if cmed_info["observacao"]:
        observacoes.append(str(cmed_info["observacao"]))

    pmc_unit_cents: int | None = cmed_info["pmc_unitario_cents"]
    menor_gen_unit_cents: int | None = cmed_info["menor_generico_unitario_cents"]

    pfpb = bool(flags & FLAG_FARMACIA_POPULAR)
    if pfpb and q_doses:
        allowed_pfpb_doses = pfpb_dose_map.get(_fold(pa_norm))
        if allowed_pfpb_doses and q_doses not in allowed_pfpb_doses:
            pfpb = False
            observacoes.append(
                "A concentração informada não consta no elenco gratuito do Programa Farmácia "
                "Popular do Brasil para este princípio ativo."
            )

    cbaf = bool(flags & FLAG_RENAME_CBAF)
    cesaf = bool(flags & FLAG_RENAME_CESAF)
    ceaf = bool(flags & FLAG_RENAME_CEAF)
    eh_gratuito = pfpb or cbaf or cesaf or ceaf
    canal_principal, canais_disponiveis = _resolve_channels(
        pfpb=pfpb,
        cbaf=cbaf,
        cesaf=cesaf,
        ceaf=ceaf,
    )

    tem_gen_flag = bool(flags & FLAG_TEM_GENERICO)
    tem_gen_registrado = tem_gen_flag or bool(cmed_info["tem_generico_em_cmed"])

    if len(canais_disponiveis) > 1:
        observacoes.append(
            f"Disponível em múltiplos canais públicos ({', '.join(canais_disponiveis)}); "
            f"canal principal selecionado: {canal_principal}."
        )

    if pmc_unit_cents is not None and menor_gen_unit_cents is None:
        observacoes.append(
            "Nenhum medicamento genérico precificado localizado para o mesmo princípio ativo e "
            "apresentação; cenário de genérico mantém referência CMED/paga."
        )

    if pago_unit_cents is not None:
        ref_unit_cents = pago_unit_cents
        ref_fonte = "preco_pago"
    elif pmc_unit_cents is not None:
        ref_unit_cents = pmc_unit_cents
        ref_fonte = "teto_cmed_pmc"
    else:
        ref_unit_cents = None
        ref_fonte = "indisponivel"

    alerta_acima_pmc = (
        pago_unit_cents is not None
        and pmc_unit_cents is not None
        and pago_unit_cents > pmc_unit_cents
    )
    excesso_unit_cents = (
        pago_unit_cents - pmc_unit_cents
        if alerta_acima_pmc and pago_unit_cents is not None and pmc_unit_cents is not None
        else None
    )
    excesso_mes_cents = excesso_unit_cents * caixas if excesso_unit_cents is not None else None
    if alerta_acima_pmc and excesso_unit_cents is not None:
        observacoes.append(
            f"ALERTA: preço pago informado está {format_brl_from_cents(excesso_unit_cents)}/caixa "
            f"acima do teto legal PMC da UF {uf}."
        )

    custo_pago_mes = pago_unit_cents * caixas if pago_unit_cents is not None else None
    custo_pmc_mes = pmc_unit_cents * caixas if pmc_unit_cents is not None else None
    custo_ref_base_mes = ref_unit_cents * caixas if ref_unit_cents is not None else None
    custo_gen_only_mes = menor_gen_unit_cents * caixas if menor_gen_unit_cents is not None else None

    # Invariante contábil: total_referencia_base - total_cenario == economia.
    gen_scenario_mes: int | None
    econ_gen_mes: int | None
    if ref_unit_cents is not None:
        alt_gen_unit = menor_gen_unit_cents if menor_gen_unit_cents is not None else ref_unit_cents
        eff_gen_unit = min(ref_unit_cents, alt_gen_unit)
        gen_scenario_mes = eff_gen_unit * caixas
        econ_gen_mes = (ref_unit_cents - eff_gen_unit) * caixas
    else:
        gen_scenario_mes = None
        econ_gen_mes = None

    sus_scenario_mes: int | None
    econ_sus_mes: int | None
    if eh_gratuito:
        sus_scenario_mes = _ZERO_CENTS
        econ_sus_mes = ref_unit_cents * caixas if ref_unit_cents is not None else None
    elif ref_unit_cents is not None:
        alt_sus_unit = menor_gen_unit_cents if menor_gen_unit_cents is not None else ref_unit_cents
        eff_sus_unit = min(ref_unit_cents, alt_sus_unit)
        sus_scenario_mes = eff_sus_unit * caixas
        econ_sus_mes = (ref_unit_cents - eff_sus_unit) * caixas
    else:
        sus_scenario_mes = None
        econ_sus_mes = None

    excluded_cost = sus_scenario_mes is None

    result = ItemCestaMedicamentoResult(
        indice=idx,
        consulta=item.consulta,
        consulta_normalizada=q_norm,
        status="encontrado",
        caixas_por_mes=caixas,
        principio_ativo=pa_label,
        principio_ativo_norm=pa_norm,
        shard_key=shard_key,
        score=top_score,
        outros_principios_encontrados=outros_principios,
        apresentacao_referencia=cmed_info["apresentacao_referencia"],
        apresentacao_correspondencia=cmed_info["apresentacao_correspondencia"],
        pmc_referencia_produto=cmed_info["pmc_referencia_produto"],
        pmc_aliquota_usada=cmed_info["pmc_aliquota_usada"],
        pmc_unitario_brl=(
            format_brl_from_cents(pmc_unit_cents) if pmc_unit_cents is not None else None
        ),
        menor_generico_produto=cmed_info["menor_generico_produto"],
        menor_generico_laboratorio=cmed_info["menor_generico_laboratorio"],
        menor_generico_unitario_brl=(
            format_brl_from_cents(menor_gen_unit_cents)
            if menor_gen_unit_cents is not None
            else None
        ),
        preco_referencia_pago_brl=(
            format_brl_from_cents(pago_unit_cents) if pago_unit_cents is not None else None
        ),
        referencia_fonte=ref_fonte,
        alerta_acima_pmc=alerta_acima_pmc,
        excesso_unitario_pmc_brl=(
            format_brl_from_cents(excesso_unit_cents) if excesso_unit_cents is not None else None
        ),
        excesso_mensal_pmc_brl=(
            format_brl_from_cents(excesso_mes_cents) if excesso_mes_cents is not None else None
        ),
        farmacia_popular_gratuito=pfpb,
        rename_cbaf=cbaf,
        rename_cesaf=cesaf,
        rename_ceaf=ceaf,
        eh_gratuito_sus_pfpb=eh_gratuito,
        tem_generico_registrado=tem_gen_registrado,
        canal_principal=canal_principal,
        canais_disponiveis=canais_disponiveis,
        custo_mensal_referencia_pago_brl=(
            format_brl_from_cents(custo_pago_mes) if custo_pago_mes is not None else None
        ),
        custo_projetado_referencia_pago_brl=(
            format_brl_from_cents(custo_pago_mes * meses_projecao)
            if custo_pago_mes is not None
            else None
        ),
        custo_mensal_pmc_brl=(
            format_brl_from_cents(custo_pmc_mes) if custo_pmc_mes is not None else None
        ),
        custo_projetado_pmc_brl=(
            format_brl_from_cents(custo_pmc_mes * meses_projecao)
            if custo_pmc_mes is not None
            else None
        ),
        custo_mensal_menor_generico_brl=(
            format_brl_from_cents(custo_gen_only_mes) if custo_gen_only_mes is not None else None
        ),
        custo_projetado_menor_generico_brl=(
            format_brl_from_cents(custo_gen_only_mes * meses_projecao)
            if custo_gen_only_mes is not None
            else None
        ),
        custo_mensal_sus_pfpb_brl=(
            format_brl_from_cents(sus_scenario_mes) if sus_scenario_mes is not None else None
        ),
        custo_projetado_sus_pfpb_brl=(
            format_brl_from_cents(sus_scenario_mes * meses_projecao)
            if sus_scenario_mes is not None
            else None
        ),
        economia_mensal_generico_brl=(
            format_brl_from_cents(econ_gen_mes) if econ_gen_mes is not None else None
        ),
        economia_projetada_generico_brl=(
            format_brl_from_cents(econ_gen_mes * meses_projecao)
            if econ_gen_mes is not None
            else None
        ),
        economia_mensal_sus_pfpb_brl=(
            format_brl_from_cents(econ_sus_mes) if econ_sus_mes is not None else None
        ),
        economia_projetada_sus_pfpb_brl=(
            format_brl_from_cents(econ_sus_mes * meses_projecao)
            if econ_sus_mes is not None
            else None
        ),
        observacoes=observacoes,
    )
    return result, {
        "found": True,
        "free": eh_gratuito,
        "has_gen_flag": tem_gen_registrado,
        "has_gen_priced": menor_gen_unit_cents is not None,
        "has_pmc": pmc_unit_cents is not None,
        "has_paid": pago_unit_cents is not None,
        "above_pmc": alerta_acima_pmc,
        "excluded_cost": excluded_cost,
        "ref_fonte_paid": ref_fonte == "preco_pago",
        "ref_fonte_pmc": ref_fonte == "teto_cmed_pmc",
        "pago_mes": custo_pago_mes,
        "pmc_mes": custo_pmc_mes,
        "ref_base_mes": custo_ref_base_mes,
        "gen_scenario_mes": gen_scenario_mes,
        "sus_scenario_mes": sus_scenario_mes,
        "econ_gen_mes": econ_gen_mes,
        "econ_sus_mes": econ_sus_mes,
    }


def _fmt_pair(
    total_mes: int | None,
    meses_projecao: int,
) -> tuple[str | None, str | None]:
    if total_mes is None:
        return None, None
    return format_brl_from_cents(total_mes), format_brl_from_cents(total_mes * meses_projecao)


def planejar_cesta_medicamentos(
    inp: PlanejarCestaMedicamentosInput,
    *,
    index_items: Sequence[Sequence[Any]] | None = None,
    shard_loader: Callable[[str], dict[str, Any] | None] | None = None,
    sqlite_path: Path | None = None,
) -> PlanejarCestaMedicamentosResult:
    """Calcula custo mensal/projetado em centavos inteiros e roteiro SUS/PFPB/Genéricos."""
    if inp.uf not in VALID_UF_SET:
        raise ValueError(f"UF inválida: '{inp.uf}'.")
    icms_info = load_icms_uf().ufs[inp.uf]
    pfpb_dose_map = _load_pfpb_dose_map()

    effective_sqlite: Path | None = sqlite_path
    if effective_sqlite is None and index_items is None:
        default_sqlite = get_sqlite_path()
        if default_sqlite.exists():
            effective_sqlite = default_sqlite

    itens_out: list[ItemCestaMedicamentoResult] = []
    grouped_canais: dict[CanalRetirada, list[str]] = {c: [] for c in ROTEIRO_CANAL_ORDEM}
    grouped_seen: dict[CanalRetirada, set[str]] = {c: set() for c in ROTEIRO_CANAL_ORDEM}

    encontrados = 0
    nao_encontrados = 0
    gratuitos = 0
    com_generico_registrado = 0
    com_generico = 0
    sem_generico = 0
    com_preco_cmed = 0
    sem_preco_cmed = 0
    com_preco_pago = 0
    acima_pmc = 0
    excluidos_soma = 0
    ref_paid_count = 0
    ref_pmc_count = 0

    sum_pago_mes = 0
    has_sum_pago = False
    sum_pmc_mes = 0
    has_sum_pmc = False
    sum_ref_base_mes = 0
    has_sum_ref_base = False
    sum_gen_mes = 0
    has_sum_gen = False
    sum_sus_mes = 0
    has_sum_sus = False
    sum_econ_gen_mes = 0
    has_sum_econ_gen = False
    sum_econ_sus_mes = 0
    has_sum_econ_sus = False

    for idx, item in enumerate(inp.itens):
        item_res, agg = _evaluate_single_item(
            idx,
            item,
            inp.uf,
            inp.meses_projecao,
            index_items=index_items,
            shard_loader=shard_loader,
            sqlite_path=effective_sqlite,
            pfpb_dose_map=pfpb_dose_map,
        )
        itens_out.append(item_res)
        label = item_res.principio_ativo or item_res.consulta
        label_key = _fold(label)
        if label_key not in grouped_seen[item_res.canal_principal]:
            grouped_seen[item_res.canal_principal].add(label_key)
            grouped_canais[item_res.canal_principal].append(label)

        if agg["found"]:
            encontrados += 1
            if agg["has_gen_flag"]:
                com_generico_registrado += 1
            if agg["has_gen_priced"]:
                com_generico += 1
            else:
                sem_generico += 1
        else:
            nao_encontrados += 1

        if agg["free"]:
            gratuitos += 1
        if agg["has_pmc"]:
            com_preco_cmed += 1
        else:
            sem_preco_cmed += 1
        if agg["has_paid"]:
            com_preco_pago += 1
        if agg["above_pmc"]:
            acima_pmc += 1
        if agg["excluded_cost"]:
            excluidos_soma += 1
        if agg["ref_fonte_paid"]:
            ref_paid_count += 1
        if agg["ref_fonte_pmc"]:
            ref_pmc_count += 1

        pago_m = agg["pago_mes"]
        if isinstance(pago_m, int) and not isinstance(pago_m, bool):
            sum_pago_mes += pago_m
            has_sum_pago = True
        pmc_m = agg["pmc_mes"]
        if isinstance(pmc_m, int) and not isinstance(pmc_m, bool):
            sum_pmc_mes += pmc_m
            has_sum_pmc = True
        ref_m = agg["ref_base_mes"]
        if isinstance(ref_m, int) and not isinstance(ref_m, bool):
            sum_ref_base_mes += ref_m
            has_sum_ref_base = True
        gen_m = agg["gen_scenario_mes"]
        if isinstance(gen_m, int) and not isinstance(gen_m, bool):
            sum_gen_mes += gen_m
            has_sum_gen = True
        sus_m = agg["sus_scenario_mes"]
        if isinstance(sus_m, int) and not isinstance(sus_m, bool):
            sum_sus_mes += sus_m
            has_sum_sus = True
        eg_m = agg["econ_gen_mes"]
        if isinstance(eg_m, int) and not isinstance(eg_m, bool):
            sum_econ_gen_mes += eg_m
            has_sum_econ_gen = True
        es_m = agg["econ_sus_mes"]
        if isinstance(es_m, int) and not isinstance(es_m, bool):
            sum_econ_sus_mes += es_m
            has_sum_econ_sus = True

    base_calculo: BaseCalculoEconomiaCesta
    if ref_paid_count > 0 and ref_pmc_count > 0:
        base_calculo = "misto"
    elif ref_paid_count > 0:
        base_calculo = "preco_pago"
    elif ref_pmc_count > 0:
        base_calculo = "teto_cmed_pmc"
    else:
        base_calculo = "indisponivel"

    tot_pago_m, tot_pago_p = _fmt_pair(sum_pago_mes if has_sum_pago else None, inp.meses_projecao)
    tot_pmc_m, tot_pmc_p = _fmt_pair(sum_pmc_mes if has_sum_pmc else None, inp.meses_projecao)
    tot_ref_m, tot_ref_p = _fmt_pair(
        sum_ref_base_mes if has_sum_ref_base else None, inp.meses_projecao
    )
    tot_gen_m, tot_gen_p = _fmt_pair(sum_gen_mes if has_sum_gen else None, inp.meses_projecao)
    tot_sus_m, tot_sus_p = _fmt_pair(sum_sus_mes if has_sum_sus else None, inp.meses_projecao)
    econ_gen_m, econ_gen_p = _fmt_pair(
        sum_econ_gen_mes if has_sum_econ_gen else None, inp.meses_projecao
    )
    econ_sus_m, econ_sus_p = _fmt_pair(
        sum_econ_sus_mes if has_sum_econ_sus else None, inp.meses_projecao
    )

    roteiro_canais = [
        RoteiroCanalItem(
            canal=canal,
            gratuito_sus_pfpb=canal
            in {"Farmácia Credenciada PFPB", "UBS / CBAF", "CEAF / LME", "CESAF"},
            orientacao=_CANAL_ORIENTACOES[canal],
            itens=grouped_canais[canal],
            quantidade_itens=len(grouped_canais[canal]),
        )
        for canal in ROTEIRO_CANAL_ORDEM
        if grouped_canais[canal]
    ]

    nota_partes: list[str] = []
    if base_calculo == "teto_cmed_pmc":
        nota_partes.append(
            "Economia máxima teórica calculada sobre o teto legal CMED (PMC da UF), "
            "que não é preço obrigatório de venda no varejo."
        )
    elif base_calculo == "misto":
        nota_partes.append(
            "Base mista: usa o preço pago informado onde disponível e o teto legal CMED (PMC) "
            "nos demais itens precificados (economia máxima teórica para estes)."
        )
    elif base_calculo == "preco_pago":
        nota_partes.append("Economia calculada exclusivamente sobre os preços pagos informados.")
    else:
        nota_partes.append(
            "Sem preços de referência (pago ou CMED) disponíveis para estimar economia monetária."
        )
    nota_partes.append(
        "Valores de economia são limitados ao mínimo de R$ 0,00 quando a alternativa não é "
        "mais barata que a referência. Itens sem preço não são tratados como R$ 0,00."
    )
    if sem_preco_cmed > 0:
        nota_partes.append(f"{sem_preco_cmed} item(ns) sem preço PMC CMED localizado.")
    if com_generico_registrado > com_generico:
        diff_gen = com_generico_registrado - com_generico
        nota_partes.append(
            f"{diff_gen} item(ns) com genérico registrado na ANVISA sem preço genérico "
            "localizado para a apresentação/UF."
        )
    if excluidos_soma > 0:
        nota_partes.append(
            f"{excluidos_soma} item(ns) excluído(s) da soma de custo por ausência de preço "
            "e de canal gratuito."
        )

    resumo = (
        f"Cesta com {len(inp.itens)} item(ns) para UF {inp.uf} "
        f"(ICMS modal {icms_info.aliquota_pct}%, projeção de {inp.meses_projecao} mês(es)): "
        f"{encontrados} encontrado(s), {gratuitos} elegível(is) a canal gratuito SUS/PFPB, "
        f"{acima_pmc} acima do teto PMC."
    )

    return PlanejarCestaMedicamentosResult(
        uf=inp.uf,
        icms_uf_pct=str(icms_info.aliquota_pct),
        cmed_aliquota_coluna=icms_info.cmed_aliquota_coluna,
        meses_projecao=inp.meses_projecao,
        total_itens=len(inp.itens),
        itens_encontrados=encontrados,
        itens_nao_encontrados=nao_encontrados,
        itens_gratuitos_sus_pfpb=gratuitos,
        itens_com_generico_registrado=com_generico_registrado,
        itens_com_generico=com_generico,
        itens_sem_generico=sem_generico,
        itens_com_preco_cmed=com_preco_cmed,
        itens_sem_preco_cmed=sem_preco_cmed,
        itens_com_preco_pago=com_preco_pago,
        itens_acima_pmc=acima_pmc,
        itens_excluidos_soma_custo=excluidos_soma,
        base_calculo_economia=base_calculo,
        total_mensal_referencia_pago_brl=tot_pago_m,
        total_projetado_referencia_pago_brl=tot_pago_p,
        total_mensal_pmc_brl=tot_pmc_m,
        total_projetado_pmc_brl=tot_pmc_p,
        total_mensal_referencia_base_brl=tot_ref_m,
        total_projetado_referencia_base_brl=tot_ref_p,
        total_mensal_menor_generico_brl=tot_gen_m,
        total_projetado_menor_generico_brl=tot_gen_p,
        total_mensal_sus_pfpb_brl=tot_sus_m,
        total_projetado_sus_pfpb_brl=tot_sus_p,
        economia_mensal_generico_brl=econ_gen_m,
        economia_projetada_generico_brl=econ_gen_p,
        economia_mensal_sus_pfpb_brl=econ_sus_m,
        economia_projetada_sus_pfpb_brl=econ_sus_p,
        nota_economia=" ".join(nota_partes),
        itens=itens_out,
        roteiro_canais=roteiro_canais,
        resumo=resumo,
        aviso_nao_substituicao=AVISO_NAO_SUBSTITUICAO,
        citacoes=list(CESTA_CITATIONS),
    )


__all__ = [
    "AVISO_NAO_SUBSTITUICAO",
    "CESTA_CITATIONS",
    "ROTEIRO_CANAL_ORDEM",
    "planejar_cesta_medicamentos",
]
