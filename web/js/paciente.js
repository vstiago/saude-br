/**
 * Motor determinístico offline de Direitos do Paciente (Oncologia 30/60d e Acompanhante).
 * Paridade com src/saude_br/paciente/engine.py.
 */

import { addDaysIso, assertZeroPii, resolveParams } from "./core.js";

const CIT_LEI_13896 = {
  norma: "Lei nº 13.896/2019",
  dispositivo: "Art. 2º, § 3º (altera Lei nº 12.732/2012)",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm",
  resumo:
    "Prazo máximo de 30 dias corridos no SUS para realização de exames diagnósticos em casos de suspeita de neoplasia maligna.",
};

const CIT_LEI_12732 = {
  norma: "Lei nº 12.732/2012",
  dispositivo: "Art. 2º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
  resumo:
    "Prazo máximo de 60 dias corridos no SUS para início do primeiro tratamento oncológico após confirmação diagnóstica em laudo patológico.",
};

const COMPANION_SPECS = {
  mulher_lei_14737: {
    cit: {
      norma: "Lei nº 14.737/2023",
      dispositivo: "Art. 19-J da Lei nº 8.080/1990",
      url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14737.htm",
      resumo:
        "Garante à mulher acompanhante maior de idade em consultas, exames e procedimentos nos serviços públicos ou privados de saúde.",
    },
    resumo:
      "Direito garantido à mulher a acompanhante maior de idade, de livre escolha, em consultas, exames e procedimentos realizados em serviços públicos ou privados, independentemente de notificação prévia.",
    excecoes: [
      "Em casos de sedação ou rebaixamento do nível de consciência, se a paciente não indicar acompanhante, a unidade deve designar profissional de saúde, preferencialmente do sexo feminino (renúncia apenas expressa por escrito com antecedência mínima de 24h, nos termos do art. 19-J, § 2º-A).",
      "Em centro cirúrgico ou UTI com restrição sanitária/de segurança, apenas profissional de saúde pode acompanhar.",
      "Em urgência e emergência, a defesa da vida prevalece sobre a espera pelo acompanhante.",
    ],
  },
  gestante_parto_lei_11108: {
    cit: {
      norma: "Lei nº 11.108/2005",
      dispositivo: "Art. 19-J da Lei nº 8.080/1990 e Portaria MS nº 2.418/2005",
      url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11108.htm",
      resumo:
        "Garante à gestante um acompanhante de sua livre escolha durante todo o trabalho de parto, parto e pós-parto imediato (10 dias, conforme Portaria MS nº 2.418/2005).",
    },
    resumo:
      "Direito garantido à gestante a um acompanhante de livre escolha durante todo o trabalho de parto, parto e pós-parto imediato (10 dias conforme Portaria MS nº 2.418/2005).",
    excecoes: [
      "A escolha do acompanhante cabe exclusivamente à gestante (independentemente de gênero ou grau de parentesco).",
    ],
  },
  crianca_adolescente_eca: {
    cit: {
      norma: "Lei nº 8.069/1990 (ECA)",
      dispositivo: "Art. 12",
      url_oficial: "https://www.planalto.gov.br/ccivil_03/leis/l8069.htm",
      resumo:
        "Estabelecimentos de atenção à saúde devem proporcionar condições para permanência em tempo integral de um dos pais ou responsável na internação de criança ou adolescente.",
    },
    resumo:
      "Direito garantido à permanência em tempo integral de um dos pais ou responsável durante internação de criança ou adolescente.",
    excecoes: [
      "Eventual restrição em setores de isolamento deve ser justificada tecnicamente pela equipe, garantindo alternativas seguras de acompanhamento.",
    ],
  },
  pessoa_idosa_60_mais: {
    cit: {
      norma: "Lei nº 10.741/2003 (Estatuto da Pessoa Idosa)",
      dispositivo: "Art. 16",
      url_oficial: "https://www.planalto.gov.br/ccivil_03/leis/2003/l10.741.htm",
      resumo:
        "À pessoa idosa internada ou em observação é assegurado o direito a acompanhante, salvo impossibilidade clínica segundo o critério médico devidamente justificado.",
    },
    resumo:
      "Direito garantido à pessoa idosa (60+) internada ou em observação a acompanhante em tempo integral.",
    excecoes: [
      "Somente pode ser restringido segundo o critério médico, por impossibilidade clínica devidamente justificada por escrito pelo profissional responsável.",
    ],
  },
  pessoa_com_deficiencia_lbi: {
    cit: {
      norma: "Lei nº 13.146/2015 (LBI)",
      dispositivo: "Art. 22",
      url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2015/lei/l13146.htm",
      resumo:
        "À pessoa com deficiência internada ou em observação é assegurado acompanhante ou atendente pessoal, com justificativa escrita em caso de impedimento clínico.",
    },
    resumo:
      "Direito garantido à pessoa com deficiência internada ou em observação a acompanhante ou atendente pessoal.",
    excecoes: [
      "Na impossibilidade de permanência, o órgão ou instituição deve justificar por escrito e adotar condições adequadas de acessibilidade.",
    ],
  },
};

