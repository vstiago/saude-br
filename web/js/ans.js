/**
 * Motores determinísticos offline de auditoria de planos de saúde privados (ANS).
 * Paridade com src/saude_br/ans/engine.py.
 */

import {
  addDaysIso,
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  divHalfUpBigInt,
  formatBrlFromCents,
  formatNotaFiscalizacaoAns,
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
    nota_fiscalizacao_ans: formatNotaFiscalizacaoAns(params),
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
    nota_fiscalizacao_ans: formatNotaFiscalizacaoAns(params),
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const STRICT_ANOS_DEC_RE = /^([+-])?(\d+)(?:\.(\d+))?$/;

function parseAnosNoPlanoOrigem(value) {
  if (value === undefined) {
    return { num: 2, parts: { intVal: 2n, scale: 0 } };
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) {
      throw new Error(
        `'anos_no_plano_origem' deve ser número finito entre 0 e 80 (recebido: ${value}).`,
      );
    }
    if (value < 0 || value > 80) {
      throw new Error(`'anos_no_plano_origem' deve estar entre 0 e 80 (recebido: ${value}).`);
    }
    return { num: value === 0 ? 0 : value, parts: null };
  }
  if (typeof value !== "string") {
    throw new Error(
      `'anos_no_plano_origem' deve ser número ou string decimal entre 0 e 80 (recebido: ${typeof value}).`,
    );
  }
  const trimmed = value.trim();
  const match = STRICT_ANOS_DEC_RE.exec(trimmed);
  if (!match) {
    throw new Error(
      `'anos_no_plano_origem' decimal inválido: '${value}'. Informe número entre 0 e 80 com ponto decimal.`,
    );
  }
  const signVal = match[1] === "-" ? -1n : 1n;
  const intDigits = match[2];
  const fracDigits = match[3] ?? "";
  const combined = (intDigits + fracDigits).replace(/^0+(?=\d)/, "") || "0";
  const parts = { intVal: signVal * BigInt(combined), scale: fracDigits.length };
  if (
    cmpParts(parts, { intVal: 0n, scale: 0 }) < 0 ||
    cmpParts(parts, { intVal: 80n, scale: 0 }) > 0
  ) {
    throw new Error(`'anos_no_plano_origem' deve estar entre 0 e 80 (recebido: ${value}).`);
  }
  const num = Number(trimmed);
  return { num: num === 0 ? 0 : num, parts };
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
  const anosParsed = parseAnosNoPlanoOrigem(rawInput.anos_no_plano_origem);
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
  const anos = anosParsed.num;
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
    const permAtendida =
      anosParsed.parts !== null
        ? cmpParts(anosParsed.parts, { intVal: BigInt(permMin), scale: 0 }) >= 0
        : anos >= permMin;
    if (permAtendida) criterios.push(`Permanência atendida (${anos} >= ${permMin} ano(s)).`);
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

const MANUTENCAO_MODOS = new Set([
  "demitido_aposentado",
  "inadimplencia_rescisao",
  "cancelamento_pedido",
]);
const TIPOS_DESLIGAMENTO = new Set([
  "demissao_sem_justa_causa",
  "demissao_justa_causa",
  "pedido_demissao",
  "aposentadoria",
]);
const TIPOS_CONTRATO_RESCISAO = new Set([
  "individual_familiar",
  "coletivo_adesao",
  "coletivo_empresarial",
]);
const CANAIS_CANCELAMENTO = new Set(["digital", "telefone", "presencial"]);

function parseBoundedIntWithDefault(value, fieldName, min, max, fallback) {
  if (value === undefined || value === null) return fallback;
  return parseOptionalBoundedInt(value, fieldName, min, max);
}

function parseBoolWithDefault(value, fieldName, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") {
    throw new Error(`'${fieldName}' deve ser booleano (recebido: ${typeof value}).`);
  }
  return value;
}

function parseEnum(value, fieldName, allowed, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "string" || !allowed.has(value)) {
    throw new Error(`'${fieldName}' inválido: '${value}'.`);
  }
  return value;
}

export function avaliarManutencaoRescisaoAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new Error("Entrada inválida para avaliarManutencaoRescisaoAns.");
  }
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const cfg = params.ans.manutencao_rescisao;

  const modo = parseEnum(rawInput.modo, "modo", MANUTENCAO_MODOS, "demitido_aposentado");
  const tipoDesligamento = parseEnum(
    rawInput.tipo_desligamento,
    "tipo_desligamento",
    TIPOS_DESLIGAMENTO,
    "demissao_sem_justa_causa",
  );
  const mesesContribuicao = parseBoundedIntWithDefault(
    rawInput.meses_contribuicao_titular,
    "meses_contribuicao_titular",
    0,
    720,
    0,
  );
  const apenasCopart = parseBoolWithDefault(
    rawInput.contribuicao_apenas_coparticipacao_ou_franquia,
    "contribuicao_apenas_coparticipacao_ou_franquia",
    false,
  );
  const assumeIntegral = parseBoolWithDefault(
    rawInput.assume_pagamento_integral,
    "assume_pagamento_integral",
    true,
  );
  const diasDesdeCom = parseBoundedIntWithDefault(
    rawInput.dias_desde_comunicacao_empregador,
    "dias_desde_comunicacao_empregador",
    0,
    3650,
    0,
  );
  const houveComInequivoca = parseBoolWithDefault(
    rawInput.houve_comunicacao_inequivoca,
    "houve_comunicacao_inequivoca",
    true,
  );
  const novoEmprego = parseBoolWithDefault(
    rawInput.admitido_novo_emprego_com_plano,
    "admitido_novo_emprego_com_plano",
    false,
  );

  const tipoContrato = parseEnum(
    rawInput.tipo_contrato_rescisao,
    "tipo_contrato_rescisao",
    TIPOS_CONTRATO_RESCISAO,
    "individual_familiar",
  );
  const diasInadimplencia = parseBoundedIntWithDefault(
    rawInput.dias_inadimplencia_ultimos_12m,
    "dias_inadimplencia_ultimos_12m",
    0,
    365,
    0,
  );
  const notifValida = parseBoolWithDefault(
    rawInput.notificacao_previa_valida,
    "notificacao_previa_valida",
    false,
  );
  const notifAte50 = parseBoolWithDefault(
    rawInput.notificacao_ate_50_dia,
    "notificacao_ate_50_dia",
    false,
  );
  const internacaoGrave = parseBoolWithDefault(
    rawInput.em_internacao_ou_tratamento_doenca_grave,
    "em_internacao_ou_tratamento_doenca_grave",
    false,
  );

  const canalSolicitacao = parseEnum(
    rawInput.canal_solicitacao,
    "canal_solicitacao",
    CANAIS_CANCELAMENTO,
    "digital",
  );
  const emitiuComprovante = parseBoolWithDefault(
    rawInput.operadora_emitiu_comprovante,
    "operadora_emitiu_comprovante",
    true,
  );
  const condicionouQuitacao = parseBoolWithDefault(
    rawInput.operadora_condicionou_a_quitacao,
    "operadora_condicionou_a_quitacao",
    false,
  );

  const alertas = [];
  const criterios = [];
  const pendencias = [];
  const prazos = [];
  let status;
  let elegivel;
  let tempoMeses = null;
  let vitalicia = false;
  let prazoOpcao = null;
  let diasRestantes = null;
  let resumo;

  if (modo === "demitido_aposentado") {
    if (tipoDesligamento === "demissao_justa_causa" || tipoDesligamento === "pedido_demissao") {
      const motivo =
        tipoDesligamento === "demissao_justa_causa"
          ? "demissão por justa causa"
          : "pedido de demissão";
      pendencias.push(
        `Os arts. 30 e 31 da Lei nº 9.656/1998 não se aplicam a ${motivo} (exigem demissão sem justa causa ou aposentadoria).`,
      );
      alertas.push(
        "Alternativa: avalie a portabilidade especial por perda de vínculo em até 60 dias da ciência (RN ANS nº 438/2018).",
      );
      status = "nao_aplicavel";
      elegivel = false;
      resumo = `Manutenção dos arts. 30/31 não aplicável em caso de ${motivo}.`;
    } else {
      prazoOpcao = cfg.prazo_opcao_beneficiario_dias;
      prazos.push({
        descricao: "Prazo para opção de manutenção após comunicação inequívoca do empregador",
        prazo_quantidade: prazoOpcao,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "Lei nº 9.656/1998, arts. 30 e 31; RN ANS nº 488/2022",
      });

      if (houveComInequivoca) {
        diasRestantes = prazoOpcao - diasDesdeCom;
        if (diasDesdeCom > prazoOpcao) {
          const excesso = diasDesdeCom - prazoOpcao;
          pendencias.push(
            `Prazo legal de opção (${prazoOpcao} dias) expirado há ${excesso} dia(s).`,
          );
          alertas.push(
            "Prazo de 30 dias após comunicação inequívoca esgotado (avaliar portabilidade especial em até 60 dias da perda do vínculo — RN ANS nº 438/2018).",
          );
        } else {
          criterios.push(
            `Dentro do prazo legal de opção de ${prazoOpcao} dias (${diasRestantes} dia(s) restante(s)).`,
          );
        }
      } else {
        diasRestantes = null;
        alertas.push(
          "Sem comunicação inequívoca do empregador, o prazo decadencial de 30 dias ainda não iniciou a contagem (RN ANS nº 488/2022).",
        );
      }

      if (apenasCopart) {
        alertas.push(
          "STJ Tema 989: valores pagos exclusivamente a título de coparticipação ou franquia não caracterizam contribuição à mensalidade para fins dos arts. 30 e 31 da Lei nº 9.656/1998 (art. 30, § 6º).",
        );
        pendencias.push(
          "Não há contribuição à mensalidade (apenas coparticipação/franquia — STJ Tema 989).",
        );
      }

      if (mesesContribuicao === 0) {
        pendencias.push(
          "Exige contribuição do titular ao pagamento da mensalidade do plano (0 meses informado).",
        );
      }

      if (novoEmprego) {
        alertas.push(
          "CAUSA DE EXTINÇÃO: admissão em novo emprego com oferta de plano de saúde encerra o direito à manutenção (Lei nº 9.656/1998, art. 30, § 5º / art. 31, § 2º).",
        );
        pendencias.push("Direito extinto em razão de admissão em novo emprego com plano.");
      }

      if (assumeIntegral) {
        criterios.push("Titular assume o pagamento integral da mensalidade.");
      } else {
        pendencias.push(
          "Titular precisa assumir o pagamento integral da mensalidade (cota do empregado + cota do empregador).",
        );
      }

      const ineligibleHard = apenasCopart || mesesContribuicao === 0 || novoEmprego;
      const aposVitMinMeses = cfg.aposentado_vitalicio_min_anos * 12;

      if (!ineligibleHard) {
        if (tipoDesligamento === "demissao_sem_justa_causa") {
          const rounded = Number(
            divHalfUpBigInt(
              BigInt(mesesContribuicao) * BigInt(cfg.demitido_fracao_numerador),
              BigInt(cfg.demitido_fracao_denominador),
            ),
          );
          tempoMeses = Math.min(cfg.demitido_max_meses, Math.max(cfg.demitido_min_meses, rounded));
          criterios.push(
            `Demissão sem justa causa com ${mesesContribuicao} mês(es) de contribuição: permanência estimada de ${tempoMeses} mês(es) (1/3 do período, mín. ${cfg.demitido_min_meses} e máx. ${cfg.demitido_max_meses} meses).`,
          );
          prazos.push({
            descricao: "Tempo estimado de permanência no plano (art. 30)",
            prazo_quantidade: tempoMeses,
            unidade: "meses",
            data_limite: null,
            base_legal: "Lei nº 9.656/1998, art. 30, § 1º",
          });
        } else if (mesesContribuicao >= aposVitMinMeses) {
          vitalicia = true;
          tempoMeses = null;
          criterios.push(
            `Aposentadoria com ${mesesContribuicao} meses (>= ${cfg.aposentado_vitalicio_min_anos} anos): direito à permanência por prazo indeterminado (vitalícia).`,
          );
        } else {
          tempoMeses = mesesContribuicao;
          criterios.push(
            `Aposentadoria com ${mesesContribuicao} mês(es) (< ${cfg.aposentado_vitalicio_min_anos} anos): permanência proporcional 1:1 de ${tempoMeses} mês(es).`,
          );
          prazos.push({
            descricao: "Tempo estimado de permanência no plano (art. 31)",
            prazo_quantidade: tempoMeses,
            unidade: "meses",
            data_limite: null,
            base_legal: "Lei nº 9.656/1998, art. 31",
          });
        }
      }

      if (ineligibleHard) {
        status = "nao_aplicavel";
        elegivel = false;
        if (novoEmprego) {
          resumo = "Manutenção extinta devido à admissão em novo emprego com plano de saúde.";
        } else if (apenasCopart) {
          resumo =
            "Não elegível: coparticipação/franquia não conta como contribuição (STJ Tema 989).";
        } else {
          resumo = "Não elegível: exige contribuição efetiva do titular à mensalidade.";
        }
      } else if (pendencias.length > 0) {
        status = "elegivel_com_ressalvas";
        elegivel = false;
        resumo = `Elegível com ressalva(s): ${pendencias.length} pendência(s) identificada(s).`;
      } else {
        status = "direito_configurado";
        elegivel = true;
        if (vitalicia) {
          resumo =
            "Direito à manutenção vitalícia configurado (aposentado com 10 anos ou mais de contribuição — art. 31).";
        } else {
          const art = tipoDesligamento === "demissao_sem_justa_causa" ? "art. 30" : "art. 31";
          resumo = `Direito à manutenção configurado por ${tempoMeses} mês(es) (${art} da Lei nº 9.656/1998).`;
        }
      }
    }
  } else if (modo === "inadimplencia_rescisao") {
    const limDias = cfg.inadimplencia_limite_dias;
    const janelaMeses = cfg.inadimplencia_janela_meses;
    const notifDia = cfg.inadimplencia_notificacao_ate_dia;

    prazos.push(
      {
        descricao: `Limite de inadimplência nos últimos ${janelaMeses} meses (rescisão somente se superior a ${limDias} dias)`,
        prazo_quantidade: limDias,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "Lei nº 9.656/1998, art. 13, parágrafo único, II",
      },
      {
        descricao: "Prazo máximo para notificação prévia do consumidor",
        prazo_quantidade: notifDia,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "Lei nº 9.656/1998, art. 13, parágrafo único, II; RN ANS nº 593/2023",
      },
    );

    if (tipoContrato === "individual_familiar") {
      criterios.push(
        "Contrato individual/familiar: sujeito integralmente ao art. 13, parágrafo único, II, da Lei nº 9.656/1998 e à RN ANS nº 593/2023.",
      );
    } else if (tipoContrato === "coletivo_adesao") {
      alertas.push(
        "Contrato coletivo por adesão: aplicam-se as regras contratuais e as garantias de notificação prévia da RN ANS nº 593/2023 para cobrança individualizada.",
      );
    } else {
      alertas.push(
        "Contrato coletivo empresarial: regido pelas cláusulas contratuais de rescisão/suspensão; quando houver cobrança individual direta ao beneficiário, observam-se as regras de notificação da RN ANS nº 593/2023.",
      );
    }

    const diasExcedidos = diasInadimplencia > limDias;
    const notifOk = notifValida && notifAte50;

    if (internacaoGrave) {
      alertas.push(
        "VEDAÇÃO JUDICIAL (STJ Tema 1.082): é proibido o cancelamento/rescisão unilateral do plano enquanto o beneficiário estiver em internação ou tratamento de doença grave para garantir a sobrevivência ou incolumidade física, até a alta médica, independentemente da inadimplência ou modalidade contratual.",
      );
      pendencias.push(
        "STJ Tema 1.082 impede a rescisão unilateral até a alta médica da internação ou tratamento.",
      );
      status = "atencao_ou_indicio_abusividade";
      elegivel = false;
      resumo =
        "Rescisão unilateral vedada: beneficiário em internação ou tratamento de doença grave (STJ Tema 1.082).";
    } else if (!diasExcedidos) {
      pendencias.push(
        `Inadimplência de ${diasInadimplencia} dia(s) não é superior ao limite legal de ${limDias} dias, consecutivos ou não, nos últimos ${janelaMeses} meses.`,
      );
      if (!notifOk) {
        alertas.push(
          `Para eventual rescisão futura, a operadora deve enviar notificação prévia válida até o ${notifDia}º dia de inadimplência (RN ANS nº 593/2023).`,
        );
      }
      if (tipoContrato === "individual_familiar") {
        status = "atencao_ou_indicio_abusividade";
        elegivel = false;
        resumo = `Rescisão unilateral por inadimplência não autorizada: ${diasInadimplencia} dia(s) <= ${limDias} dias (art. 13, p.u., II).`;
      } else {
        status = "elegivel_com_ressalvas";
        elegivel = false;
        resumo = `Inadimplência de ${diasInadimplencia} dia(s) (<= ${limDias} dias): verifique cláusula contratual e notificação prévia (RN ANS nº 593/2023).`;
      }
    } else {
      criterios.push(
        `Inadimplência (${diasInadimplencia} dias) superior a ${limDias} dias, consecutivos ou não, nos últimos ${janelaMeses} meses.`,
      );
      if (!notifOk) {
        if (!notifValida) {
          pendencias.push(
            "Ausência de notificação prévia válida com comprovação de ciência (RN ANS nº 593/2023).",
          );
        }
        if (!notifAte50) {
          pendencias.push(
            `Notificação não realizada até o ${notifDia}º dia de inadimplência (RN ANS nº 593/2023).`,
          );
        }
        status = "atencao_ou_indicio_abusividade";
        elegivel = false;
        resumo = `Indício de irregularidade: rescisão por inadimplência exige notificação prévia válida até o ${notifDia}º dia (RN ANS nº 593/2023).`;
      } else {
        criterios.push(
          `Notificação prévia válida entregue até o ${notifDia}º dia de inadimplência (RN ANS nº 593/2023).`,
        );
        status = "regular";
        elegivel = true;
        resumo = `Requisitos formais de rescisão por inadimplência atendidos (> ${limDias} dias com notificação até o ${notifDia}º dia).`;
      }
    }
  } else {
    alertas.push(
      "A RN ANS nº 561/2022 aplica-se diretamente a planos individuais/familiares e coletivos por adesão; em planos coletivos empresariais, o pedido é encaminhado pelo empregador (ou diretamente à operadora se o empregador não comunicar em 30 dias).",
    );
    criterios.push(
      `Solicitação de cancelamento via canal '${canalSolicitacao}' tem efeito imediato e irretratável após ciência (RN ANS nº 561/2022).`,
    );
    prazos.push(
      {
        descricao: "Efeito do cancelamento a pedido do beneficiário (imediato)",
        prazo_quantidade: 0,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "RN ANS nº 561/2022",
      },
      {
        descricao: "Prazo para operadora fornecer comprovante definitivo de cancelamento",
        prazo_quantidade: 10,
        unidade: "dias_uteis",
        data_limite: null,
        base_legal: "RN ANS nº 561/2022",
      },
    );

    if (emitiuComprovante) {
      criterios.push("Operadora emitiu comprovante/protocolo do pedido de cancelamento.");
    } else {
      pendencias.push(
        "Operadora deve fornecer protocolo imediato e comprovante de cancelamento em até 10 dias úteis (RN ANS nº 561/2022).",
      );
    }

    if (condicionouQuitacao) {
      pendencias.push(
        "PRÁTICA ABUSIVA: é vedado condicionar o cancelamento do plano à quitação prévia de mensalidades em atraso ou multas (RN ANS nº 561/2022).",
      );
      alertas.push(
        "Débitos anteriores permanecem cobráveis por vias regulares, mas NÃO podem impedir o cancelamento imediato.",
      );
    } else {
      criterios.push("Cancelamento não condicionado à quitação prévia de mensalidades.");
    }

    if (pendencias.length > 0) {
      status = "atencao_ou_indicio_abusividade";
      elegivel = false;
      resumo = `${pendencias.length} irregularidade(s) identificada(s) no cancelamento a pedido (RN ANS nº 561/2022).`;
    } else {
      status = "regular";
      elegivel = true;
      resumo =
        "Cancelamento a pedido regular segundo a RN ANS nº 561/2022 (efeito imediato, com comprovante e sem condicionamento a quitação).";
    }
  }

  return {
    status,
    modo,
    elegivel_ou_regular: elegivel,
    tempo_permanencia_meses: tempoMeses,
    permanencia_vitalicia: vitalicia,
    prazo_opcao_dias: prazoOpcao,
    dias_restantes_opcao: diasRestantes,
    alertas,
    criterios_atendidos: criterios,
    pendencias,
    resumo,
    prazos_legais: prazos,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const DEP_URG_MODOS = new Set([
  "inclusao_recem_nascido",
  "inclusao_filho_adotivo",
  "urgencia_em_carencia_cpt",
]);
const MOTIVOS_URGENCIA = new Set([
  "acidente_pessoal",
  "complicacao_gestacional",
  "urgencia_emergencia_geral",
]);

function parseStrictBool(value, fieldName, fallback) {
  if (value === undefined || value === null) return fallback;
  if (typeof value !== "boolean") {
    throw new Error(`'${fieldName}' deve ser booleano (recebido: ${typeof value}).`);
  }
  return value;
}

function parseStrictBoundedInt(value, fieldName, min, max, fallback) {
  if (value === undefined || value === null) return fallback;
  if (typeof value === "boolean" || typeof value === "object") {
    throw new Error(`'${fieldName}' deve ser inteiro válido.`);
  }
  let n;
  if (typeof value === "number") {
    if (!Number.isFinite(value) || !Number.isInteger(value)) {
      throw new Error(`'${fieldName}' deve ser número inteiro (recebido: ${value}).`);
    }
    n = value;
  } else if (typeof value === "string") {
    const trimmed = value.trim();
    if (!/^-?\d+$/.test(trimmed)) {
      throw new Error(`'${fieldName}' inteiro inválido: '${value}'.`);
    }
    n = Number(trimmed);
  } else {
    throw new Error(`'${fieldName}' deve ser inteiro válido (recebido: ${typeof value}).`);
  }
  if (!Number.isSafeInteger(n) || n < min || n > max) {
    throw new Error(`'${fieldName}' deve estar entre ${min} e ${max} (recebido: ${value}).`);
  }
  return n;
}

function parseStrictOptionalBoundedInt(value, fieldName, min, max) {
  if (value === undefined || value === null) return null;
  return parseStrictBoundedInt(value, fieldName, min, max, null);
}

function parseStrictEnum(value, fieldName, allowed, fallback) {
  if (value === undefined || value === null) return fallback;
  if (typeof value !== "string") {
    throw new Error(`'${fieldName}' deve ser string (recebido: ${typeof value}).`);
  }
  if (!allowed.has(value)) {
    throw new Error(`'${fieldName}' inválido: '${value}'.`);
  }
  return value;
}

function parseStrictOptionalIsoDate(value, fieldName) {
  if (value === undefined || value === null) return null;
  if (typeof value !== "string") {
    throw new Error(`'${fieldName}' deve ser string ISO AAAA-MM-DD (recebido: ${typeof value}).`);
  }
  const trimmed = value.trim();
  // addDaysIso valida estritamente o formato YYYY-MM-DD e existência no calendário UTC.
  return addDaysIso(trimmed, 0);
}

export function avaliarRnEUrgenciaCarenciaAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new Error("Entrada inválida para avaliarRnEUrgenciaCarenciaAns.");
  }
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const cfg = params.ans.dependentes_urgencia;
  const carUrgHoras = params.ans.carencias.urgencia_emergencia_horas;

  const modo = parseStrictEnum(rawInput.modo, "modo", DEP_URG_MODOS, "inclusao_recem_nascido");
  const dataEventoIso = parseStrictOptionalIsoDate(
    rawInput.data_evento_parto_ou_adocao,
    "data_evento_parto_ou_adocao",
  );
  const diasDesdeEvento = parseStrictBoundedInt(
    rawInput.dias_desde_evento,
    "dias_desde_evento",
    0,
    3650,
    0,
  );
  const possuiObst = parseStrictBool(
    rawInput.possui_segmentacao_hospitalar_obstetricia,
    "possui_segmentacao_hospitalar_obstetricia",
    true,
  );
  const carenciaPartoOk = parseStrictBool(
    rawInput.carencia_parto_titular_cumprida,
    "carencia_parto_titular_cumprida",
    true,
  );
  const idadeAdotivo = parseStrictOptionalBoundedInt(
    rawInput.idade_filho_adotivo_anos,
    "idade_filho_adotivo_anos",
    0,
    17,
  );

  const horasDesdeCont = parseStrictBoundedInt(
    rawInput.horas_desde_contratacao,
    "horas_desde_contratacao",
    0,
    20000,
    0,
  );
  const diasDesdeCont = parseStrictBoundedInt(
    rawInput.dias_desde_contratacao,
    "dias_desde_contratacao",
    0,
    36500,
    0,
  );
  const emCarenciaOuCpt = parseStrictBool(
    rawInput.em_carencia_geral_ou_cpt,
    "em_carencia_geral_ou_cpt",
    true,
  );
  const motivoUrgencia = parseStrictEnum(
    rawInput.motivo_urgencia,
    "motivo_urgencia",
    MOTIVOS_URGENCIA,
    "urgencia_emergencia_geral",
  );
  const possuiHosp = parseStrictBool(
    rawInput.possui_segmentacao_hospitalar,
    "possui_segmentacao_hospitalar",
    true,
  );
  const limitouOuNegou = parseStrictBool(
    rawInput.operadora_limitou_12h_ou_negou,
    "operadora_limitou_12h_ou_negou",
    false,
  );

  let status;
  let direitoConfigurado;
  let prazoLimiteDias = null;
  let diasRestantes = null;
  let dataLimiteIso = null;
  let coberturaIntegral = null;
  let limiteAmbHoras = null;
  let remocaoSus = false;
  const criterios = [];
  const alertas = [];
  const pendencias = [];
  const prazos = [];
  let resumo;

  if (modo === "inclusao_recem_nascido") {
    prazoLimiteDias = cfg.inclusao_rn_prazo_dias;
    const cobDias = cfg.cobertura_rn_pos_parto_dias;
    const dataLimiteCobIso = dataEventoIso !== null ? addDaysIso(dataEventoIso, cobDias) : null;
    dataLimiteIso = dataEventoIso !== null ? addDaysIso(dataEventoIso, prazoLimiteDias) : null;
    diasRestantes = prazoLimiteDias - diasDesdeEvento;

    prazos.push(
      {
        descricao: "Cobertura assistencial automática do recém-nascido pós-parto",
        prazo_quantidade: cobDias,
        unidade: "dias_corridos",
        data_limite: dataLimiteCobIso,
        base_legal: "Lei nº 9.656/1998, art. 12, III, 'a'",
      },
      {
        descricao: "Prazo para inclusão do recém-nascido sem nova carência",
        prazo_quantidade: prazoLimiteDias,
        unidade: "dias_corridos",
        data_limite: dataLimiteIso,
        base_legal: "Lei nº 9.656/1998, art. 12, III, 'b'",
      },
    );

    if (!possuiObst) {
      status = "nao_aplicavel";
      direitoConfigurado = false;
      coberturaIntegral = false;
      pendencias.push(
        "A cobertura automática nos primeiros 30 dias e a inclusão isenta de nova carência (Lei nº 9.656/1998, art. 12, III, 'a' e 'b') exigem plano com segmentação hospitalar com obstetrícia.",
      );
      alertas.push(
        "Sem segmentação obstétrica, avalie a inclusão contratual ordinária ou atendimento imediato pelo SUS.",
      );
      resumo =
        "Regra especial de recém-nascido não aplicável: plano sem segmentação hospitalar com obstetrícia.";
    } else {
      criterios.push(
        "Plano possui segmentação hospitalar com obstetrícia (Lei nº 9.656/1998, art. 12, III).",
      );
      if (diasDesdeEvento <= cobDias) {
        criterios.push(
          `Nos primeiros ${cobDias} dias após o parto, a cobertura assistencial do recém-nascido é automática pelo plano do titular (art. 12, III, 'a').`,
        );
      }

      if (diasDesdeEvento <= prazoLimiteDias) {
        criterios.push(
          `Dentro do prazo legal de ${prazoLimiteDias} dias para inclusão como dependente (${diasRestantes} dia(s) restante(s)).`,
        );
        if (carenciaPartoOk) {
          criterios.push(
            "Carência de parto do titular cumprida: inscrição do recém-nascido garantida sem novo período de carência (art. 12, III, 'b').",
          );
          status = "direito_configurado";
          direitoConfigurado = true;
          coberturaIntegral = true;
          resumo = `Direito configurado: inclusão do recém-nascido garantida sem nova carência (${diasRestantes} dia(s) restante(s) no prazo de ${prazoLimiteDias} dias).`;
        } else {
          pendencias.push("Carência de parto (300 dias) do titular ainda não cumprida.");
          alertas.push(
            "O recém-nascido aproveita a carência já cumprida pelo titular e cumpre apenas o período restante da cobertura obstétrica (art. 12, III, 'b'), ressalvado atendimento de urgência/emergência após 24h.",
          );
          status = "elegivel_com_ressalvas";
          direitoConfigurado = true;
          coberturaIntegral = false;
          resumo = `Inclusão do recém-nascido garantida no prazo de ${prazoLimiteDias} dias, herdando apenas a carência remanescente do titular (art. 12, III, 'b').`;
        }
      } else {
        const excesso = diasDesdeEvento - prazoLimiteDias;
        pendencias.push(
          `Prazo legal de ${prazoLimiteDias} dias após o nascimento expirado há ${excesso} dia(s).`,
        );
        alertas.push(
          "Após o prazo de 30 dias, a operadora pode exigir novas carências contratuais para o recém-nascido (salvo cláusula mais benéfica ou urgência/emergência após 24h).",
        );
        status = "elegivel_com_ressalvas";
        direitoConfigurado = false;
        coberturaIntegral = false;
        resumo = `Prazo de ${prazoLimiteDias} dias expirado há ${excesso} dia(s): inclusão fora da janela de isenção de nova carência (art. 12, III, 'b').`;
      }
    }
  } else if (modo === "inclusao_filho_adotivo") {
    prazoLimiteDias = cfg.inclusao_adotivo_prazo_dias;
    const idadeMax = cfg.inclusao_adotivo_idade_max_anos;
    dataLimiteIso = dataEventoIso !== null ? addDaysIso(dataEventoIso, prazoLimiteDias) : null;
    diasRestantes = prazoLimiteDias - diasDesdeEvento;

    prazos.push({
      descricao: "Prazo para inclusão de filho adotivo aproveitando carências do titular",
      prazo_quantidade: prazoLimiteDias,
      unidade: "dias_corridos",
      data_limite: dataLimiteIso,
      base_legal: "Lei nº 9.656/1998, art. 12, VII",
    });

    if (idadeAdotivo !== null && idadeAdotivo >= idadeMax) {
      status = "nao_aplicavel";
      direitoConfigurado = false;
      coberturaIntegral = false;
      pendencias.push(
        `Idade informada (${idadeAdotivo} anos) não atende ao requisito legal de ser menor de ${idadeMax} anos (Lei nº 9.656/1998, art. 12, VII).`,
      );
      alertas.push(
        "Para dependente com 12 anos ou mais, a inclusão segue as regras contratuais ordinárias, podendo haver cumprimento de carências.",
      );
      resumo = `Regra especial do art. 12, VII não aplicável: filho adotivo com ${idadeAdotivo} anos (exige menor de ${idadeMax} anos).`;
    } else {
      if (idadeAdotivo === null) {
        pendencias.push(
          `Confirme que o filho adotivo tem idade estritamente inferior a ${idadeMax} anos (Lei nº 9.656/1998, art. 12, VII).`,
        );
      } else {
        criterios.push(
          `Idade atendida (${idadeAdotivo} ano(s) < ${idadeMax} anos — art. 12, VII).`,
        );
      }

      if (diasDesdeEvento <= prazoLimiteDias) {
        criterios.push(
          `Dentro do prazo legal de ${prazoLimiteDias} dias da adoção (${diasRestantes} dia(s) restante(s)).`,
        );
      } else {
        const excesso = diasDesdeEvento - prazoLimiteDias;
        pendencias.push(
          `Prazo legal de ${prazoLimiteDias} dias após a adoção expirado há ${excesso} dia(s).`,
        );
        alertas.push(
          "Fora do prazo de 30 dias, a operadora pode exigir novas carências contratuais (salvo cláusula contratual mais benéfica).",
        );
      }

      if (pendencias.length === 0) {
        criterios.push(
          "Inclusão garantida aproveitando os períodos de carência já cumpridos pelo beneficiário adotante (art. 12, VII).",
        );
        status = "direito_configurado";
        direitoConfigurado = true;
        coberturaIntegral = true;
        resumo = `Direito configurado: inclusão de filho adotivo garantida aproveitando as carências já cumpridas pelo adotante (${diasRestantes} dia(s) restante(s)).`;
      } else {
        status = "elegivel_com_ressalvas";
        direitoConfigurado = false;
        coberturaIntegral = false;
        if (diasDesdeEvento > prazoLimiteDias) {
          const excesso = diasDesdeEvento - prazoLimiteDias;
          resumo = `Prazo de ${prazoLimiteDias} dias da adoção expirado há ${excesso} dia(s): sujeito a pendência(s).`;
        } else {
          resumo = `Elegível com ressalva: confirme que o filho adotivo é menor de ${idadeMax} anos (art. 12, VII).`;
        }
      }
    }
  } else {
    const limite12h = cfg.urgencia_limite_ambulatorial_horas;
    prazos.push({
      descricao: "Carência máxima para atendimento de urgência e emergência",
      prazo_quantidade: carUrgHoras,
      unidade: "horas",
      data_limite: null,
      base_legal: "Lei nº 9.656/1998, art. 12, V, 'c'; STJ Súmula nº 597",
    });

    const horasEfetivas = Math.max(horasDesdeCont, diasDesdeCont * 24);
    if (horasEfetivas < carUrgHoras) {
      const faltam = carUrgHoras - horasEfetivas;
      pendencias.push(
        `Carência máxima de ${carUrgHoras} horas para urgência/emergência ainda em curso (faltam ${faltam} hora(s)).`,
      );
      alertas.push(
        "EMERGÊNCIA IMEDIATA: em risco de morte ou sofrimento agudo, acione o SAMU (192), Bombeiros (193) ou procure a UPA/pronto-socorro SUS imediatamente.",
      );
      alertas.push(
        "STJ Súmula nº 597: é abusiva a cláusula contratual que fixa prazo superior a 24 horas para cobertura de urgência e emergência.",
      );
      status = "pendente_prazo";
      direitoConfigurado = false;
      coberturaIntegral = false;
      limiteAmbHoras = null;
      remocaoSus = false;
      resumo = `Carência inicial de ${carUrgHoras}h em curso (faltam ${faltam}h). Em emergência real, acione o SAMU 192 imediatamente.`;
    } else {
      criterios.push(
        `Carência máxima de ${carUrgHoras} horas para urgência/emergência já cumprida (tempo efetivo considerado: ${horasEfetivas} h; Lei nº 9.656/1998, art. 12, V, 'c'; STJ Súmula nº 597).`,
      );

      if (!emCarenciaOuCpt) {
        criterios.push(
          "Sem carência geral ou CPT vigente: cobertura integral obrigatória conforme a segmentação contratada (Lei nº 9.656/1998, art. 35-C).",
        );
        coberturaIntegral = true;
        limiteAmbHoras = null;
        remocaoSus = false;
        direitoConfigurado = true;
        if (limitouOuNegou) {
          alertas.push(
            "INDÍCIO DE ABUSIVIDADE: fora de carência/CPT e após 24h, a operadora não pode negar nem limitar o atendimento de urgência/emergência a 12 horas.",
          );
          status = "atencao_ou_indicio_abusividade";
          resumo =
            "Indício de abusividade: negativa ou limitação a 12h em atendimento fora de carência/CPT (art. 35-C).";
        } else {
          status = "direito_configurado";
          resumo =
            "Cobertura integral obrigatória configurada conforme a segmentação do plano (fora de carência/CPT).";
        }
      } else if (
        motivoUrgencia === "acidente_pessoal" ||
        motivoUrgencia === "complicacao_gestacional"
      ) {
        const isGestacional = motivoUrgencia === "complicacao_gestacional";
        const motivoLabel = isGestacional ? "complicação gestacional" : "acidente pessoal";
        const temSegmentacaoIntegral = possuiHosp && (isGestacional ? possuiObst : true);
        const segLabel = isGestacional ? "plano hospitalar com obstetrícia" : "plano hospitalar";
        if (temSegmentacaoIntegral) {
          criterios.push(
            `Art. 35-C da Lei nº 9.656/1998: ${motivoLabel} após 24h em ${segLabel} tem cobertura integral obrigatória, sem limite de ${limite12h} horas.`,
          );
          coberturaIntegral = true;
          limiteAmbHoras = null;
          remocaoSus = false;
          direitoConfigurado = true;
          if (limitouOuNegou) {
            alertas.push(
              `INDÍCIO DE ABUSIVIDADE: operadora limitou a ${limite12h}h ou negou cobertura em caso de ${motivoLabel} com direito à cobertura integral (art. 35-C / STJ Súmula nº 597).`,
            );
            status = "atencao_ou_indicio_abusividade";
            resumo = `Indício de abusividade: ${motivoLabel} em ${segLabel} após 24h exige cobertura integral, sem teto de ${limite12h}h.`;
          } else {
            status = "direito_configurado";
            resumo = `Cobertura integral obrigatória configurada para ${motivoLabel} (art. 35-C, Lei nº 9.656/1998; sem limite de ${limite12h}h).`;
          }
        } else {
          prazos.push({
            descricao: "Limite de estabilização ambulatorial em urgência/emergência",
            prazo_quantidade: limite12h,
            unidade: "horas",
            data_limite: null,
            base_legal: "Resolução CONSU nº 13/1998",
          });
          let resumoParcial;
          if (!possuiHosp) {
            criterios.push(
              `Plano sem segmentação hospitalar (ambulatorial): atendimento garantido por até ${limite12h} horas para estabilização clínica.`,
            );
            resumoParcial = `Plano sem segmentação hospitalar: garantia de estabilização por até ${limite12h}h e obrigação de remoção segura para o SUS (CONSU nº 13/1998).`;
          } else {
            criterios.push(
              `Plano hospitalar sem segmentação obstétrica: em complicação gestacional durante carência/CPT, há garantia de estabilização por até ${limite12h} horas (Resolução CONSU nº 13/1998).`,
            );
            resumoParcial = `Plano sem segmentação obstétrica: em complicação gestacional, garantia de estabilização por até ${limite12h}h e obrigação de remoção segura para o SUS (CONSU nº 13/1998).`;
          }
          if (isGestacional) {
            alertas.push(
              "ATENÇÃO (urgência obstétrica / risco iminente de vida): em emergência obstétrica com risco à gestante ou ao bebê, o atendimento imediato para estabilização não pode ser recusado; havendo necessidade de internação obstétrica não coberta, a operadora deve garantir remoção segura ao SUS ou, na impossibilidade clínica de transferência, manter suporte vital até estabilização.",
            );
          }
          alertas.push(
            `Resolução CONSU nº 13/1998: encerradas as ${limite12h} horas ou havendo necessidade de internação, a operadora tem obrigação de remoção segura (ambulância e equipe habilitada) para unidade pública (SUS).`,
          );
          alertas.push(
            "STJ Súmula nº 597: é abusiva a cláusula contratual de carência superior a 24 horas para casos de urgência e emergência.",
          );
          if (limitouOuNegou) {
            alertas.push(
              `Verifique se houve negativa antes de completar as ${limite12h} horas ou recusa de remoção segura para o SUS; em qualquer desses casos, registre NIP na ANS.`,
            );
          }
          status = "elegivel_com_ressalvas";
          direitoConfigurado = true;
          coberturaIntegral = false;
          limiteAmbHoras = limite12h;
          remocaoSus = true;
          resumo = resumoParcial;
        }
      } else {
        prazos.push({
          descricao:
            "Limite de estabilização ambulatorial em urgência/emergência durante carência/CPT",
          prazo_quantidade: limite12h,
          unidade: "horas",
          data_limite: null,
          base_legal: "Resolução CONSU nº 13/1998",
        });
        criterios.push(
          `Em carência geral ou CPT após 24h, é obrigatório o atendimento ambulatorial de urgência/emergência por até ${limite12h} horas (Resolução CONSU nº 13/1998).`,
        );
        alertas.push(
          `Resolução CONSU nº 13/1998: se houver necessidade de internação ou ultrapassadas ${limite12h} horas, a operadora deve garantir remoção segura às suas expensas até unidade do SUS.`,
        );
        alertas.push(
          "STJ Súmula nº 597: cláusula contratual de carência superior a 24 horas para urgência/emergência é abusiva.",
        );
        if (limitouOuNegou) {
          alertas.push(
            `Verifique se a operadora recusou o atendimento antes das ${limite12h} horas ou deixou de prover remoção segura ao SUS; se sim, registre NIP na ANS imediatamente.`,
          );
        }
        status = "elegivel_com_ressalvas";
        direitoConfigurado = true;
        coberturaIntegral = false;
        limiteAmbHoras = limite12h;
        remocaoSus = true;
        resumo = `Em carência/CPT após 24h: garantia de até ${limite12h}h de atendimento ambulatorial e remoção segura para o SUS (CONSU nº 13/1998).`;
      }
    }
  }

  return {
    status,
    modo,
    direito_configurado: direitoConfigurado,
    prazo_limite_dias: prazoLimiteDias,
    dias_restantes_ou_excedidos: diasRestantes,
    data_limite_iso: dataLimiteIso,
    cobertura_integral_obrigatoria: coberturaIntegral,
    limite_ambulatorial_horas: limiteAmbHoras,
    obrigacao_remocao_segura_sus: remocaoSus,
    criterios_atendidos: criterios,
    alertas,
    pendencias,
    resumo,
    prazos_legais: prazos,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const REEMBOLSO_REDE_MODOS = new Set([
  "reembolso",
  "coparticipacao_franquia",
  "descredenciamento_hospitalar",
]);
const MOTIVOS_REEMBOLSO = new Set([
  "livre_escolha_contratual",
  "indisponibilidade_rede_rn566",
  "urgencia_emergencia_sem_rede",
]);

const STRICT_US_DEC_RE = /^([+-])?(?:(\d+)(?:\.(\d+))?|\.(\d+))$/;
const STRICT_BR_THOUSANDS_RE = /^([+-])?(\d{1,3}(?:\.\d{3})+)(?:,(\d+))?$/;
const STRICT_BR_COMMA_RE = /^([+-])?(?:(\d+)(?:,(\d+))?|,(\d+))$/;

function parseStrictOptionalDecimal(value, fieldName, allowZero = false) {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean" || typeof value === "object") {
    throw new Error(`'${fieldName}' deve ser decimal válido.`);
  }
  let rawStr;
  if (typeof value === "number") {
    if (!Number.isFinite(value) || !Number.isInteger(value) || !Number.isSafeInteger(value)) {
      throw new Error(
        `'${fieldName}' deve ser string decimal ou inteiro seguro (recebido: ${value}).`,
      );
    }
    rawStr = String(value);
  } else if (typeof value === "string") {
    rawStr = value.trim();
    if (!rawStr) {
      throw new Error(`'${fieldName}' decimal não pode ser vazio.`);
    }
  } else {
    throw new Error(`'${fieldName}' deve ser decimal válido (recebido: ${typeof value}).`);
  }

  let normalized;
  if (rawStr.includes(",") && rawStr.includes(".")) {
    const brMatch = STRICT_BR_THOUSANDS_RE.exec(rawStr);
    if (!brMatch) {
      throw new Error(`'${fieldName}' decimal inválido: '${value}'.`);
    }
    const sign = brMatch[1] ?? "";
    const intPart = brMatch[2].replace(/\./g, "");
    const fracPart = brMatch[3] ?? "";
    normalized = fracPart ? `${sign}${intPart}.${fracPart}` : `${sign}${intPart}`;
  } else if (rawStr.includes(",")) {
    const commaMatch = STRICT_BR_COMMA_RE.exec(rawStr);
    if (!commaMatch) {
      throw new Error(`'${fieldName}' decimal inválido: '${value}'.`);
    }
    const sign = commaMatch[1] ?? "";
    const intPart = commaMatch[2] ?? "0";
    const fracPart = commaMatch[3] ?? commaMatch[4] ?? "";
    normalized = fracPart ? `${sign}${intPart}.${fracPart}` : `${sign}${intPart}`;
  } else {
    const usMatch = STRICT_US_DEC_RE.exec(rawStr);
    if (!usMatch) {
      throw new Error(`'${fieldName}' decimal inválido: '${value}'.`);
    }
    const sign = usMatch[1] ?? "";
    const intPart = usMatch[2] ?? "0";
    const fracPart = usMatch[3] ?? usMatch[4] ?? "";
    normalized = fracPart ? `${sign}${intPart}.${fracPart}` : `${sign}${intPart}`;
  }

  const m = STRICT_US_DEC_RE.exec(normalized);
  if (!m) {
    throw new Error(`'${fieldName}' decimal inválido: '${value}'.`);
  }
  const signVal = m[1] === "-" ? -1n : 1n;
  const intDigits = m[2] ?? "0";
  const fracDigits = m[3] ?? m[4] ?? "";
  const combined = (intDigits + fracDigits).replace(/^0+(?=\d)/, "") || "0";
  const intVal = signVal * BigInt(combined);
  const scale = fracDigits.length;

  if (intVal < 0n || (!allowZero && intVal === 0n)) {
    const op = allowZero ? ">= 0" : "> 0";
    throw new Error(`'${fieldName}' deve ser ${op} (recebido: ${value}).`);
  }
  return { intVal, scale };
}

