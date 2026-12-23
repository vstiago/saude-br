"""Testes do ETL streaming SIGTAP Grupo 07 (OPM — layout posicional DataSUS e CSV)."""

from __future__ import annotations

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
