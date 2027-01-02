"""Testes do ETL CNES estendido (WBS 7.1): habilitações especializadas, encoding e overhead."""

from __future__ import annotations

import gzip
import json
import sqlite3
import zipfile
from pathlib import Path

import etl.cnes.parse as cnes_parse
import pytest
from etl.cnes.build import CATEGORY_CODES, HABILITACAO_FLAGS, SORTED_UFS, build_cnes_artifacts
from etl.cnes.parse import (
    FLAG_CNES_CACON_UNACON,
    FLAG_CNES_CER,
    FLAG_CNES_CRIE,
    FLAG_CNES_HEMOCENTRO,
    normalize_cnes_key,
    parse_cnes_habilitacoes_input,
    parse_cnes_input,
)
from etl.common import init_saude_sqlite_schema, sha256_file, write_gzip_json

_ESTAB_HEADER = (
    "CO_CNES;NO_FANTASIA;NO_RAZAO_SOCIAL;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;"
    "NO_MUNICIPIO;NO_BAIRRO;NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;"
    "ST_ATENDIMENTO_SUS;CO_MOTIVO_DESAB;NU_LATITUDE;NU_LONGITUDE\n"
)


def test_normalize_cnes_key_variants() -> None:
    assert normalize_cnes_key("0012345") == "0012345"
    assert normalize_cnes_key("12345") == "0012345"
    assert normalize_cnes_key("3550300012345", is_co_unidade=True) == "0012345"
    assert normalize_cnes_key("3550300012345", is_co_unidade=False) is None
    assert normalize_cnes_key("355030001234", is_co_unidade=True) is None
    assert normalize_cnes_key("ABC1234") is None
    assert normalize_cnes_key("12345678") is None
    assert normalize_cnes_key("") is None
    assert normalize_cnes_key("0") is None
    assert normalize_cnes_key("0000000") is None
    assert normalize_cnes_key("3550300000000", is_co_unidade=True) is None


def test_parse_habilitacoes_all_four_flags_and_scope_exclusions(tmp_path: Path) -> None:
    hab_csv = tmp_path / "rlEstabSipac.csv"
    hab_csv.write_text(
        "CO_UNIDADE;CO_CODIGO_GRUPO;COMPETENCIA_FINAL;CO_MOTIVO_DESAB;DT_DESABILITACAO;"
        "CO_SERVICO;CO_CLASSIFICACAO_SERVICO;DS_HABILITACAO\n"
        # CACON/UNACON (1706..1713) -> flag 1
        "3550300000001;1706;;;;;;\n"
        "3550300000002;1713;;;;;;\n"
        # Escopo separado (1714..1716) -> IGNORADO mesmo com texto CACON
        "3550300000003;1714;;;;;;CACON\n"
        "3550300000003;1715;;;;;;UNACON\n"
        "3550300000003;1716;;;;;;\n"
        # CER II..IV + Oficina Ortopédica (2208..2211) -> flag 2
        "3550300000004;2208;;;;;;\n"
        "3550300000005;2211;;;;;;\n"
        # Modalidade única (2201..2207) -> IGNORADO mesmo com texto CER II
        "3550300000006;2201;;;;;;CER II\n"
        "3550300000006;2207;;;;;;\n"
        # Hemoterapia via código injetado + descrição oficial canônica -> flag 4
        "3550300000007;1201;;;;;;\n"
        "3550300000008;;;;;126;001;\n"
        # CRIE via serviço/classificação injetado e texto canônico -> flag 8
        "3550300000009;;;;;167;002;\n"
        "3550300000010;;;;;;;CRIE - Imunobiológicos Especiais\n"
        # Unidade combinando 1 | 2 | 4 | 8 = 15 (com sentinela 000000/00/00/0000/00/futuro)
        "3550300000011;1712;000000;00;00/00/0000;;;\n"
        "3550300000011;2210;209912;0;0000-00-00;;;\n"
        "3550300000011;;2027-12;N/A;;;;HEMONUCLEO REGIONAL\n"
        "3550300000011;;;NA;;167;002;\n"
        # Linhas desabilitadas -> IGNORADAS
        "3550300000012;1706;202412;;;;;\n"
        "3550300000013;2208;;01;;;;\n"
        "3550300000014;1712;;;20250101;;;\n"
        # Chaves inválidas / toda zero -> IGNORADAS
        "INVALIDO;1706;;;;;;\n"
        "0;1706;;;;;;\n"
        "3550300000000;1706;;;;;;\n"
        "355030000001;1706;;;;;;\n"
        # Falsos positivos textuais (verbo/marca/negação/localização) -> IGNORADOS
        "3550300000020;;;;;;;CLINICA CRIE BEM\n"
        "3550300000021;;;;;;;CRIE SAUDE INTEGRAL\n"
        "3550300000022;;;;;;;CRIE SORRISOS ODONTOLOGIA\n"
        "3550300000023;;;;;;;PROJETO CRIE VIDA\n"
        "3550300000024;;;;;;;POSTO AO LADO DO HEMOCENTRO\n"
        "3550300000025;;;;;;;ESTACIONAMENTO DO HEMOCENTRO\n"
        "3550300000026;;;;;;;LABORATORIO DE HEMOTERAPIA PRIVADO\n"
        "3550300000027;;;;;;;NAO E CACON\n"
        "3550300000028;;;;;;;CLINICA PERTO DO CACON\n"
        # CER-II com hífen -> ACEITO
        "3550300000029;;;;;;;CER-II\n"
        # COMPETENCIA_FINAL igual à referência (202612) -> ATIVA
        "3550300000030;1706;202612;;;;;\n",
        encoding="utf-8",
    )

    hmap = parse_cnes_habilitacoes_input(
        hab_csv,
        habilitacao_code_map={**cnes_parse.HABILITACAO_CODE_TO_FLAG, "1201": FLAG_CNES_HEMOCENTRO},
        servico_class_map={
            ("126", "001"): FLAG_CNES_HEMOCENTRO,
            ("167", "002"): FLAG_CNES_CRIE,
        },
        reference_competencia="202612",
    )
    assert hmap == {
        "0000001": FLAG_CNES_CACON_UNACON,
        "0000002": FLAG_CNES_CACON_UNACON,
        "0000004": FLAG_CNES_CER,
        "0000005": FLAG_CNES_CER,
        "0000007": FLAG_CNES_HEMOCENTRO,
        "0000008": FLAG_CNES_HEMOCENTRO,
        "0000009": FLAG_CNES_CRIE,
        "0000010": FLAG_CNES_CRIE,
        "0000011": 15,
        "0000029": FLAG_CNES_CER,
        "0000030": FLAG_CNES_CACON_UNACON,
    }


