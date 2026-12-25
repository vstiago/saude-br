"""Testes do ETL streaming SIGTAP Grupo 07 (OPM — layout posicional DataSUS e CSV)."""

from __future__ import annotations

import ftplib
import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from etl.common import init_saude_sqlite_schema
from etl.sigtap import (
    SIGTAP_OPM_FILENAME,
    SIGTAP_OPM_MANIFEST_FILENAME,
    SIGTAP_OPM_MAX_GZIP_BYTES,
    SIGTAP_OPM_SCHEMA_VERSION,
    build_sigtap_opm_artifacts,
    normalize_competencia,
    parse_centavos_csv,
    parse_centavos_fixed,
    parse_sigtap_csv,
    parse_sigtap_fixed_width,
    parse_sigtap_layout,
)

from saude_br.core.catalog_store import get_catalog_status

_PROC_LAYOUT = """Coluna,Tamanho,Inicio,Fim,Tipo
CO_PROCEDIMENTO,10,1,10,VARCHAR2
NO_PROCEDIMENTO,60,11,70,VARCHAR2
VL_SH,10,71,80,NUMBER
VL_SA,10,81,90,NUMBER
VL_SP,10,91,100,NUMBER
DT_COMPETENCIA,6,101,106,CHAR
"""

_SUB_LAYOUT = """Coluna,Tamanho,Inicio,Fim,Tipo
CO_GRUPO,2,1,2,VARCHAR2
CO_SUB_GRUPO,2,3,4,VARCHAR2
NO_SUB_GRUPO,80,5,84,VARCHAR2
DT_COMPETENCIA,6,85,90,CHAR
"""

_FORMA_LAYOUT = """Coluna,Tamanho,Inicio,Fim,Tipo
CO_GRUPO,2,1,2,VARCHAR2
CO_SUB_GRUPO,2,3,4,VARCHAR2
CO_FORMA_ORGANIZACAO,2,5,6,VARCHAR2
NO_FORMA_ORGANIZACAO,60,7,66,VARCHAR2
DT_COMPETENCIA,6,67,72,CHAR
"""

_MOD_LAYOUT = """Coluna,Tamanho,Inicio,Fim,Tipo
CO_MODALIDADE,2,1,2,VARCHAR2
NO_MODALIDADE,40,3,42,VARCHAR2
DT_COMPETENCIA,6,43,48,CHAR
"""

_RL_MOD_LAYOUT = """Coluna,Tamanho,Inicio,Fim,Tipo
CO_PROCEDIMENTO,10,1,10,VARCHAR2
CO_MODALIDADE,2,11,12,VARCHAR2
DT_COMPETENCIA,6,13,18,CHAR
"""


def _proc_line(
    co: str,
    nome: str,
    sh: str = "0000000000",
    sa: str = "0000000000",
    sp: str = "0000000000",
    comp: str = "202610",
) -> str:
    return f"{co:<10}{nome:<60}{sh:>10}{sa:>10}{sp:>10}{comp:<6}"


def _build_fixture_zip(zip_path: Path, *, encoding: str = "utf-8", bom: bool = False) -> None:
    prefix = "\ufeff" if bom and encoding.startswith("utf-8") else ""
    proc_lines = [
        _proc_line("0101010010", "ATENDIMENTO MEDICO NAO GRUPO 07", sa="0000001000"),
        _proc_line(
            "0701010010",
            "CADEIRA DE RODAS MONOBLOCO",
            sa="0000059400",
            sh="0000000000",
            sp="0000000000",
            comp="202610",
        ),
        _proc_line(
            "0701010010",
            "DUPLICADO DEVE SER IGNORADO",
            sa="0000099900",
            comp="202610",
        ),
        _proc_line(
            "0701030011",
            "ÓRTESE AUDITIVA / APARELHO AUDITIVO",
            sa="0000123456",
            comp="202610",
        ),
        _proc_line(
            "0701060018",
            "BOLSA DE COLOSTOMIA DUAS PEÇAS",
            sa="0000002550",
            comp="202611",
        ),
        _proc_line(
            "0702010015",
            "PRÓTESE ARTICULAR CIRÚRGICA",
            sh="0000250000",
            sp="0000040000",
            comp="202610",
        ),
        _proc_line("07BAD00001", "CODIGO INVALIDO", sa="0000000100", comp="202610"),
        _proc_line("0701999991", "COMPETENCIA INVALIDA MES 13", sa="0000000100", comp="202613"),
        _proc_line("0701999992", "VALOR NEGATIVO INVALIDO", sa="-000000100", comp="202610"),
        "0701999993CURTA",
    ]
    sub_lines = [
        f"0701{'OPM NÃO RELACIONADAS AO ATO CIRÚRGICO':<80}202610",
        f"0702{'OPM RELACIONADAS AO ATO CIRÚRGICO':<80}202610",
    ]
    forma_lines = [
        f"070101{'MOBILIDADE E CADEIRA DE RODAS':<60}202610",
        f"070103{'OPM AUDITIVAS':<60}202610",
        f"070106{'OPM PARA OSTOMIA':<60}202610",
        f"070201{'PRÓTESES CIRÚRGICAS':<60}202610",
    ]
    mod_lines = [
        f"01{'AMBULATORIAL':<40}202610",
        f"02{'HOSPITALAR':<40}202610",
    ]
    rl_mod_lines = [
        "070101001001202610",
        "070103001101202610",
        "070106001801202610",
        "070201001502202610",
        "070201001501202610",
        "010101001001202610",
    ]

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("tb_procedimento_layout.txt", (prefix + _PROC_LAYOUT).encode(encoding))
        zf.writestr(
            "tb_procedimento.txt",
            (prefix + "\r\n".join(proc_lines) + "\r\n").encode(encoding),
        )
        zf.writestr("tb_sub_grupo_layout.txt", (prefix + _SUB_LAYOUT).encode(encoding))
        zf.writestr(
            "tb_sub_grupo.txt",
            (prefix + "\r\n".join(sub_lines) + "\r\n").encode(encoding),
        )
        zf.writestr("tb_forma_organizacao_layout.txt", (prefix + _FORMA_LAYOUT).encode(encoding))
        zf.writestr(
            "tb_forma_organizacao.txt",
            (prefix + "\r\n".join(forma_lines) + "\r\n").encode(encoding),
        )
        zf.writestr("tb_modalidade_layout.txt", (prefix + _MOD_LAYOUT).encode(encoding))
        zf.writestr(
            "tb_modalidade.txt",
            (prefix + "\r\n".join(mod_lines) + "\r\n").encode(encoding),
        )
        zf.writestr(
            "rl_procedimento_modalidade_layout.txt",
            (prefix + _RL_MOD_LAYOUT).encode(encoding),
        )
        zf.writestr(
            "rl_procedimento_modalidade.txt",
            (prefix + "\r\n".join(rl_mod_lines) + "\r\n").encode(encoding),
        )


