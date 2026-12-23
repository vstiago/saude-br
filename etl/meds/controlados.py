"""Stage ETL de substâncias controladas, antimicrobianos e agonistas GLP-1."""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from etl.common import detect_encoding_and_delimiter, normalize_text, resolve_column
from saude_br.core.params import (
    ClasseRegulatoriaControlado,
    ControladosAntimicrobianosTable,
    load_controlados_antimicrobianos,
)
from saude_br.medicamentos.controlados import (
    CONTROLADOS_FLAGS_MASK,
    CONTROLADOS_FLAGS_VERSION,
    FLAG_ANTIMICROBIANO,
    FLAG_BY_CLASSE,
    FLAG_CONTROLADO_LISTA_A,
    FLAG_CONTROLADO_LISTA_B1,
    FLAG_CONTROLADO_LISTA_B2,
    FLAG_CONTROLADO_LISTA_C1,
    FLAG_CONTROLADO_LISTA_C2,
    FLAG_CONTROLADO_LISTA_C3,
    FLAG_CONTROLADO_LISTA_C5,
    FLAG_RETENCAO_GLP1,
    build_substance_class_map,
    classify_dcb_matches,
    flags_from_classes,
    normalize_dcb_text,
)

_ACTIVE_OVERRIDE_CLASSES: frozenset[str] = frozenset(
    {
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
)


@dataclass(frozen=True, slots=True)
class ControladoRow:
    substancia_norm: str
    classe_regulatoria: ClasseRegulatoriaControlado
    flag_bit: int
    tipo_receita_wbs52: str | None
    validade_dias: int | None
    retencao_receita: bool
    norma_base: str
    versao_lista: str
    data_atualizacao: str
    origem: str


@dataclass(frozen=True, slots=True)
class ControladosCatalog:
    table: ControladosAntimicrobianosTable
    substance_map: dict[str, ClasseRegulatoriaControlado]
    rows: tuple[ControladoRow, ...]
    versao_lista: str
    data_atualizacao: str
    origem_override: str | None = None


@dataclass(frozen=True, slots=True)
class DcbClassification:
    classe_regulatoria: ClasseRegulatoriaControlado
    classes_detectadas: tuple[ClasseRegulatoriaControlado, ...]
    flags_bitmask: int
    matched_substances: tuple[str, ...]
    tipo_receita_wbs52: str | None
    validade_dias: int | None
    retencao_receita: bool
    exigencia_documental: str
    norma_base: str
    versao_lista: str
    data_atualizacao: str


def _normalize_override_classe(raw: str) -> ClasseRegulatoriaControlado:
    norm = normalize_text(raw).lower().replace("-", "_").replace(" ", "_")
    if norm not in _ACTIVE_OVERRIDE_CLASSES:
        allowed = ", ".join(sorted(_ACTIVE_OVERRIDE_CLASSES))
        raise ValueError(f"Classe regulatória inválida no override: {raw!r}. Aceitas: {allowed}.")
    return cast(ClasseRegulatoriaControlado, norm)


def _parse_override_file(path: Path) -> list[tuple[str, ClasseRegulatoriaControlado, str]]:
    if not path.exists():
        raise FileNotFoundError(f"Arquivo de override de controlados não encontrado: {path}")
    entries: list[tuple[str, ClasseRegulatoriaControlado, str]] = []
    seen: dict[str, ClasseRegulatoriaControlado] = {}

    suffix = path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("substancias"), dict):
            for raw_cls, raw_list in payload["substancias"].items():
                cls_name = _normalize_override_classe(str(raw_cls))
                if not isinstance(raw_list, list):
                    raise ValueError(f"Lista inválida para classe '{raw_cls}' no JSON de override.")
                for raw_dcb in raw_list:
                    dcb_norm = normalize_dcb_text(str(raw_dcb))
                    if not dcb_norm:
                        raise ValueError(f"Substância vazia ou inválida no override: {raw_dcb!r}.")
                    prev = seen.get(dcb_norm)
                    if prev is not None and prev != cls_name:
                        raise ValueError(
                            f"Conflito no override para '{dcb_norm}': '{prev}' vs '{cls_name}'."
                        )
                    seen[dcb_norm] = cls_name
                    entries.append((dcb_norm, cls_name, "override_externo"))
        elif isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    raise ValueError("Cada item da lista JSON de override deve ser um objeto.")
                raw_dcb = str(
                    item.get("substancia") or item.get("dcb") or item.get("principio_ativo") or ""
                )
                raw_cls = str(
                    item.get("classe_regulatoria") or item.get("classe") or item.get("lista") or ""
                )
                origem = str(item.get("origem") or "override_externo").strip() or "override_externo"
                dcb_norm = normalize_dcb_text(raw_dcb)
                if not dcb_norm:
                    raise ValueError(f"Substância vazia ou inválida no override: {raw_dcb!r}.")
                cls_name = _normalize_override_classe(raw_cls)
                prev = seen.get(dcb_norm)
                if prev is not None and prev != cls_name:
                    raise ValueError(
                        f"Conflito no override para '{dcb_norm}': '{prev}' vs '{cls_name}'."
                    )
                seen[dcb_norm] = cls_name
                entries.append((dcb_norm, cls_name, origem))
        else:
            raise ValueError(
                "JSON de override inválido: use lista de objetos ou {'substancias': {...}}."
            )
    else:
        sample = path.read_bytes()[:32_768]
        encoding, delimiter = detect_encoding_and_delimiter(sample)
        with path.open("r", encoding=encoding, newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            if reader.fieldnames is None:
                raise ValueError(f"CSV de override sem cabeçalho: {path}")
            fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
            col_dcb = resolve_column(fieldmap, "SUBSTANCIA", "DCB", "PRINCIPIO_ATIVO")
            col_cls = resolve_column(fieldmap, "CLASSE_REGULATORIA", "CLASSE", "LISTA")
            col_orig = resolve_column(fieldmap, "ORIGEM", "FONTE")
            if col_dcb is None or col_cls is None:
                raise ValueError(
                    "CSV de override deve conter colunas 'substancia' (ou 'dcb'/'principio_ativo')"
                    " e 'classe_regulatoria' (ou 'classe'/'lista')."
                )
            for row in reader:
                raw_dcb = str(row.get(col_dcb) or "").strip()
                raw_cls = str(row.get(col_cls) or "").strip()
                if not raw_dcb and not raw_cls:
                    continue
                dcb_norm = normalize_dcb_text(raw_dcb)
                if not dcb_norm:
                    raise ValueError(f"Substância vazia ou inválida no CSV override: {raw_dcb!r}.")
                cls_name = _normalize_override_classe(raw_cls)
                origem = (
                    (str(row.get(col_orig) or "").strip() or "override_externo")
                    if col_orig is not None
                    else "override_externo"
                )
                prev = seen.get(dcb_norm)
                if prev is not None and prev != cls_name:
                    raise ValueError(
                        f"Conflito no CSV override para '{dcb_norm}': '{prev}' vs '{cls_name}'."
                    )
                seen[dcb_norm] = cls_name
                entries.append((dcb_norm, cls_name, origem))

    return entries


def load_controlados_catalog(override_path: Path | None = None) -> ControladosCatalog:
    """Carrega catálogo regulatório a partir do TOML curado + override CSV/JSON opcional."""
    table = load_controlados_antimicrobianos()
    substance_map = build_substance_class_map(table)
    origin_map: dict[str, str] = {dcb: "toml_curado" for dcb in substance_map}
    origem_override: str | None = None

    if override_path is not None:
        override_entries = _parse_override_file(override_path)
        for dcb_norm, cls_name, origem in override_entries:
            substance_map[dcb_norm] = cls_name
            origin_map[dcb_norm] = origem
        origem_override = override_path.name

    versao_lista = table.meta.versao_lista
    data_atualizacao = table.meta.data_atualizacao.isoformat()

    rows: list[ControladoRow] = []
    for dcb_norm in sorted(substance_map.keys()):
        cls_name = substance_map[dcb_norm]
        rule = table.classes[cls_name]
        rows.append(
            ControladoRow(
                substancia_norm=dcb_norm,
                classe_regulatoria=cls_name,
                flag_bit=rule.flag_bit,
                tipo_receita_wbs52=rule.tipo_receita_wbs52,
                validade_dias=rule.validade_dias,
                retencao_receita=rule.retencao_receita,
                norma_base=rule.norma_base,
                versao_lista=versao_lista,
                data_atualizacao=data_atualizacao,
                origem=origin_map[dcb_norm],
            )
        )

    return ControladosCatalog(
        table=table,
        substance_map=substance_map,
        rows=tuple(rows),
        versao_lista=versao_lista,
        data_atualizacao=data_atualizacao,
        origem_override=origem_override,
    )


def classify_dcb(
    dcb_raw: str,
    catalog: ControladosCatalog | None = None,
) -> DcbClassification:
    """Classifica uma DCB (ou associação separada por '+','/',';') pela classe mais restritiva."""
    cat = catalog or load_controlados_catalog()
    matched_pairs, classes_set = classify_dcb_matches(dcb_raw, cat.substance_map)
    prec_order = cat.table.meta.precedencia_classes
    ordered = tuple(c for c in prec_order if c in classes_set)
    primary: ClasseRegulatoriaControlado = ordered[0] if ordered else "isento_ou_simples"
    rule = cat.table.classes[primary]
    matched_names = tuple(dict.fromkeys(name for name, _ in matched_pairs))

    return DcbClassification(
        classe_regulatoria=primary,
        classes_detectadas=ordered,
        flags_bitmask=flags_from_classes(classes_set),
        matched_substances=matched_names,
        tipo_receita_wbs52=rule.tipo_receita_wbs52,
        validade_dias=rule.validade_dias,
        retencao_receita=rule.retencao_receita,
        exigencia_documental=rule.exigencia_documental,
        norma_base=rule.norma_base,
        versao_lista=cat.versao_lista,
        data_atualizacao=cat.data_atualizacao,
    )


def insert_controlados_sqlite(conn: sqlite3.Connection, catalog: ControladosCatalog) -> None:
    """Popula a tabela opcional `anvisa_controlados` de forma determinística."""
    sql = (
        "INSERT INTO anvisa_controlados ("
        "substancia_norm, classe_regulatoria, flag_bit, tipo_receita_wbs52, "
        "validade_dias, retencao_receita, norma_base, versao_lista, data_atualizacao, origem"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.substancia_norm,
                r.classe_regulatoria,
                r.flag_bit,
                r.tipo_receita_wbs52,
                r.validade_dias,
                1 if r.retencao_receita else 0,
                r.norma_base,
                r.versao_lista,
                r.data_atualizacao,
                r.origem,
            )
            for r in catalog.rows
        ],
    )


__all__ = [
    "CONTROLADOS_FLAGS_MASK",
    "CONTROLADOS_FLAGS_VERSION",
    "FLAG_ANTIMICROBIANO",
    "FLAG_BY_CLASSE",
    "FLAG_CONTROLADO_LISTA_A",
    "FLAG_CONTROLADO_LISTA_B1",
    "FLAG_CONTROLADO_LISTA_B2",
    "FLAG_CONTROLADO_LISTA_C1",
    "FLAG_CONTROLADO_LISTA_C2",
    "FLAG_CONTROLADO_LISTA_C3",
    "FLAG_CONTROLADO_LISTA_C5",
    "FLAG_RETENCAO_GLP1",
    "ControladoRow",
    "ControladosCatalog",
    "DcbClassification",
    "classify_dcb",
    "insert_controlados_sqlite",
    "load_controlados_catalog",
]
