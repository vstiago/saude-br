"""ETL streaming das operadoras ANS (CADOP ativas/canceladas, IDSS e IGR/NIP).

Fontes oficiais (Portal de Dados Abertos da ANS — https://dadosabertos.ans.gov.br/FTP/PDA/):
- CADOP ativas: ``operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv``
- CADOP canceladas: ``operadoras_de_plano_de_saude_canceladas/Relatorio_cadop_canceladas.csv``
- Histórico IDSS: ``historico_idss-020/pda-020-historico-idss-2016_2025.csv``
- IGR (versão 2023): ``IGR/IGR_versao_2023/pda-023-igr.csv``

Política de conflito determinística:
- Quando um mesmo ``registro_ans`` (6 dígitos ASCII) consta simultaneamente em CADOP ativas
  e em CADOP canceladas, o registro de **ativa** prevalece (e ``conflicts_resolved`` é
  incrementado).
- Duplicidades internas dentro de um mesmo arquivo preservam o primeiro registro válido
  (e ``duplicates_skipped`` é incrementado).
- Exclusivamente campos institucionais públicos de pessoas jurídicas são lidos/gravados;
  campos como representante legal, telefone, e-mail, endereço e CNPJ são ignorados.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from etl.common import (
    SCHEMA_VERSION,
    VALID_UFS,
    StrTable,
    detect_encoding_and_delimiter,
    download_file,
    normalize_text,
    resolve_column,
    write_gzip_json,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))

CADOP_ATIVAS_URL = (
    "https://dadosabertos.ans.gov.br/FTP/PDA/"
    "operadoras_de_plano_de_saude_ativas/Relatorio_cadop.csv"
)
CADOP_CANCELADAS_URL = (
    "https://dadosabertos.ans.gov.br/FTP/PDA/"
    "operadoras_de_plano_de_saude_canceladas/Relatorio_cadop_canceladas.csv"
)
IDSS_HISTORICO_URL = (
    "https://dadosabertos.ans.gov.br/FTP/PDA/"
    "historico_idss-020/pda-020-historico-idss-2016_2025.csv"
)
IGR_URL = "https://dadosabertos.ans.gov.br/FTP/PDA/IGR/IGR_versao_2023/pda-023-igr.csv"

OPERADORAS_ANS_FILENAME = "operadoras-ans.json.gz"
OPERADORAS_ANS_MANIFEST_FILENAME = "operadoras-ans-manifest.json"
OPERADORAS_ANS_MAX_GZIP_BYTES = 250 * 1024
SAFE_OPERADORAS_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*\.json\.gz$")

_REGISTRO_ANS_INPUT_RE = re.compile(r"^[0-9]{1,6}$")
_COMPETENCIA_RE = re.compile(r"^[0-9]{4}-(?:0[1-9]|1[0-2])$")
_ANO_RE = re.compile(r"^[0-9]{4}$")
_IDSS_WIDE_COL_RE = re.compile(r"^IDSS_([0-9]{4})_([0-9]{4})$")
_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_BR_DATE_RE = re.compile(r"^([0-9]{2})/([0-9]{2})/([0-9]{4})$")

_DEC_PT_BR_RE = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{3})*,[0-9]+$")
_DEC_EN_RE = re.compile(r"^[0-9]{1,3}(?:,[0-9]{3})*\.[0-9]+$")
_DEC_COMMA_RE = re.compile(r"^[0-9]+(?:,[0-9]+)?$")
_DEC_DOT_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")

_MISSING_TOKENS: frozenset[str] = frozenset(
    {"", "ND", "N/A", "NA", "-", "--", "NULL", "NONE", "SEM INFO", "SEM INFORMACAO"}
)

_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")
_Q_IDSS = Decimal("0.0001")
_Q_PCT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class OperadoraAnsRow:
    registro_ans: str
    razao_social: str
    razao_social_norm: str
    nome_fantasia: str
    nome_fantasia_norm: str
    modalidade: str
    uf: str
    municipio: str
    situacao: str
    nota_idss: str | None = None
    ano_base_idss: str | None = None
    igr: str | None = None
    resolutividade_nip_pct: str | None = None
    competencia_igr: str | None = None
    data_registro_ans: str | None = None
    data_cancelamento: str | None = None


@dataclass(slots=True)
class _IdssRecord:
    ano_base: str
    ano_pub: str
    nota: str


@dataclass(slots=True)
class _IgrEntry:
    competencia: str
    igr: str | None
    resolutividade_nip_pct: str | None


@dataclass(slots=True)
class _IgrBucket:
    medica: _IgrEntry | None = None
    odonto: _IgrEntry | None = None
    geral: _IgrEntry | None = None


@dataclass(slots=True)
class OperadorasEtlStats:
    duplicates_skipped: int = 0
    conflicts_resolved: int = 0
    rejected_cadop_rows: int = 0
    rejected_idss_values: int = 0
    rejected_igr_values: int = 0
    rejected_nip_values: int = 0
    idss_matched: int = 0
    igr_matched: int = 0
    extra: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, int]:
        return {
            "duplicates_skipped": self.duplicates_skipped,
            "conflicts_resolved": self.conflicts_resolved,
            "rejected_cadop_rows": self.rejected_cadop_rows,
            "rejected_idss_values": self.rejected_idss_values,
            "rejected_igr_values": self.rejected_igr_values,
            "rejected_nip_values": self.rejected_nip_values,
        }


def _fold_lower_ascii(value: str) -> str:
    """Normaliza texto para ASCII minúsculo sem acentos e espaços colapsados."""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.lower().split())


def _clean_text(value: str) -> str:
    return " ".join(value.strip().split())


def normalize_registro_ans(raw: str) -> str | None:
    """Normaliza registro ANS para exatamente 6 dígitos ASCII (zero-padding à esquerda)."""
    clean = raw.strip()
    if not _REGISTRO_ANS_INPUT_RE.match(clean):
        return None
    return clean.zfill(6)


def _normalize_date(raw: str) -> str | None:
    clean = raw.strip()
    if not clean:
        return None
    if _ISO_DATE_RE.match(clean):
        try:
            return date.fromisoformat(clean).isoformat()
        except ValueError:
            return None
    br = _BR_DATE_RE.match(clean)
    if br:
        day, month, year = int(br.group(1)), int(br.group(2)), int(br.group(3))
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    return None


def _normalize_uf(raw: str) -> str:
    clean = raw.strip().upper()
    return clean if clean in VALID_UFS else ""


def parse_strict_decimal(
    raw: str,
    *,
    min_value: Decimal,
    max_value: Decimal | None,
    quant: Decimal,
) -> tuple[str | None, bool]:
    """Converte string decimal (vírgula ou ponto) de forma estrita.

    Retorna ``(valor_formatado, rejeitado)``:
    - Valores ausentes (ex.: ``""``, ``"ND"``, ``"-"``) retornam ``(None, False)``.
    - Valores malformados, ``NaN``, ``Inf``, negativos ou fora da faixa retornam
      ``(None, True)``.
    """
    clean = _clean_text(raw)
    if normalize_text(clean) in _MISSING_TOKENS:
        return None, False

    upper = clean.upper()
    if "NAN" in upper or "INF" in upper or "E" in upper or clean.startswith(("-", "+")):
        return None, True

    normalized: str
    if "," in clean and "." in clean:
        if _DEC_PT_BR_RE.match(clean):
            normalized = clean.replace(".", "").replace(",", ".")
        elif _DEC_EN_RE.match(clean):
            normalized = clean.replace(",", "")
        else:
            return None, True
    elif "," in clean:
        if not _DEC_COMMA_RE.match(clean):
            return None, True
        normalized = clean.replace(",", ".")
    elif "." in clean:
        if not _DEC_DOT_RE.match(clean):
            return None, True
        normalized = clean
    else:
        if not clean.isascii() or not clean.isdigit():
            return None, True
        normalized = clean

    try:
        dec = Decimal(normalized)
    except InvalidOperation:
        return None, True

    if not dec.is_finite():
        return None, True
    if dec < min_value:
        return None, True
    if max_value is not None and dec > max_value:
        return None, True

    quantized = dec.quantize(quant, rounding=ROUND_HALF_UP)
    if quantized < min_value or (max_value is not None and quantized > max_value):
        return None, True
    return format(quantized, "f"), False


def _build_fieldmap(headers: list[str]) -> dict[str, str]:
    fmap: dict[str, str] = {}
    for h in headers:
        norm = normalize_text(h)
        if norm:
            fmap.setdefault(norm, h)
            fmap.setdefault(norm.replace(" ", "_"), h)
    return fmap


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    val = row.get(col)
    return val if val is not None else ""


def _open_csv_reader(path: Path) -> tuple[str, str]:
    with path.open("rb") as fh:
        sample = fh.read(65_536)
    return detect_encoding_and_delimiter(sample)


def parse_cadop_csv(
    path: Path,
    *,
    situacao: str,
    stats: OperadorasEtlStats,
    existing_keys: set[str] | None = None,
) -> dict[str, OperadoraAnsRow]:
    """Lê CSV CADOP (ativas ou canceladas) via streaming com dedup por ``registro_ans``."""
    if situacao not in {"ativa", "cancelada"}:
        raise ValueError(f"Situação CADOP inválida: {situacao!r}.")
    encoding, delimiter = _open_csv_reader(path)
    out: dict[str, OperadoraAnsRow] = {}

    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return out
        fmap = _build_fieldmap([str(h) for h in reader.fieldnames if h is not None])
        reg_col = resolve_column(
            fmap, "REGISTRO_OPERADORA", "REGISTRO_ANS", "CD_OPERADORA", "REGISTRO"
        )
        razao_col = resolve_column(fmap, "RAZAO_SOCIAL", "NO_RAZAO_SOCIAL")
        fantasia_col = resolve_column(fmap, "NOME_FANTASIA", "NO_FANTASIA")
        mod_col = resolve_column(fmap, "MODALIDADE", "DS_MODALIDADE")
        uf_col = resolve_column(fmap, "UF", "SG_UF")
        mun_col = resolve_column(fmap, "CIDADE", "MUNICIPIO", "NO_MUNICIPIO")
        dt_reg_col = resolve_column(fmap, "DATA_REGISTRO_ANS", "DT_REGISTRO_ANS", "DATA_REGISTRO")
        dt_canc_col = resolve_column(
            fmap,
            "DATA_DESCREDENCIAMENTO",
            "DATA_CANCELAMENTO",
            "DT_DESCREDENCIAMENTO",
            "DT_CANCELAMENTO",
        )
        if reg_col is None or razao_col is None:
            raise ValueError(
                f"Colunas obrigatórias (REGISTRO_OPERADORA/RAZAO_SOCIAL) ausentes em {path.name}."
            )

        for raw_row in reader:
            row = {str(k): (v or "") for k, v in raw_row.items() if k is not None}
            reg = normalize_registro_ans(_get(row, reg_col))
            razao = _clean_text(_get(row, razao_col))
            if reg is None or not razao:
                stats.rejected_cadop_rows += 1
                continue

            if existing_keys is not None and reg in existing_keys:
                # Ativa prevalece sobre cancelada de forma determinística.
                stats.conflicts_resolved += 1
                continue

            if reg in out:
                stats.duplicates_skipped += 1
                continue

            fantasia = _clean_text(_get(row, fantasia_col))
            modalidade = _clean_text(_get(row, mod_col))
            uf = _normalize_uf(_get(row, uf_col))
            municipio = _clean_text(_get(row, mun_col))
            data_reg = _normalize_date(_get(row, dt_reg_col))
            data_canc = _normalize_date(_get(row, dt_canc_col)) if situacao == "cancelada" else None

            out[reg] = OperadoraAnsRow(
                registro_ans=reg,
                razao_social=razao,
                razao_social_norm=_fold_lower_ascii(razao),
                nome_fantasia=fantasia,
                nome_fantasia_norm=_fold_lower_ascii(fantasia),
                modalidade=modalidade,
                uf=uf,
                municipio=municipio,
                situacao=situacao,
                data_registro_ans=data_reg,
                data_cancelamento=data_canc,
            )

    return out


def parse_idss_csv(
    path: Path,
    *,
    stats: OperadorasEtlStats,
    default_ano_base: str | None = None,
) -> tuple[dict[str, _IdssRecord], str | None]:
    """Lê CSV de IDSS em formato amplo oficial (`IDSS_2025_2024`) ou longo (`NOTA_IDSS`)."""
    encoding, delimiter = _open_csv_reader(path)
    records: dict[str, _IdssRecord] = {}
    max_ano_base: str | None = None

    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return records, max_ano_base
        headers = [str(h) for h in reader.fieldnames if h is not None]
        fmap = _build_fieldmap(headers)
        reg_col = resolve_column(
            fmap, "REGISTRO_OPERADORA", "REGISTRO_ANS", "CD_OPERADORA", "REGISTRO"
        )
        if reg_col is None:
            raise ValueError(f"Coluna REGISTRO_OPERADORA ausente no arquivo IDSS {path.name}.")

        wide_cols: list[tuple[str, str, str]] = []
        for h in headers:
            m = _IDSS_WIDE_COL_RE.match(normalize_text(h).replace(" ", "_"))
            if m:
                ano_pub, ano_base = m.group(1), m.group(2)
                wide_cols.append((ano_base, ano_pub, h))
        wide_cols.sort(key=lambda t: (t[0], t[1]), reverse=True)

        nota_col = resolve_column(fmap, "NOTA_IDSS", "IDSS", "VALOR_IDSS")
        ano_col = resolve_column(fmap, "ANO_BASE_IDSS", "ANO_BASE", "ANO_REFERENCIA", "ANO")

        for raw_row in reader:
            row = {str(k): (v or "") for k, v in raw_row.items() if k is not None}
            reg = normalize_registro_ans(_get(row, reg_col))
            if reg is None:
                stats.rejected_idss_values += 1
                continue

            if wide_cols:
                best: _IdssRecord | None = None
                for ano_base, ano_pub, col in wide_cols:
                    nota_str, rejected = parse_strict_decimal(
                        _get(row, col),
                        min_value=_ZERO,
                        max_value=_ONE,
                        quant=_Q_IDSS,
                    )
                    if rejected:
                        stats.rejected_idss_values += 1
                        continue
                    if nota_str is not None:
                        if best is None:
                            best = _IdssRecord(ano_base=ano_base, ano_pub=ano_pub, nota=nota_str)
                        if max_ano_base is None or ano_base > max_ano_base:
                            max_ano_base = ano_base
                if best is not None:
                    prev = records.get(reg)
                    if prev is None or (best.ano_base, best.ano_pub) > (
                        prev.ano_base,
                        prev.ano_pub,
                    ):
                        records[reg] = best
                continue

            if nota_col is None:
                raise ValueError(f"Nenhuma coluna de nota IDSS reconhecida em {path.name}.")
            nota_str, rejected = parse_strict_decimal(
                _get(row, nota_col),
                min_value=_ZERO,
                max_value=_ONE,
                quant=_Q_IDSS,
            )
            if rejected:
                stats.rejected_idss_values += 1
                continue
            if nota_str is None:
                continue

            ano_raw = _clean_text(_get(row, ano_col)) if ano_col else (default_ano_base or "")
            if not _ANO_RE.match(ano_raw):
                stats.rejected_idss_values += 1
                continue
            cand = _IdssRecord(ano_base=ano_raw, ano_pub=ano_raw, nota=nota_str)
            prev = records.get(reg)
            if prev is None or (cand.ano_base, cand.ano_pub) >= (prev.ano_base, prev.ano_pub):
                records[reg] = cand
            if max_ano_base is None or ano_raw > max_ano_base:
                max_ano_base = ano_raw

    return records, max_ano_base


def _update_igr_slot(
    current: _IgrEntry | None,
    competencia: str,
    igr_val: str | None,
    nip_val: str | None,
) -> _IgrEntry:
    if current is None or competencia > current.competencia:
        return _IgrEntry(competencia=competencia, igr=igr_val, resolutividade_nip_pct=nip_val)
    if competencia == current.competencia:
        return _IgrEntry(
            competencia=competencia,
            igr=igr_val if igr_val is not None else current.igr,
            resolutividade_nip_pct=(
                nip_val if nip_val is not None else current.resolutividade_nip_pct
            ),
        )
    return current


def parse_igr_csv(
    path: Path,
    *,
    stats: OperadorasEtlStats,
    default_competencia: str | None = None,
) -> tuple[dict[str, _IgrBucket], str | None]:
    """Lê CSV de IGR (`pda-023-igr.csv`) e opcionalmente coluna de resolutividade NIP."""
    encoding, delimiter = _open_csv_reader(path)
    buckets: dict[str, _IgrBucket] = {}
    max_comp: str | None = None

    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return buckets, max_comp
        fmap = _build_fieldmap([str(h) for h in reader.fieldnames if h is not None])
        reg_col = resolve_column(
            fmap, "REGISTRO_OPERADORA", "REGISTRO_ANS", "CD_OPERADORA", "REGISTRO"
        )
        igr_col = resolve_column(fmap, "IGR", "INDICE_IGR", "VALOR_IGR")
        nip_col = resolve_column(
            fmap,
            "RESOLUTIVIDADE_NIP_PCT",
            "RESOLUTIVIDADE_NIP",
            "INDICE_RESOLUTIVIDADE_NIP",
            "NIP_RESOLUTIVIDADE",
        )
        cob_col = resolve_column(fmap, "COBERTURA", "SEGMENTO", "TIPO_COBERTURA")
        comp_col = resolve_column(fmap, "COMPETENCIA", "COMPETENCIA_IGR", "MES_COMPETENCIA")
        if reg_col is None or (igr_col is None and nip_col is None):
            raise ValueError(
                f"Colunas obrigatórias (REGISTRO_OPERADORA e IGR/RESOLUTIVIDADE_NIP) "
                f"ausentes em {path.name}."
            )

        for raw_row in reader:
            row = {str(k): (v or "") for k, v in raw_row.items() if k is not None}
            reg = normalize_registro_ans(_get(row, reg_col))
            if reg is None:
                stats.rejected_igr_values += 1
                continue

            comp_raw = _clean_text(_get(row, comp_col)) if comp_col else (default_competencia or "")
            if not _COMPETENCIA_RE.match(comp_raw):
                stats.rejected_igr_values += 1
                continue

            igr_val: str | None = None
            if igr_col is not None:
                igr_val, rej_igr = parse_strict_decimal(
                    _get(row, igr_col),
                    min_value=_ZERO,
                    max_value=None,
                    quant=_Q_PCT,
                )
                if rej_igr:
                    stats.rejected_igr_values += 1

            nip_val: str | None = None
            if nip_col is not None:
                nip_val, rej_nip = parse_strict_decimal(
                    _get(row, nip_col),
                    min_value=_ZERO,
                    max_value=_HUNDRED,
                    quant=_Q_PCT,
                )
                if rej_nip:
                    stats.rejected_nip_values += 1

            if igr_val is None and nip_val is None:
                continue

            if max_comp is None or comp_raw > max_comp:
                max_comp = comp_raw

            cob_norm = normalize_text(_get(row, cob_col))
            bucket = buckets.setdefault(reg, _IgrBucket())
            if "ODONT" in cob_norm:
                bucket.odonto = _update_igr_slot(bucket.odonto, comp_raw, igr_val, nip_val)
            elif "MEDIC" in cob_norm:
                bucket.medica = _update_igr_slot(bucket.medica, comp_raw, igr_val, nip_val)
            else:
                bucket.geral = _update_igr_slot(bucket.geral, comp_raw, igr_val, nip_val)

    return buckets, max_comp


def _select_igr_for_operator(bucket: _IgrBucket | None, modalidade: str) -> _IgrEntry | None:
    if bucket is None:
        return None
    is_odonto = "ODONT" in normalize_text(modalidade)
    order = (
        (bucket.odonto, bucket.geral, bucket.medica)
        if is_odonto
        else (bucket.medica, bucket.geral, bucket.odonto)
    )
    candidates = [item for item in order if item is not None]
    if not candidates:
        return None
    # Seleciona sempre a competência mais recente; em empate, respeita prioridade acima.
    best_comp = max(c.competencia for c in candidates)
    for item in candidates:
        if item.competencia == best_comp:
            return item
    return candidates[0]


def _merge_operadoras(
    ativas: dict[str, OperadoraAnsRow],
    canceladas: dict[str, OperadoraAnsRow],
    idss_map: dict[str, _IdssRecord],
    igr_map: dict[str, _IgrBucket],
    stats: OperadorasEtlStats,
) -> list[OperadoraAnsRow]:
    combined: list[OperadoraAnsRow] = []
    all_rows = sorted(
        [*ativas.values(), *canceladas.values()],
        key=lambda r: r.registro_ans,
    )
    for row in all_rows:
        idss_rec = idss_map.get(row.registro_ans)
        igr_rec = _select_igr_for_operator(igr_map.get(row.registro_ans), row.modalidade)
        if idss_rec is not None:
            stats.idss_matched += 1
        if igr_rec is not None:
            stats.igr_matched += 1
        combined.append(
            OperadoraAnsRow(
                registro_ans=row.registro_ans,
                razao_social=row.razao_social,
                razao_social_norm=row.razao_social_norm,
                nome_fantasia=row.nome_fantasia,
                nome_fantasia_norm=row.nome_fantasia_norm,
                modalidade=row.modalidade,
                uf=row.uf,
                municipio=row.municipio,
                situacao=row.situacao,
                nota_idss=idss_rec.nota if idss_rec else None,
                ano_base_idss=idss_rec.ano_base if idss_rec else None,
                igr=igr_rec.igr if igr_rec else None,
                resolutividade_nip_pct=igr_rec.resolutividade_nip_pct if igr_rec else None,
                competencia_igr=igr_rec.competencia if igr_rec else None,
                data_registro_ans=row.data_registro_ans,
                data_cancelamento=row.data_cancelamento,
            )
        )
    return combined


def _insert_operadoras_sqlite(conn: sqlite3.Connection, rows: list[OperadoraAnsRow]) -> None:
    sql = (
        "INSERT INTO ans_operadoras ("
        "registro_ans, razao_social, razao_social_norm, nome_fantasia, nome_fantasia_norm, "
        "modalidade, uf, municipio, situacao, nota_idss, ano_base_idss, igr, "
        "resolutividade_nip_pct, competencia_igr, data_registro_ans, data_cancelamento"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.registro_ans,
                r.razao_social,
                r.razao_social_norm,
                r.nome_fantasia,
                r.nome_fantasia_norm,
                r.modalidade,
                r.uf,
                r.municipio,
                r.situacao,
                r.nota_idss,
                r.ano_base_idss,
                r.igr,
                r.resolutividade_nip_pct,
                r.competencia_igr,
                r.data_registro_ans,
                r.data_cancelamento,
            )
            for r in rows
        ],
    )


def build_operadoras_ans_artifacts(
    *,
    cadop_ativas_input: Path,
    output_dir: Path,
    snapshot_tag: str,
    cadop_canceladas_input: Path | None = None,
    idss_input: Path | None = None,
    igr_input: Path | None = None,
    nip_input: Path | None = None,
    default_ano_base_idss: str | None = None,
    default_competencia_igr: str | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
    enforce_max_bytes: bool = True,
    max_gzip_bytes: int = OPERADORAS_ANS_MAX_GZIP_BYTES,
) -> dict[str, Any]:
    """Compila `ans/operadoras-ans.json.gz`, manifesto SHA-256 e tabela `ans_operadoras`."""
    stats = OperadorasEtlStats()
    ativas = parse_cadop_csv(cadop_ativas_input, situacao="ativa", stats=stats)
    canceladas: dict[str, OperadoraAnsRow] = {}
    if cadop_canceladas_input is not None:
        canceladas = parse_cadop_csv(
            cadop_canceladas_input,
            situacao="cancelada",
            stats=stats,
            existing_keys=set(ativas.keys()),
        )

    idss_map: dict[str, _IdssRecord] = {}
    ano_base_idss: str | None = default_ano_base_idss
    if idss_input is not None:
        idss_map, detected_ano = parse_idss_csv(
            idss_input,
            stats=stats,
            default_ano_base=default_ano_base_idss,
        )
        if detected_ano is not None:
            ano_base_idss = detected_ano

    igr_map: dict[str, _IgrBucket] = {}
    competencia_igr: str | None = default_competencia_igr
    if igr_input is not None:
        igr_map, detected_comp = parse_igr_csv(
            igr_input,
            stats=stats,
            default_competencia=default_competencia_igr,
        )
        if detected_comp is not None:
            competencia_igr = detected_comp

    if nip_input is not None:
        nip_map, detected_nip_comp = parse_igr_csv(
            nip_input,
            stats=stats,
            default_competencia=default_competencia_igr,
        )
        for reg, bucket in nip_map.items():
            target = igr_map.setdefault(reg, _IgrBucket())
            for attr in ("medica", "odonto", "geral"):
                src = getattr(bucket, attr)
                if src is None:
                    continue
                cur = getattr(target, attr)
                if cur is None:
                    setattr(target, attr, src)
                elif src.igr is not None:
                    setattr(
                        target,
                        attr,
                        _update_igr_slot(cur, src.competencia, src.igr, src.resolutividade_nip_pct),
                    )
                else:
                    # Não sobrescreve IGR existente com None se nip_input trouxer apenas NIP.
                    setattr(
                        target,
                        attr,
                        _IgrEntry(
                            competencia=cur.competencia,
                            igr=cur.igr,
                            resolutividade_nip_pct=src.resolutividade_nip_pct,
                        ),
                    )
        if competencia_igr is None and detected_nip_comp is not None:
            competencia_igr = detected_nip_comp

    rows = _merge_operadoras(ativas, canceladas, idss_map, igr_map, stats)
    active_count = len(ativas)
    canceled_count = len(canceladas)

    if sqlite_conn is not None:
        with sqlite_conn:
            _insert_operadoras_sqlite(sqlite_conn, rows)
            meta_tbl = sqlite_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            if meta_tbl:
                if ano_base_idss is not None:
                    sqlite_conn.execute(
                        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                        ("ano_base_idss", ano_base_idss),
                    )
                if competencia_igr is not None:
                    sqlite_conn.execute(
                        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                        ("competencia_igr", competencia_igr),
                    )

    modalidades = StrTable()
    ufs = StrTable()
    municipios = StrTable()
    packed_rows: list[list[Any]] = []
    for r in rows:
        packed_rows.append(
            [
                r.registro_ans,
                r.razao_social,
                r.nome_fantasia,
                modalidades.intern(r.modalidade),
                ufs.intern(r.uf),
                municipios.intern(r.municipio),
                1 if r.situacao == "ativa" else 0,
                r.nota_idss,
                r.ano_base_idss,
                r.igr,
                r.resolutividade_nip_pct,
                r.competencia_igr,
                r.data_registro_ans,
                r.data_cancelamento,
            ]
        )

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_tag": snapshot_tag,
        "ano_base_idss": ano_base_idss,
        "competencia_igr": competencia_igr,
        "modalidades": modalidades.items,
        "ufs": ufs.items,
        "municipios": municipios.items,
        "rows": packed_rows,
    }

    ans_dir = output_dir / "ans"
    ans_dir.mkdir(parents=True, exist_ok=True)
    if not SAFE_OPERADORAS_FILENAME_RE.match(OPERADORAS_ANS_FILENAME):
        raise ValueError(f"Nome de artefato inseguro: {OPERADORAS_ANS_FILENAME!r}.")
    gz_path = ans_dir / OPERADORAS_ANS_FILENAME
    sha, byte_size = write_gzip_json(gz_path, payload)
    if enforce_max_bytes and byte_size > max_gzip_bytes:
        raise ValueError(
            f"Artefato {OPERADORAS_ANS_FILENAME} excedeu o orçamento compacto de "
            f"{max_gzip_bytes} bytes (obtido: {byte_size} bytes)."
        )

    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset": "operadoras_ans",
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "filename": OPERADORAS_ANS_FILENAME,
        "sha256": sha,
        "byte_size": byte_size,
        "record_count": len(rows),
        "active_count": active_count,
        "canceled_count": canceled_count,
        "ano_base_idss": ano_base_idss,
        "competencia_igr": competencia_igr,
        "stats": stats.to_dict(),
    }
    manifest_path = ans_dir / OPERADORAS_ANS_MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def download_and_build_operadoras_ans(
    *,
    output_dir: Path,
    snapshot_tag: str,
    cadop_ativas_url: str = CADOP_ATIVAS_URL,
    cadop_canceladas_url: str | None = CADOP_CANCELADAS_URL,
    idss_url: str | None = IDSS_HISTORICO_URL,
    igr_url: str | None = IGR_URL,
    sqlite_conn: sqlite3.Connection | None = None,
    allow_file: bool = False,
) -> dict[str, Any]:
    """Baixa fontes oficiais ANS (allowlist HTTPS + retry/backoff) e compila os artefatos."""
    with tempfile.TemporaryDirectory(prefix="saude-br-ans-op-") as tmp:
        tmp_dir = Path(tmp)
        ativas_path = tmp_dir / "cadop_ativas.csv"
        download_file(cadop_ativas_url, ativas_path, allow_file=allow_file)

        canceladas_path: Path | None = None
        if cadop_canceladas_url is not None:
            canceladas_path = tmp_dir / "cadop_canceladas.csv"
            download_file(cadop_canceladas_url, canceladas_path, allow_file=allow_file)

        idss_path: Path | None = None
        if idss_url is not None:
            idss_path = tmp_dir / "idss.csv"
            download_file(idss_url, idss_path, allow_file=allow_file)

        igr_path: Path | None = None
        if igr_url is not None:
            igr_path = tmp_dir / "igr.csv"
            download_file(igr_url, igr_path, allow_file=allow_file)

        return build_operadoras_ans_artifacts(
            cadop_ativas_input=ativas_path,
            cadop_canceladas_input=canceladas_path,
            idss_input=idss_path,
            igr_input=igr_path,
            output_dir=output_dir,
            snapshot_tag=snapshot_tag,
            sqlite_conn=sqlite_conn,
        )


__all__ = [
    "CADOP_ATIVAS_URL",
    "CADOP_CANCELADAS_URL",
    "IDSS_HISTORICO_URL",
    "IGR_URL",
    "OPERADORAS_ANS_FILENAME",
    "OPERADORAS_ANS_MANIFEST_FILENAME",
    "OPERADORAS_ANS_MAX_GZIP_BYTES",
    "SAFE_OPERADORAS_FILENAME_RE",
    "OperadoraAnsRow",
    "OperadorasEtlStats",
    "build_operadoras_ans_artifacts",
    "download_and_build_operadoras_ans",
    "normalize_registro_ans",
    "parse_cadop_csv",
    "parse_idss_csv",
    "parse_igr_csv",
    "parse_strict_decimal",
]
