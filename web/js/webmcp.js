/**
 * Adaptador WebMCP (`navigator.modelContext`) expondo as 30 ferramentas read-only
 * determinísticas do saude-br diretamente no navegador, com proteção estrita de privacidade.
 */

import {
  DEFAULT_READONLY_ANNOTATIONS,
  getModelContext,
  registerWebMcpToolsBatchAsync,
  wrapSafeToolExecute,
} from "../vendor/ecobr/webmcp-core.js";
import {
  auditarFaixasEtariasAns,
  auditarReajustePlanoSaude,
  avaliarCarenciasEPortabilidadeAns,
  avaliarManutencaoRescisaoAns,
  avaliarPrazosECoberturaAns,
  avaliarReembolsoEDescredenciamentoAns,
  avaliarRnEUrgenciaCarenciaAns,
  consultarOperadoraAns,
  consultarRolAnsTuss,
  loadOperadorasAns,
  loadRolAns,
} from "./ans.js";
import { buscarUnidadesSusCnes, loadCnesUf } from "./cnes.js";
import { ALLOWED_NON_PII_KEYS, assertZeroPii } from "./core.js";
import {
  auditarPrecoCmed,
  avaliarImportacaoExcepcionalPf,
  consultarMedicamentoUnificado,
  ensureMedsShardsForQuery,
  planejarCestaMedicamentos,
  validarReceitaAdministrativa,
} from "./medicamentos.js";
import {
  avaliarAcessoProntuario,
  avaliarDireitosDoacaoSangueMedula,
  avaliarDireitosPaciente,
  avaliarFilaRegulacaoSus,
  avaliarGestanteERaps,
  gerarRequerimentoAdministrativo,
} from "./paciente.js";
import {
  avaliarAcessoRenameEFaltaSus,
  avaliarFarmaciaPopular,
  avaliarTfdSus,
  buscarFarmaciasCredenciadasPfpb,
  calcularCalendarioLmeCeaf,
  consultarChecklistLmePcdt,
  consultarConitecPcdts,
  consultarOpmSigtap,
  loadConitecPcdts,
  loadOpmSigtap,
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

function todayIsoLocal() {
  const now = new Date();
  const y = String(now.getFullYear());
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

const WEBMCP_VALID_UFS = [
  "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
  "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
  "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
];

async function ensureManifestForKey(runtime, loader, key) {
  const fn = typeof loader === "function" ? loader : runtime?.ensureManifestLoaded;
  if (typeof fn !== "function") return;
  try {
    await fn(key);
  } catch {
    // Segue com fallback quando o manifesto estiver indisponível offline.
  }
}

export function buildWebMcpTools(runtime, options = {}) {
  const manifestLoader = options?.ensureManifestLoaded;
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
        additionalProperties: false,
        required: ["consulta"],
        properties: {
          consulta: {
            type: "string",
            minLength: 2,
            maxLength: 120,
            description: "Nome comercial ou princípio ativo.",
          },
          uf: {
            type: "string",
            minLength: 2,
            maxLength: 2,
            description: "Sigla da UF para alíquota modal ICMS.",
          },
          limite: { type: "integer", minimum: 1, maximum: 30 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const limite = Math.min(30, Math.max(1, Number(input.limite ?? 10)));
        if (!runtime?.medsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "meds");
        }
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
        additionalProperties: false,
        required: ["consulta", "preco_cobrado"],
        properties: {
          consulta: { type: "string", minLength: 2, maxLength: 120 },
          uf: { type: "string", minLength: 2, maxLength: 2 },
          preco_cobrado: { type: ["string", "number"], exclusiveMinimum: 0 },
          compra_publica_pmvg: { type: "boolean" },
          pmc_teto_override: { type: ["string", "number"], exclusiveMinimum: 0 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const hasOverride =
          input.pmc_teto_override !== undefined &&
          input.pmc_teto_override !== null &&
          String(input.pmc_teto_override).trim() !== "";
        if (!hasOverride) {
          if (!runtime?.medsManifest) {
            await ensureManifestForKey(runtime, manifestLoader, "meds");
          }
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
        "Localiza unidades SUS no CNES (UBS, UPA 24h, CAPS, CEO, CACON/UNACON, CER, Hemocentro, CRIE) por UF, município, IBGE, habilitação ou raio aproximado (0,01°).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          uf: { type: "string", minLength: 2, maxLength: 2 },
          codigo_ibge: { type: "string", pattern: "^\\d{6,7}$" },
          municipio: { type: "string", minLength: 2, maxLength: 80 },
          categoria: {
            type: "string",
            enum: [
              "todas",
              "ubs",
              "upa",
              "caps",
              "ceo",
              "farmacia_sus",
              "policlinica",
              "hospital",
              "pronto_socorro",
              "unidade_mista",
              "hemocentro",
              "clinica_especializada",
              "servico_habilitado",
            ],
          },
          habilitacao: {
            type: "string",
            enum: ["todas", "cacon_unacon", "cer", "hemocentro", "crie"],
            description:
              "Filtro de habilitação SUS (nota: 'cer' cobre códigos 2208-2211, incluindo Oficina Ortopédica).",
          },
          busca_nome: { type: "string", minLength: 2, maxLength: 80 },
          latitude: { type: "number", minimum: -34.5, maximum: 6 },
          longitude: { type: "number", minimum: -74.5, maximum: -32 },
          raio_km: { type: "number", exclusiveMinimum: 0, maximum: 100 },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const uf = String(input.uf || "").trim().toUpperCase();
        if (uf && !runtime?.cnesManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "cnes");
        }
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
        additionalProperties: false,
        properties: {
          tipo_solicitacao: {
            type: "string",
            enum: [
              "medicamento_continuo",
              "diabetes_dcv_dapagliflozina",
              "anticoncepcional",
              "fralda_geriatrica",
              "dignidade_menstrual",
            ],
          },
          indicacao_clinica: {
            type: "string",
            enum: [
              "hipertensao",
              "diabetes",
              "diabetes_dcv",
              "asma",
              "osteoporose",
              "dislipidemia",
              "rinite",
              "parkinson",
              "glaucoma",
              "anticoncepcao",
              "incontinencia_fraldas",
              "dignidade_menstrual",
              "outra_fora_elenco",
            ],
          },
          idade: { type: "integer", minimum: 0, maximum: 120 },
          cpf_regular: { type: "boolean" },
          possui_receita_valida: { type: "boolean" },
          origem_receita: { type: "string", enum: ["sus", "particular", "sem_receita"] },
          dias_desde_emissao_receita: { type: "integer", minimum: 0, maximum: 1000 },
          pcd_com_laudo: { type: "boolean" },
          retirada_por_terceiro: { type: "boolean" },
          possui_procuracao_ou_responsavel_legal: { type: "boolean" },
          pessoa_que_menstrua: { type: "boolean" },
          cadunico_ativo: { type: "boolean" },
          renda_familiar_total: { type: ["string", "number"], minimum: 0 },
          numero_membros_familia: { type: "integer", minimum: 1, maximum: 30 },
          estudante_rede_publica: { type: "boolean" },
          situacao_rua: { type: "boolean" },
          possui_autorizacao_meu_sus: { type: "boolean" },
          dias_desde_emissao_autorizacao: { type: "integer", minimum: 0, maximum: 1000 },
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
        additionalProperties: false,
        required: ["uf"],
        properties: {
          uf: { type: "string", minLength: 2, maxLength: 2 },
          municipio: { type: "string", maxLength: 120 },
          busca_nome: { type: "string", maxLength: 120 },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const uf = String(input.uf || "").trim().toUpperCase();
        if (uf && !runtime?.pfpbManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "pfpb");
        }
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
        additionalProperties: false,
        properties: {
          componente_suspeito: {
            type: "string",
            enum: [
              "nao_sei",
              "cbaf_basico",
              "cesaf_estrategico",
              "ceaf_especializado",
              "oncologia_cacon_unacon",
              "hospitalar",
              "nao_incorporado",
            ],
          },
          grupo_ceaf: {
            type: "string",
            enum: ["nao_informado", "grupo_1a", "grupo_1b", "grupo_2", "grupo_3"],
          },
          consta_na_rename: { type: "boolean" },
          possui_registro_anvisa: { type: "boolean" },
          possui_prescricao_dcb: { type: "boolean" },
          possui_lme_preenchido: { type: "boolean" },
          dias_desde_emissao_lme: { type: "integer", minimum: 0, maximum: 1000 },
          possui_exames_pcdt: { type: "boolean" },
          possui_tcle: { type: "boolean" },
          houve_falta_ou_negativa: { type: "boolean" },
          possui_negativa_escrita: { type: "boolean" },
          custo_anual_estimado: { type: ["string", "number"], minimum: 0 },
          renda_familiar_sm: { type: ["string", "number"], minimum: 0 },
          tratamento_oncologico: { type: "boolean" },
          pcdt_slug: { type: "string", maxLength: 64 },
          tipo_solicitacao: { type: "string", enum: ["abertura", "renovacao"] },
          medicamento_ou_tecnologia: { type: "string", maxLength: 120 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        const med =
          typeof input.medicamento_ou_tecnologia === "string"
            ? input.medicamento_ou_tecnologia.trim()
            : "";
        const pcdtSlug = typeof input.pcdt_slug === "string" ? input.pcdt_slug.trim() : "";
        if ((med || pcdtSlug) && !runtime?.conitecPcdtsData && !runtime?.conitecPcdtsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "conitec-pcdts");
        }
        if ((med || pcdtSlug) && !runtime?.conitecPcdtsData && runtime?.conitecPcdtsManifest) {
          runtime.conitecPcdtsData = await loadConitecPcdts(runtime.conitecPcdtsManifest, {
            baseUrl: runtime.conitecPcdtsBaseUrl || "./data/conitec/",
          });
        }
        return avaliarAcessoRenameEFaltaSus(
          input,
          getParams(),
          null,
          null,
          runtime?.conitecPcdtsData || null,
        );
      }),
    },
    {
      name: "consultar_checklist_lme_pcdt",
      description:
        "Consulta checklists estritamente administrativos de documentos e exames (LME/TCLE) para abertura ou renovação no CEAF/Alto Custo em 12 PCDTs oficiais do MS/CONITEC.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          pcdt_slug: { type: "string", maxLength: 64 },
          consulta: { type: "string", maxLength: 120 },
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
        additionalProperties: false,
        required: ["percentual_aplicado"],
        properties: {
          tipo_plano: {
            type: "string",
            enum: ["individual_familiar", "coletivo_empresarial", "coletivo_adesao"],
          },
          periodo_referencia: { type: "string", minLength: 9, maxLength: 9 },
          percentual_aplicado: { type: ["string", "number"], minimum: -20, maximum: 300 },
          vidas_no_contrato: { type: "integer", minimum: 1 },
          contrato_anterior_2004: { type: "boolean" },
          idade_beneficiario: { type: "integer", minimum: 0, maximum: 120 },
          reajuste_por_idade_aplicado: { type: "boolean" },
          valor_primeira_faixa: { type: ["string", "number"], exclusiveMinimum: 0 },
          valor_setima_faixa: { type: ["string", "number"], exclusiveMinimum: 0 },
          valor_decima_faixa: { type: ["string", "number"], exclusiveMinimum: 0 },
        },
      },
      execute: wrapToolExecute((input) => auditarReajustePlanoSaude(input, getParams())),
    },
    {
      name: "auditar_faixas_etarias_ans",
      description:
        "Audita tabela completa de 10 faixas (RN 563/2022) ou 7 faixas (CONSU nº 6/1998), razão 6x, regra geométrica (Tema 1.016 STJ) e vedação 60+.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["valores_faixas"],
        properties: {
          regime: { type: "string", enum: ["rn563_10_faixas", "consu6_7_faixas"] },
          valores_faixas: {
            type: "array",
            items: { type: ["string", "number"] },
          },
          faixa_atual_indice: { type: "integer" },
          idade_beneficiario: { type: "integer", minimum: 0, maximum: 120 },
          reajuste_por_idade_aplicado: { type: "boolean" },
          anos_no_plano_pre2004: { type: "integer", minimum: 0, maximum: 80 },
        },
      },
      execute: wrapToolExecute((input) => auditarFaixasEtariasAns(input, getParams())),
    },
    {
      name: "avaliar_prazos_e_cobertura_ans",
      description:
        "Audita prazos máximos de atendimento (RN 566), prazos de resposta a negativa (RN 623) e 5 critérios cumulativos extra-rol do STF (ADI 7.265).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          categoria_atendimento: {
            type: "string",
            enum: [
              "consulta_basica",
              "consulta_especialidade",
              "consulta_odontologica",
              "exames_diagnostico_terapia_ambulatorial",
              "hospital_dia",
              "internacao_eletiva",
              "laboratorio_analises_clinicas",
              "procedimento_alta_complexidade",
              "terapias_multidisciplinares",
              "urgencia_emergencia",
            ],
          },
          tipo_demanda: {
            type: "string",
            enum: ["prazo_atendimento", "negativa_cobertura_rol", "negativa_fora_do_rol"],
          },
          dias_uteis_espera: { type: "integer", minimum: 0, maximum: 365 },
          dias_uteis_sem_resposta_operadora: { type: "integer", minimum: 0, maximum: 365 },
          plano_segmentacao_compativel: { type: "boolean" },
          carencia_cumprida: { type: "boolean" },
          prescricao_profissional_habilitado: { type: "boolean" },
          sem_negativa_expressa_ou_par_ans: { type: "boolean" },
          sem_alternativa_adequada_no_rol: { type: "boolean" },
          evidencia_cientifica_alto_nivel: { type: "boolean" },
          registro_anvisa: { type: "boolean" },
          codigo_tuss_ou_procedimento: { type: "string", maxLength: 120 },
          segmentacao_plano: {
            type: "string",
            enum: ["nao_informada", "AMB", "HCO", "HSO", "OD", "REF", "PAC"],
          },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (input.codigo_tuss_ou_procedimento && !runtime?.rolAnsData && !runtime?.rolAnsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "rol-ans");
        }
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
        additionalProperties: false,
        required: ["consulta"],
        properties: {
          consulta: { type: "string", minLength: 2, maxLength: 120 },
          segmentacao: {
            type: "string",
            enum: ["todas", "AMB", "HCO", "HSO", "OD", "REF", "PAC"],
          },
          apenas_com_dut: { type: "boolean" },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (!runtime?.rolAnsData && !runtime?.rolAnsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "rol-ans");
        }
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
        additionalProperties: false,
        properties: {
          modo: { type: "string", enum: ["carencia", "portabilidade"] },
          tipo_procedimento_carencia: {
            type: "string",
            enum: [
              "urgencia_emergencia",
              "parto_a_termo",
              "geral_ambulatorial_hospitalar",
              "cpt_preexistente",
            ],
          },
          horas_desde_contratacao: { type: "integer", minimum: 0, maximum: 100000 },
          dias_desde_contratacao: { type: "integer", minimum: 0, maximum: 20000 },
          descredenciamento_hospital_rn585: { type: "boolean" },
          perda_vinculo_ou_extincao: { type: "boolean" },
          primeira_portabilidade: { type: "boolean" },
          anos_no_plano_origem: { type: ["string", "number"], minimum: 0, maximum: 80 },
          dias_desde_descredenciamento: { type: "integer", minimum: 0, maximum: 1000 },
          dias_desde_ciencia_perda_vinculo: { type: "integer", minimum: 0, maximum: 1000 },
          cumpriu_cpt: { type: "boolean" },
          ampliou_cobertura_na_anterior: { type: "boolean" },
          plano_ativo_e_adimplente: { type: "boolean" },
          pos_1999_ou_adaptado: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarCarenciasEPortabilidadeAns(input, getParams())),
    },
    {
      name: "avaliar_manutencao_rescisao_ans",
      description:
        "Avalia manutenção de demitido/aposentado (Lei 9.656/98 arts. 30–31 / RN 488), rescisão por inadimplência (RN 593 / STJ Tema 1.082) e cancelamento a pedido (RN 561).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          modo: {
            type: "string",
            enum: ["demitido_aposentado", "inadimplencia_rescisao", "cancelamento_pedido"],
          },
          tipo_desligamento: {
            type: "string",
            enum: [
              "demissao_sem_justa_causa",
              "demissao_justa_causa",
              "pedido_demissao",
              "aposentadoria",
            ],
          },
          meses_contribuicao_titular: { type: "integer", minimum: 0, maximum: 720 },
          contribuicao_apenas_coparticipacao_ou_franquia: { type: "boolean" },
          assume_pagamento_integral: { type: "boolean" },
          dias_desde_comunicacao_empregador: { type: "integer", minimum: 0, maximum: 3650 },
          houve_comunicacao_inequivoca: { type: "boolean" },
          admitido_novo_emprego_com_plano: { type: "boolean" },
          tipo_contrato_rescisao: {
            type: "string",
            enum: ["individual_familiar", "coletivo_adesao", "coletivo_empresarial"],
          },
          dias_inadimplencia_ultimos_12m: { type: "integer", minimum: 0, maximum: 365 },
          notificacao_previa_valida: { type: "boolean" },
          notificacao_ate_50_dia: { type: "boolean" },
          em_internacao_ou_tratamento_doenca_grave: { type: "boolean" },
          canal_solicitacao: { type: "string", enum: ["digital", "telefone", "presencial"] },
          operadora_emitiu_comprovante: { type: "boolean" },
          operadora_condicionou_a_quitacao: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarManutencaoRescisaoAns(input, getParams())),
    },
    {
      name: "avaliar_rn_e_urgencia_carencia_ans",
      description:
        "Verifica prazo de 30 dias para inclusão de recém-nascido/filho adotivo (Lei 9.656/98 art. 12, III/VII) e urgência/emergência em carência ou CPT (CONSU 13 / Súmula 597 STJ).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          modo: {
            type: "string",
            enum: ["inclusao_recem_nascido", "inclusao_filho_adotivo", "urgencia_em_carencia_cpt"],
          },
          data_evento_parto_ou_adocao: { type: "string", format: "date" },
          dias_desde_evento: { type: "integer", minimum: 0, maximum: 3650 },
          possui_segmentacao_hospitalar_obstetricia: { type: "boolean" },
          carencia_parto_titular_cumprida: { type: "boolean" },
          idade_filho_adotivo_anos: { type: "integer", minimum: 0, maximum: 17 },
          horas_desde_contratacao: { type: "integer", minimum: 0, maximum: 20000 },
          dias_desde_contratacao: { type: "integer", minimum: 0, maximum: 36500 },
          em_carencia_geral_ou_cpt: { type: "boolean" },
          motivo_urgencia: {
            type: "string",
            enum: ["acidente_pessoal", "complicacao_gestacional", "urgencia_emergencia_geral"],
          },
          possui_segmentacao_hospitalar: { type: "boolean" },
          operadora_limitou_12h_ou_negou: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarRnEUrgenciaCarenciaAns(input, getParams())),
    },
    {
      name: "avaliar_reembolso_descredenciamento_ans",
      description:
        "Audita reembolso (30d corridos / integral por indisponibilidade ou urgência), coparticipação/franquia (CONSU 8) e descredenciamento hospitalar (art. 17 / RN 585).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          modo: {
            type: "string",
            enum: ["reembolso", "coparticipacao_franquia", "descredenciamento_hospitalar"],
          },
          motivo_reembolso: {
            type: "string",
            enum: [
              "livre_escolha_contratual",
              "indisponibilidade_rede_rn566",
              "urgencia_emergencia_sem_rede",
            ],
          },
          valor_pago_brl: { type: ["string", "number"], exclusiveMinimum: 0 },
          valor_unidade_servico_brl: { type: ["string", "number"], exclusiveMinimum: 0 },
          multiplo_reembolso: { type: ["string", "number"], exclusiveMinimum: 0 },
          quantidade_us: { type: ["string", "number"], exclusiveMinimum: 0 },
          dias_corridos_desde_protocolo: { type: "integer", minimum: 0, maximum: 3650 },
          valor_procedimento_brl: { type: ["string", "number"], exclusiveMinimum: 0 },
          valor_coparticipacao_cobrado_brl: { type: ["string", "number"], minimum: 0 },
          possui_teto_contratual_claro: { type: "boolean" },
          internacao_cobranca_percentual: { type: "boolean" },
          dias_aviso_previo_operadora: { type: "integer", minimum: 0, maximum: 3650 },
          substituto_equivalente_informado: { type: "boolean" },
          substituto_mesmo_municipio_ou_limitrofe: { type: "boolean" },
          beneficiario_internado_no_hospital: { type: "boolean" },
          dias_desde_descredenciamento: { type: "integer", minimum: 0, maximum: 3650 },
        },
      },
      execute: wrapToolExecute((input) => avaliarReembolsoEDescredenciamentoAns(input, getParams())),
    },
    {
      name: "consultar_calendario_vacinal_pni",
      description:
        "Lista vacinas oficiais do Calendário Nacional PNI/MS 2026 por grupo (criança, adolescente, adulto, idoso, gestante, povos indígenas) e gera .ics anônimo opcional.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          grupo: {
            type: "string",
            enum: ["crianca", "adolescente", "adulto", "idoso", "gestante", "povos_indigenas"],
          },
          gerar_ics: { type: "boolean" },
          ano_referencia: { type: "integer", minimum: 2025, maximum: 2035 },
          mes_referencia: { type: "integer", minimum: 1, maximum: 12 },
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
        additionalProperties: false,
        properties: {
          modo: { type: "string", enum: ["oncologia_30_60", "direito_acompanhante"] },
          etapa_oncologia: {
            type: "string",
            enum: ["suspeita_diagnostico_30d", "pos_laudo_tratamento_60d"],
          },
          dias_corridos_espera: { type: "integer", minimum: 0, maximum: 3650 },
          data_solicitacao_ou_laudo: { type: "string", format: "date" },
          rede_atendimento: { type: "string", enum: ["sus", "plano_saude"] },
          perfil_acompanhante: {
            type: "string",
            enum: [
              "mulher_lei_14737",
              "gestante_parto_lei_11108",
              "crianca_adolescente_eca",
              "pessoa_idosa_60_mais",
              "pessoa_com_deficiencia_lbi",
            ],
          },
          tipo_servico: { type: "string", enum: ["sus_publico", "privado_conveniado"] },
          envolve_sedacao_ou_rebaixamento: { type: "boolean" },
          ambiente_restrito_centro_cirurgico_uti: { type: "boolean" },
          houve_recusa_unidade: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarDireitosPaciente(input, getParams())),
    },
    {
      name: "avaliar_tfd_sus",
      description:
        "Avalia elegibilidade administrativa ao Tratamento Fora de Domicílio — TFD no SUS (PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999: distância >= 50 km, vedação em região metropolitana, ajuda de custo, acompanhante e Lei nº 15.390/2026).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["distancia_km"],
        properties: {
          distancia_km: { type: ["string", "number"], minimum: 0, maximum: 10000 },
          deslocamento_regiao_metropolitana: { type: "boolean" },
          meios_tratamento_esgotados_municipio_origem: { type: "boolean" },
          atendimento_em_unidade_sus_ou_conveniada: { type: "boolean" },
          possui_agendamento_ou_referencia_sus: { type: "boolean" },
          necessita_pernoite: { type: "boolean" },
          necessita_acompanhante: { type: "boolean" },
          possui_justificativa_medica_acompanhante: { type: "boolean" },
          modal_transporte_indicado: { type: "string", enum: ["terrestre", "fluvial", "aereo"] },
        },
      },
      execute: wrapToolExecute((input) => avaliarTfdSus(input, getParams())),
    },
    {
      name: "validar_receita_administrativa",
      description:
        "Valida prazos administrativos, retenção de via, guarda na farmácia (Lista C5: 5 anos), assinatura digital ICP-Brasil e validade nacional (RDC ANVISA nº 471/2021, arts. 6º e 9º; Portaria SVS/MS nº 344/1998; RDC nº 11/2011; Lei nº 9.965/2000; RDC nº 58/2007 alterada pela RDC nº 689/2022; RDC nº 973/2025 e IN nº 360/2025; Lei nº 13.732/2018; Lei nº 14.063/2020 e PFPB), sem orientação posológica.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          tipo_receita: {
            type: "string",
            enum: [
              "simples",
              "antimicrobiano",
              "controle_especial_c1",
              "notificacao_b1_b2_azul",
              "notificacao_a_amarela",
              "retinoide_c2",
              "lista_c3",
              "lista_c5",
              "retencao_glp1",
              "farmacia_popular_geral",
              "farmacia_popular_anticoncepcional",
            ],
          },
          data_emissao: { type: "string", format: "date" },
          data_referencia: { type: "string" },
          dias_desde_emissao: { type: "integer", minimum: 0, maximum: 3650 },
          formato_receita: {
            type: "string",
            enum: ["fisica", "digital_icp_brasil", "digital_sem_icp_brasil"],
          },
          uso_em_outra_uf: { type: "boolean" },
          uso_prolongado_ou_anticonvulsivante: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => {
        const hasDate = input.data_emissao !== undefined && input.data_emissao !== null;
        let refDateIso = hasDate ? todayIsoLocal() : null;
        let cleanInput = input;
        if (input && typeof input === "object" && Object.hasOwn(input, "data_referencia")) {
          const rawRef = input.data_referencia;
          if (rawRef !== undefined && rawRef !== null) {
            refDateIso = rawRef;
          }
          cleanInput = Object.create(Object.getPrototypeOf(input));
          for (const key of Reflect.ownKeys(input)) {
            if (key !== "data_referencia") {
              Object.defineProperty(
                cleanInput,
                key,
                Object.getOwnPropertyDescriptor(input, key),
              );
            }
          }
        }
        return validarReceitaAdministrativa(cleanInput, getParams(), null, refDateIso);
      }),
    },
    {
      name: "calcular_calendario_lme_ceaf",
      description:
        "Calcula prazos administrativos do LME/CEAF (90 dias para protocolo, janela de renovação e fim de vigência em 6 meses) e gera arquivo .ics anônimo opcional.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          data_emissao_lme: { type: "string", format: "date" },
          data_inicio_vigencia: { type: "string", format: "date" },
          pcdt_slug: { type: "string", maxLength: 80 },
          gerar_ics: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => calcularCalendarioLmeCeaf(input, getParams())),
    },
    {
      name: "avaliar_acesso_prontuario",
      description:
        "Avalia direitos de guarda mínima (20 anos — Lei nº 13.787/2018, art. 6º), acesso ao prontuário (15 dias — LGPD art. 19, I e II; Resolução CFM nº 1.821/2007, arts. 7º e 8º; CEM — Resolução CFM nº 2.217/2018, arts. 88 e 89; Recomendação CFM nº 3/2014), sigilo e vedação de retenção por dívida.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          perfil_solicitante: {
            type: "string",
            enum: [
              "proprio_paciente",
              "representante_legal",
              "familiar_paciente_falecido",
              "terceiro_sem_procuracao",
            ],
          },
          tipo_servico: { type: "string", enum: ["sus_publico", "privado_clinica_hospital"] },
          anos_desde_ultimo_registro: { type: "integer", minimum: 0, maximum: 100 },
          dias_corridos_desde_pedido: { type: "integer", minimum: 0, maximum: 3650 },
          houve_recusa_ou_cobranca_abusiva: { type: "boolean" },
          retencao_por_inadimplencia: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarAcessoProntuario(input, getParams())),
    },
    {
      name: "avaliar_gestante_e_raps",
      description:
        "Informa direitos da gestante (Lei nº 11.634/2007, Rede Alyne / Portaria GM/MS nº 5.350/2024, Lei nº 14.721/2023, Lei nº 14.737/2023), 5 testes neonatais gratuitos (Lei nº 14.154/2021, Portaria SCTIE/MS nº 20/2014) e roteador administrativo RAPS/CAPS (Lei nº 10.216/2001 e PRC GM/MS nº 3/2017, Anexo V; zero triagem clínica).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          modo: { type: "string", enum: ["gestante_parto_neonatal", "saude_mental_raps"] },
          etapa_gestacao: {
            type: "string",
            enum: ["pre_natal", "vinculacao_maternidade", "parto_pos_parto", "triagem_neonatal"],
          },
          maternidade_vinculada_informada: { type: "boolean" },
          houve_recusa_vaga_ou_acompanhante: { type: "boolean" },
          publico_raps: {
            type: "string",
            enum: ["adulto_geral", "crianca_adolescente", "alcool_outras_drogas", "urgencia_crise"],
          },
          modalidade_internacao: {
            type: "string",
            enum: ["nenhuma_ambulatorial", "voluntaria", "involuntaria", "compulsoria"],
          },
          horas_desde_internacao_involuntaria: { type: "integer", minimum: 0, maximum: 8760 },
          comunicacao_mp_realizada: { type: "boolean" },
          unidade_exigiu_encaminhamento_caps: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => avaliarGestanteERaps(input, getParams())),
    },
    {
      name: "gerar_requerimento_administrativo",
      description:
        "Gera localmente 6 modelos de requerimento administrativo com placeholders neutros (negativa RN 623, NIP ANS, prontuário LGPD, falta de medicamento SUS, TFD e manutenção arts. 30–31), sem coletar dados pessoais.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["tipo_modelo"],
        properties: {
          tipo_modelo: {
            type: "string",
            enum: [
              "negativa_escrita_rn623",
              "nip_ans",
              "copia_prontuario_lgpd",
              "falta_medicamento_sus",
              "solicitacao_tfd",
              "manutencao_plano_arts_30_31",
            ],
          },
          incluir_checklist_anexos: { type: "boolean" },
        },
      },
      execute: wrapToolExecute((input) => gerarRequerimentoAdministrativo(input, getParams())),
    },
    {
      name: "consultar_operadora_ans",
      description:
        "Consulta offline indicadores públicos de operadoras ANS (CADOP, IDSS, IGR por 100 mil beneficiários e resolutividade NIP com competências separadas; aviso não comercial).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["consulta"],
        properties: {
          consulta: { type: "string", description: "Nome fantasia, razão social ou registro ANS." },
          uf: {
            type: "string",
            enum: [...WEBMCP_VALID_UFS],
            description: "Sigla oficial da UF (maiúsculas).",
          },
          situacao: { type: "string", enum: ["todas", "ativa", "cancelada"] },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (!runtime?.operadorasAnsData && !runtime?.operadorasAnsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "operadoras-ans");
        }
        if (!runtime?.operadorasAnsData && runtime?.operadorasAnsManifest) {
          runtime.operadorasAnsData = await loadOperadorasAns(runtime.operadorasAnsManifest, {
            baseUrl: runtime.operadorasAnsBaseUrl || "./data/ans/",
          });
        }
        return consultarOperadoraAns(input, {
          payload: runtime?.operadorasAnsData || null,
          paramsBundle: getParams(),
        });
      }),
    },
    {
      name: "planejar_cesta_medicamentos",
      description:
        "Planeja cesta anônima de medicamentos (1 a 25 itens) com projeção financeira exata em centavos, roteiro gratuito SUS/PFPB/genéricos e aviso de não substituição.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["itens", "uf"],
        properties: {
          itens: {
            type: "array",
            minItems: 1,
            maxItems: 25,
            items: {
              type: "object",
              additionalProperties: false,
              required: ["consulta", "caixas_por_mes"],
              properties: {
                consulta: { type: "string" },
                caixas_por_mes: { type: "integer", minimum: 1, maximum: 30 },
                preco_referencia_pago_brl: { type: ["string", "number"] },
              },
            },
          },
          uf: { type: "string", enum: [...WEBMCP_VALID_UFS] },
          meses_projecao: { type: "integer", minimum: 1, maximum: 24 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (Array.isArray(input.itens) && input.itens.length > 0) {
          if (!runtime?.medsManifest) {
            await ensureManifestForKey(runtime, manifestLoader, "meds");
          }
          for (const item of input.itens) {
            if (item && typeof item.consulta === "string") {
              await ensureMedsShardsForQuery(runtime, item.consulta, 10);
            }
          }
        }
        return planejarCestaMedicamentos(input, {
          paramsBundle: getParams(),
          indexItems: runtime?.medsIndex || null,
          shardByKey: runtime?.medsShards || null,
        });
      }),
    },
    {
      name: "avaliar_importacao_excepcional_pf",
      description:
        "Avalia regras burocráticas e aduaneiras de importação excepcional (RDC ANVISA nº 81/2008 Cap. XII, nº 488/2021 PJ, nº 660/2022 Cannabis, Portaria SVS/MS nº 344/1998 e Receita Federal / Fala.BR).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["categoria_produto", "modalidade_transporte"],
        properties: {
          categoria_produto: {
            type: "string",
            enum: [
              "medicamento_sem_registro",
              "substancia_controlada_344",
              "derivado_cannabis_rdc660",
            ],
          },
          modalidade_transporte: {
            type: "string",
            enum: ["remessa_expressa_ou_postal", "bagagem_acompanhada"],
          },
          valor_estimado_usd: { type: ["string", "number"] },
          destino_uso: {
            type: "string",
            enum: ["uso_proprio_ou_individual", "unidade_saude_pj"],
          },
          possui_prescricao_valida: { type: "boolean" },
          possui_autorizacao_anvisa: { type: "boolean" },
          data_emissao_autorizacao_cannabis: { type: "string" },
          data_referencia: { type: "string" },
          competencia: { type: "string" },
        },
      },
      execute: wrapToolExecute((input) => avaliarImportacaoExcepcionalPf(input, getParams())),
    },
    {
      name: "consultar_opm_sigtap",
      description:
        "Consulta procedimentos do Grupo 07 da Tabela SIGTAP (OPM), valores de referência federal SA/SH/SP e roteiro administrativo CER/Oficina Ortopédica.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["consulta"],
        properties: {
          consulta: { type: "string", minLength: 2, maxLength: 120 },
          subgrupo: { type: "string", enum: ["todos", "0701", "0702"] },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (!runtime?.opmSigtapData && !runtime?.opmSigtapManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "opm-sigtap");
        }
        if (!runtime?.opmSigtapData && runtime?.opmSigtapManifest) {
          runtime.opmSigtapData = await loadOpmSigtap(runtime.opmSigtapManifest, {
            baseUrl: runtime.opmSigtapBaseUrl || "./data/sigtap/",
          });
        }
        return consultarOpmSigtap(input, runtime?.opmSigtapData || null, getParams());
      }),
    },
    {
      name: "consultar_conitec_pcdts",
      description:
        "Consulta o índice oficial de PCDTs e recomendações CONITEC (portarias vigentes, status de incorporação e links oficiais gov.br).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["consulta"],
        properties: {
          consulta: { type: "string", minLength: 2, maxLength: 120 },
          status: {
            type: "string",
            enum: [
              "todos",
              "incorporado",
              "nao_incorporado",
              "em_analise",
              "excluido",
              "vigente",
            ],
          },
          tipo_documento: {
            type: "string",
            enum: [
              "todos",
              "pcdt",
              "ddt",
              "protocolo_uso",
              "diretriz",
              "recomendacao_tecnologia",
            ],
          },
          limite: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      execute: wrapToolExecute(async (input) => {
        if (!runtime?.conitecPcdtsData && !runtime?.conitecPcdtsManifest) {
          await ensureManifestForKey(runtime, manifestLoader, "conitec-pcdts");
        }
        if (!runtime?.conitecPcdtsData && runtime?.conitecPcdtsManifest) {
          runtime.conitecPcdtsData = await loadConitecPcdts(runtime.conitecPcdtsManifest, {
            baseUrl: runtime.conitecPcdtsBaseUrl || "./data/conitec/",
          });
        }
        return consultarConitecPcdts(input, runtime?.conitecPcdtsData || null, getParams());
      }),
    },
    {
      name: "avaliar_fila_regulacao_sus",
      description:
        "Calcula prazos legais de transparência em filas de regulação do SUS (LAI 20+10d, OuvSUS 136 30+30d), referência PMAE e alerta oncológico (30/60d).",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["tipo_demanda", "data_referencia"],
        properties: {
          competencia: { type: "string" },
          tipo_demanda: {
            type: "string",
            enum: [
              "consulta_especializada",
              "exame_diagnostico",
              "cirurgia_eletiva",
              "oncologia_suspeita_ou_confirmada",
            ],
          },
          data_solicitacao_fila: { type: "string" },
          data_protocolo_pedido_info: { type: "string" },
          canal_pedido: { type: "string", enum: ["nenhum", "lai_esic", "ouvsus_136"] },
          houve_prorrogacao_justificada: { type: "boolean" },
          data_referencia: { type: "string" },
        },
      },
      execute: wrapToolExecute((input) => avaliarFilaRegulacaoSus(input, getParams())),
    },
    {
      name: "avaliar_direitos_doacao_sangue_medula",
      description:
        "Consulta intervalos administrativos, limites anuais, folga remunerada (CLT art. 473 IV / Lei 8.112), cadastro REDOME e isenção em concursos (Lei 13.656/2018), sem triagem clínica.",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["categoria_intervalo", "idade_anos", "data_referencia"],
        properties: {
          competencia: { type: "string" },
          categoria_intervalo: { type: "string", enum: ["masculino", "feminino"] },
          idade_anos: { type: "integer", minimum: 0, maximum: 120 },
          ja_doou_sangue_antes: { type: "boolean" },
          data_ultima_doacao_sangue: { type: "string" },
          doacoes_sangue_ultimos_12_meses: { type: "integer", minimum: 0, maximum: 20 },
          vinculo_trabalhista: {
            type: "string",
            enum: ["clt", "servidor_federal", "outro_regime"],
          },
          ja_cadastrado_redome: { type: "boolean" },
          data_referencia: { type: "string" },
        },
      },
      execute: wrapToolExecute((input) => avaliarDireitosDoacaoSangueMedula(input, getParams())),
    },
  ];

  return specs.map((spec) => ({
    ...spec,
    annotations: DEFAULT_READONLY_ANNOTATIONS,
  }));
}

export async function registerSaudeBrWebMcp(
  runtime,
  modelContextOverride = null,
  options = {},
) {
  const mc = modelContextOverride || getModelContext();
  if (!mc) return false;
  const tools = buildWebMcpTools(runtime, options);
  const res = await registerWebMcpToolsBatchAsync(tools, {
    modelContext: mc,
    wrapExecute: false,
  });
  return res.registeredCount;
}
