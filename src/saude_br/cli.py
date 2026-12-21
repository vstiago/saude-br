"""CLI principal do saude-br (ponto de entrada `saude-br`)."""

from __future__ import annotations

import click

from saude_br import __version__


@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    help=(
        "saude-br — ferramentas determinísticas, offline-first e Zero-PII para acesso ao SUS, "
        "medicamentos (ANVISA/CMED/RENAME/Farmácia Popular), planos de saúde (ANS) e vacinação."
    ),
)
@click.version_option(version=__version__, prog_name="saude-br")
def main() -> None:
    """Grupo raiz de comandos do saude-br."""


@main.command("serve")
def serve_cmd() -> None:
    """Inicia o servidor MCP v2 em modo stdio (read-only e Zero-PII)."""
    from saude_br.mcp_server import run_stdio_cli

    run_stdio_cli()


__all__ = ["main"]
