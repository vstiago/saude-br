"""Classificador determinístico de controlados, antimicrobianos e agonistas GLP-1."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import cast

from saude_br.core.params import (
    ClasseRegulatoriaControlado,
    ControladosAntimicrobianosTable,
    load_controlados_antimicrobianos,
)
from saude_br.medicamentos.models import ClassificacaoReceitaInfo

FLAG_CONTROLADO_LISTA_A = 64
FLAG_CONTROLADO_LISTA_B1 = 128
FLAG_CONTROLADO_LISTA_B2 = 256
FLAG_CONTROLADO_LISTA_C1 = 512
FLAG_CONTROLADO_LISTA_C2 = 1024
FLAG_CONTROLADO_LISTA_C3 = 2048
FLAG_CONTROLADO_LISTA_C5 = 4096
FLAG_ANTIMICROBIANO = 8192
FLAG_RETENCAO_GLP1 = 16384

CONTROLADOS_FLAGS_MASK = (
    FLAG_CONTROLADO_LISTA_A
    | FLAG_CONTROLADO_LISTA_B1
    | FLAG_CONTROLADO_LISTA_B2
    | FLAG_CONTROLADO_LISTA_C1
    | FLAG_CONTROLADO_LISTA_C2
    | FLAG_CONTROLADO_LISTA_C3
    | FLAG_CONTROLADO_LISTA_C5
    | FLAG_ANTIMICROBIANO
    | FLAG_RETENCAO_GLP1
)

CONTROLADOS_FLAGS_VERSION = 1
MAX_VALID_FLAGS_INT = 0x7FFF  # bits 0..14 (32767)

ROTA_VALIDADOR_RECEITAS = "/validador-receitas/"

FLAG_BY_CLASSE: dict[ClasseRegulatoriaControlado, int] = {
    "lista_a": FLAG_CONTROLADO_LISTA_A,
    "lista_b1": FLAG_CONTROLADO_LISTA_B1,
    "lista_b2": FLAG_CONTROLADO_LISTA_B2,
    "lista_c1": FLAG_CONTROLADO_LISTA_C1,
    "lista_c2": FLAG_CONTROLADO_LISTA_C2,
    "lista_c3": FLAG_CONTROLADO_LISTA_C3,
    "lista_c5": FLAG_CONTROLADO_LISTA_C5,
    "antimicrobiano": FLAG_ANTIMICROBIANO,
    "retencao_glp1": FLAG_RETENCAO_GLP1,
    "isento_ou_simples": 0,
}

# Prefixos de sais/ésteres oficiais (sempre terminam em espaço para fronteira exata).
SALT_PREFIXES: tuple[str, ...] = (
    "DICLORIDRATO DE ",
    "DIHIDROCLORETO DE ",
    "DI-HIDROCLORETO DE ",
    "FENILPROPIONATO DE ",
    "HEMITARTARATO DE ",
    "HEMISSULFATO DE ",
    "ISOCAPROATO DE ",
    "DIMESILATO DE ",
    "CLORIDRATO DE ",
    "BROMIDRATO DE ",
    "BISSULFATO DE ",
    "BISSUCCINATO DE ",
    "CARBONATO DE ",
    "CIPIONATO DE ",
    "DECANOATO DE ",
    "ENANTATO DE ",
    "ESTEARATO DE ",
    "ESTOLATO DE ",
    "ETILSUCCINATO DE ",
    "GLICONATO DE ",
    "PALMITATO DE ",
    "PROPIONATO DE ",
    "SUCCINATO DE ",
    "TARTARATO DE ",
    "TIOCIANATO DE ",
    "UNDECANOATO DE ",
    "UNDECILATO DE ",
    "VALERATO DE ",
    "BENZOATO DE ",
    "BESILATO DE ",
    "FUMARATO DE ",
    "ISOBUTIRATO DE ",
    "MESILATO DE ",
    "TOSILATO DE ",
    "ACETATO DE ",
    "CITRATO DE ",
    "EMBONATO DE ",
    "FOSFATO DE ",
    "HICLATO DE ",
    "LACTATO DE ",
    "MALEATO DE ",
    "NITRATO DE ",
    "OXALATO DE ",
    "PAMOATO DE ",
    "SULFATO DE ",
    "CLORETO DE ",
)

# Sufixos de sais/hidratos oficiais (sempre iniciam com espaço para fronteira exata).
SALT_SUFFIXES: tuple[str, ...] = (
    " HEMI-HEPTAIDRATADA",
    " HEMI-HEPTAIDRATADO",
    " HEMIEPTAHIDRATADA",
    " HEMIEPTAHIDRATADO",
    " HEMIEPTAIDRATADA",
    " HEMIEPTAIDRATADO",
    " PENTA-HIDRATADA",
    " PENTA-HIDRATADO",
    " PENTAIDRATADA",
    " PENTAIDRATADO",
    " PENTA HIDRATADA",
    " PENTA HIDRATADO",
    " TRI-HIDRATADA",
    " TRI-HIDRATADO",
    " TRIHIDRATADA",
    " TRIHIDRATADO",
    " TRIIDRATADA",
    " TRIIDRATADO",
    " TRI HIDRATADA",
    " TRI HIDRATADO",
    " DI-HIDRATADA",
    " DI-HIDRATADO",
    " DIHIDRATADA",
    " DIHIDRATADO",
    " DIIDRATADA",
    " DIIDRATADO",
    " DI HIDRATADA",
    " DI HIDRATADO",
    " MONO-HIDRATADA",
    " MONO-HIDRATADO",
    " MONOHIDRATADA",
    " MONOHIDRATADO",
    " MONOIDRATADA",
    " MONOIDRATADO",
    " MONO HIDRATADA",
    " MONO HIDRATADO",
    " SESQUI-HIDRATADA",
    " SESQUI-HIDRATADO",
    " HEMIHIDRATADA",
    " HEMIHIDRATADO",
    " HEMI-HIDRATADA",
    " HEMI-HIDRATADO",
    " HEMIIDRATADA",
    " HEMIIDRATADO",
    " DI-HIDROCLORETO",
    " ETILSUCCINATO",
    " CLORIDRATO",
    " DE MAGNESIO",
    " TROMETAMOL",
    " SUCCINATO",
    " BENZATINA",
    " DISSODICA",
    " DISSODICO",
    " PROCAINA",
    " ESTOLATO",
    " DE PRATA",
    " HICLATO",
    " AXETILA",
    " AXETIL",
    " POTASSICA",
    " POTASSICO",
    " CALCICA",
    " CALCICO",
    " SODICA",
    " SODICO",
    " ANIDRA",
    " ANIDRO",
    " BASE",
)

_COMBO_SPLIT_RE = re.compile(r"[+/;]+")
_NON_DCB_PUNCT_RE = re.compile(r"[^A-Z0-9 \-]+")


def normalize_dcb_text(raw: str) -> str:
    """Remove acentos, padroniza caixa alta e preserva hífens internos (ex.: TRI-HIDRATADA)."""
    decomposed = unicodedata.normalize("NFKD", str(raw))
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii").upper()
    cleaned = _NON_DCB_PUNCT_RE.sub(" ", ascii_only)
    return " ".join(cleaned.split())


def split_dcb_components(raw: str) -> list[str]:
    """Separa associações medicamentosas estritamente por '+', '/' ou ';'."""
    out: list[str] = []
    for part in _COMBO_SPLIT_RE.split(str(raw)):
        norm = normalize_dcb_text(part)
        if norm:
            out.append(norm)
    return out


def candidate_dcb_forms(component_norm: str) -> list[str]:
    """Gera o componente original seguido das versões com sais/hidratos removidos por fronteira."""
    base = " ".join(component_norm.split())
    if not base:
        return []
    candidates: list[str] = [base]
    seen: set[str] = {base}
    current = base
    for _ in range(6):
        changed = False
        for prefix in SALT_PREFIXES:
            if current.startswith(prefix):
                trimmed = current[len(prefix) :].strip()
                if trimmed and trimmed not in seen:
                    candidates.append(trimmed)
                    seen.add(trimmed)
                if trimmed:
                    current = trimmed
                    changed = True
                    break
        for suffix in SALT_SUFFIXES:
            if current.endswith(suffix):
                trimmed = current[: -len(suffix)].strip()
                if trimmed and trimmed not in seen:
                    candidates.append(trimmed)
                    seen.add(trimmed)
                if trimmed:
                    current = trimmed
                    changed = True
                    break
        if not changed:
            break
    return candidates


def validate_flags_int(flags: object) -> int:
    """Valida estritamente bitmask inteiro sem sinal de 15 bits úteis (`0..32767`)."""
    if isinstance(flags, bool) or not isinstance(flags, int):
        raise ValueError(
            f"'flags' inválido ({type(flags).__name__}: {flags!r}): esperado inteiro entre 0 e "
            f"{MAX_VALID_FLAGS_INT}."
        )
    if flags < 0 or flags > MAX_VALID_FLAGS_INT:
        raise ValueError(f"'flags' fora da faixa válida (0..{MAX_VALID_FLAGS_INT}): {flags}.")
    return flags


def build_substance_class_map(
    table: ControladosAntimicrobianosTable | None = None,
) -> dict[str, ClasseRegulatoriaControlado]:
    """Constrói índice exato `substancia_norm -> classe_regulatoria` a partir da tabela TOML."""
    tbl = table or load_controlados_antimicrobianos()
    out: dict[str, ClasseRegulatoriaControlado] = {}
    for cls_name, dcb_list in tbl.substancias.items():
        for dcb in dcb_list:
            out[dcb] = cast(ClasseRegulatoriaControlado, cls_name)
    return out


def classify_dcb_matches(
    dcb_raw: str,
    substance_map: Mapping[str, ClasseRegulatoriaControlado],
) -> tuple[list[tuple[str, ClasseRegulatoriaControlado]], set[ClasseRegulatoriaControlado]]:
    """Classifica componentes de uma DCB por igualdade exata (nunca substring)."""
    matched_pairs: list[tuple[str, ClasseRegulatoriaControlado]] = []
    classes: set[ClasseRegulatoriaControlado] = set()
    for comp in split_dcb_components(dcb_raw):
        for form in candidate_dcb_forms(comp):
            cls_name = substance_map.get(form)
            if cls_name is not None:
                matched_pairs.append((form, cls_name))
                classes.add(cls_name)
                break
    return matched_pairs, classes


def classes_from_flags(flags: object) -> set[ClasseRegulatoriaControlado]:
    """Extrai classes regulatórias a partir do bitmask estrito `0..32767` (bits `64..16384`)."""
    valid_flags = validate_flags_int(flags)
    out: set[ClasseRegulatoriaControlado] = set()
    for cls_name, bit in FLAG_BY_CLASSE.items():
        if bit and (valid_flags & bit):
            out.add(cls_name)
    return out


def flags_from_classes(classes: set[ClasseRegulatoriaControlado]) -> int:
    """Combina o bitmask de todas as classes regulatórias detectadas."""
    mask = 0
    for cls_name in classes:
        mask |= FLAG_BY_CLASSE[cls_name]
    return mask


def classificar_receita_medicamento(
    pa_norm: str,
    flags: object = 0,
    *,
    table: ControladosAntimicrobianosTable | None = None,
    substance_map: Mapping[str, ClasseRegulatoriaControlado] | None = None,
) -> ClassificacaoReceitaInfo:
    """Retorna a classificação sanitária de receita combinando bitflags e DCB normalizada."""
    valid_flags = validate_flags_int(flags)
    tbl = table or load_controlados_antimicrobianos()
    sub_map = substance_map if substance_map is not None else build_substance_class_map(tbl)
    matched_pairs, detected_dcb = classify_dcb_matches(pa_norm, sub_map)
    detected_flags = classes_from_flags(valid_flags)
    all_detected = detected_dcb | detected_flags

    prec_order = tbl.meta.precedencia_classes
    ordered_detected = [c for c in prec_order if c in all_detected]
    primary: ClasseRegulatoriaControlado = (
        ordered_detected[0] if ordered_detected else "isento_ou_simples"
    )
    rule = tbl.classes[primary]

    observacoes: list[str] = []
    if ordered_detected:
        for cls_name in ordered_detected:
            for obs in tbl.classes[cls_name].observacoes_adendo:
                if obs not in observacoes:
                    observacoes.append(obs)
        for matched_dcb, _ in matched_pairs:
            for obs in tbl.observacoes_substancias.get(matched_dcb, ()):
                if obs not in observacoes:
                    observacoes.append(obs)
        if len(ordered_detected) > 1:
            nota_dispensacao = (
                "Associação medicamentosa detectada com múltiplas classes regulatórias ("
                + ", ".join(ordered_detected)
                + f"): prevalece a regra mais restritiva ({primary}). "
                "Confirme sempre a tarja, a bula e o registro na ANVISA."
            )
        else:
            nota_dispensacao = (
                "Classificação regulatória/sanitária baseada na substância (DCB) e/ou "
                "bitflags do catálogo versionado. Confirme sempre a embalagem, a via de "
                "administração e o registro vigente na ANVISA."
            )
    else:
        nota_dispensacao = tbl.meta.nota_isento_ou_simples

    return ClassificacaoReceitaInfo(
        classe_regulatoria=primary,
        classes_detectadas=ordered_detected,
        tipo_receita_wbs52=rule.tipo_receita_wbs52,
        validade_dias=rule.validade_dias,
        retencao_receita=rule.retencao_receita,
        exigencia_documental=rule.exigencia_documental,
        norma_base=rule.norma_base,
        versao_lista_regulatoria=tbl.meta.versao_lista,
        data_atualizacao_lista=tbl.meta.data_atualizacao.isoformat(),
        rota_validador_receitas=ROTA_VALIDADOR_RECEITAS,
        nota_dispensacao=nota_dispensacao,
        observacoes_adendo=observacoes,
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
    "MAX_VALID_FLAGS_INT",
    "ROTA_VALIDADOR_RECEITAS",
    "SALT_PREFIXES",
    "SALT_SUFFIXES",
    "build_substance_class_map",
    "candidate_dcb_forms",
    "classes_from_flags",
    "classificar_receita_medicamento",
    "classify_dcb_matches",
    "flags_from_classes",
    "normalize_dcb_text",
    "split_dcb_components",
    "validate_flags_int",
]
