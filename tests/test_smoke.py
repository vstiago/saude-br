"""Smoke tests iniciais do pacote e CLI saude-br."""

from click.testing import CliRunner

from saude_br import __version__
from saude_br.cli import main


def test_version_and_cli_smoke() -> None:
    assert __version__ == "0.10.0"
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.10.0" in result.output
