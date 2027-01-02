"""Testes de paridade exata entre os motores Python e os módulos JavaScript (Node.js)."""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from ecobr_kit.parity import NodeParityRunner

from saude_br.ans import (
    AuditarFaixasEtariasAnsInput,
    AvaliarManutencaoRescisaoAnsInput,
    AvaliarReembolsoDescredenciamentoAnsInput,
    AvaliarRnUrgenciaCarenciaAnsInput,
    CarenciasPortabilidadeAnsInput,
    ConsultarOperadoraAnsInput,
    ConsultarRolAnsInput,
    PrazosCoberturaAnsInput,
    ReajustePlanoSaudeInput,
    auditar_faixas_etarias_ans,
    auditar_reajuste_plano_saude,
    avaliar_carencias_e_portabilidade_ans,
    avaliar_manutencao_rescisao_ans,
    avaliar_prazos_e_cobertura_ans,
    avaliar_reembolso_descredenciamento_ans,
    avaliar_rn_e_urgencia_carencia_ans,
    consultar_operadora_ans,
    consultar_rol_ans_tuss,
)
from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes
from saude_br.core.params import load_params
from saude_br.mcp_server import TOOL_NAMES
from saude_br.medicamentos import (
    AuditarPrecoCmedInput,
    ConsultarMedicamentoInput,
    PlanejarCestaMedicamentosInput,
    ValidarReceitaInput,
    auditar_preco_cmed,
    consultar_medicamento_unificado,
    planejar_cesta_medicamentos,
    validar_receita_administrativa,
)
from saude_br.medicamentos.engine import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_RENAME_CEAF,
    FLAG_RENAME_CESAF,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
)
from saude_br.paciente import (
    AcessoProntuarioInput,
    AvaliarGestanteRapsInput,
    DireitosPacienteInput,
    GerarRequerimentoInput,
    avaliar_acesso_prontuario,
    avaliar_direitos_paciente,
    avaliar_gestante_e_raps,
    gerar_requerimento_administrativo,
)
from saude_br.sus import (
    AcessoRenameFaltaSusInput,
    AvaliarTfdSusInput,
    BuscarFarmaciasPfpbInput,
    CalendarioLmeCeafInput,
    ConsultarChecklistPcdtInput,
    FarmaciaPopularInput,
    avaliar_acesso_rename_e_falta_sus,
    avaliar_farmacia_popular,
    avaliar_tfd_sus,
    buscar_farmacias_credenciadas_pfpb,
    calcular_calendario_lme_ceaf,
    consultar_checklist_lme_pcdt,
)
from saude_br.vacinas import CalendarioVacinalInput, consultar_calendario_vacinal_pni

ROOT = Path(__file__).resolve().parent.parent

_MED_INDEX: list[Any] = [
    [
        "LOSARTANA POTASSICA",
        "Losartana potássica",
        ["COZAAR"],
        "L",
        FLAG_FARMACIA_POPULAR | FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ]
]
_MED_SHARDS: dict[str, Any] = {
    "L": {
        "items": {
            "LOSARTANA POTASSICA": {
                "a": [["LOSARTANA POTASSICA", "Genérico", "123", "EMS", "C9A", "Válido"]],
                "c": [
                    [
                        "LOSARTANA",
                        "50 MG",
                        "EMS",
                        "123",
                        1000,
                        {"17": 1665, "18": 1686, "20": 1728, "22": 1772},
                        785,
                        0,
                        0,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [["CBAF", "50 mg", "Anexo I"]],
            }
        }
    }
}
_CNES_SHARD_PI: dict[str, Any] = {
    "uf": "PI",
    "municipios": ["TERESINA"],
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
            "RUA A",
            "64000000",
            "86",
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
            "AV B",
            "64000000",
            "86",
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
            "RUA C",
            "64001000",
            "86",
            -5.10,
            -42.79,
        ],
    ],
}


_PFPB_SHARD_PI: dict[str, Any] = {
    "uf": "PI",
    "municipios": ["TERESINA"],
    "bairros": ["CENTRO"],
    "rows": [
        [
            "11222333000144",
            "DROGARIA POPULAR CENTRO",
            0,
            0,
            "RUA A, 100",
            "64000000",
            "8632221111",
        ]
    ],
}


_NODE_RUNNER: NodeParityRunner | None = None


def _run_node(script: str, payload: dict[str, Any]) -> Any:
    global _NODE_RUNNER
    if shutil.which("node") is None:
        pytest.skip("Node.js não disponível no ambiente.")
    if _NODE_RUNNER is None:
        _NODE_RUNNER = NodeParityRunner(ROOT, min_node_major=22)
    return _NODE_RUNNER.run_esm(script, payload)


def test_python_js_parity_all_engines() -> None:
    script = r"""
import fs from "node:fs";
import { auditarPrecoCmed, consultarMedicamentoUnificado } from "./web/js/medicamentos.js";
import { buscarUnidadesSusCnes } from "./web/js/cnes.js";
import {
  avaliarFarmaciaPopular,
  avaliarAcessoRenameEFaltaSus,
  buscarFarmaciasCredenciadasPfpb,
  consultarChecklistLmePcdt,
} from "./web/js/sus.js";
import {
  auditarReajustePlanoSaude,
  avaliarPrazosECoberturaAns,
  avaliarCarenciasEPortabilidadeAns,
  consultarRolAnsTuss,
} from "./web/js/ans.js";
import { consultarCalendarioVacinalPni } from "./web/js/vacinas.js";
import { avaliarDireitosPaciente } from "./web/js/paciente.js";
import { formatIsoToBrDate, parseBrDateToIso, toCents } from "./web/js/core.js";
import { buildWebMcpTools, registerSaudeBrWebMcp } from "./web/js/webmcp.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const med = consultarMedicamentoUnificado(
  { consulta: "losartana", uf: "RJ" },
  params,
  input.medIndex,
  input.medShards,
);
const cmedAbove = auditarPrecoCmed(
  { consulta: "losartana", preco_cobrado: "20.00", uf: "SP" },
  params,
  input.medIndex,
  input.medShards,
);
const cmedWithin = auditarPrecoCmed(
  { consulta: "losartana", preco_cobrado: "15.00", uf: "SP" },
  params,
  input.medIndex,
  input.medShards,
);
const cmedPmvg = auditarPrecoCmed(
  { consulta: "losartana", preco_cobrado: "10.00", uf: "SP", compra_publica_pmvg: true },
  params,
  input.medIndex,
  input.medShards,
);
const cnesCeo = buscarUnidadesSusCnes(
  { uf: "PI", categoria: "ceo", latitude: -5.089432, longitude: -42.804981, raio_km: 10 },
  input.cnesShard,
  params,
);
const cnesCaps = buscarUnidadesSusCnes({ uf: "PI", categoria: "caps" }, input.cnesShard, params);
const pfpbOk = avaliarFarmaciaPopular(
  { indicacao_clinica: "hipertensao", dias_desde_emissao_receita: 30, cpf_regular: true },
  params,
);
const pfpbExp = avaliarFarmaciaPopular(
  { indicacao_clinica: "hipertensao", dias_desde_emissao_receita: 200 },
  params,
);
const pfpbDm = avaliarFarmaciaPopular(
  {
    indicacao_clinica: "dignidade_menstrual",
    idade: 22,
    pessoa_que_menstrua: true,
    cadunico_ativo: true,
    renda_familiar_total: "600.00",
    numero_membros_familia: 2,
    possui_autorizacao_meu_sus: true,
    dias_desde_emissao_autorizacao: 10,
  },
  params,
);
const susCeaf = avaliarAcessoRenameEFaltaSus(
  {
    componente_suspeito: "ceaf_especializado",
    grupo_ceaf: "grupo_1a",
    houve_falta_ou_negativa: true,
    possui_negativa_escrita: false,
    tratamento_oncologico: true,
    custo_anual_estimado: "500000.00",
  },
  params,
);
const ansOk = auditarReajustePlanoSaude(
  {
    tipo_plano: "individual_familiar",
    periodo_referencia: "2026-2027",
    percentual_aplicado: "5.11",
  },
  params,
);
const ansAbusive = auditarReajustePlanoSaude(
  {
    tipo_plano: "individual_familiar",
    periodo_referencia: "2026-2027",
    percentual_aplicado: "9.50",
    idade_beneficiario: 62,
    reajuste_por_idade_aplicado: true,
    valor_primeira_faixa: "200.00",
    valor_setima_faixa: "400.00",
    valor_decima_faixa: "1300.00",
  },
  params,
);
const ansPrazos = avaliarPrazosECoberturaAns(
  {
    tipo_demanda: "prazo_atendimento",
    categoria_atendimento: "consulta_especialidade",
    dias_uteis_espera: 20,
    dias_uteis_sem_resposta_operadora: 8,
  },
  params,
);
const ansAdi = avaliarPrazosECoberturaAns(
  {
    tipo_demanda: "negativa_fora_do_rol",
    prescricao_profissional_habilitado: true,
    sem_negativa_expressa_ou_par_ans: true,
    sem_alternativa_adequada_no_rol: true,
    evidencia_cientifica_alto_nivel: true,
    registro_anvisa: true,
  },
  params,
);
const ansPort = avaliarCarenciasEPortabilidadeAns(
  { modo: "portabilidade", primeira_portabilidade: true, anos_no_plano_origem: 2.5 },
  params,
);
const ansCar = avaliarCarenciasEPortabilidadeAns(
  { modo: "carencia", tipo_procedimento_carencia: "parto_a_termo", dias_desde_contratacao: 200 },
  params,
);
const pfpbFralda = avaliarFarmaciaPopular(
  {
    tipo_solicitacao: "fralda_geriatrica",
    indicacao_clinica: "incontinencia_fraldas",
    idade: 65,
    dias_desde_emissao_receita: 300,
  },
  params,
);
const susCeaf2 = avaliarAcessoRenameEFaltaSus(
  { componente_suspeito: "ceaf_especializado", grupo_ceaf: "grupo_2" },
  params,
);
const ansRoundEdge = auditarReajustePlanoSaude(
  {
    tipo_plano: "individual_familiar",
    periodo_referencia: "2026-2027",
    percentual_aplicado: "35.855",
  },
  params,
);

const grupos = ["crianca", "adolescente", "adulto", "idoso", "gestante", "povos_indigenas"];
const vacs = Object.fromEntries(
  grupos.map((g) => [g, consultarCalendarioVacinalPni({ grupo: g, gerar_ics: true }, params)]),
);
const pfpbFarm = buscarFarmaciasCredenciadasPfpb(
  { uf: "PI", municipio: "teresina" },
  input.pfpbShard,
  params,
);

const pacOnc30 = avaliarDireitosPaciente(
  {
    modo: "oncologia_30_60",
    etapa_oncologia: "suspeita_diagnostico_30d",
    dias_corridos_espera: 45,
    data_solicitacao_ou_laudo: "2026-10-01",
    rede_atendimento: "sus",
  },
  params,
);
const pacMulher = avaliarDireitosPaciente(
  {
    modo: "direito_acompanhante",
    perfil_acompanhante: "mulher_lei_14737",
    tipo_servico: "sus_publico",
    houve_recusa_unidade: true,
    envolve_sedacao_ou_rebaixamento: true,
  },
  params,
);
const pacGestante = avaliarDireitosPaciente(
  {
    modo: "direito_acompanhante",
    perfil_acompanhante: "gestante_parto_lei_11108",
    tipo_servico: "privado_conveniado",
  },
  params,
);
const pacPlano60 = avaliarDireitosPaciente(
  {
    modo: "oncologia_30_60",
    etapa_oncologia: "pos_laudo_tratamento_60d",
    dias_corridos_espera: 60,
    rede_atendimento: "plano_saude",
  },
  params,
);
const pacUti = avaliarDireitosPaciente(
  {
    modo: "direito_acompanhante",
    perfil_acompanhante: "mulher_lei_14737",
    ambiente_restrito_centro_cirurgico_uti: true,
    houve_recusa_unidade: true,
  },
  params,
);
const pacRecusaPriv = avaliarDireitosPaciente(
  {
    modo: "direito_acompanhante",
    perfil_acompanhante: "crianca_adolescente_eca",
    tipo_servico: "privado_conveniado",
    houve_recusa_unidade: true,
  },
  params,
);
const pacIdosoRestrito = avaliarDireitosPaciente(
  {
    modo: "direito_acompanhante",
    perfil_acompanhante: "pessoa_idosa_60_mais",
    ambiente_restrito_centro_cirurgico_uti: true,
  },
  params,
);
const pacBadAllThrew = [
  { modo: "invalido" },
  { modo: "oncologia_30_60", etapa_oncologia: "invalido" },
  { modo: "oncologia_30_60", rede_atendimento: "invalido" },
  { modo: "oncologia_30_60", dias_corridos_espera: "abc" },
  { modo: "oncologia_30_60", dias_corridos_espera: "" },
  { modo: "oncologia_30_60", dias_corridos_espera: -1 },
  { modo: "oncologia_30_60", dias_corridos_espera: 1.5 },
  { modo: "oncologia_30_60", dias_corridos_espera: 3651 },
  { modo: "oncologia_30_60", data_solicitacao_ou_laudo: "2026-02-31" },
  { modo: "oncologia_30_60", data_solicitacao_ou_laudo: "" },
  { modo: "direito_acompanhante", tipo_servico: "invalido" },
].every((bad) => {
  try {
    avaliarDireitosPaciente(bad, params);
    return false;
  } catch {
    return true;
  }
});

const tools = buildWebMcpTools({
  paramsBundle: params,
  medsIndex: [],
  medsShards: {},
  cnesShards: {},
  pfpbShards: {},
});
const piiTool = tools.find((t) => t.name === "avaliar_farmacia_popular");
const medTool = tools.find((t) => t.name === "consultar_medicamento_unificado");
const piiResps = await Promise.all([
  piiTool.execute({ cpf: "123.456.789-01" }),
  piiTool.execute({ cid_10: "E11.9" }),
  piiTool.execute({ "e-mail": "paciente@example.com" }),
  piiTool.execute({ cpf_regular: "123.456.789-01" }),
  medTool.execute({ consulta: "700 1234 5678 9012", uf: "SP" }),
  medTool.execute({ consulta: "(11) 98765 4321", uf: "SP" }),
  medTool.execute({ consulta: "CID_10: E11.9", uf: "SP" }),
]);

const pfpbWebMcpOk = await piiTool.execute({
  indicacao_clinica: "hipertensao",
  cpf_regular: true,
});

const registeredNames = [];
const mockMc = { registerTool(desc) { registeredNames.push(desc.name); } };
const registeredCount = await registerSaudeBrWebMcp(
  { paramsBundle: params, medsIndex: [], medsShards: {}, cnesShards: {}, pfpbShards: {} },
  mockMc,
);

const badToCentsAllThrew = ["", "   ", null, undefined, 12.34, true].every((bad) => {
  try {
    toCents(bad);
    return false;
  } catch {
    return true;
  }
});

const brDateHelpersOk =
  parseBrDateToIso("01/10/2026") === "2026-10-01" &&
  parseBrDateToIso("01-10-2026") === "2026-10-01" &&
  parseBrDateToIso("2026-10-01") === "2026-10-01" &&
  formatIsoToBrDate("2026-11-30") === "30/11/2026" &&
  parseBrDateToIso("") === "" &&
  ["10/31/2026", "31/02/2026", "01/10-2026", "2026/10/01", "1/10/2026"].every((bad) => {
    try {
      parseBrDateToIso(bad);
      return false;
    } catch {
      return true;
    }
  });

const pcdtAb = consultarChecklistLmePcdt(
  { pcdt_slug: "asma", tipo_solicitacao: "abertura" },
  params,
);
const pcdtRen = consultarChecklistLmePcdt(
  { pcdt_slug: "diabetes_melito_tipo_1", tipo_solicitacao: "renovacao" },
  params,
);
const pcdtBusca = consultarChecklistLmePcdt({ consulta: "psoriase" }, params);
const pcdtEdgeOk =
  consultarChecklistLmePcdt({ pcdt_slug: "  ASMA  " }, params).total_encontrados === 1 &&
  consultarChecklistLmePcdt({ pcdt_slug: "inexistente" }, params).total_encontrados === 0 &&
  [{ tipo_solicitacao: null }, { tipo_solicitacao: "invalido" }].every((bad) => {
    try {
      consultarChecklistLmePcdt(bad, params);
      return false;
    } catch {
      return true;
    }
  });
const susPcdt = avaliarAcessoRenameEFaltaSus(
  {
    componente_suspeito: "ceaf_especializado",
    grupo_ceaf: "grupo_1a",
    pcdt_slug: "artrite_reumatoide",
  },
  params,
);

const sampleRolData = {
  versao_rol: "RN 465/2021 (teste)",
  grupos: ["SADT", "Cirurgia"],
  subgrupos: ["Imagem", "Geral"],
  rows: [
    [
      "41101014", "Ressonância Magnética de Crânio", "AMB,HCO,HSO,REF",
      "65", 0, 0, "01/04/2021", "465",
    ],
    [
      "31309054", "Cirurgia Videolaparoscópica", "HCO,HSO,REF",
      "", 1, 1, "01/01/2022", "500",
    ],
  ],
};
const rolRes = consultarRolAnsTuss(
  { consulta: "ressonancia", apenas_com_dut: true },
  sampleRolData,
  params,
);
const rolVerifIn = avaliarPrazosECoberturaAns(
  {
    tipo_demanda: "negativa_cobertura_rol",
    codigo_tuss_ou_procedimento: "41101014",
    segmentacao_plano: "OD",
  },
  params,
  null,
  null,
  sampleRolData,
);
const rolVerifOut = avaliarPrazosECoberturaAns(
  { tipo_demanda: "negativa_fora_do_rol", codigo_tuss_ou_procedimento: "terapia inexistente" },
  params,
  null,
  null,
  sampleRolData,
);

process.stdout.write(JSON.stringify({
  med,
  cmedAbove,
  cmedWithin,
  cmedPmvg,
  cnesCeo,
  cnesCaps,
  pfpbOk,
  pfpbExp,
  pfpbDm,
  pfpbFralda,
  pfpbFarm,
  pfpbWebMcpOk,
  susCeaf,
  susCeaf2,
  pcdtAb,
  pcdtRen,
  pcdtBusca,
  pcdtEdgeOk,
  susPcdt,
  rolRes,
  rolVerifIn,
  rolVerifOut,
  ansOk,
  ansAbusive,
  ansRoundEdge,
  ansPrazos,
  ansAdi,
  ansPort,
  ansCar,
  vacs,
  pacOnc30,
  pacMulher,
  pacGestante,
  pacPlano60,
  pacUti,
  pacRecusaPriv,
  pacIdosoRestrito,
  pacBadAllThrew,
  webmcpToolNames: tools.map((t) => t.name),
  registeredCount,
  registeredNames,
  badToCentsAllThrew,
  brDateHelpersOk,
  piiResps,
}));
"""
    js = _run_node(
        script,
        {
            "medIndex": _MED_INDEX,
            "medShards": _MED_SHARDS,
            "cnesShard": _CNES_SHARD_PI,
            "pfpbShard": _PFPB_SHARD_PI,
        },
    )

    # 1. Medicamentos unificado
    py_med = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="losartana", uf="RJ"),
        index_items=_MED_INDEX,
        shard_loader=lambda key: _MED_SHARDS.get(key),
    )
    assert js["med"]["total_encontrados"] == py_med.total_encontrados
    assert js["med"]["resultados"][0]["pmc_uf_brl"] == py_med.resultados[0].pmc_uf_brl
    assert js["med"]["resultados"][0]["pmvg_0_brl"] == py_med.resultados[0].pmvg_0_brl

    # 2. Auditoria CMED (above, within, PMVG)
    for key, preco, pmvg in [
        ("cmedAbove", Decimal("20.00"), False),
        ("cmedWithin", Decimal("15.00"), False),
        ("cmedPmvg", Decimal("10.00"), True),
    ]:
        py_c = auditar_preco_cmed(
            AuditarPrecoCmedInput(
                consulta="losartana", preco_cobrado=preco, uf="SP", compra_publica_pmvg=pmvg
            ),
            index_items=_MED_INDEX,
            shard_loader=lambda k: _MED_SHARDS.get(k),
        )
        assert js[key]["status"] == py_c.status
        assert js[key]["teto_cmed_brl"] == py_c.teto_cmed_brl
        assert js[key]["diferenca_brl"] == py_c.diferenca_brl
        assert js[key]["percentual_acima"] == py_c.percentual_acima

    # 3. CNES (CEO tipo 40, CAPS CVV alert, 0.01° quantization)
    py_ceo = buscar_unidades_sus_cnes(
        CnesUnidadesInput(
            uf="PI", categoria="ceo", latitude=-5.089432, longitude=-42.804981, raio_km=10.0
        ),
        shard_data=_CNES_SHARD_PI,
    )
    assert js["cnesCeo"]["total_encontradas"] == py_ceo.total_encontradas
    assert js["cnesCeo"]["unidades"][0]["tp_unidade"] == "40"

    py_caps = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="caps"), shard_data=_CNES_SHARD_PI
    )
    assert js["cnesCaps"]["total_encontradas"] == py_caps.total_encontradas
    assert "CVV 188" in js["cnesCaps"]["alerta_emergencia"]

    # 4. Farmácia Popular
    py_pfpb_ok = avaliar_farmacia_popular(
        FarmaciaPopularInput(indicacao_clinica="hipertensao", dias_desde_emissao_receita=30)
    )
    assert js["pfpbOk"]["elegivel"] == py_pfpb_ok.elegivel
    assert js["pfpbOk"]["total_itens_gratuitos_programa"] == 41
    assert js["pfpbWebMcpOk"]["ok"] is True
    assert js["pfpbWebMcpOk"]["resultado"]["elegivel"] is True

    py_pfpb_exp = avaliar_farmacia_popular(
        FarmaciaPopularInput(indicacao_clinica="hipertensao", dias_desde_emissao_receita=200)
    )
    assert js["pfpbExp"]["elegivel"] == py_pfpb_exp.elegivel
    assert js["pfpbExp"]["documento_dentro_validade"] == py_pfpb_exp.documento_dentro_validade

    py_pfpb_dm = avaliar_farmacia_popular(
        FarmaciaPopularInput(
            indicacao_clinica="dignidade_menstrual",
            idade=22,
            pessoa_que_menstrua=True,
            cadunico_ativo=True,
            renda_familiar_total=Decimal("600.00"),
            numero_membros_familia=2,
            possui_autorizacao_meu_sus=True,
            dias_desde_emissao_autorizacao=10,
        )
    )
    assert js["pfpbDm"]["elegivel"] == py_pfpb_dm.elegivel
    assert js["pfpbDm"]["status"] == py_pfpb_dm.status

    # 5. RENAME / Falta SUS
    py_sus = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            grupo_ceaf="grupo_1a",
            houve_falta_ou_negativa=True,
            possui_negativa_escrita=False,
            tratamento_oncologico=True,
            custo_anual_estimado=Decimal("500000.00"),
        )
    )
    assert js["susCeaf"]["componente_rename"] == py_sus.componente_rename
    assert js["susCeaf"]["competencia_judicial_sugerida"] == py_sus.competencia_judicial_sugerida

    # 6. ANS Reajuste / RN 563 / 60+
    py_ans_ok = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(
            tipo_plano="individual_familiar",
            periodo_referencia="2026-2027",
            percentual_aplicado=Decimal("5.11"),
        )
    )
    assert js["ansOk"]["status"] == py_ans_ok.status
    assert js["ansOk"]["teto_ans_pct"] == py_ans_ok.teto_ans_pct

    py_ans_ab = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(
            tipo_plano="individual_familiar",
            periodo_referencia="2026-2027",
            percentual_aplicado=Decimal("9.50"),
            idade_beneficiario=62,
            reajuste_por_idade_aplicado=True,
            valor_primeira_faixa=Decimal("200.00"),
            valor_setima_faixa=Decimal("400.00"),
            valor_decima_faixa=Decimal("1300.00"),
        )
    )
    assert js["ansAbusive"]["status"] == py_ans_ab.status
    assert js["ansAbusive"]["excesso_sobre_teto_pp"] == py_ans_ab.excesso_sobre_teto_pp
    assert js["ansAbusive"]["razao_10a_1a"] == py_ans_ab.razao_10a_1a
    assert js["ansAbusive"]["variacao_1a_7a_pct"] == py_ans_ab.variacao_1a_7a_pct
    assert js["ansAbusive"]["variacao_7a_10a_pct"] == py_ans_ab.variacao_7a_10a_pct
    assert len(js["ansAbusive"]["violacoes_detectadas"]) == len(py_ans_ab.violacoes_detectadas)

    # BigInt ROUND_HALF_UP edge case (35.855 -> 35.86)
    assert js["ansRoundEdge"]["percentual_aplicado"] == "35.86"

    # ceaf_2 (sem underscore duplo) e fralda geriátrica 365 dias
    assert js["susCeaf2"]["componente_rename"] == "ceaf_2"
    py_sus2 = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(componente_suspeito="ceaf_especializado", grupo_ceaf="grupo_2")
    )
    assert py_sus2.componente_rename == "ceaf_2"

    py_fralda = avaliar_farmacia_popular(
        FarmaciaPopularInput(
            tipo_solicitacao="fralda_geriatrica",
            indicacao_clinica="incontinencia_fraldas",
            idade=65,
            dias_desde_emissao_receita=300,
        )
    )
    assert js["pfpbFralda"]["validade_documento_dias"] == py_fralda.validade_documento_dias
    assert js["pfpbFralda"]["documento_dentro_validade"] == py_fralda.documento_dentro_validade

    # 7. ANS Prazos & ADI 7.265
    py_prazos = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="prazo_atendimento",
            categoria_atendimento="consulta_especialidade",
            dias_uteis_espera=20,
            dias_uteis_sem_resposta_operadora=8,
        )
    )
    assert js["ansPrazos"]["status"] == py_prazos.status
    assert js["ansPrazos"]["prazo_rn566_excedido"] == py_prazos.prazo_rn566_excedido
    assert js["ansPrazos"]["prazo_rn623_excedido"] == py_prazos.prazo_rn623_excedido

    py_adi = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_fora_do_rol",
            prescricao_profissional_habilitado=True,
            sem_negativa_expressa_ou_par_ans=True,
            sem_alternativa_adequada_no_rol=True,
            evidencia_cientifica_alto_nivel=True,
            registro_anvisa=True,
        )
    )
    assert js["ansAdi"]["criterios_adi7265_atendidos"] == py_adi.criterios_adi7265_atendidos

    # 8. ANS Carências & Portabilidade
    py_port = avaliar_carencias_e_portabilidade_ans(
        CarenciasPortabilidadeAnsInput(
            modo="portabilidade",
            primeira_portabilidade=True,
            anos_no_plano_origem=Decimal("2.5"),
        )
    )
    assert js["ansPort"]["elegivel"] == py_port.elegivel

    py_car = avaliar_carencias_e_portabilidade_ans(
        CarenciasPortabilidadeAnsInput(
            modo="carencia",
            tipo_procedimento_carencia="parto_a_termo",
            dias_desde_contratacao=200,
        )
    )
    assert js["ansCar"]["elegivel"] == py_car.elegivel

    # 9. Vacinas PNI 2026 + .ics Zero-PII
    for grupo in ("crianca", "adolescente", "adulto", "idoso", "gestante", "povos_indigenas"):
        py_v = consultar_calendario_vacinal_pni(CalendarioVacinalInput(grupo=grupo, gerar_ics=True))
        assert js["vacs"][grupo]["total_vacinas"] == py_v.total_vacinas
        ics = js["vacs"][grupo]["ics_conteudo"]
        assert "BEGIN:VCALENDAR" in ics and "END:VCALENDAR" in ics
        assert "BEGIN:VEVENT" in ics

    # 10. Direitos do Paciente (Oncologia 30/60d e Acompanhante)
    py_pac_onc = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="suspeita_diagnostico_30d",
            dias_corridos_espera=45,
            data_solicitacao_ou_laudo=date(2026, 10, 1),
            rede_atendimento="sus",
        )
    )
    assert js["pacOnc30"]["status"] == py_pac_onc.status
    assert js["pacOnc30"]["prazo_legal_dias"] == py_pac_onc.prazo_legal_dias
    assert js["pacOnc30"]["dias_restantes_ou_excedidos"] == py_pac_onc.dias_restantes_ou_excedidos
    assert js["pacOnc30"]["data_limite_iso"] == py_pac_onc.data_limite_iso
    assert js["pacOnc30"]["resumo"] == py_pac_onc.resumo

    py_pac_mulher = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="mulher_lei_14737",
            tipo_servico="sus_publico",
            houve_recusa_unidade=True,
            envolve_sedacao_ou_rebaixamento=True,
        )
    )
    assert js["pacMulher"]["status"] == py_pac_mulher.status
    assert (
        js["pacMulher"]["direito_acompanhante_garantido"]
        == py_pac_mulher.direito_acompanhante_garantido
    )
    assert js["pacMulher"]["excecoes_legais"] == py_pac_mulher.excecoes_legais
    assert js["pacMulher"]["passos_praticos"] == py_pac_mulher.passos_praticos

    py_pac_gestante = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="gestante_parto_lei_11108",
            tipo_servico="privado_conveniado",
        )
    )
    assert js["pacGestante"]["status"] == py_pac_gestante.status
    assert js["pacGestante"]["citacoes"][0]["norma"] == py_pac_gestante.citacoes[0].norma

    py_pac_plano = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="pos_laudo_tratamento_60d",
            dias_corridos_espera=60,
            rede_atendimento="plano_saude",
        )
    )
    assert js["pacPlano60"]["status"] == py_pac_plano.status
    assert js["pacPlano60"]["excecoes_legais"] == py_pac_plano.excecoes_legais
    assert js["pacPlano60"]["passos_praticos"] == py_pac_plano.passos_praticos

    py_pac_uti = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="mulher_lei_14737",
            ambiente_restrito_centro_cirurgico_uti=True,
            houve_recusa_unidade=True,
        )
    )
    assert js["pacUti"]["status"] == py_pac_uti.status
    assert js["pacUti"]["direito_acompanhante_garantido"] is False

    py_pac_priv = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="crianca_adolescente_eca",
            tipo_servico="privado_conveniado",
            houve_recusa_unidade=True,
        )
    )
    assert js["pacRecusaPriv"]["status"] == py_pac_priv.status
    assert js["pacRecusaPriv"]["passos_praticos"] == py_pac_priv.passos_praticos

    py_pac_idoso = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="pessoa_idosa_60_mais",
            ambiente_restrito_centro_cirurgico_uti=True,
        )
    )
    assert js["pacIdosoRestrito"]["excecoes_legais"] == py_pac_idoso.excecoes_legais
    assert js["pacBadAllThrew"] is True

    # 11. Farmácias credenciadas PFPB (shard por UF)
    py_pfpb_farm = buscar_farmacias_credenciadas_pfpb(
        BuscarFarmaciasPfpbInput(uf="PI", municipio="teresina"),
        shard_data=_PFPB_SHARD_PI,
    )
    assert js["pfpbFarm"]["total_encontradas"] == py_pfpb_farm.total_encontradas
    assert js["pfpbFarm"]["fonte_dados"] == py_pfpb_farm.fonte_dados
    assert js["pfpbFarm"]["aviso_estoque_e_receita"] == py_pfpb_farm.aviso_estoque_e_receita
    assert js["pfpbFarm"]["farmacias"][0]["cnpj"] == py_pfpb_farm.farmacias[0].cnpj

    # 12. Checklists documentais PCDT/LME (abertura, renovação, busca e vínculo RENAME)
    py_pcdt_ab = consultar_checklist_lme_pcdt(
        ConsultarChecklistPcdtInput(pcdt_slug="asma", tipo_solicitacao="abertura")
    )
    assert js["pcdtAb"]["total_encontrados"] == py_pcdt_ab.total_encontrados
    assert (
        js["pcdtAb"]["checklists"][0]["checklist_imprimivel_texto"]
        == py_pcdt_ab.checklists[0].checklist_imprimivel_texto
    )

    py_pcdt_ren = consultar_checklist_lme_pcdt(
        ConsultarChecklistPcdtInput(
            pcdt_slug="diabetes_melito_tipo_1", tipo_solicitacao="renovacao"
        )
    )
    assert (
        js["pcdtRen"]["checklists"][0]["checklist_imprimivel_texto"]
        == py_pcdt_ren.checklists[0].checklist_imprimivel_texto
    )

    py_pcdt_busca = consultar_checklist_lme_pcdt(ConsultarChecklistPcdtInput(consulta="psoriase"))
    assert js["pcdtBusca"]["total_encontrados"] == py_pcdt_busca.total_encontrados
    assert js["pcdtBusca"]["checklists"][0]["slug"] == py_pcdt_busca.checklists[0].slug
    assert js["pcdtEdgeOk"] is True

    py_sus_pcdt = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            grupo_ceaf="grupo_1a",
            pcdt_slug="artrite_reumatoide",
        )
    )
    assert py_sus_pcdt.checklist_pcdt is not None
    assert js["susPcdt"]["checklist_pcdt"]["slug"] == py_sus_pcdt.checklist_pcdt.slug
    assert js["susPcdt"]["documentos_exigidos"] == py_sus_pcdt.documentos_exigidos

    # 13. Rol ANS / TUSS / DUT (busca e integração com prazos/cobertura)
    sample_rol = {
        "versao_rol": "RN 465/2021 (teste)",
        "grupos": ["SADT", "Cirurgia"],
        "subgrupos": ["Imagem", "Geral"],
        "rows": [
            [
                "41101014",
                "Ressonância Magnética de Crânio",
                "AMB,HCO,HSO,REF",
                "65",
                0,
                0,
                "01/04/2021",
                "465",
            ],
            [
                "31309054",
                "Cirurgia Videolaparoscópica",
                "HCO,HSO,REF",
                "",
                1,
                1,
                "01/01/2022",
                "500",
            ],
        ],
    }
    py_rol = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="ressonancia", apenas_com_dut=True),
        rol_data=sample_rol,
    )
    assert js["rolRes"]["total_encontrados"] == py_rol.total_encontrados
    assert js["rolRes"]["resumo"] == py_rol.resumo
    assert js["rolRes"]["procedimentos"][0]["codigo_tuss"] == py_rol.procedimentos[0].codigo_tuss

    py_verif_in = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_cobertura_rol",
            codigo_tuss_ou_procedimento="41101014",
            segmentacao_plano="OD",
        ),
        rol_data=sample_rol,
    )
    assert py_verif_in.rol_ans_verificacao is not None
    assert (
        js["rolVerifIn"]["rol_ans_verificacao"]["possui_dut"]
        == py_verif_in.rol_ans_verificacao.possui_dut
    )
    assert (
        js["rolVerifIn"]["rol_ans_verificacao"]["compativel_com_segmentacao"]
        == py_verif_in.rol_ans_verificacao.compativel_com_segmentacao
    )
    assert js["rolVerifIn"]["direitos"]
    assert all(d in py_verif_in.direitos for d in js["rolVerifIn"]["direitos"])
    assert js["rolVerifIn"]["ressalvas"]
    assert all(r in py_verif_in.ressalvas for r in js["rolVerifIn"]["ressalvas"])

    py_verif_out = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_fora_do_rol",
            codigo_tuss_ou_procedimento="terapia inexistente",
        ),
        rol_data=sample_rol,
    )
    assert py_verif_out.rol_ans_verificacao is not None
    assert (
        js["rolVerifOut"]["rol_ans_verificacao"]["encaminhamento_extra_rol"]
        == py_verif_out.rol_ans_verificacao.encaminhamento_extra_rol
    )
    assert js["rolVerifOut"]["ressalvas"]
    assert all(r in py_verif_out.ressalvas for r in js["rolVerifOut"]["ressalvas"])

    # 14. WebMCP registra exatamente as 30 tools canônicas e rejeita PII variada
    assert js["webmcpToolNames"] == list(TOOL_NAMES)
    assert js["registeredCount"] == 30
    assert js["registeredNames"] == list(TOOL_NAMES)
    assert js["badToCentsAllThrew"] is True
    assert js["brDateHelpersOk"] is True
    assert all(resp["ok"] is False for resp in js["piiResps"])


class _SelectOptionCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._current_select: str | None = None
        self.options: dict[str, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        sel_id = attr_map.get("id")
        if tag == "select" and sel_id is not None:
            self._current_select = sel_id
            self.options.setdefault(sel_id, [])
        elif tag == "option" and self._current_select and attr_map.get("value") is not None:
            self.options[self._current_select].append(str(attr_map["value"]))

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._current_select = None


def test_index_html_select_options_match_pydantic_models() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    parser = _SelectOptionCollector()
    parser.feed(html)

    checks: list[tuple[str, Any, str, dict[str, Any]]] = [
        ("cnes-categoria", CnesUnidadesInput, "categoria", {"uf": "SP"}),
        ("pfpb-indicacao", FarmaciaPopularInput, "indicacao_clinica", {}),
        ("pfpb-origem", FarmaciaPopularInput, "origem_receita", {}),
        ("sus-componente", AcessoRenameFaltaSusInput, "componente_suspeito", {}),
        ("sus-grupo-ceaf", AcessoRenameFaltaSusInput, "grupo_ceaf", {}),
        ("ans-tipo", ReajustePlanoSaudeInput, "tipo_plano", {"percentual_aplicado": "5.11"}),
        ("ans-cat", PrazosCoberturaAnsInput, "categoria_atendimento", {}),
        ("ans-demanda", PrazosCoberturaAnsInput, "tipo_demanda", {}),
        ("ans-proc-car", CarenciasPortabilidadeAnsInput, "tipo_procedimento_carencia", {}),
        ("ans-man-deslig", AvaliarManutencaoRescisaoAnsInput, "tipo_desligamento", {}),
        ("ans-inad-contrato", AvaliarManutencaoRescisaoAnsInput, "tipo_contrato_rescisao", {}),
        ("ans-canc-canal", AvaliarManutencaoRescisaoAnsInput, "canal_solicitacao", {}),
        ("ans-dep-modo", AvaliarRnUrgenciaCarenciaAnsInput, "modo", {}),
        ("ans-urg-motivo", AvaliarRnUrgenciaCarenciaAnsInput, "motivo_urgencia", {}),
        ("ans-reemb-motivo", AvaliarReembolsoDescredenciamentoAnsInput, "motivo_reembolso", {}),
        ("pac-etapa", DireitosPacienteInput, "etapa_oncologia", {}),
        ("pac-rede", DireitosPacienteInput, "rede_atendimento", {}),
        ("pac-perfil", DireitosPacienteInput, "perfil_acompanhante", {}),
        ("pac-servico", DireitosPacienteInput, "tipo_servico", {}),
        ("rec-tipo", ValidarReceitaInput, "tipo_receita", {}),
        ("rec-formato", ValidarReceitaInput, "formato_receita", {}),
        ("tfd-modal", AvaliarTfdSusInput, "modal_transporte_indicado", {"distancia_km": "80"}),
        ("pront-perfil", AcessoProntuarioInput, "perfil_solicitante", {}),
        ("pront-servico", AcessoProntuarioInput, "tipo_servico", {}),
        ("gest-etapa", AvaliarGestanteRapsInput, "etapa_gestacao", {}),
        ("raps-publico", AvaliarGestanteRapsInput, "publico_raps", {}),
        ("raps-modalidade", AvaliarGestanteRapsInput, "modalidade_internacao", {}),
        ("req-modelo", GerarRequerimentoInput, "tipo_modelo", {}),
    ]
    for select_id, model_cls, field_name, base in checks:
        vals = parser.options.get(select_id, [])
        assert vals, f"<select id='{select_id}'> sem opções."
        for val in vals:
            assert re.match(r"^[a-z0-9_]+$", val)
            model_cls.model_validate({**base, field_name: val})

    faixas_vals = parser.options.get("ans-faixas-regime", [])
    assert faixas_vals, "<select id='ans-faixas-regime'> sem opções."
    for val in faixas_vals:
        expected_len = 10 if val == "rn563_10_faixas" else 7
        AuditarFaixasEtariasAnsInput.model_validate(
            {"regime": val, "valores_faixas": ["200"] * expected_len}
        )


def test_load_meds_shard_resolves_top_level_index_manifest() -> None:
    payload_bytes = json.dumps(
        {
            "schema_version": 2,
            "snapshot_tag": "data-saude-test",
            "items": _MED_INDEX,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    gz_bytes = gzip.compress(payload_bytes, mtime=0)
    manifest: dict[str, Any] = {
        "index": {
            "filename": "meds-index.json.gz",
            "count": len(_MED_INDEX),
            "sha256": hashlib.sha256(gz_bytes).hexdigest(),
            "size_bytes": len(gz_bytes),
        },
        "shards": {},
    }
    script = r"""
import fs from "node:fs";
import { loadMedsShard } from "./web/js/medicamentos.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const requestedUrls = [];
globalThis.fetch = async (url) => {
  requestedUrls.push(String(url));
  return new Response(Buffer.from(input.gzBase64, "base64"), { status: 200 });
};

const idx = await loadMedsShard("index", input.manifest, { baseUrl: "https://example.test/meds" });
let missingError = "";
try {
  await loadMedsShard("Z", input.manifest, { baseUrl: "https://example.test/meds" });
} catch (err) {
  missingError = err instanceof Error ? err.message : String(err);
}
const badManifest = {
  ...input.manifest,
  index: { ...input.manifest.index, sha256: "0".repeat(64) },
};
let shaError = "";
try {
  await loadMedsShard("index", badManifest, { baseUrl: "https://example.test/meds" });
} catch (err) {
  shaError = err instanceof Error ? err.message : String(err);
}
console.log(JSON.stringify({ items: idx.items, requestedUrls, missingError, shaError }));
"""
    js = _run_node(
        script,
        {"manifest": manifest, "gzBase64": base64.b64encode(gz_bytes).decode("ascii")},
    )
    assert js["items"] == _MED_INDEX
    assert js["requestedUrls"] == [
        "https://example.test/meds/meds-index.json.gz",
        "https://example.test/meds/meds-index.json.gz",
    ]
    assert js["missingError"] == "Shard de medicamentos 'Z' ausente no manifesto."
    assert js["shaError"] == "Integridade SHA-256 inválida para meds-index.json.gz."


def test_webmcp_lazy_loads_meds_index_and_shards_and_boot_skips_json() -> None:
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "data/meds/meds-index.json" not in app_js
    assert "runtime.cnesManifest?.ufs?.[uf]" in app_js

    index_payload = json.dumps(
        {"schema_version": 2, "snapshot_tag": "data-saude-test", "items": _MED_INDEX},
        ensure_ascii=False,
    ).encode("utf-8")
    index_gz = gzip.compress(index_payload, mtime=0)
    shard_l_gz = gzip.compress(
        json.dumps(_MED_SHARDS["L"], ensure_ascii=False).encode("utf-8"), mtime=0
    )
    manifest: dict[str, Any] = {
        "index": {
            "filename": "meds-index.json.gz",
            "count": len(_MED_INDEX),
            "sha256": hashlib.sha256(index_gz).hexdigest(),
            "size_bytes": len(index_gz),
        },
        "shards": {
            "L": {
                "filename": "meds-L.json.gz",
                "count": 1,
                "sha256": hashlib.sha256(shard_l_gz).hexdigest(),
                "size_bytes": len(shard_l_gz),
            }
        },
    }
    script = r"""
import fs from "node:fs";
import { buildWebMcpTools } from "./web/js/webmcp.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));
const fetched = [];
globalThis.fetch = async (url) => {
  const s = String(url);
  fetched.push(s);
  if (s.endsWith("/meds-index.json.gz")) {
    return new Response(Buffer.from(input.indexGzBase64, "base64"), { status: 200 });
  }
  if (s.endsWith("/meds-L.json.gz")) {
    return new Response(Buffer.from(input.shardLGzBase64, "base64"), { status: 200 });
  }
  return new Response("not found", { status: 404 });
};

const runtime = {
  paramsBundle: params,
  medsManifest: input.manifest,
  medsBaseUrl: "https://example.test/meds",
  medsIndex: [],
  medsShards: {},
};
const tools = new Map(buildWebMcpTools(runtime).map((t) => [t.name, t]));
const medResp = await tools.get("consultar_medicamento_unificado").execute({
  consulta: "losartana",
  uf: "RJ",
});
const cmedWarmResp = await tools.get("auditar_preco_cmed").execute({
  consulta: "losartana",
  uf: "SP",
  preco_cobrado: "20.00",
});

const prevFetch = globalThis.fetch;
const overrideFetched = [];
const overrideRuntime = {
  paramsBundle: params,
  medsManifest: input.manifest,
  medsBaseUrl: "https://example.test/meds",
  medsIndex: [],
  medsShards: {},
};
globalThis.fetch = async (url) => {
  overrideFetched.push(String(url));
  return prevFetch(url);
};
const overrideTools = new Map(buildWebMcpTools(overrideRuntime).map((t) => [t.name, t]));
const cmedOverrideResp = await overrideTools.get("auditar_preco_cmed").execute({
  consulta: "losartana",
  uf: "SP",
  preco_cobrado: "20.00",
  pmc_teto_override: "18.00",
});

console.log(JSON.stringify({
  fetched,
  medResp,
  cmedWarmResp,
  overrideFetched,
  cmedOverrideResp,
  indexLen: runtime.medsIndex.length,
  hasShardL: Boolean(runtime.medsShards.L),
}));
"""
    payload = {
        "manifest": manifest,
        "indexGzBase64": base64.b64encode(index_gz).decode("ascii"),
        "shardLGzBase64": base64.b64encode(shard_l_gz).decode("ascii"),
    }
    js = _run_node(script, payload)
    assert js["fetched"] == [
        "https://example.test/meds/meds-index.json.gz",
        "https://example.test/meds/meds-L.json.gz",
    ]
    assert js["medResp"]["ok"] is True
    assert js["medResp"]["resultado"]["total_encontrados"] == 1
    assert js["medResp"]["resultado"]["resultados"][0]["pmc_uf_brl"] == "R$ 17,72"
    assert js["cmedWarmResp"]["ok"] is True
    assert js["cmedWarmResp"]["resultado"]["status"] == "acima_do_teto"
    assert js["overrideFetched"] == []
    assert js["cmedOverrideResp"]["ok"] is True
    assert js["cmedOverrideResp"]["resultado"]["status"] == "acima_do_teto"
    assert js["cmedOverrideResp"]["resultado"]["teto_cmed_brl"] == "R$ 18,00"
    assert js["indexLen"] == 1
    assert js["hasShardL"] is True

    cold_script = r"""
import fs from "node:fs";
import { buildWebMcpTools } from "./web/js/webmcp.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));
const fetched = [];
globalThis.fetch = async (url) => {
  const s = String(url);
  fetched.push(s);
  if (s.endsWith("/meds-index.json.gz")) {
    return new Response(Buffer.from(input.indexGzBase64, "base64"), { status: 200 });
  }
  if (s.endsWith("/meds-L.json.gz")) {
    return new Response(Buffer.from(input.shardLGzBase64, "base64"), { status: 200 });
  }
  return new Response("not found", { status: 404 });
};
const coldRuntime = {
  paramsBundle: params,
  medsManifest: input.manifest,
  medsBaseUrl: "https://example.test/meds",
  medsIndex: [],
  medsShards: {},
};
const coldTools = new Map(buildWebMcpTools(coldRuntime).map((t) => [t.name, t]));
const cmedColdResp = await coldTools.get("auditar_preco_cmed").execute({
  consulta: "losartana",
  uf: "SP",
  preco_cobrado: "20.00",
  pmc_teto_override: "   ",
});
console.log(JSON.stringify({
  fetched,
  cmedColdResp,
  coldIndexLen: coldRuntime.medsIndex.length,
  coldHasShardL: Boolean(coldRuntime.medsShards.L),
}));
"""
    cold_js = _run_node(cold_script, payload)
    assert cold_js["fetched"] == [
        "https://example.test/meds/meds-index.json.gz",
        "https://example.test/meds/meds-L.json.gz",
    ]
    assert cold_js["cmedColdResp"]["ok"] is True
    assert cold_js["cmedColdResp"]["resultado"]["status"] == "acima_do_teto"
    assert cold_js["coldIndexLen"] == 1
    assert cold_js["coldHasShardL"] is True


def test_shard_loaders_normalize_cache_key_and_validate_sha256() -> None:
    meds_gz = gzip.compress(
        json.dumps(_MED_SHARDS["L"], ensure_ascii=False).encode("utf-8"), mtime=0
    )
    cnes_gz = gzip.compress(json.dumps(_CNES_SHARD_PI, ensure_ascii=False).encode("utf-8"), mtime=0)
    pfpb_gz = gzip.compress(json.dumps(_PFPB_SHARD_PI, ensure_ascii=False).encode("utf-8"), mtime=0)
    meds_sha = hashlib.sha256(meds_gz).hexdigest()
    cnes_sha = hashlib.sha256(cnes_gz).hexdigest()
    pfpb_sha = hashlib.sha256(pfpb_gz).hexdigest()

    script = r"""
import fs from "node:fs";
import { loadMedsShard } from "./web/js/medicamentos.js";
import { loadCnesUf } from "./web/js/cnes.js";
import { loadPfpbShard } from "./web/js/sus.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const cacheEvents = [];
const store = new Map();
globalThis.caches = {
  async open(name) {
    return {
      async match(key) {
        cacheEvents.push({ op: "match", name, key: String(key) });
        return store.get(`${name}::${key}`) || undefined;
      },
      async put(key, resp) {
        cacheEvents.push({ op: "put", name, key: String(key) });
        store.set(`${name}::${key}`, resp);
      },
      async delete(key) {
        cacheEvents.push({ op: "delete", name, key: String(key) });
        store.delete(`${name}::${key}`);
      },
    };
  },
};

globalThis.fetch = async (url) => {
  const s = String(url);
  if (s.endsWith("/meds-L.json.gz")) {
    return new Response(Buffer.from(input.medsGzBase64, "base64"), { status: 200 });
  }
  if (s.endsWith("/cnes-PI.json.gz")) {
    return new Response(Buffer.from(input.cnesGzBase64, "base64"), { status: 200 });
  }
  if (s.endsWith("/pfpb-PI.json.gz")) {
    return new Response(Buffer.from(input.pfpbGzBase64, "base64"), { status: 200 });
  }
  return new Response("not found", { status: 404 });
};

await loadMedsShard(
  "L",
  { shards: { L: { filename: "meds-L.json.gz", sha256: input.medsSha.toUpperCase() } } },
  { baseUrl: "https://example.test/sub/data/meds/" },
);
await loadCnesUf(
  "PI",
  { ufs: { PI: { filename: "cnes-PI.json.gz", sha256: input.cnesSha.toUpperCase() } } },
  { baseUrl: "https://example.test/sub/data/cnes/" },
);
await loadPfpbShard(
  "PI",
  { ufs: { PI: { filename: "pfpb-PI.json.gz", sha256: input.pfpbSha.toUpperCase() } } },
  { baseUrl: "https://example.test/sub/data/pfpb/" },
);

const errors = {};
const checkErr = async (label, fn) => {
  try {
    await fn();
    errors[label] = "";
  } catch (err) {
    errors[label] = err instanceof Error ? err.message : String(err);
  }
};
await checkErr("medsBadSha", () =>
  loadMedsShard("L", { shards: { L: { filename: "meds-L.json.gz", sha256: "not-a-sha" } } }),
);
await checkErr("medsDotFile", () =>
  loadMedsShard("L", { shards: { L: { filename: ".hidden.json.gz", sha256: input.medsSha } } }),
);
await checkErr("cnesBadSha", () =>
  loadCnesUf("PI", { ufs: { PI: { filename: "cnes-PI.json.gz", sha256: "not-a-sha" } } }),
);
await checkErr("cnesDotFile", () =>
  loadCnesUf("PI", { ufs: { PI: { filename: ".hidden.json.gz", sha256: input.cnesSha } } }),
);
console.log(JSON.stringify({ cacheEvents, errors }));
"""
    js = _run_node(
        script,
        {
            "medsGzBase64": base64.b64encode(meds_gz).decode("ascii"),
            "cnesGzBase64": base64.b64encode(cnes_gz).decode("ascii"),
            "pfpbGzBase64": base64.b64encode(pfpb_gz).decode("ascii"),
            "medsSha": meds_sha,
            "cnesSha": cnes_sha,
            "pfpbSha": pfpb_sha,
        },
    )
    expected_keys = {
        f"https://example.test/sub/data/meds/meds-L.json.gz?sha={meds_sha}",
        f"https://example.test/sub/data/cnes/cnes-PI.json.gz?sha={cnes_sha}",
        f"https://example.test/sub/data/pfpb/pfpb-PI.json.gz?sha={pfpb_sha}",
    }
    assert {ev["key"] for ev in js["cacheEvents"]} == expected_keys
    assert all(not ev["key"].startswith("./") for ev in js["cacheEvents"])
    assert js["errors"]["medsBadSha"] == "Hash SHA-256 inválido para shard 'meds-L.json.gz'."
    assert js["errors"]["medsDotFile"] == "Nome de shard inválido no manifesto: '.hidden.json.gz'."
    assert js["errors"]["cnesBadSha"] == "Hash SHA-256 inválido para shard CNES 'cnes-PI.json.gz'."
    assert (
        js["errors"]["cnesDotFile"]
        == "Nome de shard CNES inválido no manifesto: '.hidden.json.gz'."
    )


def test_sw_activate_preserves_shard_caches() -> None:
    sw_text = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")
    match = re.search(r'const\s+CACHE_NAME\s*=\s*"([^"]+)"', sw_text)
    assert match is not None
    current_cache = match.group(1)

    script = r"""
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const listeners = {};
const deleted = [];
const existingCaches = [
  "saude-br-v0.3.0-old",
  input.currentCache,
  "saude-br-meds-shards-v1",
  "saude-br-cnes-shards-v1",
  "saude-br-pfpb-shards-v1",
  "saude-br-ans-rol-v1",
  "saude-br-ans-operadoras-v1",
  "outro-app-v1",
];
let claimed = false;
const selfObj = {
  addEventListener(name, fn) {
    listeners[name] = fn;
  },
  clients: {
    async claim() {
      claimed = true;
    },
  },
  skipWaiting: async () => {},
  importScripts(rel) {
    const abs = path.resolve("./web", rel);
    const code = fs.readFileSync(abs, "utf8");
    vm.runInContext(code, ctx, { filename: abs });
  },
};
selfObj.self = selfObj;
const ctx = vm.createContext({
  self: selfObj,
  importScripts: selfObj.importScripts.bind(selfObj),
  caches: {
    async keys() {
      return [...existingCaches];
    },
    async delete(k) {
      deleted.push(k);
      return true;
    },
  },
  Set,
  Promise,
  Array,
  Object,
  String,
  Boolean,
  Error,
});
const swCode = fs.readFileSync("./web/sw.js", "utf8");
vm.runInContext(swCode, ctx, { filename: "web/sw.js" });
let waitPromise = null;
listeners.activate({
  waitUntil(p) {
    waitPromise = p;
  },
});
await waitPromise;
const kept = existingCaches.filter((k) => !deleted.includes(k));
console.log(JSON.stringify({ deleted, kept, claimed }));
"""
    js = _run_node(script, {"currentCache": current_cache})
    assert js["claimed"] is True
    assert js["deleted"] == ["saude-br-v0.3.0-old"]
    assert js["kept"] == [
        current_cache,
        "saude-br-meds-shards-v1",
        "saude-br-cnes-shards-v1",
        "saude-br-pfpb-shards-v1",
        "saude-br-ans-rol-v1",
        "saude-br-ans-operadoras-v1",
        "outro-app-v1",
    ]


def test_python_js_parity_faixas_etarias_ans() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "rn563_regular": {
            "valores_faixas": [
                "200.00",
                "240.00",
                "280.00",
                "320.00",
                "370.00",
                "430.00",
                "500.00",
                "650.00",
                "900.00",
                "1200.00",
            ]
        },
        "rn563_geom_only": {
            "valores_faixas": [
                "200.00",
                "230.00",
                "260.00",
                "290.00",
                "320.00",
                "360.00",
                "400.00",
                "550.00",
                "750.00",
                "1000.00",
            ]
        },
        "rn563_exact_cent_6x": {
            "valores_faixas": [
                "200.00",
                "240.00",
                "280.00",
                "320.00",
                "370.00",
                "430.00",
                "500.00",
                "650.00",
                "900.00",
                "1200.01",
            ]
        },
        "rn563_mid_nonmono_60": {
            "valores_faixas": [
                "200.00",
                "240.00",
                "280.00",
                "320.00",
                "300.00",
                "430.00",
                "500.00",
                "650.00",
                "900.00",
                "1400.00",
            ],
            "faixa_atual_indice": 5,
            "idade_beneficiario": 62,
            "reajuste_por_idade_aplicado": True,
        },
        "rn563_rounding_half_up": {
            "valores_faixas": [
                "200.555",
                "240.00",
                "280.00",
                "320.00",
                "370.00",
                "430.00",
                "500.125",
                "650.00",
                "900.00",
                "1203.33",
            ]
        },
        "consu6_regular": {
            "regime": "consu6_7_faixas",
            "valores_faixas": [
                "300.00",
                "420.00",
                "550.00",
                "700.00",
                "950.00",
                "1300.00",
                "1800.00",
            ],
        },
        "rn563_subcent_geom_floor": {
            "valores_faixas": [
                "300.00",
                "330.00",
                "360.00",
                "390.00",
                "425.00",
                "460.00",
                "500.01",
                "600.00",
                "710.00",
                "833.37",
            ]
        },
        "consu6_age_60_boundary": {
            "regime": "consu6_7_faixas",
            "valores_faixas": [
                "300.00",
                "420.00",
                "550.00",
                "700.00",
                "950.00",
                "1300.00",
                "1800.00",
            ],
            "idade_beneficiario": 60,
            "reajuste_por_idade_aplicado": True,
            "anos_no_plano_pre2004": 12,
        },
        "consu6_violation_60_15y": {
            "regime": "consu6_7_faixas",
            "valores_faixas": [
                "300.00",
                "420.00",
                "550.00",
                "700.00",
                "950.00",
                "1300.00",
                "1950.00",
            ],
            "idade_beneficiario": 65,
            "reajuste_por_idade_aplicado": True,
            "anos_no_plano_pre2004": 15,
        },
    }

    script = r"""
import fs from "node:fs";
import { auditarFaixasEtariasAns } from "./web/js/ans.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = auditarFaixasEtariasAns(payload, params);
}
const badInputs = [
  { valores_faixas: ["200.00"] },
  { regime: "consu6_7_faixas", valores_faixas: ["100.00", "200.00"] },
  { regime: "invalido", valores_faixas: ["100.00"] },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, faixa_atual_indice: 11 },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, cpf: "123.456.789-01" },
  {
    valores_faixas: ["0.001", ...input.scenarios.rn563_regular.valores_faixas.slice(1)],
  },
  {
    valores_faixas: ["0.00", ...input.scenarios.rn563_regular.valores_faixas.slice(1)],
  },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, faixa_atual_indice: [] },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, faixa_atual_indice: [10] },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, idade_beneficiario: {} },
  { valores_faixas: input.scenarios.rn563_regular.valores_faixas, anos_no_plano_pre2004: [12] },
  {
    valores_faixas: input.scenarios.rn563_regular.valores_faixas,
    reajuste_por_idade_aplicado: "false",
  },
];
const allBadThrew = badInputs.every((bad) => {
  try {
    auditarFaixasEtariasAns(bad, params);
    return false;
  } catch {
    return true;
  }
});
console.log(JSON.stringify({ results, allBadThrew }));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["allBadThrew"] is True

    compare_keys = (
        "status",
        "regime",
        "razao_ultima_primeira",
        "limite_razao_ultima_primeira",
        "variacao_1a_7a_pct",
        "variacao_7a_10a_pct",
        "teto_ultima_faixa_brl",
        "excesso_mensal_estimado_brl",
        "excesso_anual_estimado_brl",
        "violacoes_detectadas",
        "resumo",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )
        assert js_res["tabela_faixas"] == py_dump["tabela_faixas"], f"{name}.tabela_faixas mismatch"


def test_python_js_parity_ans_manutencao() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "demitido_19m": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 19,
            "dias_desde_comunicacao_empregador": 10,
        },
        "demitido_20m": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 20,
            "dias_desde_comunicacao_empregador": 30,
        },
        "demitido_expirado": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 36,
            "dias_desde_comunicacao_empregador": 31,
        },
        "demitido_sem_comunicacao": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 120,
            "houve_comunicacao_inequivoca": False,
        },
        "demitido_justa_causa": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_justa_causa",
            "meses_contribuicao_titular": 48,
        },
        "demitido_tema_989": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 48,
            "contribuicao_apenas_coparticipacao_ou_franquia": True,
        },
        "demitido_novo_emprego": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 48,
            "admitido_novo_emprego_com_plano": True,
        },
        "demitido_sem_integral": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "demissao_sem_justa_causa",
            "meses_contribuicao_titular": 36,
            "assume_pagamento_integral": False,
        },
        "aposentado_119m": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "aposentadoria",
            "meses_contribuicao_titular": 119,
        },
        "aposentado_120m_vitalicio": {
            "modo": "demitido_aposentado",
            "tipo_desligamento": "aposentadoria",
            "meses_contribuicao_titular": 120,
        },
        "inadimplencia_60d_ind": {
            "modo": "inadimplencia_rescisao",
            "tipo_contrato_rescisao": "individual_familiar",
            "dias_inadimplencia_ultimos_12m": 60,
            "notificacao_previa_valida": True,
            "notificacao_ate_50_dia": True,
        },
        "inadimplencia_60d_col": {
            "modo": "inadimplencia_rescisao",
            "tipo_contrato_rescisao": "coletivo_adesao",
            "dias_inadimplencia_ultimos_12m": 60,
        },
        "inadimplencia_61d_sem_notif": {
            "modo": "inadimplencia_rescisao",
            "tipo_contrato_rescisao": "individual_familiar",
            "dias_inadimplencia_ultimos_12m": 61,
            "notificacao_previa_valida": False,
            "notificacao_ate_50_dia": False,
        },
        "inadimplencia_61d_regular": {
            "modo": "inadimplencia_rescisao",
            "tipo_contrato_rescisao": "individual_familiar",
            "dias_inadimplencia_ultimos_12m": 61,
            "notificacao_previa_valida": True,
            "notificacao_ate_50_dia": True,
        },
        "inadimplencia_tema_1082": {
            "modo": "inadimplencia_rescisao",
            "tipo_contrato_rescisao": "coletivo_empresarial",
            "dias_inadimplencia_ultimos_12m": 90,
            "notificacao_previa_valida": True,
            "notificacao_ate_50_dia": True,
            "em_internacao_ou_tratamento_doenca_grave": True,
        },
        "cancelamento_regular": {
            "modo": "cancelamento_pedido",
            "canal_solicitacao": "digital",
            "operadora_emitiu_comprovante": True,
            "operadora_condicionou_a_quitacao": False,
        },
        "cancelamento_abusivo": {
            "modo": "cancelamento_pedido",
            "canal_solicitacao": "presencial",
            "operadora_emitiu_comprovante": False,
            "operadora_condicionou_a_quitacao": True,
        },
    }

    script = r"""
import fs from "node:fs";
import { avaliarManutencaoRescisaoAns } from "./web/js/ans.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarManutencaoRescisaoAns(payload, params);
}
const badInputs = [
  { modo: "invalido" },
  { modo: ["cancelamento_pedido"] },
  { modo: null },
  { tipo_desligamento: "invalido" },
  { tipo_contrato_rescisao: "invalido" },
  { canal_solicitacao: "invalido" },
  { meses_contribuicao_titular: -1 },
  { meses_contribuicao_titular: 721 },
  { dias_inadimplencia_ultimos_12m: 366 },
  { assume_pagamento_integral: "false" },
  { assume_pagamento_integral: null },
  { contribuicao_apenas_coparticipacao_ou_franquia: "false" },
  { contribuicao_apenas_coparticipacao_ou_franquia: 1 },
  { houve_comunicacao_inequivoca: "true" },
  { admitido_novo_emprego_com_plano: [] },
  { notificacao_previa_valida: {} },
  { notificacao_ate_50_dia: null },
  { em_internacao_ou_tratamento_doenca_grave: "false" },
  { operadora_emitiu_comprovante: "false" },
  { operadora_condicionou_a_quitacao: null },
  { cpf: "123.456.789-01" },
];
const allBadThrew = badInputs.every((bad) => {
  try {
    avaliarManutencaoRescisaoAns(bad, params);
    return false;
  } catch {
    return true;
  }
});
console.log(JSON.stringify({ results, allBadThrew }));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["allBadThrew"] is True

    compare_keys = (
        "status",
        "modo",
        "elegivel_ou_regular",
        "tempo_permanencia_meses",
        "permanencia_vitalicia",
        "prazo_opcao_dias",
        "dias_restantes_opcao",
        "alertas",
        "criterios_atendidos",
        "pendencias",
        "resumo",
        "prazos_legais",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_manutencao_rescisao_ans(
            AvaliarManutencaoRescisaoAnsInput.model_validate(payload)
        )
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )


def test_python_js_parity_ans_dependentes_urgencia() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "rn_29d_com_data": {
            "modo": "inclusao_recem_nascido",
            "data_evento_parto_ou_adocao": "2026-10-01",
            "dias_desde_evento": 29,
            "possui_segmentacao_hospitalar_obstetricia": True,
            "carencia_parto_titular_cumprida": True,
        },
        "rn_30d_leap_year": {
            "modo": "inclusao_recem_nascido",
            "data_evento_parto_ou_adocao": "2028-02-01",
            "dias_desde_evento": 30,
        },
        "rn_31d_expirado": {
            "modo": "inclusao_recem_nascido",
            "dias_desde_evento": 31,
            "possui_segmentacao_hospitalar_obstetricia": True,
            "carencia_parto_titular_cumprida": True,
        },
        "rn_sem_obstetricia": {
            "modo": "inclusao_recem_nascido",
            "dias_desde_evento": 5,
            "possui_segmentacao_hospitalar_obstetricia": False,
        },
        "rn_sem_carencia_parto": {
            "modo": "inclusao_recem_nascido",
            "dias_desde_evento": 10,
            "possui_segmentacao_hospitalar_obstetricia": True,
            "carencia_parto_titular_cumprida": False,
        },
        "adotivo_11a_30d": {
            "modo": "inclusao_filho_adotivo",
            "data_evento_parto_ou_adocao": "2026-10-15",
            "dias_desde_evento": 30,
            "idade_filho_adotivo_anos": 11,
        },
        "adotivo_12a": {
            "modo": "inclusao_filho_adotivo",
            "dias_desde_evento": 5,
            "idade_filho_adotivo_anos": 12,
        },
        "adotivo_31d": {
            "modo": "inclusao_filho_adotivo",
            "dias_desde_evento": 31,
            "idade_filho_adotivo_anos": 8,
        },
        "adotivo_idade_none": {
            "modo": "inclusao_filho_adotivo",
            "dias_desde_evento": 10,
            "idade_filho_adotivo_anos": None,
        },
        "adotivo_idade_none_31d": {
            "modo": "inclusao_filho_adotivo",
            "dias_desde_evento": 31,
            "idade_filho_adotivo_anos": None,
        },
        "urgencia_23h": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 23,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "acidente_pessoal",
        },
        "urgencia_dias_sem_horas": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 0,
            "dias_desde_contratacao": 30,
            "em_carencia_geral_ou_cpt": False,
        },
        "urgencia_dias_1_cpt": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 0,
            "dias_desde_contratacao": 1,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "acidente_pessoal",
            "possui_segmentacao_hospitalar": True,
        },
        "urgencia_acidente_hosp": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 24,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "acidente_pessoal",
            "possui_segmentacao_hospitalar": True,
        },
        "urgencia_acidente_hosp_negado": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 36,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "acidente_pessoal",
            "possui_segmentacao_hospitalar": True,
            "operadora_limitou_12h_ou_negou": True,
        },
        "urgencia_acidente_amb": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 48,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "acidente_pessoal",
            "possui_segmentacao_hospitalar": False,
            "operadora_limitou_12h_ou_negou": True,
        },
        "urgencia_gestacional_hosp": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 72,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "complicacao_gestacional",
            "possui_segmentacao_hospitalar": True,
            "possui_segmentacao_hospitalar_obstetricia": True,
        },
        "urgencia_gestacional_sem_obst": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 72,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "complicacao_gestacional",
            "possui_segmentacao_hospitalar": True,
            "possui_segmentacao_hospitalar_obstetricia": False,
        },
        "urgencia_gestacional_sem_obst_negado": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 72,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "complicacao_gestacional",
            "possui_segmentacao_hospitalar": True,
            "possui_segmentacao_hospitalar_obstetricia": False,
            "operadora_limitou_12h_ou_negou": True,
        },
        "urgencia_geral_cpt": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 48,
            "em_carencia_geral_ou_cpt": True,
            "motivo_urgencia": "urgencia_emergencia_geral",
            "operadora_limitou_12h_ou_negou": True,
        },
        "urgencia_fora_carencia_ok": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 5000,
            "dias_desde_contratacao": 200,
            "em_carencia_geral_ou_cpt": False,
        },
        "urgencia_fora_carencia_negado": {
            "modo": "urgencia_em_carencia_cpt",
            "horas_desde_contratacao": 5000,
            "dias_desde_contratacao": 200,
            "em_carencia_geral_ou_cpt": False,
            "operadora_limitou_12h_ou_negou": True,
        },
    }

    script = r"""
import fs from "node:fs";
import { avaliarRnEUrgenciaCarenciaAns } from "./web/js/ans.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarRnEUrgenciaCarenciaAns(payload, params);
}
const comp2027 = avaliarRnEUrgenciaCarenciaAns({ dias_desde_evento: 10 }, params, "2027-01");
const customParams = structuredClone(params);
customParams.parametros["2026-10"].ans.dependentes_urgencia.cobertura_rn_pos_parto_dias = 15;
customParams.parametros["2026-10"].ans.dependentes_urgencia.inclusao_rn_prazo_dias = 30;
const rnSplitDeadlines = avaliarRnEUrgenciaCarenciaAns(
  {
    modo: "inclusao_recem_nascido",
    data_evento_parto_ou_adocao: "2026-10-01",
    dias_desde_evento: 10,
  },
  customParams,
  "2026-10",
);
const badInputs = [
  { modo: "invalido" },
  { modo: 123 },
  { motivo_urgencia: "invalido" },
  { dias_desde_evento: -1 },
  { dias_desde_evento: 3651 },
  { dias_desde_evento: [10] },
  { dias_desde_evento: 10.5 },
  { dias_desde_evento: "" },
  { dias_desde_evento: true },
  { idade_filho_adotivo_anos: 18 },
  { horas_desde_contratacao: 20001 },
  { possui_segmentacao_hospitalar_obstetricia: "false" },
  { carencia_parto_titular_cumprida: 0 },
  { em_carencia_geral_ou_cpt: "true" },
  { operadora_limitou_12h_ou_negou: "false" },
  { data_evento_parto_ou_adocao: "2026-02-30" },
  { data_evento_parto_ou_adocao: "" },
  { data_evento_parto_ou_adocao: 20261001 },
  { data_nascimento: "2026-10-01" },
  { cpf: "123.456.789-01" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    avaliarRnEUrgenciaCarenciaAns(bad, params);
    badNotThrown.push(bad);
  } catch {
    // esperado
  }
}
console.log(JSON.stringify({ results, comp2027, rnSplitDeadlines, badNotThrown }));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"

    compare_keys = (
        "status",
        "modo",
        "direito_configurado",
        "prazo_limite_dias",
        "dias_restantes_ou_excedidos",
        "data_limite_iso",
        "cobertura_integral_obrigatoria",
        "limite_ambulatorial_horas",
        "obrigacao_remocao_segura_sus",
        "criterios_atendidos",
        "alertas",
        "pendencias",
        "resumo",
        "prazos_legais",
        "versao_parametros",
        "provisional",
        "canais_emergencia",
        "aviso_legal",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_rn_e_urgencia_carencia_ans(
            AvaliarRnUrgenciaCarenciaAnsInput.model_validate(payload)
        )
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )

    py_2027 = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(dias_desde_evento=10),
        competencia="2027-01",
    ).model_dump(mode="json")
    for key in ("versao_parametros", "provisional", "canais_emergencia", "aviso_legal"):
        assert js["comp2027"][key] == py_2027[key], f"comp2027.{key} mismatch"

    assert js["rnSplitDeadlines"]["prazos_legais"][0]["data_limite"] == "2026-10-16"
    assert js["rnSplitDeadlines"]["prazos_legais"][1]["data_limite"] == "2026-10-31"


def test_ans_reembolso_rede_python_js_parity() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "reemb_integral_rn566_30d": {
            "modo": "reembolso",
            "motivo_reembolso": "indisponibilidade_rede_rn566",
            "valor_pago_brl": "450.50",
            "dias_corridos_desde_protocolo": 30,
        },
        "reemb_integral_urgencia_31d": {
            "modo": "reembolso",
            "motivo_reembolso": "urgencia_emergencia_sem_rede",
            "valor_pago_brl": "1234.56",
            "dias_corridos_desde_protocolo": 31,
        },
        "reemb_integral_sem_valor": {
            "modo": "reembolso",
            "motivo_reembolso": "indisponibilidade_rede_rn566",
            "dias_corridos_desde_protocolo": 5,
        },
        "reemb_livre_capped_half_up": {
            "modo": "reembolso",
            "motivo_reembolso": "livre_escolha_contratual",
            "valor_unidade_servico_brl": "0.555",
            "multiplo_reembolso": "2.5",
            "quantidade_us": "10",
            "valor_pago_brl": "50.00",
            "dias_corridos_desde_protocolo": 15,
        },
        "reemb_livre_below_cap": {
            "modo": "reembolso",
            "motivo_reembolso": "livre_escolha_contratual",
            "valor_unidade_servico_brl": "1.25",
            "multiplo_reembolso": "4",
            "quantidade_us": "40",
            "valor_pago_brl": "150.00",
            "dias_corridos_desde_protocolo": 30,
        },
        "reemb_livre_sem_valor_pago": {
            "modo": "reembolso",
            "motivo_reembolso": "livre_escolha_contratual",
            "valor_unidade_servico_brl": "1.20",
            "multiplo_reembolso": "3",
            "quantidade_us": "25",
        },
        "reemb_livre_sem_tabela": {
            "modo": "reembolso",
            "motivo_reembolso": "livre_escolha_contratual",
            "valor_pago_brl": "200.00",
        },
        "reemb_livre_atrasado": {
            "modo": "reembolso",
            "motivo_reembolso": "livre_escolha_contratual",
            "valor_unidade_servico_brl": "1.00",
            "multiplo_reembolso": "2",
            "quantidade_us": "50",
            "valor_pago_brl": "120.00",
            "dias_corridos_desde_protocolo": 31,
        },
        "copart_99_99": {
            "modo": "coparticipacao_franquia",
            "valor_procedimento_brl": "100.00",
            "valor_coparticipacao_cobrado_brl": "99.99",
        },
        "copart_99_995_round_up_not_integral": {
            "modo": "coparticipacao_franquia",
            "valor_procedimento_brl": "100.00",
            "valor_coparticipacao_cobrado_brl": "99.995",
        },
        "copart_100_integral": {
            "modo": "coparticipacao_franquia",
            "valor_procedimento_brl": "100.00",
            "valor_coparticipacao_cobrado_brl": "100.00",
        },
        "copart_acima_100_zero_e_alertas": {
            "modo": "coparticipacao_franquia",
            "valor_procedimento_brl": "1000.00",
            "valor_coparticipacao_cobrado_brl": "1250.00",
            "possui_teto_contratual_claro": False,
            "internacao_cobranca_percentual": True,
        },
        "copart_zero": {
            "modo": "coparticipacao_franquia",
            "valor_procedimento_brl": "100.00",
            "valor_coparticipacao_cobrado_brl": "0",
        },
        "copart_sem_valores": {
            "modo": "coparticipacao_franquia",
        },
        "descred_regular_180d": {
            "modo": "descredenciamento_hospitalar",
            "dias_aviso_previo_operadora": 30,
            "dias_desde_descredenciamento": 180,
        },
        "descred_expirado_181d": {
            "modo": "descredenciamento_hospitalar",
            "dias_aviso_previo_operadora": 30,
            "dias_desde_descredenciamento": 181,
        },
        "descred_aviso_29d_sem_subst": {
            "modo": "descredenciamento_hospitalar",
            "dias_aviso_previo_operadora": 29,
            "substituto_equivalente_informado": False,
            "substituto_mesmo_municipio_ou_limitrofe": False,
            "dias_desde_descredenciamento": 10,
        },
        "descred_internado": {
            "modo": "descredenciamento_hospitalar",
            "dias_aviso_previo_operadora": 30,
            "beneficiario_internado_no_hospital": True,
            "dias_desde_descredenciamento": 5,
        },
    }

    script = r"""
import fs from "node:fs";
import { avaliarReembolsoEDescredenciamentoAns } from "./web/js/ans.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarReembolsoEDescredenciamentoAns(payload, params);
}

const badInputs = [
  null,
  [],
  { modo: "invalido" },
  { modo: 123 },
  { motivo_reembolso: "invalido" },
  { valor_pago_brl: 0 },
  { valor_pago_brl: "0" },
  { valor_pago_brl: "-10.00" },
  { valor_pago_brl: 10.5 },
  { valor_pago_brl: Number.NaN },
  { valor_pago_brl: Number.POSITIVE_INFINITY },
  { valor_pago_brl: true },
  { valor_pago_brl: [10] },
  { valor_pago_brl: {} },
  { valor_pago_brl: "" },
  { valor_pago_brl: "10abc" },
  { valor_pago_brl: "1.2.3" },
  { valor_pago_brl: "1,234.56" },
  { valor_pago_brl: "150." },
  { valor_unidade_servico_brl: "150," },
  { valor_coparticipacao_cobrado_brl: "-0.01" },
  { dias_corridos_desde_protocolo: -1 },
  { dias_corridos_desde_protocolo: 3651 },
  { dias_corridos_desde_protocolo: [10] },
  { dias_corridos_desde_protocolo: 10.5 },
  { dias_corridos_desde_protocolo: "" },
  { dias_corridos_desde_protocolo: true },
  { dias_aviso_previo_operadora: -1 },
  { dias_desde_descredenciamento: 3651 },
  { possui_teto_contratual_claro: "false" },
  { internacao_cobranca_percentual: "true" },
  { substituto_equivalente_informado: 0 },
  { substituto_mesmo_municipio_ou_limitrofe: "false" },
  { beneficiario_internado_no_hospital: 1 },
  { cpf: "123.456.789-01" },
  { data_nascimento: "2026-10-01" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    avaliarReembolsoEDescredenciamentoAns(bad, params);
    badNotThrown.push(bad);
  } catch {
    // esperado
  }
}
console.log(JSON.stringify({ results, badNotThrown }));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"

    compare_keys = (
        "status",
        "modo",
        "regular",
        "valor_reembolso_estimado_brl",
        "diferenca_nao_reembolsada_brl",
        "percentual_coparticipacao",
        "prazo_reembolso_excedido",
        "portabilidade_especial_rn585_disponivel",
        "dias_restantes_portabilidade_rn585",
        "criterios_atendidos",
        "alertas",
        "pendencias",
        "resumo",
        "prazos_legais",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_reembolso_descredenciamento_ans(
            AvaliarReembolsoDescredenciamentoAnsInput.model_validate(payload)
        )
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )


def test_python_js_parity_tfd_sus() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "neg_zero": {"distancia_km": "-0"},
        "neg_zero_dec": {"distancia_km": "-0.00"},
        "zero": {"distancia_km": "0"},
        "abaixo_49_99": {"distancia_km": "49.99"},
        "abaixo_49_999": {"distancia_km": "49.999"},
        "exato_50": {"distancia_km": "50"},
        "exato_50_00": {"distancia_km": "50.00"},
        "exato_50_000": {"distancia_km": "50.000"},
        "subcent_50_001": {"distancia_km": "50.001"},
        "acima_50_01": {"distancia_km": "50.01"},
        "acima_50_1": {"distancia_km": "50.1"},
        "acima_50_1000": {"distancia_km": "50.1000"},
        "acima_51": {"distancia_km": "51"},
        "limite_10000": {"distancia_km": "10000"},
        "regiao_metropolitana_200km": {
            "distancia_km": "200",
            "deslocamento_regiao_metropolitana": True,
            "necessita_acompanhante": True,
            "possui_justificativa_medica_acompanhante": False,
            "modal_transporte_indicado": "aereo",
        },
        "fora_regiao_metropolitana": {
            "distancia_km": "200",
            "deslocamento_regiao_metropolitana": False,
        },
        "nao_sus": {
            "distancia_km": "120",
            "atendimento_em_unidade_sus_ou_conveniada": False,
            "necessita_acompanhante": True,
            "modal_transporte_indicado": "aereo",
        },
        "meios_nao_esgotados": {
            "distancia_km": "120",
            "meios_tratamento_esgotados_municipio_origem": False,
            "necessita_acompanhante": True,
            "modal_transporte_indicado": "aereo",
        },
        "sem_agendamento": {
            "distancia_km": "85.5",
            "possui_agendamento_ou_referencia_sus": False,
            "necessita_acompanhante": True,
            "possui_justificativa_medica_acompanhante": True,
        },
        "pernoite_acomp_ok": {
            "distancia_km": "250",
            "necessita_pernoite": True,
            "necessita_acompanhante": True,
            "possui_justificativa_medica_acompanhante": True,
            "modal_transporte_indicado": "fluvial",
        },
        "aereo_acomp_sem_just": {
            "distancia_km": "600",
            "necessita_acompanhante": True,
            "possui_justificativa_medica_acompanhante": False,
            "modal_transporte_indicado": "aereo",
        },
        "just_sem_flag_acomp": {
            "distancia_km": "90",
            "necessita_acompanhante": False,
            "possui_justificativa_medica_acompanhante": True,
        },
    }

    script = r"""
import fs from "node:fs";
import { avaliarTfdSus } from "./web/js/sus.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarTfdSus(payload, params);
}
const res2027 = avaliarTfdSus({ distancia_km: "75" }, params, "2027-01");
const resComma = avaliarTfdSus({ distancia_km: "50,000" }, params);
const resNegZeroComma = avaliarTfdSus({ distancia_km: "-0,00" }, params);

const cloneParams = (overrides) => {
  const copy = structuredClone(params);
  copy.parametros["2026-10"].tfd = { ...copy.parametros["2026-10"].tfd, ...overrides };
  return copy;
};
const resCustom80Flex = avaliarTfdSus(
  {
    distancia_km: "80",
    meios_tratamento_esgotados_municipio_origem: false,
    atendimento_em_unidade_sus_ou_conveniada: false,
  },
  cloneParams({
    distancia_minima_km: 80,
    exige_esgotamento_meios_origem: false,
    exige_atendimento_rede_sus: false,
    ouvidoria_sus_telefone: "999",
  }),
);
const resCustom79 = avaliarTfdSus(
  { distancia_km: "79.99" },
  cloneParams({ distancia_minima_km: 80 }),
);

const badInputs = [
  null,
  [],
  {},
  { distancia_km: null },
  { distancia_km: "" },
  { distancia_km: "   " },
  { distancia_km: "-0.01" },
  { distancia_km: "10000.01" },
  { distancia_km: 10001 },
  { distancia_km: 50.01 },
  { distancia_km: Number.NaN },
  { distancia_km: Number.POSITIVE_INFINITY },
  { distancia_km: Number.NEGATIVE_INFINITY },
  { distancia_km: true },
  { distancia_km: false },
  { distancia_km: [50] },
  { distancia_km: {} },
  { distancia_km: "50abc" },
  { distancia_km: "50." },
  { distancia_km: "50," },
  { distancia_km: ".5" },
  { distancia_km: ",5" },
  { distancia_km: "1.2.3" },
  { distancia_km: "1.234,56" },
  { distancia_km: "1,234.56" },
  { distancia_km: "1_000" },
  { distancia_km: "1_0" },
  { distancia_km: "1e2" },
  { distancia_km: "5E1" },
  { distancia_km: "5000e-2" },
  { distancia_km: "\u0665\u0660" },
  { distancia_km: "\uff10" },
  { distancia_km: "80", campo_inexistente: true },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "false" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "true" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "1" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "0" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "yes" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "no" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "on" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: "off" },
  { distancia_km: "80", deslocamento_regiao_metropolitana: null },
  { distancia_km: "80", deslocamento_regiao_metropolitana: [] },
  { distancia_km: "80", deslocamento_regiao_metropolitana: 0 },
  { distancia_km: "80", deslocamento_regiao_metropolitana: 1 },
  { distancia_km: "80", deslocamento_regiao_metropolitana: {} },
  { distancia_km: "80", meios_tratamento_esgotados_municipio_origem: "false" },
  { distancia_km: "80", meios_tratamento_esgotados_municipio_origem: null },
  { distancia_km: "80", atendimento_em_unidade_sus_ou_conveniada: "true" },
  { distancia_km: "80", possui_agendamento_ou_referencia_sus: 0 },
  { distancia_km: "80", necessita_pernoite: "false" },
  { distancia_km: "80", necessita_acompanhante: null },
  { distancia_km: "80", possui_justificativa_medica_acompanhante: [true] },
  { distancia_km: "80", modal_transporte_indicado: "trem" },
  { distancia_km: "80", modal_transporte_indicado: null },
  { distancia_km: "80", modal_transporte_indicado: 123 },
  { distancia_km: "80", endereco: "Rua A, 10" },
  { distancia_km: "80", cns: "700123456789012" },
  { distancia_km: "80", cpf: "123.456.789-01" },
  { distancia_km: "80", cid10: "C50.9" },
  { distancia_km: "80", nome: "Maria Silva" },
  { distancia_km: "80", data_nascimento: "1990-01-01" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    avaliarTfdSus(bad, params);
    badNotThrown.push(bad);
  } catch {
    // esperado
  }
}

const missingTfd = structuredClone(params);
delete missingTfd.parametros["2026-10"].tfd;
const badBundles = [
  ["null", null],
  ["empty", {}],
  ["missing_tfd", missingTfd],
  [
    "null_tfd",
    (() => {
      const c = structuredClone(params);
      c.parametros["2026-10"].tfd = null;
      return c;
    })(),
  ],
  ["dist_null", cloneParams({ distancia_minima_km: null })],
  ["dist_false", cloneParams({ distancia_minima_km: false })],
  ["dist_true", cloneParams({ distancia_minima_km: true })],
  ["dist_empty", cloneParams({ distancia_minima_km: "" })],
  ["dist_neg", cloneParams({ distancia_minima_km: -1 })],
  ["dist_zero", cloneParams({ distancia_minima_km: 0 })],
  ["dist_obj", cloneParams({ distancia_minima_km: {} })],
  ["dist_str", cloneParams({ distancia_minima_km: "abc" })],
  ["dist_float", cloneParams({ distancia_minima_km: 50.5 })],
  ["dist_nan", cloneParams({ distancia_minima_km: Number.NaN })],
  ["dist_inf", cloneParams({ distancia_minima_km: Number.POSITIVE_INFINITY })],
  ["tel_empty", cloneParams({ ouvidoria_sus_telefone: "" })],
  ["tel_ws", cloneParams({ ouvidoria_sus_telefone: "   " })],
  ["tel_null", cloneParams({ ouvidoria_sus_telefone: null })],
  ["tel_num", cloneParams({ ouvidoria_sus_telefone: 136 })],
  ["esg_str", cloneParams({ exige_esgotamento_meios_origem: "true" })],
  ["esg_num", cloneParams({ exige_esgotamento_meios_origem: 1 })],
  ["sus_null", cloneParams({ exige_atendimento_rede_sus: null })],
];
const badBundlesNotThrown = [];
for (const [label, bundle] of badBundles) {
  try {
    avaliarTfdSus({ distancia_km: "60" }, bundle);
    badBundlesNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badBundlesNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

console.log(JSON.stringify({
  results,
  res2027,
  resComma,
  resNegZeroComma,
  resCustom80Flex,
  resCustom79,
  badNotThrown,
  badBundlesNotThrown,
}));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"
    assert js["badBundlesNotThrown"] == [], (
        f"JS aceitou paramsBundle inválido: {js['badBundlesNotThrown']!r}"
    )
    assert js["res2027"]["versao_parametros"] == "2027-01"
    assert js["res2027"]["provisional"] is True
    assert js["resComma"]["distancia_km"] == "50.00"
    assert js["resComma"]["distancia_atendida"] is True
    assert js["resComma"]["elegivel"] is True
    assert js["resNegZeroComma"]["distancia_km"] == "0.00"
    assert js["resNegZeroComma"]["distancia_atendida"] is False
    assert js["resNegZeroComma"]["elegivel"] is False
    assert js["resCustom80Flex"]["elegivel"] is True
    assert js["resCustom80Flex"]["distancia_minima_km"] == 80
    assert js["resCustom79"]["elegivel"] is False
    assert "80 km" in js["resCustom79"]["resumo"]

    compare_keys = (
        "status",
        "elegivel",
        "distancia_km",
        "distancia_minima_km",
        "distancia_atendida",
        "acompanhante_elegivel",
        "beneficios_previstos",
        "documentos_exigidos",
        "criterios_atendidos",
        "pendencias",
        "alertas",
        "resumo",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_tfd_sus(AvaliarTfdSusInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )


def test_python_js_parity_validar_receita() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "simples_fisica": {"payload": {"tipo_receita": "simples"}},
        "simples_sem_icp": {
            "payload": {
                "tipo_receita": "simples",
                "formato_receita": "digital_sem_icp_brasil",
            }
        },
        "simples_com_data": {
            "payload": {
                "tipo_receita": "simples",
                "data_emissao": "2026-10-01",
                "dias_desde_emissao": 20,
            },
            "reference_date": "2026-10-21",
        },
        "antimicro_limite_10": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "data_emissao": "2026-10-25",
                "dias_desde_emissao": 10,
            },
            "reference_date": "2026-11-04",
        },
        "antimicro_vencida_11": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "data_emissao": "2026-10-25",
                "dias_desde_emissao": 11,
            },
            "reference_date": "2026-11-05",
        },
        "antimicro_derivado_2020": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "data_emissao": "2020-01-01",
            },
            "reference_date": "2026-10-15",
        },
        "antimicro_sem_ref_com_dias": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "data_emissao": "2026-10-15",
                "dias_desde_emissao": 0,
            }
        },
        "antimicro_dez_com_ref": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "data_emissao": "2026-12-20",
            },
            "reference_date": "2026-12-22",
        },
        "c1_formato_invalido_outra_uf": {
            "payload": {
                "tipo_receita": "controle_especial_c1",
                "dias_desde_emissao": 2,
                "formato_receita": "digital_sem_icp_brasil",
                "uso_em_outra_uf": True,
            }
        },
        "antimicro_dias_null": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "dias_desde_emissao": None,
            }
        },
        "antimicro_continuo": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "uso_prolongado_ou_anticonvulsivante": True,
                "dias_desde_emissao": 3,
            }
        },
        "antimicro_sem_icp_vencida": {
            "payload": {
                "tipo_receita": "antimicrobiano",
                "dias_desde_emissao": 12,
                "formato_receita": "digital_sem_icp_brasil",
            }
        },
        "c1_padrao_30": {
            "payload": {
                "tipo_receita": "controle_especial_c1",
                "dias_desde_emissao": 30,
            }
        },
        "c1_vencida_31": {
            "payload": {
                "tipo_receita": "controle_especial_c1",
                "dias_desde_emissao": 31,
            }
        },
        "c1_anticonvulsivante_icp": {
            "payload": {
                "tipo_receita": "controle_especial_c1",
                "uso_prolongado_ou_anticonvulsivante": True,
                "formato_receita": "digital_icp_brasil",
                "uso_em_outra_uf": True,
                "data_emissao": "2026-12-10",
                "dias_desde_emissao": 5,
            },
            "reference_date": "2026-12-15",
        },
        "b_azul_fisica": {
            "payload": {
                "tipo_receita": "notificacao_b1_b2_azul",
                "dias_desde_emissao": 10,
            }
        },
        "b_azul_digital_icp": {
            "payload": {
                "tipo_receita": "notificacao_b1_b2_azul",
                "formato_receita": "digital_icp_brasil",
                "uso_em_outra_uf": True,
            }
        },
        "b_azul_sem_icp": {
            "payload": {
                "tipo_receita": "notificacao_b1_b2_azul",
                "formato_receita": "digital_sem_icp_brasil",
            }
        },
        "a_amarela_fisica": {
            "payload": {
                "tipo_receita": "notificacao_a_amarela",
                "dias_desde_emissao": 15,
            }
        },
        "a_amarela_outra_uf_vencida": {
            "payload": {
                "tipo_receita": "notificacao_a_amarela",
                "dias_desde_emissao": 40,
                "uso_em_outra_uf": True,
            }
        },
        "a_amarela_digital_icp": {
            "payload": {
                "tipo_receita": "notificacao_a_amarela",
                "formato_receita": "digital_icp_brasil",
            }
        },
        "a_amarela_sem_icp": {
            "payload": {
                "tipo_receita": "notificacao_a_amarela",
                "formato_receita": "digital_sem_icp_brasil",
            }
        },
        "retinoide_c2_fisica": {
            "payload": {
                "tipo_receita": "retinoide_c2",
                "dias_desde_emissao": 29,
            }
        },
        "retinoide_c2_digital_icp": {
            "payload": {
                "tipo_receita": "retinoide_c2",
                "formato_receita": "digital_icp_brasil",
            }
        },
        "pfpb_geral_180": {
            "payload": {
                "tipo_receita": "farmacia_popular_geral",
                "data_emissao": "2026-04-01",
                "dias_desde_emissao": 180,
            },
            "reference_date": "2026-09-28",
        },
        "pfpb_geral_181": {
            "payload": {
                "tipo_receita": "farmacia_popular_geral",
                "dias_desde_emissao": 181,
            }
        },
        "pfpb_anticoncepcional_365": {
            "payload": {
                "tipo_receita": "farmacia_popular_anticoncepcional",
                "data_emissao": "2028-02-29",
                "dias_desde_emissao": 365,
            },
            "competencia": "2026-10",
            "reference_date": "2029-02-28",
        },
        "pfpb_anticoncepcional_366": {
            "payload": {
                "tipo_receita": "farmacia_popular_anticoncepcional",
                "dias_desde_emissao": 366,
                "formato_receita": "digital_icp_brasil",
            }
        },
        "pfpb_sem_icp": {
            "payload": {
                "tipo_receita": "farmacia_popular_geral",
                "formato_receita": "digital_sem_icp_brasil",
            }
        },
        "simples_uso_prolongado_ignorado": {
            "payload": {
                "tipo_receita": "simples",
                "uso_prolongado_ou_anticonvulsivante": True,
            }
        },
        "a_amarela_uso_prolongado_ignorado": {
            "payload": {
                "tipo_receita": "notificacao_a_amarela",
                "uso_prolongado_ou_anticonvulsivante": True,
            }
        },
        "retinoide_c2_uso_prolongado_ignorado": {
            "payload": {
                "tipo_receita": "retinoide_c2",
                "uso_prolongado_ou_anticonvulsivante": True,
            }
        },
        "pfpb_uso_prolongado_ignorado": {
            "payload": {
                "tipo_receita": "farmacia_popular_geral",
                "uso_prolongado_ou_anticonvulsivante": True,
            }
        },
        "c3_dia_0": {
            "payload": {"tipo_receita": "lista_c3", "dias_desde_emissao": 0},
        },
        "c3_limite_20": {
            "payload": {
                "tipo_receita": "lista_c3",
                "data_emissao": "2026-10-01",
                "dias_desde_emissao": 20,
            },
            "reference_date": "2026-10-21",
        },
        "c3_vencida_21": {
            "payload": {"tipo_receita": "lista_c3", "dias_desde_emissao": 21},
        },
        "c3_digital_icp": {
            "payload": {
                "tipo_receita": "lista_c3",
                "formato_receita": "digital_icp_brasil",
            }
        },
        "c3_sem_icp_outra_uf": {
            "payload": {
                "tipo_receita": "lista_c3",
                "formato_receita": "digital_sem_icp_brasil",
                "uso_em_outra_uf": True,
            }
        },
        "c3_vencida_digital_outra_uf": {
            "payload": {
                "tipo_receita": "lista_c3",
                "formato_receita": "digital_icp_brasil",
                "uso_em_outra_uf": True,
                "dias_desde_emissao": 21,
            }
        },
        "c5_dia_0": {
            "payload": {"tipo_receita": "lista_c5", "dias_desde_emissao": 0},
        },
        "c5_limite_30": {
            "payload": {
                "tipo_receita": "lista_c5",
                "data_emissao": "2026-10-01",
                "dias_desde_emissao": 30,
            },
            "reference_date": "2026-10-31",
        },
        "c5_vencida_31": {
            "payload": {"tipo_receita": "lista_c5", "dias_desde_emissao": 31},
        },
        "glp1_dia_0": {
            "payload": {"tipo_receita": "retencao_glp1", "dias_desde_emissao": 0},
        },
        "glp1_limite_90": {
            "payload": {
                "tipo_receita": "retencao_glp1",
                "data_emissao": "2026-10-01",
                "dias_desde_emissao": 90,
            },
            "reference_date": "2026-12-30",
        },
        "glp1_vencida_91": {
            "payload": {"tipo_receita": "retencao_glp1", "dias_desde_emissao": 91},
        },
    }

    script = r"""
import fs from "node:fs";
import { validarReceitaAdministrativa } from "./web/js/medicamentos.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, spec] of Object.entries(input.scenarios)) {
  results[name] = validarReceitaAdministrativa(
    spec.payload,
    params,
    spec.competencia ?? null,
    spec.reference_date ?? null,
  );
}
const res2027 = validarReceitaAdministrativa({ tipo_receita: "antimicrobiano" }, params, "2027-01");
const resRef2027 = validarReceitaAdministrativa(
  { tipo_receita: "antimicrobiano" },
  params,
  null,
  "2027-02-01",
);

const cloneParams = (override, faltaOverride = {}) => {
  const c = structuredClone(params);
  Object.assign(c.parametros["2026-10"].receitas, override);
  Object.assign(c.parametros["2026-10"].falta_sus, faltaOverride);
  return c;
};
const customParams = cloneParams(
  { max_dias_tratamento_retinoide_c2: 45, max_dias_tratamento_lista_b2: 20 },
  { ouvidoria_sus_telefone: "0800-TEST" },
);
const resCustomC2 = validarReceitaAdministrativa({ tipo_receita: "retinoide_c2" }, customParams);
const resCustomA = validarReceitaAdministrativa(
  { tipo_receita: "notificacao_a_amarela" },
  customParams,
);
const resCustomB = validarReceitaAdministrativa(
  { tipo_receita: "notificacao_b1_b2_azul" },
  customParams,
);

const symInput = { tipo_receita: "antimicrobiano", [Symbol("s")]: 1 };
const badInputs = [
  null,
  [],
  "simples",
  123,
  symInput,
  { tipo_receita: null },
  { tipo_receita: 123 },
  { tipo_receita: [] },
  { tipo_receita: {} },
  { tipo_receita: "receita_azul" },
  { formato_receita: null },
  { formato_receita: 1 },
  { formato_receita: ["fisica"] },
  { formato_receita: "pdf" },
  { uso_em_outra_uf: "false" },
  { uso_em_outra_uf: "true" },
  { uso_em_outra_uf: null },
  { uso_em_outra_uf: 0 },
  { uso_em_outra_uf: 1 },
  { uso_em_outra_uf: [] },
  { uso_prolongado_ou_anticonvulsivante: "true" },
  { uso_prolongado_ou_anticonvulsivante: "false" },
  { uso_prolongado_ou_anticonvulsivante: 0 },
  { uso_prolongado_ou_anticonvulsivante: 1 },
  { uso_prolongado_ou_anticonvulsivante: null },
  { uso_prolongado_ou_anticonvulsivante: {} },
  { dias_desde_emissao: "10" },
  { dias_desde_emissao: 10.5 },
  { dias_desde_emissao: true },
  { dias_desde_emissao: false },
  { dias_desde_emissao: -0 },
  { dias_desde_emissao: -1 },
  { dias_desde_emissao: 3651 },
  { dias_desde_emissao: Number.NaN },
  { dias_desde_emissao: Number.POSITIVE_INFINITY },
  { dias_desde_emissao: Number.NEGATIVE_INFINITY },
  { data_emissao: "2026-02-30" },
  { data_emissao: "2026-02-29" },
  { data_emissao: " 2026-10-01 " },
  { data_emissao: "2026-10-01\n" },
  { data_emissao: "1899-12-31" },
  { data_emissao: "9999-12-31" },
  { data_emissao: "2030-01-01" },
  { data_emissao: "2010-01-01" },
  { tipo_receita: "antimicrobiano", data_emissao: "2020-01-01", dias_desde_emissao: 0 },
  { tipo_receita: "simples", data_emissao: "2026-02-30" },
  { data_emissao: "" },
  { data_emissao: "01/10/2026" },
  { data_emissao: 20261001 },
  { data_emissao: [] },
  { data_emissao: {} },
  { campo_desconhecido: 123 },
  { tipo_receita: "antimicrobiano", extra: true },
  { tipo_receita: "antimicrobiano", numero_receita: "RX-123" },
  { tipo_receita: "antimicrobiano", crm: "12345-SP" },
  { tipo_receita: "antimicrobiano", cro: "999-RJ" },
  { tipo_receita: "antimicrobiano", coren: "888-MG" },
  { tipo_receita: "antimicrobiano", data_nascimento: "1990-01-01" },
  { tipo_receita: "antimicrobiano", cpf: "123.456.789-01" },
  { tipo_receita: "antimicrobiano", cid10: "F32.1" },
  { tipo_receita: "antimicrobiano", nome: "Maria Silva" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    validarReceitaAdministrativa(bad, params, null, "2026-10-15");
    badNotThrown.push(String(bad?.data_emissao ?? bad?.dias_desde_emissao ?? typeof bad));
  } catch {
    // esperado
  }
}

try {
  validarReceitaAdministrativa(
    { tipo_receita: "antimicrobiano", data_emissao: "2026-10-15" },
    params,
  );
  badNotThrown.push("data_emissao_sem_ref_e_sem_dias");
} catch (err) {
  if (!(err instanceof RangeError)) {
    badNotThrown.push(`data_emissao_sem_ref_e_sem_dias:wrong_type:${err?.name}`);
  }
}

const badCompRef = [
  ["comp_2099", "2099-01", null],
  ["comp_toString", "toString", null],
  ["comp_constructor", "constructor", null],
  ["comp_empty", "", null],
  ["ref_bad_cal", null, "2026-02-30"],
  ["ref_ws", null, " 2026-10-01 "],
  ["ref_1899", null, "1899-12-31"],
  ["ref_9999", null, "9999-01-01"],
  ["ref_num", null, 20261001],
];
const badCompRefNotThrown = [];
for (const [label, comp, ref] of badCompRef) {
  try {
    validarReceitaAdministrativa({ tipo_receita: "antimicrobiano" }, params, comp, ref);
    badCompRefNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badCompRefNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

const missingReceitas = structuredClone(params);
delete missingReceitas.parametros["2026-10"].receitas;
const protoReceitas = structuredClone(params);
const baseProto = { validade_antimicrobiano_dias: 10 };
const inheritedRp = Object.create(baseProto);
Object.assign(inheritedRp, protoReceitas.parametros["2026-10"].receitas);
delete inheritedRp.validade_antimicrobiano_dias;
protoReceitas.parametros["2026-10"].receitas = inheritedRp;
const intFields = [
  "validade_antimicrobiano_dias",
  "validade_controle_especial_c1_dias",
  "validade_notificacao_b_dias",
  "validade_notificacao_a_dias",
  "validade_retinoide_c2_dias",
  "validade_lista_c3_dias",
  "validade_lista_c5_dias",
  "guarda_farmacia_lista_c5_anos",
  "validade_retencao_glp1_dias",
  "validade_farmacia_popular_geral_dias",
  "validade_farmacia_popular_anticoncepcional_dias",
  "max_dias_tratamento_lista_a",
  "max_dias_tratamento_retinoide_c2",
  "max_dias_tratamento_lista_b",
  "max_dias_tratamento_lista_b2",
  "max_dias_tratamento_c1",
  "max_dias_tratamento_anticonvulsivante_c1",
  "max_dias_tratamento_antimicrobiano_continuo",
];
const badBundles = [
  ["null", null],
  ["empty", {}],
  ["missing_parametros", { parametros: null }],
  ["empty_parametros", { parametros: {} }],
  ["missing_receitas", missingReceitas],
  ["proto_inherited_field", protoReceitas],
  [
    "bad_bundle_meta_null",
    (() => {
      const c = structuredClone(params);
      c.meta = null;
      return c;
    })(),
  ],
  [
    "bad_bundle_meta_str",
    (() => {
      const c = structuredClone(params);
      c.meta = "invalid";
      return c;
    })(),
  ],
  [
    "bad_default_comp_toString",
    (() => {
      const c = structuredClone(params);
      c.default_competencia = "toString";
      return c;
    })(),
  ],
  [
    "bad_default_comp_constructor",
    (() => {
      const c = structuredClone(params);
      c.default_competencia = "constructor";
      return c;
    })(),
  ],
  [
    "bad_default_comp_unknown",
    (() => {
      const c = structuredClone(params);
      c.default_competencia = "2099-01";
      return c;
    })(),
  ],
  [
    "bad_default_comp_empty",
    (() => {
      const c = structuredClone(params);
      c.default_competencia = "";
      return c;
    })(),
  ],
  [
    "bad_default_comp_num",
    (() => {
      const c = structuredClone(params);
      c.default_competencia = 123;
      return c;
    })(),
  ],
  [
    "missing_meta",
    (() => {
      const c = structuredClone(params);
      delete c.parametros["2026-10"].meta;
      return c;
    })(),
  ],
  [
    "bad_meta_version",
    (() => {
      const c = structuredClone(params);
      c.parametros["2026-10"].meta.version = "   ";
      return c;
    })(),
  ],
  [
    "bad_meta_provisional",
    (() => {
      const c = structuredClone(params);
      c.parametros["2026-10"].meta.provisional = "false";
      return c;
    })(),
  ],
  [
    "bad_meta_effective",
    (() => {
      const c = structuredClone(params);
      c.parametros["2026-10"].meta.effective_from = "2026-02-30";
      return c;
    })(),
  ],
  [
    "missing_falta_sus",
    (() => {
      const c = structuredClone(params);
      delete c.parametros["2026-10"].falta_sus;
      return c;
    })(),
  ],
  [
    "empty_ouvidoria",
    cloneParams({}, { ouvidoria_sus_telefone: "   " }),
  ],
  [
    "null_receitas",
    (() => {
      const c = structuredClone(params);
      c.parametros["2026-10"].receitas = null;
      return c;
    })(),
  ],
];
for (const field of intFields) {
  const partial = structuredClone(params);
  delete partial.parametros["2026-10"].receitas[field];
  badBundles.push([`${field}:missing`, partial]);
  for (const [tag, badVal] of [
    ["null", null],
    ["zero", 0],
    ["neg_zero", -0],
    ["neg", -1],
    ["float", 10.5],
    ["str", "30"],
    ["bool", true],
    ["nan", Number.NaN],
    ["inf", Number.POSITIVE_INFINITY],
  ]) {
    badBundles.push([`${field}:${tag}`, cloneParams({ [field]: badVal })]);
  }
}
const badBundlesNotThrown = [];
for (const [label, bundle] of badBundles) {
  try {
    validarReceitaAdministrativa({ tipo_receita: "antimicrobiano" }, bundle);
    badBundlesNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badBundlesNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

console.log(JSON.stringify({
  results,
  res2027,
  resRef2027,
  resCustomC2,
  resCustomA,
  resCustomB,
  badNotThrown,
  badCompRefNotThrown,
  badBundlesNotThrown,
}));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"
    assert js["badCompRefNotThrown"] == [], (
        f"JS aceitou competencia/refDateIso inválido: {js['badCompRefNotThrown']!r}"
    )
    assert js["badBundlesNotThrown"] == [], (
        f"JS aceitou paramsBundle inválido: {js['badBundlesNotThrown']!r}"
    )
    assert js["res2027"]["versao_parametros"] == "2027-01"
    assert js["res2027"]["provisional"] is True
    assert js["resRef2027"]["versao_parametros"] == "2027-01"
    assert js["resRef2027"]["provisional"] is True
    assert js["resCustomC2"]["quantidade_maxima_tratamento_dias"] == 45
    assert js["resCustomA"]["quantidade_maxima_tratamento_dias"] == 30
    assert js["resCustomB"]["quantidade_maxima_tratamento_dias"] is None
    assert any("20 dias" in c for c in js["resCustomB"]["criterios_atendidos"])
    assert any("0800-TEST" in p["canal"] for p in js["resCustomB"]["passos_praticos"])

    compare_keys = (
        "status",
        "tipo_receita",
        "receita_valida",
        "validade_dias",
        "dias_restantes_ou_vencidos",
        "data_limite_iso",
        "quantidade_maxima_tratamento_dias",
        "guarda_farmacia_anos",
        "retencao_via_obrigatoria",
        "validade_nacional_outra_uf",
        "exige_assinatura_icp_brasil",
        "criterios_atendidos",
        "alertas",
        "pendencias",
        "resumo",
        "passos_praticos",
        "citacoes",
        "versao_parametros",
        "provisional",
    )
    for name, spec in scenarios.items():
        ref_date = date.fromisoformat(spec["reference_date"]) if "reference_date" in spec else None
        py_res = validar_receita_administrativa(
            ValidarReceitaInput.model_validate(spec["payload"]),
            competencia=spec.get("competencia"),
            reference_date=ref_date,
        )
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )


def test_python_js_parity_calendario_lme_ceaf() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "ambas_datas_clamp_fev": {
            "data_emissao_lme": "2026-08-01",
            "data_inicio_vigencia": "2026-08-31",
            "gerar_ics": True,
        },
        "bissexto_2028": {
            "data_emissao_lme": "2027-08-15",
            "data_inicio_vigencia": "2027-08-31",
            "gerar_ics": True,
        },
        "clamp_4m_out31": {
            "data_inicio_vigencia": "2026-10-31",
            "gerar_ics": True,
        },
        "somente_emissao": {
            "data_emissao_lme": "2026-10-01",
            "gerar_ics": True,
        },
        "com_pcdt_slug_sem_vazamento": {
            "data_emissao_lme": "2026-10-01",
            "data_inicio_vigencia": "2026-10-31",
            "pcdt_slug": "  ARTRITE_REUMATOIDE  ",
            "gerar_ics": True,
        },
        "pcdt_inexistente": {
            "pcdt_slug": "nao_existe",
            "gerar_ics": False,
        },
        "sem_datas_com_ics": {
            "gerar_ics": True,
        },
        "vazio": {},
    }

    script = r"""
import fs from "node:fs";
import { calcularCalendarioLmeCeaf } from "./web/js/sus.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = calcularCalendarioLmeCeaf(payload, params);
}
const res2027 = calcularCalendarioLmeCeaf(
  { data_emissao_lme: "2027-01-10" },
  params,
  "2027-01",
);
const resRef2027 = calcularCalendarioLmeCeaf(
  { data_emissao_lme: "2027-01-10" },
  params,
  null,
  "2027-02-01",
);

const symInput = { gerar_ics: true, [Symbol("s")]: 1 };
const nullProtoInput = Object.create(null);
nullProtoInput.gerar_ics = true;
const badInputs = [
  null,
  [],
  "2026-10-01",
  123,
  symInput,
  nullProtoInput,
  { extra_key: true },
  { data_emissao_lme: "2026-02-30" },
  { data_emissao_lme: "2026-02-29" },
  { data_emissao_lme: " 2026-10-01 " },
  { data_emissao_lme: "2026-10-01\n" },
  { data_emissao_lme: "1899-12-31" },
  { data_emissao_lme: "9999-01-01" },
  { data_emissao_lme: "01/10/2026" },
  { data_emissao_lme: "" },
  { data_emissao_lme: 20261001 },
  { data_emissao_lme: 10n },
  { data_emissao_lme: { valueOf: () => "2026-10-01" } },
  { data_emissao_lme: [] },
  { data_inicio_vigencia: "2026-13-01" },
  { data_inicio_vigencia: " 2026-10-01 " },
  { data_inicio_vigencia: "1899-12-31" },
  { data_inicio_vigencia: "9999-01-01" },
  { data_inicio_vigencia: {} },
  { gerar_ics: "false" },
  { gerar_ics: "true" },
  { gerar_ics: null },
  { gerar_ics: 1 },
  { gerar_ics: 0 },
  { gerar_ics: [] },
  { pcdt_slug: 123 },
  { pcdt_slug: ["asma"] },
  { pcdt_slug: "a".repeat(81) },
  { pcdt_slug: " " + "a".repeat(80) },
  { pcdt_slug: "asma\n" },
  { pcdt_slug: "asma\x00" },
  { pcdt_slug: "CID-10: M05.9" },
  { cpf: "123.456.789-01" },
  { cns: "700123456789012" },
  { data_nascimento: "1990-01-01" },
  { numero_lme: "LME-123" },
  { prontuario: "PR-1" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    calcularCalendarioLmeCeaf(bad, params);
    badNotThrown.push(bad === symInput ? "symbol" : bad === nullProtoInput ? "nullProto" : bad);
  } catch {
    // esperado
  }
}

const badCompRef = [
  ["comp_2099", "2099-01", null],
  ["comp_toString", "toString", null],
  ["comp_constructor", "constructor", null],
  ["comp_empty", "", null],
  ["ref_bad_cal", null, "2026-02-30"],
  ["ref_ws", null, " 2026-10-01 "],
  ["ref_1899", null, "1899-12-31"],
  ["ref_9999", null, "9999-01-01"],
  ["ref_num", null, 20261001],
];
const badCompRefNotThrown = [];
for (const [label, comp, ref] of badCompRef) {
  try {
    calcularCalendarioLmeCeaf({}, params, comp, ref);
    badCompRefNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badCompRefNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}
try {
  calcularCalendarioLmeCeaf({ data_emissao_lme: "2026-10-15" }, params, null, "2026-10-01");
  badCompRefNotThrown.push("future_emissao");
} catch (err) {
  if (!(err instanceof RangeError)) {
    badCompRefNotThrown.push(`future_emissao:wrong_type:${err?.name}`);
  }
}

const customParams = structuredClone(params);
customParams.parametros["2026-10"].rename.lme_validade_protocolo_dias = 120;
customParams.parametros["2026-10"].rename.lme_vigencia_autorizacao_meses = 9;
customParams.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "999";
const resCustom = calcularCalendarioLmeCeaf(
  { data_emissao_lme: "2026-08-01", data_inicio_vigencia: "2026-08-31", gerar_ics: true },
  customParams,
);
const vig1Params = structuredClone(params);
vig1Params.parametros["2026-10"].rename.lme_vigencia_autorizacao_meses = 1;
const resVig1 = calcularCalendarioLmeCeaf(
  { data_inicio_vigencia: "2026-08-01", gerar_ics: true },
  vig1Params,
);

const badBundles = [
  ["null", null],
  ["empty", {}],
  ["null_proto_bundle", Object.create(null)],
  ["missing_parametros", { parametros: null }],
  ["empty_parametros", { parametros: {} }],
];
for (const [label, mut] of [
  ["bad_bundle_meta", (b) => { b.meta = null; }],
  ["bad_default_comp", (b) => { b.default_competencia = "2099-01"; }],
  ["proto_default_comp", (b) => { b.default_competencia = "toString"; }],
  ["missing_params_meta", (b) => { delete b.parametros["2026-10"].meta; }],
  ["bad_params_meta_ver", (b) => { b.parametros["2026-10"].meta.version = ""; }],
  ["missing_rename", (b) => { delete b.parametros["2026-10"].rename; }],
  ["proto_rename", (b) => {
    const proto = { lme_validade_protocolo_dias: 90 };
    const inh = Object.create(proto);
    Object.assign(inh, b.parametros["2026-10"].rename);
    delete inh.lme_validade_protocolo_dias;
    b.parametros["2026-10"].rename = inh;
  }],
  ["missing_falta_sus", (b) => { delete b.parametros["2026-10"].falta_sus; }],
  ["empty_ouvidoria", (b) => { b.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "  "; }],
  ["missing_canais", (b) => { delete b.canais_emergencia; }],
  ["empty_canais", (b) => { b.canais_emergencia = []; }],
  ["bad_canais_item", (b) => { b.canais_emergencia = [{}]; }],
  ["missing_aviso", (b) => { delete b.aviso_legal; }],
  ["empty_aviso", (b) => { b.aviso_legal = "   "; }],
  ["bad_aviso_type", (b) => { b.aviso_legal = 123; }],
  ["corrupt_pcdt_str", (b) => { b.pcdt_lme_checklists = "corrupt"; }],
  ["corrupt_pcdt_null", (b) => { b.pcdt_lme_checklists = null; }],
  ["corrupt_pcdt_no_meta", (b) => { delete b.pcdt_lme_checklists.meta; }],
  ["corrupt_pcdt_no_base_docs", (b) => { delete b.pcdt_lme_checklists.meta.documentos_base_ceaf; }],
  ["corrupt_pcdt_bad_base_doc", (b) => { b.pcdt_lme_checklists.meta.documentos_base_ceaf = [""]; }],
  ["corrupt_pcdt_no_array", (b) => { delete b.pcdt_lme_checklists.pcdts; }],
  ["corrupt_pcdt_bad_entry", (b) => { b.pcdt_lme_checklists.pcdts = [null]; }],
]) {
  const b = structuredClone(params);
  mut(b);
  badBundles.push([label, b]);
}
const badEntryRenov = structuredClone(params);
delete badEntryRenov.pcdt_lme_checklists.pcdts[0].documentos_renovacao;
const badEntryRenovSlug = badEntryRenov.pcdt_lme_checklists.pcdts[0].slug;
const badEntryRenovItem = structuredClone(params);
badEntryRenovItem.pcdt_lme_checklists.pcdts[0].documentos_renovacao = [123];
for (const field of ["lme_validade_protocolo_dias", "lme_vigencia_autorizacao_meses"]) {
  for (const [vLabel, v] of [
    ["null", null],
    ["zero", 0],
    ["neg", -1],
    ["negzero", -0],
    ["bool", false],
    ["float", 10.5],
    ["str", "90"],
    ["nan", Number.NaN],
    ["inf", Number.POSITIVE_INFINITY],
    ["unsafe", 2 ** 53],
    ["bigint", 90n],
  ]) {
    const b = structuredClone(params);
    b.parametros["2026-10"].rename[field] = v;
    badBundles.push([`${field}_${vLabel}`, b]);
  }
}
const badBundlesNotThrown = [];
for (const [label, b] of badBundles) {
  try {
    calcularCalendarioLmeCeaf({}, b);
    badBundlesNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badBundlesNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}
for (const [label, b] of [
  ["missing_renov_docs", badEntryRenov],
  ["bad_renov_doc_item", badEntryRenovItem],
]) {
  try {
    calcularCalendarioLmeCeaf({ pcdt_slug: badEntryRenovSlug }, b);
    badBundlesNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badBundlesNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

console.log(JSON.stringify({
  results,
  res2027,
  resRef2027,
  resCustom,
  resVig1,
  badNotThrown,
  badCompRefNotThrown,
  badBundlesNotThrown,
}));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"
    assert js["badCompRefNotThrown"] == [], (
        f"JS aceitou comp/ref inválido: {js['badCompRefNotThrown']!r}"
    )
    assert js["badBundlesNotThrown"] == [], (
        f"JS aceitou bundle inválido: {js['badBundlesNotThrown']!r}"
    )
    assert js["res2027"]["versao_parametros"] == "2027-01"
    assert js["res2027"]["provisional"] is True
    assert js["resRef2027"]["versao_parametros"] == "2027-01"
    assert js["resRef2027"]["provisional"] is True
    assert js["resCustom"]["data_limite_protocolo_iso"] == "2026-11-29"
    assert js["resCustom"]["data_fim_vigencia_iso"] == "2027-05-31"
    assert "120 dias" in js["resCustom"]["resumo"]
    assert "90 dias" not in js["resCustom"]["resumo"]
    assert "1 mês" in js["resVig1"]["resumo"]
    assert "1 meses" not in js["resVig1"]["resumo"]
    assert "(1 mes)" in js["resVig1"]["ics_conteudo"]
    assert any(
        "no próprio mês do fim da vigência" in p["base_legal"]
        for p in js["resVig1"]["prazos_legais"]
    )
    assert all("0 meses antes" not in p["base_legal"] for p in js["resVig1"]["prazos_legais"])
    assert any("999" in p["canal"] for p in js["resCustom"]["passos_praticos"])
    assert all("136" not in p["canal"] for p in js["resCustom"]["passos_praticos"])
    assert any(
        "120 dias" in doc
        for p in js["resCustom"]["passos_praticos"]
        for doc in p["documentos_sugeridos"]
    )
    assert all(
        "90 dias" not in doc
        for p in js["resCustom"]["passos_praticos"]
        for doc in p["documentos_sugeridos"]
    )
    for raw_line in js["resCustom"]["ics_conteudo"].split("\r\n")[:-1]:
        assert len(raw_line.encode("utf-8")) <= 75

    compare_keys = (
        "data_emissao_lme_iso",
        "data_limite_protocolo_iso",
        "data_inicio_vigencia_iso",
        "data_inicio_renovacao_sugerida_iso",
        "data_protocolo_renovacao_sugerida_iso",
        "data_fim_vigencia_iso",
        "validade_exames_pcdt_meses",
        "pcdt_encontrado",
        "ics_conteudo",
        "resumo",
        "prazos_legais",
        "passos_praticos",
        "citacoes",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = calcular_calendario_lme_ceaf(CalendarioLmeCeafInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )
        if py_dump["ics_conteudo"] is not None:
            for raw_line in py_dump["ics_conteudo"].split("\r\n")[:-1]:
                assert len(raw_line.encode("utf-8")) <= 75


def test_python_js_parity_acesso_prontuario() -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "proprio_sus_regular": {
            "perfil_solicitante": "proprio_paciente",
            "tipo_servico": "sus_publico",
            "anos_desde_ultimo_registro": 19,
            "dias_corridos_desde_pedido": 15,
        },
        "proprio_guarda_20": {
            "anos_desde_ultimo_registro": 20,
            "dias_corridos_desde_pedido": 0,
        },
        "proprio_guarda_21_lgpd_16": {
            "anos_desde_ultimo_registro": 21,
            "dias_corridos_desde_pedido": 16,
        },
        "lgpd_excedido_16": {
            "dias_corridos_desde_pedido": 16,
        },
        "representante_privado_retencao": {
            "perfil_solicitante": "representante_legal",
            "tipo_servico": "privado_clinica_hospital",
            "retencao_por_inadimplencia": True,
        },
        "familiar_falecido_cobranca": {
            "perfil_solicitante": "familiar_paciente_falecido",
            "tipo_servico": "privado_clinica_hospital",
            "houve_recusa_ou_cobranca_abusiva": True,
        },
        "terceiro_sem_procuracao": {
            "perfil_solicitante": "terceiro_sem_procuracao",
            "dias_corridos_desde_pedido": 30,
            "houve_recusa_ou_cobranca_abusiva": True,
            "retencao_por_inadimplencia": True,
        },
        "fora_guarda_retencao": {
            "tipo_servico": "privado_clinica_hospital",
            "anos_desde_ultimo_registro": 22,
            "retencao_por_inadimplencia": True,
        },
        "defaults": {},
    }

    script = r"""
import fs from "node:fs";
import { avaliarAcessoProntuario } from "./web/js/paciente.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarAcessoProntuario(payload, params);
}
const res2027 = avaliarAcessoProntuario({}, params, "2027-01");
const resRef2027 = avaliarAcessoProntuario({}, params, null, "2027-02-01");

const symInput = { [Symbol("s")]: 1 };
const nullProtoInput = Object.create(null);
nullProtoInput.anos_desde_ultimo_registro = 5;
const badInputs = [
  null,
  [],
  "proprio_paciente",
  123,
  symInput,
  nullProtoInput,
  { extra_key: true },
  { perfil_solicitante: null },
  { perfil_solicitante: 123 },
  { perfil_solicitante: "amigo" },
  { tipo_servico: null },
  { tipo_servico: [] },
  { tipo_servico: "particular" },
  { anos_desde_ultimo_registro: "20" },
  { anos_desde_ultimo_registro: 10.5 },
  { anos_desde_ultimo_registro: true },
  { anos_desde_ultimo_registro: null },
  { anos_desde_ultimo_registro: -0 },
  { anos_desde_ultimo_registro: -1 },
  { anos_desde_ultimo_registro: 101 },
  { anos_desde_ultimo_registro: Number.NaN },
  { anos_desde_ultimo_registro: Number.POSITIVE_INFINITY },
  { anos_desde_ultimo_registro: 2 ** 53 },
  { anos_desde_ultimo_registro: 5n },
  { anos_desde_ultimo_registro: { valueOf: () => 5 } },
  { dias_corridos_desde_pedido: "15" },
  { dias_corridos_desde_pedido: 15.2 },
  { dias_corridos_desde_pedido: false },
  { dias_corridos_desde_pedido: null },
  { dias_corridos_desde_pedido: -0 },
  { dias_corridos_desde_pedido: -1 },
  { dias_corridos_desde_pedido: 3651 },
  { dias_corridos_desde_pedido: 2 ** 53 },
  { dias_corridos_desde_pedido: 10n },
  { houve_recusa_ou_cobranca_abusiva: "false" },
  { houve_recusa_ou_cobranca_abusiva: null },
  { houve_recusa_ou_cobranca_abusiva: 0 },
  { houve_recusa_ou_cobranca_abusiva: 1 },
  { retencao_por_inadimplencia: "true" },
  { retencao_por_inadimplencia: null },
  { retencao_por_inadimplencia: 0 },
  { retencao_por_inadimplencia: 1 },
  { retencao_por_inadimplencia: {} },
  { prontuario: "PR-999" },
  { prontuario_numero: "123" },
  { data_nascimento: "1990-01-01" },
  { cpf: "123.456.789-01" },
  { cns: "700123456789012" },
  { cid10: "E11.9" },
  { nome: "Maria Silva" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    avaliarAcessoProntuario(bad, params);
    badNotThrown.push(bad === symInput ? "symbol" : bad === nullProtoInput ? "nullProto" : bad);
  } catch {
    // esperado
  }
}

const badCompRef = [
  ["comp_2099", "2099-01", null],
  ["comp_toString", "toString", null],
  ["comp_constructor", "constructor", null],
  ["comp_empty", "", null],
  ["ref_bad_cal", null, "2026-02-30"],
  ["ref_ws", null, " 2026-10-01 "],
  ["ref_1899", null, "1899-12-31"],
  ["ref_9999", null, "9999-01-01"],
  ["ref_num", null, 20261001],
];
const badCompRefNotThrown = [];
for (const [label, comp, ref] of badCompRef) {
  try {
    avaliarAcessoProntuario({}, params, comp, ref);
    badCompRefNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badCompRefNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

const customParams = structuredClone(params);
customParams.parametros["2026-10"].prontuario.guarda_minima_anos = 25;
customParams.parametros["2026-10"].prontuario.lgpd_prazo_declaracao_completa_dias = 30;
customParams.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "999";
const resCustom = avaliarAcessoProntuario(
  { anos_desde_ultimo_registro: 22, dias_corridos_desde_pedido: 20, tipo_servico: "sus_publico" },
  customParams,
);

const badBundles = [
  ["null", null],
  ["empty", {}],
  ["null_proto_bundle", Object.create(null)],
  ["missing_parametros", { parametros: null }],
  ["empty_parametros", { parametros: {} }],
];
for (const [label, mut] of [
  ["bad_bundle_meta", (b) => { b.meta = null; }],
  ["bad_default_comp", (b) => { b.default_competencia = "2099-01"; }],
  ["proto_default_comp", (b) => { b.default_competencia = "toString"; }],
  ["missing_params_meta", (b) => { delete b.parametros["2026-10"].meta; }],
  ["bad_params_meta_prov", (b) => { b.parametros["2026-10"].meta.provisional = "false"; }],
  ["missing_prontuario", (b) => { delete b.parametros["2026-10"].prontuario; }],
  ["proto_prontuario", (b) => {
    const proto = { guarda_minima_anos: 20 };
    const inh = Object.create(proto);
    Object.assign(inh, b.parametros["2026-10"].prontuario);
    delete inh.guarda_minima_anos;
    b.parametros["2026-10"].prontuario = inh;
  }],
  ["missing_falta_sus", (b) => { delete b.parametros["2026-10"].falta_sus; }],
  ["empty_ouvidoria", (b) => { b.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = ""; }],
  ["missing_canais", (b) => { delete b.canais_emergencia; }],
  ["empty_canais", (b) => { b.canais_emergencia = []; }],
  ["bad_canais_item", (b) => { b.canais_emergencia = [{ servico: "SAMU" }]; }],
  ["missing_aviso", (b) => { delete b.aviso_legal; }],
  ["empty_aviso", (b) => { b.aviso_legal = ""; }],
  ["bad_aviso_type", (b) => { b.aviso_legal = 42; }],
]) {
  const b = structuredClone(params);
  mut(b);
  badBundles.push([label, b]);
}
for (const field of ["guarda_minima_anos", "lgpd_prazo_declaracao_completa_dias"]) {
  for (const [vLabel, v] of [
    ["null", null],
    ["zero", 0],
    ["neg", -1],
    ["negzero", -0],
    ["bool", false],
    ["float", 10.5],
    ["str", "20"],
    ["nan", Number.NaN],
    ["inf", Number.POSITIVE_INFINITY],
    ["unsafe", 2 ** 53],
    ["bigint", 20n],
  ]) {
    const b = structuredClone(params);
    b.parametros["2026-10"].prontuario[field] = v;
    badBundles.push([`${field}_${vLabel}`, b]);
  }
}
const badBundlesNotThrown = [];
for (const [label, b] of badBundles) {
  try {
    avaliarAcessoProntuario({}, b);
    badBundlesNotThrown.push(label);
  } catch (err) {
    if (!(err instanceof TypeError) && !(err instanceof RangeError)) {
      badBundlesNotThrown.push(`${label}:wrong_type:${err?.name}`);
    }
  }
}

console.log(JSON.stringify({
  results,
  res2027,
  resRef2027,
  resCustom,
  badNotThrown,
  badCompRefNotThrown,
  badBundlesNotThrown,
}));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"
    assert js["badCompRefNotThrown"] == [], (
        f"JS aceitou comp/ref inválido: {js['badCompRefNotThrown']!r}"
    )
    assert js["badBundlesNotThrown"] == [], (
        f"JS aceitou bundle inválido: {js['badBundlesNotThrown']!r}"
    )
    assert js["res2027"]["versao_parametros"] == "2027-01"
    assert js["res2027"]["provisional"] is True
    assert js["resRef2027"]["versao_parametros"] == "2027-01"
    assert js["resRef2027"]["provisional"] is True
    assert js["resCustom"]["guarda_minima_anos"] == 25
    assert js["resCustom"]["lgpd_prazo_dias"] == 30
    assert "25 anos" in js["resCustom"]["resumo"]
    assert "30 dias" in js["resCustom"]["resumo"]
    assert all("136" not in p for p in js["resCustom"]["passos_praticos"])
    assert any("999" in p for p in js["resCustom"]["passos_praticos"])
    assert all("136" not in c["dispositivo"] for c in js["resCustom"]["citacoes"])
    assert any("Disque 999" in c["dispositivo"] for c in js["resCustom"]["citacoes"])
    terceiro = js["results"]["terceiro_sem_procuracao"]
    assert terceiro["prazo_lgpd_excedido"] is False
    assert all("13.460/2017" not in c["norma"] for c in terceiro["citacoes"])
    terceiro_alertas = terceiro["alertas"]
    assert any("Sigilo médico" in a for a in terceiro_alertas)
    assert all("RECUSA GRAVE" not in a for a in terceiro_alertas)
    assert all("custo razoável" not in a for a in terceiro_alertas)
    assert all(
        "portal.cfm.org.br" not in c["url_oficial"]
        for c in js["results"]["proprio_sus_regular"]["citacoes"]
    )
    assert any(
        c["norma"] == "Recomendação CFM nº 3/2014"
        for c in js["results"]["familiar_falecido_cobranca"]["citacoes"]
    )
    assert "Ressalva:" in js["results"]["fora_guarda_retencao"]["resumo"]

    compare_keys = (
        "status",
        "acesso_garantido",
        "guarda_minima_anos",
        "dentro_prazo_guarda",
        "lgpd_prazo_dias",
        "prazo_lgpd_excedido",
        "criterios_atendidos",
        "alertas",
        "passos_praticos",
        "resumo",
        "citacoes",
        "versao_parametros",
        "provisional",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_acesso_prontuario(AcessoProntuarioInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )


def test_python_js_parity_gestante_raps(monkeypatch: pytest.MonkeyPatch) -> None:
    scenarios: dict[str, dict[str, Any]] = {
        "defaults": {},
        "pre_natal": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "pre_natal",
        },
        "pre_natal_sem_maternidade": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "pre_natal",
            "maternidade_vinculada_informada": False,
        },
        "pre_natal_recusa": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "pre_natal",
            "maternidade_vinculada_informada": False,
            "houve_recusa_vaga_ou_acompanhante": True,
        },
        "vinculacao_ok": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "vinculacao_maternidade",
            "maternidade_vinculada_informada": True,
        },
        "vinculacao_ausente": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "vinculacao_maternidade",
            "maternidade_vinculada_informada": False,
        },
        "vinculacao_ausente_recusa": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "vinculacao_maternidade",
            "maternidade_vinculada_informada": False,
            "houve_recusa_vaga_ou_acompanhante": True,
        },
        "parto_sem_maternidade": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "parto_pos_parto",
            "maternidade_vinculada_informada": False,
        },
        "parto_recusa": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "parto_pos_parto",
            "houve_recusa_vaga_ou_acompanhante": True,
        },
        "triagem_neonatal": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "triagem_neonatal",
        },
        "triagem_sem_maternidade": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "triagem_neonatal",
            "maternidade_vinculada_informada": False,
        },
        "triagem_neonatal_recusa": {
            "modo": "gestante_parto_neonatal",
            "etapa_gestacao": "triagem_neonatal",
            "houve_recusa_vaga_ou_acompanhante": True,
        },
        "raps_adulto": {
            "modo": "saude_mental_raps",
            "publico_raps": "adulto_geral",
        },
        "raps_crianca": {
            "modo": "saude_mental_raps",
            "publico_raps": "crianca_adolescente",
        },
        "raps_ad": {
            "modo": "saude_mental_raps",
            "publico_raps": "alcool_outras_drogas",
        },
        "raps_urgencia": {
            "modo": "saude_mental_raps",
            "publico_raps": "urgencia_crise",
        },
        "raps_exigiu_encaminhamento": {
            "modo": "saude_mental_raps",
            "publico_raps": "adulto_geral",
            "unidade_exigiu_encaminhamento_caps": True,
        },
        "raps_voluntaria": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "voluntaria",
        },
        "raps_voluntaria_horas_100": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "voluntaria",
            "horas_desde_internacao_involuntaria": 100,
            "comunicacao_mp_realizada": False,
        },
        "raps_ambulatorial_comunicacao_mp": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "nenhuma_ambulatorial",
            "comunicacao_mp_realizada": True,
        },
        "raps_involuntaria_71h": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 71,
            "comunicacao_mp_realizada": False,
        },
        "raps_involuntaria_72h": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 72,
            "comunicacao_mp_realizada": False,
        },
        "raps_involuntaria_73h_nao_comunicada": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 73,
            "comunicacao_mp_realizada": False,
        },
        "raps_involuntaria_73h_comunicada": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 73,
            "comunicacao_mp_realizada": True,
        },
        "raps_involuntaria_73h_e_encaminhamento": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 73,
            "comunicacao_mp_realizada": False,
            "unidade_exigiu_encaminhamento_caps": True,
        },
        "raps_urgencia_involuntaria_73h": {
            "modo": "saude_mental_raps",
            "publico_raps": "urgencia_crise",
            "modalidade_internacao": "involuntaria",
            "horas_desde_internacao_involuntaria": 73,
            "comunicacao_mp_realizada": False,
        },
        "raps_compulsoria": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "compulsoria",
        },
        "raps_compulsoria_horas_100": {
            "modo": "saude_mental_raps",
            "modalidade_internacao": "compulsoria",
            "horas_desde_internacao_involuntaria": 100,
        },
    }

    script = r"""
import fs from "node:fs";
import { avaliarGestanteERaps } from "./web/js/paciente.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = avaliarGestanteERaps(payload, params);
}

const nullProtoExtra = Object.assign(Object.create(null), { campo_extra: 1 });
const nullProtoPii = Object.assign(Object.create(null), { cpf: "123.456.789-01" });
const symKey = Symbol("extra");
const withSymbol = { [symKey]: 1 };

const badInputs = [
  undefined,
  null,
  [],
  "gestante_parto_neonatal",
  123,
  new Date(),
  Object.create(null),
  nullProtoExtra,
  nullProtoPii,
  withSymbol,
  { campo_extra: 1 },
  { constructor: "x" },
  { toString: "x" },
  { modo: null },
  { modo: 123 },
  { modo: new String("saude_mental_raps") },
  { modo: "invalido" },
  { etapa_gestacao: null },
  { etapa_gestacao: [] },
  { etapa_gestacao: "puerperio" },
  { maternidade_vinculada_informada: "false" },
  { maternidade_vinculada_informada: new Boolean(true) },
  { maternidade_vinculada_informada: null },
  { maternidade_vinculada_informada: 0 },
  { houve_recusa_vaga_ou_acompanhante: "true" },
  { houve_recusa_vaga_ou_acompanhante: new Boolean(false) },
  { houve_recusa_vaga_ou_acompanhante: null },
  { houve_recusa_vaga_ou_acompanhante: {} },
  { publico_raps: null },
  { publico_raps: 42 },
  { publico_raps: "idoso" },
  { modalidade_internacao: null },
  { modalidade_internacao: [] },
  { modalidade_internacao: "judicial" },
  { horas_desde_internacao_involuntaria: "72" },
  { horas_desde_internacao_involuntaria: 72.5 },
  { horas_desde_internacao_involuntaria: true },
  { horas_desde_internacao_involuntaria: null },
  { horas_desde_internacao_involuntaria: -1 },
  { horas_desde_internacao_involuntaria: -0 },
  { horas_desde_internacao_involuntaria: 8761 },
  { horas_desde_internacao_involuntaria: 2 ** 53 },
  { horas_desde_internacao_involuntaria: NaN },
  { horas_desde_internacao_involuntaria: Infinity },
  { horas_desde_internacao_involuntaria: -Infinity },
  { horas_desde_internacao_involuntaria: 72n },
  { horas_desde_internacao_involuntaria: [72] },
  { horas_desde_internacao_involuntaria: new Number(72) },
  { horas_desde_internacao_involuntaria: { valueOf() { return 72; } } },
  { comunicacao_mp_realizada: "false" },
  { comunicacao_mp_realizada: null },
  { comunicacao_mp_realizada: 1 },
  { unidade_exigiu_encaminhamento_caps: "false" },
  { unidade_exigiu_encaminhamento_caps: null },
  { unidade_exigiu_encaminhamento_caps: [] },
  { data_nascimento: "1990-01-01" },
  { cid10: "F32.1" },
  { cpf: "123.456.789-01" },
  { nome: "Maria Silva" },
  { cns: "700123456789012" },
  { telefone: "(11) 98765-4321" },
  { email: "paciente@example.com" },
  { prontuario: "PR-123" },
];
const badNotThrown = [];
for (let i = 0; i < badInputs.length; i += 1) {
  try {
    avaliarGestanteERaps(badInputs[i], params);
    badNotThrown.push(i);
  } catch {
    // esperado
  }
}

const clone = (o) => JSON.parse(JSON.stringify(o));
const missingSection = clone(params);
delete missingSection.parametros["2026-10"].gestante_raps;
const badPrazoZero = clone(params);
badPrazoZero.parametros["2026-10"].gestante_raps.prazo_comunicacao_mp_horas = 0;
const badPrazoStr = clone(params);
badPrazoStr.parametros["2026-10"].gestante_raps.prazo_comunicacao_mp_horas = "72";
const badPrazoFloat = clone(params);
badPrazoFloat.parametros["2026-10"].gestante_raps.prazo_comunicacao_mp_horas = 72.5;
const badPrazoBool = clone(params);
badPrazoBool.parametros["2026-10"].gestante_raps.prazo_comunicacao_mp_horas = true;
const badTel = clone(params);
badTel.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "";
const badTelMissing = clone(params);
delete badTelMissing.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone;
const badBundleMeta = clone(params);
badBundleMeta.meta = "invalid";
const badDefaultComp = clone(params);
badDefaultComp.default_competencia = "toString";
const badParamsMeta = clone(params);
delete badParamsMeta.parametros["2026-10"].meta;
const badCanaisEmpty = clone(params);
badCanaisEmpty.canais_emergencia = [];
const badCanaisItem = clone(params);
badCanaisItem.canais_emergencia = [{ servico: "SAMU" }];
const badAvisoEmpty = clone(params);
badAvisoEmpty.aviso_legal = "   ";

const badBundleCalls = [
  () => avaliarGestanteERaps({ modo: "saude_mental_raps", publico_raps: "urgencia_crise" }),
  () => avaliarGestanteERaps({ modo: "saude_mental_raps", publico_raps: "urgencia_crise" }, null),
  () => avaliarGestanteERaps({ modo: "saude_mental_raps", publico_raps: "urgencia_crise" }, {}),
  () =>
    avaliarGestanteERaps(
      { modo: "saude_mental_raps", publico_raps: "urgencia_crise" },
      { aviso_legal: "x" },
    ),
  () =>
    avaliarGestanteERaps(
      { modo: "saude_mental_raps", publico_raps: "urgencia_crise" },
      { canais_emergencia: "not-array", aviso_legal: 123 },
    ),
  () => avaliarGestanteERaps({}, { parametros: {} }),
  () => avaliarGestanteERaps({}, missingSection),
  () => avaliarGestanteERaps({}, badPrazoZero),
  () => avaliarGestanteERaps({}, badPrazoStr),
  () => avaliarGestanteERaps({}, badPrazoFloat),
  () => avaliarGestanteERaps({}, badPrazoBool),
  () => avaliarGestanteERaps({}, badTel),
  () => avaliarGestanteERaps({}, badTelMissing),
  () => avaliarGestanteERaps({}, badBundleMeta),
  () => avaliarGestanteERaps({}, badDefaultComp),
  () => avaliarGestanteERaps({}, badParamsMeta),
  () => avaliarGestanteERaps({}, badCanaisEmpty),
  () => avaliarGestanteERaps({}, badCanaisItem),
  () => avaliarGestanteERaps({}, badAvisoEmpty),
  () => avaliarGestanteERaps({}, params, "toString"),
  () => avaliarGestanteERaps({}, params, null, "2026-13-01"),
];
const badBundleNotThrown = [];
for (let i = 0; i < badBundleCalls.length; i += 1) {
  try {
    badBundleCalls[i]();
    badBundleNotThrown.push(i);
  } catch {
    // esperado
  }
}

const customParams = clone(params);
customParams.parametros["2026-10"].gestante_raps.prazo_comunicacao_mp_horas = 48;
customParams.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "999";
const dynamicRes = avaliarGestanteERaps(
  {
    modo: "saude_mental_raps",
    modalidade_internacao: "involuntaria",
    horas_desde_internacao_involuntaria: 49,
    comunicacao_mp_realizada: false,
  },
  customParams,
);

const provRes = avaliarGestanteERaps({}, params, null, "2027-02-01");

console.log(JSON.stringify({ results, badNotThrown, badBundleNotThrown, dynamicRes, provRes }));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], (
        f"JS aceitou entrada inválida (índices): {js['badNotThrown']!r}"
    )
    assert js["badBundleNotThrown"] == [], (
        f"JS aceitou paramsBundle inválido (índices): {js['badBundleNotThrown']!r}"
    )

    compare_keys = (
        "modo",
        "status",
        "porta_entrada_recomendada",
        "exige_encaminhamento_previo",
        "prazo_comunicacao_mp_horas",
        "prazo_mp_excedido",
        "direitos_garantidos",
        "testes_neonatais_gratuitos",
        "alertas",
        "passos_praticos",
        "resumo",
        "citacoes",
        "versao_parametros",
        "provisional",
        "canais_emergencia",
        "aviso_legal",
    )
    for name, payload in scenarios.items():
        py_res = avaliar_gestante_e_raps(AvaliarGestanteRapsInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )

    py_prov = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(),
        reference_date=date(2027, 2, 1),
    )
    assert js["provRes"]["versao_parametros"] == py_prov.versao_parametros == "2027-01"
    assert js["provRes"]["provisional"] is py_prov.provisional is True

    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "gestante_raps": base.gestante_raps.model_copy(
                update={"prazo_comunicacao_mp_horas": 48}
            ),
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.gestante_raps.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    py_dyn = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=49,
            comunicacao_mp_realizada=False,
        )
    )
    py_dyn_dump = py_dyn.model_dump(mode="json")
    for key in compare_keys:
        assert js["dynamicRes"][key] == py_dyn_dump[key], (
            f"dynamic.{key}: js={js['dynamicRes'][key]!r} py={py_dyn_dump[key]!r}"
        )
    dyn_blob = " | ".join(
        [
            js["dynamicRes"]["resumo"],
            *js["dynamicRes"]["alertas"],
            *js["dynamicRes"]["passos_praticos"],
            *(f"{c['dispositivo']} {c['resumo']}" for c in js["dynamicRes"]["citacoes"]),
        ]
    )
    assert "48" in dyn_blob and "999" in dyn_blob
    assert "72h" not in dyn_blob and "136" not in dyn_blob


def test_python_js_parity_requerimentos(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    modelos = (
        "negativa_escrita_rn623",
        "nip_ans",
        "copia_prontuario_lgpd",
        "falta_medicamento_sus",
        "solicitacao_tfd",
        "manutencao_plano_arts_30_31",
    )
    scenarios: dict[str, dict[str, Any]] = {}
    for modelo in modelos:
        scenarios[f"{modelo}_com_checklist"] = {
            "tipo_modelo": modelo,
            "incluir_checklist_anexos": True,
        }
        scenarios[f"{modelo}_sem_checklist"] = {
            "tipo_modelo": modelo,
            "incluir_checklist_anexos": False,
        }

    script = r"""
import fs from "node:fs";
import { gerarRequerimentoAdministrativo } from "./web/js/paciente.js";
import { buildWebMcpTools } from "./web/js/webmcp.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = gerarRequerimentoAdministrativo(payload, params);
}

class CustomInput {
  constructor() {
    this.tipo_modelo = "nip_ans";
  }
}
const nullProto = Object.create(null);
nullProto.tipo_modelo = "nip_ans";
const symKey = Symbol("extra");
const withSym = { tipo_modelo: "nip_ans", [symKey]: true };
const withNonEnum = { tipo_modelo: "nip_ans" };
Object.defineProperty(withNonEnum, "extra_oculto", { value: 1, enumerable: false });

const badInputs = [
  null,
  undefined,
  [],
  {},
  nullProto,
  new CustomInput(),
  withSym,
  withNonEnum,
  { tipo_modelo: "inexistente" },
  { tipo_modelo: 123 },
  { tipo_modelo: null },
  { tipo_modelo: "nip_ans", incluir_checklist_anexos: "false" },
  { tipo_modelo: "nip_ans", incluir_checklist_anexos: 0 },
  { tipo_modelo: "nip_ans", incluir_checklist_anexos: 1 },
  { tipo_modelo: "nip_ans", incluir_checklist_anexos: null },
  { tipo_modelo: "nip_ans", extra: true },
  { tipo_modelo: "nip_ans", cpf: "123.456.789-01" },
  { tipo_modelo: "nip_ans", nome: "Maria" },
  { tipo_modelo: "copia_prontuario_lgpd", prontuario: "PR-123" },
  { tipo_modelo: "solicitacao_tfd", data_nascimento: "1990-01-01" },
  { tipo_modelo: "nip_ans", numero_protocolo: "999" },
];
const badNotThrown = [];
for (const bad of badInputs) {
  try {
    gerarRequerimentoAdministrativo(bad, params);
    badNotThrown.push(String(bad));
  } catch {
    // esperado
  }
}

const clone = () => JSON.parse(JSON.stringify(params));
const nullProtoBundle = Object.create(null);
Object.assign(nullProtoBundle, clone());
const noParametros = clone();
delete noParametros.parametros;
const emptyParametros = clone();
emptyParametros.parametros = {};
const badDefComp = clone();
badDefComp.default_competencia = "2099-01";
const badMetaVer = clone();
badMetaVer.parametros["2026-10"].meta.version = "   ";
const badMetaProv = clone();
badMetaProv.parametros["2026-10"].meta.provisional = "false";
const badMetaEff = clone();
badMetaEff.parametros["2026-10"].meta.effective_from = "01/10/2026";
const noFaltaSus = clone();
delete noFaltaSus.parametros["2026-10"].falta_sus;
const badOuvTel = clone();
badOuvTel.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "   ";
const noCanais = clone();
delete noCanais.canais_emergencia;
const emptyCanais = clone();
emptyCanais.canais_emergencia = [];
const badAviso = clone();
badAviso.aviso_legal = "";

const baseReq = { tipo_modelo: "nip_ans" };
const badBundleCalls = [
  ["missing_bundle", () => gerarRequerimentoAdministrativo(baseReq)],
  ["null_bundle", () => gerarRequerimentoAdministrativo(baseReq, null)],
  ["null_proto_bundle", () => gerarRequerimentoAdministrativo(baseReq, nullProtoBundle)],
  ["no_parametros", () => gerarRequerimentoAdministrativo(baseReq, noParametros)],
  ["empty_parametros", () => gerarRequerimentoAdministrativo(baseReq, emptyParametros)],
  ["bad_def_comp", () => gerarRequerimentoAdministrativo(baseReq, badDefComp)],
  ["bad_comp", () => gerarRequerimentoAdministrativo(baseReq, clone(), "2099-01")],
  ["bad_ref_date", () => gerarRequerimentoAdministrativo(baseReq, clone(), null, "2026-02-31")],
  ["bad_meta_ver", () => gerarRequerimentoAdministrativo(baseReq, badMetaVer)],
  ["bad_meta_prov", () => gerarRequerimentoAdministrativo(baseReq, badMetaProv)],
  ["bad_meta_eff", () => gerarRequerimentoAdministrativo(baseReq, badMetaEff)],
  ["no_falta_sus", () => gerarRequerimentoAdministrativo(baseReq, noFaltaSus)],
  ["bad_ouv_tel", () => gerarRequerimentoAdministrativo(baseReq, badOuvTel)],
  ["no_canais", () => gerarRequerimentoAdministrativo(baseReq, noCanais)],
  ["empty_canais", () => gerarRequerimentoAdministrativo(baseReq, emptyCanais)],
  ["bad_aviso", () => gerarRequerimentoAdministrativo(baseReq, badAviso)],
];
const badBundleNotThrown = [];
for (const [label, fn] of badBundleCalls) {
  try {
    fn();
    badBundleNotThrown.push(label);
  } catch {
    // esperado
  }
}

const dynParams = clone();
dynParams.parametros["2026-10"].falta_sus.ouvidoria_sus_telefone = "999";
const dynamicRes = gerarRequerimentoAdministrativo(
  { tipo_modelo: "falta_medicamento_sus" },
  dynParams,
  "2026-10",
);

const tools = buildWebMcpTools({
  paramsBundle: params,
  medsIndex: [],
  medsShards: {},
  cnesShards: {},
  pfpbShards: {},
});
const tfdTool = tools.find((t) => t.name === "avaliar_tfd_sus");
const recTool = tools.find((t) => t.name === "validar_receita_administrativa");
const hasMetroProp = Boolean(tfdTool.inputSchema.properties.deslocamento_regiao_metropolitana);
const tfdMetroExec = await tfdTool.execute({
  distancia_km: "80",
  deslocamento_regiao_metropolitana: true,
});
const now = new Date();
const yy = String(now.getFullYear());
const mm = String(now.getMonth() + 1).padStart(2, "0");
const dd = String(now.getDate()).padStart(2, "0");
const todayIso = `${yy}-${mm}-${dd}`;
const hasRecRefProp = Boolean(recTool.inputSchema.properties.data_referencia);
const recTodayExec = await recTool.execute({
  tipo_receita: "antimicrobiano",
  data_emissao: todayIso,
});
const recRefExec = await recTool.execute({
  tipo_receita: "antimicrobiano",
  data_emissao: "2026-10-01",
  dias_desde_emissao: 5,
  data_referencia: "2026-10-06",
});
const recFutureExec = await recTool.execute({
  tipo_receita: "antimicrobiano",
  data_emissao: "2030-01-01",
  dias_desde_emissao: 0,
});
const recMismatchExec = await recTool.execute({
  tipo_receita: "antimicrobiano",
  data_emissao: todayIso,
  dias_desde_emissao: 5,
});
const recBadRefExec = await recTool.execute({
  tipo_receita: "simples",
  data_referencia: "01/10/2026",
});
const recEmptyRefExec = await recTool.execute({
  tipo_receita: "simples",
  data_referencia: "",
});
const recRefWithSym = { tipo_receita: "simples", data_referencia: "2026-10-06", [symKey]: true };
const recSymExec = await recTool.execute(recRefWithSym);

const cloneCheckParams = clone();
const beforeNumero = cloneCheckParams.canais_emergencia[0].numero;
const cloneRes = gerarRequerimentoAdministrativo({ tipo_modelo: "nip_ans" }, cloneCheckParams);
cloneRes.canais_emergencia[0].numero = "000";
cloneRes.canais_emergencia.push({ servico: "x", numero: "y", descricao: "z", url_oficial: "w" });
const canaisClonedOk =
  cloneCheckParams.canais_emergencia[0].numero === beforeNumero &&
  cloneCheckParams.canais_emergencia.length === params.canais_emergencia.length;

console.log(JSON.stringify({
  results,
  badNotThrown,
  badBundleNotThrown,
  dynamicRes,
  hasMetroProp,
  hasRecRefProp,
  tfdMetroExec,
  recTodayExec,
  recRefExec,
  recFutureExec,
  recMismatchExec,
  recBadRefExec,
  recEmptyRefExec,
  recSymExec,
  canaisClonedOk,
}));
"""
    js = _run_node(script, {"scenarios": scenarios})
    assert js["badNotThrown"] == [], f"JS aceitou entrada inválida: {js['badNotThrown']!r}"
    assert js["badBundleNotThrown"] == [], (
        f"JS aceitou bundle inválido: {js['badBundleNotThrown']!r}"
    )
    assert js["hasMetroProp"] is True
    assert js["hasRecRefProp"] is True
    assert js["tfdMetroExec"]["ok"] is True
    assert js["tfdMetroExec"]["resultado"]["elegivel"] is False
    assert js["recTodayExec"]["ok"] is True
    assert js["recTodayExec"]["resultado"]["receita_valida"] is True
    assert js["recRefExec"]["ok"] is True
    assert js["recRefExec"]["resultado"]["receita_valida"] is True
    assert js["recRefExec"]["resultado"]["data_limite_iso"] == "2026-10-11"
    assert js["recFutureExec"]["ok"] is False
    assert js["recMismatchExec"]["ok"] is False
    assert js["recBadRefExec"]["ok"] is False
    assert js["recEmptyRefExec"]["ok"] is False
    assert js["recSymExec"]["ok"] is False
    assert js["canaisClonedOk"] is True

    compare_keys = (
        "tipo_modelo",
        "titulo",
        "destinatario_sugerido",
        "base_legal",
        "texto_modelo",
        "checklist_anexos",
        "orientacao_envio",
        "placeholders_utilizados",
        "resumo",
        "citacoes",
        "canais_emergencia",
        "aviso_legal",
    )
    for name, payload in scenarios.items():
        py_res = gerar_requerimento_administrativo(GerarRequerimentoInput.model_validate(payload))
        py_dump = py_res.model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_dump[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_dump[key]!r}"
            )

    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.requerimentos.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    py_dyn = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="falta_medicamento_sus")
    ).model_dump(mode="json")
    for key in compare_keys:
        assert js["dynamicRes"][key] == py_dyn[key], (
            f"dynamic.{key}: js={js['dynamicRes'][key]!r} py={py_dyn[key]!r}"
        )
    dyn_blob = " | ".join(
        [
            js["dynamicRes"]["titulo"],
            js["dynamicRes"]["destinatario_sugerido"],
            js["dynamicRes"]["base_legal"],
            js["dynamicRes"]["orientacao_envio"],
            js["dynamicRes"]["resumo"],
            *(f"{c['dispositivo']} {c['resumo']}" for c in js["dynamicRes"]["citacoes"]),
        ]
    )
    assert "999" in dyn_blob
    assert "136" not in dyn_blob

    # Guardrails normativos e Zero-PII em UI / docs
    root = Path(__file__).resolve().parent.parent
    index_html = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert 'type="date"' not in index_html
    assert 'id="tfd-regiao-metropolitana"' in index_html
    assert 'id="rec-dias"' in index_html and 'value=""' in index_html
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "validity?.badInput" in app_js
    assert 'readOptionalNonNegIntInput("rec-dias"' in app_js
    assert 'readOptionalNonNegIntInput(\n            "pront-anos"' in app_js
    assert 'readOptionalNonNegIntInput(\n            "pront-dias"' in app_js
    assert 'readOptionalNonNegIntInput(\n            "raps-horas"' in app_js
    assert "const refDateIso = payload.data_emissao ? todayIsoLocal() : null;" in app_js
    assert 'p.unidade === "dias_corridos" ? "dias corridos" : p.unidade' in app_js
    for rel_path in (
        "web/index.html",
        "web/llms.txt",
        "web/llms-full.txt",
        "README.md",
        "web/js/paciente.js",
        "web/js/app.js",
        "web/js/catalog.js",
        "web/js/webmcp.js",
    ):
        text = (root / rel_path).read_text(encoding="utf-8")
        assert "Parecer CFM nº 3/2014" not in text, rel_path
        assert "null dias" not in text, rel_path
        assert "None dias" not in text, rel_path
        assert "> 50 km" not in text, rel_path
        assert "&gt; 50 km" not in text, rel_path
        assert "supera 50 km" not in text, rel_path


def test_parity_ans_operadoras_and_loader() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    op_payload: dict[str, Any] = {
        "schema_version": 2,
        "snapshot_tag": "parity-2026-12",
        "ano_base_idss": "2024",
        "competencia_igr": "2026-10",
        "competencia_nip": "2026-11",
        "modalidades": [
            "Seguradora Especializada em Saúde",
            "Medicina de Grupo",
            "Odontologia de Grupo",
        ],
        "ufs": ["SP", "RJ", "MG"],
        "municipios": ["São Paulo", "Rio de Janeiro", "Belo Horizonte"],
        "rows": [
            [
                "000582",
                "PORTO SEGURO - SEGURO SAÚDE S/A",
                "Porto Saúde",
                0,
                0,
                0,
                1,
                "0.7",
                "2024",
                "76.9",
                "2026-10",
                "88.5",
                "2026-11",
                "2000-01-15",
                None,
            ],
            [
                "005711",
                "BRADESCO SAÚDE S.A.",
                "Bradesco Saúde",
                0,
                1,
                1,
                1,
                "0.99995",
                "2024",
                "86.97",
                "2026-10",
                "91.00",
                "2026-11",
                "0099-01-01",
                None,
            ],
            [
                "300730",
                "SAÚDE VIDA ASSISTÊNCIA LTDA.",
                "União Médica",
                1,
                0,
                0,
                1,
                "0.6100",
                "2024",
                "12.50",
                "2026-10",
                "79.25",
                "2026-11",
                "2008-03-10",
                None,
            ],
            [
                "410942",
                "PORTO SEGURO ANTIGO S/C LTDA",
                "Porto Seguro Antigo",
                1,
                0,
                0,
                0,
                None,
                None,
                None,
                None,
                None,
                None,
                "2000-03-23",
                "2003-12-19",
            ],
            [
                "420001",
                "OPERADORA NUMERICA 000582 LTDA",
                "Vida 000582",
                1,
                2,
                2,
                1,
                "0.7000",
                "2024",
                "20.00",
                "2026-10",
                "80.00",
                "2026-11",
                "2012-07-01",
                None,
            ],
        ],
    }

    gz_bytes = gzip.compress(
        json.dumps(op_payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        ),
        mtime=0,
    )
    gz_sha = hashlib.sha256(gz_bytes).hexdigest()
    gz_b64 = base64.b64encode(gz_bytes).decode("ascii")
    valid_manifest = {
        "schema_version": 2,
        "dataset": "operadoras_ans",
        "filename": "operadoras-ans.json.gz",
        "sha256": gz_sha,
        "byte_size": len(gz_bytes),
        "record_count": len(op_payload["rows"]),
    }

    scenarios: dict[str, tuple[dict[str, Any], bool]] = {
        "exact_reg": ({"consulta": "000582"}, True),
        "accent_case": ({"consulta": "Saúde"}, True),
        "multi_token": ({"consulta": "porto seguro"}, True),
        "filter_uf_sit": (
            {"consulta": "porto", "uf": "SP", "situacao": "cancelada", "limite": 1},
            True,
        ),
        "filter_active_limit": ({"consulta": "saude", "situacao": "ativa", "limite": 2}, True),
        "low_year_date": ({"consulta": "005711"}, True),
        "zero_hits": ({"consulta": "inexistente"}, True),
        "symbols_only": ({"consulta": "§§"}, True),
        "missing_payload": ({"consulta": "porto"}, False),
    }

    js_url = (ROOT / "web" / "js" / "ans.js").as_uri()
    script = f"""
import {{ consultarOperadoraAns, loadOperadorasAns }} from {json.dumps(js_url)};

const paramsBundle = {json.dumps(params_bundle, ensure_ascii=False)};
const payload = {json.dumps(op_payload, ensure_ascii=False)};
const validManifest = {json.dumps(valid_manifest, ensure_ascii=False)};
const gzBytes = Uint8Array.from(Buffer.from({json.dumps(gz_b64)}, "base64"));
const scenarios = {json.dumps(scenarios, ensure_ascii=False)};

const results = {{}};
for (const [name, [inp, usePayload]] of Object.entries(scenarios)) {{
  results[name] = consultarOperadoraAns(inp, {{
    payload: usePayload ? payload : null,
    paramsBundle,
  }});
}}

const mustThrow = (label, fn) => {{
  let threw = false;
  try {{ fn(); }} catch {{ threw = true; }}
  if (!threw) throw new Error("Expected throw for: " + label);
}};
const mustReject = async (label, fn) => {{
  let threw = false;
  try {{ await fn(); }} catch {{ threw = true; }}
  if (!threw) throw new Error("Expected async reject for: " + label);
}};

// Strict input rejections
mustThrow("null input", () => consultarOperadoraAns(null));
mustThrow("array input", () => consultarOperadoraAns(["porto"]));
mustThrow("string input", () => consultarOperadoraAns("porto"));
mustThrow(
  "null-proto input",
  () => consultarOperadoraAns(Object.assign(Object.create(null), {{ consulta: "porto" }})),
);
class Custom {{ constructor() {{ this.consulta = "porto"; }} }}
mustThrow("custom proto", () => consultarOperadoraAns(new Custom()));
mustThrow(
  "symbol key input",
  () => consultarOperadoraAns({{ consulta: "porto", [Symbol("x")]: 1 }}),
);
mustThrow("extra key input", () => consultarOperadoraAns({{ consulta: "porto", extra: 1 }}));
mustThrow(
  "proto pollution constructor",
  () => consultarOperadoraAns({{ consulta: "porto", constructor: 1 }}),
);
mustThrow(
  "proto pollution toString",
  () => consultarOperadoraAns({{ consulta: "porto", toString: "x" }}),
);
const protoPayload = JSON.parse('{{"consulta":"porto","__proto__":{{"a":1}}}}');
mustThrow("proto pollution __proto__", () => consultarOperadoraAns(protoPayload));
mustThrow("neg zero limite", () => consultarOperadoraAns({{ consulta: "porto", limite: -0 }}));
mustThrow("bool limite", () => consultarOperadoraAns({{ consulta: "porto", limite: true }}));
mustThrow("string limite", () => consultarOperadoraAns({{ consulta: "porto", limite: "10" }}));
mustThrow("float limite", () => consultarOperadoraAns({{ consulta: "porto", limite: 10.5 }}));
mustThrow("NaN limite", () => consultarOperadoraAns({{ consulta: "porto", limite: NaN }}));
mustThrow(
  "Infinity limite",
  () => consultarOperadoraAns({{ consulta: "porto", limite: Infinity }}),
);
mustThrow("ctrl char", () => consultarOperadoraAns({{ consulta: "porto\\n" }}));
mustThrow("nul char", () => consultarOperadoraAns({{ consulta: "po\\x00rto" }}));
mustThrow("del char", () => consultarOperadoraAns({{ consulta: "porto\\x7f" }}));
mustThrow("lowercase uf", () => consultarOperadoraAns({{ consulta: "porto", uf: "sp" }}));
mustThrow("padded uf", () => consultarOperadoraAns({{ consulta: "porto", uf: " SP" }}));
mustThrow(
  "padded situacao",
  () => consultarOperadoraAns({{ consulta: "porto", situacao: "ativa " }}),
);
mustThrow(
  "pii key",
  () => consultarOperadoraAns({{ consulta: "porto", cpf: "123.456.789-01" }}),
);
mustThrow("pii text", () => consultarOperadoraAns({{ consulta: "CID-10: E11.9" }}));
mustThrow(
  "options null proto",
  () => consultarOperadoraAns({{ consulta: "porto" }}, Object.create(null)),
);
mustThrow(
  "options symbol key",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ [Symbol("o")]: 1 }}),
);
mustThrow(
  "options extra key",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ bogus: true }}),
);

// Strict payload rejections
mustThrow(
  "payload extra key",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: {{ ...payload, extra: 1 }} }}),
);
mustThrow(
  "payload symbol key",
  () => consultarOperadoraAns(
    {{ consulta: "porto" }},
    {{ payload: {{ ...payload, [Symbol("p")]: 1 }} }},
  ),
);
const badDup = structuredClone(payload);
badDup.rows.push([...badDup.rows[0]]);
mustThrow(
  "payload duplicate registro_ans",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badDup }}),
);
const badHugeIgr = structuredClone(payload);
badHugeIgr.rows[0][9] = "9".repeat(29);
mustThrow(
  "payload huge igr",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badHugeIgr }}),
);
const badIdss = structuredClone(payload);
badIdss.rows[0][7] = "1.0001";
mustThrow(
  "payload idss > 1",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badIdss }}),
);
const badNip = structuredClone(payload);
badNip.rows[0][11] = "100.01";
mustThrow(
  "payload nip > 100",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badNip }}),
);
const badIgr = structuredClone(payload);
badIgr.rows[0][9] = "-1.00";
mustThrow(
  "payload negative igr",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badIgr }}),
);
const badDate = structuredClone(payload);
badDate.rows[0][13] = "2025-02-29";
mustThrow(
  "payload invalid calendar date",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badDate }}),
);
const badZeroYear = structuredClone(payload);
badZeroYear.rows[0][13] = "0000-01-01";
mustThrow(
  "payload year 0000",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badZeroYear }}),
);
const badIdxNegZero = structuredClone(payload);
badIdxNegZero.rows[0][3] = -0;
mustThrow(
  "payload -0 index",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badIdxNegZero }}),
);
const badSparse = structuredClone(payload);
delete badSparse.rows[0];
mustThrow(
  "payload sparse rows",
  () => consultarOperadoraAns({{ consulta: "porto" }}, {{ payload: badSparse }}),
);

// Mock CacheStorage + fetch for loadOperadorasAns
const cacheMap = new Map();
let fetchCalls = 0;
globalThis.caches = {{
  async open() {{
    return {{
      async match(k) {{
        return cacheMap.has(k) ? new Response(cacheMap.get(k)) : undefined;
      }},
      async put(k, resp) {{
        cacheMap.set(k, new Uint8Array(await resp.arrayBuffer()));
      }},
      async delete(k) {{
        cacheMap.delete(k);
      }},
    }};
  }},
}};
globalThis.fetch = async () => {{
  fetchCalls += 1;
  return new Response(gzBytes, {{ status: 200 }});
}};

const loaded1 = await loadOperadorasAns(
  validManifest,
  {{ baseUrl: "https://local.test/ans/", cacheName: "t1" }},
);
const origName = loaded1.rows[0][1];
loaded1.rows[0][1] = "MUTATED!";
const loaded2 = await loadOperadorasAns(
  validManifest,
  {{ baseUrl: "https://local.test/ans/", cacheName: "t1" }},
);
const memCacheReused = fetchCalls === 1;
const cacheImmutable = loaded2.rows[0][1] === origName;

const loadedRel = await loadOperadorasAns(validManifest, {{ baseUrl: "./data/ans/" }});
const relOk = loadedRel.rows.length === payload.rows.length;

// Reject invalid manifests and insecure URLs
await mustReject(
  "null-proto manifest",
  () => loadOperadorasAns(Object.assign(Object.create(null), validManifest)),
);
await mustReject(
  "extra key manifest",
  () => loadOperadorasAns({{ ...validManifest, extra: 1 }}),
);
await mustReject(
  "symbol key manifest",
  () => loadOperadorasAns({{ ...validManifest, [Symbol("m")]: 1 }}),
);
const mNoSchema = {{ ...validManifest }};
delete mNoSchema.schema_version;
await mustReject("missing schema_version", () => loadOperadorasAns(mNoSchema));
const mNoSize = {{ ...validManifest }};
delete mNoSize.byte_size;
await mustReject("missing byte_size", () => loadOperadorasAns(mNoSize));
const mNoCount = {{ ...validManifest }};
delete mNoCount.record_count;
await mustReject("missing record_count", () => loadOperadorasAns(mNoCount));
await mustReject(
  "insecure http baseUrl",
  () => loadOperadorasAns(validManifest, {{ baseUrl: "http://insecure.test/ans/" }}),
);
await mustReject(
  "protocol-relative baseUrl",
  () => loadOperadorasAns(validManifest, {{ baseUrl: "//insecure.test/ans/" }}),
);
await mustReject(
  "traversal filename",
  () => loadOperadorasAns({{ ...validManifest, filename: "../operadoras-ans.json.gz" }}),
);
await mustReject(
  "uppercase filename",
  () => loadOperadorasAns({{ ...validManifest, filename: "BAD.json.gz" }}),
);
await mustReject(
  "uppercase sha256",
  () => loadOperadorasAns({{ ...validManifest, sha256: validManifest.sha256.toUpperCase() }}),
);
await mustReject(
  "bad byte_size",
  () => loadOperadorasAns(
    {{ ...validManifest, byte_size: validManifest.byte_size + 1 }},
    {{ baseUrl: "https://local.test/bad-size/" }},
  ),
);
await mustReject(
  "bad record_count",
  () => loadOperadorasAns(
    {{ ...validManifest, record_count: 999 }},
    {{ baseUrl: "https://local.test/bad-count/" }},
  ),
);

// Corrupt cache eviction check
const corruptKey =
  "https://local.test/corrupt/operadoras-ans.json.gz?sha256=" + validManifest.sha256;
cacheMap.set(corruptKey, new Uint8Array([1, 2, 3, 4]));
const beforeCorruptFetch = fetchCalls;
await loadOperadorasAns(
  validManifest,
  {{ baseUrl: "https://local.test/corrupt/", cacheName: "t1" }},
);
const evictedAndRefetched = fetchCalls === beforeCorruptFetch + 1;

console.log(JSON.stringify({{
  results,
  loadedRows: loaded1.rows.length,
  loaded2Rows: loaded2.rows.length,
  memCacheReused,
  cacheImmutable,
  relOk,
  evictedAndRefetched,
}}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    js = json.loads(proc.stdout)
    assert js["loadedRows"] == len(op_payload["rows"])
    assert js["loaded2Rows"] == len(op_payload["rows"])
    assert js["memCacheReused"] is True
    assert js["cacheImmutable"] is True
    assert js["relOk"] is True
    assert js["evictedAndRefetched"] is True

    compare_keys = (
        "consulta",
        "uf_filtrada",
        "situacao_filtrada",
        "limite",
        "fonte_dados",
        "ano_base_idss",
        "competencia_igr",
        "competencia_nip",
        "total_encontrado",
        "resultados",
        "resumo",
        "aviso_nao_comercial",
        "citacoes",
        "canais_emergencia",
        "aviso_legal",
    )
    for name, (inp, use_payload) in scenarios.items():
        py_res = consultar_operadora_ans(
            ConsultarOperadoraAnsInput.model_validate(inp),
            payload=op_payload if use_payload else None,
        ).model_dump(mode="json")
        js_res = js["results"][name]
        for key in compare_keys:
            assert js_res[key] == py_res[key], (
                f"{name}.{key}: js={js_res[key]!r} py={py_res[key]!r}"
            )


def test_cesta_medicamentos_python_js_parity() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js não disponível no ambiente.")

    cesta_index: list[list[Any]] = [
        [
            "LOSARTANA POTASSICA",
            "Losartana potássica",
            ["COZAAR"],
            "L",
            FLAG_FARMACIA_POPULAR | FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
        ],
        [
            "AMOXICILINA",
            "Amoxicilina",
            ["AMOXIL"],
            "A",
            FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
        ],
        [
            "ADALIMUMABE",
            "Adalimumabe",
            ["HUMIRA"],
            "A",
            FLAG_RENAME_CEAF | FLAG_TEM_PRECO_CMED,
        ],
        [
            "OSELTAMIVIR",
            "Oseltamivir",
            ["TAMIFLU"],
            "O",
            FLAG_RENAME_CESAF | FLAG_TEM_PRECO_CMED,
        ],
        [
            "VAREJO COM GENERICO",
            "Varejo com genérico",
            ["MARCA REF"],
            "V",
            FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
        ],
        [
            "VAREJO SO MARCA",
            "Varejo só marca",
            ["MARCA UNICA"],
            "V",
            FLAG_TEM_PRECO_CMED,
        ],
        [
            "MULTI SUS",
            "Multi SUS",
            [],
            "M",
            FLAG_RENAME_CESAF | FLAG_RENAME_CEAF,
        ],
        [
            "VALSARTANA",
            "Valsartana",
            [],
            "V",
            FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
        ],
        [
            "TESTE FLOAT",
            "Teste Float",
            [],
            "T",
            FLAG_TEM_PRECO_CMED,
        ],
    ]
    cesta_shards: dict[str, dict[str, Any]] = {
        "L": {
            "items": {
                "LOSARTANA POTASSICA": {
                    "a": [
                        ["LOSARTANA GEN", "Genérico", "1001", "EMS", "C9A", "Válido"],
                        ["COZAAR", "Novo", "1002", "MSD", "C9A", "Válido"],
                    ],
                    "c": [
                        [
                            "COZAAR",
                            "50 MG COM X 30",
                            "MSD",
                            "1002",
                            3000,
                            {"17": 4300, "18": 4500, "20": 4700, "20.5": 4750, "22": 4900},
                            2000,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "LOSARTANA GEN",
                            "50 MG COM X 30",
                            "EMS",
                            "1001",
                            900,
                            {"17": 1500, "18": 1686, "20": 1728, "20.5": 1750, "22": 1800},
                            700,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "LOSARTANA 100",
                            "100 MG COM X 30",
                            "MSD",
                            "1003",
                            4000,
                            {"18": 6000},
                            3000,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                    ],
                    "r": [["CBAF", "50 mg", "Anexo I"]],
                }
            }
        },
        "A": {
            "items": {
                "AMOXICILINA": {
                    "a": [["AMOXICILINA", "Genérico", "2001", "MEDLEY", "J1C", "Válido"]],
                    "c": [
                        [
                            "AMOXIL",
                            "500 MG CAP X 21",
                            "GSK",
                            "2002",
                            2000,
                            {"17": 3100, "18": 3200, "22": 3500},
                            1500,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "AMOXICILINA",
                            "500 MG CAP X 21",
                            "MEDLEY",
                            "2001",
                            1000,
                            {"17": 1900, "18": 1999, "22": 2150},
                            900,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                    ],
                },
                "ADALIMUMABE": {
                    "a": [["HUMIRA", "Biológico", "3001", "ABBVIE", "L4A", "Ativo"]],
                    "c": [
                        [
                            "HUMIRA",
                            "40 MG SOL INJ",
                            "ABBVIE",
                            "3001",
                            400000,
                            {"18": 500000, "22": 525000},
                            380000,
                            1,
                            1,
                            "Tarja Vermelha",
                        ]
                    ],
                },
            }
        },
        "O": {
            "items": {
                "OSELTAMIVIR": {
                    "a": [["TAMIFLU", "Novo", "4001", "ROCHE", "J5B", "Válido"]],
                    "c": [
                        [
                            "TAMIFLU",
                            "75 MG CAP X 10",
                            "ROCHE",
                            "4001",
                            15000,
                            {"18": 20000, "22": 21000},
                            12000,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                }
            }
        },
        "V": {
            "items": {
                "VAREJO COM GENERICO": {
                    "a": [
                        ["GENERICO BETA", "Genérico", "5001", "LAB B", "X1", "Válido"],
                        ["GENERICO ALFA", "Genérico", "5002", "LAB A", "X1", "Válido"],
                        ["MARCA REF", "Novo", "5003", "LAB M", "X1", "Válido"],
                    ],
                    "c": [
                        [
                            "MARCA REF",
                            "10 MG COM X 30",
                            "LAB M",
                            "5003",
                            2000,
                            {"18": 3000, "22": 3200},
                            1500,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "GENERICO BETA",
                            "10 MG COM X 30",
                            "LAB B",
                            "5001",
                            1000,
                            {"18": 1500, "22": 1600},
                            800,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "GENERICO ALFA",
                            "10 MG COM X 30",
                            "LAB A",
                            "5002",
                            900,
                            {"18": 1200, "22": 1280},
                            700,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                    ],
                },
                "VAREJO SO MARCA": {
                    "a": [["MARCA UNICA", "Novo", "6001", "LAB U", "X2", "Válido"]],
                    "c": [
                        [
                            "MARCA UNICA",
                            "20 MG COM X 30",
                            "LAB U",
                            "6001",
                            3000,
                            {"18": 4000, "22": 4200},
                            2500,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                },
                "VALSARTANA": {
                    "a": [["VALSARTANA GEN", "Genérico", "7001", "EMS", "C9", "Válido"]],
                    "c": [
                        [
                            "VALSARTANA GEN",
                            "50 MG COM X 30",
                            "EMS",
                            "7001",
                            500,
                            {"18": 1000},
                            400,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                },
            }
        },
        "T": {
            "items": {
                "TESTE FLOAT": {
                    "a": [["TESTE", "Novo", "8001", "LAB", "X", "Válido"]],
                    "c": [
                        [
                            "TESTE",
                            "10 MG",
                            "LAB",
                            "8001",
                            10,
                            {"18": 1999},
                            10,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                }
            }
        },
    }

    scenarios: dict[str, dict[str, Any]] = {
        "mixed_sp": {
            "uf": "SP",
            "meses_projecao": 12,
            "itens": [
                {"consulta": "losartana", "caixas_por_mes": 2},
                {"consulta": "amoxicilina", "caixas_por_mes": 1},
                {"consulta": "adalimumabe", "caixas_por_mes": 1},
                {"consulta": "oseltamivir", "caixas_por_mes": 1},
                {"consulta": "varejo com generico", "caixas_por_mes": 1},
                {"consulta": "varejo so marca", "caixas_por_mes": 1},
                {"consulta": "multi sus", "caixas_por_mes": 1},
                {"consulta": "inexistente xyz", "caixas_por_mes": 1},
            ],
        },
        "uf_rj": {
            "uf": "RJ",
            "meses_projecao": 6,
            "itens": [
                {"consulta": "losartana 50 mg", "caixas_por_mes": 2},
                {"consulta": "varejo com generico", "caixas_por_mes": 1},
            ],
        },
        "uf_al": {
            "uf": "AL",
            "meses_projecao": 12,
            "itens": [{"consulta": "losartana 50 mg", "caixas_por_mes": 1}],
        },
        "uf_ma_nearest": {
            "uf": "MA",
            "meses_projecao": 12,
            "itens": [{"consulta": "losartana 50 mg", "caixas_por_mes": 1}],
        },
        "paid_mixed_and_precision": {
            "uf": "SP",
            "meses_projecao": 12,
            "itens": [
                {
                    "consulta": "varejo com generico",
                    "caixas_por_mes": 2,
                    "preco_referencia_pago_brl": "35.00",
                },
                {
                    "consulta": "varejo so marca",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "+40,00",
                },
                {
                    "consulta": "amoxicilina",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "10.00",
                },
                {
                    "consulta": "teste float",
                    "caixas_por_mes": 3,
                    "preco_referencia_pago_brl": "0,10",
                },
                {
                    "consulta": "inexistente abc",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "0.20",
                },
                {"consulta": "losartana", "caixas_por_mes": 1},
            ],
        },
        "cross_ingredient_and_missing_dose": {
            "uf": "SP",
            "itens": [
                {"consulta": "sartana", "caixas_por_mes": 1},
                {"consulta": "losartana 250 mg", "caixas_por_mes": 1},
            ],
        },
    }

    script = r"""
import fs from "node:fs";
import { planejarCestaMedicamentos } from "./web/js/medicamentos.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const results = {};
for (const [name, payload] of Object.entries(input.scenarios)) {
  results[name] = planejarCestaMedicamentos(payload, {
    paramsBundle: params,
    indexItems: input.index,
    shardByKey: input.shards,
  });
}

const throws = (fn) => {
  try {
    fn();
    return false;
  } catch {
    return true;
  }
};

const nullProtoInput = Object.create(null);
nullProtoInput.uf = "SP";
nullProtoInput.itens = [{ consulta: "losartana", caixas_por_mes: 1 }];

const symInput = {
  uf: "SP",
  itens: [{ consulta: "losartana", caixas_por_mes: 1 }],
  [Symbol("x")]: 1,
};
const symItem = {
  consulta: "losartana",
  caixas_por_mes: 1,
  [Symbol("y")]: 2,
};
const symOpts = {
  paramsBundle: params,
  [Symbol("z")]: 3,
};

const okItem = { consulta: "losartana", caixas_por_mes: 1 };
const okIn = { uf: "SP", itens: [okItem] };
const call = (inp, opts = { paramsBundle: params }) =>
  () => planejarCestaMedicamentos(inp, opts);

const badAllThrew = [
  call(null),
  call([]),
  call(nullProtoInput),
  call(symInput),
  call({ uf: "SP", itens: [symItem] }),
  call(okIn, symOpts),
  call(okIn, {}),
  call(okIn, { paramsBundle: {} }),
  call({ uf: "SP", itens: [{ consulta: "losartana", caixas_por_mes: -0 }] }),
  call({ uf: "SP", meses_projecao: -0, itens: [okItem] }),
  call({ uf: "SP", meses_projecao: null, itens: [okItem] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: -0 }] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: "-0.00" }] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: 12.5 }] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: true }] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: "1e2" }] }),
  call({
    uf: "SP",
    itens: [{ ...okItem, preco_referencia_pago_brl: "\u0661\u0660.\u0660\u0660" }],
  }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: "10.123" }] }),
  call({ uf: "SP", itens: [{ ...okItem, preco_referencia_pago_brl: "1000000.01" }] }),
  call({ uf: "sp", itens: [okItem] }),
  call({ uf: "SP", extra: 1, itens: [okItem] }),
  call({ uf: "SP", cpf: "123.456.789-01", itens: [okItem] }),
  call({ uf: "SP", itens: [{ consulta: "losartana\n", caixas_por_mes: 1 }] }),
  call(okIn, {
    paramsBundle: params,
    indexItems: [["LOSARTANA POTASSICA", "Losartana potássica", [], "L", 32]],
    shardByKey: {
      L: {
        items: {
          "LOSARTANA POTASSICA": {
            a: [],
            c: [["COZAAR", "50 MG", "MSD", "1", 1000, { abc: 100 }, 500, 0, 0, ""]],
          },
        },
      },
    },
  }),
  call(okIn, {
    paramsBundle: params,
    indexItems: [["LOSARTANA POTASSICA", "Losartana potássica", [], "L", 32]],
    shardByKey: {
      L: {
        items: {
          "LOSARTANA POTASSICA": {
            a: [],
            c: [["COZAAR", "50 MG", "MSD", "1", 1000, { "18": 12.5 }, 500, 0, 0, ""]],
          },
        },
      },
    },
  }),
].every(throws);

const protoSafe = planejarCestaMedicamentos(
  { uf: "SP", itens: [{ consulta: "proto", caixas_por_mes: 1 }] },
  {
    paramsBundle: params,
    indexItems: [["PROTO", "Proto", [], "toString", 32]],
    shardByKey: {},
  },
);

const missingAvisoThrew = throws(() =>
  planejarCestaMedicamentos(okIn, {
    paramsBundle: { ...params, aviso_legal: "   " },
  }),
);
const missingCanaisThrew = throws(() =>
  planejarCestaMedicamentos(okIn, {
    paramsBundle: { ...params, canais_emergencia: [] },
  }),
);
let nullProtoItemErr = "";
try {
  const npItem = Object.create(null);
  npItem.consulta = "losartana";
  npItem.caixas_por_mes = 1;
  planejarCestaMedicamentos({ uf: "SP", itens: [npItem] }, { paramsBundle: params });
} catch (err) {
  nullProtoItemErr = String(err && err.message ? err.message : err);
}

process.stdout.write(
  JSON.stringify({
    results,
    badAllThrew,
    protoSafe,
    missingAvisoThrew,
    missingCanaisThrew,
    nullProtoItemErr,
  }),
);
"""
    js = _run_node(
        script,
        {"scenarios": scenarios, "index": cesta_index, "shards": cesta_shards},
    )
    assert js["badAllThrew"] is True
    assert js["missingAvisoThrew"] is True
    assert js["missingCanaisThrew"] is True
    assert "Item 0 inválido em 'itens'" in js["nullProtoItemErr"]
    assert js["protoSafe"]["itens"][0]["pmc_unitario_brl"] is None

    for name, payload in scenarios.items():
        py_res = planejar_cesta_medicamentos(
            PlanejarCestaMedicamentosInput.model_validate(payload),
            index_items=cesta_index,
            shard_loader=lambda key: cesta_shards.get(key),
        ).model_dump(mode="json")
        js_res = js["results"][name]
        assert js_res == py_res, f"Divergência Python↔JS no cenário '{name}'!"


def test_cesta_review_regressions_python_js_parity() -> None:
    if shutil.which("node") is None:
        pytest.skip("Node.js não disponível no ambiente.")

    # Non-ASCII folding parity (Finding #5) + duplicate roteiro (Finding #12)
    unicode_index: list[list[Any]] = [
        ["\u0391\u0392", "Greek AB", [], "0", FLAG_TEM_PRECO_CMED],
        ["50G LEVOTIROXINA", "Levotiroxina 50", [], "0", FLAG_TEM_PRECO_CMED],
        ["-BLOQUEADOR", "Bloqueador", [], "0", FLAG_TEM_PRECO_CMED],
        ["-TESTE", "Teste", [], "0", FLAG_TEM_PRECO_CMED],
        ["LOSARTANA POTASSICA", "Losartana potássica", [], "L", FLAG_FARMACIA_POPULAR],
    ]
    unicode_payload: dict[str, Any] = {
        "uf": "SP",
        "meses_projecao": 12,
        "itens": [
            {"consulta": "\u03b1\u03b2", "caixas_por_mes": 1},
            {"consulta": "50\u00b5g levotiroxina", "caixas_por_mes": 1},
            {"consulta": "\u03b2-bloqueador", "caixas_por_mes": 1},
            {"consulta": "\u00df-teste", "caixas_por_mes": 1},
            {"consulta": "losartana", "caixas_por_mes": 1},
            {"consulta": "losartana potassica", "caixas_por_mes": 2},
        ],
    }

    # Built-in PFPB false-positive guard (Finding #1)
    pfpb_guard_queries = [
        "dipirona",
        "cloridrato de sertralina",
        "fluoxetina",
        "venlafaxina",
        "sulfato de morfina",
        "maleato de dexclorfeniramina",
        "besilato de levamlodipino",
        "insulina glargina",
        "insulina lispro",
        "tartarato de metoprolol",
        "losartana + hidroclorotiazida",
        "losartana potassica 100 mg",
        "cloridrato de metformina 1000 mg",
    ]
    pfpb_payload: dict[str, Any] = {
        "uf": "SP",
        "meses_projecao": 12,
        "itens": [{"consulta": q, "caixas_por_mes": 1} for q in pfpb_guard_queries],
    }

    script = r"""
import fs from "node:fs";
import { planejarCestaMedicamentos } from "./web/js/medicamentos.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const unicodeRes = planejarCestaMedicamentos(input.unicodePayload, {
  paramsBundle: params,
  indexItems: input.unicodeIndex,
});
const pfpbRes = planejarCestaMedicamentos(input.pfpbPayload, {
  paramsBundle: params,
});
process.stdout.write(JSON.stringify({ unicodeRes, pfpbRes }));
"""
    js = _run_node(
        script,
        {
            "unicodeIndex": unicode_index,
            "unicodePayload": unicode_payload,
            "pfpbPayload": pfpb_payload,
        },
    )

    py_unicode = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput.model_validate(unicode_payload),
        index_items=unicode_index,
    ).model_dump(mode="json")
    assert js["unicodeRes"] == py_unicode
    assert py_unicode["itens"][0]["status"] == "nao_encontrado"
    assert py_unicode["itens"][1]["score"] == 100
    assert py_unicode["itens"][2]["score"] == 100
    assert py_unicode["itens"][3]["score"] == 100

    py_pfpb = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput.model_validate(pfpb_payload)
    ).model_dump(mode="json")
    assert js["pfpbRes"] == py_pfpb
    assert py_pfpb["itens_gratuitos_sus_pfpb"] == 0


def test_python_js_parity_controlados_classificacao_receita() -> None:
    from saude_br.medicamentos.controlados import (
        FLAG_ANTIMICROBIANO,
        FLAG_CONTROLADO_LISTA_B1,
        FLAG_RETENCAO_GLP1,
        classificar_receita_medicamento,
    )

    cases: list[tuple[str, int]] = [
        ("MORFINA", 0),
        ("PARACETAMOL + FOSFATO DE CODEINA", 0),
        ("CLONAZEPAM", 0),
        ("HEMITARTARATO DE ZOLPIDEM", 0),
        ("CLORIDRATO DE SIBUTRAMINA MONOIDRATADO", 0),
        ("CLORIDRATO DE SERTRALINA", 0),
        ("SUCCINATO DE DESVENLAFAXINA MONOIDRATADO", 0),
        ("VALPROATO DE SODIO", 0),
        ("CARBONATO DE LITIO", 0),
        ("ISOTRETINOINA", 0),
        ("TALIDOMIDA", 0),
        ("CIPIONATO DE TESTOSTERONA", 0),
        ("AMOXICILINA TRI-HIDRATADA", 0),
        ("AMOXICILINA + CLAVULANATO DE POTASSIO", 0),
        ("SULFAMETOXAZOL + TRIMETOPRIMA", 0),
        ("SEMAGLUTIDA", 0),
        ("TIRZEPATIDA", 0),
        ("DIAZEPAM / TALIDOMIDA", 0),
        ("AMOXICILINA + SERTRALINA", 0),
        ("EXENATIDA", 0),
        ("FLUCONAZOL", 0),
        ("POLITIAZIDA", 0),
        ("LOSARTANA POTASSICA", FLAG_FARMACIA_POPULAR),
        ("DESCONHECIDO FLAG B1", FLAG_CONTROLADO_LISTA_B1),
        ("DESCONHECIDO COMBO", FLAG_ANTIMICROBIANO | FLAG_RETENCAO_GLP1),
        # Per-substance caveats & non-bleeding
        ("METILFENIDATO", 0),
        ("TRAMADOL", 0),
        ("ZOLPIDEM", 0),
        ("SIBUTRAMINA", 0),
        ("ANFEPRAMONA", 0),
        ("ACITRETINA", 0),
        ("TRETINOINA", 0),
        ("NEOMICINA", 0),
        # All 15 real ANVISA salt/hydrate/ester probes
        ("CEFTRIAXONA DISSODICA", 0),
        ("CEFTRIAXONA DISSODICA HEMIEPTAHIDRATADA", 0),
        ("CEFTRIAXONA DISSODICA HEMIEPTAIDRATADA", 0),
        ("CEFTAZIDIMA PENTAIDRATADA", 0),
        ("CEFTAZIDIMA PENTA-HIDRATADA", 0),
        ("FOSFOMICINA TROMETAMOL", 0),
        ("BENZOATO DE METRONIDAZOL", 0),
        ("SULFADIAZINA DE PRATA", 0),
        ("FOSFATO DE CODEINA HEMIIDRATADO", 0),
        ("SULFATO DE MORFINA PENTAIDRATADO", 0),
        ("AZITROMICINA DIIDRATADA", 0),
        ("AMOXICILINA TRIIDRATADA", 0),
        ("ISOCAPROATO DE TESTOSTERONA", 0),
        ("FENILPROPIONATO DE TESTOSTERONA", 0),
        ("VALPROATO DE MAGNESIO", 0),
    ]

    med_index: list[Any] = [
        ["SEMAGLUTIDA", "Semaglutida", ["OZEMPIC"], "S", FLAG_RETENCAO_GLP1],
        ["HEMITARTARATO DE ZOLPIDEM", "Hemitartarato de zolpidem", [], "H", 0],
        ["LOSARTANA POTASSICA", "Losartana potássica", [], "L", FLAG_FARMACIA_POPULAR],
    ]

    script = r"""
import fs from "node:fs";
import {
  classificarReceitaMedicamento,
  consultarMedicamentoUnificado,
  CONTROLADOS_FLAGS_MASK,
  FLAG_CONTROLADO_LISTA_A,
  FLAG_RETENCAO_GLP1,
} from "./web/js/medicamentos.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const classified = input.cases.map(([paNorm, flags]) =>
  classificarReceitaMedicamento(paNorm, flags, params),
);

const meds = [
  consultarMedicamentoUnificado({ consulta: "ozempic", uf: "SP" }, params, input.medIndex, {}),
  consultarMedicamentoUnificado({ consulta: "zolpidem", uf: "SP" }, params, input.medIndex, {}),
  consultarMedicamentoUnificado({ consulta: "losartana", uf: "SP" }, params, input.medIndex, {}),
];

function mustThrow(label, fn) {
  let threw = false;
  try {
    fn();
  } catch {
    threw = true;
  }
  if (!threw) throw new Error(`Expected rejection for: ${label}`);
}

const clone = () => structuredClone(params);

// Strict flags rejections (parity with Python validate_flags_int)
const badFlagsList = [
  -1,
  -64,
  -0,
  "64",
  [128],
  { valueOf: () => 64 },
  64.9,
  16384n,
  2 ** 32 + 64,
  "true",
  true,
  null,
  Number.NaN,
  Number.POSITIVE_INFINITY,
  32768,
];
for (const bf of badFlagsList) {
  mustThrow(`bad flag ${String(bf)}`, () =>
    classificarReceitaMedicamento("LOSARTANA POTASSICA", bf, params),
  );
  mustThrow(`consultar bad entry[4] ${String(bf)}`, () =>
    consultarMedicamentoUnificado(
      { consulta: "losartana", uf: "SP" },
      params,
      [["LOSARTANA POTASSICA", "Losartana", [], "L", bf]],
      {},
    ),
  );
}

const pMissing = clone();
delete pMissing.controlados_antimicrobianos;
mustThrow("missing controlados_antimicrobianos", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, pMissing),
);
mustThrow("consultar missing controlados_antimicrobianos", () =>
  consultarMedicamentoUnificado({ consulta: "ozempic", uf: "SP" }, pMissing, input.medIndex, {}),
);

const pBadBit = clone();
pBadBit.controlados_antimicrobianos.classes.lista_a.flag_bit = 999;
mustThrow("bad flag_bit", () => classificarReceitaMedicamento("MORFINA", 0, pBadBit));

const pNegZeroBit = clone();
pNegZeroBit.controlados_antimicrobianos.classes.isento_ou_simples.flag_bit = -0;
mustThrow("isento_ou_simples flag_bit -0", () =>
  classificarReceitaMedicamento("LOSARTANA", 0, pNegZeroBit),
);

const pExtraTop = clone();
pExtraTop.controlados_antimicrobianos.extra = 1;
mustThrow("extra top key", () => classificarReceitaMedicamento("SEMAGLUTIDA", 0, pExtraTop));

const pSymTop = clone();
pSymTop.controlados_antimicrobianos[Symbol("bad")] = 1;
mustThrow("symbol top key", () => classificarReceitaMedicamento("SEMAGLUTIDA", 0, pSymTop));

const pExtraMeta = clone();
pExtraMeta.controlados_antimicrobianos.meta.extra = 1;
mustThrow("extra meta key", () => classificarReceitaMedicamento("SEMAGLUTIDA", 0, pExtraMeta));

const pSymMeta = clone();
pSymMeta.controlados_antimicrobianos.meta[Symbol("bad")] = 1;
mustThrow("symbol meta key", () => classificarReceitaMedicamento("SEMAGLUTIDA", 0, pSymMeta));

const pExtraRule = clone();
pExtraRule.controlados_antimicrobianos.classes.lista_a.extra = 1;
mustThrow("extra rule key", () => classificarReceitaMedicamento("MORFINA", 0, pExtraRule));

const pSymRule = clone();
pSymRule.controlados_antimicrobianos.classes.lista_a[Symbol("bad")] = 1;
mustThrow("symbol rule key", () => classificarReceitaMedicamento("MORFINA", 0, pSymRule));

for (const badVer of [undefined, 0, "bad", 2, -0]) {
  const pVer = clone();
  if (badVer === undefined) delete pVer.controlados_antimicrobianos.meta.controlados_flags_version;
  else pVer.controlados_antimicrobianos.meta.controlados_flags_version = badVer;
  mustThrow(`bad controlados_flags_version ${String(badVer)}`, () =>
    classificarReceitaMedicamento("SEMAGLUTIDA", 0, pVer),
  );
}

for (const badDate of ["2026-02-30", "nope", "2026-13-01", "0000-01-01"]) {
  const pDate = clone();
  pDate.controlados_antimicrobianos.meta.data_atualizacao = badDate;
  mustThrow(`bad data_atualizacao ${badDate}`, () =>
    classificarReceitaMedicamento("SEMAGLUTIDA", 0, pDate),
  );
}

const pBadPrio = clone();
pBadPrio.controlados_antimicrobianos.classes.lista_a.prioridade = 0;
mustThrow("prioridade 0", () => classificarReceitaMedicamento("MORFINA", 0, pBadPrio));

const pBadRotulo = clone();
pBadRotulo.controlados_antimicrobianos.classes.lista_a.rotulo = "";
mustThrow("empty rotulo", () => classificarReceitaMedicamento("MORFINA", 0, pBadRotulo));

const pBadWbs52 = clone();
pBadWbs52.controlados_antimicrobianos.classes.lista_a.tipo_receita_wbs52 = "bogus";
mustThrow("bogus tipo_receita_wbs52", () => classificarReceitaMedicamento("MORFINA", 0, pBadWbs52));

const pUnsorted = clone();
pUnsorted.controlados_antimicrobianos.substancias.retencao_glp1.reverse();
mustThrow("unsorted substancias", () => classificarReceitaMedicamento("SEMAGLUTIDA", 0, pUnsorted));

const pBadObs = clone();
pBadObs.controlados_antimicrobianos.observacoes_substancias.INEXISTENTE = ["x"];
mustThrow("unknown observacoes_substancias key", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, pBadObs),
);

const pMissingCls = clone();
delete pMissingCls.controlados_antimicrobianos.substancias.retencao_glp1;
mustThrow("missing active class", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, pMissingCls),
);

const pDup = clone();
pDup.controlados_antimicrobianos.substancias.antimicrobiano.push("SEMAGLUTIDA");
mustThrow("duplicate substance across classes", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, pDup),
);

const pSym = clone();
pSym.controlados_antimicrobianos.classes[Symbol("bad")] = {};
mustThrow("symbol key in classes", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, pSym),
);

process.stdout.write(JSON.stringify({
  classified,
  meds,
  mask: CONTROLADOS_FLAGS_MASK,
  flagA: FLAG_CONTROLADO_LISTA_A,
  flagGlp1: FLAG_RETENCAO_GLP1,
}));
"""
    js = _run_node(script, {"cases": cases, "medIndex": med_index})
    assert js["mask"] == 32704
    assert js["flagA"] == 64
    assert js["flagGlp1"] == 16384

    py_classified = [
        classificar_receita_medicamento(pa, flags).model_dump(mode="json") for pa, flags in cases
    ]
    assert js["classified"] == py_classified

    py_meds = [
        consultar_medicamento_unificado(
            ConsultarMedicamentoInput(consulta=q, uf="SP"), index_items=med_index
        ).model_dump(mode="json")
        for q in ("ozempic", "zolpidem", "losartana")
    ]
    for js_m, py_m in zip(js["meds"], py_meds, strict=True):
        assert js_m["resultados"] == py_m["resultados"]


def test_python_js_parity_importacao_excepcional_pf() -> None:
    from saude_br.medicamentos import (
        AvaliarImportacaoPfInput,
        avaliar_importacao_excepcional_pf,
    )

    cases: list[dict[str, Any]] = [
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "250.50",
            "possui_prescricao_valida": True,
        },
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "9999.99",
        },
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "10000.00",
        },
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "10000,01",
        },
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "possui_prescricao_valida": False,
        },
        {
            "categoria_produto": "medicamento_sem_registro",
            "modalidade_transporte": "bagagem_acompanhada",
            "valor_estimado_usd": "500.00",
        },
        {
            "categoria_produto": "substancia_controlada_344",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "possui_autorizacao_anvisa": False,
        },
        {
            "categoria_produto": "substancia_controlada_344",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "120.00",
            "possui_autorizacao_anvisa": True,
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "300,00",
            "possui_autorizacao_anvisa": True,
            "data_emissao_autorizacao_cannabis": "29/02/2024",
            "data_referencia": "28/02/2026",
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "valor_estimado_usd": "300.00",
            "possui_autorizacao_anvisa": True,
            "data_emissao_autorizacao_cannabis": "2024-02-29",
            "data_referencia": "2026-03-01",
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "possui_autorizacao_anvisa": False,
            "data_emissao_autorizacao_cannabis": "2025-06-01",
            "data_referencia": "2026-12-01",
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "possui_autorizacao_anvisa": True,
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "possui_autorizacao_anvisa": False,
        },
        {
            "categoria_produto": "derivado_cannabis_rdc660",
            "modalidade_transporte": "remessa_expressa_ou_postal",
            "destino_uso": "unidade_saude_pj",
            "valor_estimado_usd": "500.00",
            "possui_autorizacao_anvisa": True,
            "data_emissao_autorizacao_cannabis": "01/06/2025",
            "data_referencia": "20/12/2026",
            "competencia": "2027-01",
        },
    ]

    script = r"""
import { readFileSync } from "node:fs";
import {
  avaliarImportacaoExcepcionalPf,
  classificarReceitaMedicamento,
} from "./web/js/medicamentos.js";

const params = JSON.parse(readFileSync("./web/data/params.json", "utf8"));
const input = JSON.parse(readFileSync(0, "utf8"));
const results = input.cases.map((c) => avaliarImportacaoExcepcionalPf(c, params));

const mustThrow = (label, fn) => {
  let threw = false;
  try {
    fn();
  } catch (_e) {
    threw = true;
  }
  if (!threw) {
    throw new Error(`Esperava exceção em '${label}', mas não lançou.`);
  }
};

const base = {
  categoria_produto: "medicamento_sem_registro",
  modalidade_transporte: "remessa_expressa_ou_postal",
};

// Rejeitar Object.create(null) e protótipo customizado
const nullProto = Object.create(null);
nullProto.categoria_produto = "medicamento_sem_registro";
nullProto.modalidade_transporte = "remessa_expressa_ou_postal";
mustThrow("Object.create(null) input", () => avaliarImportacaoExcepcionalPf(nullProto, params));

class CustomInput {}
const customInst = Object.assign(new CustomInput(), base);
mustThrow("custom prototype input", () => avaliarImportacaoExcepcionalPf(customInst, params));

// Rejeitar -0, bool-as-num, extra keys, Symbol keys, desconhecida competencia, PII
mustThrow("-0 usd", () =>
  avaliarImportacaoExcepcionalPf({ ...base, valor_estimado_usd: -0 }, params),
);
mustThrow("float usd", () =>
  avaliarImportacaoExcepcionalPf({ ...base, valor_estimado_usd: 10.5 }, params),
);
mustThrow("bool usd", () =>
  avaliarImportacaoExcepcionalPf({ ...base, valor_estimado_usd: true }, params),
);
mustThrow("bool as int", () =>
  avaliarImportacaoExcepcionalPf({ ...base, possui_prescricao_valida: 1 }, params),
);
mustThrow("extra key", () =>
  avaliarImportacaoExcepcionalPf({ ...base, foo: "bar" }, params),
);
mustThrow("symbol key", () => {
  const s = { ...base };
  s[Symbol("x")] = 1;
  avaliarImportacaoExcepcionalPf(s, params);
});
mustThrow("unknown competencia", () =>
  avaliarImportacaoExcepcionalPf({ ...base, competencia: "2099-99" }, params),
);
mustThrow("pii cpf", () =>
  avaliarImportacaoExcepcionalPf({ ...base, cpf: "123.456.789-01" }, params),
);
mustThrow("missing data_referencia", () =>
  avaliarImportacaoExcepcionalPf(
    { ...base, data_emissao_autorizacao_cannabis: "2025-01-01" },
    params,
  ),
);
mustThrow("future emission date", () =>
  avaliarImportacaoExcepcionalPf(
    { ...base, data_emissao_autorizacao_cannabis: "2026-12-25", data_referencia: "2026-12-20" },
    params,
  ),
);

// Rejeitar sparse array em validateControladosTable (follow-up PR #84)
const sparseParams = structuredClone(params);
const sparseFontes = new Array(2);
sparseFontes[0] = "Fonte A";
// índice 1 deixado como buraco (sparse hole)
sparseParams.controlados_antimicrobianos.meta.fontes_oficiais = sparseFontes;
mustThrow("sparse array fontes_oficiais", () =>
  classificarReceitaMedicamento("SEMAGLUTIDA", 0, sparseParams),
);

process.stdout.write(JSON.stringify({ results }));
"""
    js = _run_node(script, {"cases": cases})
    py_results = [
        avaliar_importacao_excepcional_pf(AvaliarImportacaoPfInput.model_validate(c)).model_dump(
            mode="json"
        )
        for c in cases
    ]
    assert js["results"] == py_results


def test_webmcp_30_tools_schema_parity() -> None:
    """Garante paridade estrutural MCP↔WebMCP nas 30/30 ferramentas.

    Verifica: nomes/contagem (30), ``readOnlyHint``, ``additionalProperties``,
    ``properties`` (incl. objetos aninhados), ``required``, tipos normalizados
    (desempacotando ``anyOf`` nullable e ``Decimal``), ``enum`` (com checagem
    de duplicidade em ``anyOf``), bounds numéricos/string/array, ``pattern``,
    ``format``, ``const``, ``oneOf``, ``allOf``, ``uniqueItems``, ``multipleOf``
    e ``items`` de arrays.

    Nota: literais ``default`` (presentes em 220 propriedades do MCP) são
    intencionalmente omitidos desta asserção estrita.
    """
    import asyncio

    from saude_br.mcp_server import TOOL_NAMES, create_mcp_server

    script = r"""
import { readFileSync } from "node:fs";
import { buildWebMcpTools } from "./web/js/webmcp.js";

const params = JSON.parse(readFileSync("./web/data/params.json", "utf8"));
const tools = buildWebMcpTools({ paramsBundle: params });
const out = tools.map((t) => ({
  name: t.name,
  readOnlyHint: t.annotations?.readOnlyHint,
  inputSchema: t.inputSchema || {},
}));
process.stdout.write(JSON.stringify(out));
"""
    js_tools: list[dict[str, Any]] = _run_node(script, {})
    assert len(js_tools) == 30
    assert len(TOOL_NAMES) == 30
    assert {t["name"] for t in js_tools} == set(TOOL_NAMES)
    assert all(t["readOnlyHint"] is True for t in js_tools)

    server = create_mcp_server()

    async def _list() -> dict[str, tuple[bool | None, dict[str, Any]]]:
        mcp_tools = await server.list_tools()
        return {
            t.name: (
                t.annotations.read_only_hint if t.annotations is not None else None,
                t.input_schema,
            )
            for t in mcp_tools
        }

    mcp_by_name = asyncio.run(_list())
    assert len(mcp_by_name) == 30
    assert set(mcp_by_name.keys()) == set(TOOL_NAMES)
    assert all(ro is True for ro, _ in mcp_by_name.values())

    constraint_keys = (
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "pattern",
        "format",
        "const",
        "oneOf",
        "allOf",
        "uniqueItems",
        "multipleOf",
    )

    def _resolve_ref(schema: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in schema:
            ref_key = str(schema["$ref"]).split("/")[-1]
            merged: dict[str, Any] = dict(defs.get(ref_key, {}))
            for k, v in schema.items():
                if k != "$ref":
                    merged[k] = v
            return merged
        return schema

    def _unwrap_mcp_root(
        root: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str], Any, dict[str, Any]]:
        defs: dict[str, Any] = root.get("$defs", {})
        props: dict[str, Any] = root.get("properties", {})
        root_req: list[str] = [str(r) for r in root.get("required", [])]
        if "entrada" in props:
            ent = _resolve_ref(props["entrada"], defs)
            merged_props: dict[str, Any] = dict(ent.get("properties", {}))
            merged_req: list[str] = [str(r) for r in ent.get("required", [])]
            additional_props: Any = ent.get("additionalProperties")
            for k, v in props.items():
                if k != "entrada":
                    merged_props[k] = v
                    if k in root_req:
                        merged_req.append(k)
            return merged_props, merged_req, additional_props, defs
        return props, root_req, root.get("additionalProperties"), defs

    def _normalize_mcp_prop(prop: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
        resolved = _resolve_ref(prop, defs)
        if "anyOf" in resolved:
            # Desempacota uniões nullable (anyOf: [{type: X}, {type: "null"}]) e
            # campos Decimal do Pydantic (anyOf: [{type: "number", ...}, {type: "string"}]).
            non_null = [
                _resolve_ref(b, defs)
                for b in resolved["anyOf"]
                if isinstance(b, dict) and b.get("type") != "null"
            ]
            types: list[str] = []
            constraints: dict[str, Any] = {}
            enum_vals: list[str] | None = None
            items_norm: dict[str, Any] | None = None
            nested_props: dict[str, Any] | None = None
            nested_req: list[str] | None = None
            nested_add_props: Any = None
            has_nested_add_props = False
            for branch in non_null:
                raw_t = branch.get("type")
                if isinstance(raw_t, list):
                    types.extend(str(t) for t in raw_t)
                elif raw_t is not None:
                    types.append(str(raw_t))
                if "enum" in branch:
                    branch_enum = sorted(str(v) for v in branch["enum"])
                    if enum_vals is not None and enum_vals != branch_enum:
                        raise AssertionError(
                            f"Conflito de enum entre ramos anyOf: {enum_vals!r} vs {branch_enum!r}"
                        )
                    enum_vals = branch_enum
                if "items" in branch:
                    items_norm = _normalize_mcp_prop(branch["items"], defs)
                if "properties" in branch:
                    if nested_props is not None:
                        raise AssertionError("Múltiplos ramos objeto com 'properties' em anyOf.")
                    nested_props = {
                        k: _normalize_mcp_prop(v, defs) for k, v in branch["properties"].items()
                    }
                if "required" in branch:
                    nested_req = sorted(str(r) for r in branch["required"])
                if "additionalProperties" in branch:
                    nested_add_props = branch["additionalProperties"]
                    has_nested_add_props = True
                for ck in constraint_keys:
                    if ck in branch:
                        if ck not in constraints:
                            constraints[ck] = branch[ck]
                        elif constraints[ck] != branch[ck]:
                            raise AssertionError(
                                f"Conflito de {ck} entre ramos anyOf: "
                                f"{constraints[ck]!r} vs {branch[ck]!r}"
                            )
            out: dict[str, Any] = {"types": sorted(set(types))}
            if enum_vals is not None:
                out["enum"] = enum_vals
            if items_norm is not None:
                out["items"] = items_norm
            if nested_props is not None:
                out["properties"] = nested_props
                out["required"] = nested_req if nested_req is not None else []
            if has_nested_add_props:
                out["additionalProperties"] = nested_add_props
            out.update(constraints)
            for ck in constraint_keys:
                if ck in resolved:
                    out[ck] = resolved[ck]
            return out

        raw_t = resolved.get("type")
        if isinstance(raw_t, list):
            norm_types = sorted(str(t) for t in raw_t if t != "null")
        elif raw_t is not None:
            norm_types = [str(raw_t)]
        else:
            norm_types = []
        out = {"types": norm_types}
        if "enum" in resolved:
            out["enum"] = sorted(str(v) for v in resolved["enum"])
        if "items" in resolved:
            out["items"] = _normalize_mcp_prop(resolved["items"], defs)
        for ck in constraint_keys:
            if ck in resolved:
                out[ck] = resolved[ck]
        if resolved.get("type") == "object" or "properties" in resolved:
            if "properties" in resolved:
                out["properties"] = {
                    k: _normalize_mcp_prop(v, defs) for k, v in resolved["properties"].items()
                }
                out["required"] = sorted(str(r) for r in resolved.get("required", []))
            if "additionalProperties" in resolved:
                out["additionalProperties"] = resolved["additionalProperties"]
        return out

    def _normalize_js_prop(prop: dict[str, Any]) -> dict[str, Any]:
        raw_t = prop.get("type")
        if isinstance(raw_t, list):
            norm_types = sorted(str(t) for t in raw_t if t != "null")
        elif raw_t is not None:
            norm_types = [str(raw_t)]
        else:
            norm_types = []
        out: dict[str, Any] = {"types": norm_types}
        if "enum" in prop:
            out["enum"] = sorted(str(v) for v in prop["enum"])
        if "items" in prop:
            out["items"] = _normalize_js_prop(prop["items"])
        for ck in constraint_keys:
            if ck in prop:
                out[ck] = prop[ck]
        if prop.get("type") == "object" or "properties" in prop:
            if "properties" in prop:
                out["properties"] = {
                    k: _normalize_js_prop(v) for k, v in prop["properties"].items()
                }
                out["required"] = sorted(str(r) for r in prop.get("required", []))
            if "additionalProperties" in prop:
                out["additionalProperties"] = prop["additionalProperties"]
        return out

    def _compare_prop(
        path: str,
        mcp_prop: dict[str, Any],
        js_prop: dict[str, Any],
        diffs: list[str],
    ) -> None:
        if mcp_prop["types"] != js_prop["types"]:
            diffs.append(f"[type] {path}: MCP={mcp_prop['types']} vs JS={js_prop['types']}")
        if mcp_prop.get("enum") != js_prop.get("enum"):
            diffs.append(f"[enum] {path}: MCP={mcp_prop.get('enum')} vs JS={js_prop.get('enum')}")
        for ck in constraint_keys:
            if mcp_prop.get(ck) != js_prop.get(ck):
                diffs.append(f"[{ck}] {path}: MCP={mcp_prop.get(ck)!r} vs JS={js_prop.get(ck)!r}")
        if (
            "additionalProperties" in mcp_prop or "additionalProperties" in js_prop
        ) and mcp_prop.get("additionalProperties") != js_prop.get("additionalProperties"):
            diffs.append(
                f"[additionalProperties] {path}: "
                f"MCP={mcp_prop.get('additionalProperties')!r} "
                f"vs JS={js_prop.get('additionalProperties')!r}"
            )
        if "items" in mcp_prop or "items" in js_prop:
            if "items" in mcp_prop and "items" in js_prop:
                _compare_prop(f"{path}[]", mcp_prop["items"], js_prop["items"], diffs)
            else:
                diffs.append(
                    f"[items] {path}: MCP={'items' in mcp_prop} vs JS={'items' in js_prop}"
                )
        if "properties" in mcp_prop or "properties" in js_prop:
            mk = set(mcp_prop.get("properties", {}).keys())
            jk = set(js_prop.get("properties", {}).keys())
            if mk != jk:
                diffs.append(
                    f"[properties] {path}: missing_in_js={sorted(mk - jk)} "
                    f"extra_in_js={sorted(jk - mk)}"
                )
            if mcp_prop.get("required") != js_prop.get("required"):
                diffs.append(
                    f"[required] {path}: MCP={mcp_prop.get('required')} "
                    f"vs JS={js_prop.get('required')}"
                )
            for key in sorted(mk & jk):
                _compare_prop(
                    f"{path}.{key}",
                    mcp_prop["properties"][key],
                    js_prop["properties"][key],
                    diffs,
                )

    js_by_name = {t["name"]: t for t in js_tools}
    diffs: list[str] = []

    for name in TOOL_NAMES:
        mcp_ro, mcp_root = mcp_by_name[name]
        js_tool = js_by_name[name]
        if mcp_ro is not True or js_tool["readOnlyHint"] is not True:
            diffs.append(f"[readOnlyHint] {name}: MCP={mcp_ro!r} vs JS={js_tool['readOnlyHint']!r}")
        mcp_props, mcp_req, mcp_add_props, mcp_defs = _unwrap_mcp_root(mcp_root)
        js_schema: dict[str, Any] = js_tool["inputSchema"]
        js_props: dict[str, Any] = js_schema.get("properties", {})
        js_req = sorted(str(r) for r in js_schema.get("required", []))
        js_add_props: Any = js_schema.get("additionalProperties")
        sorted_mcp_req = sorted(mcp_req)

        if mcp_add_props != js_add_props:
            diffs.append(
                f"[additionalProperties] {name}: MCP={mcp_add_props!r} vs JS={js_add_props!r}"
            )
        mk, jk = set(mcp_props.keys()), set(js_props.keys())
        if mk != jk:
            diffs.append(
                f"[properties] {name}: missing_in_js={sorted(mk - jk)} "
                f"extra_in_js={sorted(jk - mk)}"
            )
        if sorted_mcp_req != js_req:
            diffs.append(f"[required] {name}: MCP={sorted_mcp_req} vs JS={js_req}")

        for prop_name in sorted(mk & jk):
            mcp_norm = _normalize_mcp_prop(mcp_props[prop_name], mcp_defs)
            js_norm = _normalize_js_prop(js_props[prop_name])
            _compare_prop(f"{name}.{prop_name}", mcp_norm, js_norm, diffs)
            if prop_name == "uf" and name in {
                "consultar_operadora_ans",
                "planejar_cesta_medicamentos",
            }:
                assert js_norm.get("enum") is not None and len(js_norm["enum"]) == 27

    assert not diffs, "Divergências de schema MCP↔WebMCP detectadas:\n" + "\n".join(diffs)


def test_sw_v090_shard_caches_and_app_relative_data_urls() -> None:
    sw_src = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")
    assert 'CACHE_NAME = "saude-br-v0.10.0-2"' in sw_src
    for cache_name in (
        "saude-br-meds-shards-v1",
        "saude-br-cnes-shards-v1",
        "saude-br-pfpb-shards-v1",
        "saude-br-ans-rol-v1",
        "saude-br-ans-operadoras-v1",
        "saude-br-sigtap-opm-v1",
        "saude-br-conitec-pcdts-v1",
    ):
        assert f'"{cache_name}"' in sw_src
    for prefix in ('"/data/sigtap/"', '"/data/conitec/"'):
        assert prefix in sw_src

    app_src = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'opmSigtapBaseUrl: rootAssetUrl("data/sigtap/")' in app_src
    assert 'conitecPcdtsBaseUrl: rootAssetUrl("data/conitec/")' in app_src
    assert 'path: "data/sigtap/opm-sigtap-manifest.json"' in app_src
    assert 'path: "data/conitec/conitec-pcdts-manifest.json"' in app_src
    assert "fetchJsonOptionalWithStatus(rootAssetUrl(spec.path))" in app_src
    assert "localStorage" not in app_src
    assert "sessionStorage" not in app_src
    assert 'document.getElementById("cnes-categoria")' in app_src
    assert 'catSel.value = "todas"' in app_src

    match = re.search(
        r"function parseStrictNonNegInt\([\s\S]*?\n\}",
        app_src,
    )
    assert match is not None
    node_script = (
        match.group(0)
        + r"""
const checks = [];
const p = parseStrictNonNegInt;
const qOpts = { allowEmptyDefault: 0, min: 0, max: 20 };
const lOpts = { allowEmptyDefault: 15, min: 1, max: 50 };
const iOpts = { allowEmptyDefault: null, min: 0, max: 120 };
function mustThrow(fn, label) {
  try { fn(); checks.push({ label, ok: false }); }
  catch { checks.push({ label, ok: true }); }
}
checks.push({ label: "qtd_empty_default", ok: p("", "Q", qOpts) === 0 });
checks.push({ label: "qtd_ws_default", ok: p("   ", "Q", qOpts) === 0 });
checks.push({ label: "lim_empty_default", ok: p("", "L", lOpts) === 15 });
checks.push({ label: "idade_zero", ok: p("0", "I", iOpts) === 0 });
checks.push({ label: "idade_120", ok: p(" 120 ", "I", iOpts) === 120 });
mustThrow(() => p("", "I", iOpts), "idade_empty");
mustThrow(() => p("   ", "I", iOpts), "idade_ws");
mustThrow(() => p("18abc", "I", iOpts), "alpha_tail");
mustThrow(() => p("1e2", "I", iOpts), "sci");
mustThrow(() => p("-0", "Q", qOpts), "neg_zero");
mustThrow(() => p("-1", "Q", qOpts), "neg");
mustThrow(() => p("3.5", "I", iOpts), "float");
mustThrow(() => p("121", "I", iOpts), "over_max");
process.stdout.write(JSON.stringify({ allOk: checks.every((c) => c.ok), checks }));
"""
    )
    res = _run_node(node_script, {})
    assert res["allOk"] is True, res["checks"]


def test_pr85_review_regressions_ui_loader_and_dynamic_citations() -> None:
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'operadorasAnsBaseUrl: rootAssetUrl("data/ans/")' in app_js
    assert 'precoRaw.replace(",", ".")' not in app_js
    assert "parseBrDecimal(precoRaw)" in app_js
    assert "parseBrDecimal(valorRaw)" in app_js
    assert "vencida há" in app_js
    assert "vence em" in app_js

    script = r"""
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import { loadOperadorasAns } from "./web/js/ans.js";
import {
  avaliarImportacaoExcepcionalPf,
  planejarCestaMedicamentos,
} from "./web/js/medicamentos.js";

const params = JSON.parse(readFileSync("./web/data/params.json", "utf8"));

// 1. Dynamic citation interpolation in JS (3 anos and 1 ano)
const p3 = structuredClone(params);
p3.parametros["2026-10"].importacao_pf.validade_autorizacao_cannabis_anos = 3;
const r3 = avaliarImportacaoExcepcionalPf(
  {
    categoria_produto: "derivado_cannabis_rdc660",
    modalidade_transporte: "remessa_expressa_ou_postal",
  },
  p3,
);
const c3 = r3.citacoes.find((c) => c.norma === "RDC ANVISA nº 660/2022");
if (!c3.dispositivo.includes("cadastro válido por 3 anos")) {
  throw new Error(`Dispositivo RDC 660 não interpolou 3 anos: ${c3.dispositivo}`);
}

const p1 = structuredClone(params);
p1.parametros["2026-10"].importacao_pf.validade_autorizacao_cannabis_anos = 1;
const r1 = avaliarImportacaoExcepcionalPf(
  {
    categoria_produto: "derivado_cannabis_rdc660",
    modalidade_transporte: "remessa_expressa_ou_postal",
  },
  p1,
);
const c1 = r1.citacoes.find((c) => c.norma === "RDC ANVISA nº 660/2022");
if (!c1.dispositivo.includes("cadastro válido por 1 ano)")) {
  throw new Error(`Dispositivo RDC 660 não interpolou 1 ano: ${c1.dispositivo}`);
}

// 2. Same-origin relative baseUrl works, external http:// still rejected
const payloadObj = {
  schema_version: 2,
  snapshot_tag: "test",
  ano_base_idss: "2024",
  competencia_igr: "2026-09",
  competencia_nip: "2026-08",
  modalidades: ["Cooperativa Médica"],
  ufs: ["SP"],
  municipios: ["SAO PAULO"],
  rows: [],
};
const gzBytes = gzipSync(Buffer.from(JSON.stringify(payloadObj)));
const sha = createHash("sha256").update(gzBytes).digest("hex");
const manifest = {
  schema_version: 2,
  filename: "operadoras-ans.json.gz",
  sha256: sha,
  byte_size: gzBytes.length,
  record_count: 0,
};
const seenUrls = [];
const origFetch = globalThis.fetch;
globalThis.fetch = async (url) => {
  seenUrls.push(String(url));
  return {
    ok: true,
    status: 200,
    async arrayBuffer() {
      return gzBytes.buffer.slice(gzBytes.byteOffset, gzBytes.byteOffset + gzBytes.byteLength);
    },
  };
};
let rejectedEvil = false;
try {
  await loadOperadorasAns(manifest, { baseUrl: "/data/ans/" });
  await loadOperadorasAns(manifest, { baseUrl: "/saude-br/data/ans/" });
  if (seenUrls[0] !== "/data/ans/operadoras-ans.json.gz") {
    throw new Error(`URL relativa inesperada: ${seenUrls[0]}`);
  }
  if (seenUrls[1] !== "/saude-br/data/ans/operadoras-ans.json.gz") {
    throw new Error(`URL relativa subpath inesperada: ${seenUrls[1]}`);
  }
  try {
    await loadOperadorasAns(manifest, { baseUrl: "http://evil.example/data/ans" });
  } catch (_e) {
    rejectedEvil = true;
  }
  if (!rejectedEvil) {
    throw new Error("Esperava rejeição de http://evil.example/data/ans");
  }
} finally {
  globalThis.fetch = origFetch;
}

// 3. parseBrDecimal exact mirror feeding engines ("1.234,56", "10.000,00", "10.000,01")
const parseBrDecimal = (raw) => {
  const s = String(raw ?? "").trim();
  if (!s) return "";
  if (s.includes(",") && s.includes(".")) return s.replaceAll(".", "").replace(",", ".");
  return s.replace(",", ".");
};
const impEq = avaliarImportacaoExcepcionalPf(
  {
    categoria_produto: "medicamento_sem_registro",
    modalidade_transporte: "remessa_expressa_ou_postal",
    valor_estimado_usd: parseBrDecimal("10.000,00"),
  },
  params,
);
const impOver = avaliarImportacaoExcepcionalPf(
  {
    categoria_produto: "medicamento_sem_registro",
    modalidade_transporte: "remessa_expressa_ou_postal",
    valor_estimado_usd: parseBrDecimal("10.000,01"),
  },
  params,
);
const cestaRes = planejarCestaMedicamentos(
  {
    itens: [
      {
        consulta: "losartana",
        caixas_por_mes: 1,
        preco_referencia_pago_brl: parseBrDecimal("1.234,56"),
      },
    ],
    uf: "SP",
  },
  { paramsBundle: params },
);

process.stdout.write(JSON.stringify({
  impEqZero: impEq.aliquota_zero_ii_aplicavel,
  impOverZero: impOver.aliquota_zero_ii_aplicavel,
  cestaPaid: cestaRes.itens[0].preco_referencia_pago_brl,
  rejectedEvil,
}));
"""
    js = _run_node(script, {})
    assert js == {
        "impEqZero": True,
        "impOverZero": False,
        "cestaPaid": "R$ 1.234,56",
        "rejectedEvil": True,
    }


def test_python_js_parity_cnes_habilitacoes() -> None:
    shard_14: dict[str, Any] = {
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
                1,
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
                2,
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
                4,
            ],
            [
                "2000004",
                "POLI CRIE ONCO",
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
                13,
            ],
        ],
    }

    script = r"""
import fs from "node:fs";
import { buscarUnidadesSusCnes, loadCnesUf } from "./web/js/cnes.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const habs = ["todas", "cacon_unacon", "cer", "hemocentro", "crie"];
const byHab = Object.fromEntries(
  habs.map((h) => [h, buscarUnidadesSusCnes({ uf: "PI", habilitacao: h }, input.shard14, params)]),
);
const hemoCat = buscarUnidadesSusCnes({ uf: "PI", categoria: "hemocentro" }, input.shard14, params);
const legacy = buscarUnidadesSusCnes({ uf: "PI" }, input.legacyShard, params);
const legacyFiltered = buscarUnidadesSusCnes(
  { uf: "PI", habilitacao: "cer" },
  input.legacyShard,
  params,
);

const badMasksAllThrew = [true, false, 1.5, "1", -0, -1, 16, null, undefined].every((bad) => {
  const s = { ...input.shard14, rows: [[...input.shard14.rows[0].slice(0, 13), bad]] };
  try {
    buscarUnidadesSusCnes({ uf: "PI" }, s, params);
    return false;
  } catch {
    return true;
  }
});

const nullProto = Object.create(null);
nullProto.uf = "PI";
class CustomProto { constructor() { this.uf = "PI"; } }
const symInput = { uf: "PI", [Symbol("s")]: 1 };

const badInputsAllThrew = [
  nullProto,
  new CustomProto(),
  symInput,
  { uf: "PI", extra_key: 1 },
  { uf: "PI", habilitacao: "invalida" },
  { uf: "PI", categoria: "invalida" },
  { uf: "PI", municipio: "  " },
  { uf: "PI", busca_nome: "  " },
  { uf: "PI", busca_nome: " a" },
  { uf: "PI", limite: true },
  { uf: "PI", limite: -0 },
  { uf: "PI", limite: "10" },
  { uf: "PI", raio_km: -0 },
  { uf: "PI", raio_km: "10" },
  { uf: "PI", latitude: -5.09 },
].every((bad) => {
  try {
    buscarUnidadesSusCnes(bad, input.shard14, params);
    return false;
  } catch {
    return true;
  }
});

// Trim parity (Python str_strip_whitespace=True) e -0 em coordenadas (Equador: AP/RR/AM/PA)
const trimIbgeOk =
  buscarUnidadesSusCnes({ codigo_ibge: " 221100 " }, input.shard14, params).total_encontradas === 4;
const trimMun80Ok =
  buscarUnidadesSusCnes(
    { uf: "PI", municipio: " " + "A".repeat(80) + " " },
    input.shard14,
    params,
  ).total_encontradas === 0;
const negZeroCoordOk =
  buscarUnidadesSusCnes({ uf: "AP", latitude: -0, longitude: -51.06 }, null, params)
    .precisao_coordenadas !== null;

// Ordenação por codepoint (paridade exata com Python sort)
const sortRes = buscarUnidadesSusCnes({ uf: "PI" }, input.sortShard, params);
const sortNames = sortRes.unidades.map((u) => u.nome_fantasia);

// Validação estrita de campos da linha do shard
const badRowTypesAllThrew = [
  [...input.shard14.rows[0].slice(0, 2), true, ...input.shard14.rows[0].slice(3)],
  [...input.shard14.rows[0].slice(0, 6), 1.5, ...input.shard14.rows[0].slice(7)],
  [...input.shard14.rows[0].slice(0, 6), -1, ...input.shard14.rows[0].slice(7)],
  [...input.shard14.rows[0].slice(0, 11), "", ...input.shard14.rows[0].slice(12)],
  [...input.shard14.rows[0].slice(0, 12), false, ...input.shard14.rows[0].slice(13)],
].every((badRow) => {
  try {
    buscarUnidadesSusCnes({ uf: "PI" }, { ...input.shard14, rows: [badRow] }, params);
    return false;
  } catch {
    return true;
  }
});

const sha = "a".repeat(64);
const badBaseUrls = [
  "http://example.test/data/cnes",
  "//example.test/data/cnes",
  "/\\evil.test/cnes",
  "\\evil.test/cnes",
  "https://",
  "https://user:pass@evil.test/cnes",
  "https://evil.test/a/../b",
  "./data/cnes?foo=bar",
  "./data/cnes#frag",
  "./a/../b",
  "javascript:alert(1)",
  "data:text/plain,abc",
  "",
  "https://example.test/\nbad",
  123,
];
const baseUrlResults = [];
for (const b of badBaseUrls) {
  try {
    await loadCnesUf(
      "PI",
      { ufs: { PI: { filename: "cnes-PI.json.gz", sha256: sha } } },
      { baseUrl: b },
    );
    baseUrlResults.push(false);
  } catch {
    baseUrlResults.push(true);
  }
}
const nullOpts = Object.create(null);
nullOpts.baseUrl = "./data/cnes";
let badOptsThrew = false;
try {
  await loadCnesUf("PI", { ufs: { PI: { filename: "cnes-PI.json.gz", sha256: sha } } }, nullOpts);
} catch {
  badOptsThrew = true;
}
let symOptsThrew = false;
try {
  await loadCnesUf(
    "PI",
    { ufs: { PI: { filename: "cnes-PI.json.gz", sha256: sha } } },
    { [Symbol("opt")]: 1 },
  );
} catch {
  symOptsThrew = true;
}

process.stdout.write(JSON.stringify({
  byHab,
  hemoCat,
  legacy,
  legacyFiltered,
  badMasksAllThrew,
  badInputsAllThrew,
  trimIbgeOk,
  trimMun80Ok,
  negZeroCoordOk,
  sortNames,
  badRowTypesAllThrew,
  badBaseUrlsAllThrew: baseUrlResults.every(Boolean),
  badOptsThrew,
  symOptsThrew,
}));
"""
    sort_shard: dict[str, Any] = {
        "uf": "PI",
        "municipios": ["TERESINA"],
        "bairros": ["CENTRO"],
        "tipos": ["UBS"],
        "rows": [
            ["1", "ÁGUA CLIN", 1, "02", 0, "221100", 0, 0, "R", "64000000", "86", -5.09, -42.8, 0],
            ["2", "BETA CLIN", 1, "02", 0, "221100", 0, 0, "R", "64000000", "86", -5.09, -42.8, 0],
            ["3", "HOSPITAL A", 1, "02", 0, "221100", 0, 0, "R", "64000000", "86", -5.09, -42.8, 0],
            ["4", "ubs b", 1, "02", 0, "221100", 0, 0, "R", "64000000", "86", -5.09, -42.8, 0],
        ],
    }
    js = _run_node(
        script,
        {"shard14": shard_14, "legacyShard": _CNES_SHARD_PI, "sortShard": sort_shard},
    )

    for hab in ("todas", "cacon_unacon", "cer", "hemocentro", "crie"):
        py_res = buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao=hab),
            shard_data=shard_14,
        )
        j = js["byHab"][hab]
        assert j["total_encontradas"] == py_res.total_encontradas
        assert j["habilitacao_filtrada"] == py_res.habilitacao_filtrada
        assert j["resumo"] == py_res.resumo
        assert j["alerta_emergencia"] == py_res.alerta_emergencia
        assert j["uf_filtrada"] == py_res.uf_filtrada
        assert len(j["citacoes"]) == 6
        assert j["citacoes"] == [c.model_dump() for c in py_res.citacoes]
        assert [u["co_cnes"] for u in j["unidades"]] == [u.co_cnes for u in py_res.unidades]
        assert [u["habilitacoes"] for u in j["unidades"]] == [
            u.habilitacoes for u in py_res.unidades
        ]

    py_hemo = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="hemocentro"), shard_data=shard_14
    )
    assert [u["co_cnes"] for u in js["hemoCat"]["unidades"]] == [
        u.co_cnes for u in py_hemo.unidades
    ]

    py_sort = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI"), shard_data=sort_shard)
    assert js["sortNames"] == [u.nome_fantasia for u in py_sort.unidades]

    py_leg = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="PI"), shard_data=_CNES_SHARD_PI)
    assert js["legacy"]["total_encontradas"] == py_leg.total_encontradas
    assert all(u["habilitacoes"] == [] for u in js["legacy"]["unidades"])
    assert js["legacyFiltered"]["total_encontradas"] == 0

    assert js["badMasksAllThrew"] is True
    assert js["badInputsAllThrew"] is True
    assert js["trimIbgeOk"] is True
    assert js["trimMun80Ok"] is True
    assert js["negZeroCoordOk"] is True
    assert js["badRowTypesAllThrew"] is True
    assert js["badBaseUrlsAllThrew"] is True
    assert js["badOptsThrew"] is True
    assert js["symOptsThrew"] is True


def _sample_opm_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dataset": "sigtap_opm",
        "snapshot_tag": "parity-opm",
        "competencia": "2026-11",
        "subgrupos": [
            "Órteses, Próteses e Materiais Especiais Não Relacionados ao Ato Cirúrgico",
            "Órteses, Próteses e Materiais Especiais Relacionados ao Ato Cirúrgico",
        ],
        "formas_organizacao": [
            "Mobilidade e Cadeira de Rodas",
            "OPM Auditivas",
            "OPM para Ostomia",
            "Próteses Cirúrgicas",
        ],
        "modalidades_vocab": ["AMBULATORIAL", "HOSPITALAR"],
        "rows": [
            [
                "0701010010",
                "CADEIRA DE RODAS MONOBLOCO",
                "0701",
                0,
                "070101",
                0,
                [0],
                59400,
                0,
                0,
                "2026-10",
            ],
            [
                "0701030011",
                "APARELHO AUDITIVO DE AMPLIFICAÇÃO SONORA",
                "0701",
                0,
                "070103",
                1,
                [0],
                123456,
                0,
                0,
                "2026-10",
            ],
            [
                "0701060018",
                "BOLSA DE COLOSTOMIA DUAS PEÇAS",
                "0701",
                0,
                "070106",
                2,
                [0],
                2550,
                0,
                0,
                "2026-11",
            ],
            [
                "0702010015",
                "PRÓTESE ARTICULAR CIRÚRGICA",
                "0702",
                1,
                "070201",
                3,
                [0, 1],
                0,
                250000,
                40000,
                "2026-10",
            ],
            [
                "0702010023",
                "DISPOSITIVO ESTOMAGO",
                "0702",
                1,
                "070201",
                3,
                [1],
                0,
                10000,
                2000,
                "2026-10",
            ],
        ],
    }


def test_parity_sigtap_opm_engine_and_validation() -> None:
    from saude_br.sus import ConsultarOpmSigtapInput, consultar_opm_sigtap

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    payload = _sample_opm_payload()

    cases: list[dict[str, Any]] = [
        {"consulta": "0701010010"},
        {"consulta": "amplificacao"},
        {"consulta": "colostomia"},
        {"consulta": "estomago"},
        {"consulta": "0701"},
        {"consulta": "07", "subgrupo": "0702", "limite": 2},
        {"consulta": "€€"},
        {"consulta": "  cadeira  ", "subgrupo": "todos", "limite": 5},
    ]

    script = """
import fs from 'node:fs';
import { consultarOpmSigtap } from './web/js/sus.js';

const { payload, paramsBundle, cases } = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = cases.map((inp) => consultarOpmSigtap(inp, payload, paramsBundle));
const missingRes = consultarOpmSigtap({ consulta: 'bolsa de ostomia' }, null, paramsBundle);
const urinaRes = consultarOpmSigtap({ consulta: 'bolsa coletora de urina' }, null, paramsBundle);
const estomaRes = consultarOpmSigtap({ consulta: 'estoma' }, null, paramsBundle);

let getterReads = 0;
const hostileInput = {};
Object.defineProperty(hostileInput, 'consulta', {
  enumerable: true,
  get() {
    getterReads += 1;
    return getterReads === 1 ? 'cadeira' : 'CPF 123.456.789-00';
  },
});
const getterRes = consultarOpmSigtap(hostileInput, payload, paramsBundle);

const mustThrow = (fn) => {
  try {
    fn();
    return false;
  } catch {
    return true;
  }
};

const nullProto = Object.create(null);
nullProto.consulta = 'cadeira';
class CustomInput { constructor() { this.consulta = 'cadeira'; } }
const symInput = { consulta: 'cadeira', [Symbol('x')]: 1 };
const baseCh = {
  servico: 'SAMU',
  numero: '192',
  descricao: 'Urgência',
  url_oficial: 'https://www.gov.br/saude',
};

const badInputs = [
  () => consultarOpmSigtap(null, payload, paramsBundle),
  () => consultarOpmSigtap([], payload, paramsBundle),
  () => consultarOpmSigtap('cadeira', payload, paramsBundle),
  () => consultarOpmSigtap(nullProto, payload, paramsBundle),
  () => consultarOpmSigtap(new CustomInput(), payload, paramsBundle),
  () => consultarOpmSigtap(symInput, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', extra: 1 }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', limite: -0 }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', limite: true }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', limite: 2.5 }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', limite: '2' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira\\nrodas' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', subgrupo: '0703' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'a' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira', cpf: '000.000.000-00' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: '1134567890' }, payload, paramsBundle),
  () => consultarOpmSigtap({ consulta: 'cadeira' }, payload, {}),
  () => consultarOpmSigtap({ consulta: 'cadeira' }, payload, { aviso_legal: 'ok' }),
  () => consultarOpmSigtap(
    { consulta: 'cadeira' }, payload, { aviso_legal: 'ok', canais_emergencia: [] },
  ),
  () => consultarOpmSigtap(
    { consulta: 'cadeira' },
    payload,
    { aviso_legal: 'ok', canais_emergencia: [{ ...baseCh, extra: 'x' }] },
  ),
  () => consultarOpmSigtap(
    { consulta: 'cadeira' },
    payload,
    { aviso_legal: 'ok', canais_emergencia: [{ ...baseCh, [Symbol('s')]: 1 }] },
  ),
  () => consultarOpmSigtap({ consulta: 'cadeira' }, payload, { canais_emergencia: [] }),
];

const dupPayload = structuredClone(payload);
dupPayload.rows.push(structuredClone(dupPayload.rows[0]));
const negIdxPayload = structuredClone(payload);
negIdxPayload.rows[0][3] = -1;
const negCentsPayload = structuredClone(payload);
negCentsPayload.rows[0][7] = -1;
const badCompPayload = structuredClone(payload);
badCompPayload.competencia = '2026-13';
const badSvPayload = structuredClone(payload);
badSvPayload.schema_version = 2;
const dupModPayload = structuredClone(payload);
dupModPayload.rows[0][6] = [0, 0];

const badPayloads = [
  dupPayload,
  negIdxPayload,
  negCentsPayload,
  badCompPayload,
  badSvPayload,
  dupModPayload,
].map((bad) => mustThrow(() => consultarOpmSigtap({ consulta: 'cadeira' }, bad, paramsBundle)));

process.stdout.write(JSON.stringify({
  results,
  missingRes,
  urinaRes,
  estomaRes,
  getterReads,
  getterConsulta: getterRes.consulta,
  badInputsAllThrew: badInputs.every(mustThrow),
  badPayloadsAllThrew: badPayloads.every(Boolean),
}));
"""
    js = _run_node(script, {"payload": payload, "paramsBundle": params_bundle, "cases": cases})

    for inp_dict, js_res in zip(cases, js["results"], strict=True):
        py_res = consultar_opm_sigtap(
            ConsultarOpmSigtapInput.model_validate(inp_dict),
            payload=payload,
        )
        assert js_res == py_res.model_dump(mode="json")

    py_missing = consultar_opm_sigtap(
        ConsultarOpmSigtapInput(consulta="bolsa de ostomia"),
        payload=None,
    )
    assert js["missingRes"] == py_missing.model_dump(mode="json")
    assert js["urinaRes"]["roteiro_acesso"]["via"] == "cer_oficina_ortopedica"
    assert js["estomaRes"]["roteiro_acesso"]["via"] == "servico_ostomizados"
    assert js["getterReads"] == 1
    assert js["getterConsulta"] == "cadeira"
    assert js["badInputsAllThrew"] is True
    assert js["badPayloadsAllThrew"] is True


def test_parity_load_opm_sigtap_and_baseurl_hardening() -> None:
    payload = _sample_opm_payload()
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, mtime=0)
    sha256_hex = hashlib.sha256(gz_bytes).hexdigest()
    manifest = {
        "schema_version": 1,
        "dataset": "sigtap_opm",
        "snapshot_tag": "parity-opm",
        "generated_at": "2026-12-23T00:00:00Z",
        "filename": "opm-sigtap.json.gz",
        "sha256": sha256_hex,
        "byte_size": len(gz_bytes),
        "record_count": len(payload["rows"]),
        "competencia": "2026-11",
        "stats": {"duplicates_skipped": 0},
    }

    script = """
import fs from 'node:fs';
import { loadOpmSigtap } from './web/js/sus.js';

const { manifest, gzB64 } = JSON.parse(fs.readFileSync(0, 'utf8'));
const gzBytes = Uint8Array.from(Buffer.from(gzB64, 'base64'));

const store = new Map();
let deletions = 0;
globalThis.caches = {
  async open() {
    return {
      async match(k) { return store.has(k) ? new Response(store.get(k)) : undefined; },
      async put(k, resp) { store.set(k, new Uint8Array(await resp.arrayBuffer())); },
      async delete(k) { deletions += 1; store.delete(k); },
    };
  },
};

let fetchCount = 0;
globalThis.fetch = async () => {
  fetchCount += 1;
  return new Response(gzBytes, { status: 200 });
};

const first = await loadOpmSigtap(manifest, {
  baseUrl: 'https://example.org/data/sigtap',
  cacheName: 'test-opm-cache',
});
// Mutação do retorno não pode poluir cache em memória.
first.rows.pop();
const second = await loadOpmSigtap(manifest, {
  baseUrl: 'https://example.org/data/sigtap/',
  cacheName: 'test-opm-cache',
});

// Relativo seguro também deve funcionar.
const third = await loadOpmSigtap(manifest, {
  baseUrl: './data/sigtap',
  cacheName: 'test-opm-cache-rel',
});
const fetchCountAfterValid = fetchCount;
const deletionsBeforeBad = deletions;

const mustReject = async (fn) => {
  try {
    await fn();
    return false;
  } catch {
    return true;
  }
};

const badBaseUrls = [
  'http://example.org/data',
  '//example.org/data',
  'https://example.org/data\\\\evil',
  'https://example.org/data/%2e%2e/x',
  'https://example.org/a/%252e%252e/b',
  'data/sigtap/%252e%252e/evil',
  'https://example.org/a/%2e/b',
  './data/%2e/sigtap',
  '../data/sigtap',
  './data/%2E%2E/sigtap',
  'https://example.org/data?x=1',
  'https://example.org/data#frag',
  'https://user:pass@example.org/data',
  'https://',
  'javascript:alert(1)',
  'data:text/plain,hi',
];
const badUrlResults = await Promise.all(
  badBaseUrls.map((u) => mustReject(() => loadOpmSigtap(manifest, { baseUrl: u }))),
);

const symManifest = { ...manifest, [Symbol('k')]: 1 };
const badManifests = [
  () => loadOpmSigtap(null),
  () => loadOpmSigtap(symManifest),
  () => loadOpmSigtap({ ...manifest, extra: 1 }),
  () => loadOpmSigtap({ ...manifest, schema_version: 2 }),
  () => loadOpmSigtap({ ...manifest, dataset: 'other' }),
  () => loadOpmSigtap({ ...manifest, filename: '../opm-sigtap.json.gz' }),
  () => loadOpmSigtap({ ...manifest, sha256: 'bad' }),
  () => loadOpmSigtap({ ...manifest, byte_size: -0 }),
  () => loadOpmSigtap({ ...manifest, record_count: 999 }),
];
const badManifestResults = await Promise.all(badManifests.map(mustReject));
const deletionsAfterWrongCount = deletions;
const storeSizeAfterWrongCount = store.size;

// Corrompe blob em cache e confirma evicção + re-fetch.
const corruptKey = `https://example.org/corrupt/${manifest.filename}?sha256=${manifest.sha256}&bytes=${manifest.byte_size}&rows=${manifest.record_count}`;
store.set(corruptKey, new Uint8Array([1, 2, 3]));
await loadOpmSigtap(manifest, {
  baseUrl: 'https://example.org/corrupt',
  cacheName: 'test-opm-cache-corrupt',
});
const deletionsAfterCorrupt = deletions;

process.stdout.write(JSON.stringify({
  fetchCount,
  fetchCountAfterValid,
  firstCount: first.rows.length,
  secondCount: second.rows.length,
  thirdCount: third.rows.length,
  deletionsBeforeBad,
  deletionsAfterWrongCount,
  storeSizeAfterWrongCount,
  deletionsAfterCorrupt,
  badUrlsAllRejected: badUrlResults.every(Boolean),
  badManifestsAllRejected: badManifestResults.every(Boolean),
}));
"""
    js = _run_node(
        script,
        {
            "manifest": manifest,
            "gzB64": base64.b64encode(gz_bytes).decode("ascii"),
        },
    )
    assert js["fetchCountAfterValid"] == 2
    assert js["firstCount"] == len(payload["rows"]) - 1
    assert js["secondCount"] == len(payload["rows"])
    assert js["thirdCount"] == len(payload["rows"])
    assert js["deletionsBeforeBad"] == 0
    assert js["deletionsAfterWrongCount"] == 0
    assert js["storeSizeAfterWrongCount"] == 2
    assert js["deletionsAfterCorrupt"] == 1
    assert js["badUrlsAllRejected"] is True
    assert js["badManifestsAllRejected"] is True


def _sample_conitec_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dataset": "conitec_pcdts",
        "snapshot_tag": "parity-conitec",
        "data_atualizacao": "2026-12-10",
        "tipos_documento": ["pcdt", "ddt", "recomendacao_tecnologia"],
        "statuses_recomendacao": ["vigente", "incorporado", "nao_incorporado", "em_analise"],
        "rows": [
            [
                "PCDT-ASMA-01",
                "Asma",
                0,
                "Portaria Conjunta SAES/SCTIE/MS nº 43/2026",
                "2026-04-02",
                0,
                "Asma",
                "https://www.gov.br/conitec/pt-br/asma",
            ],
            [
                "PCDT-ASMA-02",
                "PCDT de Asma Grave",
                0,
                "Portaria Conjunta SAES/SCTIE/MS nº 50/2026",
                "2026-05-10",
                1,
                "Mepolizumabe para asma grave",
                "https://www.gov.br/conitec/pt-br/asma-grave",
            ],
            [
                "REC-ASMA-NULL",
                "Atualização Asma",
                2,
                "",
                None,
                3,
                "Tezepelumabe para asma",
                "https://www.gov.br/conitec/pt-br/tezepelumabe",
            ],
            [
                "DDT-PLASMA",
                "DDT de Plasmaférese",
                1,
                "Portaria SAS/MS nº 100/2025",
                "2025-11-20",
                0,
                "Plasmaférese terapêutica",
                "https://www.gov.br/conitec/pt-br/plasmaferese",
            ],
            [
                "REC-AMIDIP",
                "Recomendação Amidipirona",
                2,
                "Portaria SCTIE/MS nº 12/2024",
                "2024-03-10",
                2,
                "Amidipirona",
                "https://bvsms.saude.gov.br/bvs/saudelegis/sctie/2024/prt0012.html",
            ],
        ],
    }


def test_parity_conitec_pcdts_engine_and_rename_integration() -> None:
    from saude_br.sus import ConsultarConitecPcdtsInput, consultar_conitec_pcdts

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    payload = _sample_conitec_payload()

    cases: list[dict[str, Any]] = [
        {"consulta": "asma"},
        {"consulta": "asma", "status": "incorporado", "tipo_documento": "pcdt"},
        {"consulta": "asma", "limite": 2},
        {"consulta": "portaria conjunta saes/sctie/ms nº 43"},
        {"consulta": "€€"},
        {"consulta": "  plasmaferese  "},
    ]

    rename_cases: list[dict[str, Any]] = [
        {"componente_suspeito": "ceaf_especializado", "pcdt_slug": "asma"},
        {"componente_suspeito": "cbaf_basico", "medicamento_ou_tecnologia": "dipirona"},
        {"componente_suspeito": "ceaf_especializado", "medicamento_ou_tecnologia": "asma"},
        {"componente_suspeito": "ceaf_especializado", "pcdt_slug": "dpoc"},
    ]

    script = """
import fs from 'node:fs';
import { avaliarAcessoRenameEFaltaSus, consultarConitecPcdts } from './web/js/sus.js';

const { payload, paramsBundle, cases, renameCases } = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = cases.map((inp) => consultarConitecPcdts(inp, payload, paramsBundle));
const missingRes = consultarConitecPcdts({ consulta: 'asma' }, null, paramsBundle);
const dpocPayload = structuredClone(payload);
dpocPayload.rows.push([
  'PCDT-DPOC-01',
  'Doença Pulmonar Obstrutiva Crônica',
  0,
  'Portaria Conjunta SAES/SCTIE/MS nº 29/2025',
  '2025-11-28',
  0,
  'Doença Pulmonar Obstrutiva Crônica',
  'https://www.gov.br/conitec/pt-br/dpoc',
]);
const renameResults = renameCases.map((inp) =>
  avaliarAcessoRenameEFaltaSus(inp, paramsBundle, null, null, dpocPayload),
);
const renameCompat = avaliarAcessoRenameEFaltaSus(
  { componente_suspeito: 'ceaf_especializado', pcdt_slug: 'asma' },
  paramsBundle,
);

let renameMedReads = 0;
const hostileRenameInput = { componente_suspeito: 'ceaf_especializado' };
Object.defineProperty(hostileRenameInput, 'medicamento_ou_tecnologia', {
  enumerable: true,
  get() {
    renameMedReads += 1;
    return renameMedReads === 1 ? 'asma' : 'cpf 12345678901';
  },
});
const renameHostileRes = avaliarAcessoRenameEFaltaSus(
  hostileRenameInput, paramsBundle, null, null, payload,
);

let getterReads = 0;
const hostileInput = {};
Object.defineProperty(hostileInput, 'consulta', {
  enumerable: true,
  get() {
    getterReads += 1;
    return getterReads === 1 ? 'asma' : 'CPF 123.456.789-00';
  },
});
const getterRes = consultarConitecPcdts(hostileInput, payload, paramsBundle);

const mustThrow = (fn) => {
  try {
    fn();
    return false;
  } catch {
    return true;
  }
};

const nullProto = Object.create(null);
nullProto.consulta = 'asma';
class CustomInput { constructor() { this.consulta = 'asma'; } }
const symInput = { consulta: 'asma', [Symbol('x')]: 1 };
const baseCh = {
  servico: 'SAMU',
  numero: '192',
  descricao: 'Urgência',
  url_oficial: 'https://www.gov.br/saude',
};

const badInputs = [
  () => consultarConitecPcdts(null, payload, paramsBundle),
  () => consultarConitecPcdts([], payload, paramsBundle),
  () => consultarConitecPcdts(nullProto, payload, paramsBundle),
  () => consultarConitecPcdts(new CustomInput(), payload, paramsBundle),
  () => consultarConitecPcdts(symInput, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', extra: 1 }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', limite: -0 }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', limite: true }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', limite: '2' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma\\n' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma\\u0085' }, payload, paramsBundle),
  () => avaliarAcessoRenameEFaltaSus(
    JSON.parse(
      '{"__proto__":{"cpf":"123.456.789-01"},' +
      '"componente_suspeito":"cbaf_basico","medicamento_ou_tecnologia":"asma"}',
    ),
    paramsBundle,
    null,
    null,
    payload,
  ),
  () => consultarConitecPcdts({ consulta: 'asma', status: 'outro' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', tipo_documento: 'bula' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'a' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma', cpf: '000.000.000-00' }, payload, paramsBundle),
  () => consultarConitecPcdts({ consulta: 'asma' }, payload, {}),
  () => consultarConitecPcdts(
    { consulta: 'asma' }, payload, { aviso_legal: 'ok', canais_emergencia: [] },
  ),
  () => consultarConitecPcdts(
    { consulta: 'asma' },
    payload,
    { aviso_legal: 'ok', canais_emergencia: [{ ...baseCh, extra: 'x' }] },
  ),
];

const dupPayload = structuredClone(payload);
dupPayload.rows.push(structuredClone(dupPayload.rows[0]));
const badIdxPayload = structuredClone(payload);
badIdxPayload.rows[0][2] = 99;
const badUrlPayload = structuredClone(payload);
badUrlPayload.rows[0][7] = 'https://evil.example/pcdt';
const badDatePayload = structuredClone(payload);
badDatePayload.rows[0][4] = '2026-02-30';
const badEnumPayload = structuredClone(payload);
badEnumPayload.statuses_recomendacao.push('invalido');
const sparsePayload = structuredClone(payload);
delete sparsePayload.rows[0];

const badUrlValues = [
  'https://evil.example/pcdt',
  'https://:@www.gov.br/conitec/',
  'https://www.gov.br:0443/conitec/',
  'https://www.gov.br:/conitec/',
  'https://www.gov.br/conitec/\\u0085',
  'https://www.gov.br/conitec/\\u00a0',
];
const badUrlPayloads = badUrlValues.map((u) => {
  const copy = structuredClone(payload);
  copy.rows[0][7] = u;
  return copy;
});
const badPayloads = [
  dupPayload,
  badIdxPayload,
  badUrlPayload,
  badDatePayload,
  badEnumPayload,
  sparsePayload,
  ...badUrlPayloads,
].map((bad) => mustThrow(() => consultarConitecPcdts({ consulta: 'asma' }, bad, paramsBundle)));

const badMedLengthsThrew = [
  ' '.repeat(200),
  '   ' + 'a'.repeat(120) + '   ',
].every((m) =>
  mustThrow(() =>
    avaliarAcessoRenameEFaltaSus(
      { componente_suspeito: 'cbaf_basico', medicamento_ou_tecnologia: m },
      paramsBundle,
      null,
      null,
      payload,
    ),
  ),
);

process.stdout.write(JSON.stringify({
  results,
  missingRes,
  renameResults,
  renameCompat,
  renameMedReads,
  renameHostileNota: renameHostileRes.nota_conitec,
  getterReads,
  getterConsulta: getterRes.consulta,
  badInputsAllThrew: badInputs.every(mustThrow),
  badPayloadsAllThrew: badPayloads.every(Boolean),
  badMedLengthsThrew,
}));
"""
    js = _run_node(
        script,
        {
            "payload": payload,
            "paramsBundle": params_bundle,
            "cases": cases,
            "renameCases": rename_cases,
        },
    )

    dpoc_payload = json.loads(json.dumps(payload))
    dpoc_payload["rows"].append(
        [
            "PCDT-DPOC-01",
            "Doença Pulmonar Obstrutiva Crônica",
            0,
            "Portaria Conjunta SAES/SCTIE/MS nº 29/2025",
            "2025-11-28",
            0,
            "Doença Pulmonar Obstrutiva Crônica",
            "https://www.gov.br/conitec/pt-br/dpoc",
        ]
    )

    for inp_dict, js_res in zip(cases, js["results"], strict=True):
        py_res = consultar_conitec_pcdts(
            ConsultarConitecPcdtsInput.model_validate(inp_dict),
            payload=payload,
        )
        assert js_res == py_res.model_dump(mode="json")

    py_missing = consultar_conitec_pcdts(ConsultarConitecPcdtsInput(consulta="asma"), payload=None)
    assert js["missingRes"] == py_missing.model_dump(mode="json")

    for inp_dict, js_r in zip(rename_cases, js["renameResults"], strict=True):
        py_r = avaliar_acesso_rename_e_falta_sus(
            AcessoRenameFaltaSusInput.model_validate(inp_dict),
            conitec_payload=dpoc_payload,
        ).model_dump(mode="json")
        assert js_r["conitec_matches"] == py_r["conitec_matches"]
        assert js_r["nota_conitec"] == py_r["nota_conitec"]

    assert js["renameCompat"]["conitec_matches"] == []
    assert js["renameCompat"]["nota_conitec"] is None
    assert js["renameMedReads"] == 1
    assert "12345678901" not in (js["renameHostileNota"] or "")
    assert js["getterReads"] == 1
    assert js["getterConsulta"] == "asma"
    assert js["badInputsAllThrew"] is True
    assert js["badPayloadsAllThrew"] is True
    assert js["badMedLengthsThrew"] is True


def test_parity_load_conitec_pcdts_and_baseurl_hardening() -> None:
    payload = _sample_conitec_payload()
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, mtime=0)
    sha256_hex = hashlib.sha256(gz_bytes).hexdigest()
    manifest = {
        "schema_version": 1,
        "dataset": "conitec_pcdts",
        "snapshot_tag": "parity-conitec",
        "generated_at": "2026-12-23T00:00:00Z",
        "filename": "conitec-pcdts.json.gz",
        "sha256": sha256_hex,
        "byte_size": len(gz_bytes),
        "record_count": len(payload["rows"]),
        "data_atualizacao": "2026-12-10",
        "stats": {"duplicates_skipped": 0},
    }

    script = """
import fs from 'node:fs';
import { loadConitecPcdts } from './web/js/sus.js';

const { manifest, gzB64 } = JSON.parse(fs.readFileSync(0, 'utf8'));
const gzBytes = Uint8Array.from(Buffer.from(gzB64, 'base64'));

const store = new Map();
let deletions = 0;
globalThis.caches = {
  async open() {
    return {
      async match(k) { return store.has(k) ? new Response(store.get(k)) : undefined; },
      async put(k, resp) { store.set(k, new Uint8Array(await resp.arrayBuffer())); },
      async delete(k) { deletions += 1; store.delete(k); },
    };
  },
};

let fetchCount = 0;
globalThis.fetch = async () => {
  fetchCount += 1;
  return new Response(gzBytes, { status: 200 });
};

const first = await loadConitecPcdts(manifest, {
  baseUrl: 'https://example.org/data/conitec',
  cacheName: 'test-conitec-cache',
});
first.rows.pop();
const second = await loadConitecPcdts(manifest, {
  baseUrl: 'https://example.org/data/conitec/',
  cacheName: 'test-conitec-cache',
});
const third = await loadConitecPcdts(manifest, {
  baseUrl: './data/conitec',
  cacheName: 'test-conitec-cache-rel',
});
const fetchCountAfterValid = fetchCount;

const mustReject = async (fn) => {
  try {
    await fn();
    return false;
  } catch {
    return true;
  }
};

const badBaseUrls = [
  'http://example.org/data',
  '//example.org/data',
  '%2f%2fexample.org/data',
  '%252f%252fexample.org/data',
  'https://example.org/data\\\\evil',
  'https://example.org/data/%2e%2e/x',
  'https://example.org/a/%252e%252e/b',
  'data/conitec/%252e%252e/evil',
  'https://example.org/a/%2e/b',
  './data/%2e/conitec',
  '../data/conitec',
  'https://example.org/data?x=1',
  'https://example.org/data#frag',
  'https://user:pass@example.org/data',
  'https://',
  'javascript:alert(1)',
  'data:text/plain,hi',
  '%68ttps://evil.org/data',
  'https%3a%2f%2fevil.org/data',
  'javascript%3aalert(1)',
  'data%3atext/html,x',
  'https://:@example.org/data',
];
const badUrlResults = await Promise.all(
  badBaseUrls.map((u) => mustReject(() => loadConitecPcdts(manifest, { baseUrl: u }))),
);

const symManifest = { ...manifest, [Symbol('k')]: 1 };
const badManifests = [
  () => loadConitecPcdts(null),
  () => loadConitecPcdts(symManifest),
  () => loadConitecPcdts({ ...manifest, extra: 1 }),
  () => loadConitecPcdts({ ...manifest, schema_version: 2 }),
  () => loadConitecPcdts({ ...manifest, dataset: 'other' }),
  () => loadConitecPcdts({ ...manifest, filename: '../conitec-pcdts.json.gz' }),
  () => loadConitecPcdts({ ...manifest, sha256: 'bad' }),
  () => loadConitecPcdts({ ...manifest, byte_size: -0 }),
  () => loadConitecPcdts({ ...manifest, record_count: 999 }),
  () => loadConitecPcdts({ ...manifest, data_atualizacao: '2026-02-30' }),
  () => loadConitecPcdts({ ...manifest, snapshot_tag: 123 }),
  () => loadConitecPcdts({ ...manifest, snapshot_tag: '   ' }),
  () => loadConitecPcdts({ ...manifest, generated_at: {} }),
  () => loadConitecPcdts({ ...manifest, generated_at: '' }),
];
const badManifestResults = await Promise.all(badManifests.map(mustReject));
const deletionsAfterWrongCount = deletions;
const storeSizeAfterWrongCount = store.size;

// Corrompe blob em cache e confirma evicção + re-fetch.
const corruptKey = `https://example.org/corrupt/${manifest.filename}?sha256=${manifest.sha256}&bytes=${manifest.byte_size}&rows=${manifest.record_count}`;
store.set(corruptKey, new Uint8Array([1, 2, 3]));
await loadConitecPcdts(manifest, {
  baseUrl: 'https://example.org/corrupt',
  cacheName: 'test-conitec-cache-corrupt',
});
const deletionsAfterCorrupt = deletions;

process.stdout.write(JSON.stringify({
  fetchCountAfterValid,
  firstCount: first.rows.length,
  secondCount: second.rows.length,
  thirdCount: third.rows.length,
  deletionsAfterWrongCount,
  storeSizeAfterWrongCount,
  deletionsAfterCorrupt,
  badUrlsAllRejected: badUrlResults.every(Boolean),
  badManifestsAllRejected: badManifestResults.every(Boolean),
}));
"""
    js = _run_node(
        script,
        {
            "manifest": manifest,
            "gzB64": base64.b64encode(gz_bytes).decode("ascii"),
        },
    )
    assert js["fetchCountAfterValid"] == 2
    assert js["firstCount"] == len(payload["rows"]) - 1
    assert js["secondCount"] == len(payload["rows"])
    assert js["thirdCount"] == len(payload["rows"])
    assert js["deletionsAfterWrongCount"] == 0
    assert js["storeSizeAfterWrongCount"] == 2
    assert js["deletionsAfterCorrupt"] == 1
    assert js["badUrlsAllRejected"] is True
    assert js["badManifestsAllRejected"] is True


def test_python_js_parity_wbs74_filas_doacao() -> None:
    from saude_br.paciente import (
        DoacaoSangueMedulaInput,
        FilaRegulacaoSusInput,
        avaliar_direitos_doacao_sangue_medula,
        avaliar_fila_regulacao_sus,
    )

    fila_cases: list[dict[str, Any]] = [
        {
            "competencia": "2026-10",
            "tipo_demanda": "consulta_especializada",
            "data_solicitacao_fila": "2026-09-01",
            "data_protocolo_pedido_info": "2026-10-01",
            "canal_pedido": "lai_esic",
            "houve_prorrogacao_justificada": False,
            "data_referencia": "2026-10-21",
        },
        {
            "competencia": "2026-10",
            "tipo_demanda": "exame_diagnostico",
            "data_solicitacao_fila": "01/09/2026",
            "data_protocolo_pedido_info": "01/10/2026",
            "canal_pedido": "lai_esic",
            "houve_prorrogacao_justificada": True,
            "data_referencia": "01/11/2026",
        },
        {
            "competencia": "2026-10",
            "tipo_demanda": "cirurgia_eletiva",
            "data_protocolo_pedido_info": "2026-10-01",
            "canal_pedido": "ouvsus_136",
            "houve_prorrogacao_justificada": False,
            "data_referencia": "2026-11-01",
        },
        {
            "tipo_demanda": "oncologia_suspeita_ou_confirmada",
            "data_solicitacao_fila": "2026-12-01",
            "data_protocolo_pedido_info": "2026-12-05",
            "canal_pedido": "ouvsus_136",
            "houve_prorrogacao_justificada": True,
            "data_referencia": "2027-01-15",
        },
        {
            "competencia": "2026-10",
            "tipo_demanda": "exame_diagnostico",
            "data_solicitacao_fila": "29/02/2024",
            "data_protocolo_pedido_info": "29/02/2024",
            "canal_pedido": "lai_esic",
            "data_referencia": "20/03/2024",
        },
        {
            "tipo_demanda": "cirurgia_eletiva",
            "canal_pedido": "nenhum",
            "data_referencia": "2026-10-15",
        },
    ]
    doacao_cases: list[dict[str, Any]] = [
        {
            "competencia": "2026-10",
            "categoria_intervalo": "masculino",
            "idade_anos": 16,
            "ja_doou_sangue_antes": False,
            "vinculo_trabalhista": "clt",
            "ja_cadastrado_redome": False,
            "data_referencia": "2026-10-15",
        },
        {
            "competencia": "2026-10",
            "categoria_intervalo": "masculino",
            "idade_anos": 61,
            "ja_doou_sangue_antes": True,
            "data_ultima_doacao_sangue": "2026-08-01",
            "doacoes_sangue_ultimos_12_meses": 4,
            "vinculo_trabalhista": "servidor_federal",
            "ja_cadastrado_redome": True,
            "data_referencia": "2026-09-30",
        },
        {
            "competencia": "2026-10",
            "categoria_intervalo": "feminino",
            "idade_anos": 61,
            "ja_doou_sangue_antes": False,
            "vinculo_trabalhista": "outro_regime",
            "ja_cadastrado_redome": False,
            "data_referencia": "2026-10-15",
        },
        {
            "categoria_intervalo": "feminino",
            "idade_anos": 35,
            "ja_doou_sangue_antes": True,
            "data_ultima_doacao_sangue": "01/07/2026",
            "doacoes_sangue_ultimos_12_meses": 2,
            "vinculo_trabalhista": "clt",
            "ja_cadastrado_redome": False,
            "data_referencia": "29/09/2026",
        },
        {
            "categoria_intervalo": "masculino",
            "idade_anos": 28,
            "ja_doou_sangue_antes": True,
            "data_ultima_doacao_sangue": "2024-01-01",
            "doacoes_sangue_ultimos_12_meses": 1,
            "vinculo_trabalhista": "clt",
            "ja_cadastrado_redome": True,
            "data_referencia": "2024-03-01",
        },
        {
            "categoria_intervalo": "masculino",
            "idade_anos": 70,
            "ja_doou_sangue_antes": True,
            "vinculo_trabalhista": "servidor_federal",
            "ja_cadastrado_redome": True,
            "data_referencia": "2027-01-15",
        },
    ]

    py_filas = [
        avaliar_fila_regulacao_sus(FilaRegulacaoSusInput.model_validate(c)).model_dump(mode="json")
        for c in fila_cases
    ]
    py_doacoes = [
        avaliar_direitos_doacao_sangue_medula(DoacaoSangueMedulaInput.model_validate(c)).model_dump(
            mode="json"
        )
        for c in doacao_cases
    ]

    script = r"""
import fs from "node:fs";
import {
  avaliarDireitosDoacaoSangueMedula,
  avaliarFilaRegulacaoSus,
} from "./web/js/paciente.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));

const filas = input.filaCases.map((c) => avaliarFilaRegulacaoSus(c, params));
const doacoes = input.doacaoCases.map((c) => avaliarDireitosDoacaoSangueMedula(c, params));

function mustThrow(fn, label) {
  let threw = false;
  try {
    fn();
  } catch (_e) {
    threw = true;
  }
  if (!threw) {
    throw new Error(`Esperava rejeição em: ${label}`);
  }
  return true;
}

// TOCTOU getter hostility: first read returns safe value, second returns PII/invalid
let getterCalls = 0;
const toctouFila = {};
Object.defineProperty(toctouFila, "tipo_demanda", {
  enumerable: true,
  get() {
    getterCalls += 1;
    return getterCalls === 1 ? "cirurgia_eletiva" : "oncologia_suspeita_ou_confirmada";
  },
});
toctouFila.data_referencia = "2026-10-15";
const toctouRes = avaliarFilaRegulacaoSus(toctouFila, params);
const toctouSingleRead = getterCalls === 1 && toctouRes.tipo_demanda === "cirurgia_eletiva";

// JSON.parse __proto__ PII bypass
const protoPiiFila = JSON.parse(
  '{"tipo_demanda":"cirurgia_eletiva","data_referencia":"2026-10-15","__proto__":{"cpf":"123.456.789-01"}}',
);
const protoPiiDoacao = JSON.parse(
  '{"categoria_intervalo":"masculino","idade_anos":30,"data_referencia":"2026-10-15","__proto__":{"cpf":"123.456.789-01"}}',
);

// Symbol key & non-enumerable key & custom prototype
const symFila = {
  tipo_demanda: "cirurgia_eletiva",
  data_referencia: "2026-10-15",
  [Symbol("x")]: 1,
};
const nonEnumDoacao = {
  categoria_intervalo: "masculino",
  idade_anos: 30,
  data_referencia: "2026-10-15",
};
Object.defineProperty(nonEnumDoacao, "hidden", { value: "secret", enumerable: false });
class CustomInput {
  constructor() {
    this.tipo_demanda = "cirurgia_eletiva";
    this.data_referencia = "2026-10-15";
  }
}

const checks = [
  mustThrow(() => avaliarFilaRegulacaoSus(protoPiiFila, params), "protoPiiFila"),
  mustThrow(() => avaliarDireitosDoacaoSangueMedula(protoPiiDoacao, params), "protoPiiDoacao"),
  mustThrow(() => avaliarFilaRegulacaoSus(symFila, params), "symFila"),
  mustThrow(() => avaliarDireitosDoacaoSangueMedula(nonEnumDoacao, params), "nonEnumDoacao"),
  mustThrow(() => avaliarFilaRegulacaoSus(new CustomInput(), params), "CustomInput"),
  mustThrow(() => avaliarFilaRegulacaoSus([], params), "arrayInput"),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: -0, data_referencia: "2026-10-15" },
      params,
    ),
    "negativeZeroAge",
  ),
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15\x85" },
      params,
    ),
    "controlCharC1Fila",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: 30, data_referencia: "2026-10-15\x85" },
      params,
    ),
    "controlCharC1Doacao",
  ),
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      { tipo_demanda: "cirurgia_eletiva", data_referencia: "31/02/2026" },
      params,
    ),
    "invalidBrDate",
  ),
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      { competencia: "2099-01", tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
      params,
    ),
    "unknownCompetenciaFila",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      {
        competencia: "2099-01",
        categoria_intervalo: "masculino",
        idade_anos: 30,
        data_referencia: "2026-10-15",
      },
      params,
    ),
    "unknownCompetenciaDoacao",
  ),
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
      {},
    ),
    "emptyBundleFila",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: 30, data_referencia: "2026-10-15" },
      { parametros: {} },
    ),
    "emptyBundleDoacao",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: true, data_referencia: "2026-10-15" },
      params,
    ),
    "boolAge",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: 30.5, data_referencia: "2026-10-15" },
      params,
    ),
    "floatAge",
  ),
  // MAJOR #2: effective_from deve ser ISO estrito YYYY-MM-DD sem espaços/DD/MM/AAAA
  mustThrow(
    () => {
      const badParams = structuredClone(params);
      badParams.parametros["2027-01"].meta.effective_from = "01/01/2027";
      return avaliarFilaRegulacaoSus(
        { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
        badParams,
      );
    },
    "brEffectiveFrom",
  ),
  mustThrow(
    () => {
      const badParams = structuredClone(params);
      badParams.parametros["2027-01"].meta.effective_from = " 2027-01-01 ";
      return avaliarFilaRegulacaoSus(
        { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
        badParams,
      );
    },
    "paddedEffectiveFrom",
  ),
  // MAJOR #3: U+FEFF (BOM) rejeitado em data_referencia e competencia
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      { tipo_demanda: "cirurgia_eletiva", data_referencia: "\ufeff2026-10-15" },
      params,
    ),
    "bomDataRefFila",
  ),
  mustThrow(
    () => avaliarFilaRegulacaoSus(
      {
        competencia: "\ufeff2026-10",
        tipo_demanda: "cirurgia_eletiva",
        data_referencia: "2026-10-15",
      },
      params,
    ),
    "bomCompetenciaFila",
  ),
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      { categoria_intervalo: "masculino", idade_anos: 30, data_referencia: "\ufeff2026-10-15" },
      params,
    ),
    "bomDataRefDoacao",
  ),
  // MAJOR #4a: 0 <= delta < 365 com doacoes_sangue_ultimos_12_meses == 0 deve falhar
  mustThrow(
    () => avaliarDireitosDoacaoSangueMedula(
      {
        categoria_intervalo: "masculino",
        idade_anos: 30,
        ja_doou_sangue_antes: true,
        data_ultima_doacao_sangue: "2025-10-16",
        doacoes_sangue_ultimos_12_meses: 0,
        data_referencia: "2026-10-15",
      },
      params,
    ),
    "donation364dZeroCount",
  ),
  // MINOR #5: chaves extras/PII em filas_regulacao, doacao_sangue_medula e canais_emergencia
  mustThrow(
    () => {
      const badParams = structuredClone(params);
      badParams.parametros["2026-10"].filas_regulacao.extra = 1;
      return avaliarFilaRegulacaoSus(
        { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
        badParams,
      );
    },
    "extraKeyFilasParam",
  ),
  mustThrow(
    () => {
      const badParams = structuredClone(params);
      badParams.parametros["2026-10"].doacao_sangue_medula.extra = 1;
      return avaliarDireitosDoacaoSangueMedula(
        { categoria_intervalo: "masculino", idade_anos: 30, data_referencia: "2026-10-15" },
        badParams,
      );
    },
    "extraKeyDoacaoParam",
  ),
  mustThrow(
    () => {
      const badParams = structuredClone(params);
      badParams.canais_emergencia[0].cpf = "123.456.789-01";
      return avaliarFilaRegulacaoSus(
        { tipo_demanda: "cirurgia_eletiva", data_referencia: "2026-10-15" },
        badParams,
      );
    },
    "extraPiiKeyCanais",
  ),
];

process.stdout.write(JSON.stringify({
  filas,
  doacoes,
  toctouSingleRead,
  allRejected: checks.every(Boolean),
}));
"""
    js = _run_node(script, {"filaCases": fila_cases, "doacaoCases": doacao_cases})
    assert js["filas"] == py_filas
    assert js["doacoes"] == py_doacoes
    assert js["toctouSingleRead"] is True
    assert js["allRejected"] is True


def test_wbs81_hardening_phone_decimal_urls_and_canais_single_read() -> None:
    import re

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    m = re.search(r"function parseBrDecimal\(raw\) \{.*?\n\}", app_js, re.DOTALL)
    assert m is not None, "parseBrDecimal não encontrada em web/js/app.js"
    parse_br_decimal_src = m.group(0)

    params_json = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))

    script = f"""
import {{ assertZeroPii, validateSafeDataBaseUrl }} from './web/js/core.js';
import {{ consultarOpmSigtap, loadOpmSigtap, loadConitecPcdts }} from './web/js/sus.js';
import {{ loadCnesUf }} from './web/js/cnes.js';
import {{ avaliarFilaRegulacaoSus }} from './web/js/paciente.js';

{parse_br_decimal_src}

const params = {json.dumps(params_json, ensure_ascii=False)};

const mustThrow = (fn, label) => {{
  try {{
    fn();
    throw new Error(`Deveria falhar: ${{label}}`);
  }} catch (err) {{
    if (String(err.message).startsWith('Deveria falhar:')) throw err;
    return true;
  }}
}};

const mustReject = async (fn, label) => {{
  try {{
    await fn();
    throw new Error(`Deveria rejeitar: ${{label}}`);
  }} catch (err) {{
    if (String(err.message).startsWith('Deveria rejeitar:')) throw err;
    return true;
  }}
}};

// 1. Phone regex parity + SIGTAP bare 10-digit exception
const badPhones = [
  '11-3456-7890',
  '07-1234-5678',
  '11-98765-4321',
  '(11)-3456-7890',
  '(11) - 3456-7890',
  '11--3456-7890',
  '(11)-98765-4321',
  '+55 11-98765-4321',
];
for (const p of badPhones) {{
  mustThrow(() => assertZeroPii({{ consulta: p }}), `phone:${{p}}`);
}}
let opmHyphenErr = '';
try {{
  consultarOpmSigtap({{ consulta: '07-1234-5678' }}, null, params);
}} catch (err) {{
  opmHyphenErr = String(err.message);
}}
if (!opmHyphenErr.includes('Zero-PII')) {{
  throw new Error(`Esperava rejeição Zero-PII para 07-1234-5678, obteve: ${{opmHyphenErr}}`);
}}
const okSigtap = consultarOpmSigtap({{ consulta: '0712345678' }}, null, params);
if (okSigtap.consulta !== '0712345678') throw new Error('Exceção SIGTAP 0712345678 falhou');
const safeVals = [
  '2026-10-15',
  '15/10/2026',
  '2026-2027',
  '2077485',
  '1.234,56',
  '1000000.00',
  '0701-01-0010',
  '00123456-7',
];
for (const safeVal of safeVals) {{
  assertZeroPii({{ valor: safeVal }});
}}

// 2. Real parseBrDecimal extracted from web/js/app.js
const validDecimals = [
  ['', ''],
  ['   ', ''],
  [null, ''],
  [undefined, ''],
  ['1.234,56', '1234.56'],
  ['10.000,00', '10000.00'],
  ['1.000.000,00', '1000000.00'],
  ['1234,56', '1234.56'],
  ['1234.56', '1234.56'],
  ['1234', '1234'],
  ['-10,50', '-10.50'],
  ['-1.234,56', '-1234.56'],
  ['0,00', '0.00'],
  ['0', '0'],
];
for (const [inp, exp] of validDecimals) {{
  const got = parseBrDecimal(inp);
  if (got !== exp) {{
    const msg = `parseBrDecimal(${{inp}})=${{got}} != ${{exp}}`;
    throw new Error(msg);
  }}
}}
const badDecimals = [
  '1.2.3,45',
  '100.00,50',
  '1..000,00',
  '0.123,45',
  '00.123,45',
  '1.234.56',
  '1,234.56',
  '1,2,3',
  '1e3',
  '1E-5',
  '10,50abc',
  '10.50abc',
  '10,',
  ',50',
  '10.',
  '.50',
  '\\ufeff10,50',
  '10\\n,50',
  '10,50\\x00',
  'abc',
  50n,
  () => 1,
  Number.NaN,
  Number.POSITIVE_INFINITY,
  true,
];
for (const bad of badDecimals) {{
  mustThrow(() => parseBrDecimal(bad), `decimal:${{bad}}`);
}}

// 3. Unified iterative URL decoding across OPM, CONITEC and CNES loaders
const sha = 'a'.repeat(64);
const opmManifest = {{
  schema_version: 1,
  dataset: 'sigtap_opm',
  snapshot_tag: 'test',
  generated_at: '2026-10-01T00:00:00Z',
  filename: 'sigtap-opm.json.gz',
  sha256: sha,
  byte_size: 10,
  record_count: 1,
  competencia: '2026-10',
  stats: {{}},
}};
const conitecManifest = {{
  ...opmManifest,
  dataset: 'conitec_pcdts',
  filename: 'conitec-pcdts.json.gz',
}};
const cnesManifest = {{ ufs: {{ PI: {{ filename: 'cnes-PI.json.gz', sha256: sha }} }} }};

const badUrls = [
  '%2f%2fevil.org/data',
  '%252f%252fevil.org/data',
  './data/%2e%2e/evil',
  './data/%252e%252e/evil',
  './data/%2e/x',
  'javascript%3aalert(1)',
  'data%3atext/html,x',
  'vbscript%3amsgbox(1)',
  'file%3a///etc/passwd',
  '%68ttps://evil.org/data',
  'https://user%3apass%40evil.org/data',
  'https://user:pass@evil.org/data',
  '\\\\evil.org/data',
  'https://evil.org/a%5cb',
  'https://evil.org/\\ufeffdata',
  'https://evil.org/\\u200bdata',
  'https://example.org:0443/data',
  'https://example.org:%30443/data',
  './',
  '/',
  '.',
  './//',
  '  https://example.org/data',
  '%20//evil.org/data',
  '%ZZ',
  '%2525252525252e',
];
for (const u of badUrls) {{
  mustThrow(() => validateSafeDataBaseUrl(u), `core-url:${{u}}`);
  await mustReject(() => loadOpmSigtap(opmManifest, {{ baseUrl: u }}), `opm-url:${{u}}`);
  await mustReject(() => loadConitecPcdts(conitecManifest, {{ baseUrl: u }}), `conitec-url:${{u}}`);
  await mustReject(() => loadCnesUf('PI', cnesManifest, {{ baseUrl: u }}), `cnes-url:${{u}}`);
}}
const safeUrls = [
  ['https://example.org/data/cnes', 'https://example.org/data/cnes'],
  ['./data/cnes', './data/cnes'],
  ['data/sigtap', 'data/sigtap'],
  ['/saude-br/data/cnes', '/saude-br/data/cnes'],
];
for (const [u, expNoSlash] of safeUrls) {{
  if (validateSafeDataBaseUrl(u, {{ trailingSlash: false }}) !== expNoSlash) {{
    throw new Error(`validateSafeDataBaseUrl falhou para ${{u}}`);
  }}
  if (validateSafeDataBaseUrl(u, {{ trailingSlash: true }}) !== `${{expNoSlash}}/`) {{
    throw new Error(`validateSafeDataBaseUrl(trailingSlash) falhou para ${{u}}`);
  }}
}}

// 4. Single-read canais_emergencia mutating getter check
const badBundle = structuredClone(params);
let reads = 0;
const origCanal = badBundle.canais_emergencia[0];
const getterCanal = {{
  numero: origCanal.numero,
  descricao: origCanal.descricao,
  url_oficial: origCanal.url_oficial,
}};
Object.defineProperty(getterCanal, 'servico', {{
  enumerable: true,
  configurable: true,
  get() {{
    reads += 1;
    return reads === 1 ? 'SAMU' : 12345;
  }},
}});
badBundle.canais_emergencia[0] = getterCanal;
const filaRes = avaliarFilaRegulacaoSus(
  {{ tipo_demanda: 'consulta_especializada', data_referencia: '2026-10-15' }},
  badBundle,
);
if (reads !== 1) {{
  throw new Error(`Esperava leitura única em canais_emergencia[0].servico, obteve ${{reads}}`);
}}
if (filaRes.canais_emergencia[0].servico !== 'SAMU') {{
  throw new Error(`Valor inesperado capturado: ${{String(filaRes.canais_emergencia[0].servico)}}`);
}}

process.stdout.write(JSON.stringify({{ ok: true, reads }}));
"""
    js = _run_node(script, {})
    assert js == {"ok": True, "reads": 1}


def test_wbs82_round1_review_regressions() -> None:
    """Regressões Round-1 PR #97: anos_no_plano_origem estrito e PFPB tipo_solicitacao."""
    from pydantic import ValidationError

    script = r"""
import { readFileSync } from "node:fs";
import { avaliarCarenciasEPortabilidadeAns } from "./web/js/ans.js";
import { avaliarFarmaciaPopular } from "./web/js/sus.js";

const params = JSON.parse(readFileSync("./web/data/params.json", "utf8"));

const mustThrow = (fn, label) => {
  try {
    fn();
  } catch {
    return;
  }
  throw new Error(`Esperava erro em ${label}, mas não lançou.`);
};

// 1. anos_no_plano_origem válidos (incl. string decimal e extremos 0 e 80)
const validPort = [
  ["2.5", true],
  ["0", false],
  [0, false],
  ["-0", false],
  ["80", true],
  [80, true],
  ["1.999999999999999999", false],
];
for (const [val, expectedElegivel] of validPort) {
  const res = avaliarCarenciasEPortabilidadeAns(
    { modo: "portabilidade", anos_no_plano_origem: val },
    params,
  );
  if (res.elegivel !== expectedElegivel) {
    throw new Error(`anos=${val}: esperado elegivel=${expectedElegivel}, obtido ${res.elegivel}`);
  }
}

// 2. anos_no_plano_origem inválidos (incl. notação científica "1e1" e ponto final "2."
// que o parser JS estrito rejeita alinhado a parseBrDecimal/STRICT_US_DEC_RE)
const invalidAnos = [
  "2,5",
  "abc",
  "50abc",
  "",
  "   ",
  "80.1",
  "80.00000000000000001",
  "-0.00000000000000001",
  "-1",
  -1,
  "1e1",
  "2.",
  "Infinity",
  "NaN",
  Number.NaN,
  Number.POSITIVE_INFINITY,
  true,
  false,
  null,
  [],
  {},
];
for (const bad of invalidAnos) {
  mustThrow(
    () =>
      avaliarCarenciasEPortabilidadeAns(
        { modo: "portabilidade", anos_no_plano_origem: bad },
        params,
      ),
    `portabilidade:${String(bad)}`,
  );
}
// Também rejeita quando modo='carencia' (paridade com validação Pydantic)
mustThrow(
  () =>
    avaliarCarenciasEPortabilidadeAns(
      { modo: "carencia", anos_no_plano_origem: "abc" },
      params,
    ),
  "carencia:abc",
);

// 3. PFPB tipo_solicitacao: 5 válidos aceitos, inválidos rejeitados
const validTipos = [
  "medicamento_continuo",
  "diabetes_dcv_dapagliflozina",
  "anticoncepcional",
  "fralda_geriatrica",
  "dignidade_menstrual",
];
for (const tipo of validTipos) {
  avaliarFarmaciaPopular({ tipo_solicitacao: tipo, idade: 65 }, params);
}
for (const bad of ["invalido", "", null, 123, {}]) {
  mustThrow(
    () => avaliarFarmaciaPopular({ tipo_solicitacao: bad, idade: 65 }, params),
    `pfpb:${String(bad)}`,
  );
}

process.stdout.write(JSON.stringify({ ok: true }));
"""
    js = _run_node(script, {})
    assert js == {"ok": True}

    # Confirma paridade Python nos casos inválidos equivalentes do Pydantic
    for val_str, expected in [
        ("2.5", True),
        ("0", False),
        ("80", True),
        ("1.999999999999999999", False),
    ]:
        py_res = avaliar_carencias_e_portabilidade_ans(
            CarenciasPortabilidadeAnsInput(
                modo="portabilidade",
                anos_no_plano_origem=Decimal(val_str),
            )
        )
        assert py_res.elegivel is expected

    for bad in ("2,5", "abc", "50abc", "", "   ", "80.1", "-1", -1, True, None):
        with pytest.raises(ValidationError):
            CarenciasPortabilidadeAnsInput.model_validate(
                {"modo": "portabilidade", "anos_no_plano_origem": bad}
            )

    for bad_tipo in ("invalido", "", None, 123):
        with pytest.raises(ValidationError):
            FarmaciaPopularInput.model_validate({"tipo_solicitacao": bad_tipo, "idade": 65})


def test_python_js_parity_wbs83_normativo_notes() -> None:
    from saude_br.ans import (
        ConsultarOperadoraAnsInput,
        PrazosCoberturaAnsInput,
        ReajustePlanoSaudeInput,
        auditar_reajuste_plano_saude,
        avaliar_prazos_e_cobertura_ans,
        consultar_operadora_ans,
    )
    from saude_br.medicamentos import (
        AvaliarImportacaoPfInput,
        avaliar_importacao_excepcional_pf,
    )
    from saude_br.paciente import (
        AcessoProntuarioInput,
        DoacaoSangueMedulaInput,
        avaliar_acesso_prontuario,
        avaliar_direitos_doacao_sangue_medula,
    )
    from saude_br.sus import ConsultarOpmSigtapInput, consultar_opm_sigtap

    py_reaj = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(percentual_aplicado=Decimal("5.11"))
    )
    py_prazos = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(categoria_atendimento="consulta_basica", dias_uteis_espera=5)
    )
    py_op = consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="unimed"))
    py_imp = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput(
            categoria_produto="medicamento_sem_registro",
            modalidade_transporte="remessa_expressa_ou_postal",
        )
    )
    py_pront = avaliar_acesso_prontuario(AcessoProntuarioInput())
    py_opm = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="ostomia"))
    py_doacao = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=30,
            data_referencia="2026-10-15",
        )
    )

    script = r"""
import fs from "node:fs";
import {
  auditarReajustePlanoSaude,
  avaliarPrazosECoberturaAns,
  consultarOperadoraAns,
} from "./web/js/ans.js";
import { avaliarImportacaoExcepcionalPf } from "./web/js/medicamentos.js";
import {
  avaliarAcessoProntuario,
  avaliarDireitosDoacaoSangueMedula,
} from "./web/js/paciente.js";
import { consultarOpmSigtap } from "./web/js/sus.js";

const params = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));
const out = {
  reaj: auditarReajustePlanoSaude({ percentual_aplicado: "5.11" }, params).nota_fiscalizacao_ans,
  prazos: avaliarPrazosECoberturaAns(
    { categoria_atendimento: "consulta_basica", dias_uteis_espera: 5 },
    params,
  ).nota_fiscalizacao_ans,
  op: consultarOperadoraAns({ consulta: "unimed" }, { paramsBundle: params }).nota_fiscalizacao_ans,
  imp: avaliarImportacaoExcepcionalPf(
    {
      categoria_produto: "medicamento_sem_registro",
      modalidade_transporte: "remessa_expressa_ou_postal",
    },
    params,
  ).nota_monitoramento_normativo,
  pront: avaliarAcessoProntuario({}, params).nota_monitoramento_normativo,
  opm: consultarOpmSigtap({ consulta: "ostomia" }, null, params).nota_monitoramento_normativo,
  doacao: avaliarDireitosDoacaoSangueMedula(
    { categoria_intervalo: "masculino", idade_anos: 30, data_referencia: "2026-10-15" },
    params,
  ).nota_transicao_normativa_2026,
};
console.log(JSON.stringify(out));
"""
    js = _run_node(script, {})

    assert js["reaj"] == py_reaj.nota_fiscalizacao_ans
    assert js["prazos"] == py_prazos.nota_fiscalizacao_ans
    assert js["op"] == py_op.nota_fiscalizacao_ans
    assert "RN ANS nº 659/2025" in js["reaj"]
    assert "01/05/2026" in js["reaj"]

    assert js["imp"] == py_imp.nota_monitoramento_normativo
    assert js["imp"].startswith("[consulta_publica_nao_vigente]")
    assert "1.439/2026" in js["imp"]

    assert js["pront"] == py_pront.nota_monitoramento_normativo
    assert js["pront"].startswith("[projeto_de_lei_em_tramitacao]")
    assert "PL nº 5.875/2013" in js["pront"]

    assert js["opm"] == py_opm.nota_monitoramento_normativo
    assert js["opm"].startswith("[projeto_de_lei_em_tramitacao]")
    assert "PL nº 1.936/2024" in js["opm"]

    assert js["doacao"] == py_doacao.nota_transicao_normativa_2026
    assert js["doacao"].startswith("[em_transicao]")
    assert "11.685" in js["doacao"]


def test_js_monitoramento_normativo_strict_and_fail_closed() -> None:
    script = r"""
import fs from "node:fs";
import {
  formatNotaFiscalizacaoAns,
  formatNotaMonitoramento,
  validateMonitoramentoNormativo,
} from "./web/js/core.js";
import { consultarOperadoraAns } from "./web/js/ans.js";
import { consultarOpmSigtap } from "./web/js/sus.js";

const paramsBundle = JSON.parse(fs.readFileSync("./web/data/params.json", "utf8"));
const base = paramsBundle.parametros["2026-10"];

const mustThrow = (label, fn) => {
  let threw = false;
  try {
    fn();
  } catch {
    threw = true;
  }
  if (!threw) throw new Error("Expected throw for: " + label);
};

// Null-prototype valid objects are accepted.
const nullProtoBase = Object.create(null);
nullProtoBase.monitoramento_normativo = structuredClone(base.monitoramento_normativo);
if (!formatNotaFiscalizacaoAns(nullProtoBase).includes("RN ANS nº 659/2025")) {
  throw new Error("Null-prototype valid params rejected");
}

// 1. status: "vigente" em CP/PL/transição
for (const key of [
  "cp_anvisa_1439_2026",
  "portaria_gm_ms_11685_2026",
  "pl_5875_2013",
  "pl_1936_2024",
]) {
  const c = structuredClone(base);
  c.monitoramento_normativo[key].status = "vigente";
  mustThrow(`vigente_spoof_${key}`, () => validateMonitoramentoNormativo(c));
  mustThrow(`vigente_cross_ans_${key}`, () => formatNotaFiscalizacaoAns(c));
  mustThrow(`vigente_cross_mon_${key}`, () => formatNotaMonitoramento(c, "pl_1936_2024"));
}

// 2. status trocado/arbitrário
{
  const c = structuredClone(base);
  c.monitoramento_normativo.cp_anvisa_1439_2026.status = "em_transicao";
  mustThrow("swapped_status_cp", () => formatNotaMonitoramento(c, "cp_anvisa_1439_2026"));

  const c2 = structuredClone(base);
  c2.monitoramento_normativo.rn_ans_659_2025.status = "em_transicao";
  mustThrow("swapped_status_rn659", () => formatNotaFiscalizacaoAns(c2));

  const c3 = structuredClone(base);
  c3.monitoramento_normativo.pl_5875_2013.status = "arbitrario";
  mustThrow("arbitrary_status", () => formatNotaMonitoramento(c3, "pl_5875_2013"));
}

// 3. chaves extras / ausentes / Symbol
{
  const c = structuredClone(base);
  c.monitoramento_normativo.extra_key = {};
  mustThrow("extra_section_key", () => validateMonitoramentoNormativo(c));

  const c2 = structuredClone(base);
  c2.monitoramento_normativo.pl_5875_2013.extra = "x";
  mustThrow("extra_item_key", () => validateMonitoramentoNormativo(c2));

  const c3 = structuredClone(base);
  delete c3.monitoramento_normativo.pl_1936_2024;
  mustThrow("missing_section_key", () => validateMonitoramentoNormativo(c3));

  const c4 = structuredClone(base);
  c4.monitoramento_normativo[Symbol("s")] = 1;
  mustThrow("symbol_key_section", () => validateMonitoramentoNormativo(c4));
}

// 4. campos opcionais vazios / whitespace / tipo errado
for (const optField of ["data_ato", "publicacao_dou", "periodo_contribuicoes"]) {
  for (const badVal of ["", "   ", 123, true, []]) {
    const c = structuredClone(base);
    c.monitoramento_normativo.cp_anvisa_1439_2026[optField] = badVal;
    mustThrow(`bad_opt_${optField}_${JSON.stringify(badVal)}`, () =>
      validateMonitoramentoNormativo(c),
    );
  }
}

// 5. vigencia_inicio inválida (não-ISO, padding errado, data inexistente)
for (const badDate of ["2026-02-30", "2026-5-1", " 2026-05-01 ", "01/05/2026", 20260501, null]) {
  const c = structuredClone(base);
  c.monitoramento_normativo.rn_ans_659_2025.vigencia_inicio = badDate;
  mustThrow(`bad_vigencia_${String(badDate)}`, () => formatNotaFiscalizacaoAns(c));
}

// 6. propriedades herdadas do prototype / array / custom prototype
{
  const c = structuredClone(base);
  c.monitoramento_normativo.pl_5875_2013 = Object.assign(
    Object.create({ norma: "X", resumo: "Y" }),
    { status: "projeto_de_lei_em_tramitacao" },
  );
  mustThrow("inherited_props", () => formatNotaMonitoramento(c, "pl_5875_2013"));

  class CustomObj {}
  const c2 = structuredClone(base);
  c2.monitoramento_normativo.pl_5875_2013 = Object.assign(
    new CustomObj(),
    c.monitoramento_normativo.pl_5875_2013,
  );
  mustThrow("custom_proto", () => validateMonitoramentoNormativo(c2));

  const c3 = structuredClone(base);
  c3.monitoramento_normativo = [];
  mustThrow("array_section", () => validateMonitoramentoNormativo(c3));

  mustThrow("key_rn_on_mon", () => formatNotaMonitoramento(base, "rn_ans_659_2025"));
}

// 7. MINOR #5 fail-closed quando paramsBundle ou parametros está ausente/null
mustThrow("op_no_bundle", () => consultarOperadoraAns({ consulta: "unimed" }, {}));
mustThrow("op_null_bundle", () =>
  consultarOperadoraAns({ consulta: "unimed" }, { paramsBundle: null }),
);
mustThrow("op_no_parametros", () =>
  consultarOperadoraAns(
    { consulta: "unimed" },
    {
      paramsBundle: {
        aviso_legal: paramsBundle.aviso_legal,
        canais_emergencia: paramsBundle.canais_emergencia,
      },
    },
  ),
);
mustThrow("opm_no_parametros", () =>
  consultarOpmSigtap(
    { consulta: "ostomia" },
    null,
    { aviso_legal: paramsBundle.aviso_legal, canais_emergencia: paramsBundle.canais_emergencia },
  ),
);

console.log(JSON.stringify({ ok: true }));
"""
    res = _run_node(script, {})
    assert res == {"ok": True}


def test_wbs85_app_ux_renderers_and_xss_safety() -> None:
    app_src = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")

    # 1. Garantir que innerHTML é usado exclusivamente para limpar containers (= "")
    inner_html_lines = [line.strip() for line in app_src.splitlines() if "innerHTML" in line]
    assert len(inner_html_lines) > 0
    for line in inner_html_lines:
        assert line.endswith('innerHTML = "";'), f"Uso inseguro de innerHTML: {line}"

    # 2. Validador de Receitas: exibe guarda_farmacia_anos quando presente
    assert "res.guarda_farmacia_anos !== null && res.guarda_farmacia_anos !== undefined" in app_src
    assert "Guarda na farmácia: ${res.guarda_farmacia_anos} anos" in app_src

    # 3. Falta no SUS: trim/omit de medicamento_ou_tecnologia + CONITEC cross-ref seguro
    assert 'document.getElementById("sus-medicamento")?.value || "").trim()' in app_src
    assert "medicamento_ou_tecnologia: medOuTec || undefined" in app_src
    assert "runtime.conitecPcdtsData || null" in app_src
    assert "isSafeGovBrHttpsUrl(m.url_oficial)" in app_src

    # 4. Operadoras ANS: destaca competências distintas IGR vs NIP e exibe nota_fiscalizacao_ans
    assert "IGR e NIP podem se referir a meses distintos" in app_src
    assert "res.competencia_igr" in app_src
    assert "res.competencia_nip" in app_src
    assert app_src.count("appendNormativeNote(out") >= 3
    assert "appendNormativeNote(outReaj, res.nota_fiscalizacao_ans)" in app_src
    assert "appendNormativeNote(outPrazos, res.nota_fiscalizacao_ans)" in app_src
    assert "appendNormativeNote(outPront, res.nota_monitoramento_normativo)" in app_src

    # 5. Alerta acessível de confirmação de sal (busca unificada e cesta)
    assert "appendSaltAmbiguityWarning(outBusca, consulta, distinctPrinciples)" in app_src
    assert (
        "appendSaltAmbiguityWarning(li, it.consulta, it.outros_principios_encontrados)" in app_src
    )

    # 6. Executar helpers reais via Node com payload XSS e prefixos de monitoramento
    el_match = re.search(r"function el\([\s\S]*?\n\}", app_src)
    norm_match = re.search(r"function appendNormativeNote\([\s\S]*?\n\}", app_src)
    salt_match = re.search(r"function appendSaltAmbiguityWarning\([\s\S]*?\n\}", app_src)
    assert el_match and norm_match and salt_match

    node_script = (
        'import { formatNormativeNoteText } from "./web/js/app-helpers.js";\n'
        + el_match.group(0)
        + "\n"
        + norm_match.group(0)
        + "\n"
        + salt_match.group(0)
        + r"""
const nodes = [];
globalThis.document = {
  createElement(tag) {
    return {
      tag,
      attrs: {},
      textContent: null,
      setAttribute(k, v) { this.attrs[k] = v; },
    };
  },
};
const container = { appendChild(n) { nodes.push(n); } };

appendNormativeNote(container, "");
appendNormativeNote(container, "   ");
appendNormativeNote(container, null);
appendNormativeNote(
  container,
  "[consulta_publica_nao_vigente] CP 1.439/2026 <img src=x onerror=alert(1)>",
);
appendNormativeNote(
  container,
  "[projeto_de_lei_em_tramitacao] PL 5.875/2013",
);
appendNormativeNote(
  container,
  "[projeto_de_lei_em_tramitacao] Projeto de lei em tramitação sobre guarda.",
);
appendNormativeNote(
  container,
  "[em_transicao] Portaria GM/MS nº 11.685/2026",
);
appendSaltAmbiguityWarning(container, "metoprolol<script>", [
  "Succinato de metoprolol",
  "Tartarato de metoprolol",
]);

console.log(JSON.stringify({ nodes }));
"""
    )
    out = _run_node(node_script, {})
    nodes = out["nodes"]
    assert len(nodes) == 5

    # CP não vigente humaniza prefixo, mantém role="note" e textContent literal
    assert nodes[0]["attrs"]["role"] == "note"
    assert nodes[0]["textContent"].startswith("Consulta pública (não vigente) · ")
    assert "[consulta_publica_nao_vigente]" not in nodes[0]["textContent"]
    assert "<img src=x onerror=alert(1)>" in nodes[0]["textContent"]

    # PL em tramitação humaniza prefixo sem duplicar e mantém role="note"
    assert nodes[1]["attrs"]["role"] == "note"
    assert nodes[1]["textContent"] == "Projeto de lei em tramitação · PL 5.875/2013"
    assert nodes[2]["attrs"]["role"] == "note"
    assert nodes[2]["textContent"] == "Projeto de lei em tramitação sobre guarda."
    assert nodes[3]["attrs"]["role"] == "note"
    assert nodes[3]["textContent"] == "Em transição · Portaria GM/MS nº 11.685/2026"
    for n in nodes[:4]:
        assert not re.search(r"\[[a-z0-9_]+\]", n["textContent"])

    # Alerta de sal usa role="status" e preserva texto literal sem HTML sink
    assert nodes[4]["attrs"]["role"] == "status"
    assert "confirme o sal exato" in nodes[4]["textContent"]
    assert "metoprolol<script>" in nodes[4]["textContent"]
    assert "Succinato de metoprolol" in nodes[4]["textContent"]
    assert "Tartarato de metoprolol" in nodes[4]["textContent"]


def test_cnes_missing_habilitacoes_warning_parity() -> None:
    shard_no_hab: dict[str, Any] = {
        "uf": "PI",
        "municipios": ["TERESINA"],
        "bairros": ["CENTRO"],
        "tipos": ["UBS"],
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
    shard_only_hemo: dict[str, Any] = {
        **shard_no_hab,
        "rows": [[*shard_no_hab["rows"][0][:13], 4]],
    }
    shard_with_ext: dict[str, Any] = {
        **shard_no_hab,
        "rows": [[*shard_no_hab["rows"][0][:13], 1]],
    }
    shard_explicit_true: dict[str, Any] = {**shard_no_hab, "has_habilitacoes": True}
    shard_explicit_false: dict[str, Any] = {**shard_with_ext, "has_habilitacoes": False}
    shard_legacy_13: dict[str, Any] = {**shard_no_hab, "rows": [shard_no_hab["rows"][0][:13]]}
    shard_empty: dict[str, Any] = {**shard_no_hab, "rows": []}
    script = r"""
import fs from "node:fs";
import { buscarUnidadesSusCnes } from "./web/js/cnes.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const hemoCer = buscarUnidadesSusCnes({ uf: "PI", habilitacao: "cer" }, input.shardOnlyHemo, {});
const hemoOk = buscarUnidadesSusCnes(
  { uf: "PI", habilitacao: "hemocentro" },
  input.shardOnlyHemo,
  {},
);
const filtered = buscarUnidadesSusCnes({ uf: "PI", habilitacao: "crie" }, input.shardWithExt, {});
const expTrue = buscarUnidadesSusCnes(
  { uf: "PI", habilitacao: "crie" },
  input.shardExplicitTrue,
  {},
);
const expFalse = buscarUnidadesSusCnes(
  { uf: "PI", habilitacao: "crie" },
  input.shardExplicitFalse,
  {},
);
const legacy13 = buscarUnidadesSusCnes({ uf: "PI", habilitacao: "cer" }, input.shardLegacy13, {});
const emptyShard = buscarUnidadesSusCnes({ uf: "PI", habilitacao: "cer" }, input.shardEmpty, {});
const noShard = buscarUnidadesSusCnes({ uf: "PI", habilitacao: "cer" }, null, {});
console.log(JSON.stringify({
  hemoCer: hemoCer.resumo,
  hemoOk: hemoOk.total_encontradas,
  filtered: filtered.resumo,
  expTrue: expTrue.resumo,
  expFalse: expFalse.resumo,
  legacy13: legacy13.resumo,
  emptyShard: emptyShard.resumo,
  noShard: noShard.resumo,
}));
"""
    js = _run_node(
        script,
        {
            "shardOnlyHemo": shard_only_hemo,
            "shardWithExt": shard_with_ext,
            "shardExplicitTrue": shard_explicit_true,
            "shardExplicitFalse": shard_explicit_false,
            "shardLegacy13": shard_legacy_13,
            "shardEmpty": shard_empty,
        },
    )
    assert js["hemoCer"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="cer"),
            shard_data=shard_only_hemo,
        ).resumo
    )
    assert "rlEstabSipac / rlEstabServClass" in js["hemoCer"]
    assert js["hemoOk"] == 1
    assert js["filtered"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="crie"),
            shard_data=shard_with_ext,
        ).resumo
    )
    assert js["expTrue"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="crie"),
            shard_data=shard_explicit_true,
        ).resumo
    )
    assert js["expFalse"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="crie"),
            shard_data=shard_explicit_false,
        ).resumo
    )
    assert js["legacy13"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="cer"),
            shard_data=shard_legacy_13,
        ).resumo
    )
    assert js["emptyShard"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="cer"),
            shard_data=shard_empty,
        ).resumo
    )
    assert js["noShard"] == (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="PI", habilitacao="cer"),
            shard_data=None,
        ).resumo
    )


def test_wbs91_same_origin_http_base_url_guard() -> None:
    script = """
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import { validateSafeDataBaseUrl } from "./web/js/core.js";
import { loadOperadorasAns } from "./web/js/ans.js";

const payloadObj = {
  schema_version: 2,
  snapshot_tag: "test",
  ano_base_idss: "2024",
  competencia_igr: "2026-09",
  competencia_nip: "2026-08",
  modalidades: ["Cooperativa Médica"],
  ufs: ["SP"],
  municipios: ["SAO PAULO"],
  rows: [],
};
const gzBytes = gzipSync(Buffer.from(JSON.stringify(payloadObj)));
const sha = createHash("sha256").update(gzBytes).digest("hex");
const manifest = {
  schema_version: 2,
  filename: "operadoras-ans.json.gz",
  sha256: sha,
  byte_size: gzBytes.length,
  record_count: 0,
};

const origFetch = globalThis.fetch;
const origLocDesc = Object.getOwnPropertyDescriptor(globalThis, "location");
const restoreLocation = () => {
  if (origLocDesc) {
    Object.defineProperty(globalThis, "location", origLocDesc);
  } else {
    delete globalThis.location;
  }
};
const seenUrls = [];
const mustFail = async (fn, label) => {
  try {
    await fn();
  } catch {
    return;
  }
  throw new Error(`Esperava rejeição para ${label}`);
};

globalThis.fetch = async (url) => {
  seenUrls.push(String(url));
  return {
    ok: true,
    status: 200,
    async arrayBuffer() {
      return gzBytes.buffer.slice(gzBytes.byteOffset, gzBytes.byteOffset + gzBytes.byteLength);
    },
  };
};

try {
  // Sem location: http:// deve continuar bloqueado
  delete globalThis.location;
  await mustFail(() => validateSafeDataBaseUrl("http://localhost:8765/data/ans/"), "no-loc");
  await mustFail(
    () => loadOperadorasAns(manifest, { baseUrl: "http://localhost:8765/data/ans/" }),
    "op-no-loc",
  );

  // Com location http://localhost:8765: apenas mesma origem passa
  Object.defineProperty(globalThis, "location", {
    configurable: true,
    value: { origin: "http://localhost:8765" },
  });
  const okUrl = validateSafeDataBaseUrl("http://localhost:8765/data/ans/", { trailingSlash: true });
  await loadOperadorasAns(manifest, { baseUrl: "http://localhost:8765/data/ans/" });
  await mustFail(() => validateSafeDataBaseUrl("http://evil.example/data/ans/"), "cross-origin");
  await mustFail(() => validateSafeDataBaseUrl("http://localhost:9999/data/ans/"), "diff-port");
  await mustFail(
    () => loadOperadorasAns(manifest, { baseUrl: "http://evil.example/data/ans/" }),
    "op-cross-origin",
  );
  await mustFail(
    () => validateSafeDataBaseUrl("http://user:pass@localhost:8765/data/ans/"),
    "creds",
  );
  await mustFail(
    () => validateSafeDataBaseUrl("http://localhost:8765/data/../secret/"),
    "traversal",
  );
  console.log(JSON.stringify({ okUrl, fetched: seenUrls }));
} finally {
  globalThis.fetch = origFetch;
  restoreLocation();
}
"""
    js = _run_node(script, {})
    assert js["okUrl"] == "http://localhost:8765/data/ans/"
    assert js["fetched"] == ["http://localhost:8765/data/ans/operadoras-ans.json.gz"]


def test_wbs91_webmcp_lazy_loads_manifests_and_report_share_guards() -> None:
    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    script = """
import { readFileSync } from "node:fs";
import { buildWebMcpTools } from "./web/js/webmcp.js";
import {
  buildToolShareHash,
  isShareableSlug,
  parseIncomingShareHash,
} from "./web/js/report.js";
import { buildFragmentShareUrl } from "./web/vendor/ecobr/share-state-core.js";
import { ALLOWED_NON_PII_KEYS } from "./web/js/core.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const called = [];
const runtime = {
  paramsBundle: input.paramsBundle,
  medsManifest: null,
  medsIndex: [],
  medsShards: {},
  cnesManifest: null,
  cnesShards: {},
  pfpbManifest: null,
  pfpbShards: {},
  rolAnsManifest: null,
  rolAnsData: null,
  operadorasAnsManifest: null,
  operadorasAnsData: null,
  opmSigtapManifest: null,
  opmSigtapData: null,
  conitecPcdtsManifest: null,
  conitecPcdtsData: null,
  ensureManifestLoaded: async (key) => {
    called.push(key);
    return null;
  },
};

const tools = buildWebMcpTools(runtime);
const byName = new Map(tools.map((t) => [t.name, t]));
const calls = [
  ["consultar_medicamento_unificado", { consulta: "losartana", uf: "SP" }],
  ["auditar_preco_cmed", { consulta: "losartana", uf: "SP", preco_cobrado: "20.00" }],
  ["buscar_unidades_sus_cnes", { uf: "SP" }],
  ["buscar_farmacias_credenciadas_pfpb", { uf: "SP" }],
  ["avaliar_acesso_rename_e_falta_sus", { pcdt_slug: "asma" }],
  ["avaliar_prazos_e_cobertura_ans", { codigo_tuss_ou_procedimento: "ressonancia" }],
  ["consultar_rol_ans_tuss", { consulta: "ressonancia" }],
  ["consultar_operadora_ans", { consulta: "unimed", uf: "SP" }],
  [
    "planejar_cesta_medicamentos",
    { itens: [{ consulta: "losartana", caixas_por_mes: 1 }], uf: "SP" },
  ],
  ["consultar_opm_sigtap", { consulta: "cadeira" }],
  ["consultar_conitec_pcdts", { consulta: "asma" }],
];

for (const [name, args] of calls) {
  const tool = byName.get(name);
  if (!tool) throw new Error(`Tool ausente: ${name}`);
  await tool.execute(args);
}

const piiOptions = { allowedKeys: ALLOWED_NON_PII_KEYS };
const cestaUrl = buildFragmentShareUrl({
  baseUrl: "https://vstiago.github.io/saude-br/",
  slug: "cesta-medicamentos",
  payload: { v: 1, fields: { "cesta-uf": "SP" } },
  format: "slug_and_s",
  piiOptions,
});
const cestaParsed = parseIncomingShareHash(cestaUrl.slice(cestaUrl.indexOf("#")));
const cnesHash = buildToolShareHash("https://vstiago.github.io/saude-br/", "unidades-sus", {
  "cnes-categoria": "todas",
  "cnes-habilitacao": "cer",
});
const cnesParsed = parseIncomingShareHash(cnesHash);
const blockedCestaHash = buildToolShareHash(
  "https://vstiago.github.io/saude-br/",
  "cesta-medicamentos",
  { "cesta-uf": "SP" },
);

console.log(
  JSON.stringify({
    called,
    cestaShareable: isShareableSlug("cesta-medicamentos"),
    cnesShareable: isShareableSlug("unidades-sus"),
    cestaParsedSlug: cestaParsed?.slug || null,
    cestaParsedBlocked: !isShareableSlug(cestaParsed?.slug),
    blockedCestaHash,
    cnesParsedFields: cnesParsed?.payload?.fields || null,
  }),
);
"""
    js = _run_node(script, {"paramsBundle": params_bundle})
    assert js["called"] == [
        "meds",
        "meds",
        "cnes",
        "pfpb",
        "conitec-pcdts",
        "rol-ans",
        "rol-ans",
        "operadoras-ans",
        "meds",
        "opm-sigtap",
        "conitec-pcdts",
    ]
    assert js["cestaShareable"] is False
    assert js["cnesShareable"] is True
    assert js["cestaParsedSlug"] == "cesta-medicamentos"
    assert js["cestaParsedBlocked"] is True
    assert js["blockedCestaHash"] == ""
    assert js["cnesParsedFields"] == {"cnes-categoria": "todas", "cnes-habilitacao": "cer"}


def test_wbs91_round3_adi_hydration_and_citizen_text() -> None:
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))

    # Confirma ordem: sincronização de #ans-demanda ocorre antes de hydratePanelFields
    sync_marker = 'if (shared.slug === "prazos-rol-ans" && Object.hasOwn(fields, "ans-demanda"))'
    route_slice = app_js.split("const applyRouteFromHash =")[1]
    assert route_slice.index(sync_marker) < route_slice.index("hydratePanelFields(panel, fields);")
    assert 'hash: isShareableSlug(shared.slug) ? rawHash : "",' in route_slice
    assert "formatCitizenText(res.resumo)" in app_js
    assert "(res.pendencias || []).map((msg) => formatCitizenText(msg))" in app_js
    assert "(res.alertas || []).map((msg) => formatCitizenText(msg))" in app_js

    script = """
import { readFileSync } from "node:fs";
import { avaliarPrazosECoberturaAns } from "./web/js/ans.js";
import {
  buildToolShareHash,
  hydratePanelFields,
  parseIncomingShareHash,
} from "./web/js/report.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const makeCtrl = (id, tagName, opts = {}) => {
  const { type = "", value = "", checked = false, disabled = false, options = [] } = opts;
  const listeners = new Map();
  const ctrl = {
    id,
    tagName,
    type,
    value,
    checked,
    disabled,
    options: options.map((v) => ({ value: v })),
    getAttribute: () => null,
    closest: () => null,
    addEventListener: (evt, fn) => {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    },
    dispatchEvent: (ev) => {
      for (const fn of listeners.get(ev.type) || []) fn({ target: ctrl });
      return true;
    },
  };
  return ctrl;
};

const ctrls = new Map();
const extraIds = [
  "ans-adi-sem-negativa",
  "ans-adi-sem-alt",
  "ans-adi-evidencia",
  "ans-adi-anvisa",
];
const allAdiIds = ["ans-adi-prescricao", ...extraIds];
const demSel = makeCtrl("ans-demanda", "SELECT", {
  value: "prazo_atendimento",
  options: ["prazo_atendimento", "negativa_cobertura_rol", "negativa_fora_do_rol"],
});
ctrls.set("ans-demanda", demSel);
for (const id of allAdiIds) {
  ctrls.set(id, makeCtrl(id, "INPUT", {
    type: "checkbox",
    checked: id === "ans-adi-prescricao",
    disabled: extraIds.includes(id),
  }));
}

// Replica syncAdiFieldsetState do app.js
demSel.addEventListener("change", () => {
  const isExtraRol = demSel.value === "negativa_fora_do_rol";
  for (const id of extraIds) ctrls.get(id).disabled = !isExtraRol;
});

const panel = { contains: (node) => Array.from(ctrls.values()).includes(node) };
globalThis.document = { getElementById: (id) => ctrls.get(id) || null };

const shareHash = buildToolShareHash("https://vstiago.github.io/saude-br/", "prazos-rol-ans", {
  "ans-demanda": "negativa_fora_do_rol",
  "ans-adi-prescricao": true,
  "ans-adi-sem-negativa": true,
  "ans-adi-sem-alt": true,
  "ans-adi-evidencia": true,
  "ans-adi-anvisa": true,
});
const parsed = parseIncomingShareHash(shareHash);
const fields = parsed.payload.fields;

// Primeiro sem sincronizar: confirma que antes da correção os 4 extra-rol seriam pulados
hydratePanelFields(panel, fields);
const beforeSync = allAdiIds.map((id) => ctrls.get(id).checked);

// Reset para estado inicial do boot e aplica fluxo corrigido de applyRouteFromHash
demSel.value = "prazo_atendimento";
demSel.dispatchEvent(new Event("change"));
for (const id of allAdiIds) ctrls.get(id).checked = id === "ans-adi-prescricao";

const targetDem = String(fields["ans-demanda"] ?? "");
if (demSel.options.some((opt) => opt.value === targetDem)) {
  demSel.value = targetDem;
  demSel.dispatchEvent(new Event("change", { bubbles: true }));
}
hydratePanelFields(panel, fields);

const afterSync = allAdiIds.map((id) => ({
  id,
  checked: ctrls.get(id).checked,
  disabled: ctrls.get(id).disabled,
}));
const res = avaliarPrazosECoberturaAns(
  {
    tipo_demanda: demSel.value,
    prescricao_profissional_habilitado: ctrls.get("ans-adi-prescricao").checked,
    sem_negativa_expressa_ou_par_ans: ctrls.get("ans-adi-sem-negativa").checked,
    sem_alternativa_adequada_no_rol: ctrls.get("ans-adi-sem-alt").checked,
    evidencia_cientifica_alto_nivel: ctrls.get("ans-adi-evidencia").checked,
    registro_anvisa: ctrls.get("ans-adi-anvisa").checked,
  },
  input.paramsBundle,
);

console.log(
  JSON.stringify({
    beforeSync,
    afterSync,
    atendidos: res.criterios_adi7265_atendidos,
    status: res.status,
  }),
);
"""
    js = _run_node(script, {"paramsBundle": params_bundle})
    assert js["beforeSync"] == [True, False, False, False, False]
    assert all(item["checked"] is True and item["disabled"] is False for item in js["afterSync"])
    assert js["atendidos"] == 5
    assert js["status"] == "direito_configurado"


def test_wbs92_reactive_shell_session_and_citizen_date_guard() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    sw_js = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")
    assert '"./vendor/ecobr/shared-state-core.js"' in sw_js
    assert '"./js/shell.js"' in sw_js

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function isValidIsoCalendarDate(" in app_js
    assert "function formatCitizenText(" in app_js

    # Extrai isValidIsoCalendarDate + formatCitizenText reais do app.js para teste direto em Node
    fn_start = app_js.index("const FIELD_DISPLAY_NAMES =")
    fn_end = app_js.index("function formatUserError(")
    citizen_snippet = app_js[fn_start:fn_end]

    script = r"""
import { readFileSync } from "node:fs";
import { formatIsoToBrDate } from "./web/js/core.js";
import { createSharedStateStore } from "./web/vendor/ecobr/shared-state-core.js";
import {
  applyBrDateMask,
  bindDateDaysSync,
  bindPresetButtons,
  bindProgressiveDisclosure,
  createJumpResultIndicator,
  createMemoryStorageAdapter,
  formatBrDateMaskValue,
  isControlConditionallyHidden,
  registerReactiveTool,
  validateNumericInput,
} from "./web/js/shell.js";

const input = JSON.parse(readFileSync(0, "utf-8"));

function makeEl(tag, opts = {}) {
  const attrs = new Map(Object.entries(opts.attrs || {}));
  const listeners = new Map();
  const classes = new Set((opts.className || "").split(/\s+/).filter(Boolean));
  const el = {
    tagName: tag.toUpperCase(),
    id: opts.id || "",
    type: opts.type || "",
    value: opts.value ?? "",
    checked: Boolean(opts.checked),
    disabled: Boolean(opts.disabled),
    hidden: Boolean(opts.hidden),
    min: opts.min ?? "",
    max: opts.max ?? "",
    textContent: opts.textContent || "",
    validity: opts.validity || { badInput: false },
    dataset: {},
    style: {},
    options: (opts.options || []).map((v) => ({ value: v })),
    children: [],
    parentElement: null,
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
      toggle: (c, force) => {
        const next = force === undefined ? !classes.has(c) : Boolean(force);
        if (next) classes.add(c);
        else classes.delete(c);
        return next;
      },
    },
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    setAttribute: (k, v) => attrs.set(k, String(v)),
    removeAttribute: (k) => attrs.delete(k),
    addEventListener: (evt, fn) => {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    },
    removeEventListener: (evt, fn) => {
      const arr = listeners.get(evt) || [];
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    dispatchEvent: (ev) => {
      const eventObj = { type: ev.type, target: ev.target || el, preventDefault() {} };
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(eventObj);
      return true;
    },
    appendChild: (child) => {
      child.parentElement = el;
      el.children.push(child);
      return child;
    },
    querySelectorAll: () => [],
    querySelector: () => null,
    closest: () => null,
    contains: () => false,
  };
  return el;
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// 1) registerReactiveTool: instant
const instantRuns = [];
const instantForm = makeEl("form");
const instantCtrl = registerReactiveTool({
  slug: "t-instant",
  mode: "instant",
  formEl: instantForm,
  onRun: ({ reason }) => instantRuns.push(reason),
});
instantCtrl.activate({ runInitial: true });
instantForm.dispatchEvent({ type: "input", target: makeEl("select") }); // ignorado
instantForm.dispatchEvent({
  type: "input",
  target: makeEl("input", { type: "checkbox" }),
}); // ignorado
instantForm.dispatchEvent({
  type: "input",
  target: makeEl("input", { type: "text", validity: { badInput: true } }),
}); // ignorado
instantForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
instantForm.dispatchEvent({ type: "change", target: makeEl("select") });
instantCtrl.destroy();

// 2) registerReactiveTool: debounced (300ms) com guarda e cancelamento
const debRuns = [];
let debCleared = 0;
let debQuery = "a";
const debForm = makeEl("form");
const debCtrl = registerReactiveTool({
  slug: "t-deb",
  mode: "debounced",
  formEl: debForm,
  debounceMs: 300,
  guard: () => debQuery.trim().length >= 2,
  onRun: ({ reason }) => debRuns.push(`${reason}:${debQuery}`),
  onClear: () => {
    debCleared += 1;
  },
});
debCtrl.activate({ runInitial: true }); // guarda falha -> onClear
debForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) }); // guarda falha
debQuery = "lo";
debForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
debQuery = "losartana";
debForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
await wait(120);
const debBefore300 = debRuns.length;
await wait(240);
const debAfter300 = [...debRuns];
debQuery = "captopril";
debForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
debCtrl.deactivate(); // cancela timer pendente
await wait(350);
const debAfterCancel = [...debRuns];
debCtrl.destroy();

// 3) registerReactiveTool: hybrid
const hybRuns = [];
const hybForm = makeEl("form");
const hybCtrl = registerReactiveTool({
  slug: "t-hyb",
  mode: "hybrid",
  formEl: hybForm,
  debounceMs: 300,
  hybridInstantIds: ["uf-sel"],
  hybridDebouncedIds: ["q-inp"],
  onRun: ({ reason, event }) => hybRuns.push(`${reason}:${event?.target?.id || "init"}`),
});
hybCtrl.activate({ runInitial: false });
hybForm.dispatchEvent({ type: "change", target: makeEl("select", { id: "uf-sel" }) });
const hybImmediate = hybRuns.length;
hybForm.dispatchEvent({ type: "input", target: makeEl("input", { id: "q-inp", type: "text" }) });
const hybBeforeWait = hybRuns.length;
await wait(350);
const hybAfterWait = [...hybRuns];
hybCtrl.destroy();

// 4) bindProgressiveDisclosure (data-show-when)
const modeSel = makeEl("select", {
  id: "pd-mode",
  value: "a",
  options: ["a", "b", "c"],
});
const chkExtra = makeEl("input", { id: "pd-chk", type: "checkbox", checked: false });
const nestedInput = makeEl("input", { id: "pd-val", type: "text", value: "preservado" });
const alreadyDisabled = makeEl("input", { id: "pd-orig-dis", type: "text", disabled: true });
const groupA = makeEl("div", { attrs: { "data-show-when": "pd-mode=b|c && pd-chk:checked" } });
groupA.appendChild(nestedInput);
groupA.appendChild(alreadyDisabled);
const pdMap = new Map([
  ["pd-mode", modeSel],
  ["pd-chk", chkExtra],
  ["pd-val", nestedInput],
  ["pd-orig-dis", alreadyDisabled],
]);
const pdRoot = makeEl("form");
pdRoot.ownerDocument = { getElementById: (id) => pdMap.get(id) || null };
pdRoot.querySelectorAll = (sel) => (sel === "[data-show-when]" ? [groupA] : []);
groupA.querySelectorAll = (sel) =>
  sel === "input, select, textarea" ? [nestedInput, alreadyDisabled] : [];
const pdCtrl = bindProgressiveDisclosure(pdRoot);
const pdHiddenState = {
  hidden: groupA.hidden,
  nestedDisabled: nestedInput.disabled,
  nestedIgnore: nestedInput.getAttribute("data-report-ignore"),
  conditionallyHidden: isControlConditionallyHidden(nestedInput, pdRoot),
};
modeSel.value = "b";
chkExtra.checked = true;
pdCtrl.update();
const pdShownState = {
  hidden: groupA.hidden,
  nestedDisabled: nestedInput.disabled,
  nestedIgnore: nestedInput.getAttribute("data-report-ignore"),
  nestedValue: nestedInput.value,
  origStillDisabled: alreadyDisabled.disabled,
  conditionallyHidden: isControlConditionallyHidden(nestedInput, pdRoot),
};
pdCtrl.destroy();

// 5) bindPresetButtons
const presetTarget = makeEl("input", { id: "pr-age", type: "number", value: "20" });
const presetRow = makeEl("div", { className: "preset-row" });
const presetBtn1 = makeEl("button", {
  attrs: { "data-preset": JSON.stringify({ "pr-age": "65" }), "data-preset-label": "Idoso" },
});
const presetBtn2 = makeEl("button", {
  attrs: { "data-preset": JSON.stringify({ "pr-age": "30" }), "data-preset-label": "Adulto" },
  className: "is-active",
});
presetRow.querySelectorAll = () => [presetBtn1, presetBtn2];
presetBtn1.closest = (s) =>
  s === "[data-preset]" ? presetBtn1 : s === ".preset-row" ? presetRow : null;
const presetRoot = makeEl("div");
presetRoot.ownerDocument = { getElementById: (id) => (id === "pr-age" ? presetTarget : null) };
presetRoot.contains = () => true;
let appliedPreset = null;
const presetCtrl = bindPresetButtons(presetRoot, {
  onApply: (info) => {
    appliedPreset = info;
  },
});
presetRoot.dispatchEvent({ type: "click", target: presetBtn1 });
presetCtrl.destroy();

// 6) Máscara dd/mm/aaaa + bindDateDaysSync bidirecional (elapsed & remaining) sem loop
const maskedRaw = formatBrDateMaskValue("231220269999");
const dateEl = makeEl("input", { id: "d-el", type: "text", value: "" });
const daysEl = makeEl("input", { id: "n-el", type: "number", value: "" });
const refEl = makeEl("input", { id: "r-el", type: "text", value: "23/12/2026" });
applyBrDateMask(dateEl);
dateEl.value = "13122026";
dateEl.dispatchEvent({ type: "input", target: dateEl });
const maskedAfterInput = dateEl.value;
const syncElapsed = bindDateDaysSync({
  dateInputEl: dateEl,
  daysInputEl: daysEl,
  refDateInputEl: refEl,
  mode: "elapsed",
});
syncElapsed.syncFromDate();
const elapsedDays = daysEl.value;
daysEl.value = "30";
syncElapsed.syncFromDays();
const elapsedDate = dateEl.value;
dateEl.value = "31/02/2026"; // inválida: não deve quebrar nem alterar dias
syncElapsed.syncFromDate();
const elapsedAfterInvalid = daysEl.value;
syncElapsed.destroy();

const remDateEl = makeEl("input", { type: "text", value: "" });
const remDaysEl = makeEl("input", { type: "number", value: "15" });
const syncRem = bindDateDaysSync({
  dateInputEl: remDateEl,
  daysInputEl: remDaysEl,
  refDateInputEl: refEl,
  mode: "remaining",
});
syncRem.syncFromDays();
const remDate = remDateEl.value;
remDateEl.value = "02/01/2027";
syncRem.syncFromDate();
const remDays = remDaysEl.value;
syncRem.destroy();

// 7) validateNumericInput
let badInputErr = "";
try {
  validateNumericInput(makeEl("input", { validity: { badInput: true } }), "Idade");
} catch (e) {
  badInputErr = e.message;
}
const brDecOk = validateNumericInput(makeEl("input", { value: "1.234,56" }), "Renda", {
  integer: false,
});

// 8) createMemoryStorageAdapter + createSharedStateStore (5 chaves anônimas, bloqueia PII)
const mem = createMemoryStorageAdapter();
const store = createSharedStateStore({
  storageKey: "saude_br_session_v1",
  storage: mem,
  fieldLinks: {
    uf: { type: "uf", label: "UF", controls: ["med-uf", "cnes-uf"] },
    idade: { type: "int", label: "Idade", controls: ["pfpb-idade", "ans-idade"] },
    renda_familiar: { type: "money", label: "Renda familiar", controls: ["pfpb-renda"] },
    membros_familia: { type: "int", label: "Membros", controls: ["pfpb-membros"] },
    tipo_plano: {
      type: "enum",
      label: "Tipo de plano",
      controls: ["ans-tipo", "ans-inad-contrato"],
    },
  },
  piiOptions: {
    allowedKeys: ["cpf_regular"],
    extraForbiddenKeys: ["cro", "coren", "nome_paciente"],
  },
});
store.capture("med-uf", "rj");
store.capture("pfpb-idade", "42");
store.capture("pfpb-renda", "1500.50");
store.capture("pfpb-membros", "3");
store.capture("ans-tipo", "coletivo_adesao");
const piiBlocked = store.capture("ans-tipo", "123.456.789-01");
const clinicalIgnored = [
  "pcdt_slug",
  "indicacao_clinica",
  "etapa_oncologia",
  "publico_raps",
  "modalidade_internacao",
  "cestaItens",
  "ans-prazos-tuss",
].map((id) => store.capture(id, "asma"));
const chipsBeforeClear = store.getSummaryChips().map((c) => `${c.key}:${c.value}`);
const prefillCnes = store.computePanelPrefill(["cnes-uf", "ans-inad-contrato"]);
store.clear();
const chipsAfterClear = store.getSummaryChips();

// 9) formatCitizenText extraído de web/js/app.js
const evalCitizen = new Function(
  "formatIsoToBrDate",
  `${input.citizenSnippet}\nreturn formatCitizenText;`,
);
const formatCitizenText = evalCitizen(formatIsoToBrDate);
const citizenCases = {
  nonDate: formatCitizenText("Código 1234-99-45 mantido"),
  invalidLeap: formatCitizenText("Inválida 2026-02-29 mantida"),
  validDate: formatCitizenText("Válida em 2026-12-23"),
  validLeap: formatCitizenText("Bissexto em 2024-02-29"),
  lowYear: formatCitizenText("Registro 0099-01-01"),
};

// 10) createJumpResultIndicator
const jumpLabel = makeEl("span", { className: "jump-label", textContent: "Ver resultado ↓" });
const jumpBtn = makeEl("button");
jumpBtn.querySelector = (s) => (s === ".jump-label" ? jumpLabel : null);
const jumpInd = createJumpResultIndicator(jumpBtn);
jumpInd.markUpdated();
const jumpUpdated = {
  hasClass: jumpBtn.classList.contains("has-update"),
  text: jumpLabel.textContent,
};
jumpInd.clear();
const jumpCleared = {
  hasClass: jumpBtn.classList.contains("has-update"),
  text: jumpLabel.textContent,
};

console.log(
  JSON.stringify({
    instantRuns,
    debCleared,
    debBefore300,
    debAfter300,
    debAfterCancel,
    hybImmediate,
    hybBeforeWait,
    hybAfterWait,
    pdHiddenState,
    pdShownState,
    presetAge: presetTarget.value,
    presetActive1: presetBtn1.classList.contains("is-active"),
    presetActive2: presetBtn2.classList.contains("is-active"),
    appliedPresetName: appliedPreset?.presetName,
    maskedRaw,
    maskedAfterInput,
    elapsedDays,
    elapsedDate,
    elapsedAfterInvalid,
    remDate,
    remDays,
    badInputErr,
    brDecOk,
    piiBlocked,
    clinicalIgnored,
    chipsBeforeClear,
    prefillCnes,
    chipsAfterClear,
    citizenCases,
    jumpUpdated,
    jumpCleared,
  }),
);
"""
    js = _run_node(script, {"citizenSnippet": citizen_snippet})
    assert js["instantRuns"] == ["initial", "input", "change"]
    # activate() não dispara onClear ao falhar guarda inicial; input com guarda falsa dispara 1x
    assert js["debCleared"] == 1
    assert js["debBefore300"] == 0
    assert js["debAfter300"] == ["input:losartana"]
    assert js["debAfterCancel"] == ["input:losartana"]
    assert js["hybImmediate"] == 1
    assert js["hybBeforeWait"] == 1
    assert js["hybAfterWait"] == ["change:uf-sel", "input:q-inp"]
    assert js["pdHiddenState"] == {
        "hidden": True,
        "nestedDisabled": True,
        "nestedIgnore": "true",
        "conditionallyHidden": True,
    }
    assert js["pdShownState"] == {
        "hidden": False,
        "nestedDisabled": False,
        "nestedIgnore": None,
        "nestedValue": "preservado",
        "origStillDisabled": True,
        "conditionallyHidden": False,
    }
    assert js["presetAge"] == "65"
    assert js["presetActive1"] is True
    assert js["presetActive2"] is False
    assert js["appliedPresetName"] == "Idoso"
    assert js["maskedRaw"] == "23/12/2026"
    assert js["maskedAfterInput"] == "13/12/2026"
    assert js["elapsedDays"] == "10"
    assert js["elapsedDate"] == "23/11/2026"
    assert js["elapsedAfterInvalid"] == "30"
    assert js["remDate"] == "07/01/2027"
    assert js["remDays"] == "10"
    assert "número válido" in js["badInputErr"]
    assert js["brDecOk"] == "1234.56"
    assert js["piiBlocked"] is None
    assert js["clinicalIgnored"] == [None] * 7
    assert js["chipsBeforeClear"] == [
        "uf:RJ",
        "idade:42",
        "renda_familiar:1500.50",
        "membros_familia:3",
        "tipo_plano:coletivo_adesao",
    ]
    assert {item["controlId"]: item["value"] for item in js["prefillCnes"]} == {
        "cnes-uf": "RJ",
        "ans-inad-contrato": "coletivo_adesao",
    }
    assert js["chipsAfterClear"] == []
    assert js["citizenCases"] == {
        "nonDate": "Código 1234-99-45 mantido",
        "invalidLeap": "Inválida 2026-02-29 mantida",
        "validDate": "Válida em 23/12/2026",
        "validLeap": "Bissexto em 29/02/2024",
        "lowYear": "Registro 01/01/0099",
    }
    assert js["jumpUpdated"] == {"hasClass": True, "text": "Ver resultado (atualizado) ↓"}
    assert js["jumpCleared"] == {"hasClass": False, "text": "Ver resultado ↓"}


def test_wbs92_round1_session_pii_bounds_mask_cursor_and_disclosure() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'CACHE_NAME = "saude-br-v0.10.0-2"' in (ROOT / "web" / "sw.js").read_text(
        encoding="utf-8"
    )
    assert "runInitial: false," in app_js.split("const applyRouteFromHash =")[1]

    # Extrai helpers reais de app.js para validar em Node
    date_guard_src = app_js[
        app_js.index("function isValidIsoCalendarDate(") : app_js.index(
            "function formatCitizenText("
        )
    ]
    parse_dec_src = app_js[
        app_js.index("function parseBrDecimal(") : app_js.index("function populateUfSelects(")
    ]
    norm_src = app_js[
        app_js.index("const UF_SET =") : app_js.index("function formatSessionChipDisplay(")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import { ALLOWED_NON_PII_KEYS, assertZeroPii } from "./web/js/core.js";
import { createSharedStateStore } from "./web/vendor/ecobr/shared-state-core.js";
import {
  applyBrDateMask,
  bindDateDaysSync,
  bindPresetButtons,
  bindProgressiveDisclosure,
  createJumpResultIndicator,
  createMemoryStorageAdapter,
  evaluateShowWhen,
  registerReactiveTool,
} from "./web/js/shell.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const UFS = [
  "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT",
  "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
];
const SESSION_TIPO_PLANO_SET = new Set([
  "individual_familiar",
  "coletivo_empresarial",
  "coletivo_adesao",
]);
const mem = createMemoryStorageAdapter();
const sessionStore = createSharedStateStore({
  storageKey: "saude_br_session_v1",
  storage: mem,
  fieldLinks: {
    uf: { type: "uf", label: "UF", controls: ["med-uf", "op-ans-uf"] },
    idade: { type: "int", label: "Idade", controls: ["pfpb-idade"] },
    membros_familia: { type: "int", label: "Membros", controls: ["pfpb-membros"] },
    renda_familiar: { type: "money", label: "Renda familiar", controls: ["pfpb-renda"] },
    tipo_plano: { type: "enum", label: "Tipo de plano", controls: ["ans-tipo"] },
  },
  piiOptions: {
    allowedKeys: ALLOWED_NON_PII_KEYS,
    extraForbiddenKeys: ["cro", "coren", "nome_paciente"],
  },
});

const buildHelpers = new Function(
  "UFS",
  "SESSION_TIPO_PLANO_SET",
  "sessionStore",
  "assertZeroPii",
  `${input.dateGuardSrc}\n${input.parseDecSrc}\n${input.normSrc}\n` +
    "return { isValidIsoCalendarDate, normalizeSessionControlValue, deleteSessionKey };",
);
const { isValidIsoCalendarDate, normalizeSessionControlValue, deleteSessionKey } =
  buildHelpers(UFS, SESSION_TIPO_PLANO_SET, sessionStore, assertZeroPii);

const yearZeroValid = isValidIsoCalendarDate("0000-01-01");
const validDate = isValidIsoCalendarDate("2026-12-23");
const normResults = {
  ufBad: normalizeSessionControlValue("uf", "XX"),
  ufOk: normalizeSessionControlValue("uf", "sp"),
  idadeCpf: normalizeSessionControlValue("idade", "12345678901"),
  idadeHigh: normalizeSessionControlValue("idade", "121"),
  idadeOk: normalizeSessionControlValue("idade", "42"),
  membrosZero: normalizeSessionControlValue("membros_familia", "0"),
  membrosHigh: normalizeSessionControlValue("membros_familia", "31"),
  membrosOk: normalizeSessionControlValue("membros_familia", "4"),
  rendaCns: normalizeSessionControlValue("renda_familiar", "700123456789012"),
  rendaHuge: normalizeSessionControlValue("renda_familiar", "10000001"),
  rendaOk: normalizeSessionControlValue("renda_familiar", "1.500,50"),
  planoBad: normalizeSessionControlValue("tipo_plano", "outro"),
  planoOk: normalizeSessionControlValue("tipo_plano", "coletivo_adesao"),
};

sessionStore.capture("med-uf", normResults.ufOk);
sessionStore.capture("pfpb-idade", normResults.idadeOk);
deleteSessionKey("uf");
const chipsAfterDelete = sessionStore.getSummaryChips().map((c) => `${c.key}:${c.value}`);

function makeEl(tag, opts = {}) {
  const attrs = new Map(Object.entries(opts.attrs || {}));
  const listeners = new Map();
  const classes = new Set((opts.className || "").split(/\s+/).filter(Boolean));
  const el = {
    tagName: tag.toUpperCase(),
    id: opts.id || "",
    type: opts.type || "",
    value: opts.value ?? "",
    checked: Boolean(opts.checked),
    disabled: Boolean(opts.disabled),
    hidden: Boolean(opts.hidden),
    textContent: opts.textContent || "",
    validity: opts.validity || { badInput: false },
    selectionStart: opts.selectionStart ?? null,
    selectionEnd: opts.selectionEnd ?? null,
    dataset: {},
    style: {},
    parentElement: null,
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
    },
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    setAttribute: (k, v) => attrs.set(k, String(v)),
    removeAttribute: (k) => attrs.delete(k),
    setSelectionRange: (s, e) => {
      el.selectionStart = s;
      el.selectionEnd = e;
    },
    addEventListener: (evt, fn) => {
      if (!listeners.has(evt)) listeners.set(evt, []);
      listeners.get(evt).push(fn);
    },
    removeEventListener: (evt, fn) => {
      const arr = listeners.get(evt) || [];
      const idx = arr.indexOf(fn);
      if (idx >= 0) arr.splice(idx, 1);
    },
    dispatchEvent: (ev) => {
      const eventObj = { type: ev.type, target: ev.target || el, preventDefault() {} };
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(eventObj);
      return true;
    },
    querySelectorAll: () => [],
    querySelector: () => null,
    closest: () => null,
    contains: () => false,
  };
  return el;
}

// applyBrDateMask preserva posição lógica de dígitos do cursor
const maskEl = makeEl("input", { type: "text", value: "1234", selectionStart: 3 });
applyBrDateMask(maskEl);
maskEl.dispatchEvent({ type: "input", target: maskEl });
const maskCursor1 = { value: maskEl.value, pos: maskEl.selectionStart };
maskEl.value = "12032026";
maskEl.selectionStart = 4;
maskEl.dispatchEvent({ type: "input", target: maskEl });
const maskCursor2 = { value: maskEl.value, pos: maskEl.selectionStart };

// bindDateDaysSync limpa campo par quando esvaziado ou diff < 0
const syncDate = makeEl("input", { type: "text", value: "13/12/2026" });
const syncDays = makeEl("input", { type: "number", value: "10" });
const syncRef = makeEl("input", { type: "text", value: "23/12/2026" });
const syncCtrl = bindDateDaysSync({
  dateInputEl: syncDate,
  daysInputEl: syncDays,
  refDateInputEl: syncRef,
  mode: "elapsed",
});
syncDate.value = "";
syncCtrl.syncFromDate();
const daysAfterEmptyDate = syncDays.value;
syncDays.value = "5";
syncCtrl.syncFromDays();
syncDays.value = "";
syncCtrl.syncFromDays();
const dateAfterEmptyDays = syncDate.value;
syncDate.value = "30/12/2026"; // futura em modo elapsed -> diff < 0
syncDays.value = "99";
syncCtrl.syncFromDate();
const daysAfterFuture = syncDays.value;
syncCtrl.destroy();

// evaluateShowWhen fail-closed
const failRoot = makeEl("form");
failRoot.ownerDocument = { getElementById: () => null };
const failClosed = [
  evaluateShowWhen("", failRoot),
  evaluateShowWhen("inexistente=a", failRoot),
  evaluateShowWhen("inexistente:checked", failRoot),
  evaluateShowWhen("sem-operador", failRoot),
];

// bindProgressiveDisclosure aninhado
const outerSel = makeEl("select", { id: "out-s", value: "off" });
const innerChk = makeEl("input", { id: "in-c", type: "checkbox", checked: true });
const innerField = makeEl("input", { id: "in-f", type: "text", value: "salvo" });
const outerGroup = makeEl("div", { attrs: { "data-show-when": "out-s=on" } });
const innerGroup = makeEl("div", { attrs: { "data-show-when": "in-c:checked" } });
innerGroup.parentElement = outerGroup;
innerField.parentElement = innerGroup;
outerGroup.querySelectorAll = () => [innerField];
innerGroup.querySelectorAll = () => [innerField];
const nestedMap = new Map([
  ["out-s", outerSel],
  ["in-c", innerChk],
]);
const nestedRoot = makeEl("form");
nestedRoot.ownerDocument = { getElementById: (id) => nestedMap.get(id) || null };
nestedRoot.querySelectorAll = (s) => (s === "[data-show-when]" ? [outerGroup, innerGroup] : []);
const nestedPd = bindProgressiveDisclosure(nestedRoot);
const nestedWhenOuterHidden = {
  disabled: innerField.disabled,
  ignore: innerField.getAttribute("data-report-ignore"),
};
outerSel.value = "on";
nestedPd.update();
const nestedWhenOuterShown = {
  disabled: innerField.disabled,
  ignore: innerField.getAttribute("data-report-ignore"),
  value: innerField.value,
};
nestedPd.destroy();

// registerReactiveTool: startActive=false e badInput cancelando debounce
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const inactiveRuns = [];
const inactiveForm = makeEl("form");
const inactiveCtrl = registerReactiveTool({
  slug: "t-inactive",
  mode: "instant",
  formEl: inactiveForm,
  startActive: false,
  onRun: () => inactiveRuns.push(1),
});
inactiveForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
const runsWhileInactive = inactiveRuns.length;
inactiveCtrl.destroy();

const badRuns = [];
const badForm = makeEl("form");
const badCtrl = registerReactiveTool({
  slug: "t-bad",
  mode: "debounced",
  formEl: badForm,
  debounceMs: 120,
  onRun: () => badRuns.push(1),
});
badForm.dispatchEvent({ type: "input", target: makeEl("input", { type: "text" }) });
badForm.dispatchEvent({
  type: "input",
  target: makeEl("input", { type: "text", validity: { badInput: true } }),
});
await wait(180);
const runsAfterBadCancel = badRuns.length;
badCtrl.destroy();

// bindPresetButtons limpa .is-active ao editar manualmente
const prInput = makeEl("input", { id: "pm-x", type: "text", value: "a" });
const prBtn = makeEl("button", {
  attrs: { "data-preset": JSON.stringify({ "pm-x": "b" }) },
});
prBtn.closest = (s) => (s === "[data-preset]" ? prBtn : null);
const prRoot = makeEl("div");
prRoot.ownerDocument = { getElementById: (id) => (id === "pm-x" ? prInput : null) };
prRoot.contains = () => true;
prRoot.querySelectorAll = (s) => (s === "[data-preset]" ? [prBtn] : []);
const prCtrl = bindPresetButtons(prRoot);
prRoot.dispatchEvent({ type: "click", target: prBtn });
const presetActiveAfterClick = prBtn.classList.contains("is-active");
prRoot.dispatchEvent({ type: "input", target: prInput });
const presetActiveAfterEdit = prBtn.classList.contains("is-active");
prCtrl.destroy();

// createJumpResultIndicator com IntersectionObserver
let ioCb = null;
globalThis.IntersectionObserver = class {
  constructor(cb) {
    ioCb = cb;
  }
  observe() {}
  disconnect() {}
};
const jLong = makeEl("span", { className: "jump-label-long", textContent: "Ver resultado ↓" });
const jShort = makeEl("span", { className: "jump-label-short", textContent: "Resultado ↓" });
const jBtn = makeEl("button", { hidden: true });
jBtn.querySelector = (s) =>
  s === ".jump-label-long" ? jLong : s === ".jump-label-short" ? jShort : null;
const jInd = createJumpResultIndicator(jBtn);
const emptyPanel = makeEl("section");
emptyPanel.querySelectorAll = () => [];
jInd.observePanel(emptyPanel);
const hiddenWhenNoResult = jBtn.hidden;
const resBox = makeEl("div", { hidden: false });
const filledPanel = makeEl("section");
filledPanel.querySelectorAll = () => [resBox];
jInd.observePanel(filledPanel);
ioCb([{ target: resBox, isIntersecting: false }]);
const hiddenWhenOffscreen = jBtn.hidden;
jInd.markUpdated();
const updatedShortLabel = jShort.textContent;
ioCb([{ target: resBox, isIntersecting: true }]);
const hiddenWhenVisible = jBtn.hidden;

console.log(
  JSON.stringify({
    yearZeroValid,
    validDate,
    normResults,
    chipsAfterDelete,
    maskCursor1,
    maskCursor2,
    daysAfterEmptyDate,
    dateAfterEmptyDays,
    daysAfterFuture,
    failClosed,
    nestedWhenOuterHidden,
    nestedWhenOuterShown,
    runsWhileInactive,
    runsAfterBadCancel,
    presetActiveAfterClick,
    presetActiveAfterEdit,
    hiddenWhenNoResult,
    hiddenWhenOffscreen,
    updatedShortLabel,
    hiddenWhenVisible,
  }),
);
"""
    js = _run_node(
        script,
        {
            "dateGuardSrc": date_guard_src,
            "parseDecSrc": parse_dec_src,
            "normSrc": norm_src,
        },
    )
    assert js["yearZeroValid"] is False
    assert js["validDate"] is True
    assert js["normResults"] == {
        "ufBad": None,
        "ufOk": "SP",
        "idadeCpf": None,
        "idadeHigh": None,
        "idadeOk": "42",
        "membrosZero": None,
        "membrosHigh": None,
        "membrosOk": "4",
        "rendaCns": None,
        "rendaHuge": None,
        "rendaOk": "1500.50",
        "planoBad": None,
        "planoOk": "coletivo_adesao",
    }
    assert js["chipsAfterDelete"] == ["idade:42"]
    assert js["maskCursor1"] == {"value": "12/34", "pos": 4}
    assert js["maskCursor2"] == {"value": "12/03/2026", "pos": 5}
    assert js["daysAfterEmptyDate"] == ""
    assert js["dateAfterEmptyDays"] == ""
    assert js["daysAfterFuture"] == ""
    assert js["failClosed"] == [False, False, False, False]
    assert js["nestedWhenOuterHidden"] == {"disabled": True, "ignore": "true"}
    assert js["nestedWhenOuterShown"] == {"disabled": False, "ignore": None, "value": "salvo"}
    assert js["runsWhileInactive"] == 0
    assert js["runsAfterBadCancel"] == 0
    assert js["presetActiveAfterClick"] is True
    assert js["presetActiveAfterEdit"] is False
    assert js["hiddenWhenNoResult"] is True
    assert js["hiddenWhenOffscreen"] is False
    assert js["updatedShortLabel"] == "Resultado atualizado ↓"
    assert js["hiddenWhenVisible"] is True


def test_wbs93_handoffs_show_when_or_and_cesta_reactivity() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")

    rec_select = re.search(r'<select[^>]*id="rec-tipo"[^>]*>(.*?)</select>', html_src, re.S)
    assert rec_select is not None
    rec_options = sorted(set(re.findall(r'<option\s+value="([^"]+)"', rec_select.group(1))))
    classes_keys = sorted(params_bundle["controlados_antimicrobianos"]["classes"].keys())

    handoff_src = app_js[
        app_js.index("let pendingHandoff = null;") : app_js.index("function appendList(")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import { createJumpResultIndicator, evaluateShowWhen } from "./web/js/shell.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const MODULE_IDS = [
  "medicamentos",
  "farmacia-popular",
  "falta-sus",
  "cesta-medicamentos",
  "validador-receitas",
  "conitec-pcdts",
  "requerimentos",
];
let openedTool = null;
const openTool = (slug) => {
  openedTool = slug;
  return false;
};

const factory = new Function(
  "MODULE_IDS",
  "openTool",
  `${input.handoffSrc}\n` +
    "return { setPendingHandoff, consumePendingHandoff, navigateWithHandoff, " +
    "mapClasseRegulatoriaToRecTipo, resolvePfpbIndicacaoForMedItem, extractBrlInputValue };",
);
const h = factory(MODULE_IDS, openTool);

// 1. Mapeamento completo classe_regulatoria -> #rec-tipo
const recMap = {};
for (const cls of input.classesKeys) {
  recMap[cls] = h.mapClasseRegulatoriaToRecTipo(cls);
}
const recFallback = h.mapClasseRegulatoriaToRecTipo("desconhecida");

// 2. Mapeamento PFPB para handoff (incluindo ambiguidade beclometasona)
const pfpbLosartana = h.resolvePfpbIndicacaoForMedItem(
  { principio_ativo: "Losartana potássica", principio_ativo_norm: "LOSARTANA POTASSICA" },
  input.paramsBundle,
);
const pfpbMetformina = h.resolvePfpbIndicacaoForMedItem(
  { principio_ativo: "Cloridrato de metformina", principio_ativo_norm: "CLORIDRATO DE METFORMINA" },
  input.paramsBundle,
);
const pfpbBecloAmb = h.resolvePfpbIndicacaoForMedItem(
  {
    principio_ativo: "Dipropionato de beclometasona",
    principio_ativo_norm: "DIPROPIONATO DE BECLOMETASONA",
  },
  input.paramsBundle,
);
const pfpbBecloNasal = h.resolvePfpbIndicacaoForMedItem(
  {
    principio_ativo: "Dipropionato de beclometasona spray nasal",
    principio_ativo_norm: "DIPROPIONATO DE BECLOMETASONA",
  },
  input.paramsBundle,
);
const brlExtracted = h.extractBrlInputValue("R$ 1.234,56");

// 3. Handoff transitório: consumo único e descarte quando destino diverge
h.setPendingHandoff("validador-receitas", { tipo_receita: "lista_c3" });
const wrongConsume = h.consumePendingHandoff("farmacia-popular");
const afterWrongConsume = h.consumePendingHandoff("validador-receitas");
h.navigateWithHandoff("cesta-medicamentos", { consulta: "losartana potassica 50mg", uf: "RJ" });
const cestaConsumed = h.consumePendingHandoff("cesta-medicamentos");
const cestaSecondRead = h.consumePendingHandoff("cesta-medicamentos");

// 4. evaluateShowWhen com disjunção || e precedência com &&
function makeCtrl(value = "", checked = false) {
  return { value, checked };
}
const ctrlMap = new Map([
  ["sus-componente", makeCtrl("nao_sei")],
  ["sus-pcdt-slug", makeCtrl("")],
  ["sus-falta", makeCtrl("", false)],
]);
const rootEl = {
  ownerDocument: { getElementById: (id) => ctrlMap.get(id) || null },
  querySelector: () => null,
};
const expr = "sus-componente=ceaf_especializado||sus-pcdt-slug!=";
const orNone = evaluateShowWhen(expr, rootEl);
ctrlMap.get("sus-componente").value = "ceaf_especializado";
const orComp = evaluateShowWhen(expr, rootEl);
ctrlMap.get("sus-componente").value = "cbaf_basico";
ctrlMap.get("sus-pcdt-slug").value = "asma";
const orSlug = evaluateShowWhen(expr, rootEl);
const orFailEmpty1 = evaluateShowWhen("sus-componente=cbaf_basico||", rootEl);
const orFailEmpty2 = evaluateShowWhen("||sus-componente=cbaf_basico", rootEl);
const orPrecFalse = evaluateShowWhen(
  "sus-componente=cbaf_basico&&sus-falta:checked||sus-pcdt-slug=dpoc",
  rootEl,
);
ctrlMap.get("sus-falta").checked = true;
const orPrecTrue = evaluateShowWhen(
  "sus-componente=cbaf_basico&&sus-falta:checked||sus-pcdt-slug=dpoc",
  rootEl,
);

// 5. IntersectionObserver usa threshold 0.01
let capturedOpts = null;
globalThis.IntersectionObserver = class {
  constructor(_cb, opts) {
    capturedOpts = opts;
  }
  observe() {}
  disconnect() {}
};
const jBtn = {
  hidden: true,
  classList: { add() {}, remove() {} },
  setAttribute() {},
  querySelector: () => null,
};
const ind = createJumpResultIndicator(jBtn);
ind.observePanel({ querySelectorAll: () => [{}] });

console.log(
  JSON.stringify({
    recMap,
    recFallback,
    pfpbLosartana,
    pfpbMetformina,
    pfpbBecloAmb,
    pfpbBecloNasal,
    brlExtracted,
    wrongConsume,
    afterWrongConsume,
    openedTool,
    cestaConsumed,
    cestaSecondRead,
    orNone,
    orComp,
    orSlug,
    orFailEmpty1,
    orFailEmpty2,
    orPrecFalse,
    orPrecTrue,
    ioThreshold: capturedOpts?.threshold ?? null,
  }),
);
"""
    js = _run_node(
        script,
        {
            "handoffSrc": handoff_src,
            "classesKeys": classes_keys,
            "paramsBundle": params_bundle,
        },
    )
    assert set(js["recMap"].keys()) == set(classes_keys)
    for cls, target in js["recMap"].items():
        assert target in rec_options, f"{cls} -> {target} ausente em #rec-tipo"
    assert js["recMap"]["lista_c3"] == "lista_c3"
    assert js["recMap"]["lista_c5"] == "lista_c5"
    assert js["recMap"]["retencao_glp1"] == "retencao_glp1"
    assert js["recMap"]["lista_c1"] == "controle_especial_c1"
    assert js["recMap"]["lista_b1"] == "notificacao_b1_b2_azul"
    assert js["recMap"]["lista_b2"] == "notificacao_b1_b2_azul"
    assert js["recMap"]["lista_a"] == "notificacao_a_amarela"
    assert js["recMap"]["lista_c2"] == "retinoide_c2"
    assert js["recFallback"] == "simples"

    assert js["pfpbLosartana"] == "hipertensao"
    assert js["pfpbMetformina"] == "diabetes"
    assert js["pfpbBecloAmb"] is None
    assert js["pfpbBecloNasal"] == "rinite"
    assert js["brlExtracted"] == "1.234,56"

    assert js["wrongConsume"] is None
    assert js["afterWrongConsume"] is None
    assert js["openedTool"] == "cesta-medicamentos"
    assert js["cestaConsumed"] == {"consulta": "losartana potassica 50mg", "uf": "RJ"}
    assert js["cestaSecondRead"] is None

    assert js["orNone"] is False
    assert js["orComp"] is True
    assert js["orSlug"] is True
    assert js["orFailEmpty1"] is False
    assert js["orFailEmpty2"] is False
    assert js["orPrecFalse"] is False
    assert js["orPrecTrue"] is True
    assert js["ioThreshold"] == 0.01

    # Cesta: presença de stepper +/- e limpeza de resultado obsoleto
    cesta_src = app_js[
        app_js.index("function wireCestaMedicamentos(") : app_js.index("function wireImportacaoPf(")
    ]
    assert 'data-stepper": "dec"' in cesta_src
    assert 'data-stepper": "inc"' in cesta_src
    assert "invalidateAndClearResult();" in cesta_src
    assert "mySeq !== cestaCalcSeq" in cesta_src


def test_wbs93_round1_ceaf_cbaf_cmed_handoffs_and_aria() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")

    # Extrai helpers reais de app.js
    norm_fn_src = app_js[
        app_js.index("function normalizeCatalogText(") : app_js.index(
            "function resolvePfpbIndicacaoForMedItem("
        )
    ]
    cmed_fmt_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("const RENAME_COMPONENT_TITLES =")
    ]
    static_hash_src = app_js[
        app_js.index("function buildStaticHandoffHash(") : app_js.index(
            "function navigateWithHandoff("
        )
    ]

    # Verifica guardas de controles desabilitados e hooks Round-1 em app.js
    falta_src = app_js[app_js.index("const runFaltaSus =") : app_js.index("const faltaReactive =")]
    assert "grupoCeafEl && !grupoCeafEl.disabled" in falta_src
    assert "lmeEl && !lmeEl.disabled && lmeEl.checked" in falta_src
    assert "diasLmeEl && !diasLmeEl.disabled" in falta_src
    assert "clearResultBox(outPcdt);" in falta_src
    assert "humanizeFaltaSusText" in falta_src

    cesta_src = app_js[
        app_js.index("function wireCestaMedicamentos(") : app_js.index("function wireImportacaoPf(")
    ]
    assert 'role: "option"' in cesta_src
    assert "aria-activedescendant" in cesta_src
    assert '"pointerdown"' in cesta_src
    assert '"focusout"' in cesta_src
    assert 'assertZeroPii({ consulta }, "cesta")' in cesta_src
    assert 'aria-invalid", "true"' in cesta_src

    script = r"""
import { readFileSync } from "node:fs";
import { classificarReceitaMedicamento } from "./web/js/medicamentos.js";
import { buildToolShareHash } from "./web/js/report.js";
import { bindPresetButtons, registerReactiveTool } from "./web/js/shell.js";
import { avaliarAcessoRenameEFaltaSus } from "./web/js/sus.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const ROOT_URL = { toString: () => "https://saude-br.pages.dev/" };

const factory = new Function(
  "classificarReceitaMedicamento",
  "buildToolShareHash",
  "ROOT_URL",
  `${input.normFnSrc}\n${input.cmedFmtSrc}\n${input.staticHashSrc}\n` +
    "return { formatCmedAuditDisplay, buildLocalPfpbFallbackMatches, buildStaticHandoffHash };",
);
const h = factory(classificarReceitaMedicamento, buildToolShareHash, ROOT_URL);

// 1. CEAF -> CBAF: campos CEAF ocultos ignorados (nao_informado/false/0) roteiam para cbaf
const cbafAfterCeaf = avaliarAcessoRenameEFaltaSus(
  {
    componente_suspeito: "cbaf_basico",
    grupo_ceaf: "nao_informado",
    possui_lme_preenchido: false,
    dias_desde_emissao_lme: 0,
    consta_na_rename: true,
    possui_registro_anvisa: true,
    possui_prescricao_dcb: true,
  },
  input.paramsBundle,
);
const ceafLeakDemo = avaliarAcessoRenameEFaltaSus(
  {
    componente_suspeito: "cbaf_basico",
    grupo_ceaf: "grupo_2",
    possui_lme_preenchido: true,
    dias_desde_emissao_lme: 10,
    consta_na_rename: true,
    possui_registro_anvisa: true,
    possui_prescricao_dcb: true,
  },
  input.paramsBundle,
);

// 2. Formatação pt-BR e frases claras de auditoria CMED
const cmedOver = h.formatCmedAuditDisplay({
  status: "acima_do_teto",
  aliquota_icms_usada: "18.0%",
  diferenca_brl: "R$ 8,04",
  percentual_acima: "47.69",
  resumo: "Preço cobrado (R$ 24,90) está R$ 8,04 (47.69%) ACIMA do teto PMC (R$ 16,86) para UF SP.",
});
const cmedUnder = h.formatCmedAuditDisplay({
  status: "dentro_do_teto",
  aliquota_icms_usada: "18%",
  diferenca_brl: "-R$ 5,00",
  percentual_acima: "0.00",
  resumo: "Preço cobrado (R$ 11,86) está DENTRO do teto PMC (R$ 16,86) para UF SP.",
});
const cmedExact = h.formatCmedAuditDisplay({
  status: "dentro_do_teto",
  aliquota_icms_usada: "18%",
  diferenca_brl: "R$ 0,00",
  percentual_acima: "0.00",
  resumo: "Preço cobrado (R$ 16,86) está DENTRO do teto PMC (R$ 16,86) para UF SP.",
});

// 3. Fallback local PFPB quando medsManifest não está publicado
const fallbackLos = h.buildLocalPfpbFallbackMatches("losartana", "SP", input.paramsBundle);

// 4. Handoff estático: enum não clínico vai em hash; dado clínico vai só #privacidade
const hashRec = h.buildStaticHandoffHash("validador-receitas", { tipo_receita: "lista_c3" });
const hashReq = h.buildStaticHandoffHash("requerimentos", { tipo_modelo: "falta_medicamento_sus" });
const hashCesta = h.buildStaticHandoffHash("cesta-medicamentos", {
  consulta: "losartana potassica 50mg",
  uf: "SP",
});
const hashConitec = h.buildStaticHandoffHash("conitec-pcdts", { consulta: "adalimumabe" });
const hashPfpbClin = h.buildStaticHandoffHash("farmacia-popular", { indicacao: "hipertensao" });

// 5. Batching de presets: N campos alterados não disparam execuções intermediárias
const attrs = new Map();
const formListeners = new Map();
const makePresetCtrl = (id) => ({
  id,
  tagName: "INPUT",
  type: "text",
  value: "",
  dispatchEvent(ev) {
    form.dispatchEvent({ ...ev, target: this });
  },
});
const ctrls = new Map([
  ["p-a", makePresetCtrl("p-a")],
  ["p-b", makePresetCtrl("p-b")],
  ["p-c", makePresetCtrl("p-c")],
]);
const form = {
  getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
  setAttribute: (k, v) => attrs.set(k, String(v)),
  removeAttribute: (k) => attrs.delete(k),
  closest: () => null,
  contains: () => true,
  querySelectorAll: () => [],
  ownerDocument: { getElementById: (id) => ctrls.get(id) || null },
  addEventListener: (t, fn) => {
    if (!formListeners.has(t)) formListeners.set(t, []);
    formListeners.get(t).push(fn);
  },
  removeEventListener: () => {},
  dispatchEvent: (ev) => {
    for (const fn of [...(formListeners.get(ev.type) || [])]) fn(ev);
  },
};
const presetJson = JSON.stringify({ "p-a": "1", "p-b": "2", "p-c": "3" });
const btn = {
  getAttribute: (k) => (k === "data-preset" ? presetJson : null),
  setAttribute: () => {},
  classList: { add() {}, remove() {} },
  closest: (s) => (s === "[data-preset]" ? btn : null),
  textContent: "Exemplo",
};
let runs = 0;
const reactive = registerReactiveTool({
  slug: "batch-test",
  mode: "instant",
  formEl: form,
  onRun: () => { runs += 1; },
});
const presets = bindPresetButtons(form, {
  onApply: () => reactive.runNow("preset", { force: false }),
});
form.dispatchEvent({ type: "click", target: btn });
presets.destroy();
reactive.destroy();

console.log(
  JSON.stringify({
    cbafComp: cbafAfterCeaf.componente_rename,
    leakComp: ceafLeakDemo.componente_rename,
    cmedOver,
    cmedUnder,
    cmedExact,
    fallbackCount: fallbackLos.length,
    fallbackFirst: fallbackLos[0]?.principio_ativo || null,
    fallbackHasCr: Boolean(fallbackLos[0]?.classificacao_receita),
    hashRec,
    hashReq,
    hashCesta,
    hashConitec,
    hashPfpbClin,
    presetRuns: runs,
  }),
);
"""
    js = _run_node(
        script,
        {
            "normFnSrc": norm_fn_src,
            "cmedFmtSrc": cmed_fmt_src,
            "staticHashSrc": static_hash_src,
            "paramsBundle": params_bundle,
        },
    )
    assert js["cbafComp"] == "cbaf"
    assert js["leakComp"] == "ceaf_2"

    assert js["cmedOver"]["icmsLabel"] == "18,0%"
    assert "47,69%" in js["cmedOver"]["resumoText"]
    assert js["cmedOver"]["diffText"] == "Diferença: R$ 8,04 (47,69% sobre o teto)"
    assert js["cmedUnder"]["diffText"] == "Abaixo do teto em R$ 5,00"
    assert "-R$" not in js["cmedUnder"]["diffText"]
    assert "0.00%" not in js["cmedUnder"]["diffText"]
    assert js["cmedExact"]["diffText"] == "No limite exato do teto (R$ 0,00)"

    assert js["fallbackCount"] == 1
    assert "Losartana" in js["fallbackFirst"]
    assert js["fallbackHasCr"] is True

    assert js["hashRec"].startswith("#validador-receitas&s=")
    assert js["hashReq"].startswith("#requerimentos&s=")
    assert js["hashCesta"] == "#privacidade"
    assert js["hashConitec"] == "#privacidade"
    assert js["hashPfpbClin"] == "#privacidade"
    assert "losartana" not in js["hashCesta"].lower()
    assert "adalimumabe" not in js["hashConitec"].lower()
    assert "hipertensao" not in js["hashPfpbClin"].lower()

    assert js["presetRuns"] == 1

    # Round-3: ICMS pt-BR na cesta, reset ARIA simétrico, acStatusTransient e titles
    assert "formatPctPtBr(res.icms_uf_pct)" in cesta_src
    assert "acStatusTransient" in cesta_src
    assert 'title: "Gratuito na Farmácia Popular"' in cesta_src
    assert "RENAME_COMPONENT_TITLES" in cesta_src
    assert cesta_src.count('removeAttribute?.("aria-activedescendant")') >= 5

    # Round-3: rejeição cmed-teto=0 na auditoria CMED (helper real em app-helpers.js)
    audit_src = app_js[app_js.index("const runCmedAudit =") : app_js.index("const selectMedItem =")]
    assert "validateCmedAuditAmounts(precoParsed, tetoRaw);" in audit_src

    # Round-3: normalização de unidades (50mg vs 50 mg), dedup por paNorm|apr,
    # getCopyPrivacyNote("cesta-medicamentos", summary vs link/qr) e cmed-teto=0
    privacy_note_src = app_js[
        app_js.index("getCopyPrivacyNote:") : app_js.index("setupHubFiltering();")
    ]
    privacy_fn_body = (
        privacy_note_src[privacy_note_src.index("(") : privacy_note_src.index("\n  });")]
        .strip()
        .rstrip(",")
    )
    r3_script = r"""
import { readFileSync } from "node:fs";
import { validateCmedAuditAmounts } from "./web/js/app-helpers.js";
import { classificarReceitaMedicamento } from "./web/js/medicamentos.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const fbFactory = new Function(
  "classificarReceitaMedicamento",
  `${input.normFnSrc}\n${input.cmedFmtSrc}\nreturn { buildLocalPfpbFallbackMatches };`,
);
const { buildLocalPfpbFallbackMatches } = fbFactory(classificarReceitaMedicamento);

const los50Tight = buildLocalPfpbFallbackMatches("losartana 50mg", "SP", input.paramsBundle);
const los50Space = buildLocalPfpbFallbackMatches("losartana 50 mg", "SP", input.paramsBundle);
const metAll = buildLocalPfpbFallbackMatches("cloridrato de metformina", "SP", input.paramsBundle);

const getCopyPrivacyNote = new Function(`return (${input.privacyFnBody});`)();
const cestaPanel = {
  querySelectorAll: (sel) =>
    sel === '[data-no-persist="true"]'
      ? [{ disabled: false, closest: () => null }]
      : [],
};
const noteSummary = getCopyPrivacyNote(cestaPanel, "summary");
const noteLink = getCopyPrivacyNote(cestaPanel, "link");
const noteQr = getCopyPrivacyNote(cestaPanel, "qr");

// Invoca o helper real para validar rejeição de teto = 0
let tetoZeroRejected = false;
try {
  validateCmedAuditAmounts("19.90", "0");
} catch (err) {
  tetoZeroRejected = String(err?.message || "").includes("Teto CMED deve ser maior que R$ 0,00.");
}

console.log(
  JSON.stringify({
    los50TightCount: los50Tight.length,
    los50SpaceCount: los50Space.length,
    los50TightLabel: los50Tight[0]?.principio_ativo || null,
    metLabels: metAll.map((m) => m.principio_ativo),
    noteSummary,
    noteLink,
    noteQr,
    tetoZeroRejected,
  }),
);
"""
    r3 = _run_node(
        r3_script,
        {
            "normFnSrc": norm_fn_src,
            "cmedFmtSrc": cmed_fmt_src,
            "paramsBundle": params_bundle,
            "privacyFnBody": privacy_fn_body,
        },
    )
    assert r3["los50TightCount"] == 1
    assert r3["los50SpaceCount"] == 1
    assert r3["los50TightLabel"] == "Losartana potássica 50 mg"
    assert len(r3["metLabels"]) == 3
    assert len(set(r3["metLabels"])) == 3
    assert "resumo copiado pode conter termos ou protocolos" in r3["noteSummary"]
    assert r3["noteLink"] == "Opções clínicas e termos de busca não vão no link compartilhado."
    assert r3["noteQr"] == r3["noteLink"]
    assert r3["tetoZeroRejected"] is True


def test_wbs94_ans_grids_adi_legacy_hash_and_privacy() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))

    legacy_start = app_js.index("const LEGACY_HASH_MAP =")
    legacy_end = app_js.index("const applyRouteFromHash =")
    legacy_src = app_js[legacy_start:legacy_end]

    static_hash_src = app_js[
        app_js.index("function buildStaticHandoffHash(") : app_js.index(
            "function navigateWithHandoff("
        )
    ]

    # Verifica que LEGACY_HASH_MAP é executado antes de MODULE_IDS e remove flags no-persist
    route_src = app_js[
        app_js.index("const applyRouteFromHash =") : app_js.index("wireMedicamentos();")
    ]
    helpers_js = (ROOT / "web" / "js" / "app-helpers.js").read_text(encoding="utf-8")
    assert "resolveLegacyHashTarget(shared.slug, shared.payload?.fields)" in route_src
    assert "scrubLegacyRedirectFields(" in route_src
    assert '"ans-inad-internado"' in helpers_js
    assert '"ans-descred-internado"' in helpers_js
    assert (
        'if (shared.slug === "prazos-rol-ans" && Object.hasOwn(fields, "ans-demanda"))' in route_src
    )

    script = r"""
import { readFileSync } from "node:fs";
import {
  auditarFaixasEtariasAns,
  auditarReajustePlanoSaude,
  avaliarManutencaoRescisaoAns,
  avaliarPrazosECoberturaAns,
  avaliarReembolsoEDescredenciamentoAns,
  avaliarRnEUrgenciaCarenciaAns,
} from "./web/js/ans.js";
import {
  buildToolShareHash,
  collectPanelFieldValues,
  parseIncomingShareHash,
} from "./web/js/report.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const { LEGACY_HASH_MAP, resolveLegacyHashTarget } = new Function(
  `${input.legacySrc}\nreturn { LEGACY_HASH_MAP, resolveLegacyHashTarget };`,
)();
const { buildStaticHandoffHash } = new Function(
  "buildToolShareHash",
  "ROOT_URL",
  `${input.staticHashSrc}\nreturn { buildStaticHandoffHash };`,
)(buildToolShareHash, new URL("https://vstiago.github.io/saude-br/"));

const legacyRoutes = {
  manInad: resolveLegacyHashTarget("manutencao-rescisao-ans", { "ans-inad-dias": "45" }),
  manCanc: resolveLegacyHashTarget("manutencao-rescisao-ans", { "ans-canc-canal": "digital" }),
  manDef: resolveLegacyHashTarget("manutencao-rescisao-ans", { "ans-man-meses": "36" }),
  manEmpty: resolveLegacyHashTarget("manutencao-rescisao-ans", {}),
  depUrg: resolveLegacyHashTarget("dependentes-urgencia-ans", { "ans-urg-horas": "12" }),
  depRn: resolveLegacyHashTarget("dependentes-urgencia-ans", { "ans-dep-dias": "10" }),
  depEmpty: resolveLegacyHashTarget("dependentes-urgencia-ans", {}),
  reembCop: resolveLegacyHashTarget("reembolso-rede-ans", { "ans-copart-proc": "300" }),
  reembDes: resolveLegacyHashTarget("reembolso-rede-ans", { "ans-descred-aviso": "10" }),
  reembDef: resolveLegacyHashTarget("reembolso-rede-ans", { "ans-reemb-dias": "15" }),
  reembEmpty: resolveLegacyHashTarget("reembolso-rede-ans", {}),
  unknown: resolveLegacyHashTarget("plano-saude", {}),
};

// 10-band RN 563 and 7-band CONSU 6 via semicolons / grid
const rn10 = auditarFaixasEtariasAns(
  {
    regime: "rn563_10_faixas",
    valores_faixas: [
      "200.00", "240.00", "280.00", "330.00", "390.00",
      "460.00", "540.00", "680.00", "920.00", "1320.00",
    ],
    faixa_atual_indice: 10,
    idade_beneficiario: 59,
    reajuste_por_idade_aplicado: true,
  },
  input.paramsBundle,
);
const consu7 = auditarFaixasEtariasAns(
  {
    regime: "consu6_7_faixas",
    valores_faixas: ["250.00", "320.00", "410.00", "530.00", "690.00", "920.00", "1280.00"],
    faixa_atual_indice: 7,
    idade_beneficiario: 64,
    anos_no_plano_pre2004: 12,
    reajuste_por_idade_aplicado: true,
  },
  input.paramsBundle,
);
const reajOver = auditarReajustePlanoSaude(
  {
    tipo_plano: "individual_familiar",
    periodo_referencia: "2026-2027",
    percentual_aplicado: "8.50",
  },
  input.paramsBundle,
);
const prazos5 = avaliarPrazosECoberturaAns(
  {
    categoria_atendimento: "terapias_multidisciplinares",
    tipo_demanda: "negativa_fora_do_rol",
    dias_uteis_espera: 15,
    dias_uteis_sem_resposta_operadora: 6,
    prescricao_profissional_habilitado: true,
    sem_negativa_expressa_ou_par_ans: true,
    sem_alternativa_adequada_no_rol: true,
    evidencia_cientifica_alto_nivel: true,
    registro_anvisa: true,
  },
  input.paramsBundle,
);

// Split routes smoke
const manRes = avaliarManutencaoRescisaoAns(
  {
    modo: "demitido_aposentado",
    tipo_desligamento: "aposentadoria",
    meses_contribuicao_titular: 120,
  },
  input.paramsBundle,
);
const inadRes = avaliarManutencaoRescisaoAns(
  {
    modo: "inadimplencia_rescisao",
    dias_inadimplencia_ultimos_12m: 75,
    em_internacao_ou_tratamento_doenca_grave: true,
  },
  input.paramsBundle,
);
const cancRes = avaliarManutencaoRescisaoAns(
  {
    modo: "cancelamento_pedido",
    canal_solicitacao: "telefone",
    operadora_condicionou_a_quitacao: true,
  },
  input.paramsBundle,
);
const depRes = avaliarRnEUrgenciaCarenciaAns(
  { modo: "inclusao_recem_nascido", dias_desde_evento: 10 },
  input.paramsBundle,
);
const urgRes = avaliarRnEUrgenciaCarenciaAns(
  {
    modo: "urgencia_em_carencia_cpt",
    horas_desde_contratacao: 12,
    dias_desde_contratacao: 0,
  },
  input.paramsBundle,
);
const reembRes = avaliarReembolsoEDescredenciamentoAns(
  {
    modo: "reembolso",
    motivo_reembolso: "indisponibilidade_rede_rn566",
    valor_pago_brl: "450.00",
    dias_corridos_desde_protocolo: 40,
  },
  input.paramsBundle,
);
const copartRes = avaliarReembolsoEDescredenciamentoAns(
  {
    modo: "coparticipacao_franquia",
    valor_procedimento_brl: "300.00",
    valor_coparticipacao_cobrado_brl: "90.00",
    internacao_cobranca_percentual: true,
  },
  input.paramsBundle,
);
const descredRes = avaliarReembolsoEDescredenciamentoAns(
  {
    modo: "descredenciamento_hospitalar",
    dias_aviso_previo_operadora: 10,
    dias_desde_descredenciamento: 20,
  },
  input.paramsBundle,
);

// Scoping e privacidade em inadimplencia-rescisao-ans e descredenciamento-hospitalar-ans
const makeCtrl = (id, opts = {}) => ({
  id,
  tagName: opts.tagName || "INPUT",
  type: opts.type ?? "checkbox",
  value: opts.value || "",
  checked: Boolean(opts.checked),
  disabled: false,
  hidden: false,
  style: {},
  parentElement: null,
  getAttribute: (k) => (k === "data-no-persist" && opts.noPersist ? "true" : null),
  closest: () => null,
});
const makeScopedPanel = (formId, ctrls) => {
  const form = {
    id: formId,
    hidden: false,
    style: {},
    parentElement: null,
    isConnected: true,
    getAttribute: () => null,
    closest: () => null,
    querySelectorAll: () => ctrls,
  };
  for (const c of ctrls) c.parentElement = form;
  return {
    contains: (el) => el === form || ctrls.includes(el),
    querySelectorAll: (sel) => (sel === "form" ? [form] : []),
  };
};
const inadCtrls = [
  makeCtrl("ans-inad-contrato", { tagName: "SELECT", type: "", value: "individual_familiar" }),
  makeCtrl("ans-inad-dias", { type: "number", value: "75" }),
  makeCtrl("ans-inad-internado", { type: "checkbox", checked: true, noPersist: true }),
];
const inadFields = collectPanelFieldValues(makeScopedPanel("form-ans-inadimplencia", inadCtrls));

const descredCtrls = [
  makeCtrl("ans-descred-aviso", { type: "number", value: "10" }),
  makeCtrl("ans-descred-internado", { type: "checkbox", checked: true, noPersist: true }),
];
const descredFields = collectPanelFieldValues(makeScopedPanel("form-ans-descred", descredCtrls));

const portHash = buildStaticHandoffHash("carencias-portabilidade-ans", {
  modo: "portabilidade",
  descredenciamento_hospital_rn585: true,
});
const portParsed = parseIncomingShareHash(portHash);

console.log(
  JSON.stringify({
    legacyKeys: Object.keys(LEGACY_HASH_MAP),
    legacyRoutes,
    rn10Ratio: rn10.razao_ultima_primeira,
    rn10Violations: rn10.violacoes_detectadas.length,
    consu7Status: consu7.status,
    reajExcess: reajOver.excesso_sobre_teto_pp,
    prazos5Count: prazos5.criterios_adi7265_atendidos,
    splitStatuses: {
      man: manRes.permanencia_vitalicia,
      inad: inadRes.status,
      canc: cancRes.status,
      dep: depRes.dias_restantes_ou_excedidos,
      urg: urgRes.status,
      reemb: reembRes.prazo_reembolso_excedido,
      copart: copartRes.status,
      descred: descredRes.portabilidade_especial_rn585_disponivel,
    },
    inadFields,
    descredFields,
    portParsed,
  }),
);
"""
    js = _run_node(
        script,
        {
            "legacySrc": legacy_src,
            "staticHashSrc": static_hash_src,
            "paramsBundle": params_bundle,
        },
    )
    assert set(js["legacyKeys"]) == {
        "manutencao-rescisao-ans",
        "dependentes-urgencia-ans",
        "reembolso-rede-ans",
        "direitos-paciente",
        "prontuario-lme",
        "gestante-raps",
    }
    assert js["legacyRoutes"] == {
        "manInad": "inadimplencia-rescisao-ans",
        "manCanc": "cancelamento-plano-ans",
        "manDef": "manutencao-demitido-aposentado-ans",
        "manEmpty": "manutencao-demitido-aposentado-ans",
        "depUrg": "urgencia-carencia-ans",
        "depRn": "inclusao-dependente-ans",
        "depEmpty": "inclusao-dependente-ans",
        "reembCop": "coparticipacao-ans",
        "reembDes": "descredenciamento-hospitalar-ans",
        "reembDef": "reembolso-ans",
        "reembEmpty": "reembolso-ans",
        "unknown": None,
    }
    assert js["rn10Ratio"] == "6.60"
    assert js["rn10Violations"] >= 1
    assert js["consu7Status"] == "atencao_ou_indicio_abusividade"
    assert js["reajExcess"] == "3.39"
    assert js["prazos5Count"] == 5
    assert js["splitStatuses"] == {
        "man": True,
        "inad": "atencao_ou_indicio_abusividade",
        "canc": "atencao_ou_indicio_abusividade",
        "dep": 20,
        "urg": "pendente_prazo",
        "reemb": True,
        "copart": "atencao_ou_indicio_abusividade",
        "descred": True,
    }
    assert "ans-inad-internado" not in js["inadFields"]
    assert js["inadFields"] == {"ans-inad-contrato": "individual_familiar", "ans-inad-dias": "75"}
    assert "ans-descred-internado" not in js["descredFields"]
    assert js["descredFields"] == {"ans-descred-aviso": "10"}
    assert js["portParsed"]["slug"] == "carencias-portabilidade-ans"
    assert js["portParsed"]["payload"]["fields"] == {
        "ans-modo": "portabilidade",
        "ans-descred": True,
    }


def test_wbs94_ans_round2_regressions() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    # Confirma <textarea> + botão Aplicar lista + supressão jump + dark-mode var(--accent)
    assert '<textarea id="ans-faixas-valores"' in html_src
    assert 'id="btn-ans-faixas-apply"' in html_src
    assert 'data-show-when="ans-plano-mode=reajuste"' in html_src
    assert 'max="833"' in html_src
    assert "Livre escolha (tabela US)" in html_src
    assert "(em R$)" in html_src
    assert "#b4233d" not in styles_css.split(".ans-band-bar-row.is-over-limit")[1].split("}")[0]
    assert "var(--civic-amber-soft)" in styles_css
    assert "absentManifests" in app_js
    assert "rolLookupReactive?.cancel?.()" in app_js
    assert "navState.suppressJumpUpdate = true" in app_js
    assert "Object.create(null)" in app_js
    assert 'role: "note"' in app_js
    assert "descredenciamento_hospital_rn585: false" in app_js
    assert "perda_vinculo_ou_extincao: false" in app_js
    assert '" · acima do limite"' in app_js
    assert '" · queda"' in app_js

    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]
    citizen_src = app_js[
        app_js.index("const FIELD_DISPLAY_NAMES =") : app_js.index("function formatUserError(")
    ]
    trigger_src = app_js[
        app_js.index("const applyTriggerControl =") : app_js.index("const applyRouteFromHash =")
    ]
    static_hash_src = app_js[
        app_js.index("function buildStaticHandoffHash(") : app_js.index(
            "function navigateWithHandoff("
        )
    ]
    paste_src = app_js[
        app_js.index("const syncBandsFromPaste =") : app_js.index("for (const inp of bandInputs)")
    ]
    update_lbl_src = app_js[
        app_js.index("const updateBandLabels =") : app_js.index("const syncPasteFromBands =")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import { formatBrlFromCents, formatIsoToBrDate, toCents } from "./web/js/core.js";
import { extractResultLines } from "./web/vendor/ecobr/report-core.js";
import { buildToolShareHash, parseIncomingShareHash } from "./web/js/report.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const { formatPctPtBr, formatDecimalPtBr, formatCitizenText } = new Function(
  "formatIsoToBrDate",
  `${input.fmtPctSrc}\n${input.citizenSrc}\n` +
    "return { formatPctPtBr, formatDecimalPtBr, formatCitizenText };",
)(formatIsoToBrDate);

const { applyTriggerControl } = new Function(
  `${input.triggerSrc}\nreturn { applyTriggerControl };`,
)();
const { buildStaticHandoffHash } = new Function(
  "buildToolShareHash",
  "ROOT_URL",
  `${input.staticHashSrc}\nreturn { buildStaticHandoffHash };`,
)(buildToolShareHash, new URL("https://vstiago.github.io/saude-br/"));

// 1. formatPctPtBr unit-safe
const proseSample =
  "Lei nº 10.741/2003, Lei nº 9.656/1998 e STJ Tema 1.016: " +
  "teto R$ 1.320,00, taxa 18.0%, cobrado 30.00%, razão 6.60\u00d7, " +
  "excesso 3.39 p.p. (3.39 ponto(s)).";
const proseOut = formatPctPtBr(proseSample);

// 2. formatCitizenText sem snake_case nem função interna
const rawWarn =
  "Informe 'valor_unidade_servico_brl', 'multiplo_reembolso', 'quantidade_us', " +
  "'valor_pago_brl', 'valor_procedimento_brl', 'valor_coparticipacao_cobrado_brl', " +
  "'faixa_atual_indice', 'idade_filho_adotivo_anos', 'idade_beneficiario', " +
  "'dias_desde_evento', 'horas_desde_contratacao', 'dias_desde_contratacao', " +
  "'dias_corridos_desde_protocolo', 'dias_aviso_previo_operadora' e " +
  "'dias_desde_descredenciamento' " +
  "(consulte avaliar_carencias_e_portabilidade_ans).";
const cleanWarn = formatPctPtBr(formatCitizenText(rawWarn));

// 3. syncBandsFromPaste preservando slot vazio intermediário
const bandInputs = Array.from({ length: 10 }, () => ({ value: "orig" }));
const faixasPasteEl = { value: "200,00; ; 280,00; " };
const syncFn = new Function(
  "bandInputs",
  "faixasPasteEl",
  "getActiveBandCount",
  `let syncingBands = false;\n${input.pasteSrc}\nreturn syncBandsFromPaste;`,
)(bandInputs, faixasPasteEl, () => 10);
const appliedSlot = syncFn();
const slotValues = bandInputs.slice(0, 4).map((b) => b.value);
faixasPasteEl.value = "200,00;;280,00";
const appliedAdj = syncFn();
const adjSlotValues = bandInputs.slice(0, 4).map((b) => b.value);
faixasPasteEl.value = "   ";
const appliedBlank = syncFn();

// 4. Clamping de #ans-faixas-indice ao mudar rn563 -> consu6
const faixasIdxEl = { value: "10", max: "10" };
const faixasRegimeSel = { value: "consu6_7_faixas" };
const origGetEl = globalThis.document?.getElementById;
globalThis.document = {
  getElementById: (id) => {
    if (id === "ans-faixas-indice") return faixasIdxEl;
    if (id === "ans-faixas-regime") return faixasRegimeSel;
    if (id === "ans-sel-test") return badSel;
    return null;
  },
};
const clampFn = new Function(
  "faixasRegimeSel",
  "faixasIdxEl",
  "ANS_BAND_LABELS",
  `${input.updateLblSrc}\nreturn updateBandLabels;`,
)(faixasRegimeSel, faixasIdxEl, {
  rn563_10_faixas: Array(10).fill("x"),
  consu6_7_faixas: Array(7).fill("y"),
});
clampFn();

// 5. applyTriggerControl rejeita opção inválida em <select>
let dispatched = 0;
const badSel = {
  tagName: "SELECT",
  type: "select-one",
  value: "reajuste",
  options: [{ value: "reajuste" }, { value: "faixas" }],
  dispatchEvent: () => {
    dispatched += 1;
  },
};
const testPanel = { contains: (node) => node === badSel };
const invalidAccepted = applyTriggerControl(testPanel, "ans-sel-test", "invalido");
const outsideAccepted = applyTriggerControl({ contains: () => false }, "ans-sel-test", "faixas");
if (origGetEl) globalThis.document.getElementById = origGetEl;

// 6. Exclusão mútua ans-descred / ans-perda no handoff estático
const descredHash = buildStaticHandoffHash("carencias-portabilidade-ans", {
  modo: "portabilidade",
  descredenciamento_hospital_rn585: true,
  perda_vinculo_ou_extincao: false,
});
const perdaHash = buildStaticHandoffHash("carencias-portabilidade-ans", {
  modo: "portabilidade",
  perda_vinculo_ou_extincao: true,
  descredenciamento_hospital_rn585: false,
});

// 7. Comparações exatas em BigInt (6000,01/1000,00 e 299,99/300,00)
const overRatioExact = toCents("6000.01") * 100n > toCents("1000.00") * toCents("6.0");
const copartGteExact = toCents("299.99") >= toCents("300.00");
const brlExact = formatBrlFromCents(toCents("1320.00"));

// 8. Extração de Copiar resumo para .kpi-box e .ans-alert-banner.alert-box
const makeSummaryNode = ({ tagName = "DIV", cls = [], text = "", label = "", val = "" }) => {
  const node = {
    tagName,
    textContent: text,
    classList: { contains: (c) => cls.includes(c) },
    getAttribute: (k) =>
      k === "data-share-highlight" && cls.includes("alert-box") ? "true" : null,
    closest: () => null,
    querySelector: (sel) => {
      if (label && sel.includes("[data-share-label]")) return { textContent: label };
      if (val && sel.includes("[data-share-value]")) return { textContent: val };
      return null;
    },
    querySelectorAll: () => [],
  };
  return node;
};
const mockNodes = [
  makeSummaryNode({
    cls: ["ans-alert-banner", "alert-box"],
    text: "VEDAÇÃO JUDICIAL (STJ Tema 1.082): proibido rescindir durante internação.",
  }),
  makeSummaryNode({
    cls: ["ans-kpi-card", "kpi-box"],
    label: "Teto ANS",
    val: "5,11%",
  }),
];
const summaryLines = extractResultLines({
  querySelectorAll: () => mockNodes,
});

console.log(
  JSON.stringify({
    proseOut,
    pureDec: formatDecimalPtBr("6.60"),
    cleanWarn,
    appliedSlot,
    slotValues,
    appliedAdj,
    adjSlotValues,
    appliedBlank,
    clampedIdx: faixasIdxEl.value,
    clampedMax: faixasIdxEl.max,
    invalidAccepted,
    outsideAccepted,
    badSelValue: badSel.value,
    dispatched,
    descredFields: parseIncomingShareHash(descredHash)?.payload?.fields || null,
    perdaFields: parseIncomingShareHash(perdaHash)?.payload?.fields || null,
    overRatioExact,
    copartGteExact,
    brlExact,
    summaryLines,
  }),
);
"""
    js = _run_node(
        script,
        {
            "fmtPctSrc": fmt_pct_src,
            "citizenSrc": citizen_src,
            "triggerSrc": trigger_src,
            "staticHashSrc": static_hash_src,
            "pasteSrc": paste_src,
            "updateLblSrc": update_lbl_src,
        },
    )
    assert "Lei nº 10.741/2003" in js["proseOut"]
    assert "Lei nº 9.656/1998" in js["proseOut"]
    assert "STJ Tema 1.016" in js["proseOut"]
    assert "R$ 1.320,00" in js["proseOut"]
    assert "18,0%" in js["proseOut"]
    assert "30,00%" in js["proseOut"]
    assert "6,60\u00d7" in js["proseOut"]
    assert "3,39 p.p." in js["proseOut"]
    assert "3,39 ponto(s)" in js["proseOut"]
    assert js["pureDec"] == "6,60"

    for raw_key in (
        "valor_unidade_servico_brl",
        "multiplo_reembolso",
        "quantidade_us",
        "valor_pago_brl",
        "valor_procedimento_brl",
        "valor_coparticipacao_cobrado_brl",
        "faixa_atual_indice",
        "idade_filho_adotivo_anos",
        "idade_beneficiario",
        "dias_desde_evento",
        "horas_desde_contratacao",
        "dias_desde_contratacao",
        "dias_corridos_desde_protocolo",
        "dias_aviso_previo_operadora",
        "dias_desde_descredenciamento",
        "avaliar_carencias_e_portabilidade_ans",
    ):
        assert raw_key not in js["cleanWarn"], raw_key
    assert "use o botão abaixo para conferir portabilidade especial" in js["cleanWarn"]
    assert "'" not in js["cleanWarn"]

    assert js["appliedSlot"] is True
    assert js["slotValues"] == ["200,00", "", "280,00", ""]
    assert js["appliedAdj"] is True
    assert js["adjSlotValues"] == ["200,00", "", "280,00", ""]
    assert js["appliedBlank"] is False

    assert js["clampedIdx"] == ""
    assert js["clampedMax"] == "7"
    assert js["invalidAccepted"] is False
    assert js["outsideAccepted"] is False
    assert js["badSelValue"] == "reajuste"
    assert js["dispatched"] == 0

    assert js["descredFields"] == {
        "ans-modo": "portabilidade",
        "ans-descred": True,
        "ans-perda": False,
    }
    assert js["perdaFields"] == {
        "ans-modo": "portabilidade",
        "ans-perda": True,
        "ans-descred": False,
    }
    assert js["overRatioExact"] is True
    assert js["copartGteExact"] is False
    assert js["brlExact"] == "R$ 1.320,00"
    assert js["summaryLines"] == [
        "VEDAÇÃO JUDICIAL (STJ Tema 1.082): proibido rescindir durante internação.",
        "Teto ANS: 5,11%",
    ]


def test_wbs95_paciente_split_requerimentos_filas_and_legacy_hash() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (ROOT / "web" / "js" / "shell.js").read_text(encoding="utf-8")
    sw_js = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")

    # Invariantes globais WBS 9.5
    assert 'type="date"' not in html_src.lower()
    assert 'CACHE_NAME = "saude-br-v0.10.0-2"' in sw_js
    for fname, src in (("app.js", app_js), ("shell.js", shell_js)):
        assert "localStorage" not in src, fname
        assert "sessionStorage" not in src, fname

    # Zero vazamento clínico em SESSION_FIELD_LINKS
    session_links = app_js.split("const SESSION_FIELD_LINKS =")[1].split("});")[0]
    for forbidden_key in (
        "pcdt_slug",
        "indicacao_clinica",
        "etapa_oncologia",
        "publico_raps",
        "modalidade_internacao",
        "lme-pcdt-slug",
        "pac-etapa",
        "raps-publico",
        "raps-modalidade",
    ):
        assert forbidden_key not in session_links, forbidden_key

    # Isolamento de conteúdo entre rotas separadas
    gest_block = html_src.split('id="panel-gestante-neonatal"')[1].split("</section>")[0]
    gest_low = gest_block.lower()
    for bad in ("cvv", "188", "internação involuntária", "internacao involuntaria"):
        assert bad not in gest_low, bad
    assert 'data-show-when="gest-etapa=pre_natal|vinculacao_maternidade"' in gest_block

    raps_block = html_src.split('id="panel-saude-mental-raps"')[1].split("</section>")[0]
    assert "CVV 188" in raps_block
    assert 'class="alert-box" role="note"' in raps_block
    assert 'data-show-when="raps-modalidade=involuntaria"' in raps_block
    assert 'data-open-cnes-cat="caps"' in raps_block
    assert "CAPS AD porta aberta" in raps_block
    assert "Internação involuntária 80h sem aviso ao MP" in raps_block

    pront_block = html_src.split('id="panel-acesso-prontuario"')[1].split("</section>")[0]
    assert 'data-show-when="pront-perfil!=terceiro_sem_procuracao"' in pront_block
    for bad in ("lme-", "ceaf", ".ics"):
        assert bad not in pront_block.lower(), bad

    lme_block = html_src.split('id="panel-calendario-lme"')[1].split("</section>")[0]
    for bad in ("pront-", "prontuário", "prontuario"):
        assert bad not in lme_block.lower(), bad
    assert 'data-show-when="lme-pcdt-slug!="' in lme_block
    assert 'href="./falta-sus/"' in lme_block
    assert 'href="./prontuario-lme/"' not in app_js
    assert 'href: "./calendario-lme/"' in app_js

    onco_block = html_src.split('id="panel-oncologia-prazos"')[1].split("</section>")[0]
    assert "direitos-br" in onco_block
    assert "data-handoff-filas-onco" in onco_block
    assert 'data-open-cnes-hab="cacon_unacon"' in onco_block

    acomp_block = html_src.split('id="panel-direito-acompanhante"')[1].split("</section>")[0]
    assert 'data-show-when="pac-perfil=mulher_lei_14737"' in acomp_block
    for bad in ("direitos-br", "inss", "fgts", "7.713"):
        assert bad not in acomp_block.lower(), bad

    filas_block = html_src.split('id="panel-filas-regulacao"')[1].split("</section>")[0]
    assert 'data-show-when="fila-canal!=nenhum"' in filas_block
    assert 'href="./oncologia-prazos/"' in filas_block
    assert "Consulta especializada 90d s/ pedido" in filas_block
    assert "LAI vencido há 5d" in filas_block
    assert "Oncologia 45d" in filas_block

    auto_rerun_block = app_js.split("const AUTO_RERUN_ON_PARAMS_READY =")[1].split("]);")[0]
    for slug in (
        "oncologia-prazos",
        "direito-acompanhante",
        "acesso-prontuario",
        "calendario-lme",
        "gestante-neonatal",
        "saude-mental-raps",
        "requerimentos",
        "filas-regulacao",
    ):
        assert f'"{slug}"' in auto_rerun_block, slug

    # Hooks literais de paridade preservados
    assert 'readOptionalNonNegIntInput("pac-dias"' in app_js
    assert '"pront-anos"' in app_js
    assert '"pront-dias"' in app_js
    assert '"raps-horas"' in app_js
    assert 'p.unidade === "dias_corridos" ? "dias corridos" : p.unidade' in app_js
    assert "solicitacao_tfd" in app_js

    # Testes comportamentais em Node: LEGACY_HASH_MAP, deep-link, enum labels e formatação
    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]
    citizen_src = app_js[
        app_js.index("const FIELD_DISPLAY_NAMES =") : app_js.index("function formatUserError(")
    ]
    enum_src = app_js[
        app_js.index("const ENUM_LABELS =") : app_js.index(
            "function appendConsolidatedResultFooter("
        )
    ]
    deep_src = app_js[
        app_js.index("const VALID_REQ_MODELOS =") : app_js.index("const LEGACY_HASH_MAP =")
    ]
    legacy_src = app_js[
        app_js.index("const LEGACY_HASH_MAP =") : app_js.index("const applyRouteFromHash =")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import { formatIsoToBrDate } from "./web/js/core.js";
import { buildToolShareHash, parseIncomingShareHash } from "./web/js/report.js";
import { avaliarGestanteERaps } from "./web/js/paciente.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const { formatPctPtBr, formatCitizenText, formatEnumLabel } = new Function(
  "formatIsoToBrDate",
  `${input.fmtPctSrc}\n${input.citizenSrc}\n${input.enumSrc}\n` +
    "return { formatPctPtBr, formatCitizenText, formatEnumLabel };",
)(formatIsoToBrDate);
const { parseRequerimentosDeepLink } = new Function(
  `${input.deepSrc}\nreturn { parseRequerimentosDeepLink };`,
)();
const { LEGACY_HASH_MAP, resolveLegacyHashTarget, applyTriggerControl } = new Function(
  `${input.legacySrc}\nreturn { LEGACY_HASH_MAP, resolveLegacyHashTarget, applyTriggerControl };`,
)();

const paramsBundle = JSON.parse(readFileSync("./web/data/params.json", "utf-8"));

// 1. ZERO CVV/188/internação involuntária no retorno de gestante_parto_neonatal
const gestRes = avaliarGestanteERaps(
  {
    modo: "gestante_parto_neonatal",
    etapa_gestacao: "triagem_neonatal",
    maternidade_vinculada_informada: true,
    houve_recusa_vaga_ou_acompanhante: false,
  },
  paramsBundle,
);
const gestBlob = JSON.stringify({
  resumo: gestRes.resumo,
  direitos: gestRes.direitos_garantidos,
  testes: gestRes.testes_neonatais_gratuitos,
  alertas: gestRes.alertas,
  passos: gestRes.passos_praticos,
}).toLowerCase();

// 2. Human labels de filas_regulacao
const laiLabels = {
  nao_aplicavel: formatEnumLabel("status_lai", "nao_aplicavel"),
  no_prazo: formatEnumLabel("status_lai", "no_prazo"),
  vencido: formatEnumLabel("status_lai", "vencido"),
};

// 3. Unit-safe formatPctPtBr + formatCitizenText
const lawText = formatPctPtBr(
  formatCitizenText(
    "Lei nº 13.896/2019, Lei nº 12.732/2012 e Lei nº 14.737/2023; R$ 1.250,00; " +
      "etapa_oncologia e modalidade 'nenhuma_ambulatorial' " +
      "(maternidade_vinculada_informada=False).",
  ),
);

// 4. Requerimentos deep-link
const reqLinks = {
  hashModelo: parseRequerimentosDeepLink("#requerimentos&modelo=solicitacao_tfd", ""),
  hashReqTipo: parseRequerimentosDeepLink("#requerimentos&req-tipo=copia_prontuario_lgpd", ""),
  hashShareIgnored: parseRequerimentosDeepLink("#requerimentos&s=abc", ""),
  hashInvalid: parseRequerimentosDeepLink("#requerimentos&modelo=invalido_xyz", ""),
  queryModelo: parseRequerimentosDeepLink("", "?modelo=falta_medicamento_sus"),
};

// 5. LEGACY_HASH_MAP para as 3 rotas legadas
const legacyRoutes = {
  gestBare: resolveLegacyHashTarget("gestante-raps"),
  gestRaps: resolveLegacyHashTarget("gestante-raps", { "raps-publico": "alcool_outras_drogas" }),
  prontBare: resolveLegacyHashTarget("prontuario-lme"),
  prontLme: resolveLegacyHashTarget("prontuario-lme", { "lme-data-emissao": "01/10/2026" }),
  dirBare: resolveLegacyHashTarget("direitos-paciente"),
  dirOnco: resolveLegacyHashTarget("direitos-paciente", { "pac-dias": "40" }),
  dirOncoData: resolveLegacyHashTarget("direitos-paciente", { "pac-data": "01/10/2026" }),
  dirOncoEtapa: resolveLegacyHashTarget("direitos-paciente", {
    "pac-etapa": "suspeita_diagnostico_30d",
  }),
  dirAcomp: resolveLegacyHashTarget("direitos-paciente", {
    "pac-perfil": "pessoa_idosa_60_mais",
  }),
  dirSedacao: resolveLegacyHashTarget("direitos-paciente", { "pac-sedacao": true }),
  hasAll:
    Object.hasOwn(LEGACY_HASH_MAP, "gestante-raps") &&
    Object.hasOwn(LEGACY_HASH_MAP, "prontuario-lme") &&
    Object.hasOwn(LEGACY_HASH_MAP, "direitos-paciente"),
};

// 6. Trigger <select> inválido é rejeitado e hash redirect vazio fica limpo (#slug)
const selCtrl = {
  tagName: "SELECT",
  type: "select-one",
  value: "pre_natal",
  options: [{ value: "pre_natal" }, { value: "parto_pos_parto" }],
  dispatchEvent() {},
};
const prevDoc = globalThis.document;
globalThis.document = { getElementById: (id) => (id === "gest-etapa" ? selCtrl : null) };
let invalidTriggerOk;
try {
  invalidTriggerOk = applyTriggerControl(
    { contains: (el) => el === selCtrl },
    "gest-etapa",
    "opcao_inexistente",
  );
} finally {
  globalThis.document = prevDoc;
}
const emptyShare = buildToolShareHash(
  "https://vstiago.github.io/saude-br/",
  "saude-mental-raps",
  {},
);
const parsedLmeShare = parseIncomingShareHash(
  buildToolShareHash("https://vstiago.github.io/saude-br/", "calendario-lme", {
    "lme-data-emissao": "01/10/2026",
  }),
);

console.log(
  JSON.stringify({
    gestBlob,
    laiLabels,
    lawText,
    reqLinks,
    legacyRoutes,
    invalidTriggerOk,
    selValueAfter: selCtrl.value,
    emptyShare,
    parsedLmeSlug: parsedLmeShare?.slug || null,
  }),
);
"""
    js = _run_node(
        script,
        {
            "fmtPctSrc": fmt_pct_src,
            "citizenSrc": citizen_src,
            "enumSrc": enum_src,
            "deepSrc": deep_src,
            "legacySrc": legacy_src,
        },
    )

    for bad in ("cvv", "188", "involunt"):
        assert bad not in js["gestBlob"], bad
    assert js["laiLabels"] == {
        "nao_aplicavel": "Não iniciado",
        "no_prazo": "No prazo",
        "vencido": "Vencido",
    }
    assert "Lei nº 13.896/2019" in js["lawText"]
    assert "Lei nº 12.732/2012" in js["lawText"]
    assert "Lei nº 14.737/2023" in js["lawText"]
    assert "R$ 1.250,00" in js["lawText"]
    for raw_tok in ("etapa_oncologia", "nenhuma_ambulatorial", "maternidade_vinculada_informada"):
        assert raw_tok not in js["lawText"], raw_tok
    assert js["reqLinks"] == {
        "hashModelo": "solicitacao_tfd",
        "hashReqTipo": "copia_prontuario_lgpd",
        "hashShareIgnored": "",
        "hashInvalid": "",
        "queryModelo": "falta_medicamento_sus",
    }
    assert js["legacyRoutes"] == {
        "gestBare": "gestante-neonatal",
        "gestRaps": "saude-mental-raps",
        "prontBare": "acesso-prontuario",
        "prontLme": "calendario-lme",
        "dirBare": "oncologia-prazos",
        "dirOnco": "oncologia-prazos",
        "dirOncoData": "oncologia-prazos",
        "dirOncoEtapa": "oncologia-prazos",
        "dirAcomp": "direito-acompanhante",
        "dirSedacao": "direito-acompanhante",
        "hasAll": True,
    }
    assert js["invalidTriggerOk"] is False
    assert js["selValueAfter"] == "pre_natal"
    assert js["parsedLmeSlug"] == "calendario-lme"
    assert js["emptyShare"].startswith("#saude-mental-raps&s=")
    # Redirect legado sem campos seguros gera "#<slug>" limpo (sem "&s=")
    assert "hasSafeRedirectFields" in app_js
    assert ": `#${resolvedSharedSlug}`" in app_js


def test_wbs95_round2_regressions() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    report_js = (ROOT / "web" / "js" / "report.js").read_text(encoding="utf-8")
    catalog_js = (ROOT / "web" / "js" / "catalog.js").read_text(encoding="utf-8")
    build_py = (ROOT / "scripts" / "build_web_pages.py").read_text(encoding="utf-8")

    # 1. [BLOCKING] Controles clínicos marcados com data-no-persist e scrubbed em redirect
    for cid in ("raps-horas", "raps-mp-comunicado", "pac-sedacao"):
        tag = re.search(rf'<input[^>]*id="{cid}"[^>]*>', html_src)
        assert tag is not None, cid
        assert 'data-no-persist="true"' in tag.group(0), cid
    helpers_js = (ROOT / "web" / "js" / "app-helpers.js").read_text(encoding="utf-8")
    for tok in (
        '"raps-horas"',
        '"raps-mp-comunicado"',
        '"pac-sedacao"',
    ):
        assert tok in helpers_js, tok
    assert "scrubLegacyRedirectFields(" in app_js
    assert "if (!ctrl || (targetPanel && !targetPanel.contains(ctrl))) return false;" in app_js

    # 2. [MAJOR] Deep-link estático de requerimentos, fila-data-prot, base legal e polimento
    assert 'hash: buildStaticHandoffHash("requerimentos", { tipo_modelo: reqDeepModelo })' in app_js
    assert 'dateDaysSyncBySlug.set("oncologia-prazos"' in app_js
    assert "oncoSync.syncFromDate()" in app_js
    assert "oncoSync.syncFromDays()" in app_js
    assert "obrigatória para calcular o prazo" in html_src
    assert "nem no arquivo <code>.ics</code>" in html_src
    assert (
        'data-share-highlight="true"'
        not in (
            html_src.split('id="panel-saude-mental-raps"')[1].split('<div class="split-grid">')[0]
        )
    )
    assert "Excedido (>${mpLimit}h)" in app_js
    assert 'resetHooks.set("requerimentos-card"' not in app_js
    assert 'catTarget.closest("section.panel")' in app_js
    assert "Lei nº 13.460/2017, art. 16" in html_src
    assert "Lei 13.460/2017, art. 16" in catalog_js
    assert "Lei 13.460/2017" in build_py
    assert (
        "Recomendação CFM nº 3/2014"
        in (html_src.split('id="panel-acesso-prontuario"')[1].split("</section>")[0])
    )
    assert "Recomendação CFM nº 3/2014" in build_py
    assert "Parecer CFM nº 3/2014" not in build_py
    assert "Parecer CFM nº 3/2014" not in html_src
    assert "Pre-existência" not in report_js

    # 3. Verificações comportamentais em Node
    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]
    citizen_src = app_js[
        app_js.index("const FIELD_DISPLAY_NAMES =") : app_js.index("function formatUserError(")
    ]
    script = r"""
import { readFileSync } from "node:fs";
import { formatIsoToBrDate } from "./web/js/core.js";
import { bindDateDaysSync } from "./web/js/shell.js";
import {
  buildPanelPlainTextSummary,
  collectActiveResultLines,
  collectPanelFieldValues,
} from "./web/js/report.js";
import { avaliarDireitosPaciente } from "./web/js/paciente.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const { formatCitizenText } = new Function(
  "formatIsoToBrDate",
  `${input.fmtPctSrc}\n${input.citizenSrc}\nreturn { formatCitizenText };`,
)(formatIsoToBrDate);

// 3a. collectPanelFieldValues exclui raps-publico, raps-modalidade, raps-horas, raps-mp-comunicado
const makeCtrl = (id, tagName, type, value, extra = {}) => ({
  id,
  tagName,
  type,
  value,
  checked: Boolean(extra.checked),
  disabled: false,
  hidden: false,
  style: {},
  parentElement: extra.parent || null,
  getAttribute: (k) => (k === "data-no-persist" && extra.noPersist ? "true" : null),
  closest: () => null,
});
const rapsForm = {
  hidden: false,
  isConnected: true,
  closest: () => null,
  querySelectorAll: () => rapsCtrls,
};
const rapsCtrls = [
  makeCtrl("raps-publico", "SELECT", "select-one", "adulto_geral", {
    noPersist: true,
    parent: rapsForm,
  }),
  makeCtrl("raps-modalidade", "SELECT", "select-one", "involuntaria", {
    noPersist: true,
    parent: rapsForm,
  }),
  makeCtrl("raps-horas", "INPUT", "number", "80", { noPersist: true, parent: rapsForm }),
  makeCtrl("raps-mp-comunicado", "INPUT", "checkbox", "on", {
    checked: true,
    noPersist: true,
    parent: rapsForm,
  }),
  makeCtrl("raps-exigiu-encam", "INPUT", "checkbox", "on", {
    checked: false,
    parent: rapsForm,
  }),
];
const rapsPanel = {
  id: "panel-saude-mental-raps",
  contains: (el) => el === rapsForm || rapsCtrls.includes(el),
  querySelectorAll: (sel) => (sel === "form" ? [rapsForm] : []),
};
const collectedRaps = collectPanelFieldValues(rapsPanel, { activeForm: rapsForm });

// 3b. bindDateDaysSync.syncFromDate sincroniza pac-dias com pac-data (evita contradição)
const pacDataEl = {
  value: "01/10/2026",
  setAttribute() {},
  getAttribute: () => "dd/mm/aaaa",
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const pacDiasEl = {
  value: "15",
  validity: { badInput: false },
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const oncoSync = bindDateDaysSync({
  dateInputEl: pacDataEl,
  daysInputEl: pacDiasEl,
  mode: "elapsed",
  getTodayIso: () => "2026-12-23",
});
oncoSync.syncFromDate();
const syncedDias = Number(pacDiasEl.value);
const paramsBundle = JSON.parse(readFileSync("./web/data/params.json", "utf-8"));
const oncoRes = avaliarDireitosPaciente(
  {
    modo: "oncologia_30_60",
    etapa_oncologia: "pos_laudo_tratamento_60d",
    dias_corridos_espera: syncedDias,
    data_solicitacao_ou_laudo: "2026-10-01",
    rede_atendimento: "sus",
  },
  paramsBundle,
);

// 3c. buildPanelPlainTextSummary preserva <pre.req-template-text> com quebras de linha
const draftMultiline = "Linha 1\n\nLinha 2\nLinha 3";
const reqPre = { textContent: draftMultiline };
const reqResultBox = {
  hidden: false,
  classList: { contains: (c) => c === "result-box" },
  parentElement: null,
  querySelector: (sel) => (sel === "pre.req-template-text" ? reqPre : null),
  querySelectorAll: () => [],
  textContent: "Título do Modelo\n" + draftMultiline,
};
const reqPanel = {
  id: "panel-requerimentos",
  contains: () => true,
  querySelectorAll: (sel) => (sel.includes(".result-box") ? [reqResultBox] : []),
  querySelector: () => null,
};
const reqSummary = buildPanelPlainTextSummary({
  panelEl: reqPanel,
  tool: { title: "Requerimentos" },
  competencia: "2026-10",
  legalNotice: "Aviso teste.",
});

// 3d. collectActiveResultLines inclui CVV 188 em saude-mental-raps
const rapsBox = {
  hidden: false,
  classList: { contains: (c) => c === "result-box" },
  parentElement: null,
  querySelector: () => null,
  querySelectorAll: () => [],
  textContent: "Porta aberta CAPS AD",
};
const rapsResPanel = {
  id: "panel-saude-mental-raps",
  contains: () => true,
  querySelectorAll: (sel) => (sel.includes(".result-box") ? [rapsBox] : []),
  querySelector: () => null,
};
const rapsLines = collectActiveResultLines(rapsResPanel);

// 3e. formatCitizenText traduz 'lai_esic' e 'ouvsus_136'
const filaErr = formatCitizenText("Use canal_pedido 'lai_esic' ou 'ouvsus_136'.");

console.log(
  JSON.stringify({
    collectedRaps,
    syncedDias,
    oncoStatus: oncoRes.status,
    reqSummary,
    rapsLines,
    filaErr,
  }),
);
"""
    js = _run_node(
        script,
        {"fmtPctSrc": fmt_pct_src, "citizenSrc": citizen_src},
    )

    for forbidden in ("raps-publico", "raps-modalidade", "raps-horas", "raps-mp-comunicado"):
        assert forbidden not in js["collectedRaps"], forbidden
    assert js["syncedDias"] == 83
    assert js["oncoStatus"] == "prazo_excedido"
    assert "--- Minuta pronta ---\nLinha 1\n\nLinha 2\nLinha 3" in js["reqSummary"]
    assert any("CVV 188" in line for line in js["rapsLines"])
    assert "'lai_esic'" not in js["filaErr"]
    assert "'ouvsus_136'" not in js["filaErr"]
    assert "LAI / e-SIC / Fala.BR" in js["filaErr"]
    assert "OuvSUS 136" in js["filaErr"]


def test_wbs96_modernized_tools_regressions() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (ROOT / "web" / "js" / "shell.js").read_text(encoding="utf-8")
    sw_js = (ROOT / "web" / "sw.js").read_text(encoding="utf-8")

    # 0. Invariantes globais WBS 9.6
    assert 'type="date"' not in html_src
    for forbidden in ("localStorage", "sessionStorage"):
        assert forbidden not in app_js, forbidden
        assert forbidden not in shell_js, forbidden
    assert '"./vendor/ecobr/compare-core.js"' in sw_js
    assert 'CACHE_NAME = "saude-br-v0.10.0-2"' in sw_js
    assert "absentManifests.add(key);" in app_js
    assert 'if (key === "rol-ans") {\n        absentManifests.add(key);' not in app_js

    # Todos os 6 calculadores puros em AUTO_RERUN_ON_PARAMS_READY
    auto_block = app_js.split("const AUTO_RERUN_ON_PARAMS_READY = new Set([")[1].split("]);")[0]
    for slug in (
        "validador-receitas",
        "importacao-pf",
        "vacinas",
        "tfd-sus",
        "doacao-sangue-medula",
        "carencias-portabilidade-ans",
    ):
        assert f'"{slug}"' in auto_block, slug

    # 1. validador-receitas
    rec_html = html_src.split('id="panel-validador-receitas"')[1].split("</section>")[0]
    assert 'data-show-when="rec-tipo=antimicrobiano|controle_especial_c1"' in rec_html
    assert 'id="rec-prolongado"' in rec_html
    assert 'id="rec-dias"' in rec_html and 'value=""' in rec_html
    assert rec_html.count("preset-chip") == 5
    assert "Fundamentação legal" in rec_html
    assert 'dateDaysSyncBySlug.set("validador-receitas"' in app_js
    assert 'if (resolvedSharedSlug === "validador-receitas")' in app_js
    assert "const refDateIso = payload.data_emissao ? todayIsoLocal() : null;" in app_js

    # 2. importacao-pf
    imp_html = html_src.split('id="panel-importacao-pf"')[1].split("</section>")[0]
    assert imp_html.count('data-show-when="imp-categoria=derivado_cannabis_rdc660"') == 2
    assert imp_html.count("preset-chip") == 4
    assert "RDC 488" in app_js
    assert "parseBrDecimal(valorRaw)" in app_js
    assert "Enquadramento PJ / Clínica (RDC 488)" in app_js

    # 3. vacinas
    vac_html = html_src.split('id="panel-vacinas"')[1].split("</section>")[0]
    assert vac_html.count("data-vac-grupo=") == 6
    assert 'id="vac-ics-count"' in vac_html
    assert 'id="btn-download-ics"' in vac_html
    assert "gestante-neonatal" in app_js

    # 4. tfd-sus (>= 50 km obrigatório em todo o painel e JS!)
    tfd_html = html_src.split('id="panel-tfd-sus"')[1].split("</section>")[0]
    assert 'data-show-when="tfd-acomp:checked"' in tfd_html
    assert 'id="tfd-regiao-metropolitana"' in tfd_html
    assert tfd_html.count("preset-chip") == 3
    assert "16/04/2027" in tfd_html
    assert "solicitacao_tfd" in app_js
    for bad_tfd in ("> 50 km", "&gt; 50 km", "supera 50 km"):
        assert bad_tfd not in tfd_html, bad_tfd
        assert bad_tfd not in app_js, bad_tfd

    # 5. doacao-sangue-medula
    doa_html = html_src.split('id="panel-doacao-sangue-medula"')[1].split("</section>")[0]
    assert doa_html.count('data-show-when="doacao-ja-doou:checked"') == 2
    assert doa_html.count("preset-chip") == 3
    assert "Zero triagem clínica" in doa_html
    assert "Buscar hemocentro mais próximo" in app_js
    assert '"doacao-idade"' in app_js.split("const SESSION_FIELD_LINKS =")[1].split("});")[0]

    # 6. carencias-portabilidade-ans
    car_html = html_src.split('id="panel-carencias-portabilidade-ans"')[1].split("</section>")[0]
    assert 'data-show-when="ans-modo=portabilidade"' in car_html
    assert 'data-show-when="ans-modo=carencia"' in car_html
    assert "urgencia-carencia-ans" in car_html
    assert car_html.count("preset-chip") == 4
    assert "descredenciamento_hospital_rn585" in app_js
    assert "perda_vinculo_ou_extincao" in app_js

    # 7. unidades-sus
    cnes_html = html_src.split('id="panel-unidades-sus"')[1].split("</section>")[0]
    assert "cnes-filter-row-1" in cnes_html
    assert "cnes-filter-row-2" in cnes_html
    assert cnes_html.count("data-cnes-cat=") == 5
    assert 'id="cnes-municipios-list"' in cnes_html
    assert "2201\u20132207" in cnes_html
    assert "0,01°" in cnes_html
    assert 'setPendingHandoff("unidades-sus"' in app_js
    assert "autoSearch: true" in app_js

    # 8. conitec-pcdts
    con_html = html_src.split('id="panel-conitec-pcdts"')[1].split("</section>")[0]
    assert "data-conitec-chip=" in con_html
    assert "advanced-details" in con_html
    assert "conitec-limite" in con_html.split('class="advanced-details"')[1].split("</details>")[0]
    assert 'data-no-persist="true"' in con_html.split('id="conitec-consulta"')[1].split(">")[0]
    assert "https://www.gov.br/conitec/pt-br" in app_js
    assert "Ver checklist LME →" in app_js

    # 9. opm-sigtap
    opm_html = html_src.split('id="panel-opm-sigtap"')[1].split("</section>")[0]
    assert opm_html.count("data-opm-query=") == 4
    assert "https://vstiago.github.io/direitos-br/passe-livre-pcd/" in opm_html
    assert "target=" not in opm_html.split("passe-livre-pcd/")[1].split(">")[0]
    assert "advanced-details" in opm_html
    assert "opm-limite" in opm_html.split('class="advanced-details"')[1].split("</details>")[0]

    # 10. operadoras-ans
    op_html = html_src.split('id="panel-operadoras-ans"')[1].split("</section>")[0]
    assert "advanced-details" in op_html
    assert "op-ans-limite" in op_html.split('class="advanced-details"')[1].split("</details>")[0]
    assert 'id="op-ans-compare-table"' in op_html
    assert 'data-report-ignore="true"' in op_html.split('id="op-ans-compare-table"')[0][-60:]

    # Verificações comportamentais em Node
    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]
    citizen_src = app_js[
        app_js.index("const FIELD_DISPLAY_NAMES =") : app_js.index("function formatUserError(")
    ]
    hab_missing_src = app_js[
        app_js.index("function isCnesHabilitacoesMissing(") : app_js.index(
            "function bindFilterChipGroup("
        )
    ]
    compare_src = app_js[
        app_js.index("function parseScaledBigInt(") : app_js.index("function wireOperadorasAns(")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import {
  compareScenarios,
  createScenarioSnapshot,
} from "./web/vendor/ecobr/compare-core.js";
import { formatIsoToBrDate } from "./web/js/core.js";
import { bindDateDaysSync } from "./web/js/shell.js";
import { validarReceitaAdministrativa } from "./web/js/medicamentos.js";
import { buscarUnidadesSusCnes } from "./web/js/cnes.js";
import { consultarOpmSigtap } from "./web/js/sus.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const params = JSON.parse(readFileSync("./web/data/params.json", "utf-8"));

const helpers = new Function(
  "formatIsoToBrDate",
  "compareScenarios",
  "createScenarioSnapshot",
  "formatDecimalPtBr",
  `${input.fmtPctSrc}\n${input.citizenSrc}\n${input.habMissingSrc}\n${input.compareSrc}\n` +
    "return { formatCitizenText, formatPctPtBr, isCnesHabilitacoesMissing, " +
    "buildOperadorasComparison };",
)(
  formatIsoToBrDate,
  compareScenarios,
  createScenarioSnapshot,
  (r) => {
    const s = String(r ?? "").trim();
    return /^-?\d+\.\d+$/.test(s) ? s.replace(".", ",") : String(r ?? "");
  },
);

// A) validador-receitas date-only share sync
const recDataEl = {
  value: "18/12/2026",
  setAttribute() {},
  getAttribute: () => "dd/mm/aaaa",
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const recDiasEl = {
  value: "",
  validity: { badInput: false },
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const recSync = bindDateDaysSync({
  dateInputEl: recDataEl,
  daysInputEl: recDiasEl,
  mode: "elapsed",
  getTodayIso: () => "2026-12-23",
});
recSync.syncFromDate();
const recRes = validarReceitaAdministrativa(
  {
    tipo_receita: "antimicrobiano",
    formato_receita: "fisica",
    data_emissao: "2026-12-18",
    dias_desde_emissao: Number(recDiasEl.value),
  },
  params,
  null,
  "2026-12-23",
);

// B) isCnesHabilitacoesMissing + buscarUnidadesSusCnes sem camada habilitações
const missingByFlag = helpers.isCnesHabilitacoesMissing({ has_habilitacoes: false });
const missingByCounts = helpers.isCnesHabilitacoesMissing({
  habilitacoes_counts: { cacon_unacon: 0, cer: 0, crie: 0, hemocentro: 5 },
});
const notMissing = helpers.isCnesHabilitacoesMissing({ has_habilitacoes: true });
const cnesResMissing = buscarUnidadesSusCnes(
  { uf: "PI", habilitacao: "cacon_unacon" },
  {
    uf: "PI",
    has_habilitacoes: false,
    municipios: ["TERESINA"],
    bairros: ["CENTRO"],
    tipos: ["Hospital"],
    rows: [[
      "1000001", "HOSP TESTE", 7, "05", 0, "221100", 0, 0, "RUA A", "64000000", "86", -5.09, -42.8,
    ]],
  },
  params,
);

// C) opm-sigtap guia e checklist imediatos sem catálogo
const opmGuide = consultarOpmSigtap(
  { consulta: "cadeira de rodas", subgrupo: "todos", limite: 1 },
  null,
  params,
);

// D) operadoras-ans comparação lado a lado via compare-core.js com competências distintas
const cmpSame = helpers.buildOperadorasComparison(
  {
    registro_ans: "111111",
    nome_fantasia: "Operadora A",
    nota_idss: "0.7500",
    ano_base_idss: "2025",
    igr: "15.50",
    competencia_igr: "2026-08",
    resolutividade_nip_pct: "82.00",
    competencia_nip: "2026-07",
  },
  {
    registro_ans: "222222",
    nome_fantasia: "Operadora B",
    nota_idss: "0.8000",
    ano_base_idss: "2025",
    igr: "13.00",
    competencia_igr: "2026-08",
    resolutividade_nip_pct: "86.00",
    competencia_nip: "2026-07",
  },
);
const cmpDiffComp = helpers.buildOperadorasComparison(
  {
    registro_ans: "111111",
    nome_fantasia: "Operadora A",
    nota_idss: "0.7500",
    ano_base_idss: "2024",
    igr: "15.50",
    competencia_igr: "2026-08",
    resolutividade_nip_pct: "82.00",
    competencia_nip: "2026-07",
  },
  {
    registro_ans: "222222",
    nome_fantasia: "Operadora B",
    nota_idss: "0.8000",
    ano_base_idss: "2025",
    igr: "13.00",
    competencia_igr: "2026-06",
    resolutividade_nip_pct: "86.00",
    competencia_nip: "2026-05",
  },
);

// E) Higienização de texto e preservação de leis/BRL
const sampleText = helpers.formatPctPtBr(
  helpers.formatCitizenText(
    "Lei nº 13.896/2019 · R$ 1.250,00 · taxa 12.5% · campo data_emissao e dias_desde_emissao.",
  ),
);

console.log(
  JSON.stringify({
    recDias: Number(recDiasEl.value),
    recStatus: recRes.status,
    missingByFlag,
    missingByCounts,
    notMissing,
    cnesTotal: cnesResMissing.total_encontradas,
    cnesHasRlEstab: cnesResMissing.resumo.includes("rlEstab"),
    opmHasGuide: Boolean(opmGuide.roteiro_acesso?.fluxo_administrativo?.length),
    opmHasChecklist: Boolean(opmGuide.checklist_documental?.length),
    cmpSameRows: cmpSame.comparison.rows.map((r) => ({
      key: r.key,
      label: r.label,
      delta: r.deltaFormatted,
      tone: r.tone,
    })),
    cmpDiffRows: cmpDiffComp.comparison.rows.map((r) => ({
      key: r.key,
      delta: r.deltaFormatted,
      tone: r.tone,
    })),
    sampleText,
  }),
);
"""
    js = _run_node(
        script,
        {
            "fmtPctSrc": fmt_pct_src,
            "citizenSrc": citizen_src,
            "habMissingSrc": hab_missing_src,
            "compareSrc": compare_src,
        },
    )

    assert js["recDias"] == 5
    assert js["recStatus"] == "valida"
    assert js["missingByFlag"] is True
    assert js["missingByCounts"] is True
    assert js["notMissing"] is False
    assert js["cnesTotal"] == 0
    assert js["cnesHasRlEstab"] is True
    assert js["opmHasGuide"] is True
    assert js["opmHasChecklist"] is True

    same_by_key = {r["key"]: r for r in js["cmpSameRows"]}
    assert "2025" in same_by_key["idss"]["label"]
    assert same_by_key["idss"]["delta"] == "\u2191 +0,0500 pts (B melhor)"
    assert same_by_key["idss"]["tone"] == "good"
    assert "comp. IGR: 08/2026" in same_by_key["igr"]["label"]
    assert same_by_key["igr"]["delta"] == "\u2193 -2,50 /100k (B melhor)"
    assert same_by_key["igr"]["tone"] == "good"
    assert "comp. NIP: 07/2026" in same_by_key["nip"]["label"]
    assert same_by_key["nip"]["delta"] == "\u2191 +4,00 p.p. (B melhor)"
    assert same_by_key["nip"]["tone"] == "good"

    diff_by_key = {r["key"]: r for r in js["cmpDiffRows"]}
    assert diff_by_key["idss"] == {
        "key": "idss",
        "delta": "Anos-base distintos",
        "tone": "neutral",
    }
    assert diff_by_key["igr"] == {"key": "igr", "delta": "Comp. distintas", "tone": "neutral"}
    assert diff_by_key["nip"] == {"key": "nip", "delta": "Comp. distintas", "tone": "neutral"}

    assert "Lei nº 13.896/2019" in js["sampleText"]
    assert "R$ 1.250,00" in js["sampleText"]
    assert "12,5%" in js["sampleText"]
    assert "data_emissao" not in js["sampleText"]
    assert "dias_desde_emissao" not in js["sampleText"]


def test_wbs96_round2_regressions() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    css_src = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")

    # 1. [BLOCKING] openTool executa autoRunReason DEPOIS de activate() e falta-sus em wireSus()
    open_slice = app_js.split("function openTool(")[1].split("function initEcoUiPrefs(")[0]
    assert "reactiveCtrl?.activate?.({ runInitial: effectiveRunInitial });" in open_slice
    assert "if (autoRunReason) {" in open_slice
    assert open_slice.index("reactiveCtrl?.activate?.") < open_slice.index(
        "reactiveCtrl?.runNow?.(autoRunReason"
    )
    assert 'autoRunReason: "handoff", forceRun: true' in app_js
    conitec_fn = app_js.split("function wireConitecPcdts()")[1].split(
        "function wireFilasRegulacao()"
    )[0]
    assert 'handoffHandlers.set("falta-sus"' not in conitec_fn
    sus_fn = app_js.split("function wireSus()")[1].split("function parseBrlDisplayToFloat(")[0]
    assert 'handoffHandlers.set("falta-sus"' in sus_fn
    for handoff_fn in ("cnesReactive.runNow", "portReactive.runNow"):
        assert f'{handoff_fn}("handoff"' not in app_js

    # 2. [MAJOR] importacao-pf US$ 10.000 e limpeza de imp-data-emissao no preset Cannabis
    assert "Sem registro até US$ 10.000" in html_src
    assert "Sem registro até USD 3.000" not in html_src
    assert '"imp-data-emissao":""' in html_src
    assert '"vence hoje"' in app_js

    # 3. [MAJOR] carencias-portabilidade-ans urgencia_emergencia horas = dias * 24
    assert 'horas_desde_contratacao: modo === "carencia" ? diasVal * 24 : 48' in app_js

    # 4. [MAJOR] validador-receitas ICP-Brasil KPI e RDC 58/2007 Lista B2
    assert "Recomenda-se ICP-Brasil (pode haver recusa)" in app_js
    assert "Aceita digital simples" not in app_js
    assert "controle de anorexígenos da Lista B2" in html_src

    # 5. [MAJOR] doacao-sangue-medula faixa etária fora do limite
    assert '"Fora da faixa etária"' in app_js
    assert 's.enquadramento_etaria_administrativo !== "elegivel_etariamente"' in app_js

    # 6. [MAJOR/MINOR] full-width search, amber tokens, min-width compare, legal print, CNES
    assert ".field.field-full" in css_src
    assert html_src.count('class="field field-full"') >= 3
    assert "background: var(--civic-amber-soft);" in css_src.split(".op-ans-comp-badge.is-nip")[1]
    assert "color: var(--civic-amber);" in css_src.split(".op-ans-comp-badge.is-nip")[1]
    assert "--civic-amber-bg" not in css_src
    assert "--civic-amber-text" not in css_src
    assert "min-width: 560px;" in css_src
    assert ".legal-details," in css_src.split("@media print")[1]
    assert "Base da UF carregada" in app_js
    assert "Shard local carregado" not in app_js
    assert "Ex.: Recife, Manaus, 3550308" in html_src
    assert "(tipo 69)" not in html_src.split('id="cnes-categoria"')[1].split("</select>")[0]
    assert (
        '"clinica_especializada"' in app_js.split("const VALID_CNES_CATEGORIAS")[1].split("]);")[0]
    )
    assert '"servico_habilitado"' in app_js.split("const VALID_CNES_CATEGORIAS")[1].split("]);")[0]
    assert (
        'id="vac-grupo" name="grupo" type="hidden"'
        in (html_src.split('id="panel-vacinas"')[1].split("</section>")[0])
    )
    assert "Idoso (60+)" not in html_src.split('id="panel-vacinas"')[1].split("</section>")[0]
    assert '"op-ans-limite"' in app_js
    assert '"opm-limite"' in app_js
    assert '"conitec-limite"' in app_js
    assert 'role="region" aria-label="Comparação lado a lado de operadoras ANS"' in html_src

    # Verificações comportamentais em Node
    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]
    citizen_src = app_js[
        app_js.index("const FIELD_DISPLAY_NAMES =") : app_js.index("function formatUserError(")
    ]
    compare_src = app_js[
        app_js.index("function parseScaledBigInt(") : app_js.index("function wireOperadorasAns(")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import {
  compareScenarios,
  createScenarioSnapshot,
} from "./web/vendor/ecobr/compare-core.js";
import { formatIsoToBrDate } from "./web/js/core.js";
import {
  bindDateDaysSync,
  bindPresetButtons,
  bindProgressiveDisclosure,
  registerReactiveTool,
} from "./web/js/shell.js";
import { avaliarCarenciasEPortabilidadeAns } from "./web/js/ans.js";
import { validarReceitaAdministrativa } from "./web/js/medicamentos.js";
import { avaliarDireitosDoacaoSangueMedula } from "./web/js/paciente.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const params = JSON.parse(readFileSync("./web/data/params.json", "utf-8"));

const helpers = new Function(
  "formatIsoToBrDate",
  "compareScenarios",
  "createScenarioSnapshot",
  "formatDecimalPtBr",
  `${input.fmtPctSrc}\n${input.citizenSrc}\n${input.compareSrc}\n` +
    "return { formatPctPtBr, formatCitizenText, buildOperadorasComparison };",
)(
  formatIsoToBrDate,
  compareScenarios,
  createScenarioSnapshot,
  (r) => {
    const s = String(r ?? "").trim();
    return /^-?\d+\.\d+$/.test(s) ? s.replace(".", ",") : String(r ?? "");
  },
);

// 1. Sequência exata deactivate -> handoff -> activate -> autoRunReason
const reasons = [];
const ctrl = registerReactiveTool({
  slug: "unidades-sus",
  mode: "hybrid",
  formEl: null,
  guard: () => true,
  startActive: false,
  onRun: ({ reason }) => reasons.push(reason),
});
ctrl.deactivate();
ctrl.runNow("handoff", { force: true }); // ignorado enquanto inativo
const droppedCount = reasons.length;
ctrl.activate({ runInitial: false });
ctrl.runNow("handoff", { force: true }); // executado após activate()

// 2. validador-receitas D+1: rec-data prevalece mesmo com rec-dias obsoleto
const recDataEl = {
  value: "18/12/2026",
  setAttribute() {},
  getAttribute: () => "dd/mm/aaaa",
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const recDiasEl = {
  value: "5", // obsoleto em D+1 (24/12/2026 => real 6 dias)
  validity: { badInput: false },
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
};
const recSyncD1 = bindDateDaysSync({
  dateInputEl: recDataEl,
  daysInputEl: recDiasEl,
  mode: "elapsed",
  getTodayIso: () => "2026-12-24",
});
recSyncD1.syncFromDate();
const recD1Res = validarReceitaAdministrativa(
  {
    tipo_receita: "antimicrobiano",
    formato_receita: "fisica",
    data_emissao: "2026-12-18",
    dias_desde_emissao: Number(recDiasEl.value),
  },
  params,
  null,
  "2026-12-24",
);

// 3. carencias-portabilidade-ans urgência 0 dias => 0 horas => não cumprida
const urg0 = avaliarCarenciasEPortabilidadeAns(
  {
    modo: "carencia",
    anos_no_plano_origem: 2,
    tipo_procedimento_carencia: "urgencia_emergencia",
    dias_desde_contratacao: 0,
    horas_desde_contratacao: 0,
  },
  params,
);

// 4. doacao-sangue-medula fora da faixa etária (15 anos)
const doacao15 = avaliarDireitosDoacaoSangueMedula(
  {
    categoria_intervalo: "masculino",
    idade_anos: 15,
    ja_doou_sangue_antes: false,
    doacoes_sangue_ultimos_12_meses: 0,
    vinculo_trabalhista: "clt",
    ja_cadastrado_redome: false,
    data_referencia: "23/12/2026",
  },
  params,
);

// 5. doacao-sangue-medula uncheck manual -> click Retorno após 60d
const makeEl = (id, tag, type, extra = {}) => {
  const listeners = new Map();
  const attrs = new Map(Object.entries(extra.attrs || {}));
  return {
    id,
    tagName: tag,
    type,
    value: extra.value ?? "",
    checked: Boolean(extra.checked),
    disabled: false,
    hidden: false,
    options: extra.options || [],
    parentElement: null,
    classList: { add() {}, remove() {}, toggle() {} },
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    setAttribute: (k, v) => attrs.set(k, String(v)),
    removeAttribute: (k) => attrs.delete(k),
    addEventListener: (t, fn) => {
      if (!listeners.has(t)) listeners.set(t, []);
      listeners.get(t).push(fn);
    },
    removeEventListener: () => {},
    dispatchEvent: (ev) => {
      for (const fn of listeners.get(ev.type) || []) fn({ ...ev, target: ev.target });
    },
    querySelectorAll: () => [],
    closest: () => null,
  };
};
const jaDoou = makeEl("doacao-ja-doou", "INPUT", "checkbox", { checked: false });
const qtdWrap = makeEl("qtd-wrap", "DIV", "", {
  attrs: { "data-show-when": "doacao-ja-doou:checked" },
});
const qtd = makeEl("doacao-qtd", "INPUT", "number", { value: "0" });
qtdWrap.querySelectorAll = () => [qtd];
qtd.parentElement = qtdWrap;
const btnRet = makeEl("btn-ret", "BUTTON", "button", {
  attrs: {
    "data-preset": JSON.stringify({ "doacao-ja-doou": true, "doacao-qtd": "1" }),
  },
});
btnRet.closest = () => btnRet;
const pListeners = new Map();
const pAttrs = new Map();
const panel = {
  getAttribute: (k) => pAttrs.get(k) ?? null,
  setAttribute: (k, v) => pAttrs.set(k, String(v)),
  removeAttribute: (k) => pAttrs.delete(k),
  contains: () => true,
  querySelectorAll: (sel) =>
    sel === "[data-show-when]" ? [qtdWrap] : sel === "[data-preset]" ? [btnRet] : [],
  addEventListener: (t, fn) => {
    if (!pListeners.has(t)) pListeners.set(t, []);
    pListeners.get(t).push(fn);
  },
  removeEventListener: () => {},
};
const prevDoc = globalThis.document;
globalThis.document = {
  getElementById: (id) => ({ "doacao-ja-doou": jaDoou, "doacao-qtd": qtd })[id] || null,
};
try {
  const disc = bindProgressiveDisclosure(panel);
  bindPresetButtons(panel, { onApply: () => disc.update() });
  jaDoou.checked = false;
  for (const fn of pListeners.get("change") || []) fn({ target: jaDoou });
  for (const fn of pListeners.get("click") || []) fn({ target: btnRet });
} finally {
  globalThis.document = prevDoc;
}

// 6. formatPctPtBr / formatCitizenText + compare sem tags [IDSS/IGR/NIP]
const formatted = helpers.formatPctPtBr(
  helpers.formatCitizenText(
    "Distância 80.00 km (80.00 >= 50) · 1.5 ano(s) · modal aereo · " +
      "Lei nº 13.896/2019 · R$ 1.250,00",
  ),
);
const cmp = helpers.buildOperadorasComparison(
  {
    registro_ans: "111111",
    nome_fantasia: "A",
    nota_idss: "0.7500",
    ano_base_idss: "2025",
    igr: "15.50",
    competencia_igr: "2026-08",
    resolutividade_nip_pct: "82.00",
    competencia_nip: "2026-07",
  },
  {
    registro_ans: "222222",
    nome_fantasia: "B",
    nota_idss: "0.8000",
    ano_base_idss: "2025",
    igr: "13.00",
    competencia_igr: "2026-08",
    resolutividade_nip_pct: "86.00",
    competencia_nip: "2026-07",
  },
);

console.log(
  JSON.stringify({
    droppedCount,
    reasons,
    recD1Dias: Number(recDiasEl.value),
    recD1Status: recD1Res.status,
    urg0Elegivel: urg0.elegivel,
    doacao15Enq: doacao15.sangue.enquadramento_etaria_administrativo,
    presetJaDoou: jaDoou.checked,
    presetQtd: qtd.value,
    presetHidden: qtdWrap.hidden,
    formatted,
    cmpValuesA: cmp.comparison.rows.map((r) => r.valueAFormatted),
  }),
);
"""
    js = _run_node(
        script,
        {"fmtPctSrc": fmt_pct_src, "citizenSrc": citizen_src, "compareSrc": compare_src},
    )

    assert js["droppedCount"] == 0
    assert js["reasons"] == ["handoff"]
    assert js["recD1Dias"] == 6
    assert js["recD1Status"] == "valida"
    assert js["urg0Elegivel"] is False
    assert js["doacao15Enq"] != "elegivel_etariamente"
    assert js["presetJaDoou"] is True
    assert js["presetQtd"] == "1"
    assert js["presetHidden"] is False
    assert "80,00 km" in js["formatted"]
    assert "80,00 >= 50" in js["formatted"]
    assert "1,5 ano(s)" in js["formatted"]
    assert "modal aéreo" in js["formatted"]
    assert "Lei nº 13.896/2019" in js["formatted"]
    assert "R$ 1.250,00" in js["formatted"]
    for val in js["cmpValuesA"]:
        assert "[" not in val and "]" not in val, val


def test_wbs96_round3_surgical_regressions() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")

    # 1. #vac-grupo usa input[type="hidden"] com aria-label (sem <select> duplicado em .sr-only)
    vac_html = html_src.split('id="panel-vacinas"')[1].split("</section>")[0]
    assert '<select id="vac-grupo"' not in vac_html
    vac_inp_tag = vac_html.split('<input id="vac-grupo"')[1].split(">")[0]
    assert 'type="hidden"' in vac_inp_tag
    assert 'aria-label="Público-alvo do calendário"' in vac_inp_tag
    assert "aria-hidden" not in vac_inp_tag

    # 2. Text hooks dos 5 minor fixes
    helpers_js = (ROOT / "web" / "js" / "app-helpers.js").read_text(encoding="utf-8")
    assert "formatCnesResumoUi(" in app_js
    assert '.replace(/\\bshard da UF\\b/gi, "base da UF")' in helpers_js
    assert "/\\b(\\d{4})-(0[1-9]|1[0-2])\\b/g" in app_js
    assert "formatDecimalPtBr(res.distancia_km)" in app_js
    assert 'modal === "aereo"' in app_js
    assert "Elegibilidade pendente de documentação — confira as pendências abaixo." in app_js

    # Verificações comportamentais em Node: collectPanelFieldValues + findMatchingLmeSlug + atual
    norm_src = app_js[
        app_js.index("function normalizeCatalogText(") : app_js.index(
            "function resolvePfpbIndicacaoForMedItem("
        )
    ]
    find_lme_src = app_js[
        app_js.index("const findMatchingLmeSlug =") : app_js.index(
            "const renderLmeShortcutsFallback ="
        )
    ]
    fmt_pct_src = app_js[
        app_js.index("function formatPctPtBr(") : app_js.index("function formatCmedAuditDisplay(")
    ]

    script = r"""
import { readFileSync } from "node:fs";
import { collectPanelFieldValues } from "./web/js/report.js";

const input = JSON.parse(readFileSync(0, "utf-8"));
const params = JSON.parse(readFileSync("./web/data/params.json", "utf-8"));

// A) collectPanelFieldValues inclui vac-grupo="gestante" dentro de div.sr-only sem aria-hidden
const srDiv = {
  hidden: false,
  parentElement: null,
  style: {},
  getAttribute: () => null,
};
const vacSel = {
  id: "vac-grupo",
  tagName: "SELECT",
  type: "select-one",
  value: "gestante",
  disabled: false,
  hidden: false,
  parentElement: srDiv,
  style: {},
  getAttribute: (name) => (name === "tabindex" ? "-1" : null),
  matches: () => false,
  closest: () => null,
};
const panelVac = {
  id: "panel-vacinas",
  hidden: false,
  style: {},
  getAttribute: () => null,
  querySelectorAll: (sel) => (sel.includes("select") ? [vacSel] : []),
};
srDiv.parentElement = panelVac;
const collected = collectPanelFieldValues(panelVac);

// B) findMatchingLmeSlug() em UPPERCASE sem fallback cego para tipo 2
const helpers = new Function(
  "runtime",
  `${input.normSrc}\n${input.findLmeSrc}\n${input.fmtPctSrc}\n` +
    "return { findMatchingLmeSlug, formatPctPtBr };",
)({ paramsBundle: params });

const lmeMatches = {
  t1: helpers.findMatchingLmeSlug({ titulo: "Diabetes mellitus tipo 1" }),
  t2: helpers.findMatchingLmeSlug({ titulo: "Diabetes mellitus tipo 2" }),
  dpoc: helpers.findMatchingLmeSlug({ titulo: "DPOC" }),
  alzheimer: helpers.findMatchingLmeSlug({ titulo: "Doença de Alzheimer" }),
  parkinson: helpers.findMatchingLmeSlug({ titulo: "Doença de Parkinson" }),
  gestacional: helpers.findMatchingLmeSlug({ titulo: "Diabetes gestacional" }),
  insipidus: helpers.findMatchingLmeSlug({ titulo: "Diabetes insipidus" }),
};

// C) formatPctPtBr "(atual: 1.5)" -> "(atual: 1,5)"
const atualFormatted = helpers.formatPctPtBr(
  "Permanência mínima exigida: 2 ano(s) (atual: 1.5).",
);

console.log(JSON.stringify({ collected, lmeMatches, atualFormatted }));
"""
    js = _run_node(
        script,
        {
            "normSrc": norm_src,
            "findLmeSrc": find_lme_src,
            "fmtPctSrc": fmt_pct_src,
        },
    )

    assert js["collected"].get("vac-grupo") == "gestante"
    assert js["lmeMatches"] == {
        "t1": "diabetes_melito_tipo_1",
        "t2": "diabetes_melito_tipo_2",
        "dpoc": "dpoc",
        "alzheimer": "doenca_de_alzheimer",
        "parkinson": "doenca_de_parkinson",
        "gestacional": "",
        "insipidus": "",
    }
    assert js["atualFormatted"] == "Permanência mínima exigida: 2 ano(s) (atual: 1,5)."


def test_wbs97_triage_filter_cnes_phrasing_and_ans_modo() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    # 1. PR #116 follow-up: gênero feminino + capitalização em formatCnesResumoUi (helper real)
    assert "formatCnesResumoUi(" in app_js

    import subprocess as _sp

    _cnes_proc = _sp.run(
        [
            "node",
            "-e",
            (
                'import("./web/js/app-helpers.js").then(({ formatCnesResumoUi }) => {'
                '  const lowerMsg = "Nenhuma unidade SUS localizada para os filtros informados "'
                '    + "(verifique se o shard da UF ou catálogo offline CNES está carregado).";'
                '  const upperMsg = "O shard da UF ainda não foi carregado.";'
                "  console.log(JSON.stringify({"
                "    lower: formatCnesResumoUi(lowerMsg),"
                "    upper: formatCnesResumoUi(upperMsg),"
                "  }));"
                "});"
            ),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    js_cnes: dict[str, Any] = json.loads(_cnes_proc.stdout)
    assert "verifique se a base da UF ou catálogo offline CNES está carregado" in js_cnes["lower"]
    assert js_cnes["upper"] == "A base da UF ainda não foi carregado."

    # 2. PR #116 follow-up: #ans-modo ocupa largura total e breadcrumb SPA == SSR
    assert (
        '<div class="field field-full">\n                  <label for="ans-modo">Modo</label>'
        in html_src
    )
    assert "crumb.textContent = `${meta.categoryLabel} \u203a ${meta.shortTitle}`;" in app_js

    # 3. Teste comportamental em Node de setupHubFiltering() com DOM stub
    setup_start = app_js.index("function setupHubFiltering()")
    setup_end = app_js.index("function setupNavigationBindings()")
    setup_src = app_js[setup_start:setup_end]

    import subprocess

    script = (
        """
import { TOOL_CATEGORIES, TOOLS_CATALOG, TRIAGE_OPTIONS } from "./web/js/catalog.js";
import { normalizeSearchText } from "./web/vendor/ecobr/eco-shell.js";

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (...c) => c.forEach((x) => set.add(x)),
    remove: (...c) => c.forEach((x) => set.delete(x)),
    toggle: (x, force) => {
      const next = force === undefined ? !set.has(x) : Boolean(force);
      if (next) set.add(x);
      else set.delete(x);
      return next;
    },
    contains: (x) => set.has(x),
  };
}

function makeEl(tag, { id = "", attrs = {}, classes = [], hidden = false } = {}) {
  const listeners = new Map();
  const attrMap = new Map(Object.entries(attrs));
  const node = {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    href: "",
    hidden,
    textContent: "",
    children: [],
    scrollCalls: 0,
    classList: makeClassList(classes),
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type) {
      for (const fn of listeners.get(type) || []) fn({ target: node });
    },
    getAttribute(k) {
      return attrMap.has(k) ? attrMap.get(k) : null;
    },
    setAttribute(k, v) {
      attrMap.set(k, String(v));
    },
    appendChild(child) {
      node.children.push(child);
      if (child.textContent) node.textContent += child.textContent;
      if (child.href) node.href = node.href || child.href;
      return child;
    },
    scrollIntoView() {
      node.scrollCalls += 1;
    },
    querySelector() {
      return null;
    },
  };
  return node;
}

const byId = new Map();
const reg = (el) => { byId.set(el.id, el); return el; };

const searchInput = reg(makeEl("input", { id: "hub-search" }));
const clearBtn = reg(makeEl("button", { id: "btn-clear-search", hidden: true }));
const emptyClearBtn = reg(makeEl("button", { id: "btn-hub-clear-search" }));
const activeFilterEl = reg(makeEl("div", { id: "hub-active-filter", hidden: true }));
const activeFilterTextEl = reg(makeEl("span", { id: "hub-active-filter-text" }));
const activeFilterCrisisEl = reg(makeEl("span", { id: "hub-active-filter-crisis", hidden: true }));
const clearFilterBtn = reg(makeEl("button", { id: "btn-hub-clear-filter" }));
const emptyEl = reg(makeEl("div", { id: "hub-empty", hidden: true }));
const countEl = reg(makeEl("p", { id: "hub-search-count" }));

const filterChips = [
  makeEl("button", { attrs: { "data-filter-category": "all" } }),
  ...TOOL_CATEGORIES.map((c) =>
    makeEl("button", { attrs: { "data-filter-category": c.id } }),
  ),
];
const triageBtns = TRIAGE_OPTIONS.map((o) =>
  makeEl("button", {
    attrs: { "data-triage-group": o.id, "aria-pressed": "false" },
  }),
);
const cards = TOOLS_CATALOG.map((t) =>
  makeEl("a", { attrs: { "data-tool": t.slug, "data-category": t.categoryId } }),
);
const groups = TOOL_CATEGORIES.map((c) => {
  const g = makeEl("div", { attrs: { "data-category": c.id } });
  g.querySelector = (sel) =>
    sel === ".hub-card:not([hidden])"
      ? cards.find((card) => card.getAttribute("data-category") === c.id && !card.hidden) || null
      : null;
  return g;
});

globalThis.document = {
  getElementById: (id) => byId.get(id) || null,
  querySelectorAll: (sel) => {
    if (sel === ".hub-filter-chip") return filterChips;
    if (sel === ".triage-btn") return triageBtns;
    if (sel === ".hub-card[data-tool]") return cards;
    if (sel === ".hub-group[data-category]") return groups;
    return [];
  },
  createElement: (tag) => makeEl(tag),
  createTextNode: (txt) => ({ textContent: String(txt) }),
};
const navState = { activeCategory: "all", activeTriageGroup: null };
const bindHubSearchShortcuts = (_inp, { onClear }) => ({
  syncClear: () => { clearBtn.hidden = !searchInput.value; },
  _onClear: onClear,
});

"""
        + setup_src
        + """

setupHubFiltering();
const snap = () => ({
  visible: cards.filter((c) => !c.hidden).length,
  countText: countEl.textContent,
  emptyHidden: emptyEl.hidden,
  barHidden: activeFilterEl.hidden,
  barText: activeFilterTextEl.textContent,
  crisisHidden: activeFilterCrisisEl.hidden,
  crisisText: activeFilterCrisisEl.textContent,
  crisisHrefs: activeFilterCrisisEl.children.filter((x) => x.href).map((x) => x.href),
  scrollCalls: activeFilterEl.scrollCalls,
  allChipPressed: filterChips[0].getAttribute("aria-pressed"),
  triagePressed: Object.fromEntries(
    triageBtns.map((b) => [b.getAttribute("data-triage-group"), b.getAttribute("aria-pressed")]),
  ),
});

const sInit = snap();
const btnGest = triageBtns.find(
  (b) => b.getAttribute("data-triage-group") === "gestante-bebe-adocao",
);
btnGest.dispatch("click");
const sGest = snap();
btnGest.dispatch("click");
const sToggleOff = snap();
const btnApoio = triageBtns.find(
  (b) => b.getAttribute("data-triage-group") === "apoio-emocional-emergencia",
);
btnApoio.dispatch("click");
const sApoio = snap();
const chipDir = filterChips.find(
  (c) => c.getAttribute("data-filter-category") === "direitos-paciente-ouvidoria",
);
chipDir.dispatch("click");
const sChip = snap();
searchInput.value = "losartana";
searchInput.dispatch("input");
const sEmpty = snap();
clearFilterBtn.dispatch("click");
const sReset = snap();
chipDir.dispatch("click");
searchInput.value = "losartana";
searchInput.dispatch("input");
const sEmpty2 = snap();
emptyClearBtn.dispatch("click");
const sEmptyReset = snap();

console.log(
  JSON.stringify({ sInit, sGest, sToggleOff, sApoio, sChip, sEmpty, sReset, sEmpty2, sEmptyReset }),
);
"""
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    res = json.loads(proc.stdout)

    assert res["sInit"]["visible"] == 32
    assert res["sInit"]["countText"] == "Exibindo 32 de 32 ferramentas"
    assert res["sInit"]["barHidden"] is True
    assert res["sInit"]["emptyHidden"] is True
    assert res["sInit"]["allChipPressed"] == "true"

    assert res["sGest"]["visible"] == 4
    assert res["sGest"]["countText"] == "Exibindo 4 de 32 ferramentas"
    assert res["sGest"]["barHidden"] is False
    assert (
        res["sGest"]["barText"]
        == "Situação ativa: Estou grávida, tive bebê ou adotei · Exibindo 4 de 32"
    )
    assert res["sGest"]["triagePressed"]["gestante-bebe-adocao"] == "true"
    assert res["sGest"]["allChipPressed"] == "false"
    assert res["sGest"]["crisisHidden"] is True
    assert res["sGest"]["scrollCalls"] == 1

    assert res["sToggleOff"]["visible"] == 32
    assert res["sToggleOff"]["countText"] == "Exibindo 32 de 32 ferramentas"
    assert res["sToggleOff"]["barHidden"] is True
    assert res["sToggleOff"]["triagePressed"]["gestante-bebe-adocao"] == "false"

    assert res["sApoio"]["visible"] == 3
    assert res["sApoio"]["countText"] == "Exibindo 3 de 32 ferramentas"
    assert res["sApoio"]["crisisHidden"] is False
    assert res["sApoio"]["crisisHrefs"] == ["tel:188", "tel:192", "tel:193"]
    assert "CVV 188" in res["sApoio"]["crisisText"]
    assert "SAMU 192" in res["sApoio"]["crisisText"]
    assert "Bombeiros 193" in res["sApoio"]["crisisText"]

    assert res["sChip"]["visible"] == 5
    assert res["sChip"]["countText"] == "Exibindo 5 de 32 ferramentas"
    assert res["sChip"]["triagePressed"]["apoio-emocional-emergencia"] == "false"
    assert res["sChip"]["crisisHidden"] is True
    assert (
        res["sChip"]["barText"]
        == "Categoria ativa: Direitos do Paciente & Ouvidoria · Exibindo 5 de 32"
    )

    assert res["sEmpty"]["visible"] == 0
    assert res["sEmpty"]["countText"] == "Exibindo 0 de 32 ferramentas"
    assert res["sEmpty"]["emptyHidden"] is False
    assert res["sEmpty"]["barHidden"] is False

    assert res["sReset"]["visible"] == 32
    assert res["sReset"]["countText"] == "Exibindo 32 de 32 ferramentas"
    assert res["sReset"]["emptyHidden"] is True
    assert res["sReset"]["barHidden"] is True
    assert res["sReset"]["allChipPressed"] == "true"

    assert res["sEmpty2"]["visible"] == 0
    assert res["sEmpty2"]["emptyHidden"] is False
    assert res["sEmptyReset"]["visible"] == 32
    assert res["sEmptyReset"]["countText"] == "Exibindo 32 de 32 ferramentas"
    assert res["sEmptyReset"]["emptyHidden"] is True
    assert res["sEmptyReset"]["barHidden"] is True
    assert res["sEmptyReset"]["allChipPressed"] == "true"


def test_v091_app_helpers_direct_node_tests() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    helpers_src = (ROOT / "web" / "js" / "app-helpers.js").read_text(encoding="utf-8")
    assert "localStorage" not in helpers_src
    assert "sessionStorage" not in helpers_src
    assert '"./js/app-helpers.js"' in (ROOT / "web" / "sw.js").read_text(encoding="utf-8")

    import subprocess

    script = """
import {
  compareDecimalStrings,
  formatCnesResumoUi,
  formatNormativeNoteText,
  scrubLegacyRedirectFields,
  validateCmedAuditAmounts,
} from "./web/js/app-helpers.js";

const catchMsg = (fn) => {
  try {
    fn();
    return null;
  } catch (err) {
    return err?.message || String(err);
  }
};

const scrubbed = scrubLegacyRedirectFields(
  {
    "raps-horas": "72",
    "raps-mp-comunicado": true,
    "pac-sedacao": true,
    "ans-inad-internado": true,
    "ans-descred-internado": true,
    "pac-etapa": "pos_laudo_tratamento_60d",
    "lme-pcdt-slug": "asma",
    "pac-dias": "15",
    "med-consulta": "losartana",
  },
  { isAllowedField: (k) => k !== "med-consulta" },
);

const out = {
  emptyPreco: catchMsg(() => validateCmedAuditAmounts("", "")),
  zeroPreco: catchMsg(() => validateCmedAuditAmounts("0", "")),
  negTeto: catchMsg(() => validateCmedAuditAmounts("10.00", "-1")),
  zeroTeto: catchMsg(() => validateCmedAuditAmounts("10.00", "0")),
  validAmounts: validateCmedAuditAmounts("24.90", "16.86"),
  scrubbedKeys: Object.keys(scrubbed),
  scrubbedProto: Object.getPrototypeOf(scrubbed) === null,
  cnesRlEstab: formatCnesResumoUi("Faltam rlEstabSipac / rlEstabServClass"),
  cnesLower: formatCnesResumoUi("Verifique o shard da UF ('cer', categoria 'ubs')"),
  cnesUpper: formatCnesResumoUi("O shard da UF está pronto.", {
    formatEnumLabel: (_g, k) => k.toUpperCase(),
  }),
  cnesEnum: formatCnesResumoUi("Filtro 'cacon_unacon' (categoria 'todas').", {
    formatEnumLabel: (_g, k) => (k === "cacon_unacon" ? "CACON/UNACON" : k),
  }),
  cmpLess: compareDecimalStrings("299,999", "300,00"),
  cmpEq: compareDecimalStrings("300.000", "300,00"),
  cmpGreater: compareDecimalStrings("300,001", "300,00"),
  cmpInvalid: compareDecimalStrings("abc", "10"),
  notePlNoDup: formatNormativeNoteText(
    "[projeto_de_lei_em_tramitacao] PL nº 5.875/2013 — Projeto de lei em tramitação no Congresso.",
  ),
  notePlPrefix: formatNormativeNoteText(
    "[projeto_de_lei_em_tramitacao] Texto sem rótulo prévio.",
  ),
  noteTransicao: formatNormativeNoteText("[em_transicao] Vigência escalonada."),
};
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    res: dict[str, Any] = json.loads(proc.stdout)
    assert res["emptyPreco"] == "Informe o preço cobrado (R$) para auditar."
    assert res["zeroPreco"] == "Preço cobrado deve ser maior que R$ 0,00."
    assert res["negTeto"] == "Teto CMED deve ser maior que R$ 0,00."
    assert res["zeroTeto"] == "Teto CMED deve ser maior que R$ 0,00."
    assert res["validAmounts"] == {"precoNum": 24.9, "tetoNum": 16.86}
    assert res["scrubbedKeys"] == ["pac-dias"]
    assert res["scrubbedProto"] is True
    assert "rlEstab" not in res["cnesRlEstab"]
    assert "a base da UF" in res["cnesLower"]
    assert res["cnesUpper"] == "A base da UF está pronto."
    assert res["cnesEnum"] == "Filtro CACON/UNACON (todas as categorias)."
    assert res["cmpLess"] == -1
    assert res["cmpEq"] == 0
    assert res["cmpGreater"] == 1
    assert res["cmpInvalid"] is None
    assert res["notePlNoDup"] == "PL nº 5.875/2013 — Projeto de lei em tramitação no Congresso."
    assert res["notePlPrefix"] == "Projeto de lei em tramitação · Texto sem rótulo prévio."
    assert res["noteTransicao"] == "Em transição · Vigência escalonada."


def test_v091_edge_cases_pr3() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    import subprocess

    from saude_br.sus.engine import avaliar_acesso_rename_e_falta_sus
    from saude_br.sus.models import AcessoRenameFaltaSusInput

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    webmcp_js = (ROOT / "web" / "js" / "webmcp.js").read_text(encoding="utf-8")

    # 1. Paridade Python <-> JS: tipo_solicitacao="renovacao" em avaliar_acesso_rename_e_falta_sus
    py_falta = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            grupo_ceaf="grupo_1b",
            pcdt_slug="asma",
            tipo_solicitacao="renovacao",
        )
    )
    assert py_falta.checklist_pcdt is not None
    assert py_falta.checklist_pcdt.tipo_solicitacao == "renovacao"
    assert "tipo_solicitacao:" in webmcp_js

    params_bundle = json.loads((ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8"))
    js_falta = _run_node(
        """
import { readFileSync } from "node:fs";
import { avaliarAcessoRenameEFaltaSus } from "./web/js/sus.js";
const input = JSON.parse(readFileSync(0, "utf-8"));
const res = avaliarAcessoRenameEFaltaSus(
  {
    componente_suspeito: "ceaf_especializado",
    grupo_ceaf: "grupo_1b",
    pcdt_slug: "asma",
    tipo_solicitacao: "renovacao",
  },
  input.paramsBundle,
);
console.log(JSON.stringify({
  tipo: res.checklist_pcdt?.tipo_solicitacao || null,
  docsRenov: res.checklist_pcdt?.documentos_renovacao || [],
}));
""",
        {"paramsBundle": params_bundle},
    )
    assert js_falta["tipo"] == "renovacao"
    assert js_falta["docsRenov"] == py_falta.checklist_pcdt.documentos_renovacao

    # 2. report.js: #requerimentos preserva \n e #medicamentos preserva med-uf + ambos resultados
    report_script = r"""
import {
  buildPanelPlainTextSummary,
  collectActiveResultLines,
  collectPanelFieldValues,
  resolveReportScope,
} from "./web/js/report.js";

const makeEl = (tag, attrs = {}, text = "", children = []) => ({
  tagName: tag.toUpperCase(),
  id: attrs.id || "",
  type: attrs.type || "",
  value: attrs.value ?? "",
  checked: Boolean(attrs.checked),
  disabled: Boolean(attrs.disabled),
  hidden: Boolean(attrs.hidden),
  style: {},
  textContent: text,
  classList: { contains: (c) => (attrs.class || "").split(/\s+/).includes(c) },
  getAttribute: (k) => (k in attrs ? String(attrs[k]) : null),
  closest: () => null,
  contains: (target) => children.includes(target),
  querySelector: (sel) => {
    if (sel === "pre.req-template-text") {
      return children.find((c) => c.tagName === "PRE") || null;
    }
    return null;
  },
  querySelectorAll: (sel) => {
    if (sel.includes(".result-box")) {
      return children.filter((c) => c.classList.contains("result-box") && !c.hidden);
    }
    if (sel.includes("input, select, textarea")) {
      return children.filter((c) => ["INPUT", "SELECT", "TEXTAREA"].includes(c.tagName));
    }
    if (sel.includes("p,")) {
      return children.filter((c) => ["P", "H3", "H4", "LI"].includes(c.tagName));
    }
    return [];
  },
});

const preText = "Linha 1\n\nLinha 2\nLinha 3";
const reqPre = makeEl("pre", { class: "req-template-text" }, preText);
const reqHeading = makeEl("p", {}, "Título do requerimento");
const reqBox = makeEl(
  "div",
  { id: "result-requerimentos", class: "result-box" },
  `${reqHeading.textContent}\n${preText}`,
  [reqHeading, reqPre],
);
const reqPanel = makeEl("section", { id: "panel-requerimentos" }, "", [reqBox]);
const summary = buildPanelPlainTextSummary({
  panelEl: reqPanel,
  tool: { title: "Requerimentos" },
  competencia: "2026-10",
  legalNotice: "Aviso teste.",
});

const medUf = makeEl("select", { id: "med-uf", value: "MG" });
const medQuery = makeEl("input", {
  id: "med-consulta",
  type: "text",
  value: "losartana",
  "data-no-persist": "true",
});
const cmedPreco = makeEl("input", { id: "cmed-preco", type: "text", value: "24,90" });
const cmedUf = makeEl("select", {
  id: "cmed-uf",
  value: "MG",
  "data-report-ignore": "true",
});
const buscaP = makeEl("p", {}, "Losartana: gratuito na Farmácia Popular");
const buscaBox = makeEl(
  "div",
  { id: "result-med-busca", class: "result-box" },
  buscaP.textContent,
  [buscaP],
);
const auditP = makeEl("p", {}, "Preço cobrado acima do teto PMC");
const auditBox = makeEl(
  "div",
  { id: "result-cmed-audit", class: "result-box" },
  auditP.textContent,
  [auditP],
);
const medPanel = makeEl("section", { id: "panel-medicamentos" }, "", [
  medUf,
  medQuery,
  cmedPreco,
  cmedUf,
  buscaBox,
  auditBox,
]);
const medScope = resolveReportScope(medPanel, { id: "form-cmed-audit" });
const medFields = collectPanelFieldValues(medPanel, { activeForm: { id: "form-cmed-audit" } });
const medLines = collectActiveResultLines(medPanel, { activeForm: { id: "form-cmed-audit" } });

console.log(JSON.stringify({
  summary,
  medScopeIsPanel: medScope.scope === medPanel,
  medFields,
  medLines,
}));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", report_script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    rep: dict[str, Any] = json.loads(proc.stdout)
    assert "--- Minuta pronta ---\nLinha 1\n\nLinha 2\nLinha 3" in rep["summary"]
    assert rep["medScopeIsPanel"] is True
    assert rep["medFields"] == {"med-uf": "MG", "cmed-preco": "24,90"}
    assert "Losartana: gratuito na Farmácia Popular" in rep["medLines"]
    assert "Preço cobrado acima do teto PMC" in rep["medLines"]

    # 3. Verificações pontuais de hooks em app.js / index.html
    assert 'target === "falta-sus" && payload.pcdt_slug' in app_js
    assert 'if (outcome.status === "not_found")' in app_js
    assert "const collapseCards = res.checklists.length > 1;" in app_js
    assert 'document.getElementById("cmed-manual-details")' in app_js
    assert 'id="ans-prazos-seg-hint"' in html_src
    assert "compareDecimalStrings(valRaw, procRaw)" in app_js
    assert "A data informada está no futuro" in app_js
    assert "if (!emissaoVal && !vigenciaVal && !slugVal)" in app_js
    assert 'label: "Exames do PCDT"' in app_js
    assert "const regLabel =" in app_js
    assert '"derivado_cannabis_rdc660"' in app_js
    assert '"substancia_controlada_344"' in app_js
    assert "Port. 344 + RDC 81" in app_js
    assert "const aduLabel =" in app_js


def test_v091_copy_a11y_pr4() -> None:
    if shutil.which("node") is None:
        pytest.skip("node não disponível")

    import subprocess

    from saude_br.paciente.models import GerarRequerimentoInput
    from saude_br.paciente.requerimentos import gerar_requerimento_administrativo

    params_json = (ROOT / "web" / "data" / "params.json").read_text(encoding="utf-8")
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    catalog_js = (ROOT / "web" / "js" / "catalog.js").read_text(encoding="utf-8")

    # 1. Zero marcador interno WBS 5.2 no TOML exportado
    assert "WBS 5.2" not in params_json

    # 2. appendNormativeNote delega para formatNormativeNoteText
    assert "const display = formatNormativeNoteText(text);" in app_js

    # 3. Paridade Python <-> JS de requerimentos exclusivos do SUS e TFD (≥ 50 km)
    py_falta = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="falta_medicamento_sus")
    )
    py_tfd = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="solicitacao_tfd")
    )
    assert "[UNIDADE DE SAÚDE]" in py_falta.texto_modelo
    assert "[OPERADORA OU UNIDADE DE SAÚDE]" not in py_falta.texto_modelo
    assert "[UNIDADE DE SAÚDE]" in py_tfd.texto_modelo
    assert "[OPERADORA OU UNIDADE DE SAÚDE]" not in py_tfd.texto_modelo
    assert "(≥ 50 km)" in py_tfd.texto_modelo

    js_req = _run_node(
        """
import { readFileSync } from "node:fs";
import { gerarRequerimentoAdministrativo } from "./web/js/paciente.js";
const input = JSON.parse(readFileSync(0, "utf-8"));
const falta = gerarRequerimentoAdministrativo({ tipo_modelo: "falta_medicamento_sus" }, input.p);
const tfd = gerarRequerimentoAdministrativo({ tipo_modelo: "solicitacao_tfd" }, input.p);
console.log(JSON.stringify({ falta, tfd }));
""",
        {"p": json.loads(params_json)},
    )
    assert js_req["falta"]["texto_modelo"] == py_falta.texto_modelo
    assert js_req["falta"]["destinatario_sugerido"] == py_falta.destinatario_sugerido
    assert js_req["falta"]["placeholders_utilizados"] == list(py_falta.placeholders_utilizados)
    assert js_req["tfd"]["texto_modelo"] == py_tfd.texto_modelo
    assert js_req["tfd"]["placeholders_utilizados"] == list(py_tfd.placeholders_utilizados)

    # 4. #vac-grupo oculto acessível com formatação cidadã e validação em report.js
    vac_script = r"""
import {
  VALID_VAC_GRUPOS,
  collectFormattedPanelParameters,
  hydratePanelFields,
} from "./web/js/report.js";

const ctrl = {
  id: "vac-grupo",
  tagName: "INPUT",
  type: "hidden",
  value: "adulto",
  disabled: false,
  hidden: false,
  style: {},
  getAttribute: (k) => (k === "aria-label" ? "Público-alvo do calendário" : null),
  closest: () => null,
};
globalThis.document = {
  getElementById: (id) => (id === "vac-grupo" ? ctrl : null),
};
const panel = {
  contains: (el) => el === ctrl,
  querySelector: () => null,
  querySelectorAll: () => [ctrl],
};
const restoredBad = hydratePanelFields(panel, { "vac-grupo": "invalido" });
const restoredOk = hydratePanelFields(panel, { "vac-grupo": "gestante" });
const formatted = collectFormattedPanelParameters(panel);
console.log(
  JSON.stringify({
    size: VALID_VAC_GRUPOS.size,
    restoredBad,
    restoredOk,
    ctrlValue: ctrl.value,
    formatted,
  }),
);
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", vac_script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    vac_res: dict[str, Any] = json.loads(proc.stdout)
    assert vac_res["size"] == 6
    assert vac_res["restoredBad"] == 0
    assert vac_res["restoredOk"] == 1
    assert vac_res["ctrlValue"] == "gestante"
    assert vac_res["formatted"] == [
        {"id": "vac-grupo", "label": "Público-alvo do calendário", "value": "Gestante"}
    ]

    # 5. Kickers suavizados no Hub (mantendo "2211" nos <details> técnicos)
    assert "CADOP · IDSS · IGR · NIP" not in html_src
    assert "CADOP · IDSS · IGR · NIP" not in catalog_js
    assert "Registro ANS · Notas e reclamações" in html_src
    assert "Registro ANS · Notas e reclamações" in catalog_js
    assert "SA/SH/SP" not in html_src.split('id="hub-view"')[1].split("</section>")[0]
    assert "SA/SH/SP" not in catalog_js
    assert "2211" in html_src


def test_ecobr_v0210_sync_and_kpi_share_sub_wiring() -> None:
    eco_data = json.loads(
        (ROOT / "web" / "vendor" / "ecobr" / "ecosystem.json").read_text(encoding="utf-8")
    )
    sites_by_id = {s["id"]: s for s in eco_data["sites"]}
    assert "campo" in sites_by_id
    assert sites_by_id["campo"]["name"] == "campo-br"
    assert sites_by_id["saude"]["modulesCount"] == 32
    assert sites_by_id["saude"]["mcpToolsCount"] == 30

    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'class: "ans-kpi-sub", "data-share-sub": "true"' in app_js
    assert 'class: "cesta-kpi-card kpi-box"' in app_js
    assert 'class: "cesta-kpi-label", "data-share-label": "true"' in app_js
    assert 'class: "cesta-kpi-value", "data-share-value": "true"' in app_js
    assert 'class: "cesta-kpi-sub", "data-share-sub": "true"' in app_js


def test_decompress_gzip_json_strict_utf8_and_cap() -> None:
    import gzip

    valid_gz = list(gzip.compress(b'{"ok": true}'))
    invalid_utf8_gz = list(gzip.compress(b'{"bad": "\xff\xfe"}'))
    script = r"""
import assert from "node:assert/strict";
import fs from "node:fs";
import { decompressGzipJson } from "./web/js/core.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const ok = await decompressGzipJson(new Uint8Array(input.valid_gz));
assert.deepEqual(ok, { ok: true });

await assert.rejects(
  () => decompressGzipJson(new Uint8Array(input.invalid_utf8_gz)),
  TypeError,
);
await assert.rejects(
  () => decompressGzipJson(new Uint8Array(input.valid_gz), { maxDecompressedBytes: 4 }),
  /excedeu limite seguro/,
);
console.log(JSON.stringify({ ok: true }));
"""
    res = _run_node(script, {"valid_gz": valid_gz, "invalid_utf8_gz": invalid_utf8_gz})
    assert res == {"ok": True}


def test_python_js_parity_cnes_endereco_completo_e_link_mapa() -> None:
    from saude_br.cnes import CnesUnidadeItem, build_mapa_url, montar_endereco_completo

    shard: dict[str, Any] = {
        "uf": "AC",
        "municipios": ["", "CRUZEIRO DO SUL"],
        "bairros": ["", "CENTRO", "VILA  SÃO\tJOSÉ"],
        "tipos": ["UBS", "UPA"],
        "rows": [
            [
                "1",
                "UBS COORD",
                1,
                "02",
                0,
                "120040",
                0,
                1,
                "RUA A, 1",
                "69900000",
                "68",
                -9.97,
                -67.81,
            ],
            [
                "2",
                "UPA SEM COORD",
                2,
                "73",
                1,
                "120020",
                1,
                2,
                "AV. D'ÁVILA (KM 3)!*~",
                "69980-000",
                "",
                None,
                None,
            ],
            ["3", "UBS SEM NADA", 1, "02", 0, "120040", 0, 0, "", "0", "", None, None],
            ["4", "UBS SO CEP", 1, "02", 0, "120040", 0, 0, " ", "69.900-100", "", None, None],
            ["5", "UBS EQUADOR", 1, "02", 0, "120040", 0, 0, "R\u00a0B", "", "", -0.00001, -50.0],
        ],
    }
    helper_cases: list[dict[str, Any]] = [
        {
            "nome_fantasia": "CAPS 😀 Ação",
            "endereco": "\n RUA\u2003X  , 5 ",
            "bairro": " B ",
            "municipio": "RIO BRANCO",
            "uf": "AC",
            "cep_unidade": "69.900-000",
            "latitude": None,
            "longitude": None,
        },
        {
            "nome_fantasia": "X",
            "endereco": "",
            "bairro": "CENTRO",
            "municipio": "",
            "uf": "AC",
            "cep_unidade": "123",
            "latitude": None,
            "longitude": None,
        },
        {
            "nome_fantasia": "Y",
            "endereco": "R 1",
            "bairro": "",
            "municipio": "",
            "uf": "",
            "cep_unidade": "",
            "latitude": -0.0,
            "longitude": -60.1,
        },
        {
            "nome_fantasia": "Z",
            "endereco": "R 1",
            "bairro": "",
            "municipio": "M",
            "uf": "",
            "cep_unidade": "",
            "latitude": 1.5e-07,
            "longitude": -33.123456789,
        },
    ]
    script = r"""
import fs from "node:fs";
import {
  buildMapaUrl,
  buscarUnidadesSusCnes,
  formatCnesUnidadeResumo,
  formatTelefoneCnes,
  formatarCepCnes,
  montarEnderecoCompleto,
} from "./web/js/cnes.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const res = buscarUnidadesSusCnes({ uf: "AC", limite: 50 }, input.shard, {});
const helpers = input.helperCases.map((u) => ({
  endereco_completo: montarEnderecoCompleto(u),
  link_mapa: buildMapaUrl(u),
}));
const phones = Object.fromEntries(input.phones.map((p) => [p, formatTelefoneCnes(p)]));
const resumo = formatCnesUnidadeResumo(res.unidades.find((u) => u.co_cnes === "1"), {
  tipoLabel: "UBS",
});
const resumoGuards = input.mapaCases.map((link_mapa) =>
  formatCnesUnidadeResumo({
    co_cnes: "1",
    nome_fantasia: "UBS X",
    endereco_completo: "",
    telefone_unidade: "",
    link_mapa,
  }),
);
process.stdout.write(JSON.stringify({
  unidades: res.unidades.map((u) => ({
    co_cnes: u.co_cnes,
    endereco_completo: u.endereco_completo,
    link_mapa: u.link_mapa,
  })),
  helpers,
  phones,
  resumo,
  resumoGuards,
  cep: [formatarCepCnes(null), formatarCepCnes("\uFF11\uFF12\uFF13\uFF14\uFF15\uFF16\uFF17\uFF18")],
  nonObject: [buildMapaUrl(null), montarEnderecoCompleto("x")],
}));
"""
    phones = [
        "(68) 3322-3000",
        "6833223000",
        "068 3322 3000",
        "+55 68 99988-7766",
        "68999887766",
        "3322-3000",
        "999887766",
        "0800 123 4567",
        "08001234567",
        "(00) 3322-3000",
        "6812345678",
        "3322-3000 / 3322-3001",
        "3322-3000 R 12",
        "3322-3000 ramal 12",
        "3322-3000/01",
        "3322-3000 / 01",
        "(68) 9998-7766 ramal 1",
        "3322-3000, 3322-3001",
        "3322-3000; 01",
        "  ",
        "ramal 12",
        "+55 068 3322-3000",
        "+55 068 99988-7766",
        "055 3322-3000",
        "55 055 3322-3000",
        "(23) 3322-3000",
        "(25) 99988-7766",
        "(36) 3322-3000",
        "(52) 3322-3000",
        "(56) 3322-3000",
        "(72) 3322-3000",
        "(76) 3322-3000",
        "(78) 3322-3000",
        "99999999999",
        "0000000000",
        "(11) 99999-9999",
        "(11) 2222-2222",
        "0800 000 0000",
        "99999999",
        "999999999",
        "3322-3000 - 01",
        "3322-3000 -01",
        "3322-3000- 01",
        "3322-3000--01",
        "3322-3000-01",
        "(68) 3322-3000 - 12",
        "(68) 3322-3000-12",
        "+11 3322-3000",
        "+55 0800 123 4567",
        "+55 0300 123 4567",
        "+55 0500 123 4567",
        "+55 0900 123 4567",
        "+55 11 3322-3000",
        "+551133223000",
        "+5511987654321",
        "+5508001234567",
        "55 0800 123 4567",
        "11-3322-3000-",
        "-11-3322-3000",
        "(11) 90000-0000",
        "(11) 91111-1111",
        "90000-0000",
        "91111-1111",
        "(11)5239 - 2641",
        "11 5239 - 2600",
        "(11) 95239 - 2641",
        "5239 - 2641",
        "(11) 3322-3000 - 1234",
        "3322-3000 - 1234",
        "11 - 5239 - 2600",
        "(11) 5239 - 2641 - 01",
    ]
    mapa_cases = [
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81",
        "https://www.google.com/maps/search/?api=1&query=RUA%20A%20%26%20B",
        "javascript:alert(1)",
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81\r\nInjected",
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81&extra=1",
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81#frag",
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81#",
        "https://www.google.com/maps/search/?api=1&query=",
        "https://www.google.com/maps/search/?api=1&query=%20",
        "https://www.google.com/maps/search/?api=1&query=+",
        "https://www.google.com/maps/search/?api=1&query=%09",
        " https://www.google.com/maps/search/?api=1&query=-9.97,-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81 ",
        "https://www.google.com/maps/search/?api=1&query=-9.97\x00-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\x1f-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\x7f-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97%0d%0a-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97%0D%0A-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97%00-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97%1f-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97%7F-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\x85-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\u2028-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\u2029-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\u202e-67.81",
        "https://www.google.com/maps/search/?api=1&query=-9.97\u200b-67.81",
    ]
    js = _run_node(
        script,
        {"shard": shard, "helperCases": helper_cases, "phones": phones, "mapaCases": mapa_cases},
    )

    py = buscar_unidades_sus_cnes(CnesUnidadesInput(uf="AC", limite=50), shard_data=shard)
    assert js["unidades"] == [
        {"co_cnes": u.co_cnes, "endereco_completo": u.endereco_completo, "link_mapa": u.link_mapa}
        for u in py.unidades
    ]
    by_cnes = {u["co_cnes"]: u for u in js["unidades"]}
    assert by_cnes["1"]["link_mapa"].endswith("query=-9.97,-67.81")
    assert by_cnes["2"]["endereco_completo"] == (
        "AV. D'ÁVILA (KM 3)!*~, VILA SÃO JOSÉ, CRUZEIRO DO SUL - AC, CEP 69980-000"
    )
    assert by_cnes["3"] == {"co_cnes": "3", "endereco_completo": "", "link_mapa": None}
    assert by_cnes["4"]["endereco_completo"] == "AC, CEP 69900-100"
    assert by_cnes["5"]["link_mapa"].endswith("query=-0.00001,-50")

    base: dict[str, Any] = {
        "co_cnes": "1",
        "categoria": "ubs",
        "tp_unidade": "02",
        "descricao_tipo": "UBS",
        "codigo_ibge": "120040",
        "telefone_unidade": "",
    }
    py_helpers: list[dict[str, Any]] = []
    for case in helper_cases:
        item = CnesUnidadeItem.model_validate({**base, **case})
        py_helpers.append(
            {"endereco_completo": montar_endereco_completo(item), "link_mapa": build_mapa_url(item)}
        )
    assert js["helpers"] == py_helpers
    assert js["helpers"][2]["link_mapa"].endswith("query=0,-60.1")
    assert js["helpers"][3]["link_mapa"].endswith("query=0.00000015,-33.123456789")

    # Telefone: normalização só de exibição (JS); `tel:` apenas quando discável com DDD.
    ph = js["phones"]
    assert ph["(68) 3322-3000"] == {"texto": "(68) 3322-3000", "tel": "tel:+556833223000"}
    assert ph["6833223000"] == ph["(68) 3322-3000"]
    assert ph["068 3322 3000"] == ph["(68) 3322-3000"]
    assert ph["+55 68 99988-7766"] == {"texto": "(68) 99988-7766", "tel": "tel:+5568999887766"}
    assert ph["68999887766"] == ph["+55 68 99988-7766"]
    assert ph["3322-3000"] == {"texto": "3322-3000", "tel": None}
    assert ph["999887766"] == {"texto": "99988-7766", "tel": None}
    assert ph["0800 123 4567"] == {"texto": "0800 123 4567", "tel": "tel:08001234567"}
    assert ph["08001234567"] == ph["0800 123 4567"]
    assert ph["(00) 3322-3000"] == {"texto": "(00) 3322-3000", "tel": None}
    assert ph["6812345678"] == {"texto": "6812345678", "tel": None}
    assert ph["3322-3000 / 3322-3001"] == {"texto": "3322-3000 / 3322-3001", "tel": None}
    for bad in (
        "3322-3000 R 12",
        "3322-3000 ramal 12",
        "3322-3000/01",
        "3322-3000 / 01",
        "(68) 9998-7766 ramal 1",
        "3322-3000, 3322-3001",
        "3322-3000; 01",
    ):
        assert ph[bad] == {"texto": bad, "tel": None}
    assert ph["  "] == {"texto": "", "tel": None}
    assert ph["ramal 12"] == {"texto": "ramal 12", "tel": None}
    assert ph["+55 068 3322-3000"] == {"texto": "(68) 3322-3000", "tel": "tel:+556833223000"}
    assert ph["+55 068 99988-7766"] == {"texto": "(68) 99988-7766", "tel": "tel:+5568999887766"}
    assert ph["055 3322-3000"] == {"texto": "(55) 3322-3000", "tel": "tel:+555533223000"}
    assert ph["55 055 3322-3000"] == {"texto": "(55) 3322-3000", "tel": "tel:+555533223000"}
    for invalid_phone in (
        "(23) 3322-3000",
        "(25) 99988-7766",
        "(36) 3322-3000",
        "(52) 3322-3000",
        "(56) 3322-3000",
        "(72) 3322-3000",
        "(76) 3322-3000",
        "(78) 3322-3000",
        "99999999999",
        "0000000000",
        "(11) 99999-9999",
        "(11) 2222-2222",
        "0800 000 0000",
        "99999999",
        "999999999",
        "3322-3000 - 01",
        "3322-3000 -01",
        "3322-3000- 01",
        "3322-3000--01",
        "3322-3000-01",
        "(68) 3322-3000 - 12",
        "(68) 3322-3000-12",
        "+11 3322-3000",
        "+55 0800 123 4567",
        "+55 0300 123 4567",
        "+55 0500 123 4567",
        "+55 0900 123 4567",
        "+5508001234567",
        "55 0800 123 4567",
        "11-3322-3000-",
        "-11-3322-3000",
        "(11) 90000-0000",
        "(11) 91111-1111",
        "90000-0000",
        "91111-1111",
        "(11) 3322-3000 - 1234",
        "3322-3000 - 1234",
        "11 - 5239 - 2600",
        "(11) 5239 - 2641 - 01",
    ):
        assert ph[invalid_phone]["tel"] is None, f"Deveria rejeitar tel: para {invalid_phone!r}"
    assert ph["+55 11 3322-3000"] == {"texto": "(11) 3322-3000", "tel": "tel:+551133223000"}
    assert ph["+551133223000"] == {"texto": "(11) 3322-3000", "tel": "tel:+551133223000"}
    assert ph["+5511987654321"] == {"texto": "(11) 98765-4321", "tel": "tel:+5511987654321"}
    assert ph["(11)5239 - 2641"] == {"texto": "(11) 5239-2641", "tel": "tel:+551152392641"}
    assert ph["11 5239 - 2600"] == {"texto": "(11) 5239-2600", "tel": "tel:+551152392600"}
    assert ph["(11) 95239 - 2641"] == {"texto": "(11) 95239-2641", "tel": "tel:+5511952392641"}
    assert ph["5239 - 2641"] == {"texto": "5239-2641", "tel": None}

    assert js["resumo"] == (
        "UBS COORD (UBS) — RUA A, 1, CENTRO, AC, CEP 69900-000 — Tel.: 68 — "
        "Mapa: https://www.google.com/maps/search/?api=1&query=-9.97,-67.81 — CNES 1"
    )
    assert (
        "Mapa: https://www.google.com/maps/search/?api=1&query=-9.97,-67.81"
        in js["resumoGuards"][0]
    )
    assert (
        "Mapa: https://www.google.com/maps/search/?api=1&query=RUA%20A%20%26%20B"
        in js["resumoGuards"][1]
    )
    for bad_resumo in js["resumoGuards"][2:]:
        assert "Mapa:" not in bad_resumo, f"Deveria omitir Mapa inseguro: {bad_resumo!r}"
        assert "\r" not in bad_resumo and "\n" not in bad_resumo
    assert js["cep"] == ["", ""]
    assert js["nonObject"] == [None, ""]


def test_cnes_ui_render_endereco_contato_mapa_e_resumo() -> None:
    app_js = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function safeCnesMapaUrl(" not in app_js
    assert "sanitizeMapaUrl" in app_js
    render_src = app_js[
        app_js.index("function cnesTipoLabel(") : app_js.index("function wireCnes(")
    ]
    run_src = app_js[
        app_js.index("const runCnesSearch = async") : app_js.index("const cnesReactive =")
    ]
    # Colunas novas; "Habilitações"/"Município" saem da tabela (badges + endereço completo).
    assert '["Unidade", "Endereço", "Contato", "Mapa", "CNES"]' in render_src
    assert '"Habilitações", "Município"' not in app_js
    assert "Coordenadas 0,01°" not in run_src
    assert "renderCnesUnidades(out, res.unidades)" in run_src

    script = r"""
import fs from "node:fs";
import {
  buscarUnidadesSusCnes,
  formatCnesUnidadeResumo,
  formatTelefoneCnes,
  sanitizeMapaUrl,
} from "./web/js/cnes.js";
import { collectActiveResultLines, buildPanelPlainTextSummary } from "./web/js/report.js";

const input = JSON.parse(fs.readFileSync(0, "utf8"));
class FakeNode {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.childNodes = [];
    this._text = "";
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
  appendChild(c) { this.childNodes.push(c); return c; }
  set textContent(v) { this._text = String(v); this.childNodes = []; }
  get textContent() { return this._text + this.childNodes.map((c) => c.textContent).join(""); }
  walk(fn) { fn(this); for (const c of this.childNodes) c.walk(fn); }
  querySelectorAll(sel) {
    const m = /^\[([a-z-]+)\]$/.exec(sel);
    const out = [];
    this.walk((n) => { if (n !== this && m && n.getAttribute(m[1]) !== null) out.push(n); });
    return out;
  }
}
class FakeTextNode {
  constructor(text) { this.textContent = String(text); }
  walk(fn) { fn(this); }
  getAttribute() { return null; }
}
const el = (tag, attrs = {}, text = null) => {
  const n = new FakeNode(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) n.setAttribute(k, v);
  }
  if (text !== null) n.textContent = text;
  return n;
};
const fakeDocument = { createTextNode: (t) => new FakeTextNode(t) };
const formatEnumLabel = (kind, v) => `${kind}:${v}`;
const { renderCnesUnidades } = new Function(
  "el",
  "document",
  "formatEnumLabel",
  "sanitizeMapaUrl",
  "formatTelefoneCnes",
  "formatCnesUnidadeResumo",
  `${input.renderSrc}\nreturn { renderCnesUnidades };`,
)(
  el,
  fakeDocument,
  formatEnumLabel,
  sanitizeMapaUrl,
  formatTelefoneCnes,
  formatCnesUnidadeResumo,
);

const res = buscarUnidadesSusCnes({ uf: "AC", limite: 50 }, input.shard, {});
// Defesa em profundidade: links fora do padrão esperado nunca viram <a>.
const baseMapa = "https://www.google.com/maps/search/?api=1&query=-9.97,-67.81";
res.unidades.push(
  { ...res.unidades[0], co_cnes: "9", link_mapa: "javascript:alert(1)" },
  { ...res.unidades[0], co_cnes: "10", link_mapa: `${baseMapa}\r\nX` },
  { ...res.unidades[0], co_cnes: "11", link_mapa: `${baseMapa}&evil=1` },
  { ...res.unidades[0], co_cnes: "12", link_mapa: `${baseMapa}#frag` },
);
const out = new FakeNode("div");
renderCnesUnidades(out, res.unidades);

const links = [];
out.walk((n) => { if (n.tagName === "A") links.push({ ...n.attrs, text: n.textContent }); });
const tableAttrs = [];
out.walk((n) => { if (n.tagName === "TABLE") tableAttrs.push({ ...n.attrs }); });
const rows = [];
out.walk((n) => {
  if (n.tagName === "TR") rows.push(n.childNodes.map((td) => td.textContent));
});
const containers = out.childNodes.map((c) => ({ ...c.attrs }));
const inner = out.childNodes[0].childNodes.map((c) => ({ ...c.attrs }));

const box = {
  hidden: false,
  classList: { contains: (c) => c === "result-box" },
  parentElement: null,
  querySelector: () => null,
  querySelectorAll: (sel) => (sel === "[data-cnes-resumo]" ? out.querySelectorAll(sel) : []),
  textContent: "3 unidade(s) SUS encontrada(s)",
};
const panel = {
  id: "panel-unidades-sus",
  contains: () => true,
  querySelectorAll: (sel) => (sel.includes(".result-box") ? [box] : []),
  querySelector: () => null,
};
const lines = collectActiveResultLines(panel);
const summary = buildPanelPlainTextSummary({
  panelEl: panel,
  tool: { title: "Unidades SUS" },
  competencia: "2026-12",
  legalNotice: "Aviso.",
});

// Protege override maxResults em report.js: título + KPI/notas (>= 3 linhas) + 20 unidades
// ultrapassam o teto padrão de 22 linhas em report-core.js:341.
const out20 = new FakeNode("div");
const unidades20 = Array.from({ length: 20 }, (_, i) => ({
  ...res.unidades[0],
  co_cnes: String(100 + i),
  nome_fantasia: `UBS LOTE ${i + 1}`,
}));
renderCnesUnidades(out20, unidades20);
const header20 = [
  "20 unidade(s) SUS encontrada(s)",
  "UF: AC · Base da UF carregada",
  "Encontradas: 20 · Todas exibidas",
  "Consulte horários na unidade.",
].map((text) => ({
  tagName: "P",
  textContent: text,
  getAttribute: () => null,
  closest: () => null,
  querySelector: () => null,
}));
const box20 = {
  hidden: false,
  classList: { contains: (c) => c === "result-box" },
  parentElement: null,
  querySelector: () => null,
  querySelectorAll: (sel) =>
    sel === "[data-cnes-resumo]" ? out20.querySelectorAll(sel) : sel.includes("p") ? header20 : [],
  textContent: "",
};
const panel20 = {
  id: "panel-unidades-sus",
  contains: () => true,
  querySelectorAll: (sel) => (sel.includes(".result-box") ? [box20] : []),
  querySelector: () => null,
};
const lines20 = collectActiveResultLines(panel20);
const summary20 = buildPanelPlainTextSummary({
  panelEl: panel20,
  tool: { title: "Unidades SUS" },
  competencia: "2026-12",
  legalNotice: "Aviso.",
});
const runScenario = async ({ shardData, uf = "AC", habilitacao = "todas", busca = "" }) => {
  const kpisCaptured = [];
  const renderedOut = new FakeNode("div");
  const runtime = {
    cnesShards: shardData ? { [uf]: shardData } : {},
    cnesManifest: { has_habilitacoes: true, ufs: shardData ? { [uf]: {} } : {} },
    cnesBaseUrl: "./data/cnes",
    paramsBundle: {},
  };
  const fn = new Function(
    "out",
    "ufSel",
    "catSel",
    "habSel",
    "munEl",
    "buscaEl",
    "chipGroup",
    "shouldNotifyReasonGlobal",
    "clearAndShow",
    "el",
    "ensureManifestLoaded",
    "runtime",
    "loadCnesUf",
    "populateMunicipiosDatalist",
    "buscarUnidadesSusCnes",
    "isCnesHabilitacoesMissing",
    "appendAlertBanner",
    "formatCnesResumoUi",
    "formatPacienteText",
    "formatEnumLabel",
    "appendAnsKpiGrid",
    "renderCnesUnidades",
    "renderError",
    `${input.runSrc}\nreturn runCnesSearch;`,
  )(
    renderedOut,
    { value: uf },
    { value: "todas" },
    { value: habilitacao },
    { value: "" },
    { value: busca },
    { sync: () => {} },
    () => false,
    () => {},
    el,
    async () => {},
    runtime,
    async () => null,
    () => {},
    buscarUnidadesSusCnes,
    () => false,
    () => {},
    (s) => s,
    (s) => s,
    formatEnumLabel,
    (_out, items) => kpisCaptured.push(...items),
    () => {},
    (_out, err) => { throw err; },
  );
  await fn({ reason: "submit" });
  const texts = [];
  renderedOut.walk((n) => {
    if (n.tagName === "P") texts.push(n.textContent);
  });
  return { kpis: kpisCaptured, texts };
};
const shardWithMun = {
  uf: "AC",
  municipios: ["RIO BRANCO"],
  bairros: ["CENTRO"],
  tipos: ["UBS"],
  rows: [["1", "UBS A", 1, "02", 0, "120040", 0, 0, "RUA A", "69900000", "", null, null]],
};
const shard25 = {
  uf: "AC",
  municipios: ["RIO BRANCO"],
  bairros: ["CENTRO"],
  tipos: ["UBS"],
  rows: Array.from({ length: 25 }, (_, i) => [
    String(i + 1), `UBS ${i + 1}`, 1, "02", 0, "120040", 0, 0, "RUA A", "69900000", "", null, null,
  ]),
};
const shardEmpty = {
  uf: "AC",
  municipios: [],
  bairros: [],
  tipos: [],
  rows: [],
};
const shardMissingMun = {
  uf: "AC",
  bairros: ["CENTRO"],
  tipos: ["UBS"],
  rows: [["1", "UBS A", 1, "02", 0, "120040", 0, 0, "RUA A", "69900000", "", null, null]],
};
const shardBlankMun = {
  uf: "AC",
  municipios: ["   "],
  bairros: ["CENTRO"],
  tipos: ["UBS"],
  rows: [["1", "UBS A", 1, "02", 0, "120040", 0, 0, "RUA A", "69900000", "", null, null]],
};
const cardBadges = [];
out.walk((n) => {
  if (n.getAttribute && n.getAttribute("class") === "cnes-hab-badges") {
    cardBadges.push(n.textContent);
  }
});
const runBranches = {
  zero: await runScenario({ shardData: shardWithMun, busca: "INEXISTENTE" }),
  some: await runScenario({ shardData: shardWithMun }),
  many: await runScenario({ shardData: shard25 }),
  rowsNoMun: await runScenario({ shardData: input.shard }),
  rowsMissingMun: await runScenario({ shardData: shardMissingMun }),
  rowsBlankMun: await runScenario({ shardData: shardBlankMun }),
  rowsWithMun: await runScenario({ shardData: shardWithMun }),
  emptyNoMun: await runScenario({ shardData: shardEmpty }),
};
process.stdout.write(
  JSON.stringify({
    links,
    tableAttrs,
    rows,
    cardBadges,
    containers,
    inner,
    lines,
    lines20,
    summary,
    summary20,
    runBranches,
  }),
);
"""
    shard: dict[str, Any] = {
        "uf": "AC",
        "municipios": [""],
        "bairros": ["", "CENTRO"],
        "tipos": ["UBS", "UPA"],
        "rows": [
            [
                "1",
                "UBS A",
                1,
                "02",
                0,
                "120040",
                0,
                1,
                "RUA A, 1",
                "69900000",
                "(68) 3322-3000",
                -9.97,
                -67.81,
                9,
            ],
            ["2", "UPA B", 2, "73", 1, "120040", 0, 0, "AV B, 2", "", "3322-3001", None, None],
            ["3", "UBS C", 1, "02", 0, "120040", 0, 0, "", "", "", None, None],
        ],
    }
    js = _run_node(script, {"renderSrc": render_src, "runSrc": run_src, "shard": shard})

    assert js["containers"] == [{"class": "cnes-results"}]
    assert js["inner"][0]["class"] == "cnes-desktop-table"
    assert js["inner"][1]["class"] == "catalog-card-list cnes-card-list"
    assert all(c["data-share-skip"] == "true" for c in js["inner"])
    styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    assert "container-type: inline-size" in styles
    assert "@container (max-width: 719px)" in styles
    assert '.cnes-action-link[href^="https://www.google.com/maps/search/"]::after' in styles
    assert re.search(
        r'\.cnes-card-actions\s+\.cnes-action-link\[href\^="tel:"\]\s*\{\s*display:\s*none;\s*\}',
        styles,
    )
    assert js["tableAttrs"] == [
        {"class": "cnes-unidades-table", "aria-label": "Unidades SUS encontradas"}
    ]
    assert js["rows"][0] == ["Unidade", "Endereço", "Contato", "Mapa", "CNES"]
    by_cnes = {row[4]: row for row in js["rows"][1:]}
    row_a = by_cnes["1"]
    assert row_a[0] == "UBS A UBS cnes_habilitacao:cacon_unacon cnes_habilitacao:crie"
    assert "cnes_habilitacao:cacon_unacon cnes_habilitacao:crie" in js["cardBadges"]
    assert row_a[1] == "RUA A, 1, CENTRO, AC, CEP 69900-000"
    assert row_a[2] == "(68) 3322-3000"
    assert row_a[3] == "Ver no mapa ↗"
    # Município vazio (snapshot antigo) não aparece como "-" nem quebra o endereço.
    assert " - AC" not in row_a[1]
    assert by_cnes["2"][2] == "3322-3001"  # sem DDD: texto puro, sem tel:
    assert by_cnes["3"][1:4] == ["Endereço não informado", "Não informado", "Sem localização"]
    for bad_cnes in ("9", "10", "11", "12"):
        assert by_cnes[bad_cnes][3] == "Sem localização"

    mapa = [link for link in js["links"] if link["href"].startswith("https://www.google.com/")]
    assert len(mapa) == 4  # UBS A + UPA B, tabela e cartão
    for link in mapa:
        assert link["target"] == "_blank"
        assert link["rel"] == "noopener noreferrer"
        assert link["referrerpolicy"] == "no-referrer"
        assert "abre em nova aba" in link["aria-label"]
        assert link["aria-label"].startswith(link["text"].replace(" ↗", ""))
    tel = [link for link in js["links"] if link["href"].startswith("tel:")]
    assert {link["href"] for link in tel} == {"tel:+556833223000"}
    assert {link["text"] for link in tel} == {"(68) 3322-3000", "Ligar"}
    assert not any("javascript:" in link["href"] for link in js["links"])

    resumo_a = (
        "UBS A (UBS) — RUA A, 1, CENTRO, AC, CEP 69900-000 — Tel.: (68) 3322-3000 — "
        "Mapa: https://www.google.com/maps/search/?api=1&query=-9.97,-67.81 — CNES 1"
    )
    assert resumo_a in js["lines"]
    assert any(
        line.startswith("UPA B (UPA) — AV B, 2, AC — Tel.: 3322-3001 — Mapa: ")
        for line in js["lines"]
    )
    assert "UBS C (UBS) — CNES 3" in js["lines"]
    assert not any("javascript:" in line for line in js["lines"])
    assert f"• {resumo_a}" in js["summary"]
    assert len(js["lines20"]) >= 23
    for idx in range(1, 21):
        assert f"UBS LOTE {idx} (UBS)" in js["summary20"]

    rb = js["runBranches"]
    assert rb["zero"]["kpis"][1]["sub"] == "Nenhuma listada"
    assert rb["zero"]["kpis"][1]["tone"] == "warn"
    assert rb["some"]["kpis"][1]["sub"] == "Todas exibidas"
    assert rb["some"]["kpis"][1]["tone"] == "ok"
    assert rb["many"]["kpis"][1]["sub"] == "Exibindo as 20 primeiras"
    assert rb["many"]["kpis"][1]["tone"] == "ok"
    note_mun = "não inclui os nomes dos municípios"
    assert any(note_mun in t for t in rb["rowsNoMun"]["texts"])
    assert any(note_mun in t for t in rb["rowsMissingMun"]["texts"])
    assert any(note_mun in t for t in rb["rowsBlankMun"]["texts"])
    assert not any(note_mun in t for t in rb["rowsWithMun"]["texts"])
    assert not any(note_mun in t for t in rb["emptyNoMun"]["texts"])
