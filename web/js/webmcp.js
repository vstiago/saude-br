/**
 * Adaptador WebMCP (`navigator.modelContext`) expondo as 13 ferramentas read-only
 * determinísticas do saude-br diretamente no navegador, com proteção estrita de privacidade.
 */

import {
  DEFAULT_READONLY_ANNOTATIONS,
  getModelContext,
  registerWebMcpToolsBatchAsync,
  wrapSafeToolExecute,
} from "../vendor/ecobr/webmcp-core.js";
import {
  auditarReajustePlanoSaude,
  avaliarCarenciasEPortabilidadeAns,
  avaliarPrazosECoberturaAns,
  consultarRolAnsTuss,
  loadRolAns,
} from "./ans.js";
import { buscarUnidadesSusCnes, loadCnesUf } from "./cnes.js";
import { ALLOWED_NON_PII_KEYS, assertZeroPii } from "./core.js";
import {
  auditarPrecoCmed,
  consultarMedicamentoUnificado,
  ensureMedsShardsForQuery,
} from "./medicamentos.js";
import { avaliarDireitosPaciente } from "./paciente.js";
import {
  avaliarAcessoRenameEFaltaSus,
  avaliarFarmaciaPopular,
  buscarFarmaciasCredenciadasPfpb,
  consultarChecklistLmePcdt,
  loadPfpbShard,
} from "./sus.js";
import { consultarCalendarioVacinalPni } from "./vacinas.js";

export function containsPiiInInput(value, seen = new Set()) {
  try {
    assertZeroPii(value, "entrada", seen);
    return null;
  } catch (err) {
    return err instanceof Error ? err.message : String(err);
  }
}

function wrapToolExecute(fn) {
  const safeExec = wrapSafeToolExecute(
    async (input = {}) => {
      const safeInput = input && typeof input === "object" ? input : {};
      const payload =
        safeInput.entrada && typeof safeInput.entrada === "object" ? safeInput.entrada : safeInput;
      return fn(payload);
    },
    {
      returnEnvelope: true,
      throwOnPii: false,
      piiOptions: { allowedKeys: ALLOWED_NON_PII_KEYS },
    },
  );
  return async (input = {}, ctx = {}) => {
    if (ctx?.signal?.aborted) {
      return { ok: false, error: "Execução cancelada." };
    }
    const piiReason = containsPiiInInput(input);
    if (piiReason) {
      return { ok: false, error: piiReason };
    }
    return safeExec(input, ctx);
  };
}