function mulParts(a, b) {
  return { intVal: a.intVal * b.intVal, scale: a.scale + b.scale };
}

function cmpParts(a, b) {
  const maxScale = Math.max(a.scale, b.scale);
  const va = a.intVal * 10n ** BigInt(maxScale - a.scale);
  const vb = b.intVal * 10n ** BigInt(maxScale - b.scale);
  if (va < vb) return -1;
  if (va > vb) return 1;
  return 0;
}

function scaledPartsToCents(parts) {
  if (parts.scale === 2) return parts.intVal;
  if (parts.scale < 2) return parts.intVal * 10n ** BigInt(2 - parts.scale);
  return divHalfUpBigInt(parts.intVal, 10n ** BigInt(parts.scale - 2));
}

function formatPartsBrl(parts) {
  return formatBrlFromCents(scaledPartsToCents(parts));
}

function pctPartsToScale2(numParts, denParts) {
  const num = numParts.intVal * 10n ** BigInt(4 + denParts.scale);
  const den = denParts.intVal * 10n ** BigInt(numParts.scale);
  return divHalfUpBigInt(num, den);
}

export function avaliarReembolsoEDescredenciamentoAns(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new Error("Entrada inválida para avaliarReembolsoEDescredenciamentoAns.");
  }
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const cfg = params.ans.reembolso_rede;

  const modo = parseStrictEnum(rawInput.modo, "modo", REEMBOLSO_REDE_MODOS, "reembolso");
  const motivoReembolso = parseStrictEnum(
    rawInput.motivo_reembolso,
    "motivo_reembolso",
    MOTIVOS_REEMBOLSO,
    "livre_escolha_contratual",
  );
  const valorPago = parseStrictOptionalDecimal(rawInput.valor_pago_brl, "valor_pago_brl", false);
  const valorUs = parseStrictOptionalDecimal(
    rawInput.valor_unidade_servico_brl,
    "valor_unidade_servico_brl",
    false,
  );
  const multiploReemb = parseStrictOptionalDecimal(
    rawInput.multiplo_reembolso,
    "multiplo_reembolso",
    false,
  );
  const qtdUs = parseStrictOptionalDecimal(rawInput.quantidade_us, "quantidade_us", false);
  const diasProtocolo = parseStrictBoundedInt(
    rawInput.dias_corridos_desde_protocolo,
    "dias_corridos_desde_protocolo",
    0,
    3650,
    0,
  );

  const valorProc = parseStrictOptionalDecimal(
    rawInput.valor_procedimento_brl,
    "valor_procedimento_brl",
    false,
  );
  const valorCopart = parseStrictOptionalDecimal(
    rawInput.valor_coparticipacao_cobrado_brl,
    "valor_coparticipacao_cobrado_brl",
    true,
  );
  const possuiTetoClaro = parseStrictBool(
    rawInput.possui_teto_contratual_claro,
    "possui_teto_contratual_claro",
    true,
  );
  const internacaoPct = parseStrictBool(
    rawInput.internacao_cobranca_percentual,
    "internacao_cobranca_percentual",
    false,
  );

  const diasAviso = parseStrictBoundedInt(
    rawInput.dias_aviso_previo_operadora,
    "dias_aviso_previo_operadora",
    0,
    3650,
    30,
  );
  const substEquivalente = parseStrictBool(
    rawInput.substituto_equivalente_informado,
    "substituto_equivalente_informado",
    true,
  );
  const substLimitrofe = parseStrictBool(
    rawInput.substituto_mesmo_municipio_ou_limitrofe,
    "substituto_mesmo_municipio_ou_limitrofe",
    true,
  );
  const beneficiarioInternado = parseStrictBool(
    rawInput.beneficiario_internado_no_hospital,
    "beneficiario_internado_no_hospital",
    false,
  );
  const diasDesdeDescred = parseStrictBoundedInt(
    rawInput.dias_desde_descredenciamento,
    "dias_desde_descredenciamento",
    0,
    3650,
    0,
  );

  let status;
  let regular;
  let reembolsoBrl = null;
  let diferencaBrl = null;
  let pctCopart = null;
  let prazoExcedido = null;
  let portDisponivel = null;
  let diasRestantesPort = null;
  const criterios = [];
  const alertas = [];
  const pendencias = [];
  const prazos = [];
  let resumo;

  if (modo === "reembolso") {
    const prazoDias = cfg.reembolso_prazo_dias_corridos;
    prazoExcedido = diasProtocolo > prazoDias;
    prazos.push({
      descricao: "Prazo máximo para pagamento do reembolso",
      prazo_quantidade: prazoDias,
      unidade: "dias_corridos",
      data_limite: null,
      base_legal: "Lei nº 9.656/1998, art. 12, VI; RN ANS nº 566/2022",
    });

    if (prazoExcedido) {
      const excesso = diasProtocolo - prazoDias;
      alertas.push(
        `Prazo legal de ${prazoDias} dias corridos para pagamento do reembolso excedido em ${excesso} dia(s).`,
      );
    } else {
      const restantes = prazoDias - diasProtocolo;
      criterios.push(
        `Prazo legal de reembolso em curso/cumprido (${diasProtocolo}/${prazoDias} dias corridos; ${restantes} dia(s) restante(s)).`,
      );
    }

    if (
      motivoReembolso === "indisponibilidade_rede_rn566" ||
      motivoReembolso === "urgencia_emergencia_sem_rede"
    ) {
      const motivoLabel =
        motivoReembolso === "indisponibilidade_rede_rn566"
          ? "indisponibilidade de rede (RN ANS nº 566/2022)"
          : "urgência ou emergência sem rede disponível (Lei nº 9.656/1998, art. 12, VI)";
      criterios.push(
        `Direito a reembolso integral obrigatório por ${motivoLabel}, sem aplicação de tabela contratual.`,
      );
      if (valorPago !== null) {
        const pagoCents = scaledPartsToCents(valorPago);
        reembolsoBrl = formatBrlFromCents(pagoCents);
        diferencaBrl = formatBrlFromCents(0n);
        criterios.push(
          `Valor integral estimado para reembolso: ${reembolsoBrl} (diferença não reembolsada: ${diferencaBrl}).`,
        );
      } else {
        pendencias.push(
          "Informe o valor efetivamente pago ('valor_pago_brl') para calcular o reembolso integral em reais.",
        );
      }

      if (prazoExcedido) {
        status = "atencao_ou_indicio_abusividade";
        regular = false;
        resumo = `Indício de irregularidade: reembolso integral obrigatório (${motivoLabel}) com prazo de ${prazoDias} dias corridos excedido.`;
      } else {
        status = "direito_configurado";
        regular = true;
        resumo =
          reembolsoBrl !== null
            ? `Reembolso integral obrigatório configurado por ${motivoLabel}: ${reembolsoBrl}.`
            : `Reembolso integral obrigatório configurado por ${motivoLabel}.`;
      }
    } else {
      if (valorUs !== null && multiploReemb !== null && qtdUs !== null) {
        const tabelaParts = mulParts(mulParts(valorUs, multiploReemb), qtdUs);
        const tabelaCents = scaledPartsToCents(tabelaParts);
        const tabelaBrl = formatBrlFromCents(tabelaCents);
        criterios.push(
          `Cálculo pela tabela contratual (US x múltiplo x quantidade): ${tabelaBrl}.`,
        );
        if (valorPago !== null) {
          const pagoCents = scaledPartsToCents(valorPago);
          const reembCents = pagoCents < tabelaCents ? pagoCents : tabelaCents;
          const diffCents = pagoCents - reembCents;
          reembolsoBrl = formatBrlFromCents(reembCents);
          diferencaBrl = formatBrlFromCents(diffCents);
          if (pagoCents > tabelaCents) {
            alertas.push(
              `Na livre escolha contratual, o reembolso é limitado à tabela do contrato (${reembolsoBrl}); diferença não reembolsada estimada em ${diferencaBrl}.`,
            );
          } else {
            criterios.push(
              `Valor pago (${formatBrlFromCents(pagoCents)}) está dentro do teto da tabela contratual (${tabelaBrl}).`,
            );
          }
        } else {
          reembolsoBrl = tabelaBrl;
          pendencias.push(
            "Informe 'valor_pago_brl' para apurar eventual diferença não reembolsada em relação ao teto da tabela.",
          );
        }
      } else {
        pendencias.push(
          "Para calcular o reembolso de livre escolha pela tabela contratual, informe 'valor_unidade_servico_brl', 'multiplo_reembolso' e 'quantidade_us'.",
        );
      }

      if (prazoExcedido) {
        status = "atencao_ou_indicio_abusividade";
        regular = false;
        resumo = `Indício de irregularidade: prazo de ${prazoDias} dias corridos para reembolso contratual excedido.`;
      } else if (pendencias.length > 0) {
        status = "elegivel_com_ressalvas";
        regular = true;
        resumo =
          "Reembolso por livre escolha contratual dentro do prazo, com dados pendentes para fechamento do cálculo.";
      } else {
        status = "regular";
        regular = true;
        resumo = `Reembolso por livre escolha contratual estimado em ${reembolsoBrl} (dentro do prazo de ${prazoDias} dias corridos).`;
      }
    }
  } else if (modo === "coparticipacao_franquia") {
    if (valorProc !== null && valorCopart !== null) {
      pctCopart = fromCents(pctPartsToScale2(valorCopart, valorProc));
      if (cmpParts(valorCopart, valorProc) >= 0) {
        alertas.push(
          `INDÍCIO DE ABUSIVIDADE (Resolução CONSU nº 8/1998, art. 2º, VII): coparticipação/franquia (${formatPartsBrl(valorCopart)}) igual ou superior ao valor do procedimento (${formatPartsBrl(valorProc)} — ${pctCopart}%), caracterizando financiamento integral vedado.`,
        );
      } else {
        criterios.push(
          `Coparticipação/franquia (${formatPartsBrl(valorCopart)}) representa ${pctCopart}% do valor do procedimento (${formatPartsBrl(valorProc)}), abaixo do financiamento integral.`,
        );
      }
    } else {
      pendencias.push(
        "Informe 'valor_procedimento_brl' e 'valor_coparticipacao_cobrado_brl' para auditar o percentual efetivo cobrado.",
      );
    }

    if (internacaoPct) {
      alertas.push(
        "INDÍCIO DE ABUSIVIDADE (Resolução CONSU nº 8/1998, art. 2º, VI): é vedada a cobrança de fator moderador em percentual nas internações, salvo em internação psiquiátrica após o 30º dia.",
      );
    } else {
      criterios.push(
        "Sem cobrança de fator moderador em percentual em internação (Resolução CONSU nº 8/1998, art. 2º, VI).",
      );
    }

    if (!possuiTetoClaro) {
      alertas.push(
        "Falta de clareza ou de teto financeiro contratual expõe o beneficiário a cobrança imprevisível e pode configurar prática abusiva (CDC, art. 6º, III; Resolução CONSU nº 8/1998).",
      );
    } else {
      criterios.push("Contrato prevê teto financeiro ou regra clara de coparticipação/franquia.");
    }

    if (alertas.length > 0) {
      status = "atencao_ou_indicio_abusividade";
      regular = false;
      resumo = `${alertas.length} alerta(s) identificado(s) na auditoria de coparticipação/franquia (Resolução CONSU nº 8/1998).`;
    } else if (pendencias.length > 0) {
      status = "elegivel_com_ressalvas";
      regular = true;
      resumo =
        "Sem alerta contratual informado; informe valores do procedimento e da coparticipação para calcular o percentual exato.";
    } else {
      status = "regular";
      regular = true;
      resumo = `Coparticipação/franquia regular segundo os parâmetros informados (${pctCopart}% do procedimento).`;
    }
  } else {
    const avisoDias = cfg.descredenciamento_aviso_previo_dias;
    const portDias = cfg.descredenciamento_portabilidade_especial_dias;
    prazos.push(
      {
        descricao: "Aviso prévio mínimo da operadora para descredenciamento hospitalar",
        prazo_quantidade: avisoDias,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "Lei nº 9.656/1998, art. 17, § 1º; RN ANS nº 585/2023",
      },
      {
        descricao: "Prazo para portabilidade especial por descredenciamento hospitalar",
        prazo_quantidade: portDias,
        unidade: "dias_corridos",
        data_limite: null,
        base_legal: "RN ANS nº 585/2023",
      },
    );

    if (diasAviso >= avisoDias) {
      criterios.push(
        `Aviso prévio da operadora cumprido (${diasAviso} >= ${avisoDias} dias — Lei nº 9.656/1998, art. 17, § 1º).`,
      );
    } else {
      alertas.push(
        `Aviso prévio insuficiente: operadora comunicou com ${diasAviso} dia(s), abaixo do mínimo legal de ${avisoDias} dias (Lei nº 9.656/1998, art. 17, § 1º).`,
      );
    }

    if (substEquivalente) {
      criterios.push(
        "Operadora informou hospital substituto equivalente (Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023).",
      );
    } else {
      alertas.push(
        "Ausência de indicação de hospital substituto equivalente pela operadora (Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023).",
      );
    }

    if (substLimitrofe) {
      criterios.push(
        "Prestador substituto localizado no mesmo município ou município limítrofe (RN ANS nº 585/2023).",
      );
    } else {
      alertas.push(
        "Prestador substituto fora do mesmo município ou limítrofe em desacordo com a regra de equivalência geográfica (RN ANS nº 585/2023).",
      );
    }

    if (beneficiarioInternado) {
      criterios.push(
        "OBRIGAÇÃO DE MANUTENÇÃO DA INTERNAÇÃO ATÉ A ALTA MÉDICA sob responsabilidade integral da operadora (Lei nº 9.656/1998, art. 17, § 2º).",
      );
      alertas.push(
        "Beneficiário internado no hospital descredenciado: a operadora NÃO pode interromper a internação nem cobrar diferença até a alta médica definitiva (art. 17, § 2º).",
      );
    }

    diasRestantesPort = portDias - diasDesdeDescred;
    portDisponivel = diasDesdeDescred <= portDias;
    if (portDisponivel) {
      criterios.push(
        `Portabilidade especial (RN ANS nº 585/2023) disponível por mais ${diasRestantesPort} dia(s), sem exigência de faixa de preço compatível (consulte avaliar_carencias_e_portabilidade_ans).`,
      );
    } else {
      const excessoPort = diasDesdeDescred - portDias;
      pendencias.push(
        `Prazo de ${portDias} dias para portabilidade especial por descredenciamento hospitalar (RN ANS nº 585/2023) expirado há ${excessoPort} dia(s).`,
      );
    }

    const irregularRede = diasAviso < avisoDias || !substEquivalente || !substLimitrofe;
    if (irregularRede) {
      status = "atencao_ou_indicio_abusividade";
      regular = false;
      resumo =
        "Indício de irregularidade no descredenciamento hospitalar (Lei nº 9.656/1998, art. 17; RN ANS nº 585/2023).";
    } else if (beneficiarioInternado) {
      status = "direito_configurado";
      regular = true;
      resumo =
        "Direito à manutenção da internação até a alta médica sob responsabilidade integral da operadora (Lei nº 9.656/1998, art. 17, § 2º).";
    } else {
      status = "regular";
      regular = true;
      resumo = portDisponivel
        ? `Requisitos formais do descredenciamento hospitalar atendidos; portabilidade especial RN 585/2023 disponível (${diasRestantesPort} dia(s) restante(s)).`
        : "Requisitos formais do descredenciamento hospitalar atendidos.";
    }
  }

  return {
    status,
    modo,
    regular,
    valor_reembolso_estimado_brl: reembolsoBrl,
    diferenca_nao_reembolsada_brl: diferencaBrl,
    percentual_coparticipacao: pctCopart,
    prazo_reembolso_excedido: prazoExcedido,
    portabilidade_especial_rn585_disponivel: portDisponivel,
    dias_restantes_portabilidade_rn585: diasRestantesPort,
    criterios_atendidos: criterios,
    alertas,
    pendencias,
    resumo,
    prazos_legais: prazos,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

// ============================================================================
// Consulta offline de operadoras ANS (CADOP, IDSS, IGR e TR/NIP)
// Paridade exata com src/saude_br/ans/operadoras.py.
// ============================================================================

export const OPERADORAS_ANS_CACHE_DEFAULT = "saude-br-ans-operadoras-v1";
export const AVISO_NAO_COMERCIAL_OPERADORAS_ANS =
  "Aviso não comercial: este resultado NÃO faz recomendação comercial de contratação nem " +
  "ranking promocional de operadoras. Exibe exclusivamente indicadores públicos oficiais da " +
  "ANS (CADOP, IDSS e IGR/NIP) com suas respectivas datas de referência.";

export const OPERADORAS_ANS_CITATIONS = Object.freeze([
  Object.freeze({
    norma: "Portal de Dados Abertos da ANS (CADOP)",
    dispositivo: "Cadastro de operadoras ativas e canceladas",
    url_oficial:
      "https://www.gov.br/ans/pt-br/acesso-a-informacao/perfil-do-setor/dados-abertos-1",
    resumo:
      "Base pública oficial de pessoas jurídicas reguladas pela ANS com registro, " +
      "situação cadastral, modalidade e município/UF.",
  }),
  Object.freeze({
    norma: "Programa de Qualificação de Operadoras — IDSS (ANS)",
    dispositivo: "Índice de Desempenho da Saúde Suplementar (escala 0,0000 a 1,0000)",
    url_oficial:
      "https://www.gov.br/ans/pt-br/assuntos/informacoes-e-avaliacoes-de-operadoras/qualificacao-ans",
    resumo:
      "Avaliação anual oficial do desempenho das operadoras com indicação explícita " +
      "do ano-base de referência.",
  }),
  Object.freeze({
    norma: "RN ANS nº 641, de 05/08/2025 e RN ANS nº 489/2022",
    dispositivo: "Arts. 101 e 102 (Índice Geral de Reclamações — IGR)",
    url_oficial:
      "https://www.gov.br/ans/pt-br/assuntos/informacoes-e-avaliacoes-de-operadoras/indice-geral-de-reclamacoes-igr",
    resumo:
      "Disciplina o IGR e a Meta de Excelência (2,4 médico-hospitalares e 0,6 " +
      "exclusivamente odontológicas); administradoras de benefícios não possuem " +
      "IGR calculado (RN ANS nº 515/2022, art. 2º).",
  }),
  Object.freeze({
    norma: "RN ANS nº 483, de 29/03/2022",
    dispositivo: "Arts. 5º, 12, 14 e 20 (Notificação de Intermediação Preliminar — NIP)",
    url_oficial:
      "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1",
    resumo:
      "Regulamenta classificação, natureza (Assistencial e Não Assistencial), " +
      "taxa de resolutividade e prazos da NIP (5 dias úteis assistencial e " +
      "10 dias úteis não assistencial).",
  }),
  Object.freeze({
    norma: "RN ANS nº 623/2024",
    dispositivo: "Atendimento, solicitação, autorização e negativa de procedimentos",
    url_oficial:
      "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1",
    resumo:
      "Disciplina relacionamento com beneficiários, emissão de protocolo e prazos " +
      "de resposta às solicitações e negativas de cobertura (Disque ANS: 0800 701 9656).",
  }),
]);

const OPERADORA_SAFE_FILENAME_RE = /^[a-z0-9][a-z0-9._-]*\.json\.gz$/;
const OPERADORA_SHA256_RE = /^[0-9a-f]{64}$/;
const OPERADORA_REGISTRO_ANS_RE = /^[0-9]{6}$/;
const OPERADORA_ANO_RE = /^[0-9]{4}$/;
const OPERADORA_COMPETENCIA_RE = /^[0-9]{4}-(?:0[1-9]|1[0-2])$/;
const OPERADORA_ISO_DATE_RE = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;
const OPERADORA_STRICT_DEC_RE = /^[0-9]+(?:\.[0-9]+)?$/;
const OPERADORA_CTRL_CHAR_RE = /[\x00-\x1f\x7f]/;
const OPERADORA_SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:/;
const OPERADORA_REQUIRED_ROW_LEN = 15;
const OPERADORA_MAX_INT_DIGITS = 12;
const OPERADORA_MAX_FRAC_DIGITS = 12;
const OPERADORA_MAX_IGR_SCALED = 99999999999999n;

const OPERADORA_VALID_UFS = new Set([
  "AC",
  "AL",
  "AM",
  "AP",
  "BA",
  "CE",
  "DF",
  "ES",
  "GO",
  "MA",
  "MG",
  "MS",
  "MT",
  "PA",
  "PB",
  "PE",
  "PI",
  "PR",
  "RJ",
  "RN",
  "RO",
  "RR",
  "RS",
  "SC",
  "SE",
  "SP",
  "TO",
]);
const OPERADORA_SITUACOES = new Set(["todas", "ativa", "cancelada"]);
const OPERADORA_ALLOWED_INPUT_KEYS = new Set(["consulta", "uf", "situacao", "limite"]);
const OPERADORA_ALLOWED_OPTIONS_KEYS = new Set(["payload", "paramsBundle"]);
const OPERADORA_ALLOWED_LOAD_OPTS_KEYS = new Set(["baseUrl", "cacheName"]);
const OPERADORA_ALLOWED_PAYLOAD_KEYS = new Set([
  "schema_version",
  "snapshot_tag",
  "ano_base_idss",
  "competencia_igr",
  "competencia_nip",
  "modalidades",
  "ufs",
  "municipios",
  "rows",
]);
const OPERADORA_ALLOWED_MANIFEST_KEYS = new Set([
  "schema_version",
  "dataset",
  "snapshot_tag",
  "generated_at",
  "filename",
  "sha256",
  "byte_size",
  "record_count",
  "active_count",
  "canceled_count",
  "ano_base_idss",
  "competencia_igr",
  "competencia_nip",
  "stats",
]);

const _operadorasAnsMemCache = new Map();

function isStrictPlainObjectOperadora(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) === Object.prototype
  );
}

