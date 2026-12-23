"""Exporta as tabelas normativas TOML de `src/saude_br/data/` para `web/data/params.json`."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from saude_br.core.citations import AVISO_LEGAL_SAUDE, CANAIS_EMERGENCIA
from saude_br.core.params import (
    DEFAULT_COMPETENCIA,
    list_competencias,
    load_calendario_pni,
    load_controlados_antimicrobianos,
    load_farmacia_popular_elenco,
    load_icms_uf,
    load_params,
    load_pcdt_lme_checklists,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "web" / "data" / "params.json"


def build_web_params_payload() -> dict[str, Any]:
    """Monta o JSON determinístico compartilhado entre o PWA offline e os motores JS."""
    competencias = list(list_competencias())
    parametros = {ver: load_params(ver).model_dump(mode="json") for ver in competencias}
    return {
        "generated_from": "src/saude_br/data/*.toml",
        "default_competencia": DEFAULT_COMPETENCIA,
        "competencias": competencias,
        "aviso_legal": AVISO_LEGAL_SAUDE,
        "canais_emergencia": [c.model_dump(mode="json") for c in CANAIS_EMERGENCIA],
        "parametros": parametros,
        "icms_uf": load_icms_uf().model_dump(mode="json"),
        "farmacia_popular_elenco": load_farmacia_popular_elenco().model_dump(mode="json"),
        "calendario_pni": load_calendario_pni().model_dump(mode="json"),
        "pcdt_lme_checklists": load_pcdt_lme_checklists().model_dump(mode="json"),
        "controlados_antimicrobianos": load_controlados_antimicrobianos().model_dump(mode="json"),
    }


def render_web_params_json() -> str:
    """Serializa o payload de forma determinística (sort_keys + newline final)."""
    payload = build_web_params_payload()
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="export_web_params",
        description="Compila TOMLs normativos do saude-br para web/data/params.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Caminho do arquivo JSON de saída.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Falha se o arquivo existente divergir dos TOMLs.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    expected = render_web_params_json()
    if args.check:
        if not args.output.exists():
            print(
                f"Arquivo ausente: {args.output}. Execute `uv run python "
                "scripts/export_web_params.py`.",
                file=sys.stderr,
            )
            return 1
        actual = args.output.read_text(encoding="utf-8")
        if actual != expected:
            print(
                f"{args.output} está desatualizado em relação a src/saude_br/data/*.toml. "
                "Execute `uv run python scripts/export_web_params.py`.",
                file=sys.stderr,
            )
            return 1
        print(f"OK: {args.output} sincronizado com src/saude_br/data/*.toml.")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(expected, encoding="utf-8")
    print(f"Gerado: {args.output} ({len(expected)} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
