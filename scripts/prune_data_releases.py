"""Remove releases e tags antigas `data-saude-*`, preservando as N mais recentes."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Sequence


def select_tags_to_prune(
    tags: Sequence[str],
    *,
    prefix: str,
    keep: int,
    protect_tag: str | None = None,
) -> list[str]:
    """Seleciona tags excedentes em ordem cronológica reversa (lexicográfica)."""
    if keep < 1:
        raise ValueError("`keep` deve ser >= 1.")
    matching = sorted((t for t in tags if t.startswith(prefix)), reverse=True)
    preserved: set[str] = set(matching[:keep])
    if protect_tag:
        preserved.add(protect_tag)
    return [t for t in matching if t not in preserved]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="prune_data_releases",
        description="Mantém somente as N releases `data-saude-*` mais recentes no GitHub.",
    )
    parser.add_argument("--prefix", default="data-saude-")
    parser.add_argument("--keep", type=int, default=3)
    parser.add_argument("--protect-tag", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    listed = subprocess.run(
        ["gh", "release", "list", "--limit", "100", "--json", "tagName"],
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode != 0:
        print(f"Erro ao listar releases: {listed.stderr}", file=sys.stderr)
        return listed.returncode

    releases = json.loads(listed.stdout or "[]")
    tags = [str(r.get("tagName", "")) for r in releases if r.get("tagName")]
    to_delete = select_tags_to_prune(
        tags,
        prefix=args.prefix,
        keep=args.keep,
        protect_tag=args.protect_tag or None,
    )

    if not to_delete:
        print("Nenhuma release antiga para remover.")
        return 0

    for tag in to_delete:
        if args.dry_run:
            print(f"[dry-run] Removeria release/tag: {tag}")
            continue
        res = subprocess.run(
            ["gh", "release", "delete", tag, "--cleanup-tag", "--yes"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            print(f"Aviso: falha ao remover {tag}: {res.stderr}", file=sys.stderr)
        else:
            print(f"Removida release/tag antiga: {tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