function deepFreezeOperadora(obj) {
  if (obj === null || typeof obj !== "object") return obj;
  for (const key of Reflect.ownKeys(obj)) {
    deepFreezeOperadora(obj[key]);
  }
  return Object.freeze(obj);
}

function assertAllowedKeysOperadora(obj, allowedSet, label) {
  for (const key of Reflect.ownKeys(obj)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Campo Symbol não permitido em ${label}: ${String(key)}.`);
    }
    if (!allowedSet.has(key)) {
      throw new Error(`Campo desconhecido em ${label}: '${key}'.`);
    }
  }
}

function parseStrictSafeIntOperadora(value, label, minVal, maxVal) {
  if (typeof value !== "number") {
    throw new TypeError(`'${label}' deve ser inteiro seguro.`);
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${label}' não aceita -0.`);
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(`'${label}' deve ser inteiro seguro.`);
  }
  if (value < minVal || value > maxVal) {
    throw new RangeError(`'${label}' deve estar entre ${minVal} e ${maxVal}.`);
  }
  return value;
}

function foldOperadoraAnsText(value) {
  return String(value)
    .normalize("NFKD")
    .replace(/[^\x00-\x7F]/g, "")
    .toLowerCase()
    .trim()
    .replace(/\s+/g, " ");
}