def test_normalize_competencia_and_centavos() -> None:
    assert normalize_competencia("202610") == "2026-10"
    assert normalize_competencia("2026-12") == "2026-12"
    assert normalize_competencia("202600") is None
    assert normalize_competencia("202613") is None
    assert normalize_competencia("2026-00") is None
    assert normalize_competencia("2026-13") is None
    assert normalize_competencia("2026") is None

    assert parse_centavos_fixed("") == 0
    assert parse_centavos_fixed("0000059400") == 59400
    with pytest.raises(ValueError):
        parse_centavos_fixed("-100")
    with pytest.raises(ValueError):
        parse_centavos_fixed("12.34")

    assert parse_centavos_csv("") == 0
    assert parse_centavos_csv("594,00") == 59400
    assert parse_centavos_csv("594.5") == 59450
    assert parse_centavos_csv("1.234,56") == 123456
    assert parse_centavos_csv("1,234.56") == 123456
    assert parse_centavos_csv("42") == 4200
    for bad in ("-1,00", "NaN", "Inf", "1e3", "12.345", "abc"):
        with pytest.raises(ValueError):
            parse_centavos_csv(bad)


def test_parse_sigtap_layout_validation() -> None:
    with pytest.raises(ValueError, match="Span inválido"):
        parse_sigtap_layout(
            io.StringIO("Coluna,Tamanho,Inicio,Fim,Tipo\nCO_PROCEDIMENTO,10,1,9,VARCHAR2\n"),
            label="bad.txt",
            required_columns=("CO_PROCEDIMENTO",),
        )
    with pytest.raises(ValueError, match="ausente"):
        parse_sigtap_layout(
            io.StringIO("Coluna,Tamanho,Inicio,Fim,Tipo\nNO_PROCEDIMENTO,10,1,10,VARCHAR2\n"),
            label="missing.txt",
            required_columns=("CO_PROCEDIMENTO", "NO_PROCEDIMENTO"),
        )
    with pytest.raises(ValueError, match="duplicada"):
        parse_sigtap_layout(
            io.StringIO(
                "Coluna,Tamanho,Inicio,Fim,Tipo\n"
                "CO_PROCEDIMENTO,10,1,10,VARCHAR2\n"
                "CO_PROCEDIMENTO,10,11,20,VARCHAR2\n"
            ),
            label="dup.txt",
        )


def test_fixed_width_zip_bom_and_sqlite_roundtrip(tmp_path: Path) -> None:
    zip_path = tmp_path / "TabelaUnificada_202611.zip"
    _build_fixture_zip(zip_path, encoding="utf-8", bom=True)

    out_dir = tmp_path / "out"
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    conn.execute("INSERT INTO meta (key, value) VALUES ('snapshot_tag', 'test-tag')")
    conn.commit()
    try:
        manifest = build_sigtap_opm_artifacts(
            input_path=zip_path,
            output_dir=out_dir,
            snapshot_tag="test-tag",
            sqlite_conn=conn,
        )
    finally:
        conn.close()

    assert manifest["schema_version"] == SIGTAP_OPM_SCHEMA_VERSION
    assert manifest["dataset"] == "sigtap_opm"
    assert manifest["filename"] == SIGTAP_OPM_FILENAME
    assert manifest["record_count"] == 4
    assert manifest["competencia"] == "2026-11"
    assert manifest["byte_size"] < SIGTAP_OPM_MAX_GZIP_BYTES
    assert manifest["stats"]["skipped_non_group_07"] == 1
    assert manifest["stats"]["duplicates_skipped"] == 1
    assert manifest["stats"]["rejected_codes"] == 1
    assert manifest["stats"]["rejected_competencia"] == 1
    assert manifest["stats"]["rejected_values"] == 1
    assert manifest["stats"]["rejected_lines"] == 1

    gz_path = out_dir / "sigtap" / SIGTAP_OPM_FILENAME
    assert gz_path.exists()
    actual_sha = hashlib.sha256(gz_path.read_bytes()).hexdigest()
    assert manifest["sha256"] == actual_sha
    manifest_on_disk = json.loads(
        (out_dir / "sigtap" / SIGTAP_OPM_MANIFEST_FILENAME).read_text(encoding="utf-8")
    )
    assert manifest_on_disk["sha256"] == actual_sha

    status = get_catalog_status(db_path)
    assert status["disponivel"] is True
    assert status["counts"]["sigtap_opm"] == 4


