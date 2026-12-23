"""Testes do ETL streaming de operadoras ANS (CADOP, IDSS, IGR e TR/NIP PDA-048)."""

from __future__ import annotations

import gzip
import hashlib
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from etl.ans.operadoras import (
    OPERADORAS_ANS_FILENAME,
    OPERADORAS_ANS_MANIFEST_FILENAME,
    OPERADORAS_ANS_MAX_GZIP_BYTES,
    SAFE_OPERADORAS_FILENAME_RE,
    OperadorasEtlStats,
    build_operadoras_ans_artifacts,
    download_and_build_operadoras_ans,
    normalize_registro_ans,
    parse_idss_csv,
    parse_igr_csv,
    parse_nip_tr_csv,
    parse_strict_decimal,
)
from etl.common import init_saude_sqlite_schema

from saude_br.core.catalog_store import get_catalog_status


def _write_cadop_ativas(path: Path) -> None:
    path.write_text(
        "REGISTRO_OPERADORA;CNPJ;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;LOGRADOURO;"
        "CIDADE;UF;CEP;TELEFONE;ENDERECO_ELETRONICO;REPRESENTANTE;DATA_REGISTRO_ANS\n"
        '"582";"00.000.000/0001-00";"PORTO SEGURO - SEGURO SAÚDE S/A";'
        '"Porto Seguro Saúde";"Seguradora Especializada em Saúde";"Rua Teste";'
        '"São Paulo";"SP";"01000000";"11999999999";"contato@exemplo.invalid";'
        '"NOME REPRESENTANTE";"2000-01-15"\n'
        '"005711";"11.111.111/0001-11";"BRADESCO SAÚDE S.A.";"Bradesco Saúde";'
        '"Seguradora Especializada em Saúde";"Av. Teste";"Rio de Janeiro";"RJ";'
        '"20000000";"21999999999";"corp@exemplo.invalid";"OUTRO REP";"1999-12-01"\n'
        '"005711";"11.111.111/0001-11";"BRADESCO DUPLICADA";"Dup";'
        '"Seguradora Especializada em Saúde";"Av. Teste";"Rio de Janeiro";"RJ";'
        '"20000000";"";"";"";"1999-12-01"\n'
        '"300730";"22.222.222/0001-22";"DENTAL GOLD ASSISTÊNCIA ODONTOLÓGICA LTDA.";'
        '"Dental Gold";"Odontologia de Grupo";"Rua X";"Belo Horizonte";"MG";'
        '"30000000";"";"";"";"15/06/2010"\n'
        '"BAD12";"33.333.333/0001-33";"INVALIDA LTDA";"";"Medicina de Grupo";'
        '"Rua Y";"Curitiba";"PR";"";"";"";"";"2020-01-01"\n'
        '"1234567";"44.444.444/0001-44";"LONGA DEMAIS LTDA";"";"Medicina de Grupo";'
        '"Rua Z";"Curitiba";"PR";"";"";"";"";"2020-01-01"\n',
        encoding="utf-8",
    )


def _write_cadop_canceladas(path: Path) -> None:
    path.write_text(
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;"
        "DATA_REGISTRO_ANS;DATA_DESCREDENCIAMENTO\n"
        '"410942";"24 HORAS SISTEMA DE SAUDE S/C LTDA";"24 Horas";'
        '"Medicina de Grupo";"Rio de Janeiro";"RJ";"2000-03-23";"2003-12-19"\n'
        '"000582";"PORTO CONFLITO CANCELADA";"Porto Conflito";'
        '"Seguradora Especializada em Saúde";"São Paulo";"SP";"2000-01-15";"2015-05-01"\n'
        '"999001";"OPERADORA DATA INVALIDA";"";"Medicina de Grupo";"Recife";"PE";'
        '"2010-02-30";"2020-13-01"\n',
        encoding="utf-8",
    )


def _write_idss_wide(path: Path) -> None:
    path.write_text(
        '"REGISTRO_OPERADORA";"IDSS_2024_2023";"IDSS_2025_2024"\n'
        '"000582";"0,6500";"0,7891"\n'
        '"005711";"0,8123";"ND"\n'
        '"300730";"1,5000";"-0,2000"\n'
        '"410942";"NaN";"Inf"\n',
        encoding="utf-8",
    )