def test_build_keeps_type_69_and_habilitated_type_36_drops_unhabilitated_36(tmp_path: Path) -> None:
    estab_csv = tmp_path / "tbEstabelecimento.csv"
    estab_csv.write_text(
        _ESTAB_HEADER
        # Tipo 69 (Hemocentro) sem entrada no arquivo de habilitações -> flag 4 automática
        + "0000100;HEMOCENTRO SP;ESTADO SP;69;SP;355030;SAO PAULO;CENTRO;RUA A;1;01001000;"
        "1130000001;S;0;-23,55123;-46,63456\n"
        # Tipo 36 habilitado (CER II) -> MANTIDO como clinica_especializada (código 11)
         + "0000200;CER II LAPA;PREF SP;36;SP;355030;SAO PAULO;LAPA;RUA B;2;05001000;"
        "1130000002;S;00;-23,52;-46,70\n"
        # Tipo 36 SEM habilitação -> DESCARTADO
         + "0000300;CLINICA GERAL;PREF SP;36;SP;355030;SAO PAULO;MOOCA;RUA C;3;03101000;"
        "1130000003;S;;-23,56;-46,60\n"
        # Tipo 22 (fora de target) habilitado CRIE -> MANTIDO como servico_habilitado (12)
         + "0000400;POSTO CRIE;PREF SP;22;SP;355030;SAO PAULO;PINHEIROS;RUA D;4;05401000;"
        "1130000004;S;;-23,57;-46,69\n"
        # Hospital 05 CACON + CRIE (mask = 9)
         + "0000500;HOSPITAL CACON;ESTADO SP;05;SP;355030;SAO PAULO;LIBERDADE;AV E;5;01501000;"
        "1130000005;S;;-23,56;-46,64\n",
        encoding="utf-8",
    )

    hab_zip = tmp_path / "habilitacoes.zip"
    hab_content = (
        "CO_UNIDADE;CO_CODIGO_GRUPO;DS_HABILITACAO\n"
        "3550300000200;2208;\n"
        "3550300000400;;CRIE\n"
        "3550300000500;1712;\n"
        "3550300000500;;CRIE\n"
    )
    with zipfile.ZipFile(hab_zip, "w") as zf:
        zf.writestr("rlEstabSipac202612.csv", hab_content.encode("utf-8"))

    out_dir = tmp_path / "out"
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    manifest = build_cnes_artifacts(
        cnes_input=estab_csv,
        habilitacoes_input=hab_zip,
        output_dir=out_dir,
        snapshot_tag="data-saude-wbs71",
        sqlite_conn=conn,
        reference_competencia="202612",
    )

    assert manifest["total_unidades"] == 4
    assert (
        manifest["habilitacoes_flags"]
        == HABILITACAO_FLAGS
        == {
            "1": "cacon_unacon",
            "2": "cer",
            "4": "hemocentro",
            "8": "crie",
        }
    )
    assert manifest["habilitacoes_counts"] == {
        "cacon_unacon": 1,
        "cer": 1,
        "hemocentro": 1,
        "crie": 2,
    }
    assert CATEGORY_CODES["hemocentro"] == 10
    assert CATEGORY_CODES["clinica_especializada"] == 11
    assert CATEGORY_CODES["servico_habilitado"] == 12

    sp_meta = manifest["ufs"]["SP"]
    sp_path = out_dir / "cnes" / sp_meta["filename"]
    assert sha256_file(sp_path) == sp_meta["sha256"]
    sp_shard = json.loads(gzip.decompress(sp_path.read_bytes()).decode("utf-8"))
    by_cnes = {r[0]: r for r in sp_shard["rows"]}
    assert set(by_cnes) == {"0000100", "0000200", "0000400", "0000500"}
    assert len(by_cnes["0000100"]) == 14
    assert by_cnes["0000100"][2] == 10
    assert by_cnes["0000100"][13] == 4
    assert by_cnes["0000200"][2] == 11
    assert by_cnes["0000200"][13] == 2
    assert by_cnes["0000400"][2] == CATEGORY_CODES["servico_habilitado"] == 12
    assert by_cnes["0000400"][13] == 8
    assert by_cnes["0000500"][13] == 9

    db_rows = dict(
        conn.execute("SELECT co_cnes, habilitacoes_mask FROM cnes_estabelecimentos").fetchall()
    )
    assert db_rows == {"0000100": 4, "0000200": 2, "0000400": 8, "0000500": 9}
    conn.close()


def test_parse_cnes_input_deduplicates_canonical_7_digits_and_co_unidade(tmp_path: Path) -> None:
    # "12345" e "0012345" devem deduplicar para um único registro "0012345"
    csv_dup = tmp_path / "dup.csv"
    csv_dup.write_text(
        _ESTAB_HEADER
        + "12345;HOSP A;PREF;05;SP;355030;SAO PAULO;SE;RUA A;1;01001000;11;S;;-23,55;-46,63\n"
        + "0012345;HOSP A ZERO;PREF;05;SP;355030;SAO PAULO;SE;RUA A;1;01001000;"
        "11;S;;-23,55;-46,63\n"
        + "0;ZERO INVALIDO;PREF;05;SP;355030;SAO PAULO;SE;RUA A;1;01001000;11;S;;-23,55;-46,63\n",
        encoding="utf-8",
    )
    rows = list(parse_cnes_input(csv_dup, habilitacoes_map={"0012345": 1}))
    assert [(r.co_cnes, r.nome_fantasia, r.habilitacoes_mask) for r in rows] == [
        ("0012345", "HOSP A", 1)
    ]

    # Apenas CO_UNIDADE (13 dígitos) deve armazenar 7 dígitos em CnesRow.co_cnes
    csv_unid = tmp_path / "unidade_only.csv"
    csv_unid.write_text(
        "CO_UNIDADE;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO\n"
        "3550300012345;HOSP UNID;05;SP;355030;SAO PAULO\n",
        encoding="utf-8",
    )
    rows_u = list(parse_cnes_input(csv_unid))
    assert [(r.co_cnes, r.nome_fantasia) for r in rows_u] == [("0012345", "HOSP UNID")]