function validateOperadoraStrTable(value, name) {
  if (!Array.isArray(value)) {
    throw new Error(`Payload operadoras ANS inválido: '${name}' deve ser lista de strings.`);
  }
  const out = [];
  for (let i = 0; i < value.length; i += 1) {
    if (!Object.hasOwn(value, i) || typeof value[i] !== "string") {
      throw new Error(`Payload operadoras ANS inválido: '${name}[${i}]' deve ser string.`);
    }
    out.push(value[i]);
  }
  return out;
}

function validateOperadoraOptionalPattern(value, re, label) {
  if (value === null) return null;
  if (typeof value !== "string" || !re.test(value)) {
    throw new Error(`Payload operadoras ANS inválido: '${label}' malformado (${String(value)}).`);
  }
  return value;
}

function validateOperadoraOptionalIsoDate(value, label) {
  if (value === null) return null;
  if (typeof value !== "string") {
    throw new Error(`Payload operadoras ANS inválido: '${label}' inválido.`);
  }
  const m = OPERADORA_ISO_DATE_RE.exec(value);
  if (!m) {
    throw new Error(`Payload operadoras ANS inválido: '${label}' inválido (${value}).`);
  }
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (y < 1 || y > 9999) {
    throw new Error(
      `Payload operadoras ANS inválido: '${label}' ano fora de faixa (${value}).`,
    );
  }
  const check = new Date(0);
  check.setUTCFullYear(y, mo - 1, d);
  if (
    check.getUTCFullYear() !== y ||
    check.getUTCMonth() + 1 !== mo ||
    check.getUTCDate() !== d
  ) {
    throw new Error(
      `Payload operadoras ANS inválido: '${label}' inexistente no calendário (${value}).`,
    );
  }
  return value;
}

