"""Testes do catálogo e ETL de controlados, antimicrobianos e agonistas GLP-1 (WBS 6.3)."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import get_args

import pytest
from etl.common import init_saude_sqlite_schema, sha256_file
from etl.meds.build import (
    CONTROLADOS_FLAGS_VERSION,
    FLAG_ANTIMICROBIANO,
    FLAG_CONTROLADO_LISTA_A,
    FLAG_CONTROLADO_LISTA_B1,
    FLAG_CONTROLADO_LISTA_B2,
    FLAG_CONTROLADO_LISTA_C1,
    FLAG_CONTROLADO_LISTA_C2,
    FLAG_CONTROLADO_LISTA_C3,
    FLAG_CONTROLADO_LISTA_C5,
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_RETENCAO_GLP1,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
    build_meds_artifacts,
)
from etl.meds.controlados import classify_dcb, load_controlados_catalog

from saude_br.core.catalog_store import get_catalog_status
from saude_br.core.params import TipoReceitaWbs52, load_controlados_antimicrobianos
from saude_br.medicamentos.controlados import classificar_receita_medicamento
from saude_br.medicamentos.models import TipoReceita


def test_tipo_receita_wbs52_matches_models_literal() -> None:
    assert set(get_args(TipoReceitaWbs52)) == set(get_args(TipoReceita))


def test_regulatory_metadata_and_non_revocation_in_244() -> None:
    tbl = load_controlados_antimicrobianos()
    assert tbl.meta.versao_lista == "2026-12"
    assert tbl.meta.controlados_flags_version == CONTROLADOS_FLAGS_VERSION
    assert "IN ANVISA nº 244" in tbl.meta.nota_in_360
    assert "NÃO revogou" in tbl.meta.nota_in_360
    assert "RDC ANVISA nº 973/2025" in tbl.meta.nota_in_360
    assert "90 dias" in tbl.meta.nota_in_360
    assert "NÃO comprova que o medicamento seja isento de prescrição" in (
        tbl.meta.nota_isento_ou_simples
    )
    fontes = " ".join(tbl.meta.fontes_oficiais)
    for ref in (
        "Portaria SVS/MS nº 344/1998",
        "RDC ANVISA nº 58/2007",
        "RDC ANVISA nº 689/2022",
        "RDC ANVISA nº 471/2021",
        "IN ANVISA nº 244",
        "RDC ANVISA nº 973/2025",
        "IN ANVISA nº 360",
    ):
        assert ref in fontes

    # IN 360/2025 art. 2º: exatamente os 5 agonistas GLP-1 registrados no Brasil (sem exenatida)
    assert set(tbl.substancias["retencao_glp1"]) == {
        "DULAGLUTIDA",
        "LIRAGLUTIDA",
        "LIXISENATIDA",
        "SEMAGLUTIDA",
        "TIRZEPATIDA",
    }
    assert "EXENATIDA" not in tbl.substancias["retencao_glp1"]

    # Antifúngicos não integram IN 244/2023 antibacterianos
    assert "FLUCONAZOL" not in tbl.substancias["antimicrobiano"]
    # Zolpidem migrou para B1 (RDC 877/2024); fenobarbital/pregabalina são C1; ciclobenzaprina fora
    assert "ZOLPIDEM" in tbl.substancias["lista_b1"]
    assert "FENOBARBITAL" in tbl.substancias["lista_c1"]
    assert "PREGABALINA" in tbl.substancias["lista_c1"]
    assert "CICLOBENZAPRINA" not in tbl.substancias["lista_c1"]
    # CARBONATO DE LITIO redundante removido (coberto por LITIO + prefixo CARBONATO DE)
    assert "CARBONATO DE LITIO" not in tbl.substancias["lista_c1"]
    assert "LITIO" in tbl.substancias["lista_c1"]
    # Lista C5: exige CPF, CRM/CRO, endereço, telefone, CID e retenção por 5 anos (Lei 9.965/2000)
    c5_rule = tbl.classes["lista_c5"]
    assert c5_rule.tipo_receita_wbs52 is None
    for term in ("9.965/2000", "art. 1º, parágrafo único", "CPF", "CRM/CRO", "CID", "5 anos"):
        assert term in c5_rule.exigencia_documental


@pytest.mark.parametrize(
    ("dcb", "expected_cls", "expected_flag", "expected_wbs52", "expected_days", "expected_ret"),
    [
        ("MORFINA", "lista_a", FLAG_CONTROLADO_LISTA_A, "notificacao_a_amarela", 30, True),
        ("FENTANILA", "lista_a", FLAG_CONTROLADO_LISTA_A, "notificacao_a_amarela", 30, True),
        ("METILFENIDATO", "lista_a", FLAG_CONTROLADO_LISTA_A, "notificacao_a_amarela", 30, True),
        ("CLONAZEPAM", "lista_b1", FLAG_CONTROLADO_LISTA_B1, "notificacao_b1_b2_azul", 30, True),
        ("ZOLPIDEM", "lista_b1", FLAG_CONTROLADO_LISTA_B1, "notificacao_b1_b2_azul", 30, True),
        ("SIBUTRAMINA", "lista_b2", FLAG_CONTROLADO_LISTA_B2, "notificacao_b1_b2_azul", 30, True),
        ("SERTRALINA", "lista_c1", FLAG_CONTROLADO_LISTA_C1, "controle_especial_c1", 30, True),
        ("FENOBARBITAL", "lista_c1", FLAG_CONTROLADO_LISTA_C1, "controle_especial_c1", 30, True),
        ("PREGABALINA", "lista_c1", FLAG_CONTROLADO_LISTA_C1, "controle_especial_c1", 30, True),
        ("ISOTRETINOINA", "lista_c2", FLAG_CONTROLADO_LISTA_C2, "retinoide_c2", 30, True),
        ("TALIDOMIDA", "lista_c3", FLAG_CONTROLADO_LISTA_C3, None, 20, True),
        ("TESTOSTERONA", "lista_c5", FLAG_CONTROLADO_LISTA_C5, None, 30, True),
        ("AMOXICILINA", "antimicrobiano", FLAG_ANTIMICROBIANO, "antimicrobiano", 10, True),
        ("SEMAGLUTIDA", "retencao_glp1", FLAG_RETENCAO_GLP1, None, 90, True),
        ("TIRZEPATIDA", "retencao_glp1", FLAG_RETENCAO_GLP1, None, 90, True),
        ("LOSARTANA POTASSICA", "isento_ou_simples", 0, "simples", None, False),
    ],
)
def test_classify_dcb_all_classes(
    dcb: str,
    expected_cls: str,
    expected_flag: int,
    expected_wbs52: str | None,
    expected_days: int | None,
    expected_ret: bool,
) -> None:
    res = classify_dcb(dcb)
    assert res.classe_regulatoria == expected_cls
    assert res.flags_bitmask == expected_flag
    assert res.tipo_receita_wbs52 == expected_wbs52
    assert res.validade_dias == expected_days
    assert res.retencao_receita is expected_ret


@pytest.mark.parametrize(
    ("raw_dcb", "expected_cls"),
    [
        ("CLORIDRATO DE SERTRALINA", "lista_c1"),
        ("cloridrato de fluoxetina", "lista_c1"),
        ("AMOXICILINA TRI-HIDRATADA", "antimicrobiano"),
        ("AZITROMICINA DI-HIDRATADA", "antimicrobiano"),
        ("BENZILPENICILINA BENZATINA", "antimicrobiano"),
        ("CEFUROXIMA AXETILA", "antimicrobiano"),
        ("HEMITARTARATO DE ZOLPIDEM", "lista_b1"),
        ("SUCCINATO DE DESVENLAFAXINA MONOIDRATADO", "lista_c1"),
        ("CLORIDRATO DE SIBUTRAMINA MONOIDRATADO", "lista_b2"),
        ("DIMESILATO DE LISDEXANFETAMINA", "lista_a"),
        ("CIPIONATO DE TESTOSTERONA", "lista_c5"),
        ("VALPROATO DE SODIO", "lista_c1"),
        ("CARBONATO DE LITIO", "lista_c1"),
        ("SULFATO DE MORFINA", "lista_a"),
        # Todos os 15 probes reais ANVISA/CMED apontados na revisão do PR #84
        ("CEFTRIAXONA DISSODICA", "antimicrobiano"),
        ("CEFTRIAXONA DISSODICA HEMIEPTAHIDRATADA", "antimicrobiano"),
        ("CEFTRIAXONA DISSODICA HEMIEPTAIDRATADA", "antimicrobiano"),
        ("CEFTAZIDIMA PENTAIDRATADA", "antimicrobiano"),
        ("CEFTAZIDIMA PENTA-HIDRATADA", "antimicrobiano"),
        ("FOSFOMICINA TROMETAMOL", "antimicrobiano"),
        ("BENZOATO DE METRONIDAZOL", "antimicrobiano"),
        ("SULFADIAZINA DE PRATA", "antimicrobiano"),
        ("FOSFATO DE CODEINA HEMIIDRATADO", "lista_a"),
        ("SULFATO DE MORFINA PENTAIDRATADO", "lista_a"),
        ("AZITROMICINA DIIDRATADA", "antimicrobiano"),
        ("AMOXICILINA TRIIDRATADA", "antimicrobiano"),
        ("ISOCAPROATO DE TESTOSTERONA", "lista_c5"),
        ("FENILPROPIONATO DE TESTOSTERONA", "lista_c5"),
        ("VALPROATO DE MAGNESIO", "lista_c1"),
    ],
)
def test_classify_dcb_salt_and_hydrate_stripping(raw_dcb: str, expected_cls: str) -> None:
    assert classify_dcb(raw_dcb).classe_regulatoria == expected_cls


def test_per_substance_caveats_do_not_bleed() -> None:
    # Lista A: codeína/tramadol trazem Adendo da Lista A2 (não A1); metilfenidato/morfina não
    cod = classificar_receita_medicamento("PARACETAMOL + CODEINA", 0)
    assert any("Lista A2" in o and "100 mg" in o for o in cod.observacoes_adendo)
    tra = classificar_receita_medicamento("TRAMADOL", 0)
    assert any("Lista A2" in o and "100 mg" in o for o in tra.observacoes_adendo)
    met = classificar_receita_medicamento("METILFENIDATO", 0)
    assert met.observacoes_adendo == []
    mor = classificar_receita_medicamento("MORFINA", 0)
    assert mor.observacoes_adendo == []

    # Lista B1: apenas zolpidem recebe nota RDC 877/2024; clonazepam não
    zol = classificar_receita_medicamento("ZOLPIDEM", 0)
    assert any("RDC ANVISA nº 877/2024" in o for o in zol.observacoes_adendo)
    clo = classificar_receita_medicamento("CLONAZEPAM", 0)
    assert clo.observacoes_adendo == []

    # Lista B2: sibutramina (RDC 50/2014 + 133/2016, 3 vias, 60 dias); anfepramona/etc (ADI 5.779)
    sib = classificar_receita_medicamento("SIBUTRAMINA", 0)
    assert any(
        "RDC ANVISA nº 50/2014" in o and "3 vias" in o and "60 dias" in o
        for o in sib.observacoes_adendo
    )
    for dcb in ("ANFEPRAMONA", "FEMPROPOREX", "MAZINDOL"):
        info = classificar_receita_medicamento(dcb, 0)
        assert any(
            "ADI 5.779" in o and "registro sanitário prévio" in o for o in info.observacoes_adendo
        )
        assert not any("restabeleceu" in o for o in info.observacoes_adendo)

    # Lista C2: tretinoína e isotretinoína trazem adendo tópico; acitretina não
    tre = classificar_receita_medicamento("TRETINOINA", 0)
    assert any("uso tópico" in o for o in tre.observacoes_adendo)
    aci = classificar_receita_medicamento("ACITRETINA", 0)
    assert aci.observacoes_adendo == []

    # Antimicrobianos: apenas neomicina recebe ressalva MIP dermatológica
    neo = classificar_receita_medicamento("NEOMICINA", 0)
    assert any("MIP" in o and "bacitracina" in o for o in neo.observacoes_adendo)
    amo = classificar_receita_medicamento("AMOXICILINA", 0)
    assert not any("MIP" in o for o in amo.observacoes_adendo)


def test_classify_dcb_combinations_pick_strictest_and_or_flags() -> None:
    amox_clav = classify_dcb("AMOXICILINA + CLAVULANATO DE POTASSIO")
    assert amox_clav.classe_regulatoria == "antimicrobiano"
    assert amox_clav.flags_bitmask == FLAG_ANTIMICROBIANO

    sulf_trim = classify_dcb("SULFAMETOXAZOL + TRIMETOPRIMA")
    assert sulf_trim.classe_regulatoria == "antimicrobiano"
    assert sulf_trim.classes_detectadas == ("antimicrobiano",)

    para_cod = classify_dcb("PARACETAMOL + FOSFATO DE CODEINA")
    assert para_cod.classe_regulatoria == "lista_a"
    assert para_cod.flags_bitmask == FLAG_CONTROLADO_LISTA_A

    # Combinação hipotética com duas classes distintas: prevalece a mais restritiva, mantendo bits
    combo_multi = classify_dcb("AMOXICILINA + SERTRALINA")
    assert combo_multi.classe_regulatoria == "lista_c1"
    assert combo_multi.classes_detectadas == ("lista_c1", "antimicrobiano")
    assert combo_multi.flags_bitmask == (FLAG_CONTROLADO_LISTA_C1 | FLAG_ANTIMICROBIANO)

    combo_c3 = classify_dcb("DIAZEPAM / TALIDOMIDA")
    assert combo_c3.classe_regulatoria == "lista_c3"
    assert combo_c3.classes_detectadas == ("lista_c3", "lista_b1")
    assert combo_c3.flags_bitmask == (FLAG_CONTROLADO_LISTA_C3 | FLAG_CONTROLADO_LISTA_B1)

    # Adendo de codeína (Lista A2) presente no resultado do motor
    cod_info = classificar_receita_medicamento("PARACETAMOL + CODEINA", 0)
    assert any("Lista A2" in obs and "100 mg" in obs for obs in cod_info.observacoes_adendo)


@pytest.mark.parametrize(
    "non_match",
    [
        "POLITIAZIDA",
        "POLITIOZIDA",
        "VACINA CONTRA INFLUENZA",
        "MORFINOMIMETICO",
        "SEMAGLUTIDINA",
        "CLONAZEPAMINA",
        "FENOBARBITALICO",
        "AMOXICILINATO",
        "FLUCONAZOL",
        "EXENATIDA",
        "CICLOBENZAPRINA",
        "DIPIRONA SODICA",
    ],
)
def test_classify_dcb_no_substring_false_positives(non_match: str) -> None:
    res = classify_dcb(non_match)
    assert res.classe_regulatoria == "isento_ou_simples"
    assert res.flags_bitmask == 0
    assert res.matched_substances == ()


def test_load_controlados_override_csv_and_json(tmp_path: Path) -> None:
    csv_path = tmp_path / "override.csv"
    csv_path.write_text(
        "substancia;classe_regulatoria;origem\nSUBSTANCIA NOVA ALFA;lista_c1;anvisa_csv\n",
        encoding="utf-8",
    )
    cat_csv = load_controlados_catalog(csv_path)
    assert cat_csv.origem_override == "override.csv"
    assert classify_dcb("SUBSTANCIA NOVA ALFA", cat_csv).classe_regulatoria == "lista_c1"
    row_csv = next(r for r in cat_csv.rows if r.substancia_norm == "SUBSTANCIA NOVA ALFA")
    assert row_csv.origem == "anvisa_csv"

    json_path = tmp_path / "override.json"
    json_path.write_text(
        json.dumps({"substancias": {"antimicrobiano": ["ANTIBIOTICO BETA"]}}),
        encoding="utf-8",
    )
    cat_json = load_controlados_catalog(json_path)
    assert classify_dcb("ANTIBIOTICO BETA", cat_json).classe_regulatoria == "antimicrobiano"

    # UTF-8 com BOM em JSON deve ser aceito
    bom_json = tmp_path / "override_bom.json"
    bom_json.write_bytes(
        b"\xef\xbb\xbf"
        + json.dumps([{"substancia": "NOVA BOM ALFA", "classe_regulatoria": "lista_b1"}]).encode(
            "utf-8"
        )
    )
    cat_bom = load_controlados_catalog(bom_json)
    assert classify_dcb("NOVA BOM ALFA", cat_bom).classe_regulatoria == "lista_b1"

    # Conflito no mesmo arquivo deve falhar
    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text(
        "substancia;classe_regulatoria\nTESTE X;lista_a\nTESTE X;lista_b1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicada"):
        load_controlados_catalog(bad_csv)

    # Duplicata com a mesma classe no mesmo arquivo também deve falhar
    dup_csv = tmp_path / "dup.csv"
    dup_csv.write_text(
        "substancia;classe_regulatoria\nTESTE Z;lista_a\nTESTE Z;lista_a\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicada"):
        load_controlados_catalog(dup_csv)

    # Valores não-string em JSON devem falhar
    for bad_payload in (
        {"substancias": {"lista_a": [None]}},
        {"substancias": {"lista_a": [123]}},
        {"substancias": {"lista_a": [["MORFINA"]]}},
        [{"substancia": 123, "classe_regulatoria": "lista_a"}],
        [{"substancia": "TESTE OBJ", "classe_regulatoria": "lista_a", "origem": 42}],
    ):
        bad_json = tmp_path / "bad_types.json"
        bad_json.write_text(json.dumps(bad_payload), encoding="utf-8")
        with pytest.raises(ValueError, match="não-string"):
            load_controlados_catalog(bad_json)

    # Extensão arbitrária (.txt) deve falhar
    bad_ext = tmp_path / "override.txt"
    bad_ext.write_text("substancia;classe_regulatoria\nTESTE T;lista_a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Extensão não suportada"):
        load_controlados_catalog(bad_ext)

    # Classe inválida deve falhar
    bad_cls = tmp_path / "bad_cls.csv"
    bad_cls.write_text(
        "substancia;classe_regulatoria\nTESTE Y;lista_z9\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Classe regulatória inválida"):
        load_controlados_catalog(bad_cls)


def test_build_meds_artifacts_controlados_flags_sqlite_and_overhead(tmp_path: Path) -> None:
    anvisa_csv = tmp_path / "DADOS_ABERTOS_MEDICAMENTOS.csv"
    anvisa_csv.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "LOSARTANA POTASSICA;LOSARTANA POTÁSSICA;Genérico;1234567890011;Válido;"
        "ANTI-HIPERTENSIVOS;EMS S/A;10/2030\n"
        "AMOXIL;AMOXICILINA TRI-HIDRATADA;Genérico;2234567890011;Válido;"
        "ANTIBACTERIANOS;EMS;10/2030\n"
        "OZEMPIC;SEMAGLUTIDA;Biológico;3234567890011;Válido;"
        "ANTIDIABETICOS;NOVO NORDISK;10/2030\n"
        "RIVOTRIL;CLONAZEPAM;Similar;4234567890011;Válido;"
        "ANSIOLITICOS;ROCHE;10/2030\n"
        "ZOLOFT;CLORIDRATO DE SERTRALINA;Genérico;5234567890011;Válido;"
        "ANTIDEPRESSIVOS;PFIZER;10/2030\n"
        "DIMORF;SULFATO DE MORFINA;Novo;6234567890011;Válido;"
        "ANALGESICOS;CRISTALIA;10/2030\n",
        encoding="utf-8",
    )

    cmed_csv = tmp_path / "TA_PRECO_MEDICAMENTO.csv"
    cmed_csv.write_text(
        "SUBSTÂNCIA;LABORATÓRIO;REGISTRO;EAN 1;PRODUTO;APRESENTAÇÃO;CLASSE TERAPÊUTICA;"
        "TIPO DE PRODUTO (STATUS DO PRODUTO);PF Sem Impostos;PMC 17%;PMC 18%;PMC 20%;PMC 22%;"
        "PMVG Sem Impostos;CAP;CONFAZ 87;RESTRIÇÃO HOSPITALAR;TARJA\n"
        "LOSARTANA POTÁSSICA;EMS S/A;1234567890011;7891234567890;LOSARTANA POTASSICA;"
        "50 MG COM REV CT BL X 30;C9A;Genérico;10,00;16,65;16,86;17,28;17,72;7,85;Não;Não;Não;"
        "Tarja Vermelha\n"
        "SEMAGLUTIDA;NOVO NORDISK;3234567890011;7891234567891;OZEMPIC;"
        "1 MG SOL INJ;A10B;Biológico;800,00;1100,00;1120,00;1150,00;1180,00;600,00;Não;Não;Não;"
        "Tarja Vermelha sob Retenção\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "saude.sqlite"
    out_dir = tmp_path / "out"
    conn = sqlite3.connect(str(db_path))
    init_saude_sqlite_schema(conn)
    manifest = build_meds_artifacts(
        anvisa_csv=anvisa_csv,
        cmed_path=cmed_csv,
        output_dir=out_dir,
        snapshot_tag="data-saude-ctrl-test",
        sqlite_conn=conn,
    )
    conn.close()

    assert manifest["versao_lista_controlados"] == "2026-12"
    assert manifest["data_atualizacao_controlados"] == "2026-12-23"
    assert manifest["controlados_flags_version"] == CONTROLADOS_FLAGS_VERSION
    expected_catalog_count = len(load_controlados_catalog().rows)
    assert manifest["counts"]["anvisa_controlados"] == expected_catalog_count

    # Checar índice e preservação de flags antigas (1..32) + novas (64..16384)
    idx_path = out_dir / "meds" / manifest["index"]["filename"]
    assert sha256_file(idx_path) == manifest["index"]["sha256"]
    idx_payload = json.loads(gzip.decompress(idx_path.read_bytes()).decode("utf-8"))
    by_norm = {row[0]: row for row in idx_payload["items"]}

    los = by_norm["LOSARTANA POTASSICA"]
    assert len(los) == 5
    assert los[4] & FLAG_FARMACIA_POPULAR
    assert los[4] & FLAG_RENAME_CBAF
    assert los[4] & FLAG_TEM_GENERICO
    assert los[4] & FLAG_TEM_PRECO_CMED
    assert (los[4] & 0x7FC0) == 0

    assert by_norm["AMOXICILINA TRI-HIDRATADA"][4] & FLAG_ANTIMICROBIANO
    assert by_norm["AMOXICILINA TRI-HIDRATADA"][4] & FLAG_TEM_GENERICO
    assert by_norm["SEMAGLUTIDA"][4] & FLAG_RETENCAO_GLP1
    assert by_norm["SEMAGLUTIDA"][4] & FLAG_TEM_PRECO_CMED
    assert by_norm["CLONAZEPAM"][4] & FLAG_CONTROLADO_LISTA_B1
    assert by_norm["CLORIDRATO DE SERTRALINA"][4] & FLAG_CONTROLADO_LISTA_C1
    assert by_norm["SULFATO DE MORFINA"][4] & FLAG_CONTROLADO_LISTA_A

    # Verificar que posições 0..9 da entrada CMED permanecem intactas
    shard_s = json.loads(
        gzip.decompress((out_dir / "meds" / "meds-S.json.gz").read_bytes()).decode("utf-8")
    )
    sema_item = shard_s["items"]["SEMAGLUTIDA"]
    assert sema_item["f"] & FLAG_RETENCAO_GLP1
    assert len(sema_item["c"][0]) == 10
    assert sema_item["c"][0][0] == "OZEMPIC"

    # Verificar tabela SQLite anvisa_controlados e get_catalog_status
    status = get_catalog_status(db_path)
    assert status["disponivel"] is True
    assert status["counts"]["anvisa_controlados"] == expected_catalog_count

    # Medir overhead gzip COMBINADO: meds-index.json.gz + todos os 27 shards meds-*.json.gz
    idx_without_obj = {
        **idx_payload,
        "items": [[r[0], r[1], r[2], r[3], int(r[4]) & 0x3F] for r in idx_payload["items"]],
    }
    idx_with = idx_path.stat().st_size
    idx_without = len(
        gzip.compress(
            json.dumps(
                idx_without_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ).encode("utf-8"),
            9,
            mtime=0,
        )
    )
    shards_with = 0
    shards_without = 0
    for s_meta in manifest["shards"].values():
        sp = out_dir / "meds" / s_meta["filename"]
        shards_with += sp.stat().st_size
        obj = json.loads(gzip.decompress(sp.read_bytes()).decode("utf-8"))
        stripped_items = {k: {**v, "f": int(v["f"]) & 0x3F} for k, v in obj["items"].items()}
        obj_wo = {**obj, "items": stripped_items}
        shards_without += len(
            gzip.compress(
                json.dumps(
                    obj_wo, ensure_ascii=False, separators=(",", ":"), sort_keys=True
                ).encode("utf-8"),
                9,
                mtime=0,
            )
        )
    assert idx_with >= idx_without
    assert shards_with >= shards_without
    assert (idx_with + shards_with - idx_without - shards_without) < 512


def test_sqlite_anvisa_controlados_override_surfaces_in_consultar(tmp_path: Path) -> None:
    from saude_br.medicamentos import ConsultarMedicamentoInput, consultar_medicamento_unificado

    anvisa_csv = tmp_path / "anvisa.csv"
    anvisa_csv.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "ALFAMED;SUBSTANCIA OVERRIDE ALFA;Novo;9999999990011;Válido;C;LAB;10/2030\n",
        encoding="utf-8",
    )
    cmed_csv = tmp_path / "cmed.csv"
    cmed_csv.write_text(
        "SUBSTANCIA;LABORATORIO;REGISTRO;EAN 1;PRODUTO;APRESENTACAO;CLASSE TERAPEUTICA;"
        "TIPO DE PRODUTO;PF Sem Impostos;PMC 18%;PMVG Sem Impostos;CAP;CONFAZ 87;"
        "RESTRICAO HOSPITALAR;TARJA\n",
        encoding="utf-8",
    )
    override_csv = tmp_path / "override.csv"
    override_csv.write_text(
        "substancia;classe_regulatoria;origem\nSUBSTANCIA OVERRIDE ALFA;lista_b1;teste\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    init_saude_sqlite_schema(conn)
    build_meds_artifacts(
        anvisa_csv=anvisa_csv,
        cmed_path=cmed_csv,
        output_dir=tmp_path / "out",
        snapshot_tag="sqlite-override-test",
        controlados_path=override_csv,
        sqlite_conn=conn,
    )
    conn.close()

    res = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="alfamed", uf="SP"),
        sqlite_path=db_path,
    )
    assert res.total_encontrados == 1
    cls_info = res.resultados[0].classificacao_receita
    assert cls_info.classe_regulatoria == "lista_b1"
    assert cls_info.tipo_receita_wbs52 == "notificacao_b1_b2_azul"
