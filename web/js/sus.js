/**
 * Motor determinístico offline para Farmácia Popular (41 itens), RENAME/CEAF e Falta no SUS.
 * Paridade com src/saude_br/sus/engine.py.
 */

import {
  addDaysIso,
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  foldText,
  formatBrlFromCents,
  mulCentsByDecimalToCents,
  resolveParams,
  toCents,
} from "./core.js";

function boolDef(val, def) {
  return val === undefined ? def : Boolean(val);
}

export function avaliarFarmaciaPopular(rawInput, paramsBundle, competencia = null, refDateIso = null) {
  assertZeroPii(rawInput);
  const { params, refDate } = resolveParams(paramsBundle, competencia, refDateIso);
  const fp = params.farmacia_popular;
  const smCents = toCents(params.salario_minimo.valor);

  const inp = {
    tipo_solicitacao: rawInput.tipo_solicitacao ?? "medicamento_continuo",
    indicacao_clinica: rawInput.indicacao_clinica ?? "hipertensao",
    idade: Number(rawInput.idade ?? 40),
    cpf_regular: boolDef(rawInput.cpf_regular, true),
    possui_receita_valida: boolDef(rawInput.possui_receita_valida, true),
    origem_receita: rawInput.origem_receita ?? "sus",
    dias_desde_emissao_receita: Number(rawInput.dias_desde_emissao_receita ?? 15),
    pcd_com_laudo: boolDef(rawInput.pcd_com_laudo, false),
    retirada_por_terceiro: boolDef(rawInput.retirada_por_terceiro, false),
    possui_procuracao_ou_responsavel_legal: boolDef(
      rawInput.possui_procuracao_ou_responsavel_legal,
      false,
    ),
    pessoa_que_menstrua: boolDef(rawInput.pessoa_que_menstrua, false),
    cadunico_ativo: boolDef(rawInput.cadunico_ativo, false),
    renda_familiar_total: rawInput.renda_familiar_total ?? "0.00",
    numero_membros_familia: Number(rawInput.numero_membros_familia ?? 1),
    estudante_rede_publica: boolDef(rawInput.estudante_rede_publica, false),
    situacao_rua: boolDef(rawInput.situacao_rua, false),
    possui_autorizacao_meu_sus: boolDef(rawInput.possui_autorizacao_meu_sus, false),
    dias_desde_emissao_autorizacao: Number(rawInput.dias_desde_emissao_autorizacao ?? 0),
  };

  const criterios = [];
  const pendencias = [];
  const prazos = [];

  if (inp.cpf_regular) criterios.push("CPF regular perante a Receita Federal.");
  else pendencias.push("CPF regular é obrigatório para retirada no Farmácia Popular.");

  let chaveInd = inp.indicacao_clinica;
  if (inp.tipo_solicitacao === "fralda_geriatrica") chaveInd = "incontinencia_fraldas";
  else if (inp.tipo_solicitacao === "dignidade_menstrual") chaveInd = "dignidade_menstrual";
  else if (inp.tipo_solicitacao === "diabetes_dcv_dapagliflozina") chaveInd = "diabetes_dcv";
  else if (inp.tipo_solicitacao === "anticoncepcional") chaveInd = "anticoncepcao";

  const itensRelacionados = (paramsBundle?.farmacia_popular_elenco?.itens || [])
    .filter((i) => i.indicacao === chaveInd)
    .map((i) => `${i.principio_ativo} (${i.apresentacao})`);

  let foraCriterio = false;
  let validadeDias = fp.validade_receita_geral_dias;
  let docValido = false;
  let quantidadeOrient = `Conforme prescrição médica (retirada a cada ${fp.intervalo_dispensacao_medicamento_dias} dias no limite do programa).`;

  if (inp.tipo_solicitacao === "dignidade_menstrual") {
    validadeDias = fp.validade_autorizacao_dignidade_dias;
    docValido =
      inp.possui_autorizacao_meu_sus && inp.dias_desde_emissao_autorizacao <= validadeDias;
    quantidadeOrient = `Até ${fp.dignidade_absorventes_por_ciclo_duplo} absorventes gratuitos por ciclo duplo (${fp.dignidade_intervalo_renovacao_dias} dias).`;
    const limiteGeral = toCents(fp.dignidade_renda_per_capita_geral);
    const limiteEst = mulCentsByDecimalToCents(
      smCents,
      fp.dignidade_renda_per_capita_estudante_fracao_sm,
    );
    const rendaTotal = toCents(inp.renda_familiar_total);
    const membros = BigInt(inp.numero_membros_familia);

    if (!inp.pessoa_que_menstrua) {
      foraCriterio = true;
      pendencias.push("Programa atende exclusivamente pessoas que menstruam.");
    }
    if (inp.idade < fp.dignidade_idade_min || inp.idade > fp.dignidade_idade_max) {
      foraCriterio = true;
      pendencias.push(
        `Idade fora da faixa de ${fp.dignidade_idade_min} a ${fp.dignidade_idade_max} anos.`,
      );
    }
    if (inp.situacao_rua) {
      criterios.push("Situação de rua informada: dispensa limite de renda.");
    } else if (rendaTotal <= limiteGeral * membros) {
      criterios.push(`Renda per capita compatível (<= ${formatBrlFromCents(limiteGeral)}).`);
      if (!inp.cadunico_ativo) pendencias.push("CadÚnico ativo obrigatório para emitir autorização.");
    } else if (inp.estudante_rede_publica && rendaTotal <= limiteEst * membros) {
      criterios.push(`Estudante da rede pública (<= 1/2 SM = ${formatBrlFromCents(limiteEst)}).`);
      if (!inp.cadunico_ativo)
        pendencias.push("CadÚnico ativo obrigatório para estudante da rede pública.");
    } else {
      foraCriterio = true;
      pendencias.push(
        `Renda per capita acima de ${formatBrlFromCents(limiteGeral)} (geral) e ${formatBrlFromCents(limiteEst)} (estudante rede pública).`,
      );
    }
    if (!inp.possui_autorizacao_meu_sus) {
      pendencias.push("Emitir autorização no Meu SUS Digital ou em UBS.");
    } else if (inp.dias_desde_emissao_autorizacao > validadeDias) {
      pendencias.push(
        `Autorização com ${inp.dias_desde_emissao_autorizacao} dias excedeu a validade de ${validadeDias} dias.`,
      );
    } else {
      criterios.push("Autorização do Programa Dignidade Menstrual dentro da validade.");
    }
    prazos.push({
      descricao: "Validade da autorização Dignidade Menstrual",
      prazo_quantidade: validadeDias,
      unidade: "dias_corridos",
      data_limite: inp.possui_autorizacao_meu_sus
        ? addDaysIso(refDate, validadeDias - inp.dias_desde_emissao_autorizacao)
        : null,
      base_legal: "Decreto nº 11.432/2023 e Portaria Interministerial nº 729/2023",
    });
  } else {
    if (inp.tipo_solicitacao === "anticoncepcional") {
      validadeDias = fp.validade_receita_anticoncepcional_dias;
    } else if (inp.tipo_solicitacao === "fralda_geriatrica") {
      validadeDias = fp.validade_receita_fralda_dias;
      quantidadeOrient = `Até ${fp.fralda_max_unidades_dia} fraldas/dia (retirada máxima de ${fp.fralda_max_unidades_por_retirada} a cada ${fp.fralda_intervalo_retirada_dias} dias).`;
      if (inp.idade >= fp.fralda_idade_minima)
        criterios.push(`Idade >= ${fp.fralda_idade_minima} anos atendida.`);
      else if (inp.pcd_com_laudo) criterios.push("PcD com laudo/prescrição informada.");
      else {
        foraCriterio = true;
        pendencias.push(
          `Fralda geriátrica exige idade >= ${fp.fralda_idade_minima} anos ou PcD com laudo.`,
        );
      }
    } else if (inp.tipo_solicitacao === "diabetes_dcv_dapagliflozina") {
      criterios.push("Dapagliflozina 10 mg gratuita para diabetes tipo 2 com doença cardiovascular.");
    } else if (inp.indicacao_clinica === "outra_fora_elenco") {
      foraCriterio = true;
      pendencias.push("Indicação fora dos 41 itens gratuitos do Farmácia Popular.");
    } else {
      criterios.push(
        `Indicação '${inp.indicacao_clinica}' integra o elenco de ${fp.total_itens_gratuitos} itens gratuitos.`,
      );
    }

    docValido =
      inp.possui_receita_valida &&
      inp.origem_receita !== "sem_receita" &&
      inp.dias_desde_emissao_receita <= validadeDias;
    if (!inp.possui_receita_valida || inp.origem_receita === "sem_receita") {
      pendencias.push("Receita médica/odontológica válida (SUS ou particular) obrigatória.");
    } else if (inp.dias_desde_emissao_receita > validadeDias) {
      pendencias.push(
        `Receita emitida há ${inp.dias_desde_emissao_receita} dias excedeu a validade de ${validadeDias} dias.`,
      );
    } else {
      criterios.push(
        `Receita dentro da validade (${inp.dias_desde_emissao_receita}/${validadeDias} dias).`,
      );
    }
    if (inp.retirada_por_terceiro) {
      if (inp.possui_procuracao_ou_responsavel_legal) {
        criterios.push("Procuração ou comprovação de responsabilidade legal informada.");
      } else {
        pendencias.push(
          "Retirada por terceiro exige procuração pública ou particular (com firma reconhecida/assinatura eletrônica) ou vínculo legal.",
        );
      }
    }
    prazos.push({
      descricao: "Validade da receita no Farmácia Popular",
      prazo_quantidade: validadeDias,
      unidade: "dias_corridos",
      data_limite:
        inp.possui_receita_valida && inp.origem_receita !== "sem_receita"
          ? addDaysIso(refDate, validadeDias - inp.dias_desde_emissao_receita)
          : null,
      base_legal: fp.legal_basis,
    });
  }

  let status;
  let elegivel;
  let gratuidade;
  let resumo;
  if (foraCriterio) {
    status = "fora_do_elenco_ou_criterio";
    elegivel = false;
    gratuidade = 0;
    resumo = "Solicitação fora do elenco gratuito ou critérios objetivos do programa.";
  } else if (pendencias.length > 0) {
    status = "requer_documentacao";
    elegivel = false;
    gratuidade = 100;
    resumo = "Item 100% gratuito no programa, mas há pendência documental antes da retirada.";
  } else {
    status = "direito_configurado";
    elegivel = true;
    gratuidade = 100;
    resumo = `Retirada gratuita configurada (100% gratuito — ${fp.total_itens_gratuitos} itens no Farmácia Popular).`;
  }

  return {
    status,
    elegivel,
    gratuidade_percentual: gratuidade,
    total_itens_gratuitos_programa: fp.total_itens_gratuitos,
    validade_documento_dias: validadeDias,
    documento_dentro_validade: docValido,
    quantidade_orientativa: quantidadeOrient,
    itens_relacionados: itensRelacionados,
    resumo,
    criterios_atendidos: criterios,
    pendencias,
    prazos_legais: prazos,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

export function avaliarAcessoRenameEFaltaSus(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const rn = params.rename;
  const fs = params.falta_sus;
  const smCents = toCents(params.salario_minimo.valor);

  const inp = {
    componente_suspeito: rawInput.componente_suspeito ?? "nao_sei",
    grupo_ceaf: rawInput.grupo_ceaf ?? "nao_informado",
    consta_na_rename: boolDef(rawInput.consta_na_rename, true),
    possui_registro_anvisa: boolDef(rawInput.possui_registro_anvisa, true),
    possui_prescricao_dcb: boolDef(rawInput.possui_prescricao_dcb, true),
    possui_lme_preenchido: boolDef(rawInput.possui_lme_preenchido, false),
    dias_desde_emissao_lme: Number(rawInput.dias_desde_emissao_lme ?? 0),
    possui_exames_pcdt: boolDef(rawInput.possui_exames_pcdt, false),
    possui_tcle: boolDef(rawInput.possui_tcle, false),
    houve_falta_ou_negativa: boolDef(rawInput.houve_falta_ou_negativa, false),
    possui_negativa_escrita: boolDef(rawInput.possui_negativa_escrita, false),
    custo_anual_estimado: rawInput.custo_anual_estimado ?? "0.00",
    renda_familiar_sm: rawInput.renda_familiar_sm ?? "1.0",
    tratamento_oncologico: boolDef(rawInput.tratamento_oncologico, false),
  };

  const tetoFedCents = smCents * BigInt(fs.stf_t1234_competencia_federal_sm_anual);
  const tetoJuizCents = smCents * BigInt(fs.juizado_fazenda_limite_sm);
  const custoCents = toCents(inp.custo_anual_estimado);
  const cabeJuizado = custoCents <= tetoJuizCents;
  const elegivelDefensoria = Number(inp.renda_familiar_sm) <= fs.defensoria_renda_referencia_sm;

  const docs = [
    "Documento oficial com foto e CPF (ou Cartão SUS)",
    "Prescrição médica/odontológica legível com princípio ativo (DCB)",
  ];
  const pendencias = [];
  let exigeLme = false;
  let lmeValido = null;
  let compJud = null;
  let componente;
  let nomeComp;
  let enteFin;
  let localRet;
  let status;
  let resumo;

  if (!inp.consta_na_rename || inp.componente_suspeito === "nao_incorporado") {
    componente = "nao_incorporado_conitec";
    nomeComp = "Medicamento não incorporado à RENAME / fora do PCDT";
    enteFin = "Excepcional: STF Tema 1.234 (SV 60) ou Tema 500 (sem registro ANVISA)";
    localRet = "Exige negativa administrativa escrita antes de eventual ação judicial";
    if (!inp.possui_registro_anvisa) {
      status = "fora_do_elenco_ou_criterio";
      compJud = "Justiça Federal (União — STF Tema 500)";
      pendencias.push(
        "Sem registro na ANVISA: fornecimento restrito aos critérios excepcionais do Tema 500.",
      );
    } else {
      status = "via_judicial_excepcional";
      compJud =
        custoCents >= tetoFedCents
          ? "Justiça Federal (União — >= 210 SM anuais, SV 60)"
          : "Justiça Estadual (Estado/Município — < 210 SM anuais, SV 60)";
      pendencias.push(
        "Medicamento fora da RENAME exige 6 requisitos cumulativos da SV 61 (STF Tema 6).",
      );
    }
    resumo = `Não incorporado à RENAME. Competência indicativa: ${compJud}.`;
  } else if (inp.tratamento_oncologico || inp.componente_suspeito === "oncologia_cacon_unacon") {
    componente = "oncologia_cacon_unacon";
    nomeComp = "Assistência Oncológica no SUS (CACON / UNACON)";
    enteFin = "Ministério da Saúde (APAC) + gestores estadual/municipal";
    localRet = "Hospital habilitado em Oncologia (CACON/UNACON)";
    status = inp.houve_falta_ou_negativa ? "via_administrativa_ou_judicial" : "direito_configurado";
    resumo = "Assistência oncológica via CACON/UNACON com prazos legais de 30d e 60d.";
  } else if (
    inp.componente_suspeito === "ceaf_especializado" ||
    inp.grupo_ceaf !== "nao_informado"
  ) {
    if (inp.grupo_ceaf === "grupo_3") {
      componente = "ceaf_3";
      nomeComp = "CEAF — Grupo 3 (Atenção Básica / REMUME)";
      enteFin = "Tripartite (União, Estado e Município)";
      localRet = "UBS ou Farmácia Básica Municipal";
    } else {
      exigeLme = true;
      componente =
        inp.grupo_ceaf !== "nao_informado"
          ? `ceaf_${inp.grupo_ceaf.replace(/^grupo_/, "")}`
          : "ceaf";
      nomeComp = `CEAF — Componente Especializado (${inp.grupo_ceaf})`;
      enteFin = "Ministério da Saúde (1A/1B) ou Estado/DF (2)";
      localRet = "Farmácia de Alto Custo estadual (CEAF)";
      lmeValido =
        inp.possui_lme_preenchido && inp.dias_desde_emissao_lme <= rn.lme_validade_protocolo_dias;
      docs.push("LME preenchido e assinado", "Exames exigidos no PCDT", "TCLE assinado");
      if (!inp.possui_lme_preenchido)
        pendencias.push("LME preenchido é obrigatório para abertura no CEAF.");
      else if (inp.dias_desde_emissao_lme > rn.lme_validade_protocolo_dias)
        pendencias.push("LME excedeu validade de 90 dias para protocolo.");
      if (!inp.possui_exames_pcdt) pendencias.push("Anexar exames exigidos no PCDT.");
      if (!inp.possui_tcle) pendencias.push("Anexar TCLE assinado quando previsto no PCDT.");
    }
    status = inp.houve_falta_ou_negativa
      ? "via_administrativa_ou_judicial"
      : pendencias.length > 0
        ? "requer_documentacao"
        : "direito_configurado";
    resumo = `Roteado para ${nomeComp}.`;
  } else if (inp.componente_suspeito === "cesaf_estrategico") {
    componente = "cesaf";
    nomeComp = "CESAF — Componente Estratégico";
    enteFin = "Ministério da Saúde (compra centralizada)";
    localRet = "Serviço de referência (CTA/SAE, vigilância ou UBS)";
    status = inp.houve_falta_ou_negativa ? "via_administrativa_ou_judicial" : "direito_configurado";
    resumo = "Roteado para o Componente Estratégico (CESAF).";
  } else if (inp.componente_suspeito === "hospitalar") {
    componente = "hospitalar_aih";
    nomeComp = "Assistência Farmacêutica Hospitalar";
    enteFin = "Financiamento vinculado ao procedimento hospitalar SUS";
    localRet = "Farmácia hospitalar interna durante atendimento/internação";
    status = inp.houve_falta_ou_negativa ? "via_administrativa_ou_judicial" : "direito_configurado";
    resumo = "Fornecimento integral pelo hospital durante a internação/hospital-dia.";
  } else {
    componente = "cbaf";
    nomeComp = "CBAF — Componente Básico (Atenção Primária)";
    enteFin = "Tripartite (União, Estados e Municípios)";
    localRet = "UBS ou Farmácia Básica Municipal (conferir REMUME local)";
    status = inp.houve_falta_ou_negativa ? "via_administrativa_ou_judicial" : "direito_configurado";
    resumo = `Roteado para o Componente Básico (${rn.edicao_rename}): retirada na UBS.`;
  }

  if (!inp.possui_prescricao_dcb) {
    pendencias.push("Prescrição com princípio ativo (DCB) é obrigatória no SUS.");
    if (status === "direito_configurado") status = "requer_documentacao";
  }
  if (inp.houve_falta_ou_negativa) {
    if (!inp.possui_negativa_escrita) {
      pendencias.push("Solicitar comprovante escrito da falta ou negativa com data e carimbo.");
    }
    resumo += ` Diante da falta/negativa, registre protocolo no Disque ${fs.ouvidoria_sus_telefone} e procure a Defensoria Pública (DPE/DPU).`;
  }

  let checklistPcdt = null;
  if (rawInput.pcdt_slug !== undefined && rawInput.pcdt_slug !== null) {
    if (typeof rawInput.pcdt_slug !== "string") {
      throw new Error("pcdt_slug deve ser string.");
    }
    const slugNorm = rawInput.pcdt_slug.trim().toLowerCase();
    if (slugNorm.length > 64) {
      throw new Error("pcdt_slug excede o limite de 64 caracteres.");
    }
    if (slugNorm) {
      const cat = paramsBundle?.pcdt_lme_checklists;
      const entry = cat?.pcdts?.find((p) => p.slug === slugNorm);
      if (entry && cat?.meta) {
        checklistPcdt = buildPcdtChecklistItem(entry, cat.meta, "abertura");
        for (const item of [...entry.documentos_especificos, ...entry.exames_previstos_protocolo]) {
          if (!docs.includes(item)) docs.push(item);
        }
      }
    }
  }

  return {
    status,
    componente_rename: componente,
    nome_componente: nomeComp,
    ente_financiador: enteFin,
    local_retirada: localRet,
    exige_lme: exigeLme,
    lme_valido: lmeValido,
    competencia_judicial_sugerida: compJud,
    teto_competencia_federal_anual_brl: formatBrlFromCents(tetoFedCents),
    cabe_juizado_60sm: cabeJuizado,
    elegivel_defensoria_referencia: elegivelDefensoria,
    documentos_exigidos: docs,
    checklist_pcdt: checklistPcdt,
    resumo,
    pendencias,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

function buildPrintablePcdtChecklist(entry, meta, tipoSolicitacao) {
  const tipoLabel = tipoSolicitacao === "renovacao" ? "Renovação" : "Abertura de protocolo";
  const lines = [
    `CHECKLIST DOCUMENTAL CEAF / ALTO CUSTO — ${entry.titulo} (${tipoLabel})`,
    `Referência normativa: ${entry.portaria_oficial}`,
    `Fonte oficial: ${entry.url_oficial}`,
    `Validade do LME para protocolar: ${meta.lme_validade_protocolo_dias} dias | Vigência: ${meta.lme_vigencia_meses} meses`,
    `Validade orientativa de exames: até ${entry.validade_exames_meses} meses (confirmar regra estadual)`,
    "",
    "Documentos base (CEAF):",
  ];
  for (const d of meta.documentos_base_ceaf) {
    lines.push(`[ ] ${d}`);
  }
  if (tipoSolicitacao === "renovacao") {
    lines.push("", "Documentos para renovação:");
    for (const d of entry.documentos_renovacao) {
      lines.push(`[ ] ${d}`);
    }
  } else {
    lines.push("", "Documentos específicos do protocolo:");
    for (const d of entry.documentos_especificos) {
      lines.push(`[ ] ${d}`);
    }
    lines.push("", "Laudos e exames previstos na portaria:");
    for (const d of entry.exames_previstos_protocolo) {
      lines.push(`[ ] ${d}`);
    }
  }
  if (entry.observacoes_administrativas?.length) {
    lines.push("", "Observações administrativas:");
    for (const obs of entry.observacoes_administrativas) {
      lines.push(`- ${obs}`);
    }
  }
  lines.push("", `Aviso: ${meta.aviso_etico}`);
  return lines.join("\n");
}

function buildPcdtChecklistItem(entry, meta, tipoSolicitacao) {
  return {
    slug: entry.slug,
    titulo: entry.titulo,
    grupo_ceaf_predominante: entry.grupo_ceaf_predominante,
    portaria_oficial: entry.portaria_oficial,
    orgao_emissor: entry.orgao_emissor,
    url_oficial: entry.url_oficial,
    exige_tcle: Boolean(entry.exige_tcle),
    validade_exames_meses: Number(entry.validade_exames_meses),
    tipo_solicitacao: tipoSolicitacao,
    documentos_base_ceaf: [...meta.documentos_base_ceaf],
    documentos_especificos: [...entry.documentos_especificos],
    exames_previstos_protocolo: [...entry.exames_previstos_protocolo],
    documentos_renovacao: [...entry.documentos_renovacao],
    observacoes_administrativas: [...entry.observacoes_administrativas],
    checklist_imprimivel_texto: buildPrintablePcdtChecklist(entry, meta, tipoSolicitacao),
  };
}

export function consultarChecklistLmePcdt(rawInput = {}, paramsBundle = {}) {
  assertZeroPii(rawInput);
  const tipo = rawInput.tipo_solicitacao === undefined ? "abertura" : rawInput.tipo_solicitacao;
  if (tipo !== "abertura" && tipo !== "renovacao") {
    throw new Error(`tipo_solicitacao inválido: '${tipo}'.`);
  }
  const cat = paramsBundle?.pcdt_lme_checklists;
  if (!cat?.meta || !Array.isArray(cat?.pcdts)) {
    throw new Error("Catálogo pcdt_lme_checklists ausente em params.json.");
  }
  const slugRaw =
    rawInput.pcdt_slug !== undefined && rawInput.pcdt_slug !== null
      ? String(rawInput.pcdt_slug).trim().toLowerCase()
      : "";
  if (slugRaw.length > 64) {
    throw new Error("pcdt_slug excede o limite de 64 caracteres.");
  }
  const consultaRaw =
    rawInput.consulta !== undefined && rawInput.consulta !== null
      ? String(rawInput.consulta).trim()
      : "";
  if (consultaRaw.length > 120) {
    throw new Error("consulta excede o limite de 120 caracteres.");
  }

  let matched;
  if (slugRaw) {
    matched = cat.pcdts.filter((p) => p.slug === slugRaw);
  } else if (consultaRaw) {
    const needle = foldText(consultaRaw);
    matched = cat.pcdts.filter(
      (p) => foldText(p.titulo).includes(needle) || foldText(p.slug).includes(needle),
    );
  } else {
    matched = [...cat.pcdts];
  }
  matched.sort((a, b) => (a.slug < b.slug ? -1 : a.slug > b.slug ? 1 : 0));

  const checklists = matched.map((entry) => buildPcdtChecklistItem(entry, cat.meta, tipo));
  const total = checklists.length;
  const resumo =
    total > 0
      ? `${total} checklist(s) documental(is) de LME/PCDT encontrado(s) (${tipo}).`
      : "Nenhum checklist PCDT encontrado para os filtros informados.";

  return {
    versao_catalogo: cat.meta.versao,
    fonte_geral: cat.meta.fonte_geral,
    aviso_etico: cat.meta.aviso_etico,
    tipo_solicitacao: tipo,
    lme_validade_protocolo_dias: Number(cat.meta.lme_validade_protocolo_dias),
    lme_vigencia_meses: Number(cat.meta.lme_vigencia_meses),
    total_encontrados: total,
    checklists,
    resumo,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const PFPB_SHARD_CACHE_DEFAULT = "saude-br-pfpb-shards-v1";
const _pfpbMemCache = new Map();

export const AVISO_ESTOQUE_RECEITA_PFPB =
  "Confirme disponibilidade de estoque diretamente na farmácia antes de ir. " +
  "Leve documento oficial com foto e CPF, além de receita médica válida " +
  "(ou autorização do Meu SUS Digital para Dignidade Menstrual).";

const PFPB_CITATIONS = [
  {
    norma: "Programa Farmácia Popular do Brasil (PFPB) — Ministério da Saúde",
    dispositivo: "Publicações oficiais de farmácias credenciadas",
    url_oficial: "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/publicacoes",
    resumo:
      "Relação mensal de farmácias e drogarias privadas credenciadas no Aqui Tem Farmácia Popular (excluindo descredenciadas).",
  },
];

const PFPB_VALID_UFS = new Set([
  "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO",
  "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR",
  "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]);
const PFPB_SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const PFPB_SHA256_RE = /^[0-9a-f]{64}$/;

export async function loadPfpbShard(uf, manifest, options = {}) {
  const ufCode = String(uf || "").trim().toUpperCase();
  const entry = manifest?.ufs?.[ufCode];
  if (!entry) {
    throw new Error(`UF '${ufCode}' não encontrada no manifesto PFPB.`);
  }
  const fname = String(entry.filename || "");
  if (!fname || fname.includes("..") || !PFPB_SAFE_FILENAME_RE.test(fname)) {
    throw new Error(`Nome de shard PFPB inválido no manifesto: '${entry.filename}'.`);
  }
  const expectedSha = String(entry.sha256 || "").trim().toLowerCase();
  if (!PFPB_SHA256_RE.test(expectedSha)) {
    throw new Error(`Hash SHA-256 inválido para shard PFPB '${fname}'.`);
  }
  const memKey = `${ufCode}:${expectedSha}`;
  if (_pfpbMemCache.has(memKey)) return _pfpbMemCache.get(memKey);

  const base = options.baseUrl ? String(options.baseUrl).replace(/\/+$/, "") : "./data/pfpb";
  const cacheName = options.cacheName || PFPB_SHARD_CACHE_DEFAULT;
  const cacheKeyUrl = `${base}/${fname}?sha=${expectedSha}`;
  let cacheHandle = null;
  if (typeof caches !== "undefined") {
    try {
      cacheHandle = await caches.open(cacheName);
      const hit = await cacheHandle.match(cacheKeyUrl);
      if (hit) {
        const bytes = new Uint8Array(await hit.arrayBuffer());
        if ((await computeSha256Hex(bytes)) === expectedSha) {
          const parsed = await decompressGzipJson(bytes);
          _pfpbMemCache.set(memKey, parsed);
          return parsed;
        }
        await cacheHandle.delete(cacheKeyUrl);
      }
    } catch {
      cacheHandle = null;
    }
  }

  const resp = await fetch(`${base}/${fname}`);
  if (!resp.ok) {
    throw new Error(`Falha ao baixar shard PFPB ${fname}: HTTP ${resp.status}`);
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
  _pfpbMemCache.set(memKey, parsed);
  return parsed;
}

export function buscarFarmaciasCredenciadasPfpb(rawInput = {}, shardData = null, paramsBundle = {}) {
  assertZeroPii(rawInput);
  const uf = String(rawInput.uf ?? "").trim().toUpperCase();
  if (!PFPB_VALID_UFS.has(uf)) {
    throw new Error(`UF inválida: '${rawInput.uf ?? ""}'.`);
  }
  if (rawInput.municipio !== undefined && rawInput.municipio !== null) {
    if (String(rawInput.municipio).length > 120) {
      throw new Error("municipio excede o limite de 120 caracteres.");
    }
  }
  if (rawInput.busca_nome !== undefined && rawInput.busca_nome !== null) {
    if (String(rawInput.busca_nome).length > 120) {
      throw new Error("busca_nome excede o limite de 120 caracteres.");
    }
  }
  const limiteRaw = rawInput.limite ?? 20;
  const limite = typeof limiteRaw === "string" && limiteRaw.trim() === "" ? NaN : Number(limiteRaw);
  if (!Number.isInteger(limite) || limite < 1 || limite > 50) {
    throw new Error(`limite inválido: '${rawInput.limite}'.`);
  }

  const munFilter = rawInput.municipio ? foldText(rawInput.municipio) : "";
  const nomeFilter = rawInput.busca_nome ? foldText(rawInput.busca_nome) : "";

  if (!shardData) {
    return {
      uf,
      total_encontradas: 0,
      farmacias: [],
      fonte_dados: "catalogo_nao_baixado",
      aviso_estoque_e_receita: AVISO_ESTOQUE_RECEITA_PFPB,
      citacoes: PFPB_CITATIONS,
      canais_emergencia: paramsBundle.canais_emergencia || [],
      aviso_legal: paramsBundle.aviso_legal || "",
    };
  }

  const shardUf = String(shardData.uf || uf).trim().toUpperCase();
  const municipios = shardData.municipios || [];
  const bairros = shardData.bairros || [];
  const matches = [];
  for (const r of shardData.rows || []) {
    const munName = municipios[Number(r[2])] || "";
    if (munFilter && !foldText(munName).includes(munFilter)) continue;
    const nomeFantasia = String(r[1]);
    if (nomeFilter && !foldText(nomeFantasia).includes(nomeFilter)) continue;
    matches.push({
      cnpj: String(r[0]),
      nome_fantasia: nomeFantasia,
      uf: shardUf,
      municipio: munName,
      bairro: bairros[Number(r[3])] || "",
      endereco: String(r[4]),
      cep: String(r[5]),
      telefone: String(r[6]),
    });
  }
  const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  matches.sort((a, b) => {
    const ma = foldText(a.municipio);
    const mb = foldText(b.municipio);
    if (ma !== mb) return cmpStr(ma, mb);
    return cmpStr(foldText(a.nome_fantasia), foldText(b.nome_fantasia));
  });

  return {
    uf,
    total_encontradas: matches.length,
    farmacias: matches.slice(0, limite),
    fonte_dados: "shard_local",
    aviso_estoque_e_receita: AVISO_ESTOQUE_RECEITA_PFPB,
    citacoes: PFPB_CITATIONS,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const TFD_MODAIS = new Set(["terrestre", "fluvial", "aereo"]);
const TFD_ALLOWED_KEYS = new Set([
  "distancia_km",
  "deslocamento_regiao_metropolitana",
  "meios_tratamento_esgotados_municipio_origem",
  "atendimento_em_unidade_sus_ou_conveniada",
  "possui_agendamento_ou_referencia_sus",
  "necessita_pernoite",
  "necessita_acompanhante",
  "possui_justificativa_medica_acompanhante",
  "modal_transporte_indicado",
]);
const TFD_STRICT_DEC_RE = /^([+-])?([0-9]+)(?:[.,]([0-9]+))?$/;
const TFD_MIN_DIST_PARTS = { intVal: 0n, scale: 0 };
const TFD_MAX_DIST_PARTS = { intVal: 10000n, scale: 0 };

function parseStrictBoolTfd(value, fieldName, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") {
    throw new TypeError(
      `'${fieldName}' deve ser booleano (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  return value;
}

function parseStrictEnumTfd(value, fieldName, allowed, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  if (!allowed.has(value)) {
    throw new Error(`'${fieldName}' inválido: '${value}'.`);
  }
  return value;
}

function parseStrictDecimalPartsTfd(value, fieldName) {
  if (value === undefined || value === null) {
    throw new Error(`'${fieldName}' é obrigatório e não pode ser nulo.`);
  }
  if (typeof value === "boolean" || typeof value === "object") {
    throw new TypeError(`'${fieldName}' deve ser decimal válido.`);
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
    throw new TypeError(`'${fieldName}' deve ser decimal válido (recebido: ${typeof value}).`);
  }

  const m = TFD_STRICT_DEC_RE.exec(rawStr);
  if (!m) {
    throw new Error(
      `'${fieldName}' deve seguir formato decimal ASCII simples (recebido: '${value}').`,
    );
  }
  const sign = m[1] === "-" ? -1n : 1n;
  const intPart = m[2];
  const fracPart = m[3] ?? "";

  const combined = (intPart + fracPart).replace(/^0+(?=\d)/, "") || "0";
  return {
    intVal: sign * BigInt(combined),
    scale: fracPart.length,
  };
}

function compareDecimalPartsTfd(a, b) {
  const maxScale = Math.max(a.scale, b.scale);
  const va = a.intVal * 10n ** BigInt(maxScale - a.scale);
  const vb = b.intVal * 10n ** BigInt(maxScale - b.scale);
  if (va < vb) return -1;
  if (va > vb) return 1;
  return 0;
}

function formatDecimalMin2Tfd(intVal, scale) {
  if (intVal === 0n) return "0.00";
  const neg = intVal < 0n;
  const absStr = (neg ? -intVal : intVal).toString();
  let intPart;
  let fracPart;
  if (scale <= 0) {
    intPart = absStr + "0".repeat(-scale);
    fracPart = "";
  } else if (absStr.length <= scale) {
    intPart = "0";
    fracPart = "0".repeat(scale - absStr.length) + absStr;
  } else {
    intPart = absStr.slice(0, absStr.length - scale);
    fracPart = absStr.slice(absStr.length - scale);
  }
  fracPart = fracPart.replace(/0+$/, "");
  if (fracPart.length < 2) {
    fracPart = fracPart.padEnd(2, "0");
  }
  intPart = intPart.replace(/^0+(?=\d)/, "") || "0";
  return `${neg ? "-" : ""}${intPart}.${fracPart}`;
}

function validateTfdParams(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) {
    throw new TypeError("Parâmetros inválidos em avaliarTfdSus: objeto 'params' ausente.");
  }
  const tfd = params.tfd;
  if (!tfd || typeof tfd !== "object" || Array.isArray(tfd)) {
    throw new TypeError("Parâmetros TFD ausentes ou inválidos em 'params.tfd'.");
  }
  const distMinKm = tfd.distancia_minima_km;
  if (typeof distMinKm !== "number" || !Number.isSafeInteger(distMinKm) || distMinKm <= 0) {
    const shown = typeof distMinKm === "symbol" ? "symbol" : String(distMinKm);
    throw new RangeError(
      `'params.tfd.distancia_minima_km' deve ser inteiro seguro > 0 (recebido: ${shown}).`,
    );
  }
  const exigeEsgotamento = tfd.exige_esgotamento_meios_origem;
  if (typeof exigeEsgotamento !== "boolean") {
    throw new TypeError(
      `'params.tfd.exige_esgotamento_meios_origem' deve ser booleano (recebido: ${exigeEsgotamento === null ? "null" : typeof exigeEsgotamento}).`,
    );
  }
  const exigeRedeSus = tfd.exige_atendimento_rede_sus;
  if (typeof exigeRedeSus !== "boolean") {
    throw new TypeError(
      `'params.tfd.exige_atendimento_rede_sus' deve ser booleano (recebido: ${exigeRedeSus === null ? "null" : typeof exigeRedeSus}).`,
    );
  }
  const ouvidoriaTelefone = tfd.ouvidoria_sus_telefone;
  if (typeof ouvidoriaTelefone !== "string" || !ouvidoriaTelefone.trim()) {
    throw new TypeError("'params.tfd.ouvidoria_sus_telefone' deve ser string não vazia.");
  }
  return {
    distMinKm,
    exigeEsgotamento,
    exigeRedeSus,
    ouvidoriaTel: ouvidoriaTelefone.trim(),
  };
}

export function avaliarTfdSus(rawInput, paramsBundle, competencia = null, refDateIso = null) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new TypeError("Entrada inválida para avaliarTfdSus.");
  }
  for (const key of Object.keys(rawInput)) {
    if (!TFD_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em avaliarTfdSus: '${key}'.`);
    }
  }
  if (
    !paramsBundle ||
    typeof paramsBundle !== "object" ||
    Array.isArray(paramsBundle) ||
    !paramsBundle.parametros ||
    typeof paramsBundle.parametros !== "object" ||
    Array.isArray(paramsBundle.parametros)
  ) {
    throw new TypeError("Pacote de parâmetros normativos inválido em avaliarTfdSus.");
  }
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const { distMinKm, exigeEsgotamento, exigeRedeSus } = validateTfdParams(params);

  const distParts = parseStrictDecimalPartsTfd(rawInput.distancia_km, "distancia_km");
  if (
    compareDecimalPartsTfd(distParts, TFD_MIN_DIST_PARTS) < 0 ||
    compareDecimalPartsTfd(distParts, TFD_MAX_DIST_PARTS) > 0
  ) {
    throw new RangeError(
      `'distancia_km' deve estar entre 0 e 10000 (recebido: ${rawInput.distancia_km}).`,
    );
  }

  const regiaoMetropolitana = parseStrictBoolTfd(
    rawInput.deslocamento_regiao_metropolitana,
    "deslocamento_regiao_metropolitana",
    false,
  );
  const meiosEsgotados = parseStrictBoolTfd(
    rawInput.meios_tratamento_esgotados_municipio_origem,
    "meios_tratamento_esgotados_municipio_origem",
    true,
  );
  const redeSus = parseStrictBoolTfd(
    rawInput.atendimento_em_unidade_sus_ou_conveniada,
    "atendimento_em_unidade_sus_ou_conveniada",
    true,
  );
  const possuiAgendamento = parseStrictBoolTfd(
    rawInput.possui_agendamento_ou_referencia_sus,
    "possui_agendamento_ou_referencia_sus",
    true,
  );
  const necessitaPernoite = parseStrictBoolTfd(
    rawInput.necessita_pernoite,
    "necessita_pernoite",
    false,
  );
  const necessitaAcompanhante = parseStrictBoolTfd(
    rawInput.necessita_acompanhante,
    "necessita_acompanhante",
    false,
  );
  const justificativaAcomp = parseStrictBoolTfd(
    rawInput.possui_justificativa_medica_acompanhante,
    "possui_justificativa_medica_acompanhante",
    false,
  );
  const modal = parseStrictEnumTfd(
    rawInput.modal_transporte_indicado,
    "modal_transporte_indicado",
    TFD_MODAIS,
    "terrestre",
  );

  const distStr = formatDecimalMin2Tfd(distParts.intVal, distParts.scale);
  const distanciaAtendida =
    compareDecimalPartsTfd(distParts, { intVal: BigInt(distMinKm), scale: 0 }) >= 0;

  const redeSusOk = !exigeRedeSus || redeSus;
  const meiosOk = !exigeEsgotamento || meiosEsgotados;

  const criterios = [];
  const pendencias = [];
  const alertas = [];

  if (distanciaAtendida) {
    criterios.push(
      `Distância informada (${distStr} km) atende ao mínimo legal de ${distMinKm} km (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).`,
    );
  } else {
    pendencias.push(
      `Distância informada (${distStr} km) inferior ao mínimo legal de ${distMinKm} km (vedado TFD para deslocamentos menores que ${distMinKm} km pela PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).`,
    );
    alertas.push(
      `Exceções para distâncias inferiores a ${distMinKm} km podem existir em normas municipais/estaduais, pactuação regional (transporte sanitário eletivo — Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021) ou via Defensoria Pública (DPE/MP).`,
    );
  }

  if (regiaoMetropolitana) {
    pendencias.push(
      "Deslocamento em região metropolitana não é coberto pelo TFD federal (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).",
    );
    alertas.push(
      "Para deslocamentos dentro de regiões metropolitanas, verifique o transporte sanitário eletivo municipal/regional pactuado junto à SMS/SES (Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021).",
    );
  } else {
    criterios.push(
      "Deslocamento fora de região metropolitana (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).",
    );
  }

  if (!exigeRedeSus) {
    criterios.push(
      "Exigência de atendimento exclusivo em rede SUS/conveniada flexibilizada pelos parâmetros da competência.",
    );
  } else if (redeSus) {
    criterios.push(
      "Atendimento previsto em unidade da rede pública SUS ou conveniada/contratada (PRC SAES/MS nº 1/2022, art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 2º).",
    );
  } else {
    pendencias.push(
      "Atendimento particular fora da rede SUS/conveniada/contratada não é coberto pelo TFD (PRC SAES/MS nº 1/2022, art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 2º).",
    );
  }

  if (!exigeEsgotamento) {
    criterios.push(
      "Exigência de esgotamento prévio de meios no município de origem flexibilizada pelos parâmetros da competência.",
    );
  } else if (meiosEsgotados) {
    criterios.push(
      "Meios de tratamento esgotados no município de origem (PRC SAES/MS nº 1/2022, art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º).",
    );
  } else {
    pendencias.push(
      "TFD exige esgotamento prévio de todos os meios de tratamento na rede do município de origem (PRC SAES/MS nº 1/2022, art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º).",
    );
  }

  if (possuiAgendamento) {
    criterios.push("Agendamento ou referência formal em unidade SUS de destino confirmado.");
  } else {
    pendencias.push(
      "Apresentar comprovante de agendamento ou encaminhamento/referência formal da rede SUS na unidade de destino.",
    );
  }

  const criteriosMateriaisOk =
    redeSusOk && !regiaoMetropolitana && distanciaAtendida && meiosOk;
  const elegivel = criteriosMateriaisOk && possuiAgendamento;
  const acompanhanteElegivel = elegivel && necessitaAcompanhante && justificativaAcomp;

  if (criteriosMateriaisOk) {
    if (necessitaAcompanhante) {
      if (justificativaAcomp) {
        if (elegivel) {
          criterios.push(
            "Acompanhante elegível: necessidade informada com indicação médica da impossibilidade de deslocamento desacompanhado (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II).",
          );
        } else {
          criterios.push(
            "Indicação médica para acompanhante informada (análise condicionada à regularização do agendamento/referência SUS — Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II).",
          );
        }
      } else {
        pendencias.push(
          "Acompanhante sem justificativa médica: a Portaria SAS/MS nº 55/1999, art. 7º (consolidada na PRC SAES/MS nº 1/2022, Capítulo II) exige indicação médica esclarecendo a impossibilidade de viajar desacompanhado.",
        );
        alertas.push(
          "Atenção: crianças/adolescentes (ECA), pessoas idosas (60+ anos) e pessoas com deficiência possuem proteção legal reforçada para acompanhante; solicite o registro expresso no laudo TFD.",
        );
      }
    } else if (justificativaAcomp) {
      alertas.push(
        "Justificativa médica para acompanhante informada, mas a indicação de necessidade de acompanhante está desmarcada.",
      );
    }

    if (modal === "aereo") {
      alertas.push(
        "Modal aéreo no TFD exige justificativa médica estrita e análise/autorização rigorosa prévia do gestor estadual (PRC SAES/MS nº 1/2022, art. 138, parágrafo único; origem: Portaria SAS/MS nº 55/1999, art. 4º).",
      );
    }
  }

  alertas.push(
    `Nota normativa: a Lei nº 15.390/2026 (DOU 16/04/2026, vigência em 16/04/2027) incorpora o TFD à Lei nº 8.080/1990 (arts. 19-X e 19-Y), mantendo a vedação para deslocamentos inferiores a ${distMinKm} km e dentro da mesma região metropolitana (art. 19-X, § 5º).`,
  );

  const beneficios = [];
  if (elegivel) {
    if (modal === "terrestre") {
      beneficios.push(
        "Transporte de ida e volta (modal terrestre — passagens ou veículo sanitário pactuado; PRC SAES/MS nº 1/2022, art. 138; origem: Portaria SAS/MS nº 55/1999, art. 4º).",
      );
    } else if (modal === "fluvial") {
      beneficios.push(
        "Transporte de ida e volta (modal fluvial — passagens ou embarcação pactuada; PRC SAES/MS nº 1/2022, art. 138; origem: Portaria SAS/MS nº 55/1999, art. 4º).",
      );
    } else {
      beneficios.push(
        "Transporte de ida e volta (modal aéreo — sujeito a análise rigorosa, justificativa médica estrita e autorização prévia estadual; PRC SAES/MS nº 1/2022, art. 138, parágrafo único; origem: Portaria SAS/MS nº 55/1999, art. 4º).",
      );
    }
    if (necessitaPernoite) {
      beneficios.push(
        "Ajuda de custo para alimentação (regime com pernoite, vedada diária para paciente internado/hospitalizado — PRC SAES/MS nº 1/2022, art. 135, § 4º e art. 138; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 4º e art. 4º).",
      );
      beneficios.push(
        "Ajuda de custo para pernoite/hospedagem (vedada diária para paciente internado/hospitalizado — PRC SAES/MS nº 1/2022, art. 135, § 4º e art. 138; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 4º e art. 4º).",
      );
    } else {
      beneficios.push(
        "Ajuda de custo para alimentação (regime bate-volta, apenas passagem e alimentação sem pernoite — PRC SAES/MS nº 1/2022, art. 142).",
      );
    }
    if (acompanhanteElegivel) {
      const extPernoite = necessitaPernoite ? " e pernoite" : "";
      beneficios.push(
        `Extensão dos benefícios de transporte, alimentação${extPernoite} para 1 acompanhante (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II).`,
      );
    }
  }

  let documentos;
  if (criteriosMateriaisOk) {
    documentos = [
      "Laudo / formulário TFD preenchido e assinado pelo médico da rede SUS",
      "Comprovante de agendamento ou referência formal na unidade SUS de destino",
      "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde (apresentar apenas presencialmente na SMS/SES)",
      "Comprovante de residência no município de origem (apresentar apenas presencialmente na SMS/SES)",
    ];
    if (necessitaAcompanhante) {
      documentos.push(
        "Justificativa médica atestando a impossibilidade de deslocamento sem acompanhante (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)",
      );
    }
    if (modal === "aereo") {
      documentos.push(
        "Autorização prévia da comissão/gestor estadual e justificativa médica específica para modal aéreo (PRC SAES/MS nº 1/2022, art. 138, parágrafo único)",
      );
    }
  } else if (regiaoMetropolitana || !distanciaAtendida) {
    documentos = [
      "Comprovante de agendamento ou encaminhamento da rede SUS",
      "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde (apresentar apenas presencialmente na SMS/SES)",
      "Comprovante de residência no município de origem (apresentar apenas presencialmente na SMS/SES)",
    ];
  } else {
    documentos = [
      "Encaminhamento ou avaliação médica da rede pública SUS",
      "Cópia de documento oficial com foto e CPF ou Cartão Nacional de Saúde (apresentar apenas presencialmente na SMS/SES)",
      "Comprovante de residência no município de origem (apresentar apenas presencialmente na SMS/SES)",
    ];
  }

  let status;
  let resumo;
  if (!redeSusOk) {
    status = "fora_do_elenco_ou_criterio";
    resumo =
      "Solicitação fora dos critérios do TFD: o programa cobre apenas atendimento em unidade da rede pública SUS ou conveniada/contratada (PRC SAES/MS nº 1/2022, art. 135, § 2º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 2º).";
  } else if (regiaoMetropolitana) {
    status = "fora_do_elenco_ou_criterio";
    resumo =
      "Solicitação fora dos critérios do TFD: é vedado o pagamento de TFD em deslocamentos dentro de regiões metropolitanas (PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).";
  } else if (!distanciaAtendida) {
    status = "fora_do_elenco_ou_criterio";
    resumo = `Solicitação fora do critério geral de distância do TFD (${distStr} km; vedados deslocamentos < ${distMinKm} km pela PRC SAES/MS nº 1/2022, art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 5º).`;
  } else if (!meiosOk) {
    status = "fora_do_elenco_ou_criterio";
    resumo =
      "Solicitação fora dos critérios do TFD: é necessário esgotar os meios de tratamento disponíveis no município de origem (PRC SAES/MS nº 1/2022, art. 135, § 1º; origem: Portaria SAS/MS nº 55/1999, art. 1º, § 1º).";
  } else if (!possuiAgendamento) {
    status = "requer_documentacao";
    resumo = `Requisitos materiais do TFD atendidos (${distStr} km >= ${distMinKm} km), mas há pendência documental: apresente agendamento ou referência formal da rede SUS antes de confirmar elegibilidade e benefícios.`;
  } else if (necessitaAcompanhante && !justificativaAcomp) {
    status = "direito_configurado";
    resumo = `Paciente elegível ao TFD (${distStr} km >= ${distMinKm} km; modal ${modal}), porém a extensão ao acompanhante depende de justificativa médica (Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II).`;
  } else {
    status = "direito_configurado";
    const compTxt = acompanhanteElegivel ? " com acompanhante elegível" : "";
    resumo = `Elegível ao TFD no SUS (${distStr} km >= ${distMinKm} km; modal ${modal}${compTxt}).`;
  }

  return {
    status,
    elegivel,
    distancia_km: distStr,
    distancia_minima_km: distMinKm,
    distancia_atendida: distanciaAtendida,
    acompanhante_elegivel: acompanhanteElegivel,
    beneficios_previstos: beneficios,
    documentos_exigidos: documentos,
    criterios_atendidos: criterios,
    pendencias,
    alertas,
    resumo,
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const LME_MIN_SAFE_YEAR = 1900;
const LME_MAX_SAFE_YEAR = 9998;
const LME_MAX_RESULT_YEAR = 9999;
const LME_STRICT_ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const LME_ALLOWED_KEYS = new Set([
  "data_emissao_lme",
  "data_inicio_vigencia",
  "pcdt_slug",
  "gerar_ics",
]);
const _lmeUtf8Encoder = new TextEncoder();

const LME_URL_PORTARIA_13 =
  "https://bvsms.saude.gov.br/bvs/saudelegis/gm/2020/prt0013_06_01_2020.html";
const LME_URL_PRC_2 = "https://bvsms.saude.gov.br/bvs/saudelegis/gm/2017/prc0002_03_10_2017.html";
const LME_URL_CONITEC_PCDT =
  "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/protocolos-clinicos-e-diretrizes-terapeuticas";
const LME_URL_OUVSUS =
  "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus";

function isPlainObjectLme(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) === Object.prototype
  );
}

function formatValueForErrorLme(value) {
  if (value === null) return "null";
  if (typeof value === "symbol") return "symbol";
  if (typeof value === "object") return "object";
  if (typeof value === "bigint") return `${value}n`;
  return String(value);
}

const LME_CONTROL_CHARS_RE = /[\x00-\x1f\x7f]/;

function formatMesesLme(n) {
  return n === 1 ? "1 mês" : `${n} meses`;
}

function formatMesesAsciiLme(n) {
  return n === 1 ? "1 mes" : `${n} meses`;
}

function formatAntecedenciaLme(n) {
  if (n === 0) return "no próprio mês do fim da vigência";
  return `${formatMesesLme(n)} antes do fim da vigência`;
}

function validateStringArrayLme(arr, label) {
  if (!Array.isArray(arr)) {
    throw new TypeError(`'${label}' deve ser array de strings não vazias.`);
  }
  for (const item of arr) {
    if (typeof item !== "string" || !item.trim()) {
      throw new TypeError(`Todos os itens de '${label}' devem ser strings não vazias.`);
    }
  }
  return arr;
}

function parseStrictIsoDateLme(value, fieldName) {
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string ISO AAAA-MM-DD (recebido: ${formatValueForErrorLme(value)}).`,
    );
  }
  const m = LME_STRICT_ISO_DATE_RE.exec(value);
  if (!m) {
    throw new RangeError(
      `'${fieldName}' deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras (recebido: '${value}').`,
    );
  }
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (y < LME_MIN_SAFE_YEAR || y > LME_MAX_SAFE_YEAR) {
    throw new RangeError(
      `'${fieldName}' deve estar entre os anos ${LME_MIN_SAFE_YEAR} e ${LME_MAX_SAFE_YEAR} (recebido: '${value}').`,
    );
  }
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCFullYear() !== y || check.getUTCMonth() + 1 !== mo || check.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${fieldName}': '${value}'.`);
  }
  return value;
}

function parseStrictOptionalIsoDateLme(value, fieldName) {
  if (value === undefined || value === null) return null;
  return parseStrictIsoDateLme(value, fieldName);
}

function parseStrictPosSafeIntLme(obj, fieldName, label) {
  if (!Object.hasOwn(obj, fieldName)) {
    throw new RangeError(`'${label}.${fieldName}' ausente (inteiro seguro > 0 obrigatório).`);
  }
  const val = obj[fieldName];
  if (
    typeof val !== "number" ||
    Object.is(val, -0) ||
    !Number.isFinite(val) ||
    !Number.isSafeInteger(val) ||
    val <= 0
  ) {
    throw new RangeError(
      `'${label}.${fieldName}' deve ser inteiro seguro > 0 (recebido: ${formatValueForErrorLme(val)}).`,
    );
  }
  return val;
}

function validateLmeBundleAndParams(paramsBundle, competencia, refDateIso) {
  if (!isPlainObjectLme(paramsBundle)) {
    throw new TypeError("Pacote de parâmetros normativos inválido em calcularCalendarioLmeCeaf.");
  }
  if (!Object.hasOwn(paramsBundle, "parametros") || !isPlainObjectLme(paramsBundle.parametros)) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido: 'parametros' ausente ou inválido.",
    );
  }
  const paramMap = paramsBundle.parametros;
  if (Object.keys(paramMap).length === 0) {
    throw new TypeError("Pacote de parâmetros normativos vazio em calcularCalendarioLmeCeaf.");
  }
  if (
    Object.hasOwn(paramsBundle, "meta") &&
    paramsBundle.meta !== undefined &&
    !isPlainObjectLme(paramsBundle.meta)
  ) {
    throw new TypeError("Metadados inválidos em 'paramsBundle.meta'.");
  }
  if (
    Object.hasOwn(paramsBundle, "default_competencia") &&
    paramsBundle.default_competencia !== undefined &&
    paramsBundle.default_competencia !== null
  ) {
    if (
      typeof paramsBundle.default_competencia !== "string" ||
      !paramsBundle.default_competencia.length
    ) {
      throw new TypeError("'paramsBundle.default_competencia' deve ser string não vazia.");
    }
    if (!Object.hasOwn(paramMap, paramsBundle.default_competencia)) {
      throw new RangeError(
        `Competência padrão desconhecida em 'paramsBundle.default_competencia': '${paramsBundle.default_competencia}'.`,
      );
    }
  }

  let compArg = null;
  if (competencia !== undefined && competencia !== null) {
    if (typeof competencia !== "string" || !competencia.length) {
      throw new TypeError(
        `'competencia' deve ser string não vazia (recebido: ${formatValueForErrorLme(competencia)}).`,
      );
    }
    if (!Object.hasOwn(paramMap, competencia)) {
      throw new RangeError(`Competência normativa desconhecida: '${competencia}'.`);
    }
    compArg = competencia;
  }

  let refDateArg = null;
  if (refDateIso !== undefined && refDateIso !== null) {
    refDateArg = parseStrictIsoDateLme(refDateIso, "refDateIso");
  }

  const { params } = resolveParams(paramsBundle, compArg, refDateArg);
  if (!isPlainObjectLme(params)) {
    throw new TypeError(
      "Parâmetros inválidos em calcularCalendarioLmeCeaf: objeto 'params' ausente.",
    );
  }
  if (!Object.hasOwn(params, "meta") || !isPlainObjectLme(params.meta)) {
    throw new TypeError("Metadados ausentes ou inválidos em 'params.meta'.");
  }
  const meta = params.meta;
  if (!Object.hasOwn(meta, "version") || typeof meta.version !== "string" || !meta.version.trim()) {
    throw new TypeError("'params.meta.version' deve ser string não vazia.");
  }
  if (!Object.hasOwn(meta, "provisional") || typeof meta.provisional !== "boolean") {
    throw new TypeError("'params.meta.provisional' deve ser booleano.");
  }
  if (!Object.hasOwn(meta, "effective_from")) {
    throw new TypeError("'params.meta.effective_from' ausente.");
  }
  parseStrictIsoDateLme(meta.effective_from, "params.meta.effective_from");

  if (!Object.hasOwn(params, "rename") || !isPlainObjectLme(params.rename)) {
    throw new TypeError("Parâmetros RENAME/CEAF ausentes ou inválidos em 'params.rename'.");
  }
  const validadeProtocoloDias = parseStrictPosSafeIntLme(
    params.rename,
    "lme_validade_protocolo_dias",
    "params.rename",
  );
  const vigenciaMeses = parseStrictPosSafeIntLme(
    params.rename,
    "lme_vigencia_autorizacao_meses",
    "params.rename",
  );

  if (!Object.hasOwn(params, "falta_sus") || !isPlainObjectLme(params.falta_sus)) {
    throw new TypeError("Parâmetros 'params.falta_sus' ausentes ou inválidos.");
  }
  const fsRaw = params.falta_sus;
  if (
    !Object.hasOwn(fsRaw, "ouvidoria_sus_telefone") ||
    typeof fsRaw.ouvidoria_sus_telefone !== "string" ||
    !fsRaw.ouvidoria_sus_telefone.trim()
  ) {
    throw new TypeError("'params.falta_sus.ouvidoria_sus_telefone' deve ser string não vazia.");
  }

  if (
    !Object.hasOwn(paramsBundle, "canais_emergencia") ||
    !Array.isArray(paramsBundle.canais_emergencia) ||
    paramsBundle.canais_emergencia.length === 0
  ) {
    throw new TypeError(
      "'paramsBundle.canais_emergencia' deve ser array não vazio de canais oficiais.",
    );
  }
  const canaisEmergencia = paramsBundle.canais_emergencia;
  for (const ch of canaisEmergencia) {
    if (!isPlainObjectLme(ch)) {
      throw new TypeError("Cada item em 'paramsBundle.canais_emergencia' deve ser objeto válido.");
    }
    for (const key of ["servico", "numero", "descricao", "url_oficial"]) {
      if (!Object.hasOwn(ch, key) || typeof ch[key] !== "string" || !ch[key].trim()) {
        throw new TypeError(
          `Campo '${key}' inválido ou ausente em 'paramsBundle.canais_emergencia'.`,
        );
      }
    }
  }
  if (
    !Object.hasOwn(paramsBundle, "aviso_legal") ||
    typeof paramsBundle.aviso_legal !== "string" ||
    !paramsBundle.aviso_legal.trim()
  ) {
    throw new TypeError("'paramsBundle.aviso_legal' deve ser string não vazia.");
  }

  let pcdtCatalog = null;
  if (Object.hasOwn(paramsBundle, "pcdt_lme_checklists")) {
    const cat = paramsBundle.pcdt_lme_checklists;
    if (!isPlainObjectLme(cat)) {
      throw new TypeError("'paramsBundle.pcdt_lme_checklists' deve ser objeto válido.");
    }
    if (!Object.hasOwn(cat, "meta") || !isPlainObjectLme(cat.meta)) {
      throw new TypeError("'paramsBundle.pcdt_lme_checklists.meta' ausente ou inválido.");
    }
    if (!Object.hasOwn(cat.meta, "documentos_base_ceaf")) {
      throw new TypeError(
        "'paramsBundle.pcdt_lme_checklists.meta.documentos_base_ceaf' ausente.",
      );
    }
    validateStringArrayLme(
      cat.meta.documentos_base_ceaf,
      "paramsBundle.pcdt_lme_checklists.meta.documentos_base_ceaf",
    );
    if (!Object.hasOwn(cat, "pcdts") || !Array.isArray(cat.pcdts)) {
      throw new TypeError("'paramsBundle.pcdt_lme_checklists.pcdts' ausente ou inválido.");
    }
    for (const entry of cat.pcdts) {
      if (!isPlainObjectLme(entry)) {
        throw new TypeError("Cada item em 'pcdt_lme_checklists.pcdts' deve ser objeto válido.");
      }
      if (!Object.hasOwn(entry, "slug") || typeof entry.slug !== "string" || !entry.slug.trim()) {
        throw new TypeError("Campo 'slug' inválido em 'pcdt_lme_checklists.pcdts'.");
      }
    }
    pcdtCatalog = cat;
  }

  return {
    meta,
    validadeProtocoloDias,
    vigenciaMeses,
    ouvidoriaTel: fsRaw.ouvidoria_sus_telefone.trim(),
    refDateArg,
    canaisEmergencia,
    avisoLegal: paramsBundle.aviso_legal,
    pcdtCatalog,
  };
}

function addDaysBoundedIso(isoDate, deltaDays, label) {
  const result = addDaysIso(isoDate, deltaDays);
  const year = Number(result.slice(0, 4));
  if (year < LME_MIN_SAFE_YEAR || year > LME_MAX_RESULT_YEAR) {
    throw new RangeError(`${label} excede a faixa segura do calendário.`);
  }
  return result;
}

function addMonthsClampedIso(isoDate, months) {
  const match = LME_STRICT_ISO_DATE_RE.exec(isoDate);
  if (!match) {
    throw new RangeError(`Data ISO inválida: '${isoDate}'.`);
  }
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const total = y * 12 + (m - 1) + months;
  const ny = Math.floor(total / 12);
  const nm = (((total % 12) + 12) % 12) + 1;
  if (ny < LME_MIN_SAFE_YEAR || ny > LME_MAX_RESULT_YEAR) {
    throw new RangeError(
      `Data resultante fora da faixa segura (${LME_MIN_SAFE_YEAR}..${LME_MAX_RESULT_YEAR}).`,
    );
  }
  const lastDay = new Date(Date.UTC(ny, nm, 0)).getUTCDate();
  const nd = Math.min(d, lastDay);
  return `${String(ny).padStart(4, "0")}-${String(nm).padStart(2, "0")}-${String(nd).padStart(2, "0")}`;
}

function escapeIcsLme(value) {
  return String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\r\n/g, " ")
    .replace(/\n/g, " ")
    .replace(/\r/g, " ");
}

function foldIcsLineLme(line, maxOctets = 75) {
  const chunks = [];
  let current = "";
  let currentBytes = 0;
  let limit = maxOctets;
  for (const ch of line) {
    const chBytes = _lmeUtf8Encoder.encode(ch).length;
    if (current && currentBytes + chBytes > limit) {
      chunks.push(current);
      current = ch;
      currentBytes = chBytes;
      limit = maxOctets - 1;
    } else {
      current += ch;
      currentBytes += chBytes;
    }
  }
  if (current) chunks.push(current);
  return chunks.join("\r\n ");
}

function fnv1aHexLme(str) {
  let hash = 0x811c9dc5;
  for (const ch of str) {
    hash ^= ch.codePointAt(0);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

function buildLmeZeroPiiIcs({
  dataLimiteProtocoloIso,
  dataInicioRenovacaoIso,
  dataProtocoloRenovacaoIso,
  dataFimVigenciaIso,
  validadeProtocoloDias,
  vigenciaMeses,
}) {
  const events = [];
  if (dataLimiteProtocoloIso !== null) {
    events.push([
      "limite_protocolo_lme",
      dataLimiteProtocoloIso,
      "Prazo administrativo: protocolar LME na Farmacia Estadual (CEAF)",
      `Lembrete administrativo anonimo: prazo de ${validadeProtocoloDias} dias corridos da emissao do LME para protocolo no CEAF (Portaria GM/MS n 13/2020). Confirme documentos localmente. Sem dados pessoais, CID ou medicamento.`,
    ]);
  }
  if (dataInicioRenovacaoIso !== null) {
    events.push([
      "inicio_renovacao_ceaf",
      dataInicioRenovacaoIso,
      "Agendar consulta/exames para renovacao CEAF",
      "Lembrete administrativo anonimo: inicio da janela sugerida para agendar consulta e exames exigidos na renovacao do LME/CEAF. Sem dados pessoais, CID ou medicamento.",
    ]);
  }
  if (dataProtocoloRenovacaoIso !== null) {
    events.push([
      "protocolo_renovacao_lme",
      dataProtocoloRenovacaoIso,
      "Protocolar renovacao LME no CEAF",
      "Lembrete administrativo anonimo: janela sugerida para protocolar novo LME na Farmacia Estadual (CEAF) antes do vencimento. Sem dados pessoais, CID ou medicamento.",
    ]);
  }
  if (dataFimVigenciaIso !== null) {
    events.push([
      "fim_vigencia_lme",
      dataFimVigenciaIso,
      `Fim da vigencia da autorizacao LME (${formatMesesAsciiLme(vigenciaMeses)})`,
      "Lembrete administrativo anonimo: encerramento previsto da vigencia da autorizacao do LME no CEAF (Portaria GM/MS n 13/2020). Confirme situacao na farmacia estadual. Sem dados pessoais, CID ou medicamento.",
    ]);
  }
  if (events.length === 0) return null;

  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//vstiago//saude-br LME CEAF//PT-BR",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
  ];
  for (const [eventKey, eventIso, summary, description] of events) {
    const dtStart = eventIso.replaceAll("-", "");
    const dtEndIso = addDaysBoundedIso(
      eventIso,
      1,
      `Data do evento '${eventKey}' (${eventIso})`,
    );
    const dtEnd = dtEndIso.replaceAll("-", "");
    const uidHash = fnv1aHexLme(`saude-br|lme-ceaf|${eventKey}|${eventIso}`);
    lines.push(
      "BEGIN:VEVENT",
      `UID:lme-${uidHash}@saude-br.invalid`,
      `DTSTAMP:${dtStart}T090000Z`,
      `DTSTART;VALUE=DATE:${dtStart}`,
      `DTEND;VALUE=DATE:${dtEnd}`,
      `SUMMARY:${escapeIcsLme(summary)}`,
      `DESCRIPTION:${escapeIcsLme(description)}`,
      "END:VEVENT",
    );
  }
  lines.push("END:VCALENDAR");
  return `${lines.map((line) => foldIcsLineLme(line)).join("\r\n")}\r\n`;
}

export function calcularCalendarioLmeCeaf(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  if (!isPlainObjectLme(rawInput)) {
    throw new TypeError("Entrada inválida para calcularCalendarioLmeCeaf.");
  }
  assertZeroPii(rawInput);
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(
        `Campo Symbol não permitido em calcularCalendarioLmeCeaf: ${String(key)}.`,
      );
    }
    if (!LME_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em calcularCalendarioLmeCeaf: '${key}'.`);
    }
  }

  const {
    meta,
    validadeProtocoloDias,
    vigenciaMeses,
    ouvidoriaTel,
    refDateArg,
    canaisEmergencia,
    avisoLegal,
    pcdtCatalog,
  } = validateLmeBundleAndParams(paramsBundle, competencia, refDateIso);

  const dataEmissaoIso = parseStrictOptionalIsoDateLme(
    rawInput.data_emissao_lme,
    "data_emissao_lme",
  );
  const dataInicioVigIso = parseStrictOptionalIsoDateLme(
    rawInput.data_inicio_vigencia,
    "data_inicio_vigencia",
  );
  const gerarIcs = parseStrictBoolTfd(rawInput.gerar_ics, "gerar_ics", false);

  let pcdtSlugRaw = null;
  if (rawInput.pcdt_slug !== undefined && rawInput.pcdt_slug !== null) {
    if (typeof rawInput.pcdt_slug !== "string") {
      throw new TypeError(
        `'pcdt_slug' deve ser string (recebido: ${formatValueForErrorLme(rawInput.pcdt_slug)}).`,
      );
    }
    if (LME_CONTROL_CHARS_RE.test(rawInput.pcdt_slug)) {
      throw new RangeError("'pcdt_slug' não aceita caracteres de controle.");
    }
    if (rawInput.pcdt_slug.length > 80) {
      throw new RangeError("'pcdt_slug' excede o limite de 80 caracteres.");
    }
    pcdtSlugRaw = rawInput.pcdt_slug.trim();
  }

  if (refDateArg !== null && dataEmissaoIso !== null && dataEmissaoIso > refDateArg) {
    throw new RangeError(
      `data_emissao_lme (${dataEmissaoIso}) não pode ser futura em relação à data de referência (${refDateArg}).`,
    );
  }

  const inicioRenovacaoMeses = Math.max(1, vigenciaMeses - 2);
  const protocoloRenovacaoMeses = Math.max(1, vigenciaMeses - 1);
  const antecedenciaInicioMeses = Math.max(0, vigenciaMeses - inicioRenovacaoMeses);
  const antecedenciaProtocoloMeses = Math.max(0, vigenciaMeses - protocoloRenovacaoMeses);

  let dataLimiteProtocoloIso = null;
  let dataInicioRenovacaoIso = null;
  let dataProtocoloRenovacaoIso = null;
  let dataFimVigenciaIso = null;
  const prazos = [];

  if (dataEmissaoIso !== null) {
    dataLimiteProtocoloIso = addDaysBoundedIso(
      dataEmissaoIso,
      validadeProtocoloDias,
      "data_limite_protocolo",
    );
    prazos.push({
      descricao: "Validade do LME para protocolar no CEAF",
      prazo_quantidade: validadeProtocoloDias,
      unidade: "dias_corridos",
      data_limite: dataLimiteProtocoloIso,
      base_legal: "Portaria GM/MS nº 13/2020 (altera PRC GM/MS nº 2/2017, Anexo XXVIII)",
    });
  }

  if (dataInicioVigIso !== null) {
    dataInicioRenovacaoIso = addMonthsClampedIso(dataInicioVigIso, inicioRenovacaoMeses);
    dataProtocoloRenovacaoIso = addMonthsClampedIso(dataInicioVigIso, protocoloRenovacaoMeses);
    dataFimVigenciaIso = addMonthsClampedIso(dataInicioVigIso, vigenciaMeses);
    prazos.push(
      {
        descricao: "Início sugerido para agendar consulta/exames de renovação CEAF",
        prazo_quantidade: inicioRenovacaoMeses,
        unidade: "meses",
        data_limite: dataInicioRenovacaoIso,
        base_legal: `Orientação administrativa (${formatAntecedenciaLme(antecedenciaInicioMeses)})`,
      },
      {
        descricao: "Prazo sugerido para protocolar renovação do LME no CEAF",
        prazo_quantidade: protocoloRenovacaoMeses,
        unidade: "meses",
        data_limite: dataProtocoloRenovacaoIso,
        base_legal: `Orientação administrativa (${formatAntecedenciaLme(antecedenciaProtocoloMeses)})`,
      },
      {
        descricao: "Fim da vigência da autorização LME",
        prazo_quantidade: vigenciaMeses,
        unidade: "meses",
        data_limite: dataFimVigenciaIso,
        base_legal: "Portaria GM/MS nº 13/2020 (altera PRC GM/MS nº 2/2017, Anexo XXVIII)",
      },
    );
  }

  let validadeExamesPcdtMeses = null;
  let pcdtEncontrado = false;
  let qtdDocsRenovacao = 0;
  if (pcdtSlugRaw !== null && pcdtSlugRaw !== "" && pcdtCatalog !== null) {
    const slugNorm = pcdtSlugRaw.toLowerCase();
    const entry = pcdtCatalog.pcdts.find((p) => p.slug === slugNorm);
    if (entry) {
      pcdtEncontrado = true;
      validadeExamesPcdtMeses = parseStrictPosSafeIntLme(
        entry,
        "validade_exames_meses",
        "pcdt_lme_checklists.entry",
      );
      if (!Object.hasOwn(entry, "documentos_renovacao")) {
        throw new TypeError("'documentos_renovacao' ausente em entrada de pcdt_lme_checklists.");
      }
      validateStringArrayLme(
        entry.documentos_renovacao,
        "pcdt_lme_checklists.entry.documentos_renovacao",
      );
      qtdDocsRenovacao =
        pcdtCatalog.meta.documentos_base_ceaf.length + entry.documentos_renovacao.length;
    }
  }

  const icsConteudo = gerarIcs
    ? buildLmeZeroPiiIcs({
        dataLimiteProtocoloIso,
        dataInicioRenovacaoIso,
        dataProtocoloRenovacaoIso,
        dataFimVigenciaIso,
        validadeProtocoloDias,
        vigenciaMeses,
      })
    : null;

  const passos = [
    {
      ordem: 1,
      canal: "Farmácia Estadual de Alto Custo (CEAF)",
      acao: `Protocolar o LME em até ${validadeProtocoloDias} dias corridos da emissão e guardar o comprovante com data e número de atendimento.`,
      documentos_sugeridos: [
        "LME preenchido e assinado",
        "Prescrição por princípio ativo (DCB)",
        "Documentos pessoais apenas presencialmente na farmácia",
      ],
      url_oficial: LME_URL_PORTARIA_13,
    },
    {
      ordem: 2,
      canal: "Serviço de saúde prescritor e rede de exames",
      acao: `Planejar consulta e exames periódicos com antecedência (sugestão: ${formatMesesLme(inicioRenovacaoMeses)} após início da vigência) para protocolar a renovação antes do término (${formatMesesLme(vigenciaMeses)}).`,
      documentos_sugeridos: [
        `Novo LME dentro do prazo de ${validadeProtocoloDias} dias`,
        "Nova prescrição em 2 vias (DCB)",
        "Laudos periódicos previstos na portaria aplicável",
      ],
      url_oficial: LME_URL_CONITEC_PCDT,
    },
    {
      ordem: 3,
      canal: `Ouvidoria-Geral do SUS — Disque ${ouvidoriaTel}`,
      acao: "Em caso de atraso na avaliação, desabastecimento ou recusa sem justificativa escrita, registrar manifestação formal com protocolo.",
      documentos_sugeridos: ["Comprovante de protocolo no CEAF", "Negativa escrita, se houver"],
      url_oficial: LME_URL_OUVSUS,
    },
  ];

  const citacoes = [
    {
      norma: "Portaria GM/MS nº 13/2020",
      dispositivo: "Altera a PRC GM/MS nº 2/2017 (Anexo XXVIII — CEAF)",
      url_oficial: LME_URL_PORTARIA_13,
      resumo: `Define validade de ${validadeProtocoloDias} dias corridos para protocolo do LME e vigência de ${formatMesesLme(vigenciaMeses)} da autorização no CEAF.`,
    },
    {
      norma: "Portaria de Consolidação GM/MS nº 2/2017",
      dispositivo: "Anexo XXVIII — Componente Especializado da Assistência Farmacêutica",
      url_oficial: LME_URL_PRC_2,
      resumo: "Disciplina critérios administrativos de solicitação, avaliação e renovação.",
    },
    {
      norma: "Protocolos Clínicos e Diretrizes Terapêuticas (PCDT/CONITEC)",
      dispositivo: "Referências administrativas de exames e documentos",
      url_oficial: LME_URL_CONITEC_PCDT,
      resumo: "Confirme localmente a validade exigida para laudos e exames pela SES.",
    },
  ];

  const partesResumo = [];
  if (dataLimiteProtocoloIso !== null) {
    partesResumo.push(
      `Protocolo inicial do LME até ${dataLimiteProtocoloIso} (${validadeProtocoloDias} dias corridos da emissão).`,
    );
  }
  if (
    dataInicioRenovacaoIso !== null &&
    dataProtocoloRenovacaoIso !== null &&
    dataFimVigenciaIso !== null
  ) {
    partesResumo.push(
      `Renovação sugerida: agendar consulta/exames em ${dataInicioRenovacaoIso}, protocolar em ${dataProtocoloRenovacaoIso} e fim da vigência em ${dataFimVigenciaIso} (${formatMesesLme(vigenciaMeses)}).`,
    );
  }
  if (partesResumo.length === 0) {
    partesResumo.push(
      "Informe data_emissao_lme e/ou data_inicio_vigencia para calcular os prazos administrativos e gerar eventos anônimos em arquivo .ics.",
    );
  }
  if (pcdtEncontrado && validadeExamesPcdtMeses !== null) {
    partesResumo.push(
      `Referência administrativa do protocolo localizado: validade orientativa de exames de ${validadeExamesPcdtMeses} meses e ${qtdDocsRenovacao} item(ns) no checklist combinado de renovação (confirmar regra estadual).`,
    );
  } else if (pcdtSlugRaw !== null && pcdtSlugRaw !== "") {
    partesResumo.push(
      "Identificador de protocolo não localizado no catálogo local; mantidos prazos gerais do CEAF.",
    );
  }
  if (gerarIcs && icsConteudo === null) {
    partesResumo.push("Arquivo .ics não gerado porque nenhuma data de referência foi informada.");
  } else if (icsConteudo !== null) {
    partesResumo.push(
      "Arquivo .ics anônimo gerado (sem dados pessoais, CID, doença ou nome de medicamento).",
    );
  }

  return {
    data_emissao_lme_iso: dataEmissaoIso,
    data_limite_protocolo_iso: dataLimiteProtocoloIso,
    data_inicio_vigencia_iso: dataInicioVigIso,
    data_inicio_renovacao_sugerida_iso: dataInicioRenovacaoIso,
    data_protocolo_renovacao_sugerida_iso: dataProtocoloRenovacaoIso,
    data_fim_vigencia_iso: dataFimVigenciaIso,
    validade_exames_pcdt_meses: validadeExamesPcdtMeses,
    pcdt_encontrado: pcdtEncontrado,
    ics_conteudo: icsConteudo,
    resumo: partesResumo.join(" "),
    prazos_legais: prazos,
    passos_praticos: passos,
    citacoes,
    versao_parametros: meta.version,
    provisional: Boolean(meta.provisional),
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}