const VALID_MODOS = new Set(["oncologia_30_60", "direito_acompanhante"]);
const VALID_ETAPAS = new Set(["suspeita_diagnostico_30d", "pos_laudo_tratamento_60d"]);
const VALID_REDES = new Set(["sus", "plano_saude"]);
const VALID_SERVICOS = new Set(["sus_publico", "privado_conveniado"]);

export function avaliarDireitosPaciente(rawInput = {}, paramsBundle = {}) {
  assertZeroPii(rawInput);
  const modo = rawInput.modo ?? "oncologia_30_60";
  if (!VALID_MODOS.has(modo)) {
    throw new Error(`Modo inválido: '${modo}'.`);
  }
  const canais = paramsBundle?.canais_emergencia || [];
  const aviso = paramsBundle?.aviso_legal || "";

  if (modo === "direito_acompanhante") {
    const perfil = rawInput.perfil_acompanhante ?? "mulher_lei_14737";
    const spec = COMPANION_SPECS[perfil];
    if (!spec) {
      throw new Error(`Perfil de acompanhante inválido: '${perfil}'.`);
    }
    const tipoServico = rawInput.tipo_servico ?? "sus_publico";
    if (!VALID_SERVICOS.has(tipoServico)) {
      throw new Error(`Tipo de serviço inválido: '${tipoServico}'.`);
    }
    const sedacao = Boolean(rawInput.envolve_sedacao_ou_rebaixamento);
    const restrito = Boolean(rawInput.ambiente_restrito_centro_cirurgico_uti);
    const recusa = Boolean(rawInput.houve_recusa_unidade);
    const excecoesOut = [...spec.excecoes];
    const restricaoValida = perfil === "mulher_lei_14737" && restrito;

    if (restrito && !restricaoValida) {
      excecoesOut.unshift(
        "Observação: a exceção sanitária expressa de centro cirúrgico/UTI do art. 19-J, § 2º, aplica-se diretamente à Lei nº 14.737/2023; para os demais perfis, eventual restrição exige justificativa clínica formal por escrito.",
      );
    }

    let status = "direito_assegurado";
    let garantido = true;
    let resumo = `${spec.resumo} (${spec.cit.norma}).`;
    if (restricaoValida) {
      status = "atencao_excecao_tecnica";
      garantido = false;
      resumo = `Atenção à exceção sanitária (${spec.cit.norma}): em centro cirúrgico ou UTI com restrição de segurança à saúde, o acompanhamento é restrito a profissional de saúde.`;
    } else if (recusa) {
      status = "recusa_irregular";
      garantido = true;
      resumo = `Possível recusa irregular (${spec.cit.norma}): ${spec.resumo} Exija justificativa formal por escrito.`;
    }

    if (perfil === "mulher_lei_14737" && sedacao) {
      excecoesOut.unshift(
        "ATENÇÃO (sedação/rebaixamento de consciência): na falta de indicação pela paciente, a unidade deve designar profissional de saúde, preferencialmente do sexo feminino (renúncia somente por escrito com 24h de antecedência, § 2º-A).",
      );
    }

    const passos = [
      "Informe à recepção o exercício do direito legal ao acompanhante (acompanhante maior de idade quando exigido; a Lei nº 14.737/2023 dispensa aviso prévio).",
    ];
    if (recusa && !restricaoValida) {
      passos.push(
        "Peça a negativa ou justificativa técnica por escrito, com nome do setor e data/hora (sem compartilhar dados clínicos em canais públicos).",
        tipoServico === "sus_publico"
          ? "Registre reclamação na Ouvidoria da unidade e no Disque Saúde / OuvSUS 136."
          : "Registre reclamação na Ouvidoria do serviço/operadora, Disque ANS 0800 701 9656 ou Procon local.",
        "Se persistir o impedimento, acione Defensoria Pública ou Ministério Público.",
      );
    }

    return {
      modo: "direito_acompanhante",
      status,
      prazo_legal_dias: null,
      dias_restantes_ou_excedidos: null,
      data_limite_iso: null,
      direito_acompanhante_garantido: garantido,
      excecoes_legais: excecoesOut,
      passos_praticos: passos,
      resumo,
      citacoes: [spec.cit],
      canais_emergencia: canais,
      aviso_legal: aviso,
    };
  }

  const etapa = rawInput.etapa_oncologia ?? "pos_laudo_tratamento_60d";
  if (!VALID_ETAPAS.has(etapa)) {
    throw new Error(`Etapa de oncologia inválida: '${etapa}'.`);
  }
  const diasRaw = rawInput.dias_corridos_espera ?? 0;
  const diasEspera = typeof diasRaw === "string" && diasRaw.trim() === "" ? NaN : Number(diasRaw);
  if (!Number.isInteger(diasEspera) || diasEspera < 0 || diasEspera > 3650) {
    throw new Error(`dias_corridos_espera inválido: '${rawInput.dias_corridos_espera}'.`);
  }
  const rede = rawInput.rede_atendimento ?? "sus";
  if (!VALID_REDES.has(rede)) {
    throw new Error(`Rede de atendimento inválida: '${rede}'.`);
  }
  const is30 = etapa === "suspeita_diagnostico_30d";
  const prazo = is30 ? 30 : 60;
  const cit = is30 ? CIT_LEI_13896 : CIT_LEI_12732;
  const etapaLabel = is30
    ? "realização dos exames diagnósticos (suspeita de câncer)"
    : "início do primeiro tratamento oncológico após laudo";
  const saldo = prazo - diasEspera;
  const hasData =
    rawInput.data_solicitacao_ou_laudo !== undefined &&
    rawInput.data_solicitacao_ou_laudo !== null;
  const dataLimite = hasData
    ? addDaysIso(String(rawInput.data_solicitacao_ou_laudo), prazo)
    : null;
  const excedido = diasEspera > prazo;

  const passos = [
    "Solicite protocolo formal por escrito na unidade/central de regulação com data da solicitação ou do laudo.",
    "Registre manifestação na Ouvidoria da Secretaria de Saúde (municipal ou estadual) e no Disque Saúde / OuvSUS 136.",
  ];
  if (rede === "plano_saude") {
    passos.push(
      "Para plano de saúde privado, acione a operadora com protocolo e, em caso de atraso ou negativa, registre NIP na ANS pelo 0800 701 9656.",
    );
  }
  if (excedido) {
    passos.push(
      "Guarde encaminhamentos, exames e protocolos (sem expor dados em redes públicas).",
      "Em caso de descumprimento persistente, procure Defensoria Pública (DPE/DPU) ou Ministério Público para garantia administrativa ou judicial da vaga.",
    );
  }

  const excecoes =
    rede === "plano_saude"
      ? [
          "As Leis 12.732/2012 e 13.896/2019 disciplinam diretamente o SUS; em planos privados aplicam-se complementarmente os prazos máximos da RN 566/2022 da ANS.",
        ]
      : [];

  return {
    modo: "oncologia_30_60",
    status: excedido ? "prazo_excedido" : "direito_assegurado",
    prazo_legal_dias: prazo,
    dias_restantes_ou_excedidos: saldo,
    data_limite_iso: dataLimite,
    direito_acompanhante_garantido: null,
    excecoes_legais: excecoes,
    passos_praticos: passos,
    resumo: excedido
      ? `Prazo legal de ${prazo} dias corridos excedido em ${Math.abs(saldo)} dia(s) para ${etapaLabel} (${cit.norma}).`
      : `Dentro do prazo legal de ${prazo} dias corridos para ${etapaLabel}: restam ${saldo} dia(s) (${cit.norma}).`,
    citacoes: [cit],
    canais_emergencia: canais,
    aviso_legal: aviso,
  };
}