function validateOperadoraOptionalDecimal(value, label, scale, maxScaled) {
  if (value === null) return null;
  if (typeof value !== "string" || !OPERADORA_STRICT_DEC_RE.test(value)) {
    throw new Error(`Payload operadoras ANS inválido: '${label}' inválido (${String(value)}).`);
  }
  const dotIdx = value.indexOf(".");
  const intPart = dotIdx === -1 ? value : value.slice(0, dotIdx);
  const fracPart = dotIdx === -1 ? "" : value.slice(dotIdx + 1);
  const trimmedInt = intPart.replace(/^0+/, "") || "0";
  if (trimmedInt.length > OPERADORA_MAX_INT_DIGITS || fracPart.length > OPERADORA_MAX_FRAC_DIGITS) {
    throw new RangeError(
      `Payload operadoras ANS inválido: '${label}' excede precisão máxima (${value}).`,
    );
  }
  const fracLen = fracPart.length;
  const rawBig = BigInt(intPart + fracPart);
  const rawPow = 10n ** BigInt(fracLen);
  const targetPow = 10n ** BigInt(scale);
  if (maxScaled !== null && rawBig * targetPow > maxScaled * rawPow) {
    throw new RangeError(`Payload operadoras ANS inválido: '${label}' fora de faixa (${value}).`);
  }
  const rounded =
    fracLen <= scale
      ? rawBig * 10n ** BigInt(scale - fracLen)
      : divHalfUpBigInt(rawBig, 10n ** BigInt(fracLen - scale));
  if (maxScaled !== null && rounded > maxScaled) {
    throw new RangeError(`Payload operadoras ANS inválido: '${label}' fora de faixa (${value}).`);
  }
  const intOut = rounded / targetPow;
  const fracOut = (rounded % targetPow).toString().padStart(scale, "0");
  return `${intOut}.${fracOut}`;
}