def test_strict_cp1252_and_latin1_encoding_past_64kb(tmp_path: Path) -> None:
    # Garante byte cp1252 (0xe7 = 'ç', 0xe3 = 'ã') após 64 KB sem corrupção para '\ufffd'.
    padding = "A" * 70_000
    estab_csv = tmp_path / "cnes_cp1252.csv"
    content = (
        _ESTAB_HEADER + f"1000001;UBS {padding};PREF SP;02;SP;355030;SAO PAULO;SE;RUA A;1;01001000;"
        "1100000000;S;;-23,55;-46,63\n"
        + "1000002;CENTRO DE ATENÇÃO E REABILITAÇÃO;PREF SP;69;SP;355030;SÃO PAULO;"
        "CONCEIÇÃO;AV BRIGADEIRO;2;01001000;1100000001;S;;-23,56;-46,64\n"
    )
    estab_csv.write_bytes(content.encode("cp1252"))
    rows = list(parse_cnes_input(estab_csv))
    assert len(rows) == 2
    assert "ATENÇÃO" in rows[1].nome_fantasia
    assert "REABILITAÇÃO" in rows[1].nome_fantasia
    assert "\ufffd" not in rows[1].nome_fantasia

    hab_csv = tmp_path / "hab_cp1252.csv"
    hab_content = (
        "CO_CNES;CO_CODIGO_GRUPO;DS_HABILITACAO\n"
        + f"9000001;9999;{padding}\n"
        + "1000002;;REABILITAÇÃO - CER-II\n"
    )
    hab_csv.write_bytes(hab_content.encode("cp1252"))
    hmap = parse_cnes_habilitacoes_input(hab_csv)
    assert hmap == {"1000002": FLAG_CNES_CER}

    # Byte 0x81 após 64 KB não é válido em UTF-8 nem cp1252 -> deve selecionar latin-1
    latin_csv = tmp_path / "hab_latin1.csv"
    latin_csv.write_bytes(
        b"CO_CNES;CO_CODIGO_GRUPO;DS_HABILITACAO\n"
        + f"9000001;9999;{padding}\n".encode("ascii")
        + b"1000003;1706;\x81\n"
    )
    hmap_latin = parse_cnes_habilitacoes_input(latin_csv)
    assert hmap_latin == {"1000003": FLAG_CNES_CACON_UNACON}


