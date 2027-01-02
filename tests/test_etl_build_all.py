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


def test_download_file_edge_cases_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import http.client
    import ssl
    import urllib.error
    import urllib.request
    from datetime import UTC, datetime, timedelta

    from etl.common import _parse_retry_after, download_file

    # Invalid / non-finite / negative Retry-After values return None.
    for bad_hdr in ("nan", "inf", "-inf", "-5", "", "   ", "not-a-date"):
        assert _parse_retry_after(bad_hdr) is None
    assert _parse_retry_after("0") == 0.0
    naive_future = (datetime.now(tz=UTC) + timedelta(seconds=20)).strftime("%a, %d %b %Y %H:%M:%S")
    parsed_naive = _parse_retry_after(naive_future)
    assert parsed_naive is not None
    assert 10.0 <= parsed_naive <= 25.0

    url = "https://dados.anvisa.gov.br/edge.csv"
    with pytest.raises(ValueError, match="max_attempts"):
        download_file(url, tmp_path / "a.csv", max_attempts=0)
    with pytest.raises(ValueError, match=">= 0"):
        download_file(url, tmp_path / "a.csv", initial_backoff=-1.0)
    with pytest.raises(ValueError, match=">= 0"):
        download_file(url, tmp_path / "a.csv", max_backoff=-1.0)
    with pytest.raises(ValueError, match=">= 0"):
        download_file(url, tmp_path / "a.csv", jitter=-0.1)

    # max_bytes fails fast on attempt 1 even when max_attempts > 1.
    mb_calls = 0

    class _TooBigOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            nonlocal mb_calls
            mb_calls += 1
            return _FakeResponse(b"0123456789")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _TooBigOpener())
    with pytest.raises(ValueError, match="limite máximo"):
        download_file(
            url, tmp_path / "big.csv", max_bytes=4, max_attempts=4, sleep_fn=lambda _: None
        )
    assert mb_calls == 1

    # SSLCertVerificationError inside URLError fails fast without retry.
    ssl_calls = 0

    class _SslOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            nonlocal ssl_calls
            ssl_calls += 1
            raise urllib.error.URLError(ssl.SSLCertVerificationError("bad cert"))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _SslOpener())
    with pytest.raises(urllib.error.URLError):
        download_file(url, tmp_path / "ssl.csv", max_attempts=4, sleep_fn=lambda _: None)
    assert ssl_calls == 1

    # Retries 408, 500, 502, 504 and IncompleteRead with bounded positive jitter.
    sleeps: list[float] = []
    outcomes: list[Exception | _FakeResponse] = [
        _http_error(url, 408),
        _http_error(url, 500),
        _http_error(url, 502),
        _http_error(url, 504),
        http.client.IncompleteRead(b"partial"),
        _FakeResponse(b"done"),
    ]

    class _MultiRetryOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeResponse:
            item = outcomes.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _MultiRetryOpener())
    download_file(
        url,
        tmp_path / "multi.csv",
        max_attempts=6,
        initial_backoff=1.0,
        max_backoff=4.0,
        jitter=0.2,
        sleep_fn=sleeps.append,
    )
    assert len(sleeps) == 5
    # Base delays: 1, 2, 4, 4, 4; with positive jitter <= 20%
    for wait, base in zip(sleeps, [1.0, 2.0, 4.0, 4.0, 4.0], strict=True):
        assert base <= wait <= base * 1.2 + 1e-9


def test_build_all_with_operadoras_ans_and_controlados(tmp_path: Path) -> None:
    anvisa, cmed, cnes = _write_fixtures(tmp_path)
    cadop = tmp_path / "cadop_ativas.csv"
    cadop.write_text(
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;UF;CIDADE;DATA_REGISTRO_ANS\n"
        "326305;UNIMED EXEMPLO;UNIMED TESTE;Cooperativa Médica;SP;SAO PAULO;2000-01-10\n",
        encoding="utf-8",
    )
    out = tmp_path / "etl_out_ans"
    manifest = build_all_snapshots(
        output_dir=out,
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        cadop_ativas_file=cadop,
    )
    assert manifest["counts"]["ans_operadoras"] == 1
    assert manifest["counts"]["anvisa_controlados"] > 0
    assert manifest["manifests"]["operadoras_ans"] == "ans/operadoras-ans-manifest.json"
    assert (out / "ans" / "operadoras-ans.json.gz").exists()
    assert (out / "ans" / "operadoras-ans-manifest.json").exists()

    conn = sqlite3.connect(str(out / "saude.sqlite"))
    assert conn.execute("SELECT COUNT(*) FROM ans_operadoras").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM anvisa_controlados").fetchone()[0] > 0
    conn.close()