const PRONTUARIO_MIN_SAFE_YEAR = 1900;
const PRONTUARIO_MAX_SAFE_YEAR = 9998;
const PRONTUARIO_STRICT_ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

const CIT_CEM_2217 = {
  norma: "Código de Ética Médica — Resolução CFM nº 2.217/2018",
  dispositivo: "Arts. 88 e 89",
  url_oficial: "https://sistemas.cfm.org.br/normas/arquivos/resolucoes/BR/2018/2217_2018.pdf",
  resumo:
    "Veda negar ao paciente acesso a seu prontuário ou deixar de lhe fornecer cópia (art. 88) e protege o sigilo do prontuário fora das hipóteses legais ou éticas de liberação (art. 89).",
};

const CIT_RECOMENDACAO_CFM_3_2014 = {
  norma: "Recomendação CFM nº 3/2014",
  dispositivo: "Acesso ao prontuário de paciente falecido (28/03/2014)",
  url_oficial: "https://sistemas.cfm.org.br/normas/visualizar/recomendacoes/BR/2014/3",
  resumo:
    "Orienta a disponibilização do prontuário de paciente falecido ao cônjuge/companheiro sobrevivente e sucessores legítimos em linha reta ou colateral até o 4º grau na ordem de vocação hereditária, salvo objeção expressa anterior do paciente.",
};

