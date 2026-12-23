"""Matriz negativa Zero-PII e auditoria ética/emergência em todas as 26 tools MCP."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from saude_br.mcp_server import TOOL_NAMES, create_mcp_server

VALID_PAYLOADS: dict[str, dict[str, Any]] = {
    "consultar_medicamento_unificado": {"consulta": "losartana", "uf": "SP"},
    "auditar_preco_cmed": {
        "consulta": "losartana",
        "uf": "SP",
        "preco_cobrado": "20.00",
        "pmc_teto_override": "16.86",
    },
    "buscar_unidades_sus_cnes": {"uf": "PI"},
    "avaliar_farmacia_popular": {"indicacao_clinica": "hipertensao"},
    "buscar_farmacias_credenciadas_pfpb": {"uf": "SP"},
    "avaliar_acesso_rename_e_falta_sus": {"componente_suspeito": "cbaf_basico"},
    "consultar_checklist_lme_pcdt": {"pcdt_slug": "asma", "tipo_solicitacao": "abertura"},
    "auditar_reajuste_plano_saude": {
        "tipo_plano": "individual_familiar",
        "periodo_referencia": "2026-2027",
        "percentual_aplicado": "5.11",
    },
    "auditar_faixas_etarias_ans": {
        "regime": "rn563_10_faixas",
        "valores_faixas": ["200", "240", "280", "330", "390", "460", "540", "650", "850", "1180"],
    },
    "avaliar_prazos_e_cobertura_ans": {
        "tipo_demanda": "prazo_atendimento",
        "categoria_atendimento": "consulta_basica",
        "dias_uteis_espera": 5,
    },
    "consultar_rol_ans_tuss": {"consulta": "ressonancia"},
    "avaliar_carencias_e_portabilidade_ans": {"modo": "portabilidade", "anos_no_plano_origem": "2"},
    "avaliar_manutencao_rescisao_ans": {
        "modo": "demitido_aposentado",
        "meses_contribuicao_titular": 36,
    },
    "avaliar_rn_e_urgencia_carencia_ans": {
        "modo": "inclusao_recem_nascido",
        "dias_desde_evento": 10,
    },
    "avaliar_reembolso_descredenciamento_ans": {
        "modo": "reembolso",
        "motivo_reembolso": "indisponibilidade_rede_rn566",
        "valor_pago_brl": "300.00",
    },
    "consultar_calendario_vacinal_pni": {"grupo": "adulto"},
    "avaliar_direitos_paciente": {"modo": "oncologia_30_60", "dias_corridos_espera": 10},
    "avaliar_tfd_sus": {"distancia_km": "80"},
    "validar_receita_administrativa": {"tipo_receita": "antimicrobiano", "dias_desde_emissao": 2},
    "calcular_calendario_lme_ceaf": {"data_emissao_lme": "2026-10-01", "gerar_ics": False},
    "avaliar_acesso_prontuario": {"perfil_solicitante": "proprio_paciente"},
    "avaliar_gestante_e_raps": {"modo": "gestante_parto_neonatal"},
    "gerar_requerimento_administrativo": {"tipo_modelo": "negativa_escrita_rn623"},
    "consultar_operadora_ans": {"consulta": "unimed", "uf": "SP"},
    "planejar_cesta_medicamentos": {
        "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        "uf": "SP",
    },
    "avaliar_importacao_excepcional_pf": {
        "categoria_produto": "medicamento_sem_registro",
        "modalidade_transporte": "remessa_expressa_ou_postal",
        "valor_estimado_usd": "100.00",
    },
}

FORBIDDEN_PII_FIELDS: tuple[tuple[str, str], ...] = (
    ("cpf", "123.456.789-01"),
    ("cns", "700123456789012"),
    ("numero_carteirinha", "000123456789"),
    ("prontuario", "PR-9988"),
    ("cid10", "E11.9"),
    ("numero_receita", "RX-123"),
    ("numero_lme", "LME-456"),
    ("crm", "12345-SP"),
    ("nome_paciente", "Maria Silva"),
    ("telefone", "(11) 98765-4321"),
    ("email", "paciente@example.com"),
    ("data_nascimento", "1990-05-10"),
)

INLINE_PII_STRINGS: tuple[str, ...] = (
    "123.456.789-01",
    "700123456789012",
    "700 1234 5678 9012",
    "(11) 98765 4321",
    "CID-10: E11.9",
    "CID_10: E11.9",
)

EXPECTED_EMERGENCY_NUMBERS: set[str] = {"192", "193", "188", "136", "0800 701 9656"}


@pytest.mark.parametrize("tool_name", TOOL_NAMES)
def test_mcp_tool_returns_disclaimer_and_emergency_channels(tool_name: str) -> None:
    server = create_mcp_server()
    payload = VALID_PAYLOADS[tool_name]

    async def _run() -> dict[str, Any]:
        result = await server.call_tool(tool_name, {"entrada": payload})
        assert isinstance(result, CallToolResult)
        assert result.structured_content is not None
        return dict(result.structured_content)

    data = asyncio.run(_run())
    assert "NÃO é ferramenta médica" in data["aviso_legal"]
    numbers = {c["numero"] for c in data["canais_emergencia"]}
    assert EXPECTED_EMERGENCY_NUMBERS.issubset(numbers)


@pytest.mark.parametrize("tool_name", TOOL_NAMES)
@pytest.mark.parametrize(("pii_key", "pii_val"), FORBIDDEN_PII_FIELDS)
def test_mcp_tool_rejects_forbidden_pii_keys(tool_name: str, pii_key: str, pii_val: str) -> None:
    server = create_mcp_server()
    bad_payload = dict(VALID_PAYLOADS[tool_name])
    bad_payload[pii_key] = pii_val

    async def _run() -> None:
        with pytest.raises(ToolError, match="Zero-PII"):
            await server.call_tool(tool_name, {"entrada": bad_payload})

    asyncio.run(_run())


@pytest.mark.parametrize("pii_text", INLINE_PII_STRINGS)
def test_mcp_text_fields_reject_inline_pii_patterns(pii_text: str) -> None:
    server = create_mcp_server()

    async def _run() -> None:
        with pytest.raises(ToolError, match="Zero-PII"):
            await server.call_tool(
                "consultar_medicamento_unificado",
                {"entrada": {"consulta": pii_text, "uf": "SP"}},
            )
        with pytest.raises(ToolError, match="Zero-PII"):
            await server.call_tool(
                "buscar_unidades_sus_cnes",
                {"entrada": {"uf": "SP", "busca_nome": pii_text}},
            )

    asyncio.run(_run())


@pytest.mark.parametrize(
    ("tool_name", "bad_payload"),
    [
        ("avaliar_tfd_sus", {"distancia_km": "80", "deslocamento_regiao_metropolitana": "true"}),
        ("avaliar_tfd_sus", {"distancia_km": "80", "deslocamento_regiao_metropolitana": 1}),
        ("avaliar_tfd_sus", {"distancia_km": 80.5}),
        ("validar_receita_administrativa", {"data_emissao": "01/10/2026"}),
        ("validar_receita_administrativa", {"data_emissao": "2026-10-01T00:00:00"}),
        ("validar_receita_administrativa", {"uso_em_outra_uf": 1}),
        ("calcular_calendario_lme_ceaf", {"data_emissao_lme": "01/10/2026"}),
        ("calcular_calendario_lme_ceaf", {"gerar_ics": "true"}),
        ("calcular_calendario_lme_ceaf", {"pcdt_slug": "CID-10: E11.9"}),
        ("avaliar_acesso_prontuario", {"anos_desde_ultimo_registro": "5"}),
        ("avaliar_acesso_prontuario", {"retencao_por_inadimplencia": 1}),
        ("avaliar_gestante_e_raps", {"maternidade_vinculada_informada": "true"}),
        ("avaliar_gestante_e_raps", {"horas_desde_internacao_involuntaria": "72"}),
        (
            "gerar_requerimento_administrativo",
            {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": 1},
        ),
        (
            "gerar_requerimento_administrativo",
            {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": "false"},
        ),
    ],
)
def test_mcp_v05_tools_reject_strict_type_and_pii_violations(
    tool_name: str, bad_payload: dict[str, Any]
) -> None:
    server = create_mcp_server()

    async def _run() -> None:
        with pytest.raises(ToolError):
            await server.call_tool(tool_name, {"entrada": bad_payload})

    asyncio.run(_run())


def test_mcp_v05_tools_normative_guardrails() -> None:
    server = create_mcp_server()
    v05_tools = (
        "avaliar_tfd_sus",
        "validar_receita_administrativa",
        "calcular_calendario_lme_ceaf",
        "avaliar_acesso_prontuario",
        "avaliar_gestante_e_raps",
        "gerar_requerimento_administrativo",
    )

    async def _run() -> None:
        for tool_name in v05_tools:
            result = await server.call_tool(tool_name, {"entrada": VALID_PAYLOADS[tool_name]})
            assert isinstance(result, CallToolResult)
            assert result.structured_content is not None
            blob = str(result.structured_content)
            assert "Parecer CFM nº 3/2014" not in blob
            assert "supera 50 km" not in blob
            assert "> 50 km" not in blob
            assert "null dias" not in blob
            assert "None dias" not in blob

    asyncio.run(_run())


def test_ui_has_no_date_input_no_storage_persistence_and_no_zero_pii_seo() -> None:
    from pathlib import Path

    from scripts.build_web_pages import MODULE_SPECS

    root = Path(__file__).resolve().parent.parent
    index_html = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert 'type="date"' not in index_html.lower()

    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "localStorage" not in app_js
    assert "sessionStorage" not in app_js

    for spec in MODULE_SPECS:
        assert "Zero-PII" not in spec.title
        assert "Zero-PII" not in spec.description

    assert "Zero-PII" not in index_html.split('type="application/ld+json"')[1].split("</script>")[0]