def test_build_all_with_wbs75_cnes_hab_sigtap_and_conitec(tmp_path: Path) -> None:
    anvisa, cmed, cnes = _write_fixtures(tmp_path)
    # Sem opcionais WBS 7.5 -> has_* devem ser False com precisão
    base_manifest = build_all_snapshots(
        output_dir=tmp_path / "etl_base",
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
    )
    assert base_manifest["has_cnes_habilitacoes"] is False
    assert base_manifest["has_sigtap_opm"] is False
    assert base_manifest["has_conitec_pcdts"] is False

    # Com habilitações CNES (DS_HABILITACAO canônica), SIGTAP OPM e CONITEC PCDTs
    hab_csv = tmp_path / "cnes_hab.csv"
    hab_csv.write_text(
        "CO_CNES;CO_CODIGO_HABILITACAO;DS_HABILITACAO;DT_COMPETENCIA\n"
        "9000001;2208;CENTRO ESPECIALIZADO EM REABILITACAO II;202611\n",
        encoding="utf-8",
    )
    sigtap_csv = tmp_path / "sigtap_opm.csv"
    sigtap_csv.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0701010010;CADEIRA DE RODAS PADRAO;594,00;0,00;0,00;202611\n"
        "0301010072;CONSULTA MEDICA;10,00;0,00;0,00;202611\n",
        encoding="utf-8",
    )
    conitec_json = tmp_path / "conitec.json"
    conitec_json.write_text(
        json.dumps(
            {
                "data_atualizacao": "2026-12-10",
                "records": [
                    {
                        "id_registro": "pcdt-asma-2026",
                        "titulo": "PCDT Asma",
                        "tipo_documento": "pcdt",
                        "portaria_vigente": "Portaria Conjunta SAES/SCTIE/MS nº 14/2026",
                        "data_publicacao": "2026-05-01",
                        "status_recomendacao": "vigente",
                        "tecnologia_ou_condicao": "Asma",
                        "url_oficial": "https://www.gov.br/conitec/pt-br/midias/protocolos/pcdt-asma",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    out = tmp_path / "etl_full"
    manifest = build_all_snapshots(
        output_dir=out,
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        cnes_habilitacoes_input=hab_csv,
        sigtap_opm_file=sigtap_csv,
        conitec_pcdts_file=conitec_json,
    )
    assert manifest["has_cnes_habilitacoes"] is True
    assert manifest["has_sigtap_opm"] is True
    assert manifest["has_conitec_pcdts"] is True
    assert manifest["counts"]["sigtap_opm"] == 1
    assert manifest["counts"]["conitec_pcdts"] == 1
    assert manifest["manifests"]["sigtap_opm"] == "sigtap/opm-sigtap-manifest.json"
    assert manifest["manifests"]["conitec_pcdts"] == "conitec/conitec-pcdts-manifest.json"
    assert (out / "sigtap" / "opm-sigtap.json.gz").exists()
    assert (out / "sigtap" / "opm-sigtap-manifest.json").exists()
    assert (out / "conitec" / "conitec-pcdts.json.gz").exists()
    assert (out / "conitec" / "conitec-pcdts-manifest.json").exists()
    assert sha256_file(out / "sigtap" / "opm-sigtap.json.gz") == manifest["sigtap_opm"]["sha256"]
    assert (
        sha256_file(out / "conitec" / "conitec-pcdts.json.gz")
        == manifest["conitec_pcdts"]["sha256"]
    )

    conn = sqlite3.connect(str(out / "saude.sqlite"))
    assert conn.execute("SELECT COUNT(*) FROM sigtap_opm").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM conitec_pcdts").fetchone()[0] == 1
    assert conn.execute("SELECT habilitacoes_mask FROM cnes_estabelecimentos").fetchone()[0] == 2
    conn.close()

    from etl.common import LiveSourceError

    # Extensão inválida em URL CONITEC deve falhar claramente via fetch_conitec_pcdts_live
    with pytest.raises(LiveSourceError, match=r"json.*csv"):
        build_all_snapshots(
            output_dir=tmp_path / "etl_bad_url",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=anvisa,
            cmed_file=cmed,
            cnes_input=cnes,
            conitec_pcdts_url="https://www.gov.br/conitec/export.xml",
        )


def test_build_all_auto_discovery_success_and_graceful_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import etl.build_all as build_all_mod
    from etl.common import LiveSourceError

    anvisa, cmed, cnes = _write_fixtures(tmp_path)

    sigtap_src = tmp_path / "sigtap_src.csv"
    sigtap_src.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0701010010;CADEIRA DE RODAS PADRAO;594,00;0,00;0,00;202612\n",
        encoding="utf-8",
    )
    conitec_src = tmp_path / "conitec_src.json"
    conitec_src.write_text(
        json.dumps(
            {
                "data_atualizacao": "2026-12-15",
                "records": [
                    {
                        "id_registro": "pcdt-auto-1",
                        "titulo": "PCDT Auto",
                        "tipo_documento": "pcdt",
                        "portaria_vigente": "Portaria 1",
                        "data_publicacao": "2026-06-01",
                        "status_recomendacao": "vigente",
                        "tecnologia_ou_condicao": "Condicao",
                        "url_oficial": "https://www.gov.br/conitec/pt-br/auto",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def _fake_sigtap_ok(
        *, dest_path: Path, default_competencia: str | None = None
    ) -> tuple[str, str, int]:
        dest_path.write_bytes(sigtap_src.read_bytes())
        return (
            "https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            sha256_file(dest_path),
            1,
        )

    def _fake_conitec_ok(*, dest_dir: Path) -> tuple[Path, str, str, int]:
        target = dest_dir / "conitec_pcdts.json"
        target.write_bytes(conitec_src.read_bytes())
        return (
            target,
            "https://www.gov.br/conitec/midias/pcdt-lista.json",
            sha256_file(target),
            1,
        )

    monkeypatch.setattr(build_all_mod, "fetch_sigtap_opm_live", _fake_sigtap_ok)
    monkeypatch.setattr(build_all_mod, "fetch_conitec_pcdts_live", _fake_conitec_ok)

    out_ok = tmp_path / "etl_auto_ok"
    m_ok = build_all_snapshots(
        output_dir=out_ok,
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        auto_discover_sigtap=True,
        auto_discover_conitec=True,
    )
    assert m_ok["has_sigtap_opm"] is True
    assert m_ok["has_conitec_pcdts"] is True
    assert m_ok["source_status"] == {
        "cnes_habilitacoes": "not_requested",
        "cnes_municipios": {
            "resolvidos": 1,
            "sem_nome": 0,
            "resolvidos_tabela_ibge": 0,
        },
        "sigtap_opm": "ok_auto_discovered",
        "conitec_pcdts": "ok_auto_discovered",
    }
    assert m_ok["counts"]["sigtap_opm"] == 1
    assert m_ok["counts"]["conitec_pcdts"] == 1
    assert (out_ok / "sigtap" / "opm-sigtap.json.gz").exists()
    assert (out_ok / "conitec" / "conitec-pcdts.json.gz").exists()

    # Ambos indisponíveis -> falha limpa sem arquivos parciais nem dados sintéticos
    def _fake_sigtap_fail(
        *, dest_path: Path, default_competencia: str | None = None
    ) -> tuple[str, str, int]:
        dest_path.write_text("partial", encoding="utf-8")
        raise LiveSourceError("portal SIGTAP indisponível")

    def _fake_conitec_fail(*, dest_dir: Path) -> tuple[Path, str, str, int]:
        raise LiveSourceError("portal CONITEC indisponível")

    monkeypatch.setattr(build_all_mod, "fetch_sigtap_opm_live", _fake_sigtap_fail)
    monkeypatch.setattr(build_all_mod, "fetch_conitec_pcdts_live", _fake_conitec_fail)

    out_skip = tmp_path / "etl_auto_skip"
    m_skip = build_all_snapshots(
        output_dir=out_skip,
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        auto_discover_sigtap=True,
        auto_discover_conitec=True,
    )
    assert m_skip["has_sigtap_opm"] is False
    assert m_skip["has_conitec_pcdts"] is False
    assert m_skip["source_status"]["sigtap_opm"].startswith("skipped: ")
    assert m_skip["source_status"]["conitec_pcdts"].startswith("skipped: ")
    assert not (out_skip / "sigtap").exists()
    assert not (out_skip / "conitec").exists()

    conn = sqlite3.connect(str(out_skip / "saude.sqlite"))
    assert conn.execute("SELECT COUNT(*) FROM sigtap_opm").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM conitec_pcdts").fetchone()[0] == 0
    conn.close()

    # Verifica flags CLI --auto-discover-sigtap e --auto-discover-conitec
    rc = build_all_mod.main(
        [
            "--output-dir",
            str(tmp_path / "etl_cli"),
            "--snapshot-tag",
            "data-saude-2026-12",
            "--anvisa-csv",
            str(anvisa),
            "--cmed-file",
            str(cmed),
            "--cnes-input",
            str(cnes),
            "--auto-discover-sigtap",
            "--auto-discover-conitec",
        ]
    )
    assert rc == 0
    cli_manifest = json.loads((tmp_path / "etl_cli" / "manifest.json").read_text(encoding="utf-8"))
    assert cli_manifest["has_sigtap_opm"] is False
    assert cli_manifest["has_conitec_pcdts"] is False


def test_build_all_explicit_urls_route_through_live_connectors_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import etl.build_all as build_all_mod
    from etl.common import LiveSourceError

    anvisa, cmed, cnes = _write_fixtures(tmp_path)

    # URLs explícitas fora da allowlist gov.br devem falhar imediatamente (sem download_file legado)
    with pytest.raises(LiveSourceError, match="allowlist"):
        build_all_snapshots(
            output_dir=tmp_path / "etl_evil_sigtap",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=anvisa,
            cmed_file=cmed,
            cnes_input=cnes,
            sigtap_opm_url="https://evil.com/TabelaUnificada_202612.zip",
        )

    with pytest.raises(LiveSourceError, match="allowlist"):
        build_all_snapshots(
            output_dir=tmp_path / "etl_evil_conitec",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=anvisa,
            cmed_file=cmed,
            cnes_input=cnes,
            conitec_pcdts_url="https://evil.com/pcdt.json",
        )

    # Falha em URL explícita NÃO deve ser engolida silenciosamente
    def _fail_sigtap(
        *,
        dest_path: Path,
        sigtap_url: str | None = None,
        default_competencia: str | None = None,
    ) -> tuple[str, str, int]:
        raise LiveSourceError("upstream 503 explícito")

    monkeypatch.setattr(build_all_mod, "fetch_sigtap_opm_live", _fail_sigtap)
    with pytest.raises(LiveSourceError, match="upstream 503"):
        build_all_snapshots(
            output_dir=tmp_path / "etl_fail_explicit",
            snapshot_tag="data-saude-2026-12",
            anvisa_csv=anvisa,
            cmed_file=cmed,
            cnes_input=cnes,
            sigtap_opm_url="https://sigtap.datasus.gov.br/TabelaUnificada_202612.zip",
        )

    # URLs explícitas válidas usam fetch_*_live e gravam source_status == "ok_url"
    sigtap_src = tmp_path / "explicit_sigtap.csv"
    sigtap_src.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0701010010;CADEIRA DE RODAS;594,00;0,00;0,00;202612\n",
        encoding="utf-8",
    )
    conitec_src = tmp_path / "explicit_conitec.json"
    conitec_src.write_text(
        json.dumps(
            {
                "data_atualizacao": "2026-12-15",
                "records": [
                    {
                        "id_registro": "pcdt-exp-1",
                        "titulo": "PCDT Explícito",
                        "tipo_documento": "pcdt",
                        "portaria_vigente": "Portaria 1",
                        "data_publicacao": "2026-06-01",
                        "status_recomendacao": "vigente",
                        "tecnologia_ou_condicao": "Condicao",
                        "url_oficial": "https://www.gov.br/conitec/pt-br/exp",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def _ok_sigtap(
        *,
        dest_path: Path,
        sigtap_url: str | None = None,
        default_competencia: str | None = None,
    ) -> tuple[str, str, int]:
        assert sigtap_url == "https://sigtap.datasus.gov.br/TabelaUnificada_202612.csv"
        dest_path.write_bytes(sigtap_src.read_bytes())
        return sigtap_url, sha256_file(dest_path), 1

    def _ok_conitec(
        *, dest_dir: Path, conitec_url: str | None = None
    ) -> tuple[Path, str, str, int]:
        assert conitec_url == "https://www.gov.br/conitec/midias/pcdt.json"
        target = dest_dir / "conitec_pcdts.json"
        target.write_bytes(conitec_src.read_bytes())
        return target, conitec_url, sha256_file(target), 1

    monkeypatch.setattr(build_all_mod, "fetch_sigtap_opm_live", _ok_sigtap)
    monkeypatch.setattr(build_all_mod, "fetch_conitec_pcdts_live", _ok_conitec)

    m_ok = build_all_snapshots(
        output_dir=tmp_path / "etl_explicit_ok",
        snapshot_tag="data-saude-2026-12",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        sigtap_opm_url="https://sigtap.datasus.gov.br/TabelaUnificada_202612.csv",
        conitec_pcdts_url="https://www.gov.br/conitec/midias/pcdt.json",
    )
    assert m_ok["has_sigtap_opm"] is True
    assert m_ok["has_conitec_pcdts"] is True
    assert m_ok["source_status"] == {
        "cnes_habilitacoes": "not_requested",
        "cnes_municipios": {
            "resolvidos": 1,
            "sem_nome": 0,
            "resolvidos_tabela_ibge": 0,
        },
        "sigtap_opm": "ok_url",
        "conitec_pcdts": "ok_url",
    }