def test_fixed_width_dir_and_cp1252_past_64kb(tmp_path: Path) -> None:
    sigtap_dir = tmp_path / "sigtap_dir"
    sigtap_dir.mkdir()
    (sigtap_dir / "tb_procedimento_layout.txt").write_text(_PROC_LAYOUT, encoding="cp1252")

    # Preenche mais de 64 KB apenas com ASCII antes de inserir bytes cp1252 ('ç', 'ó').
    filler_lines = [
        _proc_line(f"0101{i:06d}", f"PROCEDIMENTO ASCII {i}", sa="0000000100") for i in range(700)
    ]
    assert len("\n".join(filler_lines).encode("ascii")) > 65_536
    filler_lines.append(
        _proc_line("0701010099", "ÓRTESE DE LOCOMOÇÃO PEDIÁTRICA", sa="0000045000", comp="202610")
    )
    (sigtap_dir / "tb_procedimento.txt").write_bytes(
        ("\r\n".join(filler_lines) + "\r\n").encode("cp1252")
    )

    rows, comp = parse_sigtap_fixed_width(sigtap_dir)
    assert comp == "2026-10"
    assert len(rows) == 1
    assert rows[0].co_procedimento == "0701010099"
    assert rows[0].no_procedimento == "ÓRTESE DE LOCOMOÇÃO PEDIÁTRICA"
    assert "\ufffd" not in rows[0].no_procedimento
    assert rows[0].valor_sa_centavos == 45000


def test_bounded_zip_rejects_oversized_entry(tmp_path: Path) -> None:
    zip_path = tmp_path / "huge.zip"
    _build_fixture_zip(zip_path, encoding="utf-8")
    with pytest.raises(ValueError, match="excede o limite"):
        parse_sigtap_fixed_width(zip_path, max_zip_uncompressed_bytes=128)


def test_csv_fixture_and_budget_enforcement(tmp_path: Path) -> None:
    csv_path = tmp_path / "opm.csv"
    csv_path.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;NO_FORMA_ORGANIZACAO;MODALIDADES;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0201010010;NAO GRUPO 07;OUTRA;AMBULATORIAL;10,00;0,00;0,00;202610\n"
        "0701010010;CADEIRA DE RODAS;MOBILIDADE;AMBULATORIAL|HOSPITALAR;594,00;0,00;0,00;202610\n"
        "0701010010;DUPLICADO;MOBILIDADE;AMBULATORIAL;999,00;0,00;0,00;202610\n"
        "0701060018;BOLSA COLETORA DE OSTOMIA;OSTOMIA;AMBULATORIAL;25,50;0,00;0,00;2026-11\n"
        "0701999999;COMPETENCIA RUIM;OUTRA;AMBULATORIAL;1,00;0,00;0,00;202600\n",
        encoding="utf-8-sig",
    )
    rows, comp = parse_sigtap_csv(csv_path)
    assert comp == "2026-11"
    assert [r.co_procedimento for r in rows] == ["0701010010", "0701060018"]
    assert rows[0].modalidades == ("AMBULATORIAL", "HOSPITALAR")
    assert rows[0].valor_sa_centavos == 59400
    assert rows[1].valor_sa_centavos == 2550

    out_dir = tmp_path / "out_budget"
    budget_db = tmp_path / "budget.sqlite"
    budget_conn = sqlite3.connect(budget_db)
    init_saude_sqlite_schema(budget_conn)
    try:
        with pytest.raises(ValueError, match="orçamento compacto"):
            build_sigtap_opm_artifacts(
                input_path=csv_path,
                output_dir=out_dir,
                snapshot_tag="budget-test",
                max_gzip_bytes=16,
                sqlite_conn=budget_conn,
            )
        count = budget_conn.execute("SELECT COUNT(*) FROM sigtap_opm").fetchone()[0]
    finally:
        budget_conn.close()
    assert count == 0
    assert not (out_dir / "sigtap" / SIGTAP_OPM_FILENAME).exists()


def test_layout_rejects_overlap_and_non_strict_ascii_ints() -> None:
    with pytest.raises(ValueError, match="Sobreposição"):
        parse_sigtap_layout(
            io.StringIO(
                "Coluna,Tamanho,Inicio,Fim,Tipo\n"
                "CO_PROCEDIMENTO,10,1,10,VARCHAR2\n"
                "NO_PROCEDIMENTO,10,5,14,VARCHAR2\n"
            ),
            label="overlap.txt",
        )
    for bad_coord in ("1_0", "+10", "\u0661\u0660"):
        with pytest.raises(ValueError, match="dígitos ASCII estritos"):
            parse_sigtap_layout(
                io.StringIO(
                    f"Coluna,Tamanho,Inicio,Fim,Tipo\nCO_PROCEDIMENTO,{bad_coord},1,10,VARCHAR2\n"
                ),
                label="non_ascii.txt",
            )


def test_csv_rejects_truncated_and_extra_column_rows(tmp_path: Path) -> None:
    csv_path = tmp_path / "malformed.csv"
    csv_path.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0701010010;CADEIRA TRUNCADA\n"
        "0701010020;EXTRA COLUNA;10,00;0,00;0,00;202610;SOBRANDO\n"
        "0701010030;VALIDA;10,00;0,00;0,00;202610\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "out_malformed"
    manifest = build_sigtap_opm_artifacts(
        input_path=csv_path,
        output_dir=out_dir,
        snapshot_tag="malformed-test",
        default_competencia="2026-10",
    )
    assert manifest["record_count"] == 1
    assert manifest["stats"]["rejected_lines"] == 2


class _FakeHttpResponse:
    def __init__(self, payload: bytes, headers: dict[str, str] | None = None) -> None:
        self._payload = payload
        self._pos = 0
        self.headers = headers or {}

    def __enter__(self) -> _FakeHttpResponse:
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


def _make_http_error(url: str, code: int) -> Exception:
    import email.message
    import urllib.error

    return urllib.error.HTTPError(url, code, f"HTTP {code}", email.message.Message(), None)