def _write_igr_csv(path: Path) -> None:
    path.write_text(
        "REGISTRO_OPERADORA;COBERTURA;IGR;RESOLUTIVIDADE_NIP_PCT;COMPETENCIA\n"
        '"000582";"Assistência médica";76,93;88,50;"2026-11"\n'
        '"000582";"Exclusivamente odontológica";0,77;95,00;"2026-11"\n'
        '"000582";"Assistência médica";99,99;70,00;"2026-10"\n'
        '"005711";"Assistência médica";86.97;105.00;"2026-11"\n'
        '"300730";"Assistência médica";50,00;80,00;"2026-11"\n'
        '"300730";"Exclusivamente odontológica";2,35;96,25;"2026-11"\n'
        '"410942";"Assistência médica";-1,00;50,00;"2026-11"\n',
        encoding="utf-8",
    )


def test_normalize_registro_ans() -> None:
    assert normalize_registro_ans("582") == "000582"
    assert normalize_registro_ans(" 005711 ") == "005711"
    assert normalize_registro_ans("1") == "000001"
    for bad in ("", "   ", "1234567", "00571A", "12-34", "١٢٣"):
        assert normalize_registro_ans(bad) is None


def test_parse_strict_decimal() -> None:
    assert parse_strict_decimal(
        "0,5222", min_value=Decimal("0"), max_value=Decimal("1"), quant=Decimal("0.0001")
    ) == ("0.5222", False)
    assert parse_strict_decimal(
        "0.75", min_value=Decimal("0"), max_value=Decimal("1"), quant=Decimal("0.0001")
    ) == ("0.7500", False)
    assert parse_strict_decimal(
        "1.234,56", min_value=Decimal("0"), max_value=None, quant=Decimal("0.01")
    ) == ("1234.56", False)
    assert parse_strict_decimal(
        "1,234.56", min_value=Decimal("0"), max_value=None, quant=Decimal("0.01")
    ) == ("1234.56", False)
    assert parse_strict_decimal(
        "ND", min_value=Decimal("0"), max_value=Decimal("1"), quant=Decimal("0.0001")
    ) == (None, False)
    assert parse_strict_decimal(
        "", min_value=Decimal("0"), max_value=Decimal("1"), quant=Decimal("0.0001")
    ) == (None, False)
    for bad in ("-0.1", "1.01", "NaN", "Inf", "-Inf", "1e-2", "1,2,3", "abc", "+0.5", "9" * 29):
        val, rejected = parse_strict_decimal(
            bad, min_value=Decimal("0"), max_value=Decimal("1"), quant=Decimal("0.0001")
        )
        assert val is None and rejected is True, bad


def test_build_operadoras_ans_artifacts_roundtrip_and_dedup(tmp_path: Path) -> None:
    ativas = tmp_path / "cadop_ativas.csv"
    canceladas = tmp_path / "cadop_canceladas.csv"
    idss = tmp_path / "idss.csv"
    igr = tmp_path / "igr.csv"
    _write_cadop_ativas(ativas)
    _write_cadop_canceladas(canceladas)
    _write_idss_wide(idss)
    _write_igr_csv(igr)

    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    try:
        init_saude_sqlite_schema(conn)
        manifest = build_operadoras_ans_artifacts(
            cadop_ativas_input=ativas,
            cadop_canceladas_input=canceladas,
            idss_input=idss,
            igr_input=igr,
            output_dir=tmp_path,
            snapshot_tag="data-saude-test",
            sqlite_conn=conn,
        )
    finally:
        conn.close()

    assert manifest["filename"] == OPERADORAS_ANS_FILENAME
    assert SAFE_OPERADORAS_FILENAME_RE.match(manifest["filename"])
    assert manifest["record_count"] == 5
    assert manifest["active_count"] == 3
    assert manifest["canceled_count"] == 2
    assert manifest["ano_base_idss"] == "2024"
    assert manifest["competencia_igr"] == "2026-11"
    assert manifest["competencia_nip"] == "2026-11"
    assert manifest["stats"]["duplicates_skipped"] == 1
    assert manifest["stats"]["conflicts_resolved"] == 1
    assert manifest["stats"]["rejected_cadop_rows"] == 2
    assert manifest["stats"]["rejected_idss_values"] == 4
    assert manifest["stats"]["rejected_igr_values"] == 1
    assert manifest["stats"]["rejected_nip_values"] == 1

    gz_path = tmp_path / "ans" / OPERADORAS_ANS_FILENAME
    manifest_path = tmp_path / "ans" / OPERADORAS_ANS_MANIFEST_FILENAME
    assert manifest_path.exists()
    raw_gz = gz_path.read_bytes()
    assert manifest["byte_size"] == len(raw_gz)
    assert manifest["byte_size"] < OPERADORAS_ANS_MAX_GZIP_BYTES
    assert manifest["sha256"] == hashlib.sha256(raw_gz).hexdigest()

    decoded_text = gzip.decompress(raw_gz).decode("utf-8")
    # Garante que campos pessoais/representante/contato nunca entram no pacote.
    assert "NOME REPRESENTANTE" not in decoded_text
    assert "contato@exemplo.invalid" not in decoded_text
    assert "11999999999" not in decoded_text

    payload = json.loads(decoded_text)
    rows_by_reg = {r[0]: r for r in payload["rows"]}
    # Ativa vence cancelada em conflito (000582).
    assert rows_by_reg["000582"][6] == 1
    assert rows_by_reg["000582"][7] == "0.7891"
    assert rows_by_reg["000582"][8] == "2024"
    # Assistência médica vence odontológica em empate de competência para seguradora.
    assert rows_by_reg["000582"][9] == "76.93"
    assert rows_by_reg["000582"][10] == "2026-11"
    assert rows_by_reg["000582"][11] == "88.50"
    assert rows_by_reg["000582"][12] == "2026-11"
    # Fallback para ano-base anterior quando ano mais recente é ND.
    assert rows_by_reg["005711"][7] == "0.8123"
    assert rows_by_reg["005711"][8] == "2023"
    assert rows_by_reg["005711"][11] is None  # 105.00 rejeitado
    # Operadora odontológica prefere linha de cobertura odontológica.
    assert rows_by_reg["300730"][9] == "2.35"
    assert rows_by_reg["300730"][13] == "2010-06-15"
    # Datas inválidas de calendário descartadas como None.
    assert rows_by_reg["999001"][13] is None
    assert rows_by_reg["999001"][14] is None

    status = get_catalog_status(db_path)
    assert status["counts"]["ans_operadoras"] == 5