def test_zip_bounded_stream_rejects_oversized_habilitacoes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hab_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(hab_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("rlEstabSipac.csv", "CO_CNES;CO_CODIGO_GRUPO\n" + ("1000001;1706\n" * 500))

    monkeypatch.setattr(cnes_parse, "MAX_ZIP_UNCOMPRESSED_BYTES", 128)
    with pytest.raises(ValueError, match=r"excede|excedeu"):
        parse_cnes_habilitacoes_input(hab_zip)


def test_27_shard_gzip_size_overhead_is_minimal(tmp_path: Path) -> None:
    # Compara 27 shards de 13 elementos vs 14 elementos com 500 unidades/UF (13.500 total).
    legacy_total = 0
    ext_total = 0
    for uf_idx, uf in enumerate(SORTED_UFS):
        rows_13 = [
            [
                f"{uf_idx + 1:02d}{i:05d}",
                f"UNIDADE {uf} {i}",
                10 if i % 20 == 0 else (7 if i % 10 == 0 else 1),
                "69" if i % 20 == 0 else ("05" if i % 10 == 0 else "02"),
                0,
                f"{uf_idx + 11:02d}0001",
                0,
                0,
                f"RUA {i}, 10",
                "01001000",
                "1133334444",
                round(-23.5 + (i * 0.001), 2),
                round(-46.6 + (i * 0.001), 2),
            ]
            for i in range(500)
        ]
        rows_14 = [[*r, 4 if r[3] == "69" else (1 if r[3] == "05" else 0)] for r in rows_13]
        base_payload = {
            "schema_version": 2,
            "snapshot_tag": "bench",
            "uf": uf,
            "municipios": [f"MUN {uf}"],
            "bairros": ["CENTRO"],
            "tipos": ["UBS"],
        }
        _, sz_13 = write_gzip_json(
            tmp_path / "l13" / f"cnes-{uf}.json.gz", {**base_payload, "rows": rows_13}
        )
        _, sz_14 = write_gzip_json(
            tmp_path / "l14" / f"cnes-{uf}.json.gz", {**base_payload, "rows": rows_14}
        )
        legacy_total += sz_13
        ext_total += sz_14

    overhead_ratio = (ext_total - legacy_total) / legacy_total
    # O 14º elemento inteiro 0..15 deve acrescentar sobrecarga mínima (< 5% gzip).
    assert overhead_ratio < 0.05


def test_default_official_servico_class_codes_and_scope_exclusions(tmp_path: Path) -> None:
    assert frozenset({("128", "001")}) == cnes_parse.HEMOCENTRO_SERVICO_CLASS_CODES
    assert frozenset({("174", "002")}) == cnes_parse.CRIE_SERVICO_CLASS_CODES

    hab_csv = tmp_path / "rlEstabServClass.csv"
    hab_csv.write_text(
        "CO_CNES;CO_SERVICO;CO_CLASSIFICACAO_SERVICO;DS_SERVICO;DS_CLASSIFICACAO_SERVICO;"
        "NO_FANTASIA\n"
        # Positivos oficiais (padded e unpadded) usando mapa DEFAULT
        "1000001;128;001;SERVICO DE HEMOTERAPIA;OBTENCAO DE SANGUE;\n"
        "1000002;128;1;;;\n"
        "1000003;174;002;IMUNIZACAO;GRUPOS ESPECIAIS;\n"
        "1000004;174;2;;;\n"
        # Unidade combinando 128/001 + 174/002 -> flag 4 | 8 = 12
        "1000005;128;001;;;\n"
        "1000005;174;002;;;\n"
        # Exclusões explícitas: NÃO devem ativar flag mesmo com texto canônico em DS_*
        "2000001;128;002;SERVICO DE HEMOTERAPIA;DIAGNOSTICO EM HEMOTERAPIA;\n"
        "2000002;128;003;SERVICO DE HEMOTERAPIA;PROCEDIMENTOS ESPECIAIS;\n"
        "2000003;128;004;SERVICO DE HEMOTERAPIA;MEDICINA TRANSFUSIONAL HOSPITALAR;\n"
        "2000004;174;001;IMUNIZACAO;INDIVIDUOS EM GERAL;\n"
        "2000005;174;001;IMUNIZACAO;CRIE - IMUNOBIOLOGICOS ESPECIAIS;\n"
        # NO_FANTASIA nunca deve disparar fallback textual
        "3000001;;;;;HEMOCENTRO CRIE UNACON CER II\n",
        encoding="utf-8",
    )

    hmap = parse_cnes_habilitacoes_input(hab_csv, reference_competencia="202612")
    assert hmap == {
        "1000001": FLAG_CNES_HEMOCENTRO,
        "1000002": FLAG_CNES_HEMOCENTRO,
        "1000003": FLAG_CNES_CRIE,
        "1000004": FLAG_CNES_CRIE,
        "1000005": FLAG_CNES_HEMOCENTRO | FLAG_CNES_CRIE,
    }

    # parse_cnes_input também não deve inferir habilitações a partir de NO_FANTASIA
    estab_csv = tmp_path / "estab_fantasia.csv"
    estab_csv.write_text(
        _ESTAB_HEADER + "3000001;UBS HEMOCENTRO CRIE CACON CER II;PREF;02;SP;355030;SAO PAULO;SE;"
        "RUA X;1;01001000;1100000000;S;;-23,55;-46,63\n",
        encoding="utf-8",
    )
    rows = list(parse_cnes_input(estab_csv, habilitacoes_map=hmap))
    assert len(rows) == 1
    assert rows[0].habilitacoes_mask == 0


# --- WBS 10.3: auto-descoberta FTP, ZIP multi-membro e guardas de qualidade ---


def _build_base_cnes_zip(path: Path) -> Path:
    """Fixture reduzida no formato de ``BASE_DE_DADOS_CNES_AAAAMM.ZIP``."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "rlEstabSipac202611.csv",
            (
                "CO_UNIDADE;CO_CODIGO_GRUPO;CMPT_INICIO;CMPT_FIM\r\n"
                "3550301000001;1706;202001;\r\n"
                "3550301000002;2209;202101;202712\r\n"
                # Desabilitada por CMPT_FIM vencida (anterior à competência 202611)
                "3550301000003;1712;201901;202610\r\n"
                # Fora de escopo (1714 = Hospital Geral com Cirurgia Oncológica)
                "3550301000004;1714;202001;\r\n"
            ).encode("latin-1"),
        )
        zf.writestr(
            "rlEstabServClass202611.csv",
            (
                "CO_UNIDADE;CO_SERVICO;CO_CLASSIFICACAO;CO_MOTIVO_DESAB\r\n"
                "3304551000005;174;002;\r\n"
                "3106201000006;128;001;\r\n"
                # Exclusões explícitas
                "3304551000007;174;001;\r\n"
                "3106201000008;128;004;\r\n"
            ).encode("latin-1"),
        )
        # Tabelas de dicionário e estabelecimentos devem ser ignoradas
        zf.writestr(
            "tbHabilitacao202611.csv",
            "CO_UNIDADE;CO_CODIGO_GRUPO\r\n9999999999999;1706\r\n".encode("latin-1"),
        )
        zf.writestr(
            "tbEstabelecimento202611.csv",
            "CO_UNIDADE;CO_CODIGO_GRUPO\r\n8888888888888;2208\r\n".encode("latin-1"),
        )
    return path


def test_parse_multi_member_base_cnes_zip_and_cmpt_fim(tmp_path: Path) -> None:
    zip_path = _build_base_cnes_zip(tmp_path / "BASE_DE_DADOS_CNES_202611.ZIP")
    hmap = parse_cnes_habilitacoes_input(zip_path, reference_competencia="202611")
    assert hmap == {
        "1000001": FLAG_CNES_CACON_UNACON,
        "1000002": FLAG_CNES_CER,
        "1000005": FLAG_CNES_CRIE,
        "1000006": FLAG_CNES_HEMOCENTRO,
    }


def test_has_habilitacoes_emitted_in_all_27_shards_and_manifest(tmp_path: Path) -> None:
    estab_csv = tmp_path / "estab.csv"
    estab_csv.write_text(
        _ESTAB_HEADER
        + "1000001;HOSP ONCO;PREF;05;SP;355030;SAO PAULO;SE;RUA A;1;01001000;"
        + "1100000000;S;;-23,55;-46,63\n"
        + "1000002;CER ESTADUAL;PREF;04;SP;355030;SAO PAULO;SE;RUA B;2;01001000;"
        + "1100000000;S;;-23,56;-46,64\n"
        + "1000005;HOSP CRIE;PREF;05;RJ;330455;RIO;CENTRO;RUA C;3;20000000;"
        + "2100000000;S;;-22,90;-43,17\n",
        encoding="utf-8",
    )
    hab_zip = _build_base_cnes_zip(tmp_path / "BASE_DE_DADOS_CNES_202611.ZIP")

    out_with = tmp_path / "with_hab"
    manifest_with = build_cnes_artifacts(
        cnes_input=estab_csv,
        output_dir=out_with,
        snapshot_tag="t-with",
        habilitacoes_input=hab_zip,
        reference_competencia="202611",
        min_cacon_unacon=1,
        min_cer=1,
        min_crie=1,
        require_non_empty_habilitacoes=True,
    )
    assert manifest_with["has_habilitacoes"] is True
    assert manifest_with["habilitacoes_counts"] == {
        "cacon_unacon": 1,
        "cer": 1,
        "hemocentro": 0,
        "crie": 1,
    }
    shards_with = list((out_with / "cnes").glob("cnes-*.json.gz"))
    assert len(shards_with) == 27
    for sp in shards_with:
        shard = json.loads(gzip.decompress(sp.read_bytes()))
        assert shard["has_habilitacoes"] is True

    out_without = tmp_path / "without_hab"
    manifest_without = build_cnes_artifacts(
        cnes_input=estab_csv,
        output_dir=out_without,
        snapshot_tag="t-without",
    )
    assert manifest_without["has_habilitacoes"] is False
    shards_without = list((out_without / "cnes").glob("cnes-*.json.gz"))
    assert len(shards_without) == 27
    for sp in shards_without:
        shard = json.loads(gzip.decompress(sp.read_bytes()))
        assert shard["has_habilitacoes"] is False


def test_habilitacoes_quality_guards_fail_loudly(tmp_path: Path) -> None:
    from etl.cnes.build import check_habilitacoes_quality

    # Desabilitada: não valida
    check_habilitacoes_quality(
        {"cacon_unacon": 0, "cer": 0, "crie": 0},
        has_habilitacoes_layer=False,
        min_cacon_unacon=200,
        min_cer=200,
        require_non_empty=True,
    )
    # Camada presente mas vazia
    with pytest.raises(ValueError, match="sem nenhum registro"):
        check_habilitacoes_quality(
            {"cacon_unacon": 0, "cer": 0, "crie": 0, "hemocentro": 634},
            has_habilitacoes_layer=True,
            require_non_empty=True,
        )
    # Abaixo do mínimo
    with pytest.raises(ValueError, match=r"cacon_unacon=5 < mínimo 200.*cer=10 < mínimo 200"):
        check_habilitacoes_quality(
            {"cacon_unacon": 5, "cer": 10, "crie": 1},
            has_habilitacoes_layer=True,
            min_cacon_unacon=200,
            min_cer=200,
        )

    estab_csv = tmp_path / "estab.csv"
    estab_csv.write_text(
        _ESTAB_HEADER
        + "1000001;UBS TESTE;PREF;02;SP;355030;SAO PAULO;SE;RUA A;1;01001000;"
        + "1100000000;S;;-23,55;-46,63\n",
        encoding="utf-8",
    )
    empty_hab = tmp_path / "rlEstabSipac.csv"
    empty_hab.write_text("CO_CNES;CO_CODIGO_GRUPO\n9999999;1706\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Guarda de qualidade de habilitações CNES falhou"):
        build_cnes_artifacts(
            cnes_input=estab_csv,
            output_dir=tmp_path / "bad_out",
            snapshot_tag="t-bad",
            habilitacoes_input=empty_hab,
            require_non_empty_habilitacoes=True,
        )


def test_candidate_competencias_and_safe_ftp_url_validation() -> None:
    from datetime import date

    from etl.cnes.habilitacoes import candidate_competencias, validate_safe_cnes_ftp_url
    from etl.common import LiveSourceError

    assert candidate_competencias(date(2027, 1, 5)) == ("202701", "202612", "202611")
    assert candidate_competencias(date(2026, 12, 15)) == ("202612", "202611", "202610")

    ok = validate_safe_cnes_ftp_url("ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP")
    assert ok == ("ftp.datasus.gov.br", "/cnes", "BASE_DE_DADOS_CNES_202611.ZIP", "202611")

    for bad in (
        "https://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP",
        "ftp://evil.example/cnes/BASE_DE_DADOS_CNES_202611.ZIP",
        "ftp://user:pass@ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP",
        "ftp://ftp.datasus.gov.br/cnes/../other/BASE_DE_DADOS_CNES_202611.ZIP",
        "ftp://ftp.datasus.gov.br/cnes/OUTRO_ARQUIVO.ZIP",
        "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP?x=1",
    ):
        with pytest.raises(LiveSourceError):
            validate_safe_cnes_ftp_url(bad)


def test_discover_and_fetch_cnes_habilitacoes_ftp_mocked(tmp_path: Path) -> None:
    import hashlib
    from datetime import date
    from typing import Any

    from etl.cnes.habilitacoes import (
        discover_cnes_habilitacoes_ftp_url,
        fetch_cnes_habilitacoes_live,
    )
    from etl.common import LiveSourceError

    payload = b"ZIPPAYLOAD"
    expected_sha = hashlib.sha256(payload).hexdigest()

    class _FakeFtp:
        def __init__(self, entries: list[str], *, fail_connect: bool = False) -> None:
            self._entries = entries
            self._fail_connect = fail_connect

        def connect(self, host: str, port: int, timeout: float = 30.0) -> None:
            if self._fail_connect:
                raise OSError("network down")

        def login(self, user: str, passwd: str) -> None:
            return None

        def set_pasv(self, val: bool) -> None:
            return None

        def cwd(self, dirname: str) -> None:
            return None

        def nlst(self, dirname: str) -> list[str]:
            return list(self._entries)

        def size(self, filename: str) -> int:
            return len(payload)

        def retrbinary(self, cmd: str, cb: Any, blocksize: int = 8192) -> None:
            cb(payload)

        def quit(self) -> None:
            return None

        def close(self) -> None:
            return None

    # M (202701) e M-1 (202612) ausentes -> cai para M-2 (202611)
    url, comp = discover_cnes_habilitacoes_ftp_url(
        reference_date=date(2027, 1, 5),
        sleep_fn=lambda _s: None,
        ftp_factory=lambda: _FakeFtp(  # type: ignore[arg-type,return-value]
            [
                "OUTRO.ZIP",
                "BASE_DE_DADOS_CNES_202610.ZIP",
                "BASE_DE_DADOS_CNES_202611.ZIP",
            ]
        ),
    )
    assert url == "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP"
    assert comp == "202611"

    # fetch completo com M-1 disponível
    dest = tmp_path / "base.zip"
    fetched_url, fetched_sha, fetched_comp = fetch_cnes_habilitacoes_live(
        dest_path=dest,
        reference_date=date(2027, 1, 5),
        sleep_fn=lambda _s: None,
        ftp_factory=lambda: _FakeFtp(  # type: ignore[arg-type,return-value]
            ["/cnes/BASE_DE_DADOS_CNES_202612.ZIP", "/cnes/BASE_DE_DADOS_CNES_202611.ZIP"]
        ),
    )
    assert fetched_url == "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202612.ZIP"
    assert fetched_sha == expected_sha
    assert fetched_comp == "202612"
    assert dest.read_bytes() == payload

    # Nenhuma competência M/M-1/M-2 encontrada -> LiveSourceError
    with pytest.raises(LiveSourceError, match=r"Nenhum BASE_DE_DADOS_CNES_AAAAMM\.ZIP"):
        discover_cnes_habilitacoes_ftp_url(
            reference_date=date(2027, 1, 5),
            sleep_fn=lambda _s: None,
            ftp_factory=lambda: _FakeFtp(["BASE_DE_DADOS_CNES_202501.ZIP"]),  # type: ignore[arg-type,return-value]
        )

    # Erro de rede -> retries + LiveSourceError
    with pytest.raises(LiveSourceError, match="Falha ao listar FTP oficial DATASUS"):
        discover_cnes_habilitacoes_ftp_url(
            reference_date=date(2027, 1, 5),
            max_attempts=2,
            sleep_fn=lambda _s: None,
            ftp_factory=lambda: _FakeFtp([], fail_connect=True),  # type: ignore[arg-type,return-value]
        )


def test_build_all_auto_discover_cnes_habilitacoes_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    from etl import build_all
    from etl.common import LiveSourceError

    anvisa_csv = tmp_path / "anvisa.csv"
    anvisa_csv.write_text(
        "NUMERO_REGISTRO_PRODUTO;NOME_PRODUTO;PRINCIPIO_ATIVO;CLASSE_TERAPEUTICA;"
        "EMPRESA_DETENTORA_REGISTRO;SITUACAO_REGISTRO;CATEGORIA_REGULATORIA\n"
        "123456789;DIPIRONA TESTE;DIPIRONA;ANALGESICO;LAB X;ATIVO;GENERICO\n",
        encoding="utf-8",
    )
    cmed_csv = tmp_path / "cmed.csv"
    cmed_csv.write_text(
        "SUBSTÂNCIA;LABORATÓRIO;PRODUTO;APRESENTAÇÃO;REGISTRO;EAN 1;TARJA;"
        "PF 18%;PMC 18%;TIPO DE PRODUTO (STATUS DO PRODUTO)\n"
        "DIPIRONA;LAB X;DIPIRONA TESTE;500MG;123456789;7891234567890;"
        "SEM TARJA;10,00;12,00;GENERICO\n",
        encoding="utf-8",
    )
    estab_csv = tmp_path / "estab.csv"
    estab_csv.write_text(
        _ESTAB_HEADER
        + "1000001;HOSP ONCO;PREF;05;SP;355030;SAO PAULO;SE;RUA A;1;01001000;"
        + "1100000000;S;;-23,55;-46,63\n"
        + "1000002;CER ESTADUAL;PREF;04;SP;355030;SAO PAULO;SE;RUA B;2;01001000;"
        + "1100000000;S;;-23,56;-46,64\n",
        encoding="utf-8",
    )
    hab_zip = _build_base_cnes_zip(tmp_path / "BASE_DE_DADOS_CNES_202611.ZIP")

    def _fake_fetch_ok(*, dest_path: Path, **_kw: object) -> tuple[str, str, str]:
        shutil.copyfile(hab_zip, dest_path)
        return ("ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202611.ZIP", "a" * 64, "202611")

    monkeypatch.setattr(build_all, "fetch_cnes_habilitacoes_live", _fake_fetch_ok)
    manifest_ok = build_all.build_all_snapshots(
        output_dir=tmp_path / "out_ok",
        snapshot_tag="test-ok",
        anvisa_csv=anvisa_csv,
        cmed_file=cmed_csv,
        cnes_input=estab_csv,
        auto_discover_cnes_habilitacoes=True,
        min_cnes_cacon_unacon=1,
        min_cnes_cer=1,
    )
    assert manifest_ok["has_cnes_habilitacoes"] is True
    assert manifest_ok["source_status"]["cnes_habilitacoes"] == "ok_auto_discovered"
    cnes_m = json.loads((tmp_path / "out_ok" / "cnes" / "cnes-manifest.json").read_text("utf-8"))
    assert cnes_m["has_habilitacoes"] is True
    assert cnes_m["habilitacoes_counts"]["cacon_unacon"] == 1
    assert cnes_m["habilitacoes_counts"]["cer"] == 1

    def _fake_fetch_fail(*, dest_path: Path, **_kw: object) -> tuple[str, str, str]:
        raise LiveSourceError("FTP timeout")

    monkeypatch.setattr(build_all, "fetch_cnes_habilitacoes_live", _fake_fetch_fail)
    manifest_skip = build_all.build_all_snapshots(
        output_dir=tmp_path / "out_skip",
        snapshot_tag="test-skip",
        anvisa_csv=anvisa_csv,
        cmed_file=cmed_csv,
        cnes_input=estab_csv,
        auto_discover_cnes_habilitacoes=True,
        min_cnes_cacon_unacon=200,
        min_cnes_cer=200,
    )
    assert manifest_skip["has_cnes_habilitacoes"] is False
    assert manifest_skip["source_status"]["cnes_habilitacoes"].startswith("skipped:")


# --- Fix #145: schema real rlEstabSipac / rlEstabServClass (run 53255358717) ---


def test_parse_competencia_yyyymm_formats_and_bounds() -> None:
    from etl.cnes.parse import _parse_competencia_yyyymm

    assert _parse_competencia_yyyymm("202612") == "202612"
    assert _parse_competencia_yyyymm("122026") == "202612"
    assert _parse_competencia_yyyymm("062025") == "202506"
    assert _parse_competencia_yyyymm("2026-12") == "202612"
    assert _parse_competencia_yyyymm("12/2026") == "202612"
    assert _parse_competencia_yyyymm("01/1900") == "190001"
    assert _parse_competencia_yyyymm("12/2199") == "219912"

    for invalid in (
        "",
        "abc",
        "132026",
        "202613",
        "202600",
        "002026",
        "189912",
        "220001",
        "999999",
    ):
        assert _parse_competencia_yyyymm(invalid) is None, invalid


def test_real_rlestabsipac_and_servclass_schema(tmp_path: Path) -> None:
    zip_path = tmp_path / "BASE_DE_DADOS_CNES_202612.ZIP"
    sipac_header = (
        '"CO_UNIDADE";"COD_SUB_GRUPO_HABILITACAO";"CMTP_INICIO";"CMTP_FIM";'
        '"NU_LEITOS";"NO_PORTARIA";"TO_CHAR(DT_ATUALIZACAO,\'DD/MM/YYYY\')";'
        '"CO_USUARIO";"TP_HABILITACAO"\r\n'
    )
    sipac_rows = (
        # CMTP_FIM sentinela 999999 -> ativa
        '"3550301000001";"1706";"202001";"999999";"10";"PORT 1";"01/12/2026";"USR";"H"\r\n'
        # CMTP_FIM MMYYYY futuro (122027) -> ativa
        '"3550301000002";"2208";"202101";"122027";"0";"PORT 2";"01/12/2026";"USR";"H"\r\n'
        # CMTP_FIM MMYYYY igual a ref_comp (122026 == 202612) -> ativa (fronteira inclusiva)
        '"3550301000003";"1712";"202101";"122026";"20";"PORT 3";"01/12/2026";"USR";"H"\r\n'
        # CMTP_FIM sentinela 99/9999 e 9999-99 -> ativas
        '"3550301000004";"2210";"202101";"99/9999";"0";"PORT 4";"01/12/2026";"USR";"H"\r\n'
        '"3550301000005";"1707";"202101";"9999-99";"0";"PORT 5";"01/12/2026";"USR";"H"\r\n'
        # CMTP_FIM MMYYYY vencido (062025) -> descartada
        '"3550301000006";"1706";"201901";"062025";"0";"PORT 6";"01/12/2026";"USR";"H"\r\n'
        # CMTP_FIM inválido ("132026", "abc") -> descartadas
        '"3550301000007";"2209";"202001";"132026";"0";"PORT 7";"01/12/2026";"USR";"H"\r\n'
        '"3550301000008";"2209";"202001";"abc";"0";"PORT 8";"01/12/2026";"USR";"H"\r\n'
    )
    serv_csv = (
        '"CO_UNIDADE";"CO_SERVICO";"CO_CLASSIFICACAO";"ST_ATIVO_SN"\r\n'
        '"3304552000001";"174";"002";""\r\n'
        '"3304552000002";"174";"002";"S"\r\n'
        '"3304552000003";"174";"002";"N"\r\n'
        '"3304552000006";"174";"002";"0"\r\n'
        '"3304552000007";"174";"002";"NÃO"\r\n'
        '"3304552000008";"174";"002";"FALSE"\r\n'
        '"3106202000004";"128";"001";"S"\r\n'
        '"3106202000005";"128";"001";"N"\r\n'
    )
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("rlEstabSipac202612.csv", (sipac_header + sipac_rows).encode("latin-1"))
        zf.writestr("rlEstabServClass202612.csv", serv_csv.encode("latin-1"))

    hmap = parse_cnes_habilitacoes_input(zip_path, reference_competencia="202612")
    assert hmap == {
        "1000001": FLAG_CNES_CACON_UNACON,
        "1000002": FLAG_CNES_CER,
        "1000003": FLAG_CNES_CACON_UNACON,
        "1000004": FLAG_CNES_CER,
        "1000005": FLAG_CNES_CACON_UNACON,
        "2000001": FLAG_CNES_CRIE,
        "2000002": FLAG_CNES_CRIE,
        "2000004": FLAG_CNES_HEMOCENTRO,
    }


def test_sentinel_999999_never_active_in_desab_or_dt_desab(tmp_path: Path) -> None:
    hab_csv = tmp_path / "rlEstabSipac.csv"
    hab_csv.write_text(
        "CO_CNES;COD_SUB_GRUPO_HABILITACAO;CO_MOTIVO_DESAB;DT_DESABILITACAO\n"
        "1000001;1706;999999;\n"
        "1000002;2208;;999999\n"
        "1000003;1706;;\n",
        encoding="utf-8",
    )
    assert parse_cnes_habilitacoes_input(hab_csv, reference_competencia="202612") == {
        "1000003": FLAG_CNES_CACON_UNACON
    }


def test_check_habilitacoes_quality_reports_all_four_counts() -> None:
    from etl.cnes.build import check_habilitacoes_quality

    with pytest.raises(
        ValueError,
        match=r"contagens=\(cacon_unacon=1, cer=2, hemocentro=634, crie=3\)",
    ):
        check_habilitacoes_quality(
            {"cacon_unacon": 1, "cer": 2, "hemocentro": 634, "crie": 3},
            has_habilitacoes_layer=True,
            min_cacon_unacon=200,
            min_cer=200,
        )


def test_ftp_hardening_month_chars_subdir_and_cleanup(tmp_path: Path) -> None:
    from datetime import date
    from typing import Any

    from etl.cnes.habilitacoes import (
        CNES_HAB_ARCHIVE_RE,
        _has_unsafe_ftp_char,
        discover_cnes_habilitacoes_ftp_url,
        download_cnes_habilitacoes_ftp,
    )
    from etl.common import LiveSourceError

    for invalid_name in (
        "BASE_DE_DADOS_CNES_202600.ZIP",
        "BASE_DE_DADOS_CNES_202613.ZIP",
        "BASE_DE_DADOS_CNES_202699.ZIP",
        "BASE_DE_DADOS_CNES_\u0662\u0660\u0662\u0666\u0661\u0662.ZIP",
        "BASE_DE_DADOS_CNES_202612.ZIP\n",
    ):
        assert CNES_HAB_ARCHIVE_RE.fullmatch(invalid_name) is None, invalid_name
    assert CNES_HAB_ARCHIVE_RE.fullmatch("BASE_DE_DADOS_CNES_202612.ZIP") is not None

    for unsafe in ("a\x7fb", "a\x85b", "a\x9fb", "a\u202eb", "a\u200bb", "a\ufeffb"):
        assert _has_unsafe_ftp_char(unsafe), repr(unsafe)

    class _ListingFtp:
        def connect(self, host: str, port: int, timeout: float = 30.0) -> str:
            return "220 ok"

        def login(self, user: str, passwd: str) -> str:
            return "230 ok"

        def set_pasv(self, val: bool) -> None:
            return None

        def nlst(self, path: str) -> list[str]:
            return ["sub/BASE_DE_DADOS_CNES_202612.ZIP", "/other/BASE_DE_DADOS_CNES_202612.ZIP"]

        def quit(self) -> str:
            return "221 bye"

    with pytest.raises(LiveSourceError, match=r"Nenhum BASE_DE_DADOS_CNES_AAAAMM\.ZIP"):
        discover_cnes_habilitacoes_ftp_url(
            reference_date=date(2026, 12, 15),
            ftp_factory=_ListingFtp,  # type: ignore[arg-type]
            max_attempts=1,
        )

    class _PayloadFtp:
        def __init__(self, payload: bytes) -> None:
            self._payload = payload

        def connect(self, host: str, port: int, timeout: float = 30.0) -> str:
            return "220 ok"

        def login(self, user: str, passwd: str) -> str:
            return "230 ok"

        def set_pasv(self, val: bool) -> None:
            return None

        def cwd(self, path: str) -> str:
            return "250 ok"

        def size(self, filename: str) -> int | None:
            return None

        def retrbinary(self, cmd: str, cb: Any, blocksize: int = 8192) -> str:
            if self._payload:
                cb(self._payload)
            return "226 ok"

        def quit(self) -> str:
            return "221 bye"

    url = "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202612.ZIP"
    dest_empty = tmp_path / "empty.zip"
    with pytest.raises(LiveSourceError, match="arquivo vazio"):
        download_cnes_habilitacoes_ftp(
            url,
            dest_empty,
            max_attempts=1,
            ftp_factory=lambda: _PayloadFtp(b""),  # type: ignore[arg-type,return-value]
        )
    assert not dest_empty.exists()
    assert not list(tmp_path.glob(".*.part"))

    dest_big = tmp_path / "big.zip"
    with pytest.raises(LiveSourceError, match="excedeu o limite"):
        download_cnes_habilitacoes_ftp(
            url,
            dest_big,
            max_bytes=8,
            max_attempts=1,
            ftp_factory=lambda: _PayloadFtp(b"0123456789"),  # type: ignore[arg-type,return-value]
        )
    assert not dest_big.exists()
    assert not list(tmp_path.glob(".*.part"))


def test_rejects_tb_fallback_filters_non_sus_servclass_and_excludes_type_84(
    tmp_path: Path,
) -> None:
    tb_only_zip = tmp_path / "tb_only.zip"
    with zipfile.ZipFile(tb_only_zip, "w") as zf:
        zf.writestr("tbDadosProfissionalSus202612.csv", "CO_CNES;NO_PROF\n1000001;FULANO\n")
    with pytest.raises(ValueError, match="Zero-PII"):
        parse_cnes_habilitacoes_input(tb_only_zip, reference_competencia="202612")

    serv_csv = tmp_path / "rlEstabServClass202612.csv"
    serv_csv.write_text(
        "CO_CNES;CO_SERVICO;CO_CLASSIFICACAO;CO_AMBULATORIAL_SUS;CO_HOSPITALAR_SUS;CMTP_FIM\n"
        "1000001;174;002;0;0;999999\n"
        "1000002;174;002;N;N;00/0000\n"
        "1000003;174;002;1;0;0000-00\n"
        "1000004;174;002;0;1;999999\n"
        "1000005;174;002;;;999999\n"
        "1000006;128;001;0;0;999999\n",
        encoding="utf-8",
    )
    hmap = parse_cnes_habilitacoes_input(serv_csv, reference_competencia="202612")
    assert hmap == {
        "1000003": FLAG_CNES_CRIE,
        "1000004": FLAG_CNES_CRIE,
        "1000005": FLAG_CNES_CRIE,
    }

    estab_csv = tmp_path / "estab.csv"
    estab_csv.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_IBGE;ST_ATENDIMENTO_SUS\n"
        "1000003;REDE DE FRIO CENTRAL;84;SP;355030;1\n"
        "1000004;CLINICA CRIE;36;SP;355030;1\n",
        encoding="utf-8",
    )
    parsed = list(parse_cnes_input(estab_csv, habilitacoes_map=hmap))
    assert [r.co_cnes for r in parsed] == ["1000004"]


def test_build_all_sanitize_log_origin() -> None:
    from etl.build_all import _sanitize_log_origin

    assert (
        _sanitize_log_origin("https://user:pass@host.gov.br:8443/cnes.zip?token=secret#frag")
        == "https://host.gov.br:8443/cnes.zip"
    )
    assert _sanitize_log_origin("/tmp/dir/BASE_DE_DADOS_CNES_202612.ZIP") == (
        "BASE_DE_DADOS_CNES_202612.ZIP"
    )
    assert _sanitize_log_origin(None) == "none"


def test_detect_budget_enforces_cumulative_cap_across_zip_members(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from etl.cnes import parse as cnes_parse

    zip_path = tmp_path / "multi.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "rlEstabSipac202612.csv", "CO_CNES;COD_SUB_GRUPO_HABILITACAO\n" + "1000001;1706\n" * 3
        )
        zf.writestr(
            "rlEstabServClass202612.csv",
            "CO_CNES;CO_SERVICO;CO_CLASSIFICACAO\n" + "1000001;174;002\n" * 3,
        )

    monkeypatch.setattr(cnes_parse, "MAX_ZIP_UNCOMPRESSED_BYTES", 100)
    with pytest.raises(ValueError, match="Leitura ZIP acumulada"):
        parse_cnes_habilitacoes_input(zip_path, reference_competencia="202612")


def test_select_habilitacoes_zip_members_normalizes_backslashes(tmp_path: Path) -> None:
    from etl.cnes.parse import _select_habilitacoes_zip_members

    zip_path = tmp_path / "win_paths.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("dados\\tbEstabelecimento202612.csv", "CO_CNES\n1000001\n")
        zf.writestr(
            "dados\\rlEstabSipac202612.csv",
            "CO_CNES;COD_SUB_GRUPO_HABILITACAO\n1000001;1706\n",
        )
    with zipfile.ZipFile(zip_path, "r") as zf:
        assert _select_habilitacoes_zip_members(zf) == ["dados\\rlEstabSipac202612.csv"]


def test_discover_ftp_rejects_unsafe_chars_before_strip() -> None:
    from datetime import date

    from etl.cnes.habilitacoes import discover_cnes_habilitacoes_ftp_url
    from etl.common import LiveSourceError

    class _FakeFtp:
        def __init__(self, entries: list[str]) -> None:
            self._entries = entries

        def connect(self, host: str, port: int, timeout: float = 30.0) -> None:
            return None

        def login(self, user: str, passwd: str) -> None:
            return None

        def set_pasv(self, val: bool) -> None:
            return None

        def nlst(self, dirname: str) -> list[str]:
            return list(self._entries)

        def quit(self) -> None:
            return None

        def close(self) -> None:
            return None

    unsafe_entries = [
        "BASE_DE_DADOS_CNES_202612.ZIP\r",
        "\x00BASE_DE_DADOS_CNES_202612.ZIP",
        "BASE_DE_DADOS_CNES_202612.ZIP\u202e",
        "\u200bBASE_DE_DADOS_CNES_202612.ZIP",
        "BASE_DE_DADOS_CNES_202612.ZIP\x85",
    ]
    with pytest.raises(LiveSourceError, match=r"Nenhum BASE_DE_DADOS_CNES_AAAAMM\.ZIP"):
        discover_cnes_habilitacoes_ftp_url(
            reference_date=date(2027, 1, 5),
            sleep_fn=lambda _s: None,
            ftp_factory=lambda: _FakeFtp(unsafe_entries),  # type: ignore[arg-type,return-value]
        )

    from etl.cnes.habilitacoes import _normalize_ftp_dir

    for bad_dir in ("/cnes\r", "\n/cnes", "/cnes\x00"):
        with pytest.raises(LiveSourceError, match="Diretório FTP CNES inválido"):
            _normalize_ftp_dir(bad_dir)


def test_zip_compression_ratio_limit_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from etl.cnes import parse as cnes_parse

    zip_path = tmp_path / "bomb.zip"
    # ~100 KiB de zeros comprimem muito acima de 200:1; ajustando _ZIP_BOMB_MIN_BYTES
    # exercitamos tanto a guarda no cabeçalho ZIP quanto no streaming sem inflar o teste.
    payload = b"0" * (100 * 1024)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("rlEstabSipac202612.csv", payload)

    monkeypatch.setattr(cnes_parse, "_ZIP_BOMB_MIN_BYTES", 1024)
    with (
        pytest.raises(ValueError, match="razão máxima de compressão"),
        cnes_parse._open_binary_stream(zip_path, member_name="rlEstabSipac202612.csv"),
    ):
        pass

    # Guarda em streaming (_BoundedBinaryStream) diretamente
    import io

    stream = cnes_parse._BoundedBinaryStream(
        io.BytesIO(payload),
        max_bytes=1024 * 1024,
        label="rlEstabSipac202612.csv",
        compressed_size=100,
    )
    with pytest.raises(ValueError, match="razão máxima de compressão"):
        stream.read(25_000)