def test_validate_safe_remote_url_and_redirect_handler() -> None:
    import urllib.request

    from etl.common import (
        LiveSourceError,
        _SafeAllowlistedRedirectHandler,
        validate_safe_remote_url,
    )

    assert (
        validate_safe_remote_url("https://sigtap.datasus.gov.br/TabelaUnificada_202612.zip")
        == "https://sigtap.datasus.gov.br/TabelaUnificada_202612.zip"
    )
    assert (
        validate_safe_remote_url("https://gov.br/saude/dados.json")
        == "https://gov.br/saude/dados.json"
    )
    assert (
        validate_safe_remote_url(
            "http://ftp2.datasus.gov.br/pub/sigtap/TabelaUnificada_202612.zip",
            allow_http_hosts=frozenset({"ftp2.datasus.gov.br"}),
        )
        == "http://ftp2.datasus.gov.br/pub/sigtap/TabelaUnificada_202612.zip"
    )

    for bad in (
        "",
        "http://sigtap.datasus.gov.br/x.zip",
        "file:///etc/passwd",
        "ftp://sigtap.datasus.gov.br/x.zip",
        "javascript:alert(1)",
        "data:text/plain,abc",
        "https://evil.com/x.zip",
        "https://evilgov.br/x.zip",
        "https://gov.br.evil.com/x.zip",
        "https://user:pass@sigtap.datasus.gov.br/x.zip",
        "https://127.0.0.1/x.zip",
        "https://[::1]/x.zip",
        "https://localhost/x.zip",
        "https://sigtap.datasus.gov.br:8443/x.zip",
        "https://sigtap.datasus.gov.br/x.zip\nfoo",
    ):
        with pytest.raises(LiveSourceError):
            validate_safe_remote_url(bad)

    # HTTP opt-in é restrito exatamente ao host autorizado
    with pytest.raises(LiveSourceError):
        validate_safe_remote_url(
            "http://outro.datasus.gov.br/x.zip",
            allow_http_hosts=frozenset({"ftp2.datasus.gov.br"}),
        )

    req = urllib.request.Request("https://sigtap.datasus.gov.br/start.zip")
    for bad_target in (
        "https://evil.com/payload.zip",
        "file:///etc/passwd",
        "http://sigtap.datasus.gov.br/downgrade.zip",
    ):
        handler = _SafeAllowlistedRedirectHandler(
            allowed_host_suffixes=("gov.br",),
            allow_http_hosts=frozenset(),
            max_redirects=3,
        )
        with pytest.raises(LiveSourceError):
            handler.redirect_request(req, None, 302, "Found", {}, bad_target)

    # Excesso de redirecionamentos (loop) falha com LiveSourceError
    loop_handler = _SafeAllowlistedRedirectHandler(
        allowed_host_suffixes=("gov.br",),
        allow_http_hosts=frozenset(),
        max_redirects=2,
    )
    ok_target = "https://sigtap.datasus.gov.br/next.zip"
    assert loop_handler.redirect_request(req, None, 302, "Found", {}, ok_target) is not None
    assert loop_handler.redirect_request(req, None, 302, "Found", {}, ok_target) is not None
    with pytest.raises(LiveSourceError, match="redirecionamentos"):
        loop_handler.redirect_request(req, None, 302, "Found", {}, ok_target)


def test_zip_security_guards_slip_symlink_encrypted_members_and_bomb(tmp_path: Path) -> None:
    import stat

    from etl.common import LiveSourceError, safe_extract_zip, validate_zip_archive

    for bad_name in ("../evil.txt", "/etc/passwd", "sub/../../escape.txt", "a\\..\\b.txt"):
        zp = tmp_path / "slip.zip"
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr(bad_name, b"boom")
        with pytest.raises(LiveSourceError):
            validate_zip_archive(zp)

    # Symlink POSIX no ZIP
    sym_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, b"/etc/passwd")
    with pytest.raises(LiveSourceError, match="symlink"):
        validate_zip_archive(sym_zip)

    # Membro criptografado (zipfile.writestr zera flag_bits; grava bit 0 no header central/local)
    enc_zip = tmp_path / "enc.zip"
    with zipfile.ZipFile(enc_zip, "w") as zf:
        zf.writestr("secret.txt", b"abc")
    raw_zip = bytearray(enc_zip.read_bytes())
    cd_idx = raw_zip.index(b"PK\x01\x02")
    raw_zip[cd_idx + 8] |= 0x01
    lh_idx = raw_zip.index(b"PK\x03\x04")
    raw_zip[lh_idx + 6] |= 0x01
    enc_zip.write_bytes(raw_zip)
    with pytest.raises(LiveSourceError, match="criptografado"):
        validate_zip_archive(enc_zip)

    # Excesso de membros
    many_zip = tmp_path / "many.zip"
    with zipfile.ZipFile(many_zip, "w") as zf:
        for i in range(5):
            zf.writestr(f"f{i}.txt", b"x")
    with pytest.raises(LiveSourceError, match="membros"):
        validate_zip_archive(many_zip, max_members=3)

    # ZIP bomb (alta taxa de compressão)
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.txt", b"\x00" * 200_000)
    with pytest.raises(LiveSourceError, match=r"ZIP bomb|compressão"):
        validate_zip_archive(bomb_zip, max_ratio=50)
    with pytest.raises(LiveSourceError, match=r"ZIP bomb|compressão"):
        safe_extract_zip(bomb_zip, tmp_path / "extract_bomb", max_ratio=50)