function validateAndDecodeOperadorasPayload(payload) {
  if (!isStrictPlainObjectOperadora(payload)) {
    throw new TypeError("Payload operadoras ANS inválido: objeto JSON esperado.");
  }
  assertAllowedKeysOperadora(payload, OPERADORA_ALLOWED_PAYLOAD_KEYS, "payload operadoras ANS");

  if (Object.hasOwn(payload, "schema_version")) {
    parseStrictSafeIntOperadora(payload.schema_version, "schema_version", 2, 2);
  }
  if (Object.hasOwn(payload, "snapshot_tag") && typeof payload.snapshot_tag !== "string") {
    throw new TypeError("Payload operadoras ANS inválido: 'snapshot_tag' deve ser string.");
  }
  for (const required of ["modalidades", "ufs", "municipios", "rows"]) {
    if (!Object.hasOwn(payload, required)) {
      throw new Error(`Payload operadoras ANS inválido: campo '${required}' ausente.`);
    }
  }

  const anoBase = Object.hasOwn(payload, "ano_base_idss")
    ? validateOperadoraOptionalPattern(payload.ano_base_idss, OPERADORA_ANO_RE, "ano_base_idss")
    : null;
  const compIgr = Object.hasOwn(payload, "competencia_igr")
    ? validateOperadoraOptionalPattern(
        payload.competencia_igr,
        OPERADORA_COMPETENCIA_RE,
        "competencia_igr",
      )
    : null;
  const compNip = Object.hasOwn(payload, "competencia_nip")
    ? validateOperadoraOptionalPattern(
        payload.competencia_nip,
        OPERADORA_COMPETENCIA_RE,
        "competencia_nip",
      )
    : null;
  const modalidades = validateOperadoraStrTable(payload.modalidades, "modalidades");
  const ufs = validateOperadoraStrTable(payload.ufs, "ufs");
  for (let i = 0; i < ufs.length; i += 1) {
    if (ufs[i] !== "" && !OPERADORA_VALID_UFS.has(ufs[i])) {
      throw new Error(`Payload operadoras ANS inválido: 'ufs[${i}]' inválida (${ufs[i]}).`);
    }
  }
  const municipios = validateOperadoraStrTable(payload.municipios, "municipios");

  if (!Array.isArray(payload.rows)) {
    throw new Error("Payload operadoras ANS inválido: 'rows' deve ser lista.");
  }
  const items = [];
  const seenRegistros = new Set();
  for (let i = 0; i < payload.rows.length; i += 1) {
    if (!Object.hasOwn(payload.rows, i)) {
      throw new Error(`Payload operadoras ANS inválido: 'rows[${i}]' ausente.`);
    }
    const row = payload.rows[i];
    if (!Array.isArray(row) || row.length !== OPERADORA_REQUIRED_ROW_LEN) {
      throw new Error(
        `Payload operadoras ANS inválido: 'rows[${i}]' deve conter ${OPERADORA_REQUIRED_ROW_LEN} elementos.`,
      );
    }
    for (let j = 0; j < OPERADORA_REQUIRED_ROW_LEN; j += 1) {
      if (!Object.hasOwn(row, j)) {
        throw new Error(`Payload operadoras ANS inválido: 'rows[${i}][${j}]' ausente.`);
      }
    }
    const reg = row[0];
    if (typeof reg !== "string" || !OPERADORA_REGISTRO_ANS_RE.test(reg)) {
      throw new Error(
        `Payload operadoras ANS inválido: 'rows[${i}][0]' registro_ans inválido (${String(reg)}).`,
      );
    }
    if (seenRegistros.has(reg)) {
      throw new Error(`Payload operadoras ANS inválido: 'registro_ans' duplicado ('${reg}').`);
    }
    seenRegistros.add(reg);

    const razao = row[1];
    if (typeof razao !== "string" || razao.trim() === "") {
      throw new Error(`Payload operadoras ANS inválido: 'rows[${i}][1]' razao_social inválida.`);
    }
    const fantasia = row[2];
    if (typeof fantasia !== "string") {
      throw new Error(`Payload operadoras ANS inválido: 'rows[${i}][2]' nome_fantasia inválida.`);
    }
    const modIdx = parseStrictSafeIntOperadora(
      row[3],
      `rows[${i}][3]`,
      0,
      modalidades.length - 1,
    );
    const ufIdx = parseStrictSafeIntOperadora(row[4], `rows[${i}][4]`, 0, ufs.length - 1);
    const munIdx = parseStrictSafeIntOperadora(
      row[5],
      `rows[${i}][5]`,
      0,
      municipios.length - 1,
    );
    const sitFlag = parseStrictSafeIntOperadora(row[6], `rows[${i}][6]`, 0, 1);

    items.push({
      registro_ans: reg,
      razao_social: razao,
      nome_fantasia: fantasia,
      modalidade: modalidades[modIdx],
      uf: ufs[ufIdx],
      municipio: municipios[munIdx],
      situacao: sitFlag === 1 ? "ativa" : "cancelada",
      nota_idss: validateOperadoraOptionalDecimal(row[7], `rows[${i}].nota_idss`, 4, 10000n),
      ano_base_idss: validateOperadoraOptionalPattern(
        row[8],
        OPERADORA_ANO_RE,
        `rows[${i}].ano_base_idss`,
      ),
      igr: validateOperadoraOptionalDecimal(
        row[9],
        `rows[${i}].igr`,
        2,
        OPERADORA_MAX_IGR_SCALED,
      ),
      competencia_igr: validateOperadoraOptionalPattern(
        row[10],
        OPERADORA_COMPETENCIA_RE,
        `rows[${i}].competencia_igr`,
      ),
      resolutividade_nip_pct: validateOperadoraOptionalDecimal(
        row[11],
        `rows[${i}].resolutividade_nip_pct`,
        2,
        10000n,
      ),
      competencia_nip: validateOperadoraOptionalPattern(
        row[12],
        OPERADORA_COMPETENCIA_RE,
        `rows[${i}].competencia_nip`,
      ),
      data_registro_ans: validateOperadoraOptionalIsoDate(
        row[13],
        `rows[${i}].data_registro_ans`,
      ),
      data_cancelamento: validateOperadoraOptionalIsoDate(
        row[14],
        `rows[${i}].data_cancelamento`,
      ),
    });
  }
  return { items, anoBase, compIgr, compNip };
}

function validateOperadorasBaseUrl(rawUrl) {
  if (typeof rawUrl !== "string" || rawUrl.trim() === "") {
    throw new TypeError("'baseUrl' deve ser string não vazia.");
  }
  if (OPERADORA_CTRL_CHAR_RE.test(rawUrl)) {
    throw new Error("'baseUrl' não pode conter caracteres de controle.");
  }
  const trimmed = rawUrl.trim();
  if (OPERADORA_SCHEME_RE.test(trimmed)) {
    if (!trimmed.toLowerCase().startsWith("https://")) {
      throw new Error(`'baseUrl' deve usar exclusivamente HTTPS (recebido: '${trimmed}').`);
    }
  } else if (trimmed.startsWith("//")) {
    throw new Error("'baseUrl' protocol-relative não é permitido; use HTTPS ou caminho relativo.");
  }
  return trimmed.replace(/\/?$/, "/");
}

