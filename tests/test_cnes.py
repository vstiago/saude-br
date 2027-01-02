"""Testes do localizador offline CNES (shards, CEO, habilitações, 0,01° e Zero-PII)."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from etl.cnes.build import build_cnes_artifacts
from etl.common import init_saude_sqlite_schema
from pydantic import ValidationError

from saude_br.cnes import (
    CnesUnidadeItem,
    CnesUnidadesInput,
    build_mapa_url,
    buscar_unidades_sus_cnes,
    formatar_cep_cnes,
    montar_endereco_completo,
)

_SHARD_PI: dict[str, Any] = {
    "uf": "PI",
    "municipios": ["TERESINA", "PARNAIBA"],
    "bairros": ["CENTRO", "FATIMA"],
    "tipos": [
        "Centro de Saúde / Unidade Básica (UBS)",
        "Centro de Especialidades Odontológicas (CEO)",
        "Centro de Atenção Psicossocial (CAPS)",
    ],
    "rows": [
        [
            "1000001",
            "UBS CENTRO",
            1,
            "02",
            0,
            "221100",
            0,
            0,
            "RUA A, 10",
            "64000000",
            "8633330001",
            -5.09,
            -42.80,
        ],
        [
            "1000002",
            "CEO TERESINA",
            4,
            "40",
            1,
            "221100",
            0,
            0,
            "AV B, 20",
            "64000000",
            "8633330002",
            -5.08,
            -42.81,
        ],
        [
            "1000003",
            "CAPS II",
            3,
            "70",
            2,
            "221100",
            0,
            1,
            "RUA C, 30",
            "64001000",
            "8633330003",
            -5.10,
            -42.79,
        ],
    ],
}

_SHARD_PI_HAB: dict[str, Any] = {
    "uf": "PI",
    "municipios": ["TERESINA"],
    "bairros": ["CENTRO"],
    "tipos": [
        "Hospital Geral",
        "Clínica / Centro de Especialidade",
        "Centro de Atenção Hemoterapia e/ou Hematológica",
        "Policlínica",
    ],
    "rows": [
        [
            "2000001",
            "HOSPITAL ONCO",
            7,
            "05",
            0,
            "221100",
            0,
            0,
            "RUA 1, 10",
            "64000000",
            "8633330101",
            -5.09,
            -42.80,
            1,  # cacon_unacon
        ],
        [
            "2000002",
            "CER II ESTADUAL",
            11,
            "36",
            1,
            "221100",
            0,
            0,
            "RUA 2, 20",
            "64000000",
            "8633330102",
            -5.09,
            -42.81,
            2,  # cer
        ],
        [
            "2000003",
            "HEMOPI",
            10,
            "69",
            2,
            "221100",
            0,
            0,
            "RUA 3, 30",
            "64000000",
            "8633330103",
            -5.08,
            -42.80,
            4,  # hemocentro
        ],
        [
            "2000004",
            "CRIE TERESINA",
            6,
            "04",
            3,
            "221100",
            0,
            0,
            "RUA 4, 40",
            "64000000",
            "8633330104",
            -5.10,
            -42.80,
            9,  # cacon_unacon | crie
        ],
    ],
}


def test_cnes_quantizes_coords_to_0_01_deg() -> None:
    inp = CnesUnidadesInput(uf="PI", latitude=-5.089432, longitude=-42.804981, raio_km=5.0)
    assert inp.latitude == -5.09
    assert inp.longitude == -42.8

    res = buscar_unidades_sus_cnes(inp, shard_data=_SHARD_PI)
    assert res.total_encontradas == 3
    assert res.unidades[0].co_cnes == "1000001"
    assert res.unidades[0].habilitacoes == []
    assert res.precisao_coordenadas is not None

    # -0.0 na linha do Equador deve normalizar para 0.0
    eq = CnesUnidadesInput(uf="AP", latitude=-0.0, longitude=-51.06)
    assert eq.latitude == 0.0

    # ROUND_HALF_UP em coordenadas (1.005 -> 1.01)
    half = CnesUnidadesInput(uf="AM", latitude=1.005, longitude=-60.0)
    assert half.latitude == 1.01


def test_cnes_filter_ceo_and_caps_cvv_alert() -> None:
    ceo = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="ceo"),
        shard_data=_SHARD_PI,
    )
    assert ceo.total_encontradas == 1
    assert ceo.unidades[0].tp_unidade == "40"
    assert "SAMU 192" in ceo.alerta_emergencia

    caps = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="caps"),
        shard_data=_SHARD_PI,
    )
    assert caps.total_encontradas == 1
    assert "CVV 188" in caps.alerta_emergencia


def test_cnes_filter_habilitacoes_and_citations() -> None:
    res_all = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI"), shard_data=_SHARD_PI_HAB)
    assert res_all.total_encontradas == 4
    assert res_all.habilitacao_filtrada == "todas"
    normas = " | ".join(c.norma for c in res_all.citacoes)
    urls = " | ".join(c.url_oficial for c in res_all.citacoes)
    assert "CNES / DataSUS" in normas
    assert "12.732/2012" in normas and "l12732.htm" in urls
    assert "13.896/2019" in normas and "l13896.htm" in urls
    assert "3/2017" in normas
    assert "2211" in " | ".join(c.dispositivo for c in res_all.citacoes)
    assert "5/2017" in normas
    assert "PNI" in normas

    expected = {
        "cacon_unacon": ["2000004", "2000001"],
        "cer": ["2000002"],
        "hemocentro": ["2000003"],
        "crie": ["2000004"],
    }
    for hab, codes in expected.items():
        res = buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao=hab),  # type: ignore[arg-type]
            shard_data=_SHARD_PI_HAB,
        )
        assert res.habilitacao_filtrada == hab
        assert [u.co_cnes for u in res.unidades] == codes
        assert all(hab in u.habilitacoes for u in res.unidades)

    hemo_cat = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="hemocentro"), shard_data=_SHARD_PI_HAB
    )
    assert [u.co_cnes for u in hemo_cat.unidades] == ["2000003"]


@pytest.mark.parametrize("bad_mask", [True, False, 1.5, "4", -1, 16, None])
def test_cnes_rejects_invalid_4bit_mask_in_shard(bad_mask: Any) -> None:
    bad_shard = {
        **_SHARD_PI_HAB,
        "rows": [[*_SHARD_PI_HAB["rows"][0][:13], bad_mask]],
    }
    with pytest.raises(ValueError, match="Máscara de habilitações"):
        buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI"), shard_data=bad_shard)


def test_cnes_rejects_negative_indices_and_invalid_row_types() -> None:
    # Índice negativo de município não pode fazer wrap-around para o último item
    row_neg_mun = list(_SHARD_PI_HAB["rows"][0])
    row_neg_mun[6] = -1
    with pytest.raises(ValueError, match="Índice inválido"):
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI"), shard_data={**_SHARD_PI_HAB, "rows": [row_neg_mun]}
        )

    row_bad_cat = list(_SHARD_PI_HAB["rows"][0])
    row_bad_cat[2] = True
    with pytest.raises(ValueError, match="categoria"):
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI"), shard_data={**_SHARD_PI_HAB, "rows": [row_bad_cat]}
        )

    row_bad_coord = list(_SHARD_PI_HAB["rows"][0])
    row_bad_coord[11] = ""
    with pytest.raises(ValueError, match="Coordenada"):
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI"), shard_data={**_SHARD_PI_HAB, "rows": [row_bad_coord]}
        )

    # uf=None / minúsculo no shard cai com segurança para inp.uf
    res_none_uf = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI"), shard_data={**_SHARD_PI_HAB, "uf": None}
    )
    assert res_none_uf.unidades[0].uf == "PI"


def test_cnes_sqlite_habilitacoes_like_escape_and_legacy_db(tmp_path: Path) -> None:
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    conn.executemany(
        "INSERT INTO cnes_estabelecimentos ("
        "co_cnes, nome_fantasia, nome_norm, tp_unidade, categoria, descricao_tipo, "
        "uf, codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, "
        "telefone_unidade, atende_sus, latitude, longitude, habilitacoes_mask"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "3000001",
                "UNIDADE 100% SUS",
                "UNIDADE 100% SUS",
                "05",
                "hospital",
                "Hospital Geral",
                "SP",
                "355030",
                "SAO PAULO",
                "SE",
                "RUA A",
                "1",
                "01001000",
                "11",
                1,
                -23.55,
                -46.63,
                1,
            ),
            (
                "3000002",
                "UNIDADE 100X SUS",
                "UNIDADE 100X SUS",
                "69",
                "hemocentro",
                "Hemocentro",
                "SP",
                "355030",
                "SAO PAULO",
                "SE",
                "RUA B",
                "2",
                "01001000",
                "11",
                1,
                -23.56,
                -46.64,
                4,
            ),
        ],
    )
    conn.commit()
    conn.close()

    # LIKE deve escapar '%' literalmente
    pct_res = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", busca_nome="100%"), sqlite_path=db_path
    )
    assert [u.co_cnes for u in pct_res.unidades] == ["3000001"]

    hemo_res = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="hemocentro"), sqlite_path=db_path
    )
    assert [u.co_cnes for u in hemo_res.unidades] == ["3000002"]

    # SQLite legado sem coluna habilitacoes_mask
    legacy_db = tmp_path / "legacy.sqlite"
    lconn = sqlite3.connect(legacy_db)
    lconn.execute(
        "CREATE TABLE cnes_estabelecimentos ("
        "co_cnes TEXT PRIMARY KEY, nome_fantasia TEXT, nome_norm TEXT, tp_unidade TEXT, "
        "categoria TEXT, descricao_tipo TEXT, uf TEXT, codigo_ibge TEXT, municipio TEXT, "
        "bairro TEXT, logradouro TEXT, numero TEXT, cep_unidade TEXT, telefone_unidade TEXT, "
        "atende_sus INTEGER, latitude REAL, longitude REAL)"
    )
    lconn.execute(
        "INSERT INTO cnes_estabelecimentos VALUES ("
        "'4000001','UBS LEGADA','UBS LEGADA','02','ubs','UBS','SP','355030','SAO PAULO',"
        "'SE','RUA L','1','01001000','11',1,-23.55,-46.63)"
    )
    lconn.commit()
    lconn.close()

    leg_all = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="SP"), sqlite_path=legacy_db)
    assert leg_all.total_encontradas == 1
    assert leg_all.unidades[0].habilitacoes == []
    leg_cer = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="cer"), sqlite_path=legacy_db
    )
    assert leg_cer.total_encontradas == 0


def test_cnes_sqlite_no_premature_limit_before_municipio_and_haversine(tmp_path: Path) -> None:
    db_path = tmp_path / "large.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    rows = [
        (
            f"5{i:06d}",
            f"UBS ABADIA {i}",
            f"UBS ABADIA {i}",
            "02",
            "ubs",
            "UBS",
            "SP",
            "350010",
            "ABADIA",
            "CENTRO",
            "RUA A",
            "1",
            "01001000",
            "11",
            1,
            -23.50,
            -46.63,
            0,
        )
        for i in range(1501)
    ]
    rows.append(
        (
            "9999999",
            "HOSP EXATO",
            "HOSP EXATO",
            "05",
            "hospital",
            "Hospital Geral",
            "SP",
            "355030",
            "SAO PAULO",
            "SE",
            "RUA EXATA",
            "1",
            "01001000",
            "11",
            1,
            -23.55,
            -46.63,
            1,
        )
    )
    conn.executemany(
        "INSERT INTO cnes_estabelecimentos ("
        "co_cnes, nome_fantasia, nome_norm, tp_unidade, categoria, descricao_tipo, "
        "uf, codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, "
        "telefone_unidade, atende_sus, latitude, longitude, habilitacoes_mask"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    by_mun = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", municipio="SAO PAULO"), sqlite_path=db_path
    )
    assert by_mun.total_encontradas == 1
    assert by_mun.unidades[0].co_cnes == "9999999"

    by_geo = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", latitude=-23.55, longitude=-46.63, raio_km=10.0, limite=5),
        sqlite_path=db_path,
    )
    assert by_geo.unidades[0].co_cnes == "9999999"
    assert by_geo.unidades[0].nome_fantasia == "HOSP EXATO"
    assert str(by_geo.unidades[0].distancia_km) == "0.00"


def test_cnes_validation_and_zero_pii() -> None:
    with pytest.raises(ValidationError, match="juntas"):
        CnesUnidadesInput(uf="PI", latitude=-5.09)
    with pytest.raises(ValidationError, match="Zero-PII"):
        CnesUnidadesInput.model_validate({"uf": "PI", "endereco": "Rua X"})
    with pytest.raises(ValidationError):
        CnesUnidadesInput.model_validate({"uf": "PI", "limite": True})
    with pytest.raises(ValidationError):
        CnesUnidadesInput.model_validate({"uf": "PI", "raio_km": True})
    with pytest.raises(ValidationError):
        CnesUnidadesInput.model_validate({"uf": "PI", "raio_km": float("inf")})
    with pytest.raises(ValidationError):
        CnesUnidadesInput.model_validate({"uf": True})
    with pytest.raises(ValidationError):
        CnesUnidadesInput.model_validate({"uf": "PI", "habilitacao": "invalida"})


def test_cnes_warns_when_habilitacoes_layer_is_missing(tmp_path: Path) -> None:
    shard_no_hab: dict[str, Any] = {
        "uf": "PI",
        "municipios": ["TERESINA"],
        "bairros": ["CENTRO"],
        "tipos": ["UBS", "Hemocentro"],
        "rows": [
            [
                "1000001",
                "UBS CENTRO",
                1,
                "02",
                0,
                "221100",
                0,
                0,
                "RUA A, 10",
                "64000000",
                "8632220000",
                -5.09,
                -42.8,
                0,
            ]
        ],
    }
    res_missing = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="cer"),
        shard_data=shard_no_hab,
    )
    assert res_missing.total_encontradas == 0
    assert "não inclui a camada opcional de habilitações/serviços" in res_missing.resumo
    assert "rlEstabSipac / rlEstabServClass" in res_missing.resumo

    # habilitacao="todas" nunca deve disparar aviso
    res_todas = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="todas"),
        shard_data={**shard_no_hab, "rows": []},
    )
    assert res_todas.total_encontradas == 0
    assert "Nenhuma unidade SUS localizada para os filtros informados" in res_todas.resumo

    # Shard apenas com hemocentro tipo 69 (mask=4) ainda DEVE avisar para cer/cacon/crie
    shard_only_hemo: dict[str, Any] = {
        **shard_no_hab,
        "rows": [[*shard_no_hab["rows"][0][:13], 4]],
    }
    res_hemo_cer = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="cer"),
        shard_data=shard_only_hemo,
    )
    assert res_hemo_cer.total_encontradas == 0
    assert "não inclui a camada opcional de habilitações/serviços" in res_hemo_cer.resumo
    res_hemo_ok = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="hemocentro"),
        shard_data=shard_only_hemo,
    )
    assert res_hemo_ok.total_encontradas == 1

    # Shard com alguma habilitação externa (ex.: cacon_unacon = 1) não deve dar falso positivo
    shard_with_ext: dict[str, Any] = {
        **shard_no_hab,
        "rows": [[*shard_no_hab["rows"][0][:13], 1]],
    }
    res_filtered_out = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="crie"),
        shard_data=shard_with_ext,
    )
    assert res_filtered_out.total_encontradas == 0
    assert "Nenhuma unidade SUS localizada para os filtros informados" in res_filtered_out.resumo

    # Flag explícita has_habilitacoes=True evita falso positivo em UF sem unidades habilitadas
    res_explicit_true = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="crie"),
        shard_data={**shard_no_hab, "has_habilitacoes": True},
    )
    assert res_explicit_true.total_encontradas == 0
    assert "Nenhuma unidade SUS localizada para os filtros informados" in res_explicit_true.resumo

    # Flag explícita has_habilitacoes=False dispara aviso mesmo com mask externa presente
    res_explicit_false = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="crie"),
        shard_data={**shard_with_ext, "has_habilitacoes": False},
    )
    assert res_explicit_false.total_encontradas == 0
    assert "não inclui a camada opcional de habilitações/serviços" in res_explicit_false.resumo

    # Linha legada com 13 elementos (sem mask) e shard vazio
    row_13 = shard_no_hab["rows"][0][:13]
    res_legacy_row = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="cer"),
        shard_data={**shard_no_hab, "rows": [row_13]},
    )
    assert "não inclui a camada opcional de habilitações/serviços" in res_legacy_row.resumo
    res_empty_shard = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", habilitacao="cer"),
        shard_data={**shard_no_hab, "rows": []},
    )
    assert "verifique se o shard da UF" in res_empty_shard.resumo

    # Sem shard carregado mantém mensagem padrão
    res_no_shard = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI", habilitacao="cer"))
    assert res_no_shard.total_encontradas == 0
    assert "verifique se o shard da UF" in res_no_shard.resumo

    # SQLite legado sem coluna habilitacoes_mask
    legacy_db = tmp_path / "legacy_hab.sqlite"
    lconn = sqlite3.connect(legacy_db)
    lconn.execute(
        "CREATE TABLE cnes_estabelecimentos ("
        "co_cnes TEXT PRIMARY KEY, nome_fantasia TEXT, nome_norm TEXT, tp_unidade TEXT, "
        "categoria TEXT, descricao_tipo TEXT, uf TEXT, codigo_ibge TEXT, municipio TEXT, "
        "bairro TEXT, logradouro TEXT, numero TEXT, cep_unidade TEXT, telefone_unidade TEXT, "
        "atende_sus INTEGER, latitude REAL, longitude REAL)"
    )
    lconn.execute(
        "INSERT INTO cnes_estabelecimentos VALUES ("
        "'4000001','UBS LEGADA','UBS LEGADA','02','ubs','UBS','SP','355030','SAO PAULO',"
        "'SE','RUA L','1','01001000','11',1,-23.55,-46.63)"
    )
    lconn.commit()
    lconn.close()
    res_legacy = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="cer"), sqlite_path=legacy_db
    )
    assert res_legacy.total_encontradas == 0
    assert "não inclui a camada opcional de habilitações/serviços" in res_legacy.resumo

    # SQLite schema v2 apenas com hemocentro (mask=4) -> avisa ao filtrar por cer
    hemo_db = tmp_path / "hemo_only.sqlite"
    hconn = sqlite3.connect(hemo_db)
    init_saude_sqlite_schema(hconn)
    hconn.execute(
        "INSERT INTO cnes_estabelecimentos VALUES ("
        "'5000001','HEMO SP','HEMO SP','69','hemocentro','Hemocentro','SP','355030',"
        "'SAO PAULO','SE','RUA Z','1','01001000','11',1,-23.55,-46.63,4)"
    )
    hconn.commit()
    hconn.close()
    res_hemo_db = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="cer"), sqlite_path=hemo_db
    )
    assert res_hemo_db.total_encontradas == 0
    assert "não inclui a camada opcional de habilitações/serviços" in res_hemo_db.resumo

    # SQLite vazio e SQLite apenas com atende_sus=0 -> mensagem padrão
    empty_db = tmp_path / "empty_hab.sqlite"
    econn = sqlite3.connect(empty_db)
    init_saude_sqlite_schema(econn)
    econn.execute(
        "INSERT INTO cnes_estabelecimentos VALUES ("
        "'6000001','PRIVADO','PRIVADO','02','ubs','UBS','SP','355030','SAO PAULO',"
        "'SE','RUA P','1','01001000','11',0,-23.55,-46.63,0)"
    )
    econn.commit()
    econn.close()
    res_non_sus = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="cer"), sqlite_path=empty_db
    )
    assert "verifique se o shard da UF" in res_non_sus.resumo

    # SQLite com CER presente mas filtro pós-SQL (municipio) zerando out -> sem falso positivo
    cer_db = tmp_path / "cer_post_filter.sqlite"
    cconn = sqlite3.connect(cer_db)
    init_saude_sqlite_schema(cconn)
    cconn.execute(
        "INSERT INTO cnes_estabelecimentos VALUES ("
        "'7000001','CER SP','CER SP','36','clinica_especializada','CER','SP','355030',"
        "'SAO PAULO','SE','RUA C','1','01001000','11',1,-23.55,-46.63,2)"
    )
    cconn.commit()
    cconn.close()
    res_post = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao="cer", municipio="INEXISTENTE"),
        sqlite_path=cer_db,
    )
    assert res_post.total_encontradas == 0
    assert "Nenhuma unidade SUS localizada para os filtros informados" in res_post.resumo


def test_build_cnes_artifacts_without_hab_input_marks_hemocentro_properly(tmp_path: Path) -> None:
    estab_csv = tmp_path / "cnes_estab.csv"
    estab_csv.write_text(
        "CO_CNES;NO_FANTASIA;NO_RAZAO_SOCIAL;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;"
        "NO_MUNICIPIO;NO_BAIRRO;NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;"
        "ST_ATENDIMENTO_SUS;CO_MOTIVO_DESAB;NU_LATITUDE;NU_LONGITUDE\n"
        "1000001;HEMOCENTRO ESTADUAL;HEMOCENTRO;69;SP;355030;SAO PAULO;SE;RUA H;1;"
        "01001000;11;S;;-23.55;-46.63\n",
        encoding="latin-1",
    )
    out_dir = tmp_path / "out"
    manifest = build_cnes_artifacts(
        cnes_input=estab_csv,
        output_dir=out_dir,
        snapshot_tag="data-saude-test",
        habilitacoes_input=None,
    )
    assert manifest["has_habilitacoes"] is False
    assert manifest["habilitacoes_counts"]["hemocentro"] == 1
    assert manifest["habilitacoes_counts"]["cer"] == 0

    sp_shard = json.loads(gzip.decompress((out_dir / "cnes" / "cnes-SP.json.gz").read_bytes()))
    assert sp_shard["has_habilitacoes"] is False
    assert (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="SP", habilitacao="hemocentro"),
            shard_data=sp_shard,
        ).total_encontradas
        == 1
    )
    for ext_hab in ("cacon_unacon", "cer", "crie"):
        res = buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="SP", habilitacao=ext_hab),
            shard_data=sp_shard,
        )
        assert res.total_encontradas == 0
        assert "não inclui a camada opcional de habilitações/serviços" in res.resumo


# --- WBS 10.1: endereço completo e link de mapa (paridade com web/js/cnes.js) ---

_MAPA = "https://www.google.com/maps/search/?api=1&query="


def _unidade(**overrides: Any) -> CnesUnidadeItem:
    base: dict[str, Any] = {
        "co_cnes": "1000001",
        "nome_fantasia": "UBS CENTRO",
        "categoria": "ubs",
        "tp_unidade": "02",
        "descricao_tipo": "UBS",
        "uf": "PI",
        "codigo_ibge": "221100",
        "municipio": "TERESINA",
        "bairro": "CENTRO",
        "endereco": "RUA A, 10",
        "cep_unidade": "64000000",
        "telefone_unidade": "8633330001",
        "latitude": None,
        "longitude": None,
    }
    base.update(overrides)
    return CnesUnidadeItem(**base)


def test_cnes_shard_rows_expose_endereco_completo_and_link_mapa() -> None:
    res = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI"), shard_data=_SHARD_PI)
    by_cnes = {u.co_cnes: u for u in res.unidades}
    ubs = by_cnes["1000001"]
    assert ubs.endereco_completo == "RUA A, 10, CENTRO, TERESINA - PI, CEP 64000-000"
    assert ubs.link_mapa == f"{_MAPA}-5.09,-42.8"
    caps = by_cnes["1000003"]
    assert caps.endereco_completo == "RUA C, 30, FATIMA, TERESINA - PI, CEP 64001-000"
    assert caps.link_mapa == f"{_MAPA}-5.1,-42.79"
    dumped = res.model_dump(mode="json")["unidades"][0]
    assert {"endereco_completo", "link_mapa"} <= set(dumped)


def test_cnes_link_mapa_never_contains_user_location() -> None:
    # Zero-PII: a busca por raio usa a localização aproximada de quem consulta, mas o link
    # leva só as coordenadas públicas do estabelecimento.
    res = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", latitude=-5.0, longitude=-42.5, raio_km=100.0),
        shard_data=_SHARD_PI,
    )
    assert res.total_encontradas == 3
    for u in res.unidades:
        assert u.link_mapa == f"{_MAPA}{u.latitude},{u.longitude}"
        assert "-42.5" not in (u.link_mapa or "")
        assert "query=-5," not in (u.link_mapa or "")


def test_build_mapa_url_without_coords_encodes_address_with_accents() -> None:
    u = _unidade(
        nome_fantasia="UBS SÃO JOSÉ & CIA",
        endereco="RUA Dª  MARIA (ANTIGA 7),\u00a0S/N ",
        bairro="",
        municipio="",
        cep_unidade="64.000-100",
    )
    assert montar_endereco_completo(u) == "RUA Dª MARIA (ANTIGA 7), S/N, PI, CEP 64000-100"
    assert build_mapa_url(u) == (
        f"{_MAPA}UBS%20S%C3%83O%20JOS%C3%89%20%26%20CIA%2C%20RUA%20D%C2%AA%20MARIA%20"
        "(ANTIGA%207)%2C%20S%2FN%2C%20PI%2C%2064000-100"
    )


def test_build_mapa_url_none_without_coords_and_address() -> None:
    u = _unidade(endereco="  ", cep_unidade="0", bairro="CENTRO")
    assert build_mapa_url(u) is None
    assert montar_endereco_completo(u) == "CENTRO, TERESINA - PI"
    empty = _unidade(endereco="", cep_unidade="", bairro="", municipio="")
    assert montar_endereco_completo(empty) == ""
    assert build_mapa_url(empty) is None
    # Só CEP válido já basta para o link de busca.
    only_cep = _unidade(endereco="", bairro="", municipio="", cep_unidade="64000000")
    assert build_mapa_url(only_cep) == f"{_MAPA}UBS%20CENTRO%2C%20PI%2C%2064000-000"


def test_build_mapa_url_coord_formatting_without_exponent() -> None:
    assert build_mapa_url(_unidade(latitude=-1e-05, longitude=-51.0)) == (f"{_MAPA}-0.00001,-51")
    assert build_mapa_url(_unidade(latitude=0.0, longitude=-60.12345)) == f"{_MAPA}0,-60.12345"
    # Uma coordenada ausente cai para a busca por endereço.
    assert build_mapa_url(_unidade(latitude=-5.0, longitude=None)) == (
        f"{_MAPA}UBS%20CENTRO%2C%20RUA%20A%2C%2010%2C%20CENTRO%2C%20TERESINA%20-%20PI%2C%2064000-000"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("64000000", "64000-000"), ("64.000-000", "64000-000"), ("6400000", ""), ("00000000", "")],
)
def test_formatar_cep_cnes(raw: str, expected: str) -> None:
    assert formatar_cep_cnes(raw) == expected


def test_cnes_sqlite_rows_expose_endereco_completo_and_link_mapa(tmp_path: Path) -> None:
    db_path = tmp_path / "addr.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    conn.executemany(
        "INSERT INTO cnes_estabelecimentos ("
        "co_cnes, nome_fantasia, nome_norm, tp_unidade, categoria, descricao_tipo, "
        "uf, codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, "
        "telefone_unidade, atende_sus, latitude, longitude, habilitacoes_mask"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "7000001",
                "UPA NORTE",
                "UPA NORTE",
                "73",
                "upa",
                "Pronto Atendimento",
                "AC",
                "120040",
                "",
                "BOSQUE",
                "AV CEARA",
                "100",
                "69900000",
                "6832230000",
                1,
                None,
                None,
                0,
            ),
            (
                "7000002",
                "UBS SEM ENDERECO",
                "UBS SEM ENDERECO",
                "02",
                "ubs",
                "UBS",
                "AC",
                "120040",
                "",
                "",
                "",
                "",
                "",
                "",
                1,
                -9.97,
                -67.81,
                0,
            ),
        ],
    )
    conn.commit()
    conn.close()

    res = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="AC"), sqlite_path=db_path)
    by_cnes = {u.co_cnes: u for u in res.unidades}
    upa = by_cnes["7000001"]
    assert upa.endereco_completo == "AV CEARA, 100, BOSQUE, AC, CEP 69900-000"
    assert upa.link_mapa == (
        f"{_MAPA}UPA%20NORTE%2C%20AV%20CEARA%2C%20100%2C%20BOSQUE%2C%20AC%2C%2069900-000"
    )
    ubs = by_cnes["7000002"]
    assert ubs.endereco_completo == ""
    assert ubs.link_mapa == f"{_MAPA}-9.97,-67.81"
