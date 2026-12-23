"""Consulta offline determinística de operadoras ANS (CADOP, IDSS e IGR/NIP)."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import urllib.parse
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from saude_br.ans.models import (
    VALID_UF_SET,
    AnsOperadoraSituacao,
    ConsultarOperadoraAnsInput,
    ConsultarOperadoraAnsResult,
    OperadoraAnsItem,
)
from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    LegalCitation,
)

AVISO_NAO_COMERCIAL_OPERADORAS_ANS = (
    "Aviso não comercial: este resultado NÃO faz recomendação comercial de contratação nem "
    "ranking promocional de operadoras. Exibe exclusivamente indicadores públicos oficiais da "
    "ANS (CADOP, IDSS e IGR/NIP) com suas respectivas datas de referência."
)

_URL_ANS_DADOS_ABERTOS = (
    "https://www.gov.br/ans/pt-br/acesso-a-informacao/perfil-do-setor/dados-abertos-1"
)
_URL_ANS_IDSS = (
    "https://www.gov.br/ans/pt-br/assuntos/informacoes-e-avaliacoes-de-operadoras/qualificacao-ans"
)
_URL_ANS_IGR = (
    "https://www.gov.br/ans/pt-br/assuntos/informacoes-e-avaliacoes-de-operadoras/"
    "indice-geral-de-reclamacoes-igr"
)
_URL_ANS_CANAIS = (
    "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1"
)

OPERADORAS_ANS_CITATIONS: tuple[LegalCitation, ...] = (
    LegalCitation(
        norma="Portal de Dados Abertos da ANS (CADOP)",
        dispositivo="Cadastro de operadoras ativas e canceladas",
        url_oficial=_URL_ANS_DADOS_ABERTOS,
        resumo=(
            "Base pública oficial de pessoas jurídicas reguladas pela ANS com registro, "
            "situação cadastral, modalidade e município/UF."
        ),
    ),
    LegalCitation(
        norma="Programa de Qualificação de Operadoras — IDSS (ANS)",
        dispositivo="Índice de Desempenho da Saúde Suplementar (escala 0,0000 a 1,0000)",
        url_oficial=_URL_ANS_IDSS,
        resumo=(
            "Avaliação anual oficial do desempenho das operadoras com indicação explícita "
            "do ano-base de referência."
        ),
    ),
    LegalCitation(
        norma="RN ANS nº 641, de 05/08/2025 e RN ANS nº 489/2022",
        dispositivo="Arts. 101 e 102 (Índice Geral de Reclamações — IGR)",
        url_oficial=_URL_ANS_IGR,
        resumo=(
            "Disciplina o cálculo e a divulgação do Índice Geral de Reclamações (IGR) e "
            "indicadores de atendimento/NIP por competência."
        ),
    ),
    LegalCitation(
        norma="RN ANS nº 623/2024",
        dispositivo=(
            "Atendimento, prazos de resposta e Notificação de Intermediação Preliminar (NIP)"
        ),
        url_oficial=_URL_ANS_CANAIS,
        resumo=(
            "Regras de relacionamento com beneficiários, resposta protocolada e intermediação "
            "de conflitos via Disque ANS (0800 701 9656)."
        ),
    ),
)

_REGISTRO_ANS_RE = re.compile(r"^[0-9]{6}$")
_ANO_RE = re.compile(r"^[0-9]{4}$")
_COMPETENCIA_RE = re.compile(r"^[0-9]{4}-(?:0[1-9]|1[0-2])$")
_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_STRICT_DEC_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")
_REQUIRED_ROW_LEN = 14
_ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "snapshot_tag",
        "ano_base_idss",
        "competencia_igr",
        "modalidades",
        "ufs",
        "municipios",
        "rows",
    }
)
_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
_Q_IDSS = Decimal("0.0001")
_Q_PCT = Decimal("0.01")


@runtime_checkable
class _CatalogStoreLike(Protocol):
    def get_sqlite_path(self) -> Path: ...


def _fold_ans(value: str) -> str:
    """Normaliza texto para busca ASCII minúscula (NFKD sem marcas combinantes)."""
    nfkd = unicodedata.normalize("NFKD", value)
    ascii_only = nfkd.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.lower().split())


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_str_table(value: Any, name: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"Payload operadoras ANS inválido: '{name}' deve ser lista de strings.")
    out: list[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str):
            raise ValueError(f"Payload operadoras ANS inválido: '{name}[{idx}]' deve ser string.")
        out.append(item)
    return out


def _validate_optional_pattern(
    value: Any,
    pattern: re.Pattern[str],
    label: str,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.match(value):
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' malformado ({value!r}).")
    return value


def _validate_optional_iso_date(value: Any, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' inválido ({value!r}).")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(
            f"Payload operadoras ANS inválido: '{label}' inexistente no calendário ({value!r})."
        ) from exc
    return value


def _validate_optional_decimal(
    value: Any,
    label: str,
    *,
    max_value: Decimal | None,
    quant: Decimal,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _STRICT_DEC_RE.match(value):
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' inválido ({value!r}).")
    try:
        dec = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(
            f"Payload operadoras ANS inválido: '{label}' não é decimal válido ({value!r})."
        ) from exc
    if not dec.is_finite() or dec < _ZERO:
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' fora de faixa ({value!r}).")
    if max_value is not None and dec > max_value:
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' fora de faixa ({value!r}).")
    quantized = dec.quantize(quant, rounding=ROUND_HALF_UP)
    if max_value is not None and quantized > max_value:
        raise ValueError(f"Payload operadoras ANS inválido: '{label}' fora de faixa ({value!r}).")
    return format(quantized, "f")


def _validate_and_decode_payload(
    payload: Any,
) -> tuple[list[OperadoraAnsItem], str | None, str | None]:
    if not isinstance(payload, dict):
        raise ValueError("Payload operadoras ANS inválido: objeto JSON esperado.")
    unknown_keys = [k for k in payload if k not in _ALLOWED_PAYLOAD_KEYS]
    if unknown_keys:
        raise ValueError(
            f"Payload operadoras ANS inválido: chave(s) desconhecida(s): {unknown_keys!r}."
        )
    if "schema_version" in payload:
        sv = payload["schema_version"]
        if not _is_strict_int(sv) or sv != 2:
            raise ValueError(
                f"Payload operadoras ANS inválido: 'schema_version' deve ser 2 (recebido: {sv!r})."
            )
    if "snapshot_tag" in payload and not isinstance(payload["snapshot_tag"], str):
        raise ValueError("Payload operadoras ANS inválido: 'snapshot_tag' deve ser string.")
    for required in ("modalidades", "ufs", "municipios", "rows"):
        if required not in payload:
            raise ValueError(f"Payload operadoras ANS inválido: campo '{required}' ausente.")

    ano_base = _validate_optional_pattern(payload.get("ano_base_idss"), _ANO_RE, "ano_base_idss")
    comp_igr = _validate_optional_pattern(
        payload.get("competencia_igr"), _COMPETENCIA_RE, "competencia_igr"
    )
    modalidades = _validate_str_table(payload["modalidades"], "modalidades")
    ufs = _validate_str_table(payload["ufs"], "ufs")
    for idx, uf_val in enumerate(ufs):
        if uf_val != "" and uf_val not in VALID_UF_SET:
            raise ValueError(
                f"Payload operadoras ANS inválido: 'ufs[{idx}]' inválida ({uf_val!r})."
            )
    municipios = _validate_str_table(payload["municipios"], "municipios")

    raw_rows = payload["rows"]
    if not isinstance(raw_rows, list):
        raise ValueError("Payload operadoras ANS inválido: 'rows' deve ser lista.")

    items: list[OperadoraAnsItem] = []
    for idx, row in enumerate(raw_rows):
        if not isinstance(row, (list, tuple)) or len(row) != _REQUIRED_ROW_LEN:
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}]' deve conter "
                f"{_REQUIRED_ROW_LEN} elementos."
            )
        reg = row[0]
        if not isinstance(reg, str) or not _REGISTRO_ANS_RE.match(reg):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][0]' registro_ans inválido "
                f"({reg!r})."
            )
        razao = row[1]
        if not isinstance(razao, str) or not razao.strip():
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][1]' razao_social inválida."
            )
        fantasia = row[2]
        if not isinstance(fantasia, str):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][2]' nome_fantasia inválida."
            )
        mod_idx, uf_idx, mun_idx, sit_flag = row[3], row[4], row[5], row[6]
        if not _is_strict_int(mod_idx) or not (0 <= mod_idx < len(modalidades)):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][3]' índice de modalidade inválido."
            )
        if not _is_strict_int(uf_idx) or not (0 <= uf_idx < len(ufs)):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][4]' índice de UF inválido."
            )
        if not _is_strict_int(mun_idx) or not (0 <= mun_idx < len(municipios)):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][5]' índice de município inválido."
            )
        if not _is_strict_int(sit_flag) or sit_flag not in (0, 1):
            raise ValueError(
                f"Payload operadoras ANS inválido: 'rows[{idx}][6]' situacao deve ser 0 ou 1."
            )
        situacao: AnsOperadoraSituacao = "ativa" if sit_flag == 1 else "cancelada"

        items.append(
            OperadoraAnsItem(
                registro_ans=reg,
                razao_social=razao,
                nome_fantasia=fantasia,
                modalidade=modalidades[mod_idx],
                uf=ufs[uf_idx],
                municipio=municipios[mun_idx],
                situacao=situacao,
                nota_idss=_validate_optional_decimal(
                    row[7], f"rows[{idx}].nota_idss", max_value=_ONE, quant=_Q_IDSS
                ),
                ano_base_idss=_validate_optional_pattern(
                    row[8], _ANO_RE, f"rows[{idx}].ano_base_idss"
                ),
                igr=_validate_optional_decimal(
                    row[9], f"rows[{idx}].igr", max_value=None, quant=_Q_PCT
                ),
                resolutividade_nip_pct=_validate_optional_decimal(
                    row[10],
                    f"rows[{idx}].resolutividade_nip_pct",
                    max_value=_HUNDRED,
                    quant=_Q_PCT,
                ),
                competencia_igr=_validate_optional_pattern(
                    row[11], _COMPETENCIA_RE, f"rows[{idx}].competencia_igr"
                ),
                data_registro_ans=_validate_optional_iso_date(
                    row[12], f"rows[{idx}].data_registro_ans"
                ),
                data_cancelamento=_validate_optional_iso_date(
                    row[13], f"rows[{idx}].data_cancelamento"
                ),
            )
        )

    return items, ano_base, comp_igr


def _filter_and_rank(
    items: list[OperadoraAnsItem],
    inp: ConsultarOperadoraAnsInput,
) -> tuple[int, list[OperadoraAnsItem]]:
    consulta = inp.consulta
    is_exact_reg_query = bool(_REGISTRO_ANS_RE.match(consulta))
    needle = _fold_ans(consulta)
    tokens = needle.split(" ") if needle else []

    matches: list[tuple[tuple[int, int, int, str], OperadoraAnsItem]] = []
    for item in items:
        if inp.uf is not None and item.uf != inp.uf:
            continue
        if inp.situacao != "todas" and item.situacao != inp.situacao:
            continue

        reg_exact = is_exact_reg_query and item.registro_ans == consulta
        fantasia_norm = _fold_ans(item.nome_fantasia)
        razao_norm = _fold_ans(item.razao_social)
        fantasia_sub = bool(needle) and needle in fantasia_norm
        razao_sub = bool(needle) and needle in razao_norm
        combined = f"{fantasia_norm} {razao_norm}".strip()
        tokens_hit = bool(tokens) and all(tok in combined for tok in tokens)

        if not (reg_exact or fantasia_sub or razao_sub or tokens_hit):
            continue

        exact_rank = 0 if reg_exact else 1
        sit_rank = 0 if item.situacao == "ativa" else 1
        if fantasia_sub:
            text_rank = 0
        elif razao_sub:
            text_rank = 1
        else:
            text_rank = 2

        matches.append(((exact_rank, sit_rank, text_rank, item.registro_ans), item))

    matches.sort(key=lambda pair: pair[0])
    total = len(matches)
    return total, [pair[1] for pair in matches[: inp.limite]]


def _resolve_sqlite_path(
    *,
    catalog_store: Path | _CatalogStoreLike | None,
    sqlite_path: Path | None,
) -> Path | None:
    if sqlite_path is not None:
        return sqlite_path
    if catalog_store is None:
        return None
    if isinstance(catalog_store, Path):
        return catalog_store
    return catalog_store.get_sqlite_path()


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _load_from_sqlite(
    db_path: Path,
    inp: ConsultarOperadoraAnsInput,
) -> tuple[list[OperadoraAnsItem], str | None, str | None] | None:
    if not db_path.exists():
        return None
    uri = f"file:{urllib.parse.quote(str(db_path.resolve()), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ans_operadoras'"
        ).fetchone()
        if not tbl:
            return None

        has_meta = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        meta_rows = (
            conn.execute(
                "SELECT key, value FROM meta WHERE key IN ('ano_base_idss', 'competencia_igr')"
            ).fetchall()
            if has_meta
            else []
        )
        meta_map = {str(k): str(v) for k, v in meta_rows}
        ano_base = _validate_optional_pattern(meta_map.get("ano_base_idss"), _ANO_RE, "ano_base")
        comp_igr = _validate_optional_pattern(
            meta_map.get("competencia_igr"), _COMPETENCIA_RE, "competencia_igr"
        )

        where: list[str] = []
        params_sql: list[Any] = []
        if inp.uf is not None:
            where.append("uf = ?")
            params_sql.append(inp.uf)
        if inp.situacao != "todas":
            where.append("situacao = ?")
            params_sql.append(inp.situacao)

        needle = _fold_ans(inp.consulta)
        tokens = needle.split(" ") if needle else []
        is_exact_reg_query = bool(_REGISTRO_ANS_RE.match(inp.consulta))
        clauses: list[str] = []
        if is_exact_reg_query:
            clauses.append("registro_ans = ?")
            params_sql.append(inp.consulta)
        if tokens:
            token_parts: list[str] = []
            for tok in tokens:
                pat = f"%{_escape_like(tok)}%"
                token_parts.append(
                    "(razao_social_norm LIKE ? ESCAPE '\\' "
                    "OR nome_fantasia_norm LIKE ? ESCAPE '\\')"
                )
                params_sql.extend([pat, pat])
            clauses.append("(" + " AND ".join(token_parts) + ")")
        if not clauses:
            return [], ano_base, comp_igr
        where.append("(" + " OR ".join(clauses) + ")")

        where_sql = " AND ".join(where)
        raw_rows = conn.execute(
            f"""
            SELECT registro_ans, razao_social, nome_fantasia, modalidade, uf, municipio,
                   situacao, nota_idss, ano_base_idss, igr, resolutividade_nip_pct,
                   competencia_igr, data_registro_ans, data_cancelamento
            FROM ans_operadoras
            WHERE {where_sql}
            """,
            params_sql,
        ).fetchall()

        items: list[OperadoraAnsItem] = []
        for idx, r in enumerate(raw_rows):
            reg = str(r[0])
            if not _REGISTRO_ANS_RE.match(reg):
                raise ValueError(f"Tabela ans_operadoras inválida: registro_ans {reg!r}.")
            sit_raw = str(r[6])
            if sit_raw not in {"ativa", "cancelada"}:
                raise ValueError(f"Tabela ans_operadoras inválida: situacao {sit_raw!r}.")
            situacao: AnsOperadoraSituacao = "ativa" if sit_raw == "ativa" else "cancelada"
            items.append(
                OperadoraAnsItem(
                    registro_ans=reg,
                    razao_social=str(r[1]),
                    nome_fantasia=str(r[2]),
                    modalidade=str(r[3]),
                    uf=str(r[4]),
                    municipio=str(r[5]),
                    situacao=situacao,
                    nota_idss=_validate_optional_decimal(
                        r[7], f"sqlite[{idx}].nota_idss", max_value=_ONE, quant=_Q_IDSS
                    ),
                    ano_base_idss=_validate_optional_pattern(
                        r[8], _ANO_RE, f"sqlite[{idx}].ano_base_idss"
                    ),
                    igr=_validate_optional_decimal(
                        r[9], f"sqlite[{idx}].igr", max_value=None, quant=_Q_PCT
                    ),
                    resolutividade_nip_pct=_validate_optional_decimal(
                        r[10],
                        f"sqlite[{idx}].resolutividade_nip_pct",
                        max_value=_HUNDRED,
                        quant=_Q_PCT,
                    ),
                    competencia_igr=_validate_optional_pattern(
                        r[11], _COMPETENCIA_RE, f"sqlite[{idx}].competencia_igr"
                    ),
                    data_registro_ans=_validate_optional_iso_date(
                        r[12], f"sqlite[{idx}].data_registro_ans"
                    ),
                    data_cancelamento=_validate_optional_iso_date(
                        r[13], f"sqlite[{idx}].data_cancelamento"
                    ),
                )
            )
        return items, ano_base, comp_igr
    finally:
        conn.close()


def consultar_operadora_ans(
    input_data: ConsultarOperadoraAnsInput,
    *,
    catalog_store: Path | _CatalogStoreLike | None = None,
    sqlite_path: Path | None = None,
    payload: Any = None,
) -> ConsultarOperadoraAnsResult:
    """Consulta offline operadoras ANS (CADOP, IDSS e IGR/NIP) via JSON ou SQLite."""
    inp = (
        input_data
        if isinstance(input_data, ConsultarOperadoraAnsInput)
        else ConsultarOperadoraAnsInput.model_validate(input_data)
    )

    fonte: Literal["catalogo_local", "sqlite_local", "catalogo_nao_baixado"]
    ano_base_idss: str | None = None
    competencia_igr: str | None = None
    resultados: list[OperadoraAnsItem] = []
    total = 0

    if payload is not None:
        all_items, ano_base_idss, competencia_igr = _validate_and_decode_payload(payload)
        total, resultados = _filter_and_rank(all_items, inp)
        fonte = "catalogo_local"
    else:
        db_path = _resolve_sqlite_path(catalog_store=catalog_store, sqlite_path=sqlite_path)
        sq_res = _load_from_sqlite(db_path, inp) if db_path is not None else None
        if sq_res is None:
            fonte = "catalogo_nao_baixado"
        else:
            sq_items, ano_base_idss, competencia_igr = sq_res
            total, resultados = _filter_and_rank(sq_items, inp)
            fonte = "sqlite_local"

    if fonte == "catalogo_nao_baixado":
        resumo = (
            "Base offline de operadoras ANS (CADOP/IDSS/IGR) ainda não baixada neste ambiente. "
            "Execute o sincronizador de catálogo ou forneça o arquivo operadoras-ans.json.gz."
        )
    elif total > 0:
        ref_idss = ano_base_idss or "não informado"
        ref_igr = competencia_igr or "não informada"
        resumo = (
            f"{total} operadora(s) ANS encontrada(s) (exibindo {len(resultados)}; "
            f"IDSS ano-base: {ref_idss}, IGR competência: {ref_igr})."
        )
    else:
        resumo = "Nenhuma operadora ANS localizada para os filtros informados."

    return ConsultarOperadoraAnsResult(
        consulta=inp.consulta,
        uf_filtrada=inp.uf,
        situacao_filtrada=inp.situacao,
        limite=inp.limite,
        fonte_dados=fonte,
        ano_base_idss=ano_base_idss,
        competencia_igr=competencia_igr,
        total_encontrado=total,
        resultados=resultados,
        resumo=resumo,
        aviso_nao_comercial=AVISO_NAO_COMERCIAL_OPERADORAS_ANS,
        citacoes=list(OPERADORAS_ANS_CITATIONS),
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


__all__ = [
    "AVISO_NAO_COMERCIAL_OPERADORAS_ANS",
    "OPERADORAS_ANS_CITATIONS",
    "consultar_operadora_ans",
]