export async function loadOperadorasAns(manifest, opts = {}) {
  if (!isStrictPlainObjectOperadora(manifest)) {
    throw new TypeError("Manifesto de operadoras ANS inválido: objeto simples esperado.");
  }
  assertAllowedKeysOperadora(manifest, OPERADORA_ALLOWED_MANIFEST_KEYS, "manifest");
  if (!isStrictPlainObjectOperadora(opts)) {
    throw new TypeError("Opções de loadOperadorasAns inválidas: objeto simples esperado.");
  }
  assertAllowedKeysOperadora(opts, OPERADORA_ALLOWED_LOAD_OPTS_KEYS, "loadOperadorasAns options");

  if (!Object.hasOwn(manifest, "filename") || typeof manifest.filename !== "string") {
    throw new Error("Manifesto de operadoras ANS inválido: 'filename' ausente ou inválido.");
  }
  const fname = manifest.filename;
  if (fname.includes("..") || !OPERADORA_SAFE_FILENAME_RE.test(fname)) {
    throw new Error(`Manifesto de operadoras ANS inválido: nome de arquivo inseguro '${fname}'.`);
  }

  if (!Object.hasOwn(manifest, "sha256") || typeof manifest.sha256 !== "string") {
    throw new Error("Manifesto de operadoras ANS inválido: 'sha256' ausente ou inválido.");
  }
  const expectedSha = manifest.sha256;
  if (!OPERADORA_SHA256_RE.test(expectedSha)) {
    throw new Error("Hash SHA-256 inválido no manifesto de operadoras ANS.");
  }

  if (!Object.hasOwn(manifest, "schema_version")) {
    throw new Error("Manifesto de operadoras ANS inválido: 'schema_version' obrigatório.");
  }
  parseStrictSafeIntOperadora(manifest.schema_version, "manifest.schema_version", 2, 2);

  if (!Object.hasOwn(manifest, "byte_size")) {
    throw new Error("Manifesto de operadoras ANS inválido: 'byte_size' obrigatório.");
  }
  const expectedByteSize = parseStrictSafeIntOperadora(
    manifest.byte_size,
    "manifest.byte_size",
    1,
    Number.MAX_SAFE_INTEGER,
  );

  if (!Object.hasOwn(manifest, "record_count")) {
    throw new Error("Manifesto de operadoras ANS inválido: 'record_count' obrigatório.");
  }
  const expectedRecordCount = parseStrictSafeIntOperadora(
    manifest.record_count,
    "manifest.record_count",
    0,
    Number.MAX_SAFE_INTEGER,
  );

  const baseUrl =
    Object.hasOwn(opts, "baseUrl") && opts.baseUrl !== undefined
      ? validateOperadorasBaseUrl(opts.baseUrl)
      : "./data/ans/";
  let cacheName = OPERADORAS_ANS_CACHE_DEFAULT;
  if (Object.hasOwn(opts, "cacheName") && opts.cacheName !== undefined) {
    if (typeof opts.cacheName !== "string" || opts.cacheName.trim() === "") {
      throw new TypeError("'cacheName' deve ser string não vazia.");
    }
    cacheName = opts.cacheName;
  }

  const memKey = `${baseUrl}${fname}#${expectedSha}`;
  if (_operadorasAnsMemCache.has(memKey)) {
    return structuredClone(_operadorasAnsMemCache.get(memKey));
  }

  const verifyAndParse = async (bytes) => {
    if (bytes.byteLength !== expectedByteSize) {
      throw new Error(
        `Tamanho inválido para ${fname}: esperado ${expectedByteSize}, obtido ${bytes.byteLength}.`,
      );
    }
    const actualSha = await computeSha256Hex(bytes);
    if (actualSha !== expectedSha) {
      throw new Error(`Integridade SHA-256 inválida para ${fname}.`);
    }
    const parsed = await decompressGzipJson(bytes);
    validateAndDecodeOperadorasPayload(parsed);
    if (parsed.rows.length !== expectedRecordCount) {
      throw new Error(
        `Contagem divergente em ${fname}: esperado ${expectedRecordCount}, obtido ${parsed.rows.length}.`,
      );
    }
    return parsed;
  };

  const cacheKeyUrl = `${baseUrl}${fname}?sha256=${expectedSha}`;
  let cacheHandle = null;
  if (typeof caches !== "undefined") {
    try {
      cacheHandle = await caches.open(cacheName);
      const cached = await cacheHandle.match(cacheKeyUrl);
      if (cached) {
        const bytes = new Uint8Array(await cached.arrayBuffer());
        try {
          const parsed = await verifyAndParse(bytes);
          _operadorasAnsMemCache.set(memKey, deepFreezeOperadora(structuredClone(parsed)));
          return parsed;
        } catch {
          await cacheHandle.delete(cacheKeyUrl);
        }
      }
    } catch {
      cacheHandle = null;
    }
  }

  const resp = await fetch(`${baseUrl}${fname}`);
  if (!resp.ok) {
    throw new Error(`Falha ao baixar base de operadoras ANS (${resp.status}).`);
  }
  const bytes = new Uint8Array(await resp.arrayBuffer());
  const parsed = await verifyAndParse(bytes);
  if (cacheHandle) {
    try {
      await cacheHandle.put(cacheKeyUrl, new Response(bytes));
    } catch {
      // ignora quota
    }
  }
  _operadorasAnsMemCache.set(memKey, deepFreezeOperadora(structuredClone(parsed)));
  return parsed;
}

export function consultarOperadoraAns(rawInput, options = {}) {
  if (!isStrictPlainObjectOperadora(rawInput)) {
    throw new TypeError("Entrada inválida para consultarOperadoraAns.");
  }
  assertZeroPii(rawInput);
  assertAllowedKeysOperadora(rawInput, OPERADORA_ALLOWED_INPUT_KEYS, "consultarOperadoraAns");

  if (!Object.hasOwn(rawInput, "consulta") || typeof rawInput.consulta !== "string") {
    throw new TypeError("'consulta' deve ser string.");
  }
  if (OPERADORA_CTRL_CHAR_RE.test(rawInput.consulta)) {
    throw new Error("'consulta' não pode conter caracteres de controle ASCII.");
  }
  const consulta = rawInput.consulta.trim();
  if (consulta.length < 2 || consulta.length > 120) {
    throw new RangeError("'consulta' deve ter entre 2 e 120 caracteres.");
  }

  let uf = null;
  if (Object.hasOwn(rawInput, "uf") && rawInput.uf !== undefined && rawInput.uf !== null) {
    if (typeof rawInput.uf !== "string") {
      throw new TypeError("'uf' deve ser string ou null.");
    }
    if (!OPERADORA_VALID_UFS.has(rawInput.uf)) {
      throw new Error(
        `'uf' inválida: '${rawInput.uf}'. Informe uma das 27 siglas oficiais em maiúsculas.`,
      );
    }
    uf = rawInput.uf;
  }

  let situacao = "todas";
  if (Object.hasOwn(rawInput, "situacao") && rawInput.situacao !== undefined) {
    if (typeof rawInput.situacao !== "string") {
      throw new TypeError("'situacao' deve ser string.");
    }
    if (!OPERADORA_SITUACOES.has(rawInput.situacao)) {
      throw new Error(
        `'situacao' inválida: '${rawInput.situacao}'. Use 'todas', 'ativa' ou 'cancelada'.`,
      );
    }
    situacao = rawInput.situacao;
  }

  const limite =
    Object.hasOwn(rawInput, "limite") && rawInput.limite !== undefined
      ? parseStrictSafeIntOperadora(rawInput.limite, "limite", 1, 50)
      : 10;

  if (!isStrictPlainObjectOperadora(options)) {
    throw new TypeError("Opções inválidas para consultarOperadoraAns.");
  }
  assertAllowedKeysOperadora(options, OPERADORA_ALLOWED_OPTIONS_KEYS, "options");

  const hasPayload =
    Object.hasOwn(options, "payload") && options.payload !== undefined && options.payload !== null;
  const paramsBundle =
    Object.hasOwn(options, "paramsBundle") &&
    options.paramsBundle !== undefined &&
    options.paramsBundle !== null
      ? options.paramsBundle
      : null;
  if (paramsBundle !== null && !isStrictPlainObjectOperadora(paramsBundle)) {
    throw new TypeError("'paramsBundle' deve ser objeto simples ou null.");
  }
  const canaisEmergencia =
    paramsBundle !== null &&
    Object.hasOwn(paramsBundle, "canais_emergencia") &&
    Array.isArray(paramsBundle.canais_emergencia)
      ? paramsBundle.canais_emergencia
      : [];
  const avisoLegal =
    paramsBundle !== null &&
    Object.hasOwn(paramsBundle, "aviso_legal") &&
    typeof paramsBundle.aviso_legal === "string"
      ? paramsBundle.aviso_legal
      : "";
  if (
    paramsBundle === null ||
    !Object.hasOwn(paramsBundle, "parametros") ||
    paramsBundle.parametros === null ||
    typeof paramsBundle.parametros !== "object"
  ) {
    throw new TypeError(
      "'options.paramsBundle' com seção 'parametros' é obrigatório em consultarOperadoraAns.",
    );
  }
  const notaFiscalizacaoAns = formatNotaFiscalizacaoAns(resolveParams(paramsBundle).params);

  if (!hasPayload) {
    return {
      consulta,
      uf_filtrada: uf,
      situacao_filtrada: situacao,
      limite,
      fonte_dados: "catalogo_nao_baixado",
      ano_base_idss: null,
      competencia_igr: null,
      competencia_nip: null,
      total_encontrado: 0,
      resultados: [],
      resumo:
        "Base offline de operadoras ANS (CADOP/IDSS/IGR/NIP) ainda não baixada neste ambiente. " +
        "Execute o sincronizador de catálogo ou forneça o arquivo operadoras-ans.json.gz.",
      nota_fiscalizacao_ans: notaFiscalizacaoAns,
      aviso_nao_comercial: AVISO_NAO_COMERCIAL_OPERADORAS_ANS,
      citacoes: OPERADORAS_ANS_CITATIONS,
      canais_emergencia: canaisEmergencia,
      aviso_legal: avisoLegal,
    };
  }

  const { items, anoBase, compIgr, compNip } = validateAndDecodeOperadorasPayload(options.payload);
  const isExactRegQuery = OPERADORA_REGISTRO_ANS_RE.test(consulta);
  const needle = foldOperadoraAnsText(consulta);
  const tokens = needle ? needle.split(" ") : [];

  const matches = [];
  for (const item of items) {
    if (uf !== null && item.uf !== uf) continue;
    if (situacao !== "todas" && item.situacao !== situacao) continue;

    const regExact = isExactRegQuery && item.registro_ans === consulta;
    const fantasiaNorm = foldOperadoraAnsText(item.nome_fantasia);
    const razaoNorm = foldOperadoraAnsText(item.razao_social);
    const fantasiaSub = Boolean(needle) && fantasiaNorm.includes(needle);
    const razaoSub = Boolean(needle) && razaoNorm.includes(needle);
    const combined = `${fantasiaNorm} ${razaoNorm}`.trim();
    const tokensHit = tokens.length > 0 && tokens.every((tok) => combined.includes(tok));

    if (!regExact && !fantasiaSub && !razaoSub && !tokensHit) continue;

    matches.push({
      exactRank: regExact ? 0 : 1,
      sitRank: item.situacao === "ativa" ? 0 : 1,
      textRank: fantasiaSub ? 0 : razaoSub ? 1 : 2,
      item,
    });
  }

  matches.sort((a, b) => {
    if (a.exactRank !== b.exactRank) return a.exactRank - b.exactRank;
    if (a.sitRank !== b.sitRank) return a.sitRank - b.sitRank;
    if (a.textRank !== b.textRank) return a.textRank - b.textRank;
    if (a.item.registro_ans < b.item.registro_ans) return -1;
    if (a.item.registro_ans > b.item.registro_ans) return 1;
    return 0;
  });

  const total = matches.length;
  const resultados = matches.slice(0, limite).map((m) => m.item);
  const resumo =
    total > 0
      ? `${total} operadora(s) ANS encontrada(s) (exibindo ${resultados.length}; ` +
        `IDSS ano-base: ${anoBase || "não informado"}, IGR competência: ${compIgr || "não informada"}, ` +
        `NIP competência: ${compNip || "não informada"}).`
      : "Nenhuma operadora ANS localizada para os filtros informados.";

  return {
    consulta,
    uf_filtrada: uf,
    situacao_filtrada: situacao,
    limite,
    fonte_dados: "catalogo_local",
    ano_base_idss: anoBase,
    competencia_igr: compIgr,
    competencia_nip: compNip,
    total_encontrado: total,
    resultados,
    resumo,
    nota_fiscalizacao_ans: notaFiscalizacaoAns,
    aviso_nao_comercial: AVISO_NAO_COMERCIAL_OPERADORAS_ANS,
    citacoes: OPERADORAS_ANS_CITATIONS,
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}