def test_pda048_parser_and_separate_competencias_prevent_regression(tmp_path: Path) -> None:
    ativas = tmp_path / "ativas.csv"
    ativas.write_text(
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;DATA_REGISTRO_ANS\n"
        '"000582";"PORTO SEGURO";"Porto";"Seguradora";"São Paulo";"SP";"2000-01-15"\n'
        '"005711";"BRADESCO SAUDE";"Bradesco";"Seguradora";"Rio de Janeiro";"RJ";"1999-12-01"\n',
        encoding="utf-8",
    )
    igr_csv = tmp_path / "igr.csv"
    igr_csv.write_text(
        "REGISTRO_OPERADORA;COBERTURA;IGR;RESOLUTIVIDADE_NIP_PCT;COMPETENCIA\n"
        '"000582";"Assistência médica";"42,10";"";"2026-10"\n'
        '"005711";"Assistência médica";"55,00";"95,00";"2026-11"\n',
        encoding="utf-8",
    )
    # Formato oficial PDA-048 (pda-048-taxa_de_resolutividade.csv)
    pda048 = tmp_path / "pda-048-taxa_de_resolutividade.csv"
    pda048.write_text(
        "CD_REGISTRO_ANS;NM_RAZAO_SOCIAL;TP_NATUREZA;VL_TR;"
        "NR_NUMERADOR;NR_DENOMINADOR;CD_COMPETENCIA;DT_ATUALIZACAO\n"
        '"000582";"PORTO SEGURO";"Não Assistencial";99,00;99;100;"2026-11";"2026-12-07"\n'
        '"000582";"PORTO SEGURO";"Assistencial";81,20;216;266;"2026-11";"2026-12-07"\n'
        # Regressão temporal: NIP mais antiga (2024-01) NÃO pode sobrescrever 2026-11 (95,00)!
        '"005711";"BRADESCO SAUDE";"Assistencial";12,34;1;8;"2024-01";"2026-12-07"\n'
        '"BAD";"INVALIDA";"Assistencial";50,00;1;2;"2026-11";"2026-12-07"\n',
        encoding="utf-8",
    )

    stats = OperadorasEtlStats()
    buckets, max_comp = parse_nip_tr_csv(pda048, stats=stats)
    assert max_comp == "2026-11"
    assert stats.rejected_nip_values == 1
    assert stats.rejected_igr_values == 0
    assert buckets["000582"].assistencial is not None
    assert buckets["000582"].assistencial.valor_pct == "81.20"

    manifest = build_operadoras_ans_artifacts(
        cadop_ativas_input=ativas,
        igr_input=igr_csv,
        nip_input=pda048,
        output_dir=tmp_path,
        snapshot_tag="test-pda048",
    )
    assert manifest["competencia_igr"] == "2026-11"
    assert manifest["competencia_nip"] == "2026-11"

    payload = json.loads(gzip.decompress((tmp_path / "ans" / manifest["filename"]).read_bytes()))
    rows_by_reg = {r[0]: r for r in payload["rows"]}
    # 000582 preserva IGR de 2026-10 e NIP Assistencial de 2026-11 (competências separadas!)
    assert rows_by_reg["000582"][9] == "42.10"
    assert rows_by_reg["000582"][10] == "2026-10"
    assert rows_by_reg["000582"][11] == "81.20"
    assert rows_by_reg["000582"][12] == "2026-11"
    # 005711 recusa regressão temporal de NIP 2024-01 sobre 2026-11!
    assert rows_by_reg["005711"][11] == "95.00"
    assert rows_by_reg["005711"][12] == "2026-11"