export function buildWebMcpTools(runtime) {
  const getParams = () => {
    if (!runtime?.paramsBundle) {
      throw new Error("Parâmetros normativos ainda não carregados.");
    }
    return runtime.paramsBundle;
  };

  const specs = [
    {
      name: "consultar_medicamento_unificado",
      description:
        "Cruza ANVISA, CMED (PMC/PMVG por UF/ICMS), RENAME (CBAF/CESAF/CEAF) e Farmácia Popular (41 itens gratuitos). Não fornece diagnóstico nem posologia.",
      inputSchema: {
        type: "object",
        required: ["consulta"],
        properties: {
          consulta: { type: "string", description: "Nome comercial ou princípio ativo." },
          uf: { type: "string", description: "Sigla da UF para alíquota modal ICMS." },
          limite: { type: "integer", minimum: 1, maximum: 30 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const limite = Math.min(30, Math.max(1, Number(input.limite ?? 10)));
        await ensureMedsShardsForQuery(runtime, input.consulta, limite);
        return consultarMedicamentoUnificado(
          input,
          getParams(),
          runtime?.medsIndex || [],
          runtime?.medsShards || {},
        );
      }),
    },
    {
      name: "auditar_preco_cmed",
      description:
        "Compara preço cobrado em farmácia com o teto legal CMED (PMC por UF/ICMS ou PMVG) em aritmética exata.",
      inputSchema: {
        type: "object",
        required: ["consulta", "preco_cobrado"],
        properties: {
          consulta: { type: "string" },
          uf: { type: "string" },
          preco_cobrado: { type: ["string", "number"] },
          compra_publica_pmvg: { type: "boolean" },
          pmc_teto_override: { type: ["string", "number"] },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const hasOverride =
          input.pmc_teto_override !== undefined &&
          input.pmc_teto_override !== null &&
          String(input.pmc_teto_override).trim() !== "";
        if (!hasOverride) {
          await ensureMedsShardsForQuery(runtime, input.consulta, 1);
        }
        return auditarPrecoCmed(
          input,
          getParams(),
          runtime?.medsIndex || [],
          runtime?.medsShards || {},
        );
      }),
    },
    {
      name: "buscar_unidades_sus_cnes",
      description:
        "Localiza unidades SUS no CNES (UBS, UPA 24h, CAPS, CEO, Farmácia SUS) por UF, município, IBGE ou raio aproximado (0,01°).",
      inputSchema: {
        type: "object",
        required: ["uf"],
        properties: {
          uf: { type: "string" },
          categoria: { type: "string" },
          municipio: { type: "string" },
          codigo_ibge: { type: "string" },
          busca_nome: { type: "string" },
          latitude: { type: "number" },
          longitude: { type: "number" },
          raio_km: { type: "number" },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const uf = String(input.uf || "").trim().toUpperCase();
        let shard = runtime?.cnesShards?.[uf] || null;
        if (!shard && runtime?.cnesManifest?.ufs?.[uf]) {
          shard = await loadCnesUf(uf, runtime.cnesManifest, {
            baseUrl: runtime.cnesBaseUrl || "./data/cnes",
          });
          if (runtime.cnesShards) runtime.cnesShards[uf] = shard;
        }
        return buscarUnidadesSusCnes(input, shard, getParams());
      }),
    },
    {
      name: "avaliar_farmacia_popular",
      description:
        "Avalia elegibilidade aos 41 itens gratuitos do Farmácia Popular, Dignidade Menstrual, validade de receita (180/365 dias) e procuração.",
      inputSchema: {
        type: "object",
        properties: {
          indicacao_clinica: { type: "string" },
          idade: { type: "integer" },
          cpf_regular: { type: "boolean" },
          possui_receita_valida: { type: "boolean" },
          origem_receita: { type: "string" },
          dias_desde_emissao_receita: { type: "integer" },
          pcd_com_laudo: { type: "boolean" },
          retirada_por_terceiro: { type: "boolean" },
          possui_procuracao_ou_responsavel_legal: { type: "boolean" },
          pessoa_que_menstrua: { type: "boolean" },
          cadunico_ativo: { type: "boolean" },
          renda_familiar_total: { type: ["string", "number"] },
          numero_membros_familia: { type: "integer" },
          estudante_rede_publica: { type: "boolean" },
          situacao_rua: { type: "boolean" },
          possui_autorizacao_meu_sus: { type: "boolean" },
          dias_desde_emissao_autorizacao: { type: "integer" },
        },
      },
      execute: wrapToolExecute((input) => avaliarFarmaciaPopular(input, getParams())),
    },
    {
      name: "buscar_farmacias_credenciadas_pfpb",
      description:
        "Localiza drogarias e farmácias privadas credenciadas no Aqui Tem Farmácia Popular por UF e município (Zero-PII).",
      inputSchema: {
        type: "object",
        required: ["uf"],
        properties: {
          uf: { type: "string" },
          municipio: { type: "string" },
          busca_nome: { type: "string" },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const uf = String(input.uf || "").trim().toUpperCase();
        if (uf && !runtime?.pfpbShards?.[uf] && runtime?.pfpbManifest?.ufs?.[uf]) {
          runtime.pfpbShards[uf] = await loadPfpbShard(uf, runtime.pfpbManifest, {
            baseUrl: runtime.pfpbBaseUrl,
          });
        }
        return buscarFarmaciasCredenciadasPfpb(
          input,
          uf ? runtime?.pfpbShards?.[uf] || null : null,
          getParams(),
        );
      }),
    },
    {
      name: "avaliar_acesso_rename_e_falta_sus",
      description:
        "Roteia retirada de medicamentos no SUS (CBAF/CESAF/CEAF/LME), Lei da Oncologia 30/60d e orientações diante de falta ou negativa (OuvSUS 136 e STF Temas 1.234/6/500).",
      inputSchema: {
        type: "object",
        properties: {
          componente_suspeito: { type: "string" },
          grupo_ceaf: { type: "string" },
          consta_na_rename: { type: "boolean" },
          possui_registro_anvisa: { type: "boolean" },
          possui_prescricao_dcb: { type: "boolean" },
          possui_lme_preenchido: { type: "boolean" },
          dias_desde_emissao_lme: { type: "integer" },
          possui_exames_pcdt: { type: "boolean" },
          possui_tcle: { type: "boolean" },
          houve_falta_ou_negativa: { type: "boolean" },
          possui_negativa_escrita: { type: "boolean" },
          custo_anual_estimado: { type: ["string", "number"] },
          renda_familiar_sm: { type: ["string", "number"] },
          tratamento_oncologico: { type: "boolean" },
          pcdt_slug: { type: "string" },
        },
      },
      execute: wrapToolExecute((input) => avaliarAcessoRenameEFaltaSus(input, getParams())),
    },
    {
      name: "consultar_checklist_lme_pcdt",
      description:
        "Consulta checklists estritamente administrativos de documentos e exames (LME/TCLE) para abertura ou renovação no CEAF/Alto Custo em 12 PCDTs oficiais do MS/CONITEC.",
      inputSchema: {
        type: "object",
        properties: {
          pcdt_slug: { type: "string" },
          consulta: { type: "string" },
          tipo_solicitacao: { type: "string", enum: ["abertura", "renovacao"] },
        },
      },
      execute: wrapToolExecute((input) => consultarChecklistLmePcdt(input, getParams())),
    },
    {
      name: "auditar_reajuste_plano_saude",
      description:
        "Audita reajuste anual de plano individual/familiar (teto ANS 5,11% 2026/2027), faixas etárias (RN 563 / Tema 1.016 STJ) e vedação após 60 anos.",
      inputSchema: {
        type: "object",
        required: ["percentual_aplicado"],
        properties: {
          tipo_plano: { type: "string" },
          periodo_referencia: { type: "string" },
          percentual_aplicado: { type: ["string", "number"] },
          vidas_no_contrato: { type: "integer" },
          contrato_anterior_2004: { type: "boolean" },
          idade_beneficiario: { type: "integer" },
          reajuste_por_idade_aplicado: { type: "boolean" },
          valor_primeira_faixa: { type: ["string", "number"] },
          valor_setima_faixa: { type: ["string", "number"] },
          valor_decima_faixa: { type: ["string", "number"] },
        },
      },
      execute: wrapToolExecute((input) => auditarReajustePlanoSaude(input, getParams())),
    },
    {
      name: "avaliar_prazos_e_cobertura_ans",
      description:
        "Audita prazos máximos de atendimento (RN 566), prazos de resposta a negativa (RN 623) e 5 critérios cumulativos extra-rol do STF (ADI 7.265).",
      inputSchema: {
        type: "object",
        properties: {
          categoria_atendimento: { type: "string" },
          tipo_demanda: { type: "string" },
          dias_uteis_espera: { type: "integer" },
          dias_uteis_sem_resposta_operadora: { type: "integer" },
          plano_segmentacao_compativel: { type: "boolean" },
          carencia_cumprida: { type: "boolean" },
          prescricao_profissional_habilitado: { type: "boolean" },
          sem_negativa_expressa_ou_par_ans: { type: "boolean" },
          sem_alternativa_adequada_no_rol: { type: "boolean" },
          evidencia_cientifica_alto_nivel: { type: "boolean" },
          registro_anvisa: { type: "boolean" },
          codigo_tuss_ou_procedimento: { type: "string" },
          segmentacao_plano: {
            type: "string",
            enum: ["nao_informada", "AMB", "HCO", "HSO", "OD", "REF", "PAC"],
          },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (input.codigo_tuss_ou_procedimento && !runtime?.rolAnsData && runtime?.rolAnsManifest) {
          runtime.rolAnsData = await loadRolAns(runtime.rolAnsManifest, {
            baseUrl: runtime.rolAnsBaseUrl,
          });
        }
        return avaliarPrazosECoberturaAns(
          input,
          getParams(),
          null,
          null,
          runtime?.rolAnsData || null,
        );
      }),
    },
    {
      name: "consultar_rol_ans_tuss",
      description:
        "Pesquisa offline por nome ou código TUSS no Rol de Procedimentos ANS (segmentações e DUT).",
      inputSchema: {
        type: "object",
        required: ["consulta"],
        properties: {
          consulta: { type: "string" },
          segmentacao: {
            type: "string",
            enum: ["todas", "AMB", "HCO", "HSO", "OD", "REF", "PAC"],
          },
          apenas_com_dut: { type: "boolean" },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (!runtime?.rolAnsData && runtime?.rolAnsManifest) {
          runtime.rolAnsData = await loadRolAns(runtime.rolAnsManifest, {
            baseUrl: runtime.rolAnsBaseUrl,
          });
        }
        return consultarRolAnsTuss(input, runtime?.rolAnsData || null, getParams());
      }),
    },
    {
      name: "avaliar_carencias_e_portabilidade_ans",
      description:
        "Verifica tetos legais de carência (Lei 9.656/98) e elegibilidade à portabilidade sem nova carência (RN 438 e RN 585).",
      inputSchema: {
        type: "object",
        properties: {
          modo: { type: "string" },
          tipo_procedimento_carencia: { type: "string" },
          horas_desde_contratacao: { type: "integer" },
          dias_desde_contratacao: { type: "integer" },
          descredenciamento_hospital_rn585: { type: "boolean" },
          perda_vinculo_ou_extincao: { type: "boolean" },
          primeira_portabilidade: { type: "boolean" },
          anos_no_plano_origem: { type: "number" },
          dias_desde_descredenciamento: { type: "integer" },
          dias_desde_ciencia_perda_vinculo: { type: "integer" },
          cumpriu_cpt: { type: "boolean" },
          ampliou_cobertura_na_anterior: { type: "boolean" },
          plano_ativo_e_adimplente: { type: "boolean" },
          pos_1999_ou_adaptado: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarCarenciasEPortabilidadeAns(input, getParams())),
    },
    {
      name: "consultar_calendario_vacinal_pni",
      description:
        "Lista vacinas oficiais do Calendário Nacional PNI/MS 2026 por grupo (criança, adolescente, adulto, idoso, gestante, povos indígenas) e gera .ics anônimo opcional.",
      inputSchema: {
        type: "object",
        properties: {
          grupo: { type: "string" },
          gerar_ics: { type: "boolean" },
          ano_referencia: { type: "integer" },
          mes_referencia: { type: "integer" },
        },
      },
      execute: wrapToolExecute((input) => consultarCalendarioVacinalPni(input, getParams())),
    },
    {
      name: "avaliar_direitos_paciente",
      description:
        "Avalia prazos legais da oncologia (30 dias diagnóstico / 60 dias tratamento no SUS) e direito a acompanhante (Lei 14.737/2023, parto, ECA, Pessoa Idosa e LBI).",
      inputSchema: {
        type: "object",
        properties: {
          modo: { type: "string" },
          etapa_oncologia: { type: "string" },
          dias_corridos_espera: { type: "integer", minimum: 0, maximum: 3650 },
          data_solicitacao_ou_laudo: { type: "string" },
          rede_atendimento: { type: "string" },
          perfil_acompanhante: { type: "string" },
          tipo_servico: { type: "string" },
          envolve_sedacao_ou_rebaixamento: { type: "boolean" },
          ambiente_restrito_centro_cirurgico_uti: { type: "boolean" },
          houve_recusa_unidade: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarDireitosPaciente(input, getParams())),
    },
  ];

  return specs.map((spec) => ({
    ...spec,
    annotations: DEFAULT_READONLY_ANNOTATIONS,
  }));
}

export async function registerSaudeBrWebMcp(runtime, modelContextOverride = null) {
  const mc = modelContextOverride || getModelContext();
  if (!mc) return false;
  const tools = buildWebMcpTools(runtime);
  const res = await registerWebMcpToolsBatchAsync(tools, {
    modelContext: mc,
    wrapExecute: false,
  });
  return res.registeredCount;
}
