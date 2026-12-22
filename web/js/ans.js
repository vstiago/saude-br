/**
 * Motores determinísticos offline de auditoria de planos de saúde privados (ANS).
 * Paridade com src/saude_br/ans/engine.py.
 */

import {
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  divHalfUpBigInt,
  formatBrlFromCents,
  fromCents,
  resolveParams,
  toCents,
} from "./core.js";

function divRatioToScale2(num, den) {
  return divHalfUpBigInt(BigInt(num) * 100n, BigInt(den));
}

function divPctChangeToScale2(cur, base) {
  return divHalfUpBigInt((BigInt(cur) - BigInt(base)) * 10000n, BigInt(base));
}

export function auditarReajustePlanoSaude(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const ans = params.ans;

  const tipoPlano = rawInput.tipo_plano ?? "individual_familiar";
  const periodo = rawInput.periodo_referencia ?? "2026-2027";
  const pctAplicadoCents = toCents(rawInput.percentual_aplicado ?? 0);
  const pctAplicadoStr = fromCents(pctAplicadoCents);
  const vidas =
    rawInput.vidas_no_contrato !== undefined && rawInput.vidas_no_contrato !== null
      ? Number(rawInput.vidas_no_contrato)
      : null;
  const pre2004 = Boolean(rawInput.contrato_anterior_2004);
  const idade =
    rawInput.idade_beneficiario !== undefined && rawInput.idade_beneficiario !== null
      ? Number(rawInput.idade_beneficiario)
      : null;
  const reajIdade = Boolean(rawInput.reajuste_por_idade_aplicado);

  const violacoes = [];
  let tetoStr = null;
  let excessoPp = null;

  if (tipoPlano === "individual_familiar") {
    const tetos = ans.historico_tetos || {};
    if (!Object.hasOwn(tetos, periodo)) {
      const validos = Object.keys(tetos).sort().join(", ");
      throw new Error(
        `Período de referência ANS desconhecido: '${periodo}'. Períodos disponíveis: ${validos}.`,
      );
    }
    const tetoCents = toCents(tetos[periodo]);
    tetoStr = fromCents(tetoCents);
    const diffCents = pctAplicadoCents - tetoCents;
    excessoPp = fromCents(diffCents);
    if (diffCents > 0n) {
      violacoes.push(
        `Reajuste anual (${pctAplicadoStr}%) excede o teto ANS de ${tetoStr}% (${periodo}) em ${excessoPp} ponto(s) percentual(is).`,
      );
    }
  } else {
    const poolMsg =
      vidas !== null && vidas < 30
        ? " Contratos coletivos com menos de 30 vidas integram obrigatoriamente o agrupamento único (pool de risco) da operadora."
        : "";
    if (pctAplicadoCents >= 2000n) {
      violacoes.push(
        `Reajuste coletivo elevado (${pctAplicadoStr}%): embora não exista teto numérico ANS, é direito exigir demonstração atuarial/sinistralidade detalhada.${poolMsg}`,
      );
    }
  }

  if (reajIdade && idade !== null && idade >= ans.estatuto_idoso_idade_vedacao) {
    violacoes.push(
      `VEDAÇÃO LEGAL: reajuste por mudança de faixa etária a partir de ${ans.estatuto_idoso_idade_vedacao} anos é proibido pelo Estatuto da Pessoa Idosa (Lei nº 10.741/2003, art. 15, § 3º / STF Tema 381).`,
    );
  }

  let razaoStr = null;
  let var17Str = null;
  let var710Str = null;
  const v1 = rawInput.valor_primeira_faixa != null ? toCents(rawInput.valor_primeira_faixa) : null;
  const v7 = rawInput.valor_setima_faixa != null ? toCents(rawInput.valor_setima_faixa) : null;
  const v10 = rawInput.valor_decima_faixa != null ? toCents(rawInput.valor_decima_faixa) : null;

  if (v1 !== null && v10 !== null && v1 > 0n && !pre2004) {
    const razaoCents = divRatioToScale2(v10, v1);
    razaoStr = fromCents(razaoCents);
    const maxRazaoCents = toCents(ans.rn563_max_razao_10a_1a);
    if (razaoCents > maxRazaoCents) {
      violacoes.push(
        `RN 563/2022 (art. 3º, I): 10ª faixa (59+) equivale a ${razaoStr}x a 1ª faixa (0-18), acima do limite legal de ${ans.rn563_max_razao_10a_1a}x.`,
      );
    }
    if (v7 !== null && v7 > 0n) {
      const var17Cents = divPctChangeToScale2(v7, v1);
      const var710Cents = divPctChangeToScale2(v10, v7);
      var17Str = fromCents(var17Cents);
      var710Str = fromCents(var710Cents);
      // Comparação exata sem arredondamento: v10/v7 > v7/v1  <=>  v10 * v1 > v7 * v7
      if (v10 * v1 > v7 * v7) {
        violacoes.push(
          `RN 563/2022 (art. 3º, II) e STJ Tema 1.016: variação acumulada geométrica 7ª→10ª (${var710Str}%) excede a variação 1ª→7ª (${var17Str}%).`,
        );
      }
    }
  }

  return {
    status: violacoes.length > 0 ? "atencao_ou_indicio_abusividade" : "regular",
    tipo_plano: tipoPlano,
    periodo_referencia: periodo,
    teto_ans_pct: tetoStr,
    percentual_aplicado: pctAplicadoStr,
    excesso_sobre_teto_pp: excessoPp,
    razao_10a_1a: razaoStr,
    variacao_1a_7a_pct: var17Str,
    variacao_7a_10a_pct: var710Str,
    violacoes_detectadas: violacoes,
    resumo:
      violacoes.length > 0
        ? `${violacoes.length} alerta(s) identificado(s) na auditoria do reajuste.`
        : tipoPlano === "individual_familiar"
          ? `Reajuste de ${pctAplicadoStr}% dentro do teto ANS de ${tetoStr}% (${periodo}).`
          : `Plano coletivo (${pctAplicadoStr}%): sem teto ANS; guarde memória de cálculo de sinistralidade e VCMH.`,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

export function avaliarPrazosECoberturaAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
  rolData = null,
) {
  assertZeroPii(rawInput);
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const ans = params.ans;
  const cat = rawInput.categoria_atendimento ?? "consulta_especialidade";
  const tipo = rawInput.tipo_demanda ?? "prazo_atendimento";
  const mapWait = {
    urgencia_emergencia: ans.prazos_rn566.urgencia_emergencia_dias_uteis,
    laboratorio_analises_clinicas: ans.prazos_rn566.laboratorio_analises_clinicas_dias_uteis,
    consulta_basica: ans.prazos_rn566.consulta_basica_dias_uteis,
    consulta_odontologica: ans.prazos_rn566.consulta_odontologica_dias_uteis,
    terapias_multidisciplinares: ans.prazos_rn566.terapias_multidisciplinares_dias_uteis,
    exames_diagnostico_terapia_ambulatorial:
      ans.prazos_rn566.exames_diagnostico_terapia_ambulatorial_dias_uteis,
    hospital_dia: ans.prazos_rn566.hospital_dia_dias_uteis,
    consulta_especialidade: ans.prazos_rn566.consulta_especialidade_dias_uteis,
    procedimento_alta_complexidade: ans.prazos_rn566.procedimento_alta_complexidade_dias_uteis,
    internacao_eletiva: ans.prazos_rn566.internacao_eletiva_dias_uteis,
  };
  const maxWait = mapWait[cat];
  const respDays =
    cat === "urgencia_emergencia"
      ? ans.rn623.resposta_urgencia_dias_uteis
      : cat === "procedimento_alta_complexidade" || cat === "internacao_eletiva"
        ? ans.rn623.resposta_alta_complexidade_internacao_dias_uteis
        : ans.rn623.resposta_assistencial_geral_dias_uteis;

  const espera = Number(rawInput.dias_uteis_espera ?? 0);
  const semResp = Number(rawInput.dias_uteis_sem_resposta_operadora ?? 0);
  const waitExceeded = espera > maxWait;
  const respExceeded = semResp > respDays;

  const segOk = rawInput.plano_segmentacao_compativel !== false;
  const carOk = rawInput.carencia_cumprida !== false;
  const prescOk = rawInput.prescricao_profissional_habilitado !== false;

  const adiChecks = [
    [prescOk, "Prescrição por médico ou dentista habilitado"],
    [
      Boolean(rawInput.sem_negativa_expressa_ou_par_ans),
      "Inexistência de negativa expressa da ANS ou PAR pendente",
    ],
    [
      Boolean(rawInput.sem_alternativa_adequada_no_rol),
      "Ausência de alternativa terapêutica adequada no Rol ANS",
    ],
    [
      Boolean(rawInput.evidencia_cientifica_alto_nivel),
      "Eficácia e segurança apoiadas em evidência científica de alto nível",
    ],
    [Boolean(rawInput.registro_anvisa), "Registro válido do medicamento/tecnologia na ANVISA"],
  ];
  const atendidos = adiChecks.filter(([ok]) => ok).length;
  const pendentes = adiChecks.filter(([ok]) => !ok).map(([, label]) => label);

  let status;
  let resumo;
  if (!segOk) {
    status = "nao_aplicavel";
    resumo = "Segmentação contratada incompatível com o atendimento solicitado.";
  } else if (cat !== "urgencia_emergencia" && !carOk) {
    status = "nao_aplicavel";
    resumo = "Carência contratual ainda não cumprida para procedimento eletivo.";
  } else if (tipo === "prazo_atendimento") {
    status = waitExceeded ? "direito_configurado" : "pendente_prazo";
    resumo = waitExceeded
      ? `Prazo máximo ANS (${maxWait} dias úteis) excedido: direito à garantia imediata ou reembolso integral em 30 dias.`
      : `Espera (${espera} d.u.) dentro do prazo de ${maxWait} d.u.`;
  } else if (tipo === "negativa_cobertura_rol") {
    status = prescOk ? "direito_configurado" : "elegivel_com_ressalvas";
    resumo = prescOk
      ? "Negativa de item no Rol ANS: registre NIP (0800 701 9656)."
      : "Exige prescrição habilitada para exigir cobertura.";
  } else {
    status = atendidos === 5 ? "direito_configurado" : "elegivel_com_ressalvas";
    resumo =
      atendidos === 5
        ? "Cobertura extra-rol configurada segundo os 5 requisitos da ADI 7.265/STF."
        : `Extra-rol: ${atendidos}/5 requisitos da ADI 7.265/STF atendidos.`;
  }

  const termoRol = String(rawInput.codigo_tuss_ou_procedimento ?? "").trim();
  const segPlano = rawInput.segmentacao_plano ?? "nao_informada";
  const direitos = [];
  const ressalvas = [];
  let rolVerif = null;
  if (termoRol.length >= 2) {
    rolVerif = verifyRolAns(termoRol, segPlano, rolData, paramsBundle);
    if (rolVerif.encontrado_no_rol && rolVerif.procedimento_principal) {
      const p = rolVerif.procedimento_principal;
      direitos.push(
        `Procedimento localizado no Rol ANS (${p.codigo_tuss || "sem TUSS"}): ${p.procedimento}.`,
      );
      if (rolVerif.possui_dut) {
        ressalvas.push(
          `Sujeito à Diretriz de Utilização (DUT ${p.dut}) — a operadora deve seguir os critérios da RN vigente.`,
        );
      }
      if (rolVerif.compativel_com_segmentacao === false) {
        ressalvas.push(
          `Segmentação '${segPlano}' não consta nas segmentações cobertas do item (${p.segmentacoes.join(", ")}).`,
        );
      }
    } else if (
      rolVerif.fonte_dados !== "catalogo_nao_baixado" &&
      rolVerif.encaminhamento_extra_rol
    ) {
      ressalvas.push(rolVerif.encaminhamento_extra_rol);
    }
  }

  return {
    status,
    prazo_maximo_rn566_dias_uteis: maxWait,
    prazo_resposta_rn623_dias_uteis: respDays,
    prazo_rn566_excedido: waitExceeded,
    prazo_rn623_excedido: respExceeded,
    criterios_adi7265_atendidos: atendidos,
    criterios_adi7265_pendentes: pendentes,
    rol_ans_verificacao: rolVerif,
    direitos,
    ressalvas,
    resumo,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

export function avaliarCarenciasEPortabilidadeAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const car = params.ans.carencias;
  const port = params.ans.portabilidade;
  const modo = rawInput.modo ?? "portabilidade";
  const criterios = [];
  const pendencias = [];

  if (modo === "carencia") {
    const tipo = rawInput.tipo_procedimento_carencia ?? "geral_ambulatorial_hospitalar";
    const horas = Number(rawInput.horas_desde_contratacao ?? 48);
    const dias = Number(rawInput.dias_desde_contratacao ?? 30);
    let cumprida = false;
    let label = "";
    if (tipo === "urgencia_emergencia") {
      cumprida = horas >= car.urgencia_emergencia_horas;
      label = `${car.urgencia_emergencia_horas} horas`;
    } else if (tipo === "parto_a_termo") {
      cumprida = dias >= car.parto_a_termo_dias;
      label = `${car.parto_a_termo_dias} dias`;
    } else if (tipo === "cpt_preexistente") {
      cumprida = dias >= car.cpt_meses * 30;
      label = `${car.cpt_meses} meses (CPT)`;
    } else {
      cumprida = dias >= car.geral_dias;
      label = `${car.geral_dias} dias`;
    }
    if (cumprida) criterios.push(`Teto legal de carência (${label}) já cumprido.`);
    else pendencias.push(`Carência máxima legal (${label}) ainda em curso.`);
    return {
      status: cumprida ? "direito_configurado" : "pendente_prazo",
      elegivel: cumprida,
      carencia_maxima_legal: label,
      permanencia_minima_exigida_anos: null,
      exige_faixa_preco_compativel: null,
      criterios_atendidos: criterios,
      pendencias,
      resumo: cumprida
        ? `Carência legal (${label}) cumprida.`
        : `Carência legal (${label}) ainda não cumprida.`,
      versao_parametros: params.meta.version,
      provisional: Boolean(params.meta.provisional),
      canais_emergencia: paramsBundle.canais_emergencia || [],
      aviso_legal: paramsBundle.aviso_legal || "",
    };
  }

  const descred = Boolean(rawInput.descredenciamento_hospital_rn585);
  const perda = Boolean(rawInput.perda_vinculo_ou_extincao);
  const primeira = rawInput.primeira_portabilidade !== false;
  const anos = Number(rawInput.anos_no_plano_origem ?? 2);
  let excecao = false;
  let exigeFaixa = true;
  let permMin = null;

  if (descred) {
    excecao = true;
    exigeFaixa = false;
    const d = Number(rawInput.dias_desde_descredenciamento ?? 0);
    if (d <= port.descredenciamento_hospitalar_rn585_dias)
      criterios.push(
        "Portabilidade por descredenciamento hospitalar (RN 585/2023) dentro de 180 dias.",
      );
    else pendencias.push("Prazo de 180 dias após descredenciamento hospitalar expirado.");
  } else if (perda) {
    excecao = true;
    exigeFaixa = false;
    const d = Number(rawInput.dias_desde_ciencia_perda_vinculo ?? 0);
    if (d <= port.perda_vinculo_prazo_dias)
      criterios.push(
        "Portabilidade por perda de vínculo/extinção do contrato dentro de 60 dias.",
      );
    else pendencias.push("Prazo de 60 dias desde a ciência da perda de vínculo expirado.");
  } else {
    permMin = primeira
      ? rawInput.cumpriu_cpt
        ? port.primeira_permanencia_com_cpt_anos
        : port.primeira_permanencia_anos
      : rawInput.ampliou_cobertura_na_anterior
        ? port.subsequente_ampliacao_permanencia_anos
        : port.subsequente_permanencia_anos;
    if (anos >= permMin) criterios.push(`Permanência atendida (${anos} >= ${permMin} ano(s)).`);
    else pendencias.push(`Permanência mínima exigida: ${permMin} ano(s) (atual: ${anos}).`);
  }

  if (!excecao && rawInput.plano_ativo_e_adimplente === false) {
    pendencias.push("Plano de origem precisa estar ativo e com mensalidades em dia.");
  }
  if (rawInput.pos_1999_ou_adaptado === false && !perda) {
    pendencias.push("Contrato deve ser pós-01/01/1999 ou adaptado à Lei nº 9.656/1998.");
  }
  const elegivel = pendencias.length === 0;
  return {
    status: elegivel ? "direito_configurado" : "elegivel_com_ressalvas",
    elegivel,
    carencia_maxima_legal: null,
    permanencia_minima_exigida_anos: permMin,
    exige_faixa_preco_compativel: exigeFaixa,
    criterios_atendidos: criterios,
    pendencias,
    resumo: elegivel
      ? "Requisitos objetivos para portabilidade de carências atendidos."
      : "Há pendência(s) para exercer a portabilidade de carências.",
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const ROL_ANS_CACHE_DEFAULT = "saude-br-ans-rol-v1";
const _rolAnsMemCache = new Map();
const ROL_ANS_SEGS = new Set(["todas", "AMB", "HCO", "HSO", "OD", "REF", "PAC"]);
const ROL_ANS_CITATIONS = [
  {
    norma: "RN ANS nº 465/2021 (Rol de Procedimentos e Eventos em Saúde)",
    dispositivo: "Anexo I (cobertura obrigatória) e Anexo II (DUT)",
    url_oficial: "https://www.gov.br/ans/pt-br/acesso-a-informacao/perfil-do-setor/dados-abertos-1",
    resumo:
      "Define cobertura mínima obrigatória por segmentação assistencial e diretrizes de utilização (DUT).",
  },
  {
    norma: "Lei nº 14.454/2022 e STF ADI 7.265",
    dispositivo: "Critérios para cobertura excepcional fora do Rol",
    url_oficial:
      "https://noticias.stf.jus.br/postsnoticias/stf-fixa-criterios-para-que-planos-de-saude-cubram-tratamentos-fora-da-lista-da-ans/",
    resumo: "5 critérios cumulativos quando o procedimento não consta no Rol ANS.",
  },
];

const SAFE_ROL_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

function foldAnsText(value) {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[^\x00-\x7F]/g, "")
    .toUpperCase()
    .trim()
    .replace(/\s+/g, " ");
}

export async function loadRolAns(manifest, opts = {}) {
  const fname = manifest?.filename;
  const expectedSha = String(manifest?.sha256 || "").toLowerCase();
  if (!fname || typeof fname !== "string" || !SAFE_ROL_FILENAME_RE.test(fname) || fname.includes("..")) {
    throw new Error("Manifesto do Rol ANS inválido ou nome de arquivo inseguro.");
  }
  if (!/^[a-f0-9]{64}$/.test(expectedSha)) {
    throw new Error("Hash SHA-256 inválido no manifesto do Rol ANS.");
  }
  const baseUrl = String(opts.baseUrl || "./data/ans/").replace(/\/?$/, "/");
  const memKey = `${baseUrl}${fname}#${expectedSha}`;
  if (_rolAnsMemCache.has(memKey)) return _rolAnsMemCache.get(memKey);

  const cacheName = opts.cacheName || ROL_ANS_CACHE_DEFAULT;
  const cacheKeyUrl = `${baseUrl}${fname}?sha256=${expectedSha}`;
  let cacheHandle = null;
  if (typeof caches !== "undefined") {
    try {
      cacheHandle = await caches.open(cacheName);
      const cached = await cacheHandle.match(cacheKeyUrl);
      if (cached) {
        const bytes = new Uint8Array(await cached.arrayBuffer());
        if ((await computeSha256Hex(bytes)) === expectedSha) {
          const parsed = await decompressGzipJson(bytes);
          _rolAnsMemCache.set(memKey, parsed);
          return parsed;
        }
      }
    } catch {
      cacheHandle = null;
    }
  }

  const resp = await fetch(`${baseUrl}${fname}`);
  if (!resp.ok) {
    throw new Error(`Falha ao baixar índice do Rol ANS (${resp.status}).`);
  }
  const bytes = new Uint8Array(await resp.arrayBuffer());
  const actualSha = await computeSha256Hex(bytes);
  if (actualSha !== expectedSha) {
    throw new Error(`Integridade SHA-256 inválida para ${fname}.`);
  }
  if (cacheHandle) {
    try {
      await cacheHandle.put(cacheKeyUrl, new Response(bytes));
    } catch {
      // ignora quota
    }
  }
  const parsed = await decompressGzipJson(bytes);
  _rolAnsMemCache.set(memKey, parsed);
  return parsed;
}

export function consultarRolAnsTuss(rawInput = {}, rolData = null, paramsBundle = {}) {
  assertZeroPii(rawInput);
  const consulta = String(rawInput.consulta ?? "").trim();
  if (consulta.length < 2 || consulta.length > 120) {
    throw new Error("consulta deve ter entre 2 e 120 caracteres.");
  }
  const seg = String(rawInput.segmentacao ?? "todas").trim();
  if (!ROL_ANS_SEGS.has(seg)) {
    throw new Error(`segmentacao inválida: '${seg}'.`);
  }
  const apenasComDut = Boolean(rawInput.apenas_com_dut);
  const limiteRaw = rawInput.limite === undefined ? 20 : rawInput.limite;
  const limite =
    typeof limiteRaw === "boolean" ||
    limiteRaw === null ||
    (typeof limiteRaw === "string" && limiteRaw.trim() === "")
      ? NaN
      : Number(limiteRaw);
  if (!Number.isInteger(limite) || limite < 1 || limite > 50) {
    throw new Error(`limite inválido: '${rawInput.limite}'.`);
  }

  if (!rolData || !Array.isArray(rolData.rows)) {
    return {
      consulta,
      segmentacao_filtrada: seg,
      apenas_com_dut: apenasComDut,
      versao_rol: null,
      fonte_dados: "catalogo_nao_baixado",
      total_encontrados: 0,
      procedimentos: [],
      resumo:
        "Índice offline do Rol ANS/TUSS ainda não baixado neste ambiente. Use `saude-br sync` ou carregue o arquivo local.",
      citacoes: ROL_ANS_CITATIONS,
      canais_emergencia: paramsBundle.canais_emergencia || [],
      aviso_legal: paramsBundle.aviso_legal || "",
    };
  }

  const grupos = rolData.grupos || [];
  const subgrupos = rolData.subgrupos || [];
  const versaoRol = rolData.versao_rol ? String(rolData.versao_rol) : null;
  const needle = foldAnsText(consulta);
  const digits = consulta.replace(/\D+/g, "");
  const isTussQuery =
    digits.length >= 4 && digits.length === needle.replace(/\s+/g, "").length;
  const tussPadded = isTussQuery && digits.length <= 8 ? digits.padStart(8, "0") : digits;

  const matches = [];
  for (const r of rolData.rows) {
    const codigoTuss = String(r[0] || "");
    const procedimento = String(r[1] || "");
    const segList = String(r[2] || "")
      .split(",")
      .filter(Boolean);
    const dut = String(r[3] || "");
    if (seg !== "todas" && !segList.includes(seg)) continue;
    if (apenasComDut && !dut) continue;
    const procNorm = foldAnsText(procedimento);
    const tussExact = Boolean(tussPadded) && codigoTuss === tussPadded;
    const tussSub = digits.length >= 4 && codigoTuss.includes(digits);
    const procHit = procNorm.includes(needle);
    if (!tussExact && !tussSub && !procHit) continue;
    const gIdx = Number(r[4] ?? -1);
    const sgIdx = Number(r[5] ?? -1);
    matches.push({
      rank: tussExact ? 0 : 1,
      procNorm,
      item: {
        codigo_tuss: codigoTuss,
        procedimento,
        segmentacoes: segList,
        dut,
        grupo: gIdx >= 0 && gIdx < grupos.length ? String(grupos[gIdx]) : "",
        subgrupo: sgIdx >= 0 && sgIdx < subgrupos.length ? String(subgrupos[sgIdx]) : "",
        vigencia: String(r[6] || ""),
        rn_alteracao: String(r[7] || ""),
      },
    });
  }
  const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  matches.sort((a, b) => {
    if (a.rank !== b.rank) return a.rank - b.rank;
    if (a.procNorm !== b.procNorm) return cmpStr(a.procNorm, b.procNorm);
    return cmpStr(a.item.codigo_tuss, b.item.codigo_tuss);
  });

  const total = matches.length;
  const items = matches.slice(0, limite).map((m) => m.item);
  const resumo =
    total > 0
      ? `${total} procedimento(s) encontrado(s) no Rol ANS (exibindo ${items.length}, versão: ${versaoRol || "não informada"}).`
      : "Nenhum procedimento localizado no Rol ANS para a busca informada. Se não constar no Rol, avalie os 5 critérios da ADI 7.265 / Lei 14.454/2022.";

  return {
    consulta,
    segmentacao_filtrada: seg,
    apenas_com_dut: apenasComDut,
    versao_rol: versaoRol,
    fonte_dados: "catalogo_local",
    total_encontrados: total,
    procedimentos: items,
    resumo,
    citacoes: ROL_ANS_CITATIONS,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

function verifyRolAns(termo, segmentacaoPlano, rolData, paramsBundle) {
  const res = consultarRolAnsTuss({ consulta: termo, limite: 5 }, rolData, paramsBundle);
  if (res.fonte_dados === "catalogo_nao_baixado") {
    return {
      termo_consultado: termo,
      encontrado_no_rol: false,
      fonte_dados: res.fonte_dados,
      versao_rol: res.versao_rol,
      procedimento_principal: null,
      possui_dut: false,
      compativel_com_segmentacao: null,
      encaminhamento_extra_rol: null,
    };
  }
  if (!res.procedimentos.length) {
    return {
      termo_consultado: termo,
      encontrado_no_rol: false,
      fonte_dados: res.fonte_dados,
      versao_rol: res.versao_rol,
      procedimento_principal: null,
      possui_dut: false,
      compativel_com_segmentacao: null,
      encaminhamento_extra_rol:
        "Procedimento não localizado no Rol ANS consultado: avalie os 5 critérios cumulativos da ADI 7.265/STF e Lei nº 14.454/2022 para cobertura extra-rol.",
    };
  }
  const principal = res.procedimentos[0];
  return {
    termo_consultado: termo,
    encontrado_no_rol: true,
    fonte_dados: res.fonte_dados,
    versao_rol: res.versao_rol,
    procedimento_principal: principal,
    possui_dut: Boolean(principal.dut),
    compativel_com_segmentacao:
      segmentacaoPlano !== "nao_informada"
        ? principal.segmentacoes.includes(segmentacaoPlano)
        : null,
    encaminhamento_extra_rol: null,
  };
}

function parseOptionalBoundedInt(value, fieldName, min, max) {
  if (value === undefined || value === null) return null;
  if (typeof value !== "number" && typeof value !== "string") {
    throw new Error(`'${fieldName}' inválido: '${String(value)}'.`);
  }
  if (typeof value === "string" && value.trim() === "") {
    throw new Error(`'${fieldName}' inválido: '${value}'.`);
  }
  const n = Number(value);
  if (!Number.isInteger(n) || n < min || n > max) {
    throw new Error(`'${fieldName}' deve estar entre ${min} e ${max} (recebido: ${value}).`);
  }
  return n;
}

function parseOptionalBool(value, fieldName) {
  if (value === undefined || value === null) return false;
  if (typeof value === "boolean") return value;
  throw new Error(`'${fieldName}' inválido: esperado booleano (recebido: ${String(value)}).`);
}

export function auditarFaixasEtariasAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new Error("Entrada inválida para auditarFaixasEtariasAns.");
  }
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const ans = params.ans;

  const regime = rawInput.regime ?? "rn563_10_faixas";
  if (regime !== "rn563_10_faixas" && regime !== "consu6_7_faixas") {
    throw new Error(`Regime inválido: '${regime}'. Use 'rn563_10_faixas' ou 'consu6_7_faixas'.`);
  }
  const isRn563 = regime === "rn563_10_faixas";
  const expected = isRn563 ? 10 : 7;
  const labels = isRn563 ? ans.rn563_faixas : ans.consu6_faixas;
  const maxRazaoRaw = isRn563 ? ans.rn563_max_razao_10a_1a : ans.consu6_max_razao_7a_1a;
  const maxRazaoCents = toCents(maxRazaoRaw);
  const limiteRazaoStr = fromCents(maxRazaoCents);

  if (!Array.isArray(rawInput.valores_faixas) || rawInput.valores_faixas.length !== expected) {
    const got = Array.isArray(rawInput.valores_faixas) ? rawInput.valores_faixas.length : "não-lista";
    throw new Error(
      `O regime '${regime}' exige exatamente ${expected} valores em 'valores_faixas' (recebido: ${got}).`,
    );
  }
  const valoresCents = rawInput.valores_faixas.map((v, idx) => {
    const c = toCents(v);
    if (c <= 0n) {
      throw new Error(
        `Valor da ${idx + 1}ª faixa deve ser estritamente maior que R$ 0,00 (recebido: ${v}).`,
      );
    }
    return c;
  });

  const faixaAtualIndice = parseOptionalBoundedInt(
    rawInput.faixa_atual_indice,
    "faixa_atual_indice",
    1,
    expected,
  );
  const idadeBeneficiario = parseOptionalBoundedInt(
    rawInput.idade_beneficiario,
    "idade_beneficiario",
    0,
    120,
  );
  const reajIdade = parseOptionalBool(
    rawInput.reajuste_por_idade_aplicado,
    "reajuste_por_idade_aplicado",
  );
  const anosPre2004 = parseOptionalBoundedInt(
    rawInput.anos_no_plano_pre2004,
    "anos_no_plano_pre2004",
    0,
    80,
  );

  const nFaixas = valoresCents.length;
  const v1 = valoresCents[0];
  const vLast = valoresCents[nFaixas - 1];
  const violacoes = [];

  // 1. Regra da razão máxima (6x) — comparação exata sem viés de arredondamento.
  const teto6xCents = (v1 * maxRazaoCents) / 100n;
  const razaoUltimaStr = fromCents(divRatioToScale2(vLast, v1));
  if (vLast * 100n > v1 * maxRazaoCents) {
    const detalheExato =
      razaoUltimaStr === limiteRazaoStr
        ? ` (comparação exata em centavos: ${formatBrlFromCents(vLast)} > teto de ${formatBrlFromCents(teto6xCents)})`
        : "";
    if (isRn563) {
      violacoes.push(
        `RN 563/2022 (art. 3º, I): 10ª faixa (${labels[nFaixas - 1]}) equivale a ${razaoUltimaStr}x a 1ª faixa (${labels[0]}), acima do limite legal de ${maxRazaoRaw}x${detalheExato}.`,
      );
    } else {
      violacoes.push(
        `CONSU nº 6/1998: 7ª faixa (${labels[nFaixas - 1]}) equivale a ${razaoUltimaStr}x a 1ª faixa (${labels[0]}), acima do limite legal de ${maxRazaoRaw}x${detalheExato}.`,
      );
    }
  }

  // 2. Regra geométrica RN 563 (art. 3º, II) + STJ Tema 1.016: v10 * v1 > v7 * v7.
  let var17Str = null;
  let var710Str = null;
  let tetoUltimaCents;
  if (isRn563) {
    const v7 = valoresCents[6];
    const tetoGeomCents = (v7 * v7) / v1;
    var17Str = fromCents(divPctChangeToScale2(v7, v1));
    var710Str = fromCents(divPctChangeToScale2(vLast, v7));
    if (vLast * v1 > v7 * v7) {
      const detalheGeom =
        var710Str === var17Str
          ? ` (comparação exata em centavos: ${formatBrlFromCents(vLast)} > teto de ${formatBrlFromCents(tetoGeomCents)})`
          : "";
      violacoes.push(
        `RN 563/2022 (art. 3º, II) e STJ Tema 1.016: variação acumulada geométrica 7ª→10ª (${var710Str}%) excede a variação 1ª→7ª (${var17Str}%)${detalheGeom}.`,
      );
    }
    tetoUltimaCents = teto6xCents < tetoGeomCents ? teto6xCents : tetoGeomCents;
  } else {
    tetoUltimaCents = teto6xCents;
  }

  // 3. Verificação de monotonicidade (nenhuma faixa inferior à anterior).
  for (let i = 1; i < nFaixas; i += 1) {
    if (valoresCents[i] < valoresCents[i - 1]) {
      violacoes.push(
        `Inconsistência na tabela: ${i + 1}ª faixa (${labels[i]}: ${formatBrlFromCents(valoresCents[i])}) é inferior à ${i}ª faixa (${labels[i - 1]}: ${formatBrlFromCents(valoresCents[i - 1])}).`,
      );
    }
  }

  // 4. Vedação de reajuste por mudança de faixa etária para pessoa idosa (60+).
  if (reajIdade && idadeBeneficiario !== null) {
    if (idadeBeneficiario >= ans.estatuto_idoso_idade_vedacao) {
      violacoes.push(
        `VEDAÇÃO LEGAL: reajuste por mudança de faixa etária a partir de ${ans.estatuto_idoso_idade_vedacao} anos é proibido pelo Estatuto da Pessoa Idosa (Lei nº 10.741/2003, art. 15, § 3º / STF Tema 381).`,
      );
    }
    if (
      !isRn563 &&
      idadeBeneficiario > ans.consu6_idade_vedacao_apos_10_anos &&
      anosPre2004 !== null &&
      anosPre2004 > 10
    ) {
      violacoes.push(
        `VEDAÇÃO ESPECÍFICA (CONSU nº 6/1998): beneficiário com mais de ${ans.consu6_idade_vedacao_apos_10_anos} anos e mais de 10 anos de participação no plano não pode sofrer reajuste por faixa etária (Lei nº 9.656/1998, art. 15, parágrafo único).`,
      );
    }
  }

  // 5. Excesso estimado na última faixa e conforme faixa_atual_indice declarada.
  const excessoUltimaCents = vLast > tetoUltimaCents ? vLast - tetoUltimaCents : 0n;
  const excessoMensalCents =
    faixaAtualIndice === null || faixaAtualIndice === nFaixas ? excessoUltimaCents : 0n;
  const excessoAnualCents = excessoMensalCents * 12n;

  const tetoUltimaBrl = formatBrlFromCents(tetoUltimaCents);
  const excessoUltimaBrl = formatBrlFromCents(excessoUltimaCents);

  const tabelaFaixas = valoresCents.map((valCents, idx) => {
    const isLast = idx === nFaixas - 1;
    const varAnt = idx > 0 ? fromCents(divPctChangeToScale2(valCents, valoresCents[idx - 1])) : null;
    return {
      indice: idx + 1,
      rotulo: labels[idx],
      valor_informado_brl: formatBrlFromCents(valCents),
      variacao_anterior_pct: varAnt,
      razao_sobre_primeira: fromCents(divRatioToScale2(valCents, v1)),
      teto_legal_referencia_brl: isLast ? tetoUltimaBrl : null,
      excesso_mensal_brl: isLast ? excessoUltimaBrl : null,
    };
  });

  const regimeLabel = isRn563 ? "RN 563/2022 (10 faixas)" : "CONSU nº 6/1998 (7 faixas)";
  const resumo =
    violacoes.length > 0
      ? `${violacoes.length} alerta(s) identificado(s) na auditoria das faixas etárias (${regimeLabel}).`
      : `Tabela de faixas etárias (${regimeLabel}) regular: razão última/1ª de ${razaoUltimaStr}x (limite ${limiteRazaoStr}x).`;

  return {
    status: violacoes.length > 0 ? "atencao_ou_indicio_abusividade" : "regular",
    regime,
    razao_ultima_primeira: razaoUltimaStr,
    limite_razao_ultima_primeira: limiteRazaoStr,
    variacao_1a_7a_pct: var17Str,
    variacao_7a_10a_pct: var710Str,
    teto_ultima_faixa_brl: tetoUltimaBrl,
    excesso_mensal_estimado_brl: formatBrlFromCents(excessoMensalCents),
    excesso_anual_estimado_brl: formatBrlFromCents(excessoAnualCents),
    tabela_faixas: tabelaFaixas,
    violacoes_detectadas: violacoes,
    resumo,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}