def test_discover_and_fetch_sigtap_live_success_retry_and_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from etl.common import LiveSourceError
    from etl.sigtap import discover_latest_sigtap_url, fetch_sigtap_opm_live

    fixture_zip = tmp_path / "src_sigtap.zip"
    _build_fixture_zip(fixture_zip, encoding="utf-8")
    zip_bytes = fixture_zip.read_bytes()

    html_page = (
        b"<html><body>"
        b'<a href="https://evil.com/TabelaUnificada_209912.zip">externo</a>'
        b'<a href="https://evilgov.br/TabelaUnificada_209911.zip">spoof</a>'
        b'<a href="https://gov.br.evil.com/TabelaUnificada_209910.zip">spoof2</a>'
        b'<a href="/downloads/TabelaUnificada_202610_v1.zip">antigo</a>'
        b'<a href="/downloads/TabelaUnificada_202612_v2.zip">atual</a>'
        b"</body></html>"
    )

    calls: list[str] = []
    sleeps: list[float] = []
    zip_attempts = 0

    class _FakeOpener:
        def open(self, req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            nonlocal zip_attempts
            calls.append(req.full_url)
            if req.full_url.endswith("inicio.jsp"):
                return _FakeHttpResponse(html_page)
            if req.full_url.endswith("TabelaUnificada_202612_v2.zip"):
                zip_attempts += 1
                if zip_attempts == 1:
                    raise _make_http_error(req.full_url, 503)
                if zip_attempts == 2:
                    raise urllib.error.URLError(TimeoutError("timeout"))
                return _FakeHttpResponse(zip_bytes)
            raise _make_http_error(req.full_url, 404)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOpener())

    discovered = discover_latest_sigtap_url(
        index_urls=("https://sigtap.datasus.gov.br/tabela-unificada/app/sec/inicio.jsp",),
        sleep_fn=sleeps.append,
    )
    assert discovered == "https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612_v2.zip"

    dest = tmp_path / "live_out.zip"
    url, sha_hex, count = fetch_sigtap_opm_live(
        dest_path=dest,
        index_urls=("https://sigtap.datasus.gov.br/tabela-unificada/app/sec/inicio.jsp",),
        min_rows=4,
        initial_backoff=1.0,
        jitter=0.0,
        sleep_fn=sleeps.append,
    )
    assert url == discovered
    assert count == 4
    assert sha_hex == hashlib.sha256(zip_bytes).hexdigest()
    assert sleeps == [1.0, 2.0]

    # 404 não deve sofrer retry
    calls_404 = 0

    class _Fake404:
        def open(self, req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            nonlocal calls_404
            calls_404 += 1
            raise _make_http_error(req.full_url, 404)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _Fake404())
    sleeps_404: list[float] = []
    dest_404 = tmp_path / "missing.zip"
    with pytest.raises(LiveSourceError, match="404"):
        fetch_sigtap_opm_live(
            dest_path=dest_404,
            sigtap_url="https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            max_attempts=3,
            sleep_fn=sleeps_404.append,
        )
    assert calls_404 == 1
    assert sleeps_404 == []
    assert not dest_404.exists()

    # HTML error page disfarçada de ZIP -> rejeitada e arquivo removido
    class _FakeHtml:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            return _FakeHttpResponse(b"<!DOCTYPE html><html><body>Manutencao</body></html>")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeHtml())
    dest_html = tmp_path / "html_fake.zip"
    with pytest.raises(LiveSourceError, match="HTML"):
        fetch_sigtap_opm_live(
            dest_path=dest_html,
            sigtap_url="https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            min_rows=1,
        )
    assert not dest_html.exists()

    # Abaixo de min_rows e Content-Length / byte cap -> falha limpa sem arquivo parcial
    class _FakeOk:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            return _FakeHttpResponse(zip_bytes)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeOk())
    dest_min = tmp_path / "too_few.zip"
    with pytest.raises(LiveSourceError, match="abaixo do mínimo"):
        fetch_sigtap_opm_live(
            dest_path=dest_min,
            sigtap_url="https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            min_rows=10,
        )
    assert not dest_min.exists()

    dest_cap = tmp_path / "capped.zip"
    with pytest.raises(LiveSourceError, match="limite"):
        fetch_sigtap_opm_live(
            dest_path=dest_cap,
            sigtap_url="https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            max_bytes=16,
            min_rows=1,
        )
    assert not dest_cap.exists()

    class _FakeCL:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            return _FakeHttpResponse(b"ok", headers={"Content-Length": "999999"})

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakeCL())
    with pytest.raises(LiveSourceError, match="Content-Length"):
        fetch_sigtap_opm_live(
            dest_path=tmp_path / "cl_cap.zip",
            sigtap_url="https://sigtap.datasus.gov.br/downloads/TabelaUnificada_202612.zip",
            max_bytes=128,
            min_rows=1,
        )


