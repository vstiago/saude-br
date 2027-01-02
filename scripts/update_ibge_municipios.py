"""Regera `src/saude_br/data/ibge_municipios.csv` a partir da API oficial IBGE Localidades.

Uso:
    uv run python scripts/update_ibge_municipios.py            # baixa da API e grava o CSV
    uv run python scripts/update_ibge_municipios.py --check    # só confere o CSV versionado
    uv run python scripts/update_ibge_municipios.py --input-json municipios.json

A tabela (`codigo_ibge6,codigo_ibge7,nome,uf`) é usada pelo ETL CNES para traduzir o código
IBGE de 6 dígitos (`CO_IBGE` / `CO_MUNICIPIO_GESTOR`) no nome do município, já que o CSV de
dados abertos do CNES não traz `NO_MUNICIPIO`. Versionar a tabela mantém o ETL determinístico,
testável offline e sem mais um host externo no workflow mensal.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import unicodedata
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "src" / "saude_br" / "data" / "ibge_municipios.csv"
IBGE_ALLOWED_HOST = "servicodados.ibge.gov.br"
IBGE_MUNICIPIOS_URL = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios"
CSV_HEADER: tuple[str, str, str, str] = ("codigo_ibge6", "codigo_ibge7", "nome", "uf")
MAX_RESPONSE_BYTES = 16 * 1024 * 1024

IBGE_UF_BY_PREFIX: dict[str, str] = {
    "11": "RO",
    "12": "AC",
    "13": "AM",
    "14": "RR",
    "15": "PA",
    "16": "AP",
    "17": "TO",
    "21": "MA",
    "22": "PI",
    "23": "CE",
    "24": "RN",
    "25": "PB",
    "26": "PE",
    "27": "AL",
    "28": "SE",
    "29": "BA",
    "31": "MG",
    "32": "ES",
    "33": "RJ",
    "35": "SP",
    "41": "PR",
    "42": "SC",
    "43": "RS",
    "50": "MS",
    "51": "MT",
    "52": "GO",
    "53": "DF",
}

# Total oficial de municípios por UF (5.571, incluindo Boa Esperança do Norte/MT, instalado em
# 2025, e Brasília/DF). Mudança aqui exige revisão consciente de quem atualiza a tabela.
EXPECTED_MUNICIPIOS_POR_UF: dict[str, int] = {
    "RO": 52,
    "AC": 22,
    "AM": 62,
    "RR": 15,
    "PA": 144,
    "AP": 16,
    "TO": 139,
    "MA": 217,
    "PI": 224,
    "CE": 184,
    "RN": 167,
    "PB": 223,
    "PE": 185,
    "AL": 102,
    "SE": 75,
    "BA": 417,
    "MG": 853,
    "ES": 78,
    "RJ": 92,
    "SP": 645,
    "PR": 399,
    "SC": 295,
    "RS": 497,
    "MS": 79,
    "MT": 142,
    "GO": 246,
    "DF": 1,
}


def _uf_sigla_from_record(rec: dict[str, Any]) -> str | None:
    """UF declarada no registro (microrregião ou região imediata); `None` se ausente."""
    for path in (("microrregiao", "mesorregiao"), ("regiao-imediata", "regiao-intermediaria")):
        node: Any = rec
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        uf = node.get("UF") if isinstance(node, dict) else None
        sigla = uf.get("sigla") if isinstance(uf, dict) else None
        if isinstance(sigla, str) and sigla:
            return sigla
    return None


def build_rows(records: Sequence[Any]) -> list[tuple[str, str, str, str]]:
    """Valida o JSON da API e devolve linhas ordenadas por código IBGE."""
    rows: list[tuple[str, str, str, str]] = []
    seen: set[str] = set()
    for rec in records:
        if not isinstance(rec, dict):
            raise ValueError(f"Registro IBGE inválido: {rec!r}.")
        raw_id = rec.get("id")
        nome = rec.get("nome")
        if type(raw_id) is not int or not (1_000_000 <= raw_id <= 9_999_999):
            raise ValueError(f"Código IBGE inválido (esperado inteiro de 7 dígitos): {raw_id!r}.")
        if not isinstance(nome, str) or not nome.strip():
            raise ValueError(f"Nome de município vazio para o código {raw_id}.")
        cod7 = str(raw_id)
        uf = IBGE_UF_BY_PREFIX.get(cod7[:2])
        if uf is None:
            raise ValueError(f"Prefixo de UF desconhecido no código IBGE {cod7}.")
        declared = _uf_sigla_from_record(rec)
        if declared is not None and declared != uf:
            raise ValueError(f"UF divergente para {cod7}: prefixo {uf}, registro {declared}.")
        cod6 = cod7[:6]
        if cod6 in seen:
            raise ValueError(f"Código IBGE de 6 dígitos duplicado: {cod6}.")
        seen.add(cod6)
        nome_nfc = unicodedata.normalize("NFC", " ".join(nome.split()))
        rows.append((cod6, cod7, nome_nfc, uf))
    rows.sort(key=lambda r: r[0])

    counts = Counter(r[3] for r in rows)
    diffs = {
        uf: (counts.get(uf, 0), expected)
        for uf, expected in EXPECTED_MUNICIPIOS_POR_UF.items()
        if counts.get(uf, 0) != expected
    }
    if diffs:
        detail = ", ".join(
            f"{uf}: {got} (esperado {exp})" for uf, (got, exp) in sorted(diffs.items())
        )
        raise ValueError(f"Total de municípios por UF divergente: {detail}.")
    return rows


def render_csv(rows: Sequence[tuple[str, str, str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    writer.writerows(rows)
    return buf.getvalue()


def fetch_records(
    url: str = IBGE_MUNICIPIOS_URL,
    *,
    timeout: float = 60.0,
    max_attempts: int = 3,
) -> list[Any]:
    # Suporta execução direta `python scripts/update_ibge_municipios.py` fora do modo `-m`.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from etl.common import LiveSourceError, fetch_url_resilient, validate_safe_remote_url

    safe_url = validate_safe_remote_url(
        url,
        allowed_host_suffixes=(IBGE_ALLOWED_HOST,),
        allow_http_hosts=frozenset(),
    )
    if (urlparse(safe_url).hostname or "").strip().lower() != IBGE_ALLOWED_HOST:
        raise LiveSourceError(
            f"Host não autorizado para tabela IBGE (esperado {IBGE_ALLOWED_HOST}): {url!r}."
        )
    raw = fetch_url_resilient(
        safe_url,
        allowed_host_suffixes=(IBGE_ALLOWED_HOST,),
        allow_http_hosts=frozenset(),
        timeout=timeout,
        max_bytes=MAX_RESPONSE_BYTES,
        max_attempts=max_attempts,
        accept="application/json",
    )
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list):
        raise ValueError("Resposta da API IBGE não é uma lista de municípios.")
    return data


def check_csv(path: Path) -> list[tuple[str, str, str, str]]:
    """Confere o CSV versionado (cabeçalho, códigos, UF por prefixo e totais por UF)."""
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.reader(fh)
        header = tuple(next(reader, ()))
        if header != CSV_HEADER:
            raise ValueError(f"Cabeçalho inesperado em {path}: {header!r}.")
        records: list[dict[str, Any]] = []
        for line in reader:
            if len(line) != 4:
                raise ValueError(f"Linha inválida em {path}: {line!r}.")
            cod6, cod7, nome, uf = line
            if not cod7.isdigit() or cod7[:6] != cod6:
                raise ValueError(f"Códigos IBGE inconsistentes em {path}: {line!r}.")
            if IBGE_UF_BY_PREFIX.get(cod7[:2]) != uf:
                raise ValueError(f"UF não bate com o prefixo IBGE em {path}: {line!r}.")
            records.append({"id": int(cod7), "nome": nome})
    rows = build_rows(records)
    if render_csv(rows) != path.read_text(encoding="utf-8"):
        raise ValueError(f"{path} não está na forma canônica (ordenação/espaços).")
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--input-json", type=Path, help="JSON já baixado da API IBGE.")
    parser.add_argument("--check", action="store_true", help="Só valida o CSV existente.")
    args = parser.parse_args(argv)

    if args.check:
        rows = check_csv(args.output)
        print(f"OK: {args.output} com {len(rows)} municípios válidos.")
        return 0
    if args.input_json is not None:
        records = json.loads(args.input_json.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise SystemExit("JSON de entrada não é uma lista de municípios.")
    else:
        records = fetch_records()
    rows = build_rows(records)
    args.output.write_text(render_csv(rows), encoding="utf-8")
    print(f"Gravado {args.output} com {len(rows)} municípios.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
