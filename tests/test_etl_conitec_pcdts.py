"""Testes do ETL streaming CONITEC (PCDTs, DDTs e recomendações — CSV e JSON)."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from etl.common import init_saude_sqlite_schema
from etl.conitec import (
    CONITEC_PCDTS_DATASET,
    CONITEC_PCDTS_FILENAME,
    CONITEC_PCDTS_MANIFEST_FILENAME,
    CONITEC_PCDTS_MAX_GZIP_BYTES,
    CONITEC_PCDTS_SCHEMA_VERSION,
    build_conitec_pcdts_artifacts,
    normalize_data_publicacao,
    normalize_status_recomendacao,
    normalize_tipo_documento,
    parse_conitec_csv,
    parse_conitec_json,
    validate_official_conitec_url,
    validate_strict_iso_date,
)

from saude_br.core.catalog_store import get_catalog_status


def test_normalizers_and_validators() -> None:
    assert normalize_tipo_documento("PCDT") == "pcdt"
    assert normalize_tipo_documento("Protocolo Clínico e Diretrizes Terapêuticas") == "pcdt"
    assert normalize_tipo_documento("Diretriz Diagnóstica e Terapêutica") == "ddt"
    assert normalize_tipo_documento("Protocolo de Uso") == "protocolo_uso"
    assert normalize_tipo_documento("Diretriz Nacional") == "diretriz"
    assert normalize_tipo_documento("Relatório de Recomendação") == "recomendacao_tecnologia"
    assert normalize_tipo_documento("desconhecido") is None
    assert normalize_tipo_documento("pcdt\n") is None

    assert normalize_status_recomendacao("Incorporado ao SUS") == "incorporado"
    assert normalize_status_recomendacao("Recomendação Desfavorável") == "nao_incorporado"
    assert normalize_status_recomendacao("Consulta Pública") == "em_analise"
    assert normalize_status_recomendacao("Desincorporado") == "excluido"
    assert normalize_status_recomendacao("Em vigor") == "vigente"
    assert normalize_status_recomendacao("talvez") is None

    assert validate_strict_iso_date("2026-04-02") == "2026-04-02"
    assert validate_strict_iso_date("2026-02-30") is None
    assert validate_strict_iso_date("0000-01-01") is None
    assert validate_strict_iso_date("02/04/2026") is None

    assert normalize_data_publicacao("02/04/2026") == "2026-04-02"
    assert normalize_data_publicacao("2026-11-28") == "2026-11-28"
    assert normalize_data_publicacao("31/02/2026") is None
    assert normalize_data_publicacao("2026-13-01") is None

    assert validate_official_conitec_url("https://www.gov.br/conitec/") == (
        "https://www.gov.br/conitec/"
    )
    assert validate_official_conitec_url(
        "https://bvsms.saude.gov.br/bvs/saudelegis/saes/2026/prt0043.html"
    )
    assert validate_official_conitec_url("https://antigo-conitec.saude.gov.br/images/pcdt.pdf")
    assert validate_official_conitec_url("https://www.in.gov.br/web/dou/-/portaria-123")
    assert validate_official_conitec_url("https://www.gov.br/conitec/pagina?ref=@ok")

    for bad_url in (
        "http://www.gov.br/conitec/",
        "//www.gov.br/conitec/",
        "javascript:alert(1)",
        "data:text/html,hi",
        "https://",
        "https://user:pass@www.gov.br/conitec/",
        "https://www.gov.br\\evil",
        "https://www.gov.br/conitec/\nbad",
        "https://evil.example/conitec",
        "https://gov.br.evil.com/conitec",
        "https://www.gov.br./conitec/",
        "https://www.gov.br:8443/conitec/",
        "https://:@www.gov.br/conitec/",
        "https://www.gov.br:0443/conitec/",
        "https://www.gov.br:/conitec/",
        "https://www.gov.br/conitec/\x85",
        "https://www.gov.br/conitec/\u00a0",
        " https://www.gov.br/conitec/",
        "https://www.gov.br/conitec/ ",
    ):
        assert validate_official_conitec_url(bad_url) is None, f"Should reject {bad_url!r}"


def test_parse_conitec_csv_strict_validation_and_dedup(tmp_path: Path) -> None:
    csv_path = tmp_path / "conitec.csv"
    csv_path.write_text(
        "\ufeffid_registro;titulo;tipo_documento;portaria_vigente;data_publicacao;"
        "status_recomendacao;tecnologia_ou_condicao;url_oficial\n"
        "PCDT-01;PCDT de Asma;Protocolo Clínico e Diretrizes Terapêuticas;"
        "Portaria Conjunta SAES/SCTIE/MS nº 43;02/04/2026;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/asma\n"
        "PCDT-01;Duplicado Ignorado;PCDT;Portaria 99;03/04/2026;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/dup\n"
        "REC-01;Nova Tecnologia Em Análise;Relatório de Recomendação;;;Em consulta pública;"
        "Insulina Análoga;https://www.gov.br/conitec/pt-br/rec-01\n"
        "BAD-DATE;Data Ruim;PCDT;Portaria 1;2026-02-30;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/bad-date\n"
        "BAD-URL;URL Ruim;PCDT;Portaria 2;2026-01-10;Vigente;Asma;"
        "http://www.gov.br/conitec/pt-br/bad-url\n"
        "BAD-DOMAIN;Dominio Externo;PCDT;Portaria 3;2026-01-10;Vigente;Asma;"
        "https://example.org/pcdt\n"
        "BAD-STATUS;Status Ruim;PCDT;Portaria 4;2026-01-10;Desconhecido;Asma;"
        "https://www.gov.br/conitec/pt-br/bad-status\n"
        "BAD-TIPO;Tipo Ruim;Bula;Portaria 5;2026-01-10;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/bad-tipo\n"
        "../EVIL;ID Ruim;PCDT;Portaria 6;2026-01-10;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/bad-id\n"
        "EXTRA-01;Coluna Extra;PCDT;Portaria 7;2026-01-10;Vigente;Asma;"
        "https://www.gov.br/conitec/pt-br/extra;COLUNA_SOBRANDO\n"
        "TRUNC-01;Linha Truncada;PCDT\n",
        encoding="utf-8",
    )

    from etl.conitec import ConitecPcdtsEtlStats

    stats = ConitecPcdtsEtlStats()
    rows = parse_conitec_csv(csv_path, stats=stats)
    assert [r.id_registro for r in rows] == ["PCDT-01", "REC-01"]
    assert rows[0].titulo == "PCDT de Asma"
    assert rows[0].tipo_documento == "pcdt"
    assert rows[0].data_publicacao == "2026-04-02"
    assert rows[0].status_recomendacao == "vigente"
    assert rows[1].data_publicacao is None
    assert rows[1].status_recomendacao == "em_analise"
    assert rows[1].tipo_documento == "recomendacao_tecnologia"

    assert stats.total_rows_read == 11
    assert stats.duplicates_skipped == 1
    assert stats.rejected_dates == 1
    assert stats.rejected_urls == 2
    assert stats.rejected_status == 1
    assert stats.rejected_tipo == 1
    assert stats.rejected_ids == 1
    assert stats.rejected_lines == 2


def test_parse_conitec_csv_deterministic_id_fallback_when_column_omitted(tmp_path: Path) -> None:
    csv_path = tmp_path / "sem_id.csv"
    csv_path.write_text(
        "titulo,tipo_documento,portaria_vigente,data_publicacao,status_recomendacao,"
        "tecnologia_ou_condicao,url_oficial\n"
        "PCDT de Osteoporose,PCDT,Portaria 22,22/10/2025,Vigente,Osteoporose,"
        "https://www.gov.br/conitec/pt-br/osteoporose\n",
        encoding="utf-8",
    )
    rows1 = parse_conitec_csv(csv_path)
    rows2 = parse_conitec_csv(csv_path)
    assert len(rows1) == 1
    assert rows1[0].id_registro.startswith("conitec-")
    assert len(rows1[0].id_registro) == len("conitec-") + 16
    assert rows1[0].id_registro == rows2[0].id_registro


def test_parse_conitec_csv_cp1252_past_64kb(tmp_path: Path) -> None:
    header = (
        "id_registro;titulo;tipo_documento;portaria_vigente;data_publicacao;"
        "status_recomendacao;tecnologia_ou_condicao;url_oficial\n"
    )
    ascii_rows = [
        f"ID-{i:04d};Protocolo Simples {i};PCDT;Portaria {i};2026-01-01;Vigente;"
        f"Condicao {i};https://www.gov.br/conitec/p/{i}\n"
        for i in range(650)
    ]
    accented = (
        "ID-9999;Diretriz de Doença Pulmonar Crônica;DDT;Portaria nº 99;15/03/2026;"
        "Incorporado;Doença Pulmonar;https://www.gov.br/conitec/p/9999\n"
    )
    raw_bytes = (header + "".join(ascii_rows) + accented).encode("cp1252")
    assert len(raw_bytes) > 65_536

    csv_path = tmp_path / "cp1252_big.csv"
    csv_path.write_bytes(raw_bytes)

    rows = parse_conitec_csv(csv_path)
    last = next(r for r in rows if r.id_registro == "ID-9999")
    assert last.titulo == "Diretriz de Doença Pulmonar Crônica"
    assert "\ufffd" not in last.titulo
    assert last.portaria_vigente == "Portaria nº 99"


def test_parse_conitec_csv_rejects_utf8_bom_with_cp1252_past_64kb(tmp_path: Path) -> None:
    header = (
        "id_registro;titulo;tipo_documento;portaria_vigente;data_publicacao;"
        "status_recomendacao;tecnologia_ou_condicao;url_oficial\n"
    )
    ascii_rows = [
        f"ID-{i:04d};Protocolo Simples {i};PCDT;Portaria {i};2026-01-01;Vigente;"
        f"Condicao {i};https://www.gov.br/conitec/p/{i}\n"
        for i in range(650)
    ]
    accented = (
        "ID-9999;Diretriz de Doença Pulmonar Crônica;DDT;Portaria nº 99;15/03/2026;"
        "Incorporado;Doença Pulmonar;https://www.gov.br/conitec/p/9999\n"
    )
    raw_bytes = b"\xef\xbb\xbf" + (header + "".join(ascii_rows) + accented).encode("cp1252")
    csv_path = tmp_path / "bom_cp1252.csv"
    csv_path.write_bytes(raw_bytes)
    with pytest.raises(ValueError, match="BOM UTF-8"):
        parse_conitec_csv(csv_path)


def test_deterministic_id_no_delimiter_collision_and_includes_status_url(tmp_path: Path) -> None:
    csv_path = tmp_path / "colisao.csv"
    csv_path.write_text(
        "titulo,tipo_documento,portaria_vigente,data_publicacao,status_recomendacao,"
        "tecnologia_ou_condicao,url_oficial\n"
        "A|B,PCDT,Portaria 1,2026-01-01,Vigente,C,https://www.gov.br/conitec/1\n"
        "A,PCDT,Portaria 1,2026-01-01,Vigente,B|C,https://www.gov.br/conitec/1\n"
        "A|B,PCDT,Portaria 1,2026-01-01,Excluído,C,https://www.gov.br/conitec/1\n"
        "A|B,PCDT,Portaria 1,2026-01-01,Vigente,C,https://www.gov.br/conitec/2\n",
        encoding="utf-8",
    )
    from etl.conitec import ConitecPcdtsEtlStats

    stats = ConitecPcdtsEtlStats()
    rows = parse_conitec_csv(csv_path, stats=stats)
    assert len(rows) == 4
    assert len({r.id_registro for r in rows}) == 4
    assert stats.duplicates_skipped == 0
    assert stats.generated_ids == 4


def test_parse_conitec_json_rejects_non_string_coercion(tmp_path: Path) -> None:
    json_path = tmp_path / "conitec.json"
    payload = {
        "data_atualizacao": "2026-12-01",
        "records": [
            {
                "id_registro": "OK-1",
                "titulo": "PCDT de Epilepsia",
                "tipo_documento": "PCDT",
                "portaria_vigente": "Portaria Conjunta nº 17",
                "data_publicacao": "2018-06-21",
                "status_recomendacao": "Vigente",
                "tecnologia_ou_condicao": "Epilepsia",
                "url_oficial": "https://www.gov.br/conitec/epilepsia",
            },
            {
                "id_registro": 123,
                "titulo": "ID numérico",
                "tipo_documento": "PCDT",
                "portaria_vigente": "Portaria 1",
                "data_publicacao": "2026-01-01",
                "status_recomendacao": "Vigente",
                "tecnologia_ou_condicao": "Cond",
                "url_oficial": "https://www.gov.br/conitec/123",
            },
            {
                "id_registro": "BOOL-1",
                "titulo": True,
                "tipo_documento": "PCDT",
                "portaria_vigente": "Portaria 2",
                "data_publicacao": "2026-01-01",
                "status_recomendacao": "Vigente",
                "tecnologia_ou_condicao": "Cond",
                "url_oficial": "https://www.gov.br/conitec/bool",
            },
            {
                "id_registro": "NUM-DATE",
                "titulo": "Data numérica",
                "tipo_documento": "PCDT",
                "portaria_vigente": "Portaria 3",
                "data_publicacao": 20260101,
                "status_recomendacao": "Vigente",
                "tecnologia_ou_condicao": "Cond",
                "url_oficial": "https://www.gov.br/conitec/date",
            },
            {
                "id_registro": "LIST-PORT",
                "titulo": "Portaria lista",
                "tipo_documento": "PCDT",
                "portaria_vigente": ["Portaria 4"],
                "data_publicacao": None,
                "status_recomendacao": "Em análise",
                "tecnologia_ou_condicao": "Cond",
                "url_oficial": "https://www.gov.br/conitec/list",
            },
        ],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    from etl.conitec import ConitecPcdtsEtlStats

    stats = ConitecPcdtsEtlStats()
    rows = parse_conitec_json(json_path, stats=stats)
    assert [r.id_registro for r in rows] == ["OK-1"]
    assert stats.rejected_lines == 4


def test_build_artifacts_manifest_sqlite_roundtrip_and_budget(tmp_path: Path) -> None:
    src = tmp_path / "fixture.json"
    src.write_text(
        json.dumps(
            {
                "data_atualizacao": "2026-12-10",
                "records": [
                    {
                        "id_registro": "PCDT-ASMA",
                        "titulo": "Asma",
                        "tipo_documento": "PCDT",
                        "portaria_vigente": "Portaria Conjunta SAES/SCTIE/MS nº 43/2026",
                        "data_publicacao": "02/04/2026",
                        "status_recomendacao": "Vigente",
                        "tecnologia_ou_condicao": "Asma",
                        "url_oficial": "https://www.gov.br/conitec/asma",
                    },
                    {
                        "id_registro": "REC-BIOLOGICO",
                        "titulo": "Biológico para Asma Grave",
                        "tipo_documento": "Recomendação de Tecnologia",
                        "portaria_vigente": "",
                        "data_publicacao": None,
                        "status_recomendacao": "Em análise",
                        "tecnologia_ou_condicao": "Asma grave",
                        "url_oficial": "https://www.gov.br/conitec/biologico",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    manifest = build_conitec_pcdts_artifacts(
        input_path=src,
        output_dir=out_dir,
        snapshot_tag="test-conitec",
        sqlite_conn=conn,
    )
    conn.close()

    gz_path = out_dir / "conitec" / CONITEC_PCDTS_FILENAME
    manifest_path = out_dir / "conitec" / CONITEC_PCDTS_MANIFEST_FILENAME
    assert gz_path.exists()
    assert manifest_path.exists()
    assert manifest["schema_version"] == CONITEC_PCDTS_SCHEMA_VERSION
    assert manifest["dataset"] == CONITEC_PCDTS_DATASET
    assert manifest["filename"] == CONITEC_PCDTS_FILENAME
    assert manifest["data_atualizacao"] == "2026-12-10"
    assert manifest["record_count"] == 2
    assert manifest["byte_size"] < CONITEC_PCDTS_MAX_GZIP_BYTES
    assert manifest["sha256"] == hashlib.sha256(gz_path.read_bytes()).hexdigest()

    decoded = json.loads(gzip.decompress(gz_path.read_bytes()).decode("utf-8"))
    assert decoded["dataset"] == CONITEC_PCDTS_DATASET
    assert len(decoded["rows"]) == 2

    status = get_catalog_status(db_path)
    assert status["counts"]["conitec_pcdts"] == 2

    # Extensão inválida e data_atualizacao inválida falham explicitamente.
    bad_ext = tmp_path / "dados.txt"
    bad_ext.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="Extensão"):
        build_conitec_pcdts_artifacts(input_path=bad_ext, output_dir=out_dir, snapshot_tag="t")

    with pytest.raises(ValueError, match="data_atualizacao"):
        build_conitec_pcdts_artifacts(
            input_path=src,
            output_dir=out_dir,
            snapshot_tag="t",
            data_atualizacao="2026-02-30",
        )


def test_oversized_gzip_unlinks_and_does_not_commit_sqlite(tmp_path: Path) -> None:
    src = tmp_path / "big.json"
    src.write_text(
        json.dumps(
            [
                {
                    "id_registro": f"PCDT-{i}",
                    "titulo": f"Protocolo Oficial {i}",
                    "tipo_documento": "PCDT",
                    "portaria_vigente": f"Portaria {i}",
                    "data_publicacao": "2026-01-15",
                    "status_recomendacao": "Vigente",
                    "tecnologia_ou_condicao": f"Tecnologia {i}",
                    "url_oficial": f"https://www.gov.br/conitec/p/{i}",
                }
                for i in range(25)
            ]
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out_over"
    db_path = tmp_path / "over.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    try:
        with pytest.raises(ValueError, match="excedeu o orçamento"):
            build_conitec_pcdts_artifacts(
                input_path=src,
                output_dir=out_dir,
                snapshot_tag="over",
                sqlite_conn=conn,
                enforce_max_bytes=True,
                max_gzip_bytes=32,
            )
        assert not (out_dir / "conitec" / CONITEC_PCDTS_FILENAME).exists()
        assert not (out_dir / "conitec" / CONITEC_PCDTS_MANIFEST_FILENAME).exists()
        count = conn.execute("SELECT COUNT(*) FROM conitec_pcdts").fetchone()[0]
        assert count == 0
    finally:
        conn.close()


class _FakeConitecResp:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._pos = 0
        self.headers: dict[str, str] = {}

    def __enter__(self) -> _FakeConitecResp:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._payload):
            return b""
        if size < 0:
            chunk = self._payload[self._pos :]
            self._pos = len(self._payload)
            return chunk
        chunk = self._payload[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


def test_discover_and_fetch_conitec_live_success_and_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import email.message
    import urllib.error
    import urllib.request

    from etl.common import LiveSourceError
    from etl.conitec import discover_conitec_pcdts_live, fetch_conitec_pcdts_live

    json_payload = json.dumps(
        {
            "data_atualizacao": "2026-12-15",
            "records": [
                {
                    "id_registro": f"PCDT-{i}",
                    "titulo": f"PCDT Oficial {i}",
                    "tipo_documento": "PCDT",
                    "portaria_vigente": f"Portaria {i}",
                    "data_publicacao": "2026-06-01",
                    "status_recomendacao": "Vigente",
                    "tecnologia_ou_condicao": f"Condição {i}",
                    "url_oficial": f"https://www.gov.br/conitec/pt-br/pcdt-{i}",
                }
                for i in range(3)
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")

    html_index = (
        b"<html><body>"
        b'<a href="https://evil.com/conitec-pcdts.json">externo</a>'
        b'<a href="https://evilgov.br/conitec-pcdts.json">spoof</a>'
        b'<a href="/conitec/midias/outro.json">sem_hint</a>'
        b'<a href="/conitec/midias/pcdt-lista.csv">csv</a>'
        b'<a href="/conitec/midias/pcdt-lista.json">json</a>'
        b"</body></html>"
    )

    attempts = 0
    sleeps: list[float] = []

    class _FakeOpener:
        def open(self, req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeConitecResp:
            nonlocal attempts
            if "protocolos-clinicos" in req.full_url:
                return _FakeConitecResp(html_index)
            if req.full_url.endswith("/pcdt-lista.json"):
                attempts += 1
                if attempts == 1:
                    raise urllib.error.HTTPError(
                        req.full_url, 503, "Unavailable", email.message.Message(), None
                    )
                return _FakeConitecResp(json_payload)
            raise urllib.error.HTTPError(
                req.full_url, 404, "Not Found", email.message.Message(), None
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())

    url = discover_conitec_pcdts_live(
        index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
        sleep_fn=sleeps.append,
    )
    assert url == "https://www.gov.br/conitec/midias/pcdt-lista.json"

    dest_dir = tmp_path / "conitec_live"
    path, resolved_url, sha_hex, count = fetch_conitec_pcdts_live(
        dest_dir=dest_dir,
        index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
        min_rows=3,
        initial_backoff=1.0,
        jitter=0.0,
        sleep_fn=sleeps.append,
    )
    assert path.exists()
    assert resolved_url == url
    assert count == 3
    assert sha_hex == hashlib.sha256(json_payload).hexdigest()
    assert sleeps == [1.0]

    # Portal sem links válidos -> LiveSourceError (nunca fabrica dados)
    class _FakeEmptyPortal:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeConitecResp:
            return _FakeConitecResp(b"<html><body>Sem links</body></html>")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeEmptyPortal())
    with pytest.raises(LiveSourceError, match="Não foi possível descobrir"):
        discover_conitec_pcdts_live(
            index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
        )

    # Host não allowlisted / extensão inválida -> LiveSourceError imediato
    with pytest.raises(LiveSourceError):
        fetch_conitec_pcdts_live(
            dest_dir=tmp_path / "bad_host",
            conitec_url="https://gov.br.evil.com/pcdt.json",
        )
    with pytest.raises(LiveSourceError, match=r"json.*csv"):
        fetch_conitec_pcdts_live(
            dest_dir=tmp_path / "bad_ext",
            conitec_url="https://www.gov.br/conitec/pcdt.xml",
        )

    # HTML error page disfarçada de JSON / JSON malformado / abaixo de min_rows -> remove arquivo
    for payload, err_match in (
        (b"<html><body>502 Bad Gateway</body></html>", "HTML"),
        (b"{not valid json", "inválido"),
        (json_payload, "abaixo do mínimo"),
    ):

        class _FakeBadPayload:
            _data = payload

            def open(
                self, _req: urllib.request.Request, *, timeout: float = 0.0
            ) -> _FakeConitecResp:
                return _FakeConitecResp(self._data)

        monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeBadPayload())
        out_sub = tmp_path / f"bad_{abs(hash(err_match))}"
        with pytest.raises(LiveSourceError, match=err_match):
            fetch_conitec_pcdts_live(
                dest_dir=out_sub,
                conitec_url="https://www.gov.br/conitec/pcdt.json",
                min_rows=10 if err_match == "abaixo do mínimo" else 1,
            )
        assert not (out_sub / "conitec_pcdts.json").exists()


def test_discover_conitec_preserves_unquoted_href_query_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import urllib.request

    from etl.conitec import discover_conitec_pcdts_live

    page = (
        b"<html><body>"
        b"<a href=/conitec/pt-br/dados/pcdt_2026.json?a=1&amp;b=2>unquoted</a>"
        b"</body></html>"
    )

    class _FakeOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeConitecResp:
            return _FakeConitecResp(page)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())
    url = discover_conitec_pcdts_live(
        index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
    )
    assert url == "https://www.gov.br/conitec/pt-br/dados/pcdt_2026.json?a=1&b=2"


def test_parse_conitec_html_table_live_markup_variants() -> None:
    from etl.conitec import ConitecPcdtsEtlStats, parse_conitec_html_table

    pcdt_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/pcdt"
    )
    ddt_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/ddt"
    )

    pcdt_html = """
    <html><body>
      <table>
        <tr><th>Condição</th><th>Portaria</th><th>MS</th><th>Resumo</th></tr>
        <tr><td>A</td><td></td><td></td><td></td></tr>
        <tr>
          <td>
            <a href="/conitec/pt-br/midias/protocolos/acidentes.pdf">Acidentes Escorpiônicos</a>
          </td>
          <td>Portaria SECTICS/MS nº 59 - 01/08/2025 (Publicada em 05/08/2025)</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td><a href="http://www.gov.br/conitec/pt-br/midias/avc.pdf">AVC Isquêmico Agudo</a></td>
          <td>Portaria Conjunta SAES/SECTICS/MS nº 29 - 12/12/2023 (Publicada em 15/12/2023</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td><a href="https://evil.com/spoof.pdf">Asma (Anexo alterado em 04/09/2026)</a></td>
          <td>Portaria Conjunta SAES/SCTIE/MS nº 43 - 24/03/2026 (Publicada em 02/04/2026)</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Anemia Hemolítica Autoimune</td>
          <td>Portaria Conjunta SAES/SECTICS/MS nº 7 - 1º/07/2025</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Hanseníase</td>
          <td>Portaria SCTIE/MS nº 67 - 07/07/2022 (Publicada em11/07/2022)</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Osteoporose - Portaria atualizada em 29/01/2026</td>
          <td>Portaria Conjunta SAES-SECTICS nº 22 - 22/10/2025 (Republicada em 31/10/2025)</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Mucopolissacaridose tipo II</td>
          <td>Portaria Conjunta SAS/SCTIE/MS nº 11 - 9/07/2025</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Câncer Epidermoide</td>
          <td>Portaria SAES/SCTIE/MS nº 94 - 20/10/2016 Publicada em 28/10/2026)</td>
          <td></td><td></td>
        </tr>
        <tr>
          <td>Linha sem portaria</td>
          <td>Texto qualquer</td>
          <td></td><td></td>
        </tr>
      </table>
    </body></html>
    """
    stats = ConitecPcdtsEtlStats()
    rows = parse_conitec_html_table(
        pcdt_html,
        page_url=pcdt_url,
        tipo_documento="pcdt",
        stats=stats,
    )
    by_titulo = {r.titulo: r for r in rows}
    assert len(rows) == 8
    assert stats.generated_ids == 8
    assert by_titulo["Acidentes Escorpiônicos"].data_publicacao == "2025-08-05"
    assert (
        by_titulo["Acidentes Escorpiônicos"].url_oficial
        == "https://www.gov.br/conitec/pt-br/midias/protocolos/acidentes.pdf"
    )
    assert by_titulo["AVC Isquêmico Agudo"].data_publicacao == "2023-12-15"
    assert (
        by_titulo["AVC Isquêmico Agudo"].url_oficial
        == "https://www.gov.br/conitec/pt-br/midias/avc.pdf"
    )
    assert by_titulo["Asma (Anexo alterado em 04/09/2026)"].tecnologia_ou_condicao == "Asma"
    assert by_titulo["Asma (Anexo alterado em 04/09/2026)"].url_oficial == pcdt_url
    assert by_titulo["Anemia Hemolítica Autoimune"].data_publicacao == "2025-07-01"
    assert by_titulo["Hanseníase"].data_publicacao == "2022-07-11"
    assert (
        by_titulo["Osteoporose - Portaria atualizada em 29/01/2026"].data_publicacao == "2025-10-31"
    )
    assert (
        by_titulo["Osteoporose - Portaria atualizada em 29/01/2026"].tecnologia_ou_condicao
        == "Osteoporose"
    )
    assert by_titulo["Mucopolissacaridose tipo II"].data_publicacao == "2025-07-09"
    assert by_titulo["Câncer Epidermoide"].data_publicacao == "2026-10-28"

    ddt_html = """
    <table>
      <tr><td>C</td><td></td></tr>
      <tr>
        <td>Carcinoma Hepatocelular no Adulto</td>
        <td>Portaria Conjunta SAES/SCTIE/MS nº 18 - 14/10/2022 (24/10/2022)</td>
      </tr>
    </table>
    """
    ddt_rows = parse_conitec_html_table(ddt_html, page_url=ddt_url, tipo_documento="ddt")
    assert len(ddt_rows) == 1
    assert ddt_rows[0].tipo_documento == "ddt"
    assert ddt_rows[0].data_publicacao == "2022-10-24"
    assert ddt_rows[0].url_oficial == ddt_url

    with pytest.raises(ValueError, match="page_url"):
        parse_conitec_html_table(
            ddt_html,
            page_url="https://evil.example/conitec/ddt",
            tipo_documento="ddt",
        )


def test_fetch_conitec_live_falls_back_to_html_catalog_and_roundtrips_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import email.message
    import urllib.error
    import urllib.request

    from etl.common import LiveSourceError
    from etl.conitec import fetch_conitec_pcdts_live

    pcdt_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/pcdt"
    )
    ddt_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/ddt"
    )
    pu_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/protocolos-de-uso-pu"
    )
    db_url = (
        "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
        "protocolos-clinicos-e-diretrizes-terapeuticas/diretrizes-brasileiras-db"
    )

    pcdt_page = (
        "<html><body><table>"
        "<tr><td>Asma</td><td>Portaria Conjunta SAES/SCTIE/MS nº 43 - 24/03/2026 "
        "(Publicada em 02/04/2026)</td></tr>"
        "<tr><td>Epilepsia</td><td>Portaria Conjunta SAS/SCTIE/MS nº 17 - 21/06/2018 "
        "(Publicada em 27/06/2018)</td></tr>"
        "</table></body></html>"
    ).encode()
    ddt_page = (
        "<html><body><table>"
        "<tr><td>Carcinoma Hepatocelular</td><td>Portaria Conjunta SAES/SCTIE/MS nº 18 - "
        "14/10/2022 (24/10/2022)</td></tr>"
        "</table></body></html>"
    ).encode()
    backend_err = (
        "<html><body><p>O backend não está respondendo, devido a um tempo limite.</p></body></html>"
    ).encode()

    class _FakePortal:
        def open(self, req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeConitecResp:
            if req.full_url == pcdt_url:
                return _FakeConitecResp(pcdt_page)
            if req.full_url == ddt_url:
                return _FakeConitecResp(ddt_page)
            if req.full_url == pu_url:
                return _FakeConitecResp(backend_err)
            if req.full_url == db_url:
                raise urllib.error.HTTPError(
                    req.full_url, 503, "Unavailable", email.message.Message(), None
                )
            return _FakeConitecResp(b"<html><body>Sem links JSON/CSV</body></html>")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakePortal())

    dest_dir = tmp_path / "conitec_html_live"
    json_path, source_url, sha_hex, count = fetch_conitec_pcdts_live(
        dest_dir=dest_dir,
        index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
        html_pages=(
            (pcdt_url, "pcdt"),
            (ddt_url, "ddt"),
            (pu_url, "protocolo_uso"),
            (db_url, "diretriz"),
        ),
        min_rows=3,
        max_attempts=1,
        sleep_fn=lambda _s: None,
    )
    assert json_path.exists()
    assert source_url == pcdt_url
    assert count == 3
    assert sha_hex == hashlib.sha256(json_path.read_bytes()).hexdigest()

    out_dir = tmp_path / "out_html"
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    try:
        manifest = build_conitec_pcdts_artifacts(
            input_path=json_path,
            output_dir=out_dir,
            snapshot_tag="test-conitec-html",
            sqlite_conn=conn,
        )
    finally:
        conn.close()
    assert manifest["record_count"] == 3
    assert manifest["data_atualizacao"] == "2026-04-02"
    assert get_catalog_status(db_path)["counts"]["conitec_pcdts"] == 3

    # Abaixo de min_rows -> LiveSourceError e nenhum arquivo parcial/final
    fail_dir = tmp_path / "conitec_html_too_few"
    with pytest.raises(LiveSourceError, match="--conitec-pcdts-url"):
        fetch_conitec_pcdts_live(
            dest_dir=fail_dir,
            index_urls=("https://www.gov.br/conitec/pt-br/protocolos-clinicos",),
            html_pages=((pcdt_url, "pcdt"),),
            min_rows=20,
            max_attempts=1,
            sleep_fn=lambda _s: None,
        )
    assert not (fail_dir / "conitec_pcdts.json").exists()
    assert not (fail_dir / "conitec_pcdts.json.part").exists()