def test_idss_tie_breaking_consistent_wide_and_long(tmp_path: Path) -> None:
    idss_wide = tmp_path / "wide.csv"
    idss_wide.write_text(
        '"REGISTRO_OPERADORA";"IDSS_2025_2024"\n"000582";"0,8000"\n"000582";"0,5000"\n',
        encoding="utf-8",
    )
    idss_long = tmp_path / "long.csv"
    idss_long.write_text(
        "REGISTRO_OPERADORA;NOTA_IDSS;ANO_BASE_IDSS\n"
        '"000582";"0,8000";"2024"\n'
        '"000582";"0,5000";"2024"\n',
        encoding="utf-8",
    )
    wide_recs, _ = parse_idss_csv(idss_wide, stats=OperadorasEtlStats())
    long_recs, _ = parse_idss_csv(idss_long, stats=OperadorasEtlStats())
    assert wide_recs["000582"].nota == "0.8000"
    assert long_recs["000582"].nota == "0.8000"


def test_nip_only_csv_in_parse_igr_counts_rejected_nip_only(tmp_path: Path) -> None:
    nip_only = tmp_path / "nip_only.csv"
    nip_only.write_text(
        "REGISTRO_OPERADORA;RESOLUTIVIDADE_NIP_PCT;COMPETENCIA\n"
        '"INVALIDO";"90,00";"2026-11"\n'
        '"000582";"90,00";"BAD-COMP"\n'
        '"000582";"91,45";"2026-11"\n',
        encoding="utf-8",
    )
    stats = OperadorasEtlStats()
    _, _, nip_buckets, comp = parse_igr_csv(nip_only, stats=stats)
    assert comp == "2026-11"
    assert stats.rejected_igr_values == 0
    assert stats.rejected_nip_values == 2
    assert nip_buckets["000582"].geral is not None
    assert nip_buckets["000582"].geral.valor_pct == "91.45"


def test_streaming_cp1252_detection_past_64kb_no_replacement_char(tmp_path: Path) -> None:
    ativas = tmp_path / "cp1252_large.csv"
    lines = ["REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;DATA_REGISTRO_ANS"]
    # Primeiros ~80 KB exclusivamente ASCII.
    for i in range(1, 1000):
        lines.append(
            f'"{i:06d}";"OPERADORA ASCII {i:04d} LTDA";"Plano {i}";'
            '"Medicina de Grupo";"Sao Paulo";"SP";"2010-01-01"'
        )
    # Bytes cp1252 após 64 KB.
    lines.append(
        '"999999";"SAÚDE MÉDICA AÇÃO LTDA";"Saúde Médica";'
        '"Medicina de Grupo";"São Paulo";"SP";"2015-05-10"'
    )
    ativas.write_bytes(("\n".join(lines) + "\n").encode("cp1252"))

    manifest = build_operadoras_ans_artifacts(
        cadop_ativas_input=ativas,
        output_dir=tmp_path,
        snapshot_tag="test-cp1252",
    )
    payload = json.loads(gzip.decompress((tmp_path / "ans" / manifest["filename"]).read_bytes()))
    rows_by_reg = {r[0]: r for r in payload["rows"]}
    assert "\ufffd" not in rows_by_reg["999999"][1]
    assert rows_by_reg["999999"][1] == "SAÚDE MÉDICA AÇÃO LTDA"


