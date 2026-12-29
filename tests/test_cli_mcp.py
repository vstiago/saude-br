"""Testes da CLI Click, `sync_catalog` (SHA-256) e servidor MCP v2 (30/5/4)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from etl.build_all import build_all_snapshots
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, GetPromptResult

from saude_br.cli import main
from saude_br.core.catalog_store import get_catalog_status, sync_catalog
from saude_br.mcp_server import PROMPT_NAMES, RESOURCE_URIS, TOOL_NAMES, create_mcp_server


def test_cli_commands_smoke() -> None:
    runner = CliRunner()
    assert runner.invoke(main, ["--version"]).exit_code == 0
    assert "2026-10" in runner.invoke(main, ["params", "--list"]).output

    st = runner.invoke(main, ["data", "status", "--json"])
    assert st.exit_code == 0
    assert "disponivel" in json.loads(st.output)

    med = runner.invoke(main, ["medicamentos", "losartana", "--uf", "SP", "--json"])
    assert med.exit_code == 0
    assert json.loads(med.output)["total_encontrados"] >= 1

    cmed = runner.invoke(main, ["cmed", "losartana", "--preco", "25", "--teto", "16.86", "--json"])
    assert cmed.exit_code == 0
    assert json.loads(cmed.output)["status"] == "acima_do_teto"

    fp = runner.invoke(main, ["farmacia-popular", "--json"])
    assert fp.exit_code == 0
    assert json.loads(fp.output)["elegivel"] is True

    ans = runner.invoke(main, ["ans-reajuste", "--percentual", "8.0", "--json"])
    assert ans.exit_code == 0
    assert json.loads(ans.output)["status"] == "atencao_ou_indicio_abusividade"

    vac = runner.invoke(main, ["vacinas", "--grupo", "crianca", "--ics"])
    assert vac.exit_code == 0
    assert "BEGIN:VCALENDAR" in vac.output

    pac = runner.invoke(
        main, ["direitos-paciente", "--modo", "oncologia_30_60", "--dias", "75", "--json"]
    )
    assert pac.exit_code == 0
    assert json.loads(pac.output)["status"] == "prazo_excedido"

    pfpb_list = runner.invoke(main, ["farmacias-pfpb", "--uf", "SP", "--json"])
    assert pfpb_list.exit_code == 0
    assert "aviso_estoque_e_receita" in json.loads(pfpb_list.output)


def test_sync_catalog_verifies_sha256_and_rejects_tampering(tmp_path: Path) -> None:
    anvisa = tmp_path / "anvisa.csv"
    anvisa.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "LOSARTANA;LOSARTANA POTASSICA;Generico;11111;Valido;C9A;EMS;12/2030\n",
        encoding="utf-8",
    )
    cmed = tmp_path / "cmed.csv"
    cmed.write_text(
        "SUBSTANCIA;LABORATORIO;REGISTRO;EAN 1;PRODUTO;APRESENTACAO;CLASSE TERAPEUTICA;"
        "TIPO DE PRODUTO;PF Sem Impostos;PMC 18%;PMVG Sem Impostos;CAP;CONFAZ 87;"
        "RESTRICAO HOSPITALAR;TARJA\n"
        "LOSARTANA POTASSICA;EMS;11111;7891;LOSARTANA;50 MG;C9A;Generico;"
        "10,00;16,86;7,85;Nao;Nao;Nao;Vermelha\n",
        encoding="utf-8",
    )
    cnes = tmp_path / "cnes.csv"
    cnes.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO;NO_BAIRRO;"
        "NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;ST_ATENDIMENTO_SUS;NU_LATITUDE;NU_LONGITUDE\n"
        "10001;UBS A;02;SP;355030;SAO PAULO;SE;RUA A;1;01001000;1133334444;S;-23.55;-46.63\n",
        encoding="utf-8",
    )
    release_dir = tmp_path / "release"
    build_all_snapshots(
        output_dir=release_dir,
        snapshot_tag="data-saude-test",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
    )

    cache_dir = tmp_path / "cache"
    synced = sync_catalog(base_url=release_dir.as_uri(), dest_dir=cache_dir)
    assert synced["snapshot_tag"] == "data-saude-test"
    status = get_catalog_status(Path(synced["sqlite_path"]))
    assert status["disponivel"] is True
    assert status["counts"]["cnes_estabelecimentos"] == 1

    # Adulterar manifesto para validar rejeição de SHA-256
    manifest_path = release_dir / "manifest.json"
    tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
    tampered["archive_sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 divergente"):
        sync_catalog(base_url=release_dir.as_uri(), dest_dir=tmp_path / "cache_bad")

    # Path traversal em archive_filename deve ser rejeitado
    traversal = dict(tampered)
    traversal["archive_filename"] = "../evil.gz"
    manifest_path.write_text(json.dumps(traversal), encoding="utf-8")
    with pytest.raises(ValueError, match="inseguro"):
        sync_catalog(base_url=release_dir.as_uri(), dest_dir=tmp_path / "cache_trav")

    from saude_br.core.catalog_store import read_local_submanifest

    with pytest.raises(ValueError, match="inseguro"):
        read_local_submanifest("../secret.json")

    assert CliRunner().invoke(main, ["mcp", "--help"]).exit_code == 0


def test_catalog_store_submanifest_absent_symlink_and_tamper(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import gzip
    import hashlib
    import logging

    from saude_br.core.catalog_store import read_local_submanifest, sync_catalog

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("SAUDE_BR_DATA_DIR", str(data_dir))

    # 1. Absent optional submanifest returns None (must not leak wrapped ValueError)
    assert read_local_submanifest("meds-manifest.json") is None

    # 2. Symlink submanifest raises ValueError
    outside = tmp_path / "outside.json"
    outside.write_text('{"ok": true}', encoding="utf-8")
    (data_dir / "meds-manifest.json").symlink_to(outside)
    with pytest.raises(ValueError):
        read_local_submanifest("meds-manifest.json")
    (data_dir / "meds-manifest.json").unlink()

    # 3. Non-dict manifest.json root raises ValueError
    rel_dir = tmp_path / "release"
    rel_dir.mkdir()
    (rel_dir / "manifest.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="objeto JSON raiz"):
        sync_catalog(base_url=rel_dir.as_uri(), dest_dir=data_dir)

    # 4. Tampered submanifest_sha256 logs warning and does NOT overwrite existing file
    db_bytes = b"sqlite-dummy"
    gz_bytes = gzip.compress(db_bytes)
    existing_sub = data_dir / "meds-manifest.json"
    existing_sub.write_text('{"kept": true}', encoding="utf-8")
    (rel_dir / "saude.sqlite.gz").write_bytes(gz_bytes)
    (rel_dir / "meds-manifest.json").write_text('{"evil": true}', encoding="utf-8")
    (rel_dir / "manifest.json").write_text(
        json.dumps(
            {
                "snapshot_tag": "test-tag",
                "archive_filename": "saude.sqlite.gz",
                "sqlite_filename": "saude.sqlite",
                "archive_sha256": hashlib.sha256(gz_bytes).hexdigest(),
                "sqlite_sha256": hashlib.sha256(db_bytes).hexdigest(),
                "submanifest_sha256": {"meds-manifest.json": "0" * 64},
            }
        ),
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING, logger="saude_br.core.catalog_store"):
        sync_catalog(base_url=rel_dir.as_uri(), dest_dir=data_dir)
    assert json.loads(existing_sub.read_text(encoding="utf-8")) == {"kept": True}
    assert any("SHA-256 divergente" in rec.message for rec in caplog.records)


def test_cli_pcdt_json() -> None:
    res = CliRunner().invoke(main, ["pcdt", "--slug", "asma", "--json"])
    assert res.exit_code == 0
    data = json.loads(res.output)
    assert data["total_encontrados"] == 1
    assert data["checklists"][0]["slug"] == "asma"


def test_cli_rol_ans_json() -> None:
    res = CliRunner().invoke(main, ["rol-ans", "--consulta", "ressonancia", "--json"])
    assert res.exit_code == 0
    data = json.loads(res.output)
    assert data["consulta"] == "ressonancia"


def test_cli_ans_new_commands_json() -> None:
    runner = CliRunner()

    faixas = runner.invoke(
        main,
        [
            "ans-faixas",
            "--regime",
            "rn563_10_faixas",
            "--valores",
            "200,240,280,330,390,460,540,650,850,1180",
            "--json",
        ],
    )
    assert faixas.exit_code == 0
    assert json.loads(faixas.output)["status"] == "regular"

    faixas_bad = runner.invoke(main, ["ans-faixas", "--valores", "200,invalido", "--json"])
    assert faixas_bad.exit_code != 0

    manut = runner.invoke(
        main,
        [
            "ans-manutencao",
            "--modo",
            "demitido_aposentado",
            "--meses-contribuicao",
            "36",
            "--json",
        ],
    )
    assert manut.exit_code == 0
    assert json.loads(manut.output)["tempo_permanencia_meses"] == 12

    dep = runner.invoke(
        main,
        [
            "ans-dependentes-urgencia",
            "--modo",
            "inclusao_recem_nascido",
            "--data-evento",
            "2026-10-01",
            "--dias-desde-evento",
            "10",
            "--json",
        ],
    )
    assert dep.exit_code == 0
    assert json.loads(dep.output)["data_limite_iso"] == "2026-10-31"

    reemb = runner.invoke(
        main,
        [
            "ans-reembolso-rede",
            "--modo",
            "reembolso",
            "--motivo-reembolso",
            "indisponibilidade_rede_rn566",
            "--valor-pago",
            "350.00",
            "--json",
        ],
    )
    assert reemb.exit_code == 0
    assert json.loads(reemb.output)["valor_reembolso_estimado_brl"] == "R$ 350,00"


def test_cli_v05_new_commands_smoke() -> None:
    runner = CliRunner()

    tfd = runner.invoke(main, ["tfd", "--distancia", "85.5", "--pernoite", "--json"])
    assert tfd.exit_code == 0
    tfd_data = json.loads(tfd.output)
    assert tfd_data["elegivel"] is True
    assert tfd_data["distancia_km"] == "85.50"

    tfd_metro = runner.invoke(
        main,
        ["tfd", "--distancia", "85.5", "--regiao-metropolitana", "--json"],
    )
    assert tfd_metro.exit_code == 0
    tfd_metro_data = json.loads(tfd_metro.output)
    assert tfd_metro_data["elegivel"] is False
    assert "regiões metropolitanas" in tfd_metro_data["resumo"].lower()

    tfd_50 = runner.invoke(main, ["tfd", "--distancia", "50", "--json"])
    assert tfd_50.exit_code == 0
    tfd_50_data = json.loads(tfd_50.output)
    assert tfd_50_data["elegivel"] is True
    assert tfd_50_data["distancia_atendida"] is True

    tfd_bad = runner.invoke(main, ["tfd", "--distancia", "-5", "--json"])
    assert tfd_bad.exit_code != 0

    rec = runner.invoke(
        main,
        [
            "receitas",
            "--tipo",
            "antimicrobiano",
            "--data-emissao",
            "2026-10-01",
            "--dias",
            "5",
            "--data-referencia",
            "2026-10-06",
            "--formato",
            "digital_icp_brasil",
            "--json",
        ],
    )
    assert rec.exit_code == 0
    rec_data = json.loads(rec.output)
    assert rec_data["receita_valida"] is True
    assert rec_data["data_limite_iso"] == "2026-10-11"

    from datetime import date as _date

    rec_future = runner.invoke(
        main,
        [
            "receitas",
            "--tipo",
            "antimicrobiano",
            "--data-emissao",
            "2030-01-01",
            "--dias",
            "0",
            "--json",
        ],
    )
    assert rec_future.exit_code != 0

    rec_mismatch = runner.invoke(
        main,
        [
            "receitas",
            "--tipo",
            "antimicrobiano",
            "--data-emissao",
            _date.today().isoformat(),
            "--dias",
            "5",
            "--json",
        ],
    )
    assert rec_mismatch.exit_code != 0

    rec_mismatch_ref = runner.invoke(
        main,
        [
            "receitas",
            "--tipo",
            "antimicrobiano",
            "--data-emissao",
            "2026-10-01",
            "--dias",
            "99",
            "--data-referencia",
            "2026-10-06",
            "--json",
        ],
    )
    assert rec_mismatch_ref.exit_code != 0

    for bad_ref in ("01/10/2026", "2026-02-31", "1800-01-01"):
        rec_bad_ref = runner.invoke(
            main,
            ["receitas", "--tipo", "simples", "--data-referencia", bad_ref, "--json"],
        )
        assert rec_bad_ref.exit_code != 0

    rec_today = runner.invoke(
        main,
        [
            "receitas",
            "--tipo",
            "antimicrobiano",
            "--data-emissao",
            _date.today().isoformat(),
            "--json",
        ],
    )
    assert rec_today.exit_code == 0
    assert json.loads(rec_today.output)["receita_valida"] is True

    rec_b = runner.invoke(
        main,
        ["receitas", "--tipo", "notificacao_b1_b2_azul", "--json"],
    )
    assert rec_b.exit_code == 0
    rec_b_data = json.loads(rec_b.output)
    assert rec_b_data["quantidade_maxima_tratamento_dias"] is None
    assert "None dias" not in rec_b_data["resumo"]
    assert "null dias" not in rec_b_data["resumo"]

    for tipo_novo, exp_val, exp_guarda in (
        ("lista_c3", 20, None),
        ("lista_c5", 30, 5),
        ("retencao_glp1", 90, None),
    ):
        rec_novo = runner.invoke(main, ["receitas", "--tipo", tipo_novo, "--json"])
        assert rec_novo.exit_code == 0, rec_novo.output
        data_novo = json.loads(rec_novo.output)
        assert data_novo["tipo_receita"] == tipo_novo
        assert data_novo["validade_dias"] == exp_val
        assert data_novo["guarda_farmacia_anos"] == exp_guarda
        assert data_novo["receita_valida"] is True

    lme_json = runner.invoke(
        main,
        [
            "lme-calendario",
            "--data-emissao",
            "2026-10-01",
            "--data-inicio-vigencia",
            "2026-10-15",
            "--pcdt-slug",
            "asma",
            "--ics",
            "--json",
        ],
    )
    assert lme_json.exit_code == 0
    lme_data = json.loads(lme_json.output)
    assert lme_data["data_limite_protocolo_iso"] == "2026-12-30"
    assert lme_data["pcdt_encontrado"] is True
    assert "BEGIN:VCALENDAR" in lme_data["ics_conteudo"]

    lme_ics = runner.invoke(
        main,
        ["lme-calendario", "--data-emissao", "2026-10-01", "--ics"],
    )
    assert lme_ics.exit_code == 0
    assert lme_ics.output.startswith("BEGIN:VCALENDAR")

    pront = runner.invoke(
        main,
        [
            "prontuario",
            "--perfil",
            "proprio_paciente",
            "--dias-desde-pedido",
            "20",
            "--json",
        ],
    )
    assert pront.exit_code == 0
    assert json.loads(pront.output)["status"] == "prazo_excedido"

    gest = runner.invoke(
        main,
        [
            "gestante-raps",
            "--modo",
            "saude_mental_raps",
            "--publico-raps",
            "adulto_geral",
            "--json",
        ],
    )
    assert gest.exit_code == 0
    assert json.loads(gest.output)["exige_encaminhamento_previo"] is False

    req_json = runner.invoke(
        main,
        ["requerimento", "--modelo", "nip_ans", "--sem-checklist", "--json"],
    )
    assert req_json.exit_code == 0
    req_data = json.loads(req_json.output)
    assert req_data["tipo_modelo"] == "nip_ans"
    assert req_data["checklist_anexos"] == []
    assert "[SEU NOME COMPLETO]" in req_data["texto_modelo"]

    req_txt = runner.invoke(main, ["requerimento", "--modelo", "solicitacao_tfd"])
    assert req_txt.exit_code == 0
    assert "[SEU CPF]" in req_txt.output
    assert "≥ 50 km" in req_txt.output


def test_cli_v06_new_commands_smoke() -> None:
    runner = CliRunner()

    op = runner.invoke(main, ["operadoras-ans", "--consulta", "unimed", "--uf", "SP", "--json"])
    assert op.exit_code == 0
    op_data = json.loads(op.output)
    assert "aviso_nao_comercial" in op_data

    cesta = runner.invoke(
        main,
        [
            "cesta-medicamentos",
            "--item",
            "losartana:2:15.50",
            "--uf",
            "SP",
            "--meses",
            "6",
            "--json",
        ],
    )
    assert cesta.exit_code == 0
    cesta_data = json.loads(cesta.output)
    assert cesta_data["meses_projecao"] == 6
    assert cesta_data["total_itens"] == 1

    cesta_bad = runner.invoke(
        main,
        ["cesta-medicamentos", "--uf", "SP", "--json"],
    )
    assert cesta_bad.exit_code != 0

    imp = runner.invoke(
        main,
        [
            "importacao-pf",
            "--categoria",
            "derivado_cannabis_rdc660",
            "--modalidade",
            "remessa_expressa_ou_postal",
            "--valor-usd",
            "250,00",
            "--autorizacao-anvisa",
            "--data-emissao-cannabis",
            "29/02/2024",
            "--data-referencia",
            "28/02/2026",
            "--json",
        ],
    )
    assert imp.exit_code == 0
    imp_data = json.loads(imp.output)
    assert imp_data["status"] == "regular_checklist_completo"
    assert imp_data["data_validade_autorizacao_cannabis_iso"] == "2026-02-28"

    imp_bad = runner.invoke(
        main,
        [
            "importacao-pf",
            "--categoria",
            "medicamento_sem_registro",
            "--modalidade",
            "remessa_expressa_ou_postal",
            "--valor-usd",
            "-10",
            "--json",
        ],
    )
    assert imp_bad.exit_code != 0


def test_cli_wbs75_commands_and_cnes_habilitacao() -> None:
    runner = CliRunner()

    cnes_res = runner.invoke(main, ["cnes", "--uf", "SP", "--habilitacao", "cer", "--json"])
    assert cnes_res.exit_code == 0
    assert json.loads(cnes_res.output)["habilitacao_filtrada"] == "cer"

    opm_res = runner.invoke(main, ["opm-sigtap", "--consulta", "cadeira", "--json"])
    assert opm_res.exit_code == 0
    assert json.loads(opm_res.output)["filtro_cnes_recomendado"] == "cer"

    conitec_res = runner.invoke(main, ["conitec-pcdts", "--consulta", "asma", "--json"])
    assert conitec_res.exit_code == 0
    assert "registros" in json.loads(conitec_res.output)

    fila_res = runner.invoke(
        main,
        [
            "filas-regulacao",
            "--tipo-demanda",
            "oncologia_suspeita_ou_confirmada",
            "--canal",
            "lai_esic",
            "--data-protocolo",
            "2026-10-01",
            "--data-referencia",
            "2026-10-25",
            "--json",
        ],
    )
    assert fila_res.exit_code == 0
    fila_data = json.loads(fila_res.output)
    assert fila_data["status_lai"] == "vencido"
    assert fila_data["alerta_oncologia_sus"]["filtro_cnes_recomendado"] == "cacon_unacon"

    doacao_res = runner.invoke(
        main,
        [
            "doacao-sangue-medula",
            "--categoria",
            "masculino",
            "--idade",
            "30",
            "--vinculo",
            "clt",
            "--data-referencia",
            "2026-10-15",
            "--json",
        ],
    )
    assert doacao_res.exit_code == 0
    doacao_data = json.loads(doacao_res.output)
    assert doacao_data["filtro_cnes_recomendado"] == "hemocentro"
    assert doacao_data["sangue"]["intervalo_minimo_dias"] == 60


def test_mcp_server_registers_30_tools_5_resources_4_prompts() -> None:
    from datetime import date as _date

    server = create_mcp_server()

    async def _run() -> None:
        tools = await server.list_tools()
        names = {t.name for t in tools}
        assert names == set(TOOL_NAMES)
        assert len(tools) == 30
        for tool in tools:
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is True

        resources = await server.list_resources()
        templates = await server.list_resource_templates()
        uris = {str(r.uri) for r in resources} | {t.uri_template for t in templates}
        assert set(RESOURCE_URIS).issubset(uris)

        prompts = await server.list_prompts()
        assert {p.name for p in prompts} == set(PROMPT_NAMES)

        # Chamada válida
        call_result = await server.call_tool(
            "auditar_reajuste_plano_saude",
            {"entrada": {"percentual_aplicado": "5.11", "periodo_referencia": "2026-2027"}},
        )
        assert isinstance(call_result, CallToolResult)
        assert call_result.structured_content is not None
        assert call_result.structured_content["status"] == "regular"

        # Chamada TFD com região metropolitana
        tfd_res = await server.call_tool(
            "avaliar_tfd_sus",
            {"entrada": {"distancia_km": "80", "deslocamento_regiao_metropolitana": True}},
        )
        assert isinstance(tfd_res, CallToolResult)
        assert tfd_res.structured_content is not None
        assert tfd_res.structured_content["elegivel"] is False

        # Chamada receitas com data_emissao sem dias_desde_emissao (usa hoje sem contradição)
        rec_res = await server.call_tool(
            "validar_receita_administrativa",
            {
                "entrada": {
                    "tipo_receita": "antimicrobiano",
                    "data_emissao": _date.today().isoformat(),
                }
            },
        )
        assert isinstance(rec_res, CallToolResult)
        assert rec_res.structured_content is not None
        assert rec_res.structured_content["receita_valida"] is True

        # Chamada receitas com data_referencia determinística
        rec_ref_res = await server.call_tool(
            "validar_receita_administrativa",
            {
                "entrada": {
                    "tipo_receita": "antimicrobiano",
                    "data_emissao": "2026-10-01",
                    "dias_desde_emissao": 5,
                },
                "data_referencia": "2026-10-06",
            },
        )
        assert isinstance(rec_ref_res, CallToolResult)
        assert rec_ref_res.structured_content is not None
        assert rec_ref_res.structured_content["receita_valida"] is True
        assert rec_ref_res.structured_content["data_limite_iso"] == "2026-10-11"

        # Chamada receitas futura e contraditória devem falhar com ToolError
        with pytest.raises(ToolError, match="futura"):
            await server.call_tool(
                "validar_receita_administrativa",
                {
                    "entrada": {
                        "tipo_receita": "antimicrobiano",
                        "data_emissao": "2030-01-01",
                        "dias_desde_emissao": 0,
                    }
                },
            )
        with pytest.raises(ToolError, match="Inconsistência"):
            await server.call_tool(
                "validar_receita_administrativa",
                {
                    "entrada": {
                        "tipo_receita": "antimicrobiano",
                        "data_emissao": _date.today().isoformat(),
                        "dias_desde_emissao": 5,
                    }
                },
            )
        for bad_ref in ("01/10/2026", "2026-02-31", "1800-01-01"):
            with pytest.raises(ToolError):
                await server.call_tool(
                    "validar_receita_administrativa",
                    {
                        "entrada": {"tipo_receita": "simples"},
                        "data_referencia": bad_ref,
                    },
                )

        # Chamada com PII deve falhar com ToolError
        with pytest.raises(ToolError, match="Zero-PII"):
            await server.call_tool(
                "avaliar_farmacia_popular",
                {"entrada": {"cpf": "123.456.789-01"}},
            )

        # Novas tools WBS 7.5 via MCP
        opm_res = await server.call_tool(
            "consultar_opm_sigtap", {"entrada": {"consulta": "cadeira"}}
        )
        assert isinstance(opm_res, CallToolResult)
        assert opm_res.structured_content is not None
        assert opm_res.structured_content["filtro_cnes_recomendado"] == "cer"

        conitec_res = await server.call_tool(
            "consultar_conitec_pcdts", {"entrada": {"consulta": "asma"}}
        )
        assert isinstance(conitec_res, CallToolResult)
        assert conitec_res.structured_content is not None
        assert "registros" in conitec_res.structured_content

        fila_res = await server.call_tool(
            "avaliar_fila_regulacao_sus",
            {
                "entrada": {
                    "tipo_demanda": "consulta_especializada",
                    "canal_pedido": "ouvsus_136",
                    "data_protocolo_pedido_info": "2026-10-01",
                    "data_referencia": "2026-11-05",
                }
            },
        )
        assert isinstance(fila_res, CallToolResult)
        assert fila_res.structured_content is not None
        assert fila_res.structured_content["status_ouvsus"] == "vencido"

        doacao_res = await server.call_tool(
            "avaliar_direitos_doacao_sangue_medula",
            {
                "entrada": {
                    "categoria_intervalo": "feminino",
                    "idade_anos": 28,
                    "data_referencia": "2026-10-15",
                }
            },
        )
        assert isinstance(doacao_res, CallToolResult)
        assert doacao_res.structured_content is not None
        assert doacao_res.structured_content["filtro_cnes_recomendado"] == "hemocentro"

        # Verificar leitura de resource e prompt
        resource_res = await server.read_resource("saude-br://canais-emergencia")
        assert resource_res
        prompt_res = await server.get_prompt(
            "checar_medicamento_e_acesso_sus", {"medicamento": "losartana"}
        )
        assert isinstance(prompt_res, GetPromptResult)
        assert prompt_res.messages

    asyncio.run(_run())


def test_cli_uniform_click_exception_no_traceback() -> None:
    runner = CliRunner()
    cases = [
        ["rename-sus", "--componente", "invalido_xyz", "--json"],
        ["params", "--competencia", "2099-99"],
        ["medicamentos", "123.456.789-01", "--json"],
        ["cmed", "losartana", "--preco", "-1", "--json"],
        ["cnes", "--uf", "ZZ", "--json"],
        ["farmacia-popular", "--indicacao", "invalida_xyz", "--json"],
        ["farmacias-pfpb", "--uf", "ZZ", "--json"],
        ["pcdt", "--slug", "CID-10: E11.9", "--json"],
        ["ans-reajuste", "--tipo-plano", "invalido_xyz", "--percentual", "5", "--json"],
        ["rol-ans", "--consulta", "11-3456-7890", "--json"],
        ["vacinas", "--grupo", "invalido_xyz", "--json"],
        ["direitos-paciente", "--modo", "invalido_xyz", "--json"],
    ]
    for args in cases:
        res = runner.invoke(main, args)
        assert res.exit_code == 1, f"{args}: esperado exit_code=1, obtido {res.exit_code}"
        assert res.exception is None or isinstance(res.exception, SystemExit)
        assert "Traceback" not in res.output
        assert "Error:" in res.output

    # Opções Decimal inválidas ou não finitas devem retornar erro de uso Click (exit_code=2)
    decimal_bad_cases = [
        ["cmed", "losartana", "--preco", "abc", "--json"],
        ["cmed", "losartana", "--preco", "10", "--teto", "NaN", "--json"],
        ["cmed", "losartana", "--preco", "Infinity", "--json"],
        ["cmed", "losartana", "--preco", "sNaN", "--json"],
        ["ans-reajuste", "--percentual", "abc", "--json"],
        ["tfd", "--distancia", "abc", "--json"],
        ["rename-sus", "--custo-anual", "abc", "--json"],
        ["ans-reembolso-rede", "--valor-pago", "abc", "--json"],
    ]
    for args in decimal_bad_cases:
        res = runner.invoke(main, args)
        assert res.exit_code == 2, f"{args}: esperado exit_code=2, obtido {res.exit_code}"
        assert res.exception is None or isinstance(res.exception, SystemExit)
        assert "Traceback" not in res.output

    # Tag insegura em data sync deve falhar com ClickException limpa (exit_code=1)
    for bad_tag in ("../bad", "a/b", "a\\b", " "):
        res = runner.invoke(main, ["data", "sync", "--tag", bad_tag])
        assert res.exit_code == 1, f"{bad_tag!r}: esperado exit_code=1, obtido {res.exit_code}"
        assert "Traceback" not in res.output
        assert "Error:" in res.output
