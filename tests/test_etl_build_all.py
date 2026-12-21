"""Testes end-to-end do orquestrador `etl.build_all` e do pruner de releases."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from etl.build_all import build_all_snapshots
from etl.common import sha256_file
from scripts.prune_data_releases import select_tags_to_prune


def _write_fixtures(tmp_path: Path) -> tuple[Path, Path, Path]:
    anvisa = tmp_path / "anvisa.csv"
    anvisa.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "LOSARTANA;LOSARTANA POTASSICA;Generico;111110001;Valido;ANTI-HIPERTENSIVOS;EMS;12/2030\n",
        encoding="utf-8",
    )
    cmed = tmp_path / "cmed.csv"
    cmed.write_text(
        "SUBSTANCIA;LABORATORIO;REGISTRO;EAN 1;PRODUTO;APRESENTACAO;CLASSE TERAPEUTICA;"
        "TIPO DE PRODUTO;PF Sem Impostos;PMC 18%;PMVG Sem Impostos;CAP;CONFAZ 87;"
        "RESTRICAO HOSPITALAR;TARJA\n"
        "LOSARTANA POTASSICA;EMS;111110001;7890001;LOSARTANA;50 MG;C9A;Generico;"
        "10,00;16,86;7,85;Nao;Nao;Nao;Tarja Vermelha\n",
        encoding="utf-8",
    )
    cnes = tmp_path / "cnes.csv"
    cnes.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO;NO_BAIRRO;"
        "NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;ST_ATENDIMENTO_SUS;NU_LATITUDE;NU_LONGITUDE\n"
        "9000001;UBS TESTE;02;MA;211130;SAO LUIS;CENTRO;RUA X;1;65000000;"
        "9833330000;S;-2.53;-44.30\n",
        encoding="utf-8",
    )
    return anvisa, cmed, cnes


def test_build_all_snapshots_offline_and_manifest_hashes(tmp_path: Path) -> None:
    anvisa, cmed, cnes = _write_fixtures(tmp_path)
    out = tmp_path / "etl_out"

    manifest = build_all_snapshots(
        output_dir=out,
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        min_anvisa_rows=1,
        min_cmed_rows=1,
        min_cnes_rows=1,
    )

    assert sha256_file(out / "saude.sqlite") == manifest["sqlite_sha256"]
    assert sha256_file(out / "saude.sqlite.gz") == manifest["archive_sha256"]
    assert (out / "meds" / "meds-manifest.json").exists()
    assert (out / "cnes" / "cnes-manifest.json").exists()
    assert json.loads((out / "manifest.json").read_text(encoding="utf-8")) == manifest

    conn = sqlite3.connect(str(out / "saude.sqlite"))
    assert conn.execute("SELECT COUNT(*) FROM anvisa_medicamentos").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM cmed_precos").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM cnes_estabelecimentos").fetchone()[0] == 1
    conn.close()


def test_build_all_threshold_guard_fails(tmp_path: Path) -> None:
    anvisa, cmed, cnes = _write_fixtures(tmp_path)
    with pytest.raises(RuntimeError, match="ANVISA abaixo do mínimo"):
        build_all_snapshots(
            output_dir=tmp_path / "etl_out",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=anvisa,
            cmed_file=cmed,
            cnes_input=cnes,
            min_anvisa_rows=5,
        )


def test_select_tags_to_prune() -> None:
    tags = [
        "v0.1.0",
        "data-saude-2026-09",
        "data-saude-2026-10",
        "data-saude-2026-11",
        "data-saude-2026-12",
    ]
    assert select_tags_to_prune(tags, prefix="data-saude-", keep=3) == ["data-saude-2026-09"]
    assert select_tags_to_prune(
        tags, prefix="data-saude-", keep=2, protect_tag="data-saude-2026-09"
    ) == ["data-saude-2026-10"]
    with pytest.raises(ValueError, match="keep"):
        select_tags_to_prune(tags, prefix="data-saude-", keep=0)


def test_download_file_scheme_and_legacy_xls_and_utf8_tail(tmp_path: Path) -> None:
    from etl.common import detect_encoding_and_delimiter, download_file

    with pytest.raises(ValueError, match="HTTPS"):
        download_file("http://example.com/file.csv", tmp_path / "f.csv")

    with pytest.raises(ValueError, match="HTTPS"):
        download_file("file:///etc/passwd", tmp_path / "f.csv")

    with pytest.raises(ValueError, match="BIFF8"):
        build_all_snapshots(
            output_dir=tmp_path / "out",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=_write_tmp(tmp_path / "a.csv", "NOME_PRODUTO;PRINCIPIO_ATIVO\n"),
            cmed_url="https://example.com/tabela.xls?v=1",
            cnes_input=_write_tmp(tmp_path / "c.csv", "CO_CNES;NO_FANTASIA;TP_UNIDADE\n"),
        )

    # Corte no meio de caractere multibyte UTF-8 não deve degradar para cp1252.
    sample = "COLUNA_1;DESCRIÇÃO\nlinha1;ação\nç".encode()[:-1]
    enc, delim = detect_encoding_and_delimiter(sample)
    assert enc in {"utf-8", "utf-8-sig"}
    assert delim == ";"

    # Redirects de HTTPS para esquemas não-HTTPS devem ser bloqueados.
    import urllib.request

    from etl.common import _HttpsOnlyRedirectHandler

    handler = _HttpsOnlyRedirectHandler()
    req = urllib.request.Request("https://example.com/start")
    for bad_target in ("http://169.254.169.254/latest", "file:///etc/passwd"):
        with pytest.raises(ValueError, match="não permitido"):
            handler.redirect_request(req, None, 302, "Found", {}, bad_target)


def _write_tmp(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._chunks = [payload]

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self, _size: int = -1) -> bytes:
        return self._chunks.pop(0) if self._chunks else b""


def _http_error(url: str, code: int, retry_after: str | None = None) -> Exception:
    import email.message
    import urllib.error

    hdrs = email.message.Message()
    if retry_after is not None:
        hdrs["Retry-After"] = retry_after
    return urllib.error.HTTPError(url, code, f"HTTP {code}", hdrs, None)


def test_download_file_retries_transient_urlerror_with_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from etl.common import download_file, sha256_bytes

    payload = b"ok-after-retry"
    calls = 0
    sleeps: list[float] = []

    class _FakeOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls < 3:
                raise urllib.error.URLError(TimeoutError("timed out"))
            return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())

    dest = tmp_path / "out.csv"
    digest = download_file(
        "https://dados.anvisa.gov.br/test.csv",
        dest,
        max_attempts=4,
        initial_backoff=5.0,
        max_backoff=60.0,
        jitter=0.0,
        sleep_fn=sleeps.append,
    )
    assert digest == sha256_bytes(payload)
    assert dest.read_bytes() == payload
    assert calls == 3
    assert sleeps == [5.0, 10.0]
    assert not dest.with_name(f"{dest.name}.part").exists()


def test_download_file_honors_retry_after_and_clamps_max_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import email.utils
    import urllib.request
    from datetime import UTC, datetime, timedelta

    from etl.common import MAX_RETRY_AFTER_SECONDS, _parse_retry_after, download_file

    url = "https://dados.anvisa.gov.br/rate-limited.csv"
    payload = b"recovered"
    sleeps: list[float] = []
    outcomes: list[Exception | _FakeResponse] = [
        _http_error(url, 429, retry_after="17"),
        _FakeResponse(payload),
    ]

    class _FakeOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            item = outcomes.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())
    dest = tmp_path / "rl.csv"
    download_file(
        url,
        dest,
        max_attempts=3,
        initial_backoff=5.0,
        jitter=0.0,
        sleep_fn=sleeps.append,
    )
    assert sleeps == [17.0]
    assert dest.read_bytes() == payload

    # Retry-After excessivo (9999s) deve ser limitado a MAX_RETRY_AFTER_SECONDS (300s).
    sleeps_clamped: list[float] = []
    outcomes_clamped: list[Exception | _FakeResponse] = [
        _http_error(url, 503, retry_after="9999"),
        _FakeResponse(payload),
    ]

    class _FakeOpenerClamped:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            item = outcomes_clamped.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpenerClamped())
    download_file(
        url,
        tmp_path / "clamped.csv",
        max_attempts=3,
        initial_backoff=5.0,
        jitter=0.0,
        sleep_fn=sleeps_clamped.append,
    )
    assert sleeps_clamped == [MAX_RETRY_AFTER_SECONDS]

    # HTTP-date no Retry-After.
    future_http_date = email.utils.format_datetime(
        datetime.now(tz=UTC) + timedelta(seconds=30), usegmt=True
    )
    parsed_wait = _parse_retry_after(future_http_date)
    assert parsed_wait is not None
    assert 20.0 <= parsed_wait <= 35.0
    assert _parse_retry_after("not-a-date") is None


def test_download_file_fails_fast_on_404_and_exhausts_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from etl.common import download_file

    url = "https://dados.anvisa.gov.br/missing.csv"
    calls = 0
    sleeps: list[float] = []

    class _Fake404Opener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            nonlocal calls
            calls += 1
            raise _http_error(url, 404)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _Fake404Opener())
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        download_file(url, tmp_path / "404.csv", max_attempts=4, sleep_fn=sleeps.append)
    assert exc_info.value.code == 404
    assert calls == 1
    assert sleeps == []

    calls_exhaust = 0
    sleeps_exhaust: list[float] = []

    class _FakeTimeoutOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            nonlocal calls_exhaust
            calls_exhaust += 1
            raise urllib.error.URLError(TimeoutError("still down"))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeTimeoutOpener())
    dest_fail = tmp_path / "fail.csv"
    with pytest.raises(urllib.error.URLError):
        download_file(
            url,
            dest_fail,
            max_attempts=3,
            initial_backoff=5.0,
            jitter=0.0,
            sleep_fn=sleeps_exhaust.append,
        )
    assert calls_exhaust == 3
    assert sleeps_exhaust == [5.0, 10.0]
    assert not dest_fail.with_name(f"{dest_fail.name}.part").exists()