def test_round1_review_regressions_url_ssl_zip_html_and_sigtap_sort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ssl
    import struct
    import urllib.error
    import urllib.request

    from etl.common import (
        LiveSourceError,
        _SafeAllowlistedRedirectHandler,
        download_file,
        fetch_url_resilient,
        looks_like_html_payload,
        safe_extract_zip,
        validate_safe_remote_url,
        validate_zip_archive,
    )
    from etl.sigtap import discover_latest_sigtap_url

    # MINOR #8: esquema maiúsculo válido RFC 3986
    assert validate_safe_remote_url("HTTPS://WWW.GOV.BR/test") == "HTTPS://WWW.GOV.BR/test"

    # MAJOR #4: caracteres invisíveis / formato Unicode (Cf/Cc) bloqueados
    for bad_cf in (
        "https://www.gov.br/x\ufeff",
        "https://www.gov.br/x\u200b",
        "https://www.gov.br/x\u202e",
        "https://www.gov.br/x\u2060",
    ):
        with pytest.raises(LiveSourceError):
            validate_safe_remote_url(bad_cf)
        redir_handler = _SafeAllowlistedRedirectHandler(
            allowed_host_suffixes=("gov.br",),
            allow_http_hosts=frozenset(),
        )
        req0 = urllib.request.Request("https://www.gov.br/start")
        with pytest.raises(LiveSourceError):
            redir_handler.redirect_request(req0, None, 302, "Found", {}, bad_cf)

    # MINOR #10: Authorization e Cookie removidos em redirect cross-origin
    hdr_handler = _SafeAllowlistedRedirectHandler(
        allowed_host_suffixes=("gov.br",),
        allow_http_hosts=frozenset(),
    )
    req_auth = urllib.request.Request(
        "https://www.gov.br/start",
        headers={"Authorization": "Bearer secret", "Cookie": "sid=1", "User-Agent": "ua"},
    )
    cross_req = hdr_handler.redirect_request(
        req_auth, None, 302, "Found", {}, "https://dados.saude.gov.br/next"
    )
    assert cross_req is not None
    assert not any(k.lower() in {"authorization", "cookie"} for k in cross_req.headers)
    assert not any(k.lower() in {"authorization", "cookie"} for k in cross_req.unredirected_hdrs)

    same_handler = _SafeAllowlistedRedirectHandler(
        allowed_host_suffixes=("gov.br",),
        allow_http_hosts=frozenset(),
    )
    same_req = same_handler.redirect_request(
        req_auth, None, 302, "Found", {}, "https://www.gov.br/other"
    )
    assert same_req is not None
    assert same_req.get_header("Authorization") == "Bearer secret"

    # MAJOR #3: ssl.SSLError genérico faz fail-fast (calls == 1) em fetch_url_resilient e legado
    ssl_calls = 0
    ssl_sleeps: list[float] = []

    class _SslErrOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            nonlocal ssl_calls
            ssl_calls += 1
            raise urllib.error.URLError(ssl.SSLError("bad ssl handshake"))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _SslErrOpener())
    with pytest.raises(LiveSourceError, match="TLS"):
        fetch_url_resilient(
            "https://www.gov.br/test",
            max_attempts=3,
            initial_backoff=1.0,
            jitter=0.0,
            sleep_fn=ssl_sleeps.append,
        )
    assert ssl_calls == 1
    assert ssl_sleeps == []

    ssl_calls = 0
    with pytest.raises(urllib.error.URLError):
        download_file(
            "https://www.gov.br/test",
            tmp_path / "ssl_legacy.bin",
            max_attempts=3,
            initial_backoff=1.0,
            jitter=0.0,
            sleep_fn=ssl_sleeps.append,
        )
    assert ssl_calls == 1
    assert ssl_sleeps == []

    # MINOR #6: looks_like_html_payload detecta BOM após whitespace e comentários HTML iniciais
    assert looks_like_html_payload(b"  \xef\xbb\xbf<html><body>err</body></html>") is True
    assert looks_like_html_payload(b"   <!-- comment -->\n<!DOCTYPE html><html></html>") is True
    assert looks_like_html_payload(b"<!-- unclosed html comment") is True
    assert looks_like_html_payload(b"CO_PROCEDIMENTO;NO_PROCEDIMENTO\n0701010010;X\n") is False

    # MAJOR #2(a): compress_size falsificado no Central Directory é bloqueado
    spoof_zip = tmp_path / "spoof_cd.zip"
    with zipfile.ZipFile(spoof_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("zeros.txt", b"\x00" * 100_000)
    raw_spoof = bytearray(spoof_zip.read_bytes())
    cd_pos = raw_spoof.index(b"PK\x01\x02")
    raw_spoof[cd_pos + 20 : cd_pos + 24] = struct.pack("<I", 500_000)
    spoof_zip.write_bytes(raw_spoof)
    with pytest.raises(LiveSourceError):
        validate_zip_archive(spoof_zip, max_ratio=10)

    # MAJOR #2(b): ZipInfo.file_size mentiroso causa BadZipFile/CRC -> convertido em LiveSourceError
    lying_zip = tmp_path / "lying_size.zip"
    with zipfile.ZipFile(lying_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("m1.txt", b"A" * 100_000)
    raw_lying = bytearray(lying_zip.read_bytes())
    cd_l = raw_lying.index(b"PK\x01\x02")
    raw_lying[cd_l + 24 : cd_l + 28] = struct.pack("<I", 50)
    lh_l = raw_lying.index(b"PK\x03\x04")
    raw_lying[lh_l + 22 : lh_l + 26] = struct.pack("<I", 50)
    lying_zip.write_bytes(raw_lying)
    extract_dir = tmp_path / "lying_extract"
    with pytest.raises(LiveSourceError):
        safe_extract_zip(lying_zip, extract_dir, max_ratio=1000)
    assert not (extract_dir / "m1.txt").exists()

    # MINOR #5 & #7: âncora (?:^|/), ordenação numérica v10 > v9, e href sem aspas com '='
    page = (
        b"<html><body>"
        b'<a href="https://sigtap.datasus.gov.br/fooTabelaUnificada_209912_v1.zip">spoof</a>'
        b'<a href="https://sigtap.datasus.gov.br/dl/TabelaUnificada_202612_v9.zip">v9</a>'
        b"<a href=https://sigtap.datasus.gov.br/dl/TabelaUnificada_202612_v10.zip?a=1&amp;b=2>v10</a>"
        b"</body></html>"
    )

    class _FakePageOpener:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            return _FakeHttpResponse(page)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _FakePageOpener())
    chosen = discover_latest_sigtap_url(
        index_urls=("https://sigtap.datasus.gov.br/inicio.jsp",),
    )
    assert chosen == "https://sigtap.datasus.gov.br/dl/TabelaUnificada_202612_v10.zip?a=1&b=2"


class _FakeFtpClient:
    def __init__(
        self,
        *,
        entries: list[str] | None = None,
        payloads: dict[str, bytes] | None = None,
        sizes: dict[str, int | None] | None = None,
        fail_nlst_attempts: int = 0,
        fail_retr_attempts: int = 0,
        fail_connect_exc: Exception | None = None,
    ) -> None:
        self._entries = entries or []
        self._payloads = payloads or {}
        self._sizes = sizes or {}
        self._fail_nlst_attempts = fail_nlst_attempts
        self._fail_retr_attempts = fail_retr_attempts
        self._fail_connect_exc = fail_connect_exc
        self.nlst_calls = 0
        self.retr_calls = 0
        self.connected_to: tuple[str, int] | None = None
        self.logged_in: tuple[str, str] | None = None
        self.pasv: bool | None = None
        self.cwd_dir: str | None = None

    def __call__(self) -> ftplib.FTP:
        from typing import cast

        return cast(ftplib.FTP, self)

    def connect(self, host: str, port: int = 21, timeout: float = 0.0) -> str:
        if self._fail_connect_exc is not None:
            raise self._fail_connect_exc
        self.connected_to = (host, port)
        return "220 ready"

    def login(self, user: str = "anonymous", passwd: str = "") -> str:
        self.logged_in = (user, passwd)
        return "230 ok"

    def set_pasv(self, val: bool) -> None:
        self.pasv = val

    def cwd(self, dirname: str) -> str:
        self.cwd_dir = dirname
        return "250 ok"

    def nlst(self, dirname: str) -> list[str]:
        self.nlst_calls += 1
        if self.nlst_calls <= self._fail_nlst_attempts:
            raise OSError("transient ftp list error")
        return list(self._entries)

    def size(self, filename: str) -> int | None:
        return self._sizes.get(filename)

    def retrbinary(self, cmd: str, callback: object, blocksize: int = 8192) -> str:
        from collections.abc import Callable
        from typing import cast

        self.retr_calls += 1
        if self.retr_calls <= self._fail_retr_attempts:
            raise OSError("transient ftp retr error")
        fname = cmd.split(" ", 1)[1]
        data = self._payloads[fname]
        cb = cast(Callable[[bytes], object], callback)
        for i in range(0, len(data), max(1, blocksize)):
            cb(data[i : i + max(1, blocksize)])
        return "226 complete"

    def quit(self) -> str:
        return "221 bye"

    def close(self) -> None:
        return None


def test_sigtap_discovery_urls_order_and_scoped_http_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from etl.common import LiveSourceError
    from etl.sigtap import (
        SIGTAP_ALLOWED_HTTP_HOSTS,
        SIGTAP_DISCOVERY_URLS,
        discover_latest_sigtap_url,
    )

    assert SIGTAP_DISCOVERY_URLS[0].startswith("https://sigtap.datasus.gov.br/")
    https_indices = [
        i for i, u in enumerate(SIGTAP_DISCOVERY_URLS) if u.startswith("https://sigtap.")
    ]
    http_indices = [
        i for i, u in enumerate(SIGTAP_DISCOVERY_URLS) if u.startswith("http://sigtap.")
    ]
    assert https_indices and http_indices
    assert max(https_indices) < min(http_indices)
    assert set(SIGTAP_ALLOWED_HTTP_HOSTS) == {"sigtap.datasus.gov.br", "ftp2.datasus.gov.br"}

    seen_urls: list[str] = []

    class _HttpsRefusedHttpOk:
        def open(self, req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            seen_urls.append(req.full_url)
            if req.full_url.startswith("https://sigtap.datasus.gov.br/"):
                raise urllib.error.URLError(ConnectionRefusedError("443 refused"))
            if req.full_url == "http://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp":
                return _FakeHttpResponse(
                    b"<html><body>"
                    b'<a href="http://outro.gov.br/TabelaUnificada_209912_v1.zip">blocked_http</a>'
                    b'<a href="http://evil.com/TabelaUnificada_209912_v2.zip">blocked_evil</a>'
                    b'<a href="/downloads/TabelaUnificada_202611_v2612231624.zip">http_ok</a>'
                    b"</body></html>"
                )
            raise _make_http_error(req.full_url, 404)

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _HttpsRefusedHttpOk())
    found = discover_latest_sigtap_url(
        index_urls=(
            "https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
            "http://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
        ),
        max_attempts=1,
        sleep_fn=lambda _s: None,
    )
    assert found == "http://sigtap.datasus.gov.br/downloads/TabelaUnificada_202611_v2612231624.zip"
    assert seen_urls == [
        "https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
        "http://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
    ]

    # Chamador pode forçar HTTPS-only explicitamente passando allow_http_hosts=frozenset()
    with pytest.raises(LiveSourceError):
        discover_latest_sigtap_url(
            index_urls=("http://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",),
            allow_http_hosts=frozenset(),
            max_attempts=1,
        )

    # HTTP fora da allowlist DATASUS continua estritamente bloqueado
    with pytest.raises(LiveSourceError):
        discover_latest_sigtap_url(
            index_urls=("http://outro.datasus.gov.br/download.jsp",),
            max_attempts=1,
        )

    # Tie-breaker favorece HTTPS > HTTP > FTP na mesma competência/versão
    class _TiePage:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            return _FakeHttpResponse(
                b'<a href="ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611_v2.zip">ftp</a>'
                b'<a href="http://sigtap.datasus.gov.br/dl/TabelaUnificada_202611_v2.zip">http</a>'
                b'<a href="https://sigtap.datasus.gov.br/dl/TabelaUnificada_202611_v2.zip">https</a>'
            )

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _TiePage())
    assert (
        discover_latest_sigtap_url(
            index_urls=("https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",),
            max_attempts=1,
        )
        == "https://sigtap.datasus.gov.br/dl/TabelaUnificada_202611_v2.zip"
    )
    _ = tmp_path