function buildCitCfm1821(guardaAnos) {
  return {
    norma: "Resolução CFM nº 1.821/2007",
    dispositivo: "Arts. 7º e 8º",
    url_oficial: "https://sistemas.cfm.org.br/normas/visualizar/resolucoes/BR/2007/1821",
    resumo: `Fixa o prazo mínimo de ${guardaAnos} anos, a partir do último registro, para guarda de prontuários em suporte de papel não digitalizados (art. 8º) e prevê guarda permanente para os arquivados em meio óptico, microfilmado ou digitalizado (art. 7º), regramento posteriormente harmonizado para papel e digitalizados pela Lei nº 13.787/2018, art. 6º.`,
  };
}

function buildCitLei13787(guardaAnos) {
  return {
    norma: "Lei nº 13.787/2018",
    dispositivo: "Art. 6º",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13787.htm",
    resumo: `Estabelece o prazo mínimo de ${guardaAnos} anos, a partir do último registro, para guarda obrigatória de prontuários de paciente (em meio físico ou eletrônico); após esse prazo, eventual eliminação segue regras legais e, se o registro ainda existir, mantém-se o acesso ao titular ou autorizado.`,
  };
}

function buildCitLgpd(lgpdDias, acessoGarantido) {
  const resumo = acessoGarantido
    ? `Assegura ao titular (ou representante legal autorizado) acesso aos dados pessoais mediante declaração simplificada (formato imediato) ou declaração completa em até ${lgpdDias} dias contados da data do requerimento.`
    : `Assegura exclusivamente ao titular (ou representante legal com procuração/vínculo formal) o direito de acesso aos dados pessoais mediante declaração simplificada (imediata) ou completa em até ${lgpdDias} dias; não confere prazo ou acesso a terceiro sem autorização.`;
  return {
    norma: "LGPD — Lei nº 13.709/2018",
    dispositivo: "Art. 19, incisos I e II",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
    resumo,
  };
}

