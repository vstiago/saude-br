/**
 * Motores determinísticos offline de auditoria de planos de saúde privados (ANS).
 * Paridade com src/saude_br/ans/engine.py.
 */

import { assertZeroPii, divHalfUpBigInt, fromCents, resolveParams, toCents } from "./core.js";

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

  return {
    status,
    prazo_maximo_rn566_dias_uteis: maxWait,
    prazo_resposta_rn623_dias_uteis: respDays,
    prazo_rn566_excedido: waitExceeded,
    prazo_rn623_excedido: respExceeded,
    criterios_adi7265_atendidos: atendidos,
    criterios_adi7265_pendentes: pendentes,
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