def test_compact_gzip_budget_under_250kb_and_enforcement(tmp_path: Path) -> None:
    ativas = tmp_path / "ativas_big.csv"
    canceladas = tmp_path / "canc_big.csv"
    idss = tmp_path / "idss_big.csv"
    igr = tmp_path / "igr_big.csv"

    ufs = ["SP", "RJ", "MG", "RS", "PR", "BA", "PE", "CE", "DF", "GO"]
    mods = [
        "Medicina de Grupo",
        "Cooperativa Médica",
        "Odontologia de Grupo",
        "Autogestão",
        "Administradora de Benefícios",
    ]
    cidades = ["São Paulo", "Rio de Janeiro", "Belo Horizonte", "Porto Alegre", "Curitiba"]

    a_lines = [
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;DATA_REGISTRO_ANS"
    ]
    i_lines = ["REGISTRO_OPERADORA;IDSS_2025_2024"]
    g_lines = ["REGISTRO_OPERADORA;COBERTURA;IGR;RESOLUTIVIDADE_NIP_PCT;COMPETENCIA"]
    for n in range(1, 1201):
        reg = f"{n:06d}"
        a_lines.append(
            f'"{reg}";"OPERADORA EXEMPLO SAUDE {n} LTDA";"Plano Exemplo {n}";'
            f'"{mods[n % len(mods)]}";"{cidades[n % len(cidades)]}";"{ufs[n % len(ufs)]}";'
            f'"2015-05-{(n % 28) + 1:02d}"'
        )
        i_lines.append(f'"{reg}";"0,{4000 + (n % 5999):04d}"')
        g_lines.append(f'"{reg}";"Assistência médica";"{n % 120},{n % 99:02d}";"85,50";"2026-11"')

    c_lines = [
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;"
        "DATA_REGISTRO_ANS;DATA_DESCREDENCIAMENTO"
    ]
    for n in range(1201, 5601):
        reg = f"{n:06d}"
        c_lines.append(
            f'"{reg}";"OPERADORA CANCELADA {n} LTDA";"";"Medicina de Grupo";'
            f'"{cidades[n % len(cidades)]}";"{ufs[n % len(ufs)]}";"2001-01-10";"2018-06-20"'
        )

    ativas.write_text("\n".join(a_lines) + "\n", encoding="utf-8")
    canceladas.write_text("\n".join(c_lines) + "\n", encoding="utf-8")
    idss.write_text("\n".join(i_lines) + "\n", encoding="utf-8")
    igr.write_text("\n".join(g_lines) + "\n", encoding="utf-8")

    manifest = build_operadoras_ans_artifacts(
        cadop_ativas_input=ativas,
        cadop_canceladas_input=canceladas,
        idss_input=idss,
        igr_input=igr,
        output_dir=tmp_path,
        snapshot_tag="data-saude-big",
    )
    assert manifest["record_count"] == 5600
    assert manifest["byte_size"] < OPERADORAS_ANS_MAX_GZIP_BYTES

    with pytest.raises(ValueError, match="excedeu o orçamento compacto"):
        build_operadoras_ans_artifacts(
            cadop_ativas_input=ativas,
            cadop_canceladas_input=canceladas,
            idss_input=idss,
            igr_input=igr,
            output_dir=tmp_path,
            snapshot_tag="data-saude-big",
            max_gzip_bytes=1024,
        )


def test_download_and_build_https_allowlist_and_file_fixture(tmp_path: Path) -> None:
    ativas = tmp_path / "ativas.csv"
    _write_cadop_ativas(ativas)
    nip = tmp_path / "nip.csv"
    nip.write_text(
        "CD_REGISTRO_ANS;NM_RAZAO_SOCIAL;TP_NATUREZA;VL_TR;"
        "NR_NUMERADOR;NR_DENOMINADOR;CD_COMPETENCIA;DT_ATUALIZACAO\n"
        '"000582";"PORTO SEGURO";"Assistencial";90,50;181;200;"2026-11";"2026-12-07"\n',
        encoding="utf-8",
    )
    out = tmp_path / "out"

    with pytest.raises(ValueError, match="HTTPS"):
        download_and_build_operadoras_ans(
            output_dir=out,
            snapshot_tag="test",
            cadop_ativas_url="http://dadosabertos.ans.gov.br/insecure.csv",
            cadop_canceladas_url=None,
            idss_url=None,
            igr_url=None,
            nip_url=None,
        )

    manifest = download_and_build_operadoras_ans(
        output_dir=out,
        snapshot_tag="test-file",
        cadop_ativas_url=ativas.as_uri(),
        cadop_canceladas_url=None,
        idss_url=None,
        igr_url=None,
        nip_url=nip.as_uri(),
        allow_file=True,
    )
    assert manifest["record_count"] == 3
    assert manifest["competencia_nip"] == "2026-11"