const PRONTUARIO_ALLOWED_KEYS = new Set([
  "perfil_solicitante",
  "tipo_servico",
  "anos_desde_ultimo_registro",
  "dias_corridos_desde_pedido",
  "houve_recusa_ou_cobranca_abusiva",
  "retencao_por_inadimplencia",
]);
const PRONTUARIO_PERFIS = new Set([
  "proprio_paciente",
  "representante_legal",
  "familiar_paciente_falecido",
  "terceiro_sem_procuracao",
]);
const PRONTUARIO_SERVICOS = new Set(["sus_publico", "privado_clinica_hospital"]);

function isPlainObjectProntuario(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) === Object.prototype
  );
}

function formatValueForErrorProntuario(value) {
  if (value === null) return "null";
  if (typeof value === "symbol") return "symbol";
  if (typeof value === "object") return "object";
  if (typeof value === "bigint") return `${value}n`;
  return String(value);
}

function parseStrictIsoDateProntuario(value, fieldName) {
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string ISO AAAA-MM-DD (recebido: ${formatValueForErrorProntuario(value)}).`,
    );
  }
  const m = PRONTUARIO_STRICT_ISO_DATE_RE.exec(value);
  if (!m) {
    throw new RangeError(
      `'${fieldName}' deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras (recebido: '${value}').`,
    );
  }
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (y < PRONTUARIO_MIN_SAFE_YEAR || y > PRONTUARIO_MAX_SAFE_YEAR) {
    throw new RangeError(
      `'${fieldName}' deve estar entre os anos ${PRONTUARIO_MIN_SAFE_YEAR} e ${PRONTUARIO_MAX_SAFE_YEAR} (recebido: '${value}').`,
    );
  }
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCFullYear() !== y || check.getUTCMonth() + 1 !== mo || check.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${fieldName}': '${value}'.`);
  }
  return value;
}

function parseStrictBoolProntuario(value, fieldName, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") {
    throw new TypeError(
      `'${fieldName}' deve ser booleano (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  return value;
}

function parseStrictEnumProntuario(value, fieldName, allowed, fallback) {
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

function parseStrictIntProntuario(value, fieldName, minVal, maxVal, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "number") {
    throw new TypeError(
      `'${fieldName}' deve ser inteiro seguro (recebido: ${formatValueForErrorProntuario(value)}).`,
    );
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${fieldName}' não aceita -0.`);
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(
      `'${fieldName}' deve ser inteiro seguro (recebido: ${formatValueForErrorProntuario(value)}).`,
    );
  }
  if (value < minVal || value > maxVal) {
    throw new RangeError(`'${fieldName}' deve estar entre ${minVal} e ${maxVal} (recebido: ${value}).`);
  }
  return value;
}

function parseStrictPosSafeIntParam(obj, fieldName, label) {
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
      `'${label}.${fieldName}' deve ser inteiro seguro > 0 (recebido: ${formatValueForErrorProntuario(val)}).`,
    );
  }
  return val;
}