def test_validate_safe_sigtap_ftp_url_guards() -> None:
    from etl.common import LiveSourceError
    from etl.sigtap import validate_safe_sigtap_ftp_url

    host, norm_dir, fname = validate_safe_sigtap_ftp_url(
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611_v2612231624.zip"
    )
    assert host == "ftp2.datasus.gov.br"
    assert norm_dir == "/pub/sistemas/tup/downloads"
    assert fname == "TabelaUnificada_202611_v2612231624.zip"

    # Porta 21 explícita permitida
    assert (
        validate_safe_sigtap_ftp_url(
            "ftp://ftp2.datasus.gov.br:21/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip"
        )[2]
        == "TabelaUnificada_202611.zip"
    )

    for bad in (
        "",
        "https://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://evil.com/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://outro.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://user:pass@ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://ftp2.datasus.gov.br:2121/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://189.28.143.1/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/../TabelaUnificada_202611.zip",
        "ftp://ftp2.datasus.gov.br/outro/dir/TabelaUnificada_202611.zip",
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/malicious.zip",
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip?x=1",
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip\n",
        "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip\u200b",
    ):
        with pytest.raises(LiveSourceError):
            validate_safe_sigtap_ftp_url(bad)


def test_discover_download_and_fetch_sigtap_ftp_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from etl.common import LiveSourceError
    from etl.sigtap import (
        discover_latest_sigtap_ftp_url,
        download_sigtap_ftp_file,
        fetch_sigtap_opm_live,
    )

    fixture_zip = tmp_path / "ftp_src.zip"
    _build_fixture_zip(fixture_zip, encoding="utf-8")
    zip_bytes = fixture_zip.read_bytes()

    fake_ftp = _FakeFtpClient(
        entries=[
            "manual",
            "/pub/sistemas/tup/downloads/TabelaUnificada_202610.zip",
            "TabelaUnificada_202611_v9.zip",
            "TabelaUnificada_202611_v10.zip",
            "../TabelaUnificada_209912_v99.zip",
            "outro.txt",
        ],
        payloads={"TabelaUnificada_202611_v10.zip": zip_bytes},
        fail_nlst_attempts=1,
        fail_retr_attempts=1,
    )
    sleeps: list[float] = []
    discovered = discover_latest_sigtap_ftp_url(
        initial_backoff=1.0,
        jitter=0.0,
        sleep_fn=sleeps.append,
        ftp_factory=fake_ftp,
    )
    assert (
        discovered
        == "ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_202611_v10.zip"
    )
    assert fake_ftp.connected_to == ("ftp2.datasus.gov.br", 21)
    assert fake_ftp.pasv is True
    assert sleeps == [1.0]

    # Empty listing -> LiveSourceError
    with pytest.raises(LiveSourceError, match="Nenhum arquivo"):
        discover_latest_sigtap_ftp_url(
            max_attempts=1,
            ftp_factory=_FakeFtpClient(entries=["manual"]),
        )

    # HTTP(S) portals fail -> fetch_sigtap_opm_live cai para FTP oficial
    class _RefusedWeb:
        def open(self, _req: urllib.request.Request, *, timeout: float = 0.0) -> _FakeHttpResponse:
            raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_args: _RefusedWeb())
    ftp_for_fetch = _FakeFtpClient(
        entries=["TabelaUnificada_202611_v10.zip"],
        payloads={"TabelaUnificada_202611_v10.zip": zip_bytes},
    )
    dest = tmp_path / "ftp_live.zip"
    url, sha_hex, count = fetch_sigtap_opm_live(
        dest_path=dest,
        index_urls=("https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",),
        min_rows=4,
        max_attempts=1,
        sleep_fn=lambda _s: None,
        ftp_factory=ftp_for_fetch,
    )
    assert url == discovered
    assert count == 4
    assert sha_hex == hashlib.sha256(zip_bytes).hexdigest()
    assert dest.exists()

    # URL FTP explícita válida funciona; host não oficial falha
    dest_exp = tmp_path / "ftp_explicit.zip"
    url_e, _sha_e, count_e = fetch_sigtap_opm_live(
        dest_path=dest_exp,
        sigtap_url=discovered,
        min_rows=4,
        max_attempts=1,
        ftp_factory=_FakeFtpClient(payloads={"TabelaUnificada_202611_v10.zip": zip_bytes}),
    )
    assert url_e == discovered
    assert count_e == 4
    with pytest.raises(LiveSourceError):
        fetch_sigtap_opm_live(
            dest_path=tmp_path / "bad_ftp.zip",
            sigtap_url="ftp://evil.com/pub/sistemas/tup/downloads/TabelaUnificada_202611.zip",
        )

    # Limite FTP SIZE / max_bytes / min_rows limpam arquivo parcial e destino
    oversized_dest = tmp_path / "ftp_size_cap.zip"
    with pytest.raises(LiveSourceError, match="Tamanho FTP"):
        download_sigtap_ftp_file(
            discovered,
            oversized_dest,
            max_bytes=64,
            max_attempts=1,
            ftp_factory=_FakeFtpClient(
                payloads={"TabelaUnificada_202611_v10.zip": zip_bytes},
                sizes={"TabelaUnificada_202611_v10.zip": 999999},
            ),
        )
    assert not oversized_dest.exists()
    assert not oversized_dest.with_name(f"{oversized_dest.name}.part").exists()

    min_dest = tmp_path / "ftp_min_rows.zip"
    with pytest.raises(LiveSourceError, match="abaixo do mínimo"):
        fetch_sigtap_opm_live(
            dest_path=min_dest,
            sigtap_url=discovered,
            min_rows=50,
            max_attempts=1,
            ftp_factory=_FakeFtpClient(payloads={"TabelaUnificada_202611_v10.zip": zip_bytes}),
        )
    assert not min_dest.exists()

    # Ambos HTTP(S) e FTP indisponíveis -> erro combinado orientando flags manuais
    with pytest.raises(LiveSourceError, match="--sigtap-opm-url"):
        fetch_sigtap_opm_live(
            dest_path=tmp_path / "both_fail.zip",
            index_urls=("https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",),
            max_attempts=1,
            sleep_fn=lambda _s: None,
            ftp_factory=_FakeFtpClient(fail_connect_exc=OSError("ftp down")),
        )