function validateProntuarioBundleAndParams(paramsBundle, competencia, refDateIso) {
  if (!isPlainObjectProntuario(paramsBundle)) {
    throw new TypeError("Pacote de parâmetros normativos inválido em avaliarAcessoProntuario.");
  }
  if (!Object.hasOwn(paramsBundle, "parametros") || !isPlainObjectProntuario(paramsBundle.parametros)) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido: 'parametros' ausente ou inválido.",
    );
  }
  const paramMap = paramsBundle.parametros;
  if (Object.keys(paramMap).length === 0) {
    throw new TypeError("Pacote de parâmetros normativos vazio em avaliarAcessoProntuario.");
  }
  if (
    Object.hasOwn(paramsBundle, "meta") &&
    paramsBundle.meta !== undefined &&
    !isPlainObjectProntuario(paramsBundle.meta)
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
        `'competencia' deve ser string não vazia (recebido: ${formatValueForErrorProntuario(competencia)}).`,
      );
    }
    if (!Object.hasOwn(paramMap, competencia)) {
      throw new RangeError(`Competência normativa desconhecida: '${competencia}'.`);
    }
    compArg = competencia;
  }

  let refDateArg = null;
  if (refDateIso !== undefined && refDateIso !== null) {
    refDateArg = parseStrictIsoDateProntuario(refDateIso, "refDateIso");
  }

  const { params } = resolveParams(paramsBundle, compArg, refDateArg);
  if (!isPlainObjectProntuario(params)) {
    throw new TypeError(
      "Parâmetros inválidos em avaliarAcessoProntuario: objeto 'params' ausente.",
    );
  }
  if (!Object.hasOwn(params, "meta") || !isPlainObjectProntuario(params.meta)) {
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
  parseStrictIsoDateProntuario(meta.effective_from, "params.meta.effective_from");

  if (!Object.hasOwn(params, "prontuario") || !isPlainObjectProntuario(params.prontuario)) {
    throw new TypeError("Parâmetros de prontuário ausentes ou inválidos em 'params.prontuario'.");
  }
  const guardaAnos = parseStrictPosSafeIntParam(
    params.prontuario,
    "guarda_minima_anos",
    "params.prontuario",
  );
  const lgpdDias = parseStrictPosSafeIntParam(
    params.prontuario,
    "lgpd_prazo_declaracao_completa_dias",
    "params.prontuario",
  );

  if (!Object.hasOwn(params, "falta_sus") || !isPlainObjectProntuario(params.falta_sus)) {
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
    if (!isPlainObjectProntuario(ch)) {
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

  return {
    meta,
    guardaAnos,
    lgpdDias,
    ouvidoriaTel: fsRaw.ouvidoria_sus_telefone.trim(),
    canaisEmergencia,
    avisoLegal: paramsBundle.aviso_legal,
  };
}

export function avaliarAcessoProntuario(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  if (!isPlainObjectProntuario(rawInput)) {
    throw new TypeError("Entrada inválida para avaliarAcessoProntuario.");
  }
  assertZeroPii(rawInput);
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(
        `Campo Symbol não permitido em avaliarAcessoProntuario: ${String(key)}.`,
      );
    }
    if (!PRONTUARIO_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em avaliarAcessoProntuario: '${key}'.`);
    }
  }

  const { meta, guardaAnos, lgpdDias, ouvidoriaTel, canaisEmergencia, avisoLegal } =
    validateProntuarioBundleAndParams(paramsBundle, competencia, refDateIso);

  const perfil = parseStrictEnumProntuario(
    rawInput.perfil_solicitante,
    "perfil_solicitante",
    PRONTUARIO_PERFIS,
    "proprio_paciente",
  );
  const tipoServico = parseStrictEnumProntuario(
    rawInput.tipo_servico,
    "tipo_servico",
    PRONTUARIO_SERVICOS,
    "sus_publico",
  );
  const anosRegistro = parseStrictIntProntuario(
    rawInput.anos_desde_ultimo_registro,
    "anos_desde_ultimo_registro",
    0,
    100,
    0,
  );
  const diasPedido = parseStrictIntProntuario(
    rawInput.dias_corridos_desde_pedido,
    "dias_corridos_desde_pedido",
    0,
    3650,
    0,
  );
  const recusaAbusiva = parseStrictBoolProntuario(
    rawInput.houve_recusa_ou_cobranca_abusiva,
    "houve_recusa_ou_cobranca_abusiva",
    false,
  );
  const retencaoInadimplencia = parseStrictBoolProntuario(
    rawInput.retencao_por_inadimplencia,
    "retencao_por_inadimplencia",
    false,
  );

  const dentroPrazoGuarda = anosRegistro < guardaAnos;

  const criterios = [];
  const alertas = [];
  const passos = [];
  let acessoGarantido = false;

  if (perfil === "proprio_paciente") {
    acessoGarantido = true;
    criterios.push(
      "Titular do prontuário: acesso direto e incondicional garantido (LGPD art. 19 e dever ético de disponibilização de cópia).",
    );
  } else if (perfil === "representante_legal") {
    acessoGarantido = true;
    criterios.push(
      "Representante legal ou procurador com poderes específicos: acesso assegurado mediante apresentação presencial de documento comprobatório.",
    );
  } else if (perfil === "familiar_paciente_falecido") {
    acessoGarantido = true;
    criterios.push(
      "Familiar/sucessor de paciente falecido: acesso orientado ao cônjuge/companheiro sobrevivente e sucessores legítimos em linha reta ou colateral até o 4º grau na ordem de vocação hereditária (Recomendação CFM nº 3/2014, salvo objeção expressa anterior do paciente).",
    );
    alertas.push(
      "A unidade pode exigir comprovação de óbito e vínculo sucessório/parentesco (apresentar exclusivamente no atendimento presencial ou canal seguro da instituição).",
    );
  } else {
    acessoGarantido = false;
    alertas.push(
      "Sigilo médico e LGPD: terceiro sem procuração ou vínculo legal comprovado não tem direito de acessar o prontuário de outra pessoa.",
    );
  }

  const prazoLgpdExcedido = acessoGarantido && diasPedido > lgpdDias;

  if (dentroPrazoGuarda) {
    if (acessoGarantido) {
      criterios.push(
        `Dentro do prazo mínimo obrigatório de guarda (${anosRegistro} de ${guardaAnos} anos — Lei nº 13.787/2018, art. 6º).`,
      );
    } else {
      criterios.push(
        `Dentro do prazo mínimo obrigatório de guarda (${anosRegistro} de ${guardaAnos} anos — Lei nº 13.787/2018, art. 6º), o que não confere direito de acesso a terceiro sem procuração ou vínculo legal.`,
      );
    }
  } else {
    alertas.push(
      `Prazo mínimo legal de guarda cumprido (${anosRegistro} anos >= ${guardaAnos} anos — Lei nº 13.787/2018, art. 6º). O descarte/eliminação pode ter ocorrido regularmente; contudo, se o arquivo ainda existir, o acesso ao titular ou autorizado permanece assegurado.`,
    );
  }

  if (acessoGarantido) {
    if (prazoLgpdExcedido) {
      alertas.push(
        `Prazo legal da LGPD excedido (${diasPedido} dias > ${lgpdDias} dias para declaração completa — LGPD art. 19, II; formato simplificado deve ser imediato).`,
      );
    } else {
      criterios.push(
        `Pedido dentro do prazo legal da LGPD para declaração completa (${diasPedido}/${lgpdDias} dias — art. 19, II; formato simplificado é imediato).`,
      );
    }

    if (retencaoInadimplencia) {
      alertas.push(
        "RECUSA GRAVE: é vedada a retenção de prontuário, laudos ou exames por dívida ou inadimplência financeira do paciente.",
      );
    }
    if (recusaAbusiva) {
      alertas.push(
        "Recusa injustificada ou cobrança abusiva é irregular: admite-se apenas ressarcimento de custo razoável de reprodução em cópia física, nunca cobrança impeditiva ou bloqueio da via digital.",
      );
    }
  } else if (retencaoInadimplencia || recusaAbusiva) {
    alertas.push(
      "Observação: as indicações de retenção por inadimplência ou recusa/cobrança abusiva não afastam o impedimento de sigilo médico para terceiro sem procuração ou vínculo legal comprovado.",
    );
  }

  let status;
  let resumo;
  if (!acessoGarantido) {
    status = "negado_sigilo";
    resumo =
      "Acesso negado por proteção de sigilo médico e LGPD: terceiro sem procuração ou vínculo legal não pode obter cópia de prontuário alheio.";
    passos.push(
      "Somente o titular, representante legal com procuração/vínculo formal ou sucessores legais (em caso de óbito) podem solicitar cópia do prontuário.",
      "Regularize eventual procuração com poderes específicos antes de renovar o pedido diretamente à instituição (não envie documentos por canais públicos).",
    );
  } else {
    if (retencaoInadimplencia || recusaAbusiva) {
      status = "recusa_irregular";
      resumo = retencaoInadimplencia
        ? "Recusa irregular grave: é vedada a retenção de prontuário ou exames por inadimplência. Exija entrega formal com protocolo."
        : "Recusa ou cobrança abusiva irregular: o acesso ao prontuário é direito assegurado (admite-se apenas custo razoável de cópia física, sem bloquear a via digital).";
    } else if (prazoLgpdExcedido) {
      status = "prazo_excedido";
      resumo = `Prazo legal da LGPD excedido (${diasPedido} dias > ${lgpdDias} dias para declaração completa — art. 19, II). Solicite resposta imediata com protocolo.`;
    } else if (!dentroPrazoGuarda) {
      status = "fora_prazo_guarda";
      resumo = `Prazo mínimo obrigatório de guarda de ${guardaAnos} anos cumprido (Lei nº 13.787/2018, art. 6º): eliminação pode ter ocorrido, mas se o registro ainda existir o acesso permanece garantido.`;
    } else {
      status = "direito_assegurado";
      resumo = `Direito de acesso ao prontuário assegurado (guarda mínima de ${guardaAnos} anos pela Lei nº 13.787/2018; resposta completa em até ${lgpdDias} dias pela LGPD, art. 19, II).`;
    }

    if (!dentroPrazoGuarda && (status === "recusa_irregular" || status === "prazo_excedido")) {
      resumo += ` Ressalva: o prazo mínimo legal de guarda de ${guardaAnos} anos já foi cumprido (Lei nº 13.787/2018, art. 6º); eventual eliminação pode ter ocorrido regularmente, mas se o registro ainda existir o acesso permanece assegurado.`;
    }

    passos.push(
      "Formalize o pedido por escrito ao setor de prontuários/SAME ou ao Encarregado de Dados (DPO) da unidade, guardando o número de protocolo e a data da solicitação.",
      tipoServico === "sus_publico"
        ? `Em caso de atraso ou negativa no SUS, registre reclamação na Ouvidoria da unidade e no Disque Saúde / OuvSUS ${ouvidoriaTel}.`
        : "Em clínica ou hospital privado, registre reclamação na Ouvidoria da instituição e no Procon (em especial diante de cobrança abusiva ou retenção por dívida).",
      "Diante de recusa injustificada ou impedimento ético, protocole denúncia no Conselho Regional de Medicina (CRM) da UF com cópia do protocolo do pedido.",
      "Em descumprimento dos prazos ou direitos do titular pela LGPD, registre demanda junto à Autoridade Nacional de Proteção de Dados (ANPD).",
      "Persistindo a recusa ou demora relevante, procure a Defensoria Pública (DPE/DPU) ou o Ministério Público para garantia do acesso.",
    );
  }

  const citacoes = [
    buildCitLei13787(guardaAnos),
    buildCitCfm1821(guardaAnos),
    buildCitLgpd(lgpdDias, acessoGarantido),
    CIT_CEM_2217,
  ];
  if (perfil === "familiar_paciente_falecido") {
    citacoes.push(CIT_RECOMENDACAO_CFM_3_2014);
  }
  if (acessoGarantido && tipoServico === "sus_publico") {
    citacoes.push({
      norma: "Lei nº 13.460/2017",
      dispositivo: `Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel})`,
      url_oficial:
        "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus",
      resumo: "Canal oficial de reclamação, acompanhamento e resposta ao usuário do SUS.",
    });
  }

  return {
    status,
    acesso_garantido: acessoGarantido,
    guarda_minima_anos: guardaAnos,
    dentro_prazo_guarda: dentroPrazoGuarda,
    lgpd_prazo_dias: lgpdDias,
    prazo_lgpd_excedido: prazoLgpdExcedido,
    criterios_atendidos: criterios,
    alertas,
    passos_praticos: passos,
    resumo,
    citacoes,
    versao_parametros: meta.version,
    provisional: Boolean(meta.provisional),
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}
