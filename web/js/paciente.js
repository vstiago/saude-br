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

const CIT_LEI_11634 = {
  norma: "Lei nº 11.634/2007",
  dispositivo: "Art. 1º, I e II, §§ 1º e 2º, e art. 2º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/lei/l11634.htm",
  resumo:
    "Assegura à gestante assistida pelo SUS o conhecimento e a vinculação prévia à maternidade na qual será realizado o parto (art. 1º, I) e à maternidade de atendimento em caso de intercorrência pré-natal (art. 1º, II), comprovadamente aptas conforme o risco gestacional, inclusive no puerpério (§§ 1º e 2º), observados os requisitos de transferência segura em caso de falta de aptidão técnica ou de pessoal (art. 2º).",
};

const CIT_REDE_ALYNE = {
  norma: "Portaria GM/MS nº 5.350/2024 (Rede Alyne)",
  dispositivo: "Altera PRC GM/MS nº 3/2017 — vinculação territorial e visita prévia",
  url_oficial: "https://www.gov.br/saude/pt-br",
  resumo:
    "Diretriz do Ministério da Saúde para organização da rede materna e infantil, vinculação territorial e visita prévia à maternidade de referência (distinta do texto legal estrito da Lei nº 11.634/2007).",
};

const CIT_LEI_11108 = {
  norma: "Lei nº 11.108/2005",
  dispositivo:
    "Art. 19-J da Lei nº 8.080/1990 (Portaria MS nº 2.418, de 2 de dezembro de 2005, art. 1º, § 1º)",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11108.htm",
  resumo:
    "Garante à parturiente um acompanhante de sua livre escolha durante todo o trabalho de parto, parto e pós-parto imediato (período de 10 dias após o parto, salvo intercorrências a critério médico, com acomodação e principais refeições ao acompanhante — Portaria MS nº 2.418/2005, art. 1º, § 1º).",
};

const CIT_LEI_14721 = {
  norma: "Lei nº 14.721/2023",
  dispositivo: "Art. 8º, § 11, e art. 10, VII, da Lei nº 8.069/1990 (ECA)",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14721.htm",
  resumo:
    "Prevê que a assistência psicológica à gestante, parturiente e puérpera deve ser indicada após avaliação do profissional de saúde no pré-natal e no puerpério, com encaminhamento de acordo com o prognóstico (art. 8º, § 11), e estabelece atividades de educação, conscientização e esclarecimentos sobre saúde mental da mulher na gravidez e no puerpério (art. 10, VII).",
};

const CIT_LEI_14737 = {
  norma: "Lei nº 14.737/2023",
  dispositivo: "Art. 19-J, §§ 1º, 2º, 2º-A, 3º, 4º e 5º, da Lei nº 8.080/1990",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14737.htm",
  resumo:
    "Garante à mulher acompanhante maior de idade em consultas, exames e procedimentos nos serviços públicos ou privados de saúde. Em sedação/rebaixamento sem acompanhante indicado, a unidade indica (preferencialmente profissional de saúde do sexo feminino, sem custo — § 2º), admitindo renúncia por escrito com no mínimo 24h de antecedência, após esclarecimento, assinada e arquivada em prontuário (§ 2º-A). Em centro cirúrgico ou UTI com restrições de segurança/saúde justificadas pelo corpo clínico, somente acompanhante profissional de saúde (§ 4º); em urgência/emergência, profissionais são autorizados a agir mesmo na ausência do acompanhante requerido (§ 5º).",
};

const CIT_LEI_14154 = {
  norma: "Lei nº 14.154/2021",
  dispositivo: "Art. 10, inciso III e §§ 1º, 2º, 3º e 4º, da Lei nº 8.069/1990 (ECA)",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14154.htm",
  resumo:
    "Amplia de forma escalonada o rol de doenças rastreadas pelo Teste do Pezinho no SUS conforme etapas e cronograma do Ministério da Saúde (§§ 1º a 3º) e estabelece o dever de informação dos profissionais de saúde no pré-natal e no puerpério imediato sobre a importância do exame e eventuais diferenças entre o SUS e a rede privada (§ 4º).",
};

const CIT_LEI_12303 = {
  norma: "Lei nº 12.303/2010",
  dispositivo: "Art. 1º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2010/lei/l12303.htm",
  resumo:
    "Torna obrigatória a realização gratuita do exame Emissões Otoacústicas Evocadas (Teste da Orelhinha) em todos os hospitais e maternidades.",
};

const CIT_CORACAOZINHO = {
  norma: "Portaria SCTIE/MS nº 20, de 10 de junho de 2014",
  dispositivo: "Incorporação universal da oximetria de pulso (Teste do Coraçãozinho)",
  url_oficial:
    "https://www.gov.br/saude/pt-br/centrais-de-conteudo/publicacoes/notas-tecnicas/2021/nota-tecnica-no-18-2021.pdf",
  resumo:
    "Incorpora universalmente a oximetria de pulso (Teste do Coraçãozinho) na triagem neonatal do SUS, conforme orientações técnicas do Ministério da Saúde.",
};

const CIT_OLHINHO = {
  norma: "Diretrizes de Atenção à Saúde Ocular na Infância (Ministério da Saúde)",
  dispositivo: "Teste do Reflexo Vermelho (TRV / Teste do Olhinho)",
  url_oficial: "https://www.gov.br/saude/pt-br",
  resumo:
    "Diretriz técnica do Ministério da Saúde para realização do Teste do Reflexo Vermelho (TRV / Teste do Olhinho) na triagem neonatal e acompanhamento infantil no SUS.",
};

const CIT_LEI_13002 = {
  norma: "Lei nº 13.002/2014",
  dispositivo: "Art. 1º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2014/lei/l13002.htm",
  resumo:
    "Torna obrigatória a realização do Protocolo de Avaliação do Frênulo da Língua em Bebês (Teste da Linguinha).",
};

const CIT_PRC_RAPS = {
  norma: "Portaria de Consolidação GM/MS nº 3/2017",
  dispositivo: "Anexo V — Rede de Atenção Psicossocial (RAPS; origem: Portaria GM/MS nº 3.088/2011)",
  url_oficial: "https://www.gov.br/saude/pt-br/composicao/saes/desmad/raps",
  resumo:
    "Institui a RAPS (origem: Portaria GM/MS nº 3.088/2011) e estabelece o funcionamento dos CAPS como serviços de porta aberta, sem necessidade de encaminhamento prévio.",
};

const URL_OUVSUS_GESTANTE_RAPS =
  "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus";

function addCitationUnique(citacoes, cit) {
  if (citacoes.every((existing) => existing.norma !== cit.norma)) {
    citacoes.push(cit);
  }
}

function buildCitLei10216(prazoMpHoras) {
  return {
    norma: "Lei nº 10.216/2001",
    dispositivo: "Arts. 4º, 6º, 7º, 8º (§§ 1º e 2º) e 9º",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/leis/leis_2001/l10216.htm",
    resumo: `Dispõe sobre a proteção e os direitos das pessoas portadoras de transtornos mentais: a internação, em qualquer de suas modalidades, só é indicada quando os recursos extra-hospitalares se mostrarem insuficientes (art. 4º); exige laudo médico circunstanciado em todas as 3 modalidades (art. 6º); e prevê comunicação em até ${prazoMpHoras} horas ao Ministério Público Estadual pelo responsável técnico na internação involuntária, inclusive quando da respectiva alta (art. 8º, § 1º).`,
  };
}

function buildCitOuvSusGestanteRaps(ouvidoriaTel) {
  return {
    norma: "Lei nº 13.460/2017",
    dispositivo: `Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel})`,
    url_oficial: URL_OUVSUS_GESTANTE_RAPS,
    resumo: "Canal oficial de reclamação, acompanhamento e resposta ao usuário do SUS.",
  };
}

const TESTES_NEONATAIS_GRATUITOS = [
  "Teste do Pezinho ampliado (Lei nº 14.154/2021 — implementação escalonada conforme etapas do Ministério da Saúde e dever de informação no pré-natal e puerpério imediato)",
  "Teste da Orelhinha — Emissões Otoacústicas Evocadas (Lei nº 12.303/2010)",
  "Teste do Olhinho — Teste do Reflexo Vermelho (Diretrizes de Atenção à Saúde Ocular na Infância do Ministério da Saúde)",
  "Teste do Coraçãozinho — oximetria de pulso (Portaria SCTIE/MS nº 20, de 10 de junho de 2014)",
  "Teste da Linguinha — avaliação do frênulo lingual (Lei nº 13.002/2014)",
];

const PORTAS_ENTRADA_RAPS = {
  adulto_geral:
    "UBS e CAPS I / II / III (porta aberta — sem necessidade de encaminhamento prévio)",
  crianca_adolescente:
    "UBS e CAPS i (infantojuvenil — porta aberta, sem necessidade de encaminhamento prévio)",
  alcool_outras_drogas:
    "UBS e CAPS AD / CAPS AD III (porta aberta — sem necessidade de encaminhamento prévio)",
  urgencia_crise:
    "UPA 24h, SAMU 192, pronto-socorro geral e apoio emocional CVV 188 (24h, gratuito e sigiloso)",
};

const GESTANTE_RAPS_MODOS = new Set(["gestante_parto_neonatal", "saude_mental_raps"]);
const GESTANTE_RAPS_ETAPAS = new Set([
  "pre_natal",
  "vinculacao_maternidade",
  "parto_pos_parto",
  "triagem_neonatal",
]);
const GESTANTE_RAPS_PUBLICOS = new Set([
  "adulto_geral",
  "crianca_adolescente",
  "alcool_outras_drogas",
  "urgencia_crise",
]);
const GESTANTE_RAPS_MODALIDADES = new Set([
  "nenhuma_ambulatorial",
  "voluntaria",
  "involuntaria",
  "compulsoria",
]);
const GESTANTE_RAPS_ALLOWED_KEYS = new Set([
  "modo",
  "etapa_gestacao",
  "maternidade_vinculada_informada",
  "houve_recusa_vaga_ou_acompanhante",
  "publico_raps",
  "modalidade_internacao",
  "horas_desde_internacao_involuntaria",
  "comunicacao_mp_realizada",
  "unidade_exigiu_encaminhamento_caps",
]);

function validateGestanteRapsBundleAndParams(paramsBundle, competencia, refDateIso) {
  if (!isPlainObjectProntuario(paramsBundle)) {
    throw new TypeError("Pacote de parâmetros normativos inválido em avaliarGestanteERaps.");
  }
  if (!Object.hasOwn(paramsBundle, "parametros") || !isPlainObjectProntuario(paramsBundle.parametros)) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido: 'parametros' ausente ou inválido.",
    );
  }
  const paramMap = paramsBundle.parametros;
  if (Object.keys(paramMap).length === 0) {
    throw new TypeError("Pacote de parâmetros normativos vazio em avaliarGestanteERaps.");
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
    throw new TypeError("Parâmetros inválidos em avaliarGestanteERaps: objeto 'params' ausente.");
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

  if (!Object.hasOwn(params, "gestante_raps") || !isPlainObjectProntuario(params.gestante_raps)) {
    throw new TypeError(
      "Parâmetros de gestante/RAPS ausentes ou inválidos em 'params.gestante_raps'.",
    );
  }
  const prazoMpHorasCfg = parseStrictPosSafeIntParam(
    params.gestante_raps,
    "prazo_comunicacao_mp_horas",
    "params.gestante_raps",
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
    prazoMpHorasCfg,
    ouvidoriaTel: fsRaw.ouvidoria_sus_telefone.trim(),
    canaisEmergencia,
    avisoLegal: paramsBundle.aviso_legal,
  };
}

export function avaliarGestanteERaps(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  if (!isPlainObjectProntuario(rawInput)) {
    throw new TypeError("Entrada inválida para avaliarGestanteERaps.");
  }
  assertZeroPii(rawInput);
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Campo Symbol não permitido em avaliarGestanteERaps: ${String(key)}.`);
    }
    if (!GESTANTE_RAPS_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em avaliarGestanteERaps: '${key}'.`);
    }
  }

  const { meta, prazoMpHorasCfg, ouvidoriaTel, canaisEmergencia, avisoLegal } =
    validateGestanteRapsBundleAndParams(paramsBundle, competencia, refDateIso);

  const modo = parseStrictEnumProntuario(
    rawInput.modo,
    "modo",
    GESTANTE_RAPS_MODOS,
    "gestante_parto_neonatal",
  );
  const etapa = parseStrictEnumProntuario(
    rawInput.etapa_gestacao,
    "etapa_gestacao",
    GESTANTE_RAPS_ETAPAS,
    "vinculacao_maternidade",
  );
  const maternidadeInformada = parseStrictBoolProntuario(
    rawInput.maternidade_vinculada_informada,
    "maternidade_vinculada_informada",
    true,
  );
  const houveRecusa = parseStrictBoolProntuario(
    rawInput.houve_recusa_vaga_ou_acompanhante,
    "houve_recusa_vaga_ou_acompanhante",
    false,
  );
  const publicoRaps = parseStrictEnumProntuario(
    rawInput.publico_raps,
    "publico_raps",
    GESTANTE_RAPS_PUBLICOS,
    "adulto_geral",
  );
  const modalidade = parseStrictEnumProntuario(
    rawInput.modalidade_internacao,
    "modalidade_internacao",
    GESTANTE_RAPS_MODALIDADES,
    "nenhuma_ambulatorial",
  );
  const horasInvoluntaria = parseStrictIntProntuario(
    rawInput.horas_desde_internacao_involuntaria,
    "horas_desde_internacao_involuntaria",
    0,
    8760,
    0,
  );
  const comunicacaoMp = parseStrictBoolProntuario(
    rawInput.comunicacao_mp_realizada,
    "comunicacao_mp_realizada",
    false,
  );
  const exigiuEncaminhamento = parseStrictBoolProntuario(
    rawInput.unidade_exigiu_encaminhamento_caps,
    "unidade_exigiu_encaminhamento_caps",
    false,
  );

  if (modo === "saude_mental_raps") {
    const porta = PORTAS_ENTRADA_RAPS[publicoRaps];
    let status = "direito_assegurado";
    const direitos = [
      "Acesso aos serviços da RAPS (UBS e CAPS) em regime de porta aberta, sem necessidade de encaminhamento prévio (Portaria de Consolidação GM/MS nº 3/2017, Anexo V; origem: Portaria GM/MS nº 3.088/2011).",
      "A internação psiquiátrica, em qualquer de suas modalidades, só será indicada quando os recursos extra-hospitalares se mostrarem insuficientes (Lei nº 10.216/2001, art. 4º).",
      "Atenção em saúde mental orientada ao cuidado em liberdade, ao sigilo e ao respeito à dignidade da pessoa (Lei nº 10.216/2001).",
    ];
    const alertas = [];
    const passos = [];
    let ouvsusIncluido = false;
    let prazoMpHoras = null;
    let prazoMpExcedido = null;

    if (modalidade === "involuntaria") {
      prazoMpHoras = prazoMpHorasCfg;
      prazoMpExcedido = !comunicacaoMp && horasInvoluntaria > prazoMpHorasCfg;
    }

    if (publicoRaps === "urgencia_crise") {
      alertas.push(
        "Em urgência ou crise imediata, acione apoio agora: CVV 188 (apoio emocional 24h, gratuito e sigiloso), SAMU 192 ou Corpo de Bombeiros 193.",
      );
      passos.push(
        "Apoio imediato e gratuito 24h: ligue CVV 188 (apoio emocional sigiloso), SAMU 192 (emergência médica) ou Corpo de Bombeiros 193 (resgate).",
      );
    }

    if (prazoMpExcedido) {
      passos.push(
        `URGENTE — prazo legal excedido: acione imediatamente o Ministério Público Estadual, a Defensoria Pública (DPE/DPU) e registre manifestação no OuvSUS ${ouvidoriaTel} informando o descumprimento do prazo de ${prazoMpHorasCfg} horas.`,
      );
      ouvsusIncluido = true;
    }

    passos.push(`Porta de entrada recomendada (sem encaminhamento prévio): ${porta}.`);

    if (publicoRaps !== "urgencia_crise") {
      passos.push(
        "Em caso de urgência ou crise aguda, acione imediatamente CVV 188 (24h, gratuito e sigiloso), SAMU 192 ou Corpo de Bombeiros 193.",
      );
    }

    if (exigiuEncaminhamento) {
      status = "atencao_ou_irregularidade";
      alertas.push(
        "Exigência indevida de encaminhamento: na Rede de Atenção Psicossocial (RAPS), os CAPS operam em regime de porta aberta, sem necessidade de encaminhamento prévio (Portaria de Consolidação GM/MS nº 3/2017, Anexo V; origem: Portaria GM/MS nº 3.088/2011).",
      );
      if (ouvsusIncluido) {
        passos.push(
          "Solicite registro formal por escrito caso o atendimento em CAPS seja condicionado a encaminhamento prévio e apresente também à Ouvidoria municipal de saúde.",
        );
      } else {
        passos.push(
          `Solicite registro formal por escrito caso o atendimento em CAPS seja condicionado a encaminhamento prévio e registre manifestação no OuvSUS ${ouvidoriaTel} ou na Ouvidoria municipal de saúde.`,
        );
        ouvsusIncluido = true;
      }
    }

    if (modalidade === "voluntaria") {
      direitos.push(
        "Internação voluntária exige laudo médico circunstanciado caracterizando os motivos (Lei nº 10.216/2001, art. 6º).",
        "Internação voluntária exige declaração assinada pela pessoa no ato de admissão e termina por solicitação escrita do paciente ou por determinação do médico assistente (Lei nº 10.216/2001, art. 7º).",
      );
    } else if (modalidade === "involuntaria") {
      direitos.push(
        "Internação involuntária exige laudo médico circunstanciado caracterizando os motivos (Lei nº 10.216/2001, art. 6º).",
        `Comunicação obrigatória pelo responsável técnico do estabelecimento ao Ministério Público Estadual em até ${prazoMpHorasCfg} horas, inclusive quando da respectiva alta (Lei nº 10.216/2001, art. 8º, § 1º).`,
        "O término da internação involuntária ocorre por solicitação escrita do familiar/responsável legal ou por determinação do especialista responsável pelo tratamento (art. 8º, § 2º).",
      );
      if (prazoMpExcedido) {
        status = "prazo_excedido";
        alertas.push(
          `PRAZO EXCEDIDO (Lei nº 10.216/2001, art. 8º, § 1º): já se passaram ${horasInvoluntaria} horas desde a internação involuntária sem confirmação de comunicação ao Ministério Público Estadual (prazo máximo: ${prazoMpHorasCfg} horas).`,
        );
      } else if (comunicacaoMp) {
        passos.push(
          "Solicite comprovante ou protocolo da comunicação realizada ao Ministério Público Estadual (sem expor dados pessoais em canais públicos).",
        );
      } else {
        const restantes = prazoMpHorasCfg - horasInvoluntaria;
        passos.push(
          `Acompanhamento de prazo: restam ${restantes} hora(s) dentro do limite legal de ${prazoMpHorasCfg}h para o responsável técnico comunicar a internação involuntária ao Ministério Público Estadual (art. 8º, § 1º).`,
        );
      }
    } else if (modalidade === "compulsoria") {
      direitos.push(
        "Internação compulsória exige laudo médico circunstanciado caracterizando os motivos (Lei nº 10.216/2001, art. 6º).",
        "Internação compulsória é determinada pelo juiz competente, que levará em conta as condições de segurança do estabelecimento, quanto à salvaguarda do paciente, dos demais internados e funcionários (Lei nº 10.216/2001, art. 9º).",
      );
      passos.push(
        "Acompanhe os atos processuais com apoio de advogado ou da Defensoria Pública (DPE/DPU).",
      );
    }

    if (modalidade !== "involuntaria" && (horasInvoluntaria > 0 || comunicacaoMp)) {
      alertas.push(
        `Observação: o prazo legal de comunicação ao Ministério Público Estadual (${prazoMpHorasCfg}h — Lei nº 10.216/2001, art. 8º, § 1º) aplica-se apenas à modalidade 'involuntaria'; na modalidade '${modalidade}', as horas informadas e o status de comunicação ao MP não configuram descumprimento desse prazo.`,
      );
    }

    if (!ouvsusIncluido) {
      passos.push(
        `Para informações, elogios ou reclamações sobre a rede pública, utilize o Disque Saúde / OuvSUS ${ouvidoriaTel}.`,
      );
      ouvsusIncluido = true;
    }

    let resumo;
    if (prazoMpExcedido) {
      resumo = `Prazo legal de ${prazoMpHorasCfg}h excedido (${horasInvoluntaria}h) para comunicação da internação involuntária ao Ministério Público Estadual (Lei nº 10.216/2001, art. 8º, § 1º). Porta de entrada RAPS: ${porta}.`;
    } else if (exigiuEncaminhamento) {
      resumo = `Atenção: exigência indevida de encaminhamento prévio. Na RAPS, o atendimento é porta aberta. Porta de entrada: ${porta}.`;
    } else if (modalidade === "involuntaria") {
      resumo = `Internação involuntária exige laudo médico circunstanciado (art. 6º) e comunicação ao Ministério Público Estadual em até ${prazoMpHorasCfg}h, inclusive na alta (Lei nº 10.216/2001, art. 8º, § 1º). Porta de entrada RAPS: ${porta}.`;
    } else if (modalidade === "compulsoria") {
      resumo = `Internação compulsória exige laudo médico circunstanciado (art. 6º) e é determinada pelo juiz competente, consideradas as condições de segurança do estabelecimento (Lei nº 10.216/2001, art. 9º). Porta de entrada RAPS: ${porta}.`;
    } else if (modalidade === "voluntaria") {
      resumo = `Internação voluntária exige laudo médico circunstanciado (art. 6º), declaração assinada e termina por solicitação escrita do paciente ou determinação do médico assistente (Lei nº 10.216/2001, art. 7º). Porta de entrada RAPS: ${porta}.`;
    } else {
      resumo = `Roteador RAPS (sem triagem clínica): porta de entrada recomendada — ${porta}.`;
    }

    return {
      modo: "saude_mental_raps",
      status,
      porta_entrada_recomendada: porta,
      exige_encaminhamento_previo: false,
      prazo_comunicacao_mp_horas: prazoMpHoras,
      prazo_mp_excedido: prazoMpExcedido,
      direitos_garantidos: direitos,
      testes_neonatais_gratuitos: [],
      alertas,
      passos_praticos: passos,
      resumo,
      citacoes: [
        CIT_PRC_RAPS,
        buildCitLei10216(prazoMpHorasCfg),
        buildCitOuvSusGestanteRaps(ouvidoriaTel),
      ],
      versao_parametros: meta.version,
      provisional: Boolean(meta.provisional),
      canais_emergencia: canaisEmergencia,
      aviso_legal: avisoLegal,
    };
  }

  let status = "direito_assegurado";
  const direitos = [];
  const testes = [];
  const alertas = [];
  const passos = [];
  const citacoes = [];
  let ouvsusIncluido = false;
  let baseResumo;

  if (etapa === "pre_natal") {
    direitos.push(
      "Acompanhamento pré-natal gratuito e contínuo na Atenção Primária (UBS) do SUS.",
      "Assistência psicológica à gestante, parturiente e puérpera indicada após avaliação do profissional de saúde no pré-natal e no puerpério, com encaminhamento conforme o prognóstico, além de ações educativas sobre saúde mental (Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII).",
      "Direito a acompanhante maior de idade em consultas, exames e procedimentos em serviços públicos ou privados, observadas as regras de sedação, renúncia escrita com 24h, centro cirúrgico/UTI e urgência/emergência (Lei nº 14.737/2023 — art. 19-J, §§ 1º a 5º).",
      "Direito ao conhecimento e à vinculação prévia à maternidade do parto e de atendimento de intercorrência pré-natal, comprovadamente aptas conforme o risco gestacional, inclusive no puerpério (Lei nº 11.634/2007, art. 1º, I e II, §§ 1º e 2º).",
    );
    for (const cit of [CIT_LEI_14721, CIT_LEI_14737, CIT_LEI_11634]) {
      addCitationUnique(citacoes, cit);
    }
    passos.push(
      "Mantenha o registro de consultas e exames na Caderneta da Gestante junto à UBS de referência (sem expor dados pessoais em canais públicos).",
      "Solicite à equipe do pré-natal avaliação sobre necessidade de assistência psicológica e orientações de saúde mental na gravidez e no puerpério (Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII).",
      "Informe à recepção o exercício do direito a acompanhante maior de idade em consultas e exames (em sedação sem indicação prévia, a unidade designa acompanhante, preferencialmente profissional de saúde do sexo feminino, sem custo — Lei nº 14.737/2023, § 2º; renúncia escrita com 24h — § 2º-A; restrições justificadas em centro cirúrgico/UTI — § 4º; urgência — § 5º).",
    );
    if (!maternidadeInformada) {
      status = "atencao_ou_irregularidade";
      alertas.push(
        "Maternidade de referência não informada no pré-natal: a gestante tem direito legal ao conhecimento e à vinculação prévia à maternidade do parto e de atendimento de intercorrência pré-natal (Lei nº 11.634/2007, art. 1º, I e II).",
      );
      if (!houveRecusa) {
        passos.push(
          `Peça a indicação formal da maternidade vinculada na UBS; se não houver resposta, registre manifestação na Ouvidoria municipal de saúde e no OuvSUS ${ouvidoriaTel}.`,
        );
        ouvsusIncluido = true;
      }
      baseResumo =
        "maternidade de referência ainda não informada no pré-natal. A vinculação prévia para o parto e intercorrências pré-natais é direito legal no SUS (Lei nº 11.634/2007, art. 1º, I e II).";
    } else {
      baseResumo =
        "direitos assegurados no pré-natal do SUS: acompanhamento pré-natal, assistência psicológica indicada após avaliação profissional (Lei nº 14.721/2023), acompanhante maior de idade com as exceções legais (Lei nº 14.737/2023) e vinculação prévia à maternidade (Lei nº 11.634/2007).";
    }
  } else if (etapa === "vinculacao_maternidade") {
    direitos.push(
      "Conhecimento e vinculação prévia à maternidade para o parto e para atendimento de intercorrência pré-natal, comprovadamente aptas conforme risco gestacional, inclusive no puerpério, com requisitos de transferência segura na falta de aptidão técnica ou de pessoal (Lei nº 11.634/2007, art. 1º, I e II, §§ 1º e 2º, e art. 2º).",
      "Organização da rede, vinculação territorial e visita prévia à maternidade de referência conforme diretrizes da Rede Alyne (Portaria GM/MS nº 5.350/2024, que altera a PRC GM/MS nº 3/2017).",
      "Direito a acompanhante de livre escolha durante trabalho de parto, parto e pós-parto imediato (10 dias após o parto, salvo intercorrências a critério médico, com acomodação e principais refeições — Lei nº 11.108/2005 e Portaria MS nº 2.418/2005, art. 1º, § 1º).",
    );
    for (const cit of [CIT_LEI_11634, CIT_REDE_ALYNE, CIT_LEI_11108]) {
      addCitationUnique(citacoes, cit);
    }
    passos.push(
      "Solicite na UBS/pré-natal o registro formal da maternidade de referência na Caderneta da Gestante.",
      "Consulte a maternidade vinculada para agendar visita prévia conforme a organização territorial da Rede Alyne (Portaria GM/MS nº 5.350/2024).",
    );
    if (!maternidadeInformada) {
      status = "atencao_ou_irregularidade";
      alertas.push(
        "Maternidade de referência não informada: a gestante tem direito legal ao conhecimento e à vinculação prévia à maternidade do parto e de atendimento de intercorrência pré-natal (Lei nº 11.634/2007, art. 1º, I e II).",
      );
      if (!houveRecusa) {
        passos.push(
          `Peça a indicação formal da maternidade vinculada na UBS; se não houver resposta, registre manifestação na Ouvidoria municipal de saúde e no OuvSUS ${ouvidoriaTel}.`,
        );
        ouvsusIncluido = true;
      }
      baseResumo =
        "maternidade de referência ainda não informada. A vinculação prévia para o parto e intercorrências pré-natais é direito legal no SUS (Lei nº 11.634/2007).";
    } else {
      baseResumo =
        "vinculação prévia à maternidade para o parto e intercorrências pré-natais assegurada no SUS (Lei nº 11.634/2007), com visita prévia prevista na organização da Rede Alyne (Portaria GM/MS nº 5.350/2024).";
    }
  } else if (etapa === "parto_pos_parto") {
    direitos.push(
      "Acompanhante de livre escolha durante todo o trabalho de parto, parto e pós-parto imediato (10 dias após o parto, salvo intercorrências a critério médico, com acomodação e principais refeições — Lei nº 11.108/2005 e Portaria MS nº 2.418/2005, art. 1º, § 1º), independentemente de gênero ou parentesco.",
      "Assistência psicológica à gestante, parturiente e puérpera indicada após avaliação do profissional de saúde no pré-natal e no puerpério, com encaminhamento conforme o prognóstico (Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII).",
      "Acompanhante maior de idade em exames e procedimentos correlatos nos serviços públicos ou privados, observadas as exceções legais de sedação (§ 2º), renúncia escrita com 24h (§ 2º-A), centro cirúrgico/UTI com restrição justificada (§ 4º) e urgência/emergência (§ 5º) (Lei nº 14.737/2023).",
    );
    for (const cit of [CIT_LEI_11108, CIT_LEI_14721, CIT_LEI_14737]) {
      addCitationUnique(citacoes, cit);
    }
    passos.push(
      "Informe à maternidade a escolha do acompanhante para o trabalho de parto, parto e pós-parto imediato.",
      "Solicite à equipe da unidade avaliação quanto à assistência psicológica no pós-parto e esclarecimentos sobre saúde mental (Lei nº 14.721/2023).",
    );
    if (!maternidadeInformada) {
      alertas.push(
        "Observação: a indicação maternidade_vinculada_informada=False refere-se às etapas de pré-natal e vinculação prévia (Lei nº 11.634/2007, art. 1º, I e II); no parto e pós-parto, caso haja falta de aptidão técnica ou de pessoal, devem ser cumpridos os requisitos de transferência segura (art. 2º).",
      );
      addCitationUnique(citacoes, CIT_LEI_11634);
    }
    baseResumo =
      "direitos assegurados no parto e pós-parto: acompanhante de livre escolha por 10 dias no pós-parto imediato (Lei nº 11.108/2005 e Portaria MS nº 2.418/2005), assistência psicológica indicada após avaliação profissional (Lei nº 14.721/2023) e regras de acompanhante em procedimentos correlatos (Lei nº 14.737/2023).";
  } else {
    testes.push(...TESTES_NEONATAIS_GRATUITOS);
    direitos.push(
      "Realização gratuita dos 5 testes de triagem neonatal no SUS: Pezinho ampliado (Lei nº 14.154/2021), Orelhinha (Lei nº 12.303/2010), Olhinho (Diretrizes do MS), Coraçãozinho (Portaria SCTIE/MS nº 20/2014) e Linguinha (Lei nº 13.002/2014).",
      "Dever de informação dos profissionais de saúde no pré-natal e puerpério imediato sobre a importância do Teste do Pezinho e eventuais diferenças entre SUS e rede privada (Lei nº 14.154/2021 — ECA, art. 10, § 4º).",
      "Continuidade da assistência psicológica materna no puerpério quando indicada após avaliação do profissional de saúde (Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII).",
    );
    for (const cit of [
      CIT_LEI_14154,
      CIT_LEI_12303,
      CIT_OLHINHO,
      CIT_CORACAOZINHO,
      CIT_LEI_13002,
      CIT_LEI_14721,
    ]) {
      addCitationUnique(citacoes, cit);
    }
    passos.push(
      "Confira na maternidade ou na UBS de referência a realização e o registro dos 5 testes gratuitos na Caderneta da Criança.",
      "Confirme com a equipe de saúde o fluxo de coleta e retirada de resultados do Teste do Pezinho e demais exames neonatais.",
    );
    if (!maternidadeInformada) {
      alertas.push(
        "Observação: a indicação maternidade_vinculada_informada=False aplica-se às etapas de pré-natal e vinculação prévia, não alterando a avaliação da triagem neonatal.",
      );
    }
    baseResumo =
      "triagem neonatal gratuita assegurada no SUS com os 5 testes obrigatórios/protocolares: Pezinho ampliado (Lei nº 14.154/2021, escalonado e com dever de informação no § 4º), Orelhinha (Lei nº 12.303/2010), Olhinho (Diretrizes de Atenção à Saúde Ocular na Infância/MS), Coraçãozinho (Portaria SCTIE/MS nº 20/2014) e Linguinha (Lei nº 13.002/2014).";
  }

  let resumo;
  if (houveRecusa) {
    status = "atencao_ou_irregularidade";
    let prefixoRecusa;
    let alvoGarantia;
    if (etapa === "pre_natal") {
      alertas.push(
        "RECUSA IRREGULAR NO PRÉ-NATAL: a negativa de acompanhante maior de idade em consultas, exames ou procedimentos (Lei nº 14.737/2023) ou de vinculação prévia à maternidade de referência (Lei nº 11.634/2007) viola direitos garantidos.",
      );
      prefixoRecusa = "Atenção — possível irregularidade por recusa no pré-natal: ";
      alvoGarantia = "do direito a acompanhante ou da vinculação prévia à maternidade";
    } else if (etapa === "vinculacao_maternidade") {
      alertas.push(
        "RECUSA IRREGULAR NA VINCULAÇÃO À MATERNIDADE: a negativa de vinculação prévia ou de vaga em maternidade apta ao risco gestacional (Lei nº 11.634/2007) ou do direito a acompanhante previsto para o parto e pós-parto (Lei nº 11.108/2005) viola direitos garantidos.",
      );
      prefixoRecusa = "Atenção — possível irregularidade por recusa de vaga ou acompanhante: ";
      alvoGarantia = "da vaga em maternidade vinculada ou do direito a acompanhante";
    } else if (etapa === "parto_pos_parto") {
      addCitationUnique(citacoes, CIT_LEI_11634);
      alertas.push(
        "RECUSA IRREGULAR NO PARTO OU PÓS-PARTO: a negativa de vaga/transferência segura em maternidade apta (Lei nº 11.634/2007), de acompanhante de livre escolha no parto e pós-parto imediato (Lei nº 11.108/2005) ou de acompanhante em procedimentos correlatos fora das exceções legais justificadas (Lei nº 14.737/2023) viola direitos garantidos.",
      );
      prefixoRecusa = "Atenção — possível irregularidade por recusa de vaga ou acompanhante: ";
      alvoGarantia = "da vaga/transferência segura ou do direito a acompanhante";
    } else {
      alertas.push(
        "RECUSA IRREGULAR NA TRIAGEM NEONATAL: a negativa de realização gratuita dos testes de triagem neonatal obrigatórios e protocolares no SUS (Leis nº 14.154/2021, nº 12.303/2010 e nº 13.002/2014; Portaria SCTIE/MS nº 20/2014) viola direitos assegurados ao recém-nascido.",
      );
      prefixoRecusa = "Atenção — possível irregularidade por recusa na triagem neonatal: ";
      alvoGarantia = "da realização gratuita dos testes de triagem neonatal";
    }

    passos.push(
      "Solicite a recusa ou justificativa formal por escrito, com identificação do setor, data e hora (sem expor dados pessoais em canais públicos).",
    );
    if (!ouvsusIncluido) {
      passos.push(
        `Registre reclamação no Disque Saúde / OuvSUS ${ouvidoriaTel} e na Ouvidoria da unidade ou Secretaria de Saúde.`,
      );
      ouvsusIncluido = true;
    }
    passos.push(
      `Acione a Defensoria Pública (DPE/DPU) ou o Ministério Público para garantia imediata ${alvoGarantia}.`,
      "Se houver plano de saúde privado envolvido, registre também NIP na ANS pelo telefone 0800 701 9656.",
    );
    resumo = `${prefixoRecusa}${baseResumo}`;
  } else if (status === "atencao_ou_irregularidade") {
    resumo = `Atenção: ${baseResumo}`;
  } else {
    resumo = baseResumo[0].toUpperCase() + baseResumo.slice(1);
  }

  if (ouvsusIncluido) {
    addCitationUnique(citacoes, buildCitOuvSusGestanteRaps(ouvidoriaTel));
  }

  return {
    modo: "gestante_parto_neonatal",
    status,
    porta_entrada_recomendada: null,
    exige_encaminhamento_previo: null,
    prazo_comunicacao_mp_horas: null,
    prazo_mp_excedido: null,
    direitos_garantidos: direitos,
    testes_neonatais_gratuitos: testes,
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

const CIT_REQ_RN_623 = {
  norma: "RN ANS nº 623/2024",
  dispositivo: "Regras de atendimento e resposta conclusiva por escrito",
  url_oficial: "https://www.gov.br/ans/pt-br/assuntos/consumidor",
  resumo:
    "Determina que a operadora forneça resposta conclusiva e fundamentada por escrito em caso de negativa de cobertura, informando protocolo e motivo regulatório.",
};

const CIT_REQ_NIP_ANS = {
  norma: "RN ANS nº 483/2022 e Disque ANS",
  dispositivo: "Notificação de Intermediação Preliminar (NIP)",
  url_oficial:
    "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1",
  resumo:
    "Mecanismo oficial de mediação administrativa entre beneficiário e operadora junto à ANS (Disque ANS 0800 701 9656 ou portal eletrônico).",
};

const CIT_REQ_LEI_13787 = {
  norma: "Lei nº 13.787/2018",
  dispositivo: "Art. 6º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13787.htm",
  resumo:
    "Fixa prazo mínimo obrigatório de 20 anos, a partir do último registro, para guarda de prontuários de paciente em meio físico ou eletrônico.",
};

const CIT_REQ_LGPD_19 = {
  norma: "LGPD — Lei nº 13.709/2018",
  dispositivo: "Art. 19, incisos I e II",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
  resumo:
    "Garante acesso do titular aos seus dados pessoais de forma imediata (declaração simplificada) ou em até 15 dias (declaração completa).",
};

const CIT_REQ_LEI_8080 = {
  norma: "Lei nº 8.080/1990",
  dispositivo: "Arts. 6º, I, 'd', e 19-M",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/leis/l8080.htm",
  resumo:
    "Prevê assistência terapêutica integral, inclusive farmacêutica, no âmbito do SUS, conforme protocolos clínicos e relações oficiais de medicamentos.",
};

const CIT_REQ_CFM_1821 = {
  norma: "Resolução CFM nº 1.821/2007",
  dispositivo: "Arts. 7º e 8º",
  url_oficial: "https://sistemas.cfm.org.br/normas/visualizar/resolucoes/BR/2007/1821",
  resumo:
    "Fixa o prazo mínimo de 20 anos para prontuários em papel não digitalizados (art. 8º) e prevê guarda permanente para os arquivados em meio óptico, microfilmado ou digitalizado (art. 7º), harmonizado pela Lei nº 13.787/2018, art. 6º.",
};

const CIT_REQ_CEM_2217 = {
  norma: "Código de Ética Médica — Resolução CFM nº 2.217/2018",
  dispositivo: "Arts. 88 e 89",
  url_oficial: "https://sistemas.cfm.org.br/normas/arquivos/resolucoes/BR/2018/2217_2018.pdf",
  resumo:
    "Veda negar ao paciente acesso a seu prontuário ou deixar de lhe fornecer cópia (art. 88) e protege o sigilo fora das hipóteses legais ou éticas de liberação (art. 89).",
};

const CIT_REQ_RECOMENDACAO_CFM_3_2014 = {
  norma: "Recomendação CFM nº 3/2014",
  dispositivo: "Acesso ao prontuário de paciente falecido (28/03/2014)",
  url_oficial: "https://sistemas.cfm.org.br/normas/visualizar/recomendacoes/BR/2014/3",
  resumo:
    "Orienta a disponibilização do prontuário de paciente falecido ao cônjuge/companheiro sobrevivente e sucessores legítimos em linha reta ou colateral até o 4º grau na ordem de vocação hereditária, salvo objeção expressa anterior do paciente.",
};

const CIT_REQ_TFD_PRC = {
  norma: "PRC SAES/MS nº 1/2022 (origem: Portaria SAS/MS nº 55/1999)",
  dispositivo:
    "Capítulo II, arts. 135 (§§ 1º, 2º, 4º e 5º), 138 e 142 (distância >= 50 km e vedação em região metropolitana); Portaria SAS/MS nº 55/1999, art. 7º (acompanhante)",
  url_oficial:
    "https://www.in.gov.br/en/web/dou/-/portaria-de-consolidacao-n-1-de-22-de-fevereiro-de-2022-389846459",
  resumo:
    "Consolida o Tratamento Fora de Domicílio (TFD) no SUS para distâncias >= 50 km fora de região metropolitana, quando esgotados os meios de tratamento no município de origem.",
};

const CIT_REQ_LEI_15390_2026 = {
  norma: "Lei nº 15.390/2026 (altera Lei nº 8.080/1990)",
  dispositivo:
    "Capítulo IX, arts. 19-X (§ 5º: >= 50 km e vedação na mesma região metropolitana) e 19-Y; vigência em 16/04/2027",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2026/lei/l15390.htm",
  resumo:
    "Incorpora o TFD à Lei nº 8.080/1990 com vigência em 16/04/2027, mantendo o mínimo de >= 50 km e a vedação dentro da mesma região metropolitana.",
};

const CIT_REQ_CIT_13_2017 = {
  norma: "Resolução CIT nº 13/2017 (consolidada na Resolução de Consolidação CIT nº 1/2021)",
  dispositivo: "Diretrizes do Transporte Sanitário Eletivo no âmbito do SUS",
  url_oficial:
    "https://www.gov.br/saude/pt-br/acesso-a-informacao/gestao-do-sus/articulacao-interfederativa/cit/resolucoes/2021/resolucao-consolidacao-cit-01-2021.pdf",
  resumo:
    "Orienta a oferta pactuada de transporte sanitário eletivo municipal/regional para deslocamentos em região metropolitana ou inferiores a 50 km.",
};

function buildCitReqOuvSus(ouvidoriaTel) {
  return {
    norma: "Lei nº 13.460/2017",
    dispositivo: `Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel})`,
    url_oficial:
      "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus",
    resumo: "Canal oficial para reclamações, denúncias e solicitações formais ao SUS.",
  };
}

const CIT_REQ_LEI_9656_30_31 = {
  norma: "Lei nº 9.656/1998",
  dispositivo: "Arts. 30 e 31",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/leis/l9656.htm",
  resumo:
    "Assegura ao ex-empregado demitido sem justa causa ou aposentado que contribuiu para o plano coletivo o direito de manutenção nas mesmas condições, assumindo pagamento integral.",
};

const CIT_REQ_RN_488 = {
  norma: "RN ANS nº 488/2022",
  dispositivo: "Direito de manutenção para demitidos e aposentados",
  url_oficial: "https://www.gov.br/ans/pt-br/assuntos/consumidor",
  resumo:
    "Regulamenta prazos de opção (30 dias após comunicação inequívoca), condições de contribuição e manutenção dos dependentes.",
};

const REQ_TIPOS = new Set([
  "negativa_escrita_rn623",
  "nip_ans",
  "copia_prontuario_lgpd",
  "falta_medicamento_sus",
  "solicitacao_tfd",
  "manutencao_plano_arts_30_31",
]);

function buildRequerimentoSpec(tipoModelo, ouvidoriaTel) {
  if (tipoModelo === "negativa_escrita_rn623") {
    return {
      titulo: "Solicitação de Negativa de Cobertura por Escrito (RN ANS nº 623/2024)",
      destinatario_sugerido: "SAC / Ouvidoria de [OPERADORA OU UNIDADE DE SAÚDE]",
      base_legal: "RN ANS nº 623/2024 e Lei nº 9.656/1998",
      texto_modelo: [
        "À [OPERADORA OU UNIDADE DE SAÚDE]",
        "Setor de Atendimento / Ouvidoria",
        "",
        "Assunto: Solicitação de resposta conclusiva e negativa por escrito — Protocolo nº [Nº PROTOCOLO]",
        "",
        "Eu, [SEU NOME COMPLETO], inscrito(a) no CPF sob o nº [SEU CPF], beneficiário(a) residente em [MUNICÍPIO/UF], venho solicitar formalmente a entrega por escrito da justificativa detalhada para a recusa, limitação ou demora na autorização de [PROCEDIMENTO/MEDICAMENTO], requerida em [DATA] (protocolo nº [Nº PROTOCOLO]).",
        "",
        "Nos termos da Resolução Normativa ANS nº 623/2024, solicito que a resposta seja encaminhada por escrito, em linguagem clara e acessível, contendo:",
        "1. O motivo específico da negativa, indicando a cláusula contratual ou o dispositivo normativo/regulatório aplicável;",
        "2. O número de protocolo do atendimento e a data da decisão;",
        "3. A informação sobre eventual prazo de reanálise pela Ouvidoria.",
        "",
        "Aguardo o envio da resposta escrita nos prazos previstos pela ANS.",
        "",
        "[MUNICÍPIO/UF], [DATA].",
        "",
        "________________________________________",
        "[SEU NOME COMPLETO]",
        "CPF: [SEU CPF]",
      ].join("\n"),
      checklist_anexos: [
        "Cópia do pedido ou prescrição emitida por profissional habilitado",
        "Número do protocolo de atendimento anterior da operadora",
        "Comprovante de envio da solicitação (e-mail, print ou protocolo)",
      ],
      orientacao_envio:
        "Preencha os campos entre colchetes somente fora deste aplicativo (em seu computador ou impresso). Envie pelo canal oficial da operadora/Ouvidoria, guarde o número de protocolo e, se não houver resposta adequada, registre NIP no Disque ANS 0800 701 9656.",
      placeholders_utilizados: [
        "[OPERADORA OU UNIDADE DE SAÚDE]",
        "[Nº PROTOCOLO]",
        "[SEU NOME COMPLETO]",
        "[SEU CPF]",
        "[MUNICÍPIO/UF]",
        "[PROCEDIMENTO/MEDICAMENTO]",
        "[DATA]",
      ],
      resumo:
        "Modelo local gerado para solicitação de negativa por escrito (RN ANS nº 623/2024), com placeholders neutros e sem coleta de dados pessoais.",
      citacoes: [CIT_REQ_RN_623],
    };
  }
  if (tipoModelo === "nip_ans") {
    return {
      titulo: "Roteiro de Notificação de Intermediação Preliminar — NIP (ANS)",
      destinatario_sugerido: "Agência Nacional de Saúde Suplementar (ANS) — Disque 0800 701 9656",
      base_legal: "RN ANS nº 483/2022, RN ANS nº 566/2022 e RN ANS nº 623/2024",
      texto_modelo: [
        "À AGÊNCIA NACIONAL DE SAÚDE SUPLEMENTAR (ANS)",
        "Notificação de Intermediação Preliminar (NIP)",
        "",
        "Beneficiário(a): [SEU NOME COMPLETO] — CPF: [SEU CPF]",
        "Município/UF: [MUNICÍPIO/UF]",
        "Operadora reclamada: [OPERADORA OU UNIDADE DE SAÚDE]",
        "Protocolo anterior na operadora: [Nº PROTOCOLO]",
        "Data da solicitação inicial: [DATA]",
        "",
        "DESCRIÇÃO OBJETIVA DA DEMANDA:",
        "Solicito intermediação preliminar junto à [OPERADORA OU UNIDADE DE SAÚDE] em razão de atraso ou negativa de cobertura referente a [PROCEDIMENTO/MEDICAMENTO], cuja autorização foi pedida em [DATA] (protocolo nº [Nº PROTOCOLO]).",
        "",
        "DESFECHO SOLICITADO:",
        "1. Autorização e agendamento regular do atendimento nos prazos máximos da RN ANS nº 566/2022; ou",
        "2. Apresentação de justificativa regulatória fundamentada por escrito (RN ANS nº 623/2024), quando aplicável.",
        "",
        "[MUNICÍPIO/UF], [DATA].",
        "",
        "________________________________________",
        "[SEU NOME COMPLETO]",
        "CPF: [SEU CPF]",
      ].join("\n"),
      checklist_anexos: [
        "Número do protocolo prévio registrado na operadora",
        "Negativa por escrito ou comprovante de tentativa de agendamento",
        "Pedido ou relatório emitido por profissional habilitado",
        "Comprovante de pagamento/adimplência da última mensalidade, se aplicável",
      ],
      orientacao_envio:
        "Preencha os campos entre colchetes apenas no canal oficial da ANS (portal gov.br/ans ou Disque ANS 0800 701 9656). Não envie dados pessoais ou documentos por ferramentas de terceiros.",
      placeholders_utilizados: [
        "[SEU NOME COMPLETO]",
        "[SEU CPF]",
        "[MUNICÍPIO/UF]",
        "[OPERADORA OU UNIDADE DE SAÚDE]",
        "[Nº PROTOCOLO]",
        "[DATA]",
        "[PROCEDIMENTO/MEDICAMENTO]",
      ],
      resumo:
        "Roteiro local gerado para abertura de NIP na ANS (Disque 0800 701 9656), com placeholders neutros e sem coleta de dados pessoais.",
      citacoes: [CIT_REQ_NIP_ANS, CIT_REQ_RN_623],
    };
  }
  if (tipoModelo === "copia_prontuario_lgpd") {
    return {
      titulo: "Requerimento de Cópia de Prontuário Médico (Lei nº 13.787/2018 e LGPD)",
      destinatario_sugerido:
        "SAME / Setor de Prontuários ou Encarregado de Dados (DPO) de [OPERADORA OU UNIDADE DE SAÚDE]",
      base_legal:
        "Lei nº 13.787/2018 (art. 6º), LGPD — Lei nº 13.709/2018 (art. 19, I e II), Resolução CFM nº 1.821/2007 (arts. 7º e 8º), Código de Ética Médica — Resolução CFM nº 2.217/2018 (arts. 88 e 89) e Recomendação CFM nº 3/2014",
      texto_modelo: [
        "A(o) [OPERADORA OU UNIDADE DE SAÚDE]",
        "SAME / Setor de Prontuários e Encarregado de Dados (LGPD)",
        "",
        "Assunto: Requisição de cópia integral do prontuário e registros de atendimento",
        "",
        "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], com fundamento na Lei nº 13.787/2018 (art. 6º — guarda mínima de 20 anos), na Resolução CFM nº 1.821/2007 (arts. 7º e 8º), no Código de Ética Médica — Resolução CFM nº 2.217/2018 (arts. 88 e 89) e na Lei Geral de Proteção de Dados — LGPD (Lei nº 13.709/2018, art. 19, incisos I e II), venho requerer cópia integral (preferencialmente em meio digital) de meu prontuário médico, laudos e exames referentes ao período solicitado em [DATA] (protocolo nº [Nº PROTOCOLO]).",
        "",
        "Solicito o fornecimento nos prazos legais (acesso simplificado imediato ou declaração/cópia completa em até 15 dias contados deste requerimento), com emissão de comprovante escrito de protocolo.",
        "",
        "[MUNICÍPIO/UF], [DATA].",
        "",
        "________________________________________",
        "[SEU NOME COMPLETO]",
        "CPF: [SEU CPF]",
      ].join("\n"),
      checklist_anexos: [
        "Documento oficial de identificação com foto (apresentar apenas presencialmente ou no canal seguro da unidade)",
        "Procuração ou documento de representação legal, se solicitado por terceiro autorizado",
        "Comprovação de óbito e vínculo sucessório, em caso de paciente falecido (Recomendação CFM nº 3/2014)",
      ],
      orientacao_envio:
        "Entregue diretamente ao setor de prontuários/SAME ou ao Encarregado de Dados (DPO) da instituição e guarde o protocolo datado. É vedada retenção por inadimplência.",
      placeholders_utilizados: [
        "[OPERADORA OU UNIDADE DE SAÚDE]",
        "[SEU NOME COMPLETO]",
        "[SEU CPF]",
        "[MUNICÍPIO/UF]",
        "[DATA]",
        "[Nº PROTOCOLO]",
      ],
      resumo:
        "Modelo local gerado para solicitação de cópia de prontuário (Lei nº 13.787/2018, art. 6º; LGPD, art. 19, I e II; CFM nº 1.821/2007; CEM nº 2.217/2018 e Recomendação CFM nº 3/2014), com placeholders neutros.",
      citacoes: [
        CIT_REQ_LEI_13787,
        CIT_REQ_CFM_1821,
        CIT_REQ_LGPD_19,
        CIT_REQ_CEM_2217,
        CIT_REQ_RECOMENDACAO_CFM_3_2014,
      ],
    };
  }
  if (tipoModelo === "falta_medicamento_sus") {
    return {
      titulo: `Solicitação / Reclamação por Falta de Medicamento no SUS (OuvSUS ${ouvidoriaTel})`,
      destinatario_sugerido: `Ouvidoria da Secretaria de Saúde de [MUNICÍPIO/UF] / [OPERADORA OU UNIDADE DE SAÚDE] e OuvSUS ${ouvidoriaTel}`,
      base_legal: `Lei nº 8.080/1990 (arts. 6º e 19-M) e Lei nº 13.460/2017 (OuvSUS ${ouvidoriaTel})`,
      texto_modelo: [
        "À SECRETARIA DE SAÚDE DE [MUNICÍPIO/UF] / OUVIDORIA DO SUS",
        "Unidade de referência: [OPERADORA OU UNIDADE DE SAÚDE]",
        "",
        "Assunto: Registro de falta e solicitação de fornecimento de medicamento no SUS — Protocolo nº [Nº PROTOCOLO]",
        "",
        "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], usuário(a) do SUS residente em [MUNICÍPIO/UF], venho registrar a falta/indisponibilidade de [PROCEDIMENTO/MEDICAMENTO] na unidade [OPERADORA OU UNIDADE DE SAÚDE], verificada em [DATA].",
        "",
        "Diante da necessidade de continuidade da assistência terapêutica integral (Lei nº 8.080/1990), solicito:",
        "1. Previsão formal por escrito da data de reposição ou local alternativo para retirada na rede pública;",
        "2. Fornecimento de declaração escrita da indisponibilidade ou negativa, contendo data, identificação da unidade e protocolo nº [Nº PROTOCOLO].",
        "",
        "[MUNICÍPIO/UF], [DATA].",
        "",
        "________________________________________",
        "[SEU NOME COMPLETO]",
        "CPF: [SEU CPF]",
      ].join("\n"),
      checklist_anexos: [
        "Prescrição médica/odontológica válida contendo o princípio ativo (DCB)",
        "Documento oficial com foto e Cartão SUS (apresentar apenas presencialmente ou em canal oficial seguro)",
        "Comprovante de protocolo anterior ou declaração de falta da farmácia pública",
        "LME e documentos do PCDT, se medicamento do CEAF / Alto Custo",
      ],
      orientacao_envio: `Preencha fora deste aplicativo e protocole na Ouvidoria municipal/estadual de saúde, pelo Disque Saúde / OuvSUS ${ouvidoriaTel} ou na Defensoria Pública em caso de desabastecimento persistente.`,
      placeholders_utilizados: [
        "[MUNICÍPIO/UF]",
        "[OPERADORA OU UNIDADE DE SAÚDE]",
        "[Nº PROTOCOLO]",
        "[SEU NOME COMPLETO]",
        "[SEU CPF]",
        "[PROCEDIMENTO/MEDICAMENTO]",
        "[DATA]",
      ],
      resumo: `Modelo local gerado para solicitação/reclamação por falta de medicamento no SUS (OuvSUS ${ouvidoriaTel}), com placeholders neutros e sem coleta de dados pessoais.`,
      citacoes: [CIT_REQ_LEI_8080, buildCitReqOuvSus(ouvidoriaTel)],
    };
  }
  if (tipoModelo === "solicitacao_tfd") {
    return {
      titulo: "Solicitação Administrativa de TFD — Tratamento Fora de Domicílio (SUS)",
      destinatario_sugerido: "Setor de TFD / Secretaria Municipal de Saúde de [MUNICÍPIO/UF]",
      base_legal:
        "PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º (origem: Portaria SAS/MS nº 55/1999, incl. art. 7º); Lei nº 15.390/2026 (vigência 16/04/2027) e Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021",
      texto_modelo: [
        "À SECRETARIA DE SAÚDE DE [MUNICÍPIO/UF]",
        "Setor de Tratamento Fora de Domicílio (TFD)",
        "",
        "Assunto: Requerimento de Tratamento Fora de Domicílio (TFD) — Protocolo nº [Nº PROTOCOLO]",
        "",
        "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], venho requerer avaliação e concessão dos benefícios previstos no programa de Tratamento Fora de Domicílio (PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º — origem: Portaria SAS/MS nº 55/1999) para realização de [PROCEDIMENTO/MEDICAMENTO] na unidade [OPERADORA OU UNIDADE DE SAÚDE], agendada para [DATA].",
        "",
        "Informo que os meios de atendimento necessários não estão disponíveis no município de origem, que a distância até o município de destino é igual ou superior a 50 km (>= 50 km) e que o deslocamento ocorre fora de região metropolitana. Solicito registro formal deste pedido com número de protocolo e resposta escrita quanto à concessão de transporte, ajuda de custo (alimentação e, se cabível, pernoite — vedada diária durante internação) e eventual acompanhante mediante indicação médica anexada (Portaria SAS/MS nº 55/1999, art. 7º).",
        "",
        "[MUNICÍPIO/UF], [DATA].",
        "",
        "________________________________________",
        "[SEU NOME COMPLETO]",
        "CPF: [SEU CPF]",
      ].join("\n"),
      checklist_anexos: [
        "Laudo / formulário TFD preenchido e assinado pelo médico da rede SUS",
        "Comprovante de agendamento ou referência formal na unidade SUS de destino",
        "Justificativa médica para acompanhante (quando aplicável — Portaria SAS/MS nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)",
        "Documento oficial com foto e comprovante de residência (somente na SMS/SES)",
      ],
      orientacao_envio:
        "Preencha os campos entre colchetes apenas no formulário impresso ou arquivo local e entregue presencialmente no setor de TFD da Secretaria Municipal/Estadual de Saúde. Para distâncias menores que 50 km ou região metropolitana, consulte o transporte sanitário eletivo (Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021).",
      placeholders_utilizados: [
        "[MUNICÍPIO/UF]",
        "[Nº PROTOCOLO]",
        "[SEU NOME COMPLETO]",
        "[SEU CPF]",
        "[PROCEDIMENTO/MEDICAMENTO]",
        "[OPERADORA OU UNIDADE DE SAÚDE]",
        "[DATA]",
      ],
      resumo:
        "Modelo local gerado para requerimento de TFD no SUS (PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º — origem: Portaria SAS/MS nº 55/1999; >= 50 km), com placeholders neutros e sem coleta de dados pessoais.",
      citacoes: [CIT_REQ_TFD_PRC, CIT_REQ_LEI_15390_2026, CIT_REQ_CIT_13_2017],
    };
  }
  return {
    titulo: "Solicitação de Manutenção no Plano de Saúde (Arts. 30 e 31 da Lei nº 9.656/1998)",
    destinatario_sugerido: "Setor de RH / [OPERADORA OU UNIDADE DE SAÚDE]",
    base_legal: "Lei nº 9.656/1998 (arts. 30 e 31) e RN ANS nº 488/2022",
    texto_modelo: [
      "A(o) [OPERADORA OU UNIDADE DE SAÚDE] / SETOR DE RECURSOS HUMANOS",
      "",
      "Assunto: Opção pela manutenção no plano coletivo (Arts. 30 e 31 da Lei nº 9.656/1998) — Protocolo nº [Nº PROTOCOLO]",
      "",
      "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], comunico formalmente minha opção pela manutenção na condição de beneficiário(a) do plano coletivo de saúde vinculado a [OPERADORA OU UNIDADE DE SAÚDE], nos termos dos arts. 30 e/ou 31 da Lei nº 9.656/1998 e da Resolução Normativa ANS nº 488/2022, dentro do prazo legal contado da comunicação de [DATA].",
      "",
      "Declaro ciência quanto à assunção do pagamento integral da mensalidade correspondente à cobertura assistencial anterior, solicitando:",
      "1. Confirmação por escrito do deferimento e do período de permanência;",
      "2. Demonstrativo claro dos valores e boletos de cobrança;",
      "3. Número de protocolo formal deste requerimento.",
      "",
      "[MUNICÍPIO/UF], [DATA].",
      "",
      "________________________________________",
      "[SEU NOME COMPLETO]",
      "CPF: [SEU CPF]",
    ].join("\n"),
    checklist_anexos: [
      "Cópia da comunicação de desligamento/aposentadoria com opção pelo plano",
      "Comprovantes de contribuição mensal ao plano (holerites ou extratos)",
      "Protocolo de entrega/recebimento pelo RH e pela operadora",
    ],
    orientacao_envio:
      "Preencha fora deste aplicativo e entregue dentro do prazo de 30 dias após a comunicação inequívoca do empregador. Guarde comprovante datado de envio e, se houver recusa, acione o Disque ANS 0800 701 9656.",
    placeholders_utilizados: [
      "[OPERADORA OU UNIDADE DE SAÚDE]",
      "[Nº PROTOCOLO]",
      "[SEU NOME COMPLETO]",
      "[SEU CPF]",
      "[MUNICÍPIO/UF]",
      "[DATA]",
    ],
    resumo:
      "Modelo local gerado para manutenção de ex-empregado/aposentado no plano coletivo (arts. 30-31 / RN ANS nº 488/2022), com placeholders neutros.",
    citacoes: [CIT_REQ_LEI_9656_30_31, CIT_REQ_RN_488],
  };
}

const REQ_ALLOWED_KEYS = new Set(["tipo_modelo", "incluir_checklist_anexos"]);

function validateRequerimentoBundleAndParams(paramsBundle, competencia, refDateIso) {
  if (!isPlainObjectProntuario(paramsBundle)) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido em gerarRequerimentoAdministrativo.",
    );
  }
  if (
    !Object.hasOwn(paramsBundle, "parametros") ||
    !isPlainObjectProntuario(paramsBundle.parametros)
  ) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido: 'parametros' ausente ou inválido.",
    );
  }
  const paramMap = paramsBundle.parametros;
  if (Object.keys(paramMap).length === 0) {
    throw new TypeError(
      "Pacote de parâmetros normativos vazio em gerarRequerimentoAdministrativo.",
    );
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
      "Parâmetros inválidos em gerarRequerimentoAdministrativo: objeto 'params' ausente.",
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
    ouvidoriaTel: fsRaw.ouvidoria_sus_telefone.trim(),
    canaisEmergencia,
    avisoLegal: paramsBundle.aviso_legal,
  };
}

export function gerarRequerimentoAdministrativo(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  if (!isPlainObjectProntuario(rawInput)) {
    throw new TypeError("Entrada inválida para gerarRequerimentoAdministrativo.");
  }
  assertZeroPii(rawInput);
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(
        `Campo Symbol não permitido em gerarRequerimentoAdministrativo: ${String(key)}.`,
      );
    }
    if (!REQ_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em gerarRequerimentoAdministrativo: '${key}'.`);
    }
  }

  const { ouvidoriaTel, canaisEmergencia, avisoLegal } = validateRequerimentoBundleAndParams(
    paramsBundle,
    competencia,
    refDateIso,
  );

  if (typeof rawInput.tipo_modelo !== "string" || !REQ_TIPOS.has(rawInput.tipo_modelo)) {
    throw new Error(`'tipo_modelo' inválido: '${formatValueForErrorProntuario(rawInput.tipo_modelo)}'.`);
  }
  const tipoModelo = rawInput.tipo_modelo;
  const incluirChecklist = parseStrictBoolProntuario(
    rawInput.incluir_checklist_anexos,
    "incluir_checklist_anexos",
    true,
  );
  const spec = buildRequerimentoSpec(tipoModelo, ouvidoriaTel);
  return {
    tipo_modelo: tipoModelo,
    titulo: spec.titulo,
    destinatario_sugerido: spec.destinatario_sugerido,
    base_legal: spec.base_legal,
    texto_modelo: spec.texto_modelo,
    checklist_anexos: incluirChecklist ? [...spec.checklist_anexos] : [],
    orientacao_envio: spec.orientacao_envio,
    placeholders_utilizados: [...spec.placeholders_utilizados],
    resumo: spec.resumo,
    citacoes: spec.citacoes.map((c) => ({ ...c })),
    canais_emergencia: canaisEmergencia.map((c) => ({ ...c })),
    aviso_legal: avisoLegal,
  };
}

// =============================================================================
// WBS 7.4: Filas de Regulação SUS (LAI/OuvSUS/PMAE) e Direitos de Doação
// Paridade exata com src/saude_br/paciente/filas_doacao.py
// =============================================================================

const WBS74_CONTROL_CHARS_RE = /[\x00-\x1f\x7f-\x9f\ufeff]/;
const WBS74_ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const WBS74_BR_DATE_RE = /^(\d{2})\/(\d{2})\/(\d{4})$/;
const WBS74_MIN_SAFE_YEAR = 1900;
const WBS74_MAX_SAFE_YEAR = 9998;
const WBS74_MS_PER_DAY = 86400000;
const WBS74_MAIORIDADE_CIVIL_ANOS = 18;
const WBS74_DOACAO_JANELA_12_MESES_DIAS = 365;

const WBS74_FILAS_PARAM_KEYS = new Set([
  "prazo_lai_dias",
  "prorrogacao_lai_dias",
  "prazo_ouvsus_dias",
  "prorrogacao_ouvsus_dias",
  "legal_basis",
]);
const WBS74_DOACAO_PARAM_KEYS = new Set([
  "intervalo_sangue_masculino_dias",
  "max_doacoes_ano_masculino",
  "intervalo_sangue_feminino_dias",
  "max_doacoes_ano_feminino",
  "idade_minima_sangue_anos",
  "idade_maxima_primeira_doacao_anos",
  "idade_maxima_sangue_anos",
  "idade_minima_redome_anos",
  "idade_maxima_cadastro_redome_anos",
  "idade_permanencia_redome_anos",
  "folga_clt_dias_por_12_meses",
  "folga_servidor_federal_dias",
  "legal_basis",
]);
const WBS74_CANAL_EMERG_KEYS = new Set(["servico", "numero", "descricao", "url_oficial"]);

function fmtDiasWbs74(n) {
  return n === 1 ? `${n} dia` : `${n} dias`;
}

function assertExactKeysWbs74(obj, allowedKeys, label) {
  for (const key of Reflect.ownKeys(obj)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Chave Symbol não permitida em '${label}'.`);
    }
    const desc = Object.getOwnPropertyDescriptor(obj, key);
    if (!desc || !desc.enumerable) {
      throw new TypeError(`Chave não enumerável não permitida em '${label}': '${key}'.`);
    }
    if (!allowedKeys.has(key)) {
      throw new Error(`Chave desconhecida em '${label}': '${key}'.`);
    }
  }
}

const WBS74_AVISO_ZERO_PII_FILAS =
  "Política Zero-PII: não informe nome, CPF, CNS, RG, telefone, e-mail, número de protocolo da fila ou qualquer dado clínico. Todo o cálculo de prazos é puramente administrativo.";
const WBS74_AVISO_NAO_MEDICO_FILAS =
  "Orientação estritamente administrativa sobre transparência e prazos legais de resposta (LAI, OuvSUS 136 e PMAE). Não constitui diagnóstico, triagem de sintomas ou priorização clínica de fila; em urgência ou emergência médica, procure atendimento imediato ou ligue 192.";
const WBS74_AVISO_ZERO_PII_DOACAO =
  "Política Zero-PII: nenhum dado pessoal identificável ou histórico clínico é coletado, processado ou armazenado. A data da última doação serve apenas para aritmética local de intervalo administrativo.";
const WBS74_AVISO_NAO_MEDICO_DOACAO =
  "ZERO triagem clínica: este módulo exibe apenas parâmetros administrativos objetivos (faixa etária, intervalos mínimos, limites anuais e direitos trabalhistas/REDOME). Ele NÃO avalia aptidão médica para doação; confirme sempre elegibilidade clínica e critérios vigentes na triagem presencial do hemocentro.";
const WBS74_NOTA_ADI_5543 =
  "STF ADI 5.543 (maio/2020): a triagem em hemocentros deve basear-se exclusivamente em condutas de risco individuais, sendo vedada qualquer discriminação por orientação sexual ou identidade de gênero.";
const WBS74_NOTA_TRANSICAO_2026 =
  "Portaria GM/MS nº 11.685, de 02/07/2026 (DOU 03/07/2026, Ed. 123-D), atualizou o Anexo IV-B da Portaria de Consolidação GM/MS nº 5/2017. Os parâmetros aqui exibidos são administrativos e devem ser confirmados junto ao hemocentro antes da doação.";

const WBS74_URL_LAI = "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2011/lei/l12527.htm";
const WBS74_URL_FALABR = "https://falabr.cgu.gov.br/";
const WBS74_URL_LEI_13460 =
  "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2017/lei/l13460.htm";
const WBS74_URL_OUVSUS =
  "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus";
const WBS74_URL_MS = "https://www.gov.br/saude/pt-br";
const WBS74_URL_MS_SANGUE = "https://www.gov.br/saude/pt-br/composicao/saes/sangue";
const WBS74_URL_LEI_13896 =
  "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm";
const WBS74_URL_LEI_12732 =
  "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm";
const WBS74_URL_CLT = "https://www.planalto.gov.br/ccivil_03/decreto-lei/del5452.htm";
const WBS74_URL_LEI_8112 = "https://www.planalto.gov.br/ccivil_03/leis/l8112cons.htm";
const WBS74_URL_LEI_13656 =
  "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13656.htm";
const WBS74_URL_STF = "https://portal.stf.jus.br/";

const WBS74_FILA_ALLOWED_KEYS = new Set([
  "competencia",
  "tipo_demanda",
  "data_solicitacao_fila",
  "data_protocolo_pedido_info",
  "canal_pedido",
  "houve_prorrogacao_justificada",
  "data_referencia",
]);
const WBS74_DEMANDAS = new Set([
  "consulta_especializada",
  "exame_diagnostico",
  "cirurgia_eletiva",
  "oncologia_suspeita_ou_confirmada",
]);
const WBS74_CANAIS = new Set(["nenhum", "lai_esic", "ouvsus_136"]);

const WBS74_DOACAO_ALLOWED_KEYS = new Set([
  "competencia",
  "categoria_intervalo",
  "idade_anos",
  "ja_doou_sangue_antes",
  "data_ultima_doacao_sangue",
  "doacoes_sangue_ultimos_12_meses",
  "vinculo_trabalhista",
  "ja_cadastrado_redome",
  "data_referencia",
]);
const WBS74_CATEGORIAS_DOACAO = new Set(["masculino", "feminino"]);
const WBS74_VINCULOS = new Set(["clt", "servidor_federal", "outro_regime"]);

function isPlainObjectWbs74(value) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function snapshotAndValidateInputWbs74(rawInput, allowedKeys, fnName) {
  if (!isPlainObjectWbs74(rawInput)) {
    throw new TypeError(`Entrada inválida para ${fnName}: esperado objeto simples.`);
  }
  // Snapshot de leitura única com protótipo nulo para evitar TOCTOU e bypass via __proto__.
  const snap = Object.create(null);
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Campo Symbol não permitido em ${fnName}: ${String(key)}.`);
    }
    const desc = Object.getOwnPropertyDescriptor(rawInput, key);
    if (!desc || !desc.enumerable) {
      throw new TypeError(`Campo não enumerável não permitido em ${fnName}: '${key}'.`);
    }
    const val = rawInput[key];
    snap[key] = val;
  }
  assertZeroPii(snap);
  for (const key of Reflect.ownKeys(snap)) {
    if (!allowedKeys.has(key)) {
      throw new Error(`Campo desconhecido em ${fnName}: '${key}'.`);
    }
    const val = snap[key];
    if (typeof val === "string" && WBS74_CONTROL_CHARS_RE.test(val)) {
      throw new Error(`Campo '${key}' contém caractere de controle não permitido.`);
    }
  }
  return snap;
}

function parseStrictCalendarDateWbs74(raw, fieldName) {
  if (typeof raw !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string de data (YYYY-MM-DD ou DD/MM/AAAA).`,
    );
  }
  if (WBS74_CONTROL_CHARS_RE.test(raw)) {
    throw new Error(`Campo '${fieldName}' contém caractere de controle não permitido.`);
  }
  const trimmed = raw.trim();
  const isoMatch = WBS74_ISO_DATE_RE.exec(trimmed);
  const brMatch = WBS74_BR_DATE_RE.exec(trimmed);
  let y;
  let m;
  let d;
  if (isoMatch) {
    y = Number(isoMatch[1]);
    m = Number(isoMatch[2]);
    d = Number(isoMatch[3]);
  } else if (brMatch) {
    d = Number(brMatch[1]);
    m = Number(brMatch[2]);
    y = Number(brMatch[3]);
  } else {
    throw new RangeError(`Data inválida em '${fieldName}': use YYYY-MM-DD ou DD/MM/AAAA.`);
  }
  if (y < WBS74_MIN_SAFE_YEAR || y > WBS74_MAX_SAFE_YEAR) {
    throw new RangeError(
      `Ano fora da faixa segura em '${fieldName}' (${WBS74_MIN_SAFE_YEAR}-${WBS74_MAX_SAFE_YEAR}).`,
    );
  }
  const utcMs = Date.UTC(y, m - 1, d);
  const dt = new Date(utcMs);
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() + 1 !== m || dt.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${fieldName}': '${trimmed}'.`);
  }
  const iso = `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  return { iso, epochDays: Math.floor(utcMs / WBS74_MS_PER_DAY) };
}

function parseStrictUnpaddedIsoDateWbs74(raw, fieldName) {
  if (typeof raw !== "string") {
    throw new TypeError(`'${fieldName}' deve ser string ISO estrita YYYY-MM-DD.`);
  }
  if (WBS74_CONTROL_CHARS_RE.test(raw)) {
    throw new Error(`Campo '${fieldName}' contém caractere de controle não permitido.`);
  }
  const isoMatch = WBS74_ISO_DATE_RE.exec(raw);
  if (!isoMatch) {
    throw new RangeError(`'${fieldName}' deve estar no formato ISO estrito YYYY-MM-DD sem espaços.`);
  }
  const y = Number(isoMatch[1]);
  const m = Number(isoMatch[2]);
  const d = Number(isoMatch[3]);
  if (y < WBS74_MIN_SAFE_YEAR || y > WBS74_MAX_SAFE_YEAR) {
    throw new RangeError(
      `Ano fora da faixa segura em '${fieldName}' (${WBS74_MIN_SAFE_YEAR}-${WBS74_MAX_SAFE_YEAR}).`,
    );
  }
  const utcMs = Date.UTC(y, m - 1, d);
  const dt = new Date(utcMs);
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() + 1 !== m || dt.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${fieldName}': '${raw}'.`);
  }
  return raw;
}

function addDaysFromEpochWbs74(epochDays, deltaDays) {
  const dt = new Date((epochDays + deltaDays) * WBS74_MS_PER_DAY);
  const y = String(dt.getUTCFullYear()).padStart(4, "0");
  const m = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const d = String(dt.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseStrictIntWbs74(obj, fieldName, minVal, maxVal, required, fallback) {
  if (!Object.hasOwn(obj, fieldName) || obj[fieldName] === undefined) {
    if (required) {
      throw new TypeError(`Campo obrigatório ausente: '${fieldName}'.`);
    }
    return fallback;
  }
  const value = obj[fieldName];
  if (typeof value !== "number") {
    throw new TypeError(`'${fieldName}' deve ser inteiro seguro.`);
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${fieldName}' não aceita -0.`);
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(`'${fieldName}' deve ser inteiro seguro.`);
  }
  if (value < minVal || value > maxVal) {
    throw new RangeError(`'${fieldName}' deve estar entre ${minVal} e ${maxVal}.`);
  }
  return value;
}

function parseStrictBoolWbs74(obj, fieldName, fallback) {
  if (!Object.hasOwn(obj, fieldName) || obj[fieldName] === undefined) {
    return fallback;
  }
  const value = obj[fieldName];
  if (typeof value !== "boolean") {
    throw new TypeError(`'${fieldName}' deve ser booleano.`);
  }
  return value;
}

function parseOptionalCompetenciaWbs74(snap) {
  if (!Object.hasOwn(snap, "competencia") || snap.competencia === undefined || snap.competencia === null) {
    return null;
  }
  if (typeof snap.competencia !== "string") {
    throw new TypeError("'competencia' deve ser string ou null.");
  }
  if (WBS74_CONTROL_CHARS_RE.test(snap.competencia)) {
    throw new Error("Campo 'competencia' contém caractere de controle não permitido.");
  }
  const trimmed = snap.competencia.trim();
  if (!trimmed.length) {
    throw new RangeError("competencia não pode ser string vazia.");
  }
  return trimmed;
}

function parseNonNegSafeIntParamWbs74(obj, fieldName, label, allowZero) {
  if (!Object.hasOwn(obj, fieldName)) {
    throw new RangeError(`'${label}.${fieldName}' ausente.`);
  }
  const val = obj[fieldName];
  if (
    typeof val !== "number" ||
    Object.is(val, -0) ||
    !Number.isFinite(val) ||
    !Number.isSafeInteger(val) ||
    (allowZero ? val < 0 : val <= 0)
  ) {
    throw new RangeError(
      `'${label}.${fieldName}' deve ser inteiro seguro ${allowZero ? ">= 0" : "> 0"}.`,
    );
  }
  return val;
}

function parseNonEmptyStrParamWbs74(obj, fieldName, label) {
  if (!Object.hasOwn(obj, fieldName) || typeof obj[fieldName] !== "string" || !obj[fieldName].trim()) {
    throw new TypeError(`'${label}.${fieldName}' deve ser string não vazia.`);
  }
  return obj[fieldName];
}

function validateAndResolveParamsWbs74(paramsBundle, competencia, refDateIso, fnName) {
  if (!isPlainObjectWbs74(paramsBundle)) {
    throw new TypeError(`Pacote de parâmetros normativos inválido em ${fnName}.`);
  }
  if (!Object.hasOwn(paramsBundle, "parametros") || !isPlainObjectWbs74(paramsBundle.parametros)) {
    throw new TypeError(`Pacote de parâmetros normativos inválido em ${fnName}: 'parametros' ausente.`);
  }
  const paramMap = paramsBundle.parametros;
  const versions = Object.keys(paramMap);
  if (versions.length === 0) {
    throw new TypeError(`Pacote de parâmetros normativos vazio em ${fnName}.`);
  }
  for (const ver of versions) {
    const entry = paramMap[ver];
    if (!isPlainObjectWbs74(entry) || !Object.hasOwn(entry, "meta") || !isPlainObjectWbs74(entry.meta)) {
      throw new TypeError(`Entrada de competência inválida em 'parametros.${ver}'.`);
    }
    parseStrictUnpaddedIsoDateWbs74(
      entry.meta.effective_from,
      `parametros.${ver}.meta.effective_from`,
    );
    if (
      Object.hasOwn(entry.meta, "effective_to") &&
      entry.meta.effective_to !== undefined &&
      entry.meta.effective_to !== null
    ) {
      parseStrictUnpaddedIsoDateWbs74(
        entry.meta.effective_to,
        `parametros.${ver}.meta.effective_to`,
      );
    }
  }
  if (
    Object.hasOwn(paramsBundle, "default_competencia") &&
    paramsBundle.default_competencia !== undefined &&
    paramsBundle.default_competencia !== null
  ) {
    if (
      typeof paramsBundle.default_competencia !== "string" ||
      !paramsBundle.default_competencia.trim() ||
      !Object.hasOwn(paramMap, paramsBundle.default_competencia)
    ) {
      throw new RangeError("Competência padrão inválida em 'paramsBundle.default_competencia'.");
    }
  }
  if (competencia !== null && !Object.hasOwn(paramMap, competencia)) {
    throw new RangeError(`Competência normativa inválida: '${competencia}'.`);
  }
  if (
    !Object.hasOwn(paramsBundle, "canais_emergencia") ||
    !Array.isArray(paramsBundle.canais_emergencia) ||
    paramsBundle.canais_emergencia.length === 0
  ) {
    throw new TypeError("'paramsBundle.canais_emergencia' deve ser array não vazio.");
  }
  const canaisSanitizados = [];
  for (let idx = 0; idx < paramsBundle.canais_emergencia.length; idx += 1) {
    const ch = paramsBundle.canais_emergencia[idx];
    if (!isPlainObjectWbs74(ch)) {
      throw new TypeError("Canal de emergência inválido em 'paramsBundle.canais_emergencia'.");
    }
    assertExactKeysWbs74(ch, WBS74_CANAL_EMERG_KEYS, `canais_emergencia[${idx}]`);
    const cleanCh = Object.create(null);
    for (const key of ["servico", "numero", "descricao", "url_oficial"]) {
      if (!Object.hasOwn(ch, key)) {
        throw new TypeError(`Campo '${key}' ausente ou inválido em 'canais_emergencia'.`);
      }
      const val = ch[key];
      if (typeof val !== "string" || !val.trim()) {
        throw new TypeError(`Campo '${key}' ausente ou inválido em 'canais_emergencia'.`);
      }
      cleanCh[key] = val;
    }
    assertZeroPii(cleanCh, `canais_emergencia[${idx}]`);
    canaisSanitizados.push({
      servico: cleanCh.servico,
      numero: cleanCh.numero,
      descricao: cleanCh.descricao,
      url_oficial: cleanCh.url_oficial,
    });
  }
  if (
    !Object.hasOwn(paramsBundle, "aviso_legal") ||
    typeof paramsBundle.aviso_legal !== "string" ||
    !paramsBundle.aviso_legal.trim()
  ) {
    throw new TypeError("'paramsBundle.aviso_legal' deve ser string não vazia.");
  }

  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  if (!isPlainObjectWbs74(params) || !isPlainObjectWbs74(params.meta)) {
    throw new TypeError(`Parâmetros resolvidos inválidos em ${fnName}.`);
  }
  const version = parseNonEmptyStrParamWbs74(params.meta, "version", "params.meta");
  if (!Object.hasOwn(params.meta, "provisional") || typeof params.meta.provisional !== "boolean") {
    throw new TypeError("'params.meta.provisional' deve ser booleano.");
  }
  return {
    params,
    version,
    provisional: params.meta.provisional,
    canaisEmergencia: canaisSanitizados,
    avisoLegal: paramsBundle.aviso_legal,
  };
}

export function avaliarFilaRegulacaoSus(rawInput = {}, paramsBundle = {}) {
  const snap = snapshotAndValidateInputWbs74(
    rawInput,
    WBS74_FILA_ALLOWED_KEYS,
    "avaliarFilaRegulacaoSus",
  );
  const competencia = parseOptionalCompetenciaWbs74(snap);
  if (typeof snap.tipo_demanda !== "string" || !WBS74_DEMANDAS.has(snap.tipo_demanda)) {
    throw new Error(`'tipo_demanda' inválido.`);
  }
  const tipoDemanda = snap.tipo_demanda;

  let canalPedido = "nenhum";
  if (Object.hasOwn(snap, "canal_pedido") && snap.canal_pedido !== undefined) {
    if (typeof snap.canal_pedido !== "string" || !WBS74_CANAIS.has(snap.canal_pedido)) {
      throw new Error(`'canal_pedido' inválido.`);
    }
    canalPedido = snap.canal_pedido;
  }
  const houveProrrogacao = parseStrictBoolWbs74(
    snap,
    "houve_prorrogacao_justificada",
    false,
  );
  if (!Object.hasOwn(snap, "data_referencia") || snap.data_referencia === undefined) {
    throw new TypeError("Campo obrigatório ausente: 'data_referencia'.");
  }
  const dRef = parseStrictCalendarDateWbs74(snap.data_referencia, "data_referencia");

  let dSol = null;
  if (
    Object.hasOwn(snap, "data_solicitacao_fila") &&
    snap.data_solicitacao_fila !== undefined &&
    snap.data_solicitacao_fila !== null
  ) {
    dSol = parseStrictCalendarDateWbs74(snap.data_solicitacao_fila, "data_solicitacao_fila");
  }

  let dProt = null;
  if (
    Object.hasOwn(snap, "data_protocolo_pedido_info") &&
    snap.data_protocolo_pedido_info !== undefined &&
    snap.data_protocolo_pedido_info !== null
  ) {
    dProt = parseStrictCalendarDateWbs74(
      snap.data_protocolo_pedido_info,
      "data_protocolo_pedido_info",
    );
  }

  if (canalPedido === "nenhum") {
    if (houveProrrogacao) {
      throw new Error(
        "houve_prorrogacao_justificada requer canal_pedido 'lai_esic' ou 'ouvsus_136'.",
      );
    }
    if (dProt !== null) {
      throw new Error(
        "data_protocolo_pedido_info requer canal_pedido 'lai_esic' ou 'ouvsus_136'.",
      );
    }
  } else if (dProt === null) {
    throw new Error(
      "data_protocolo_pedido_info é obrigatório quando canal_pedido é 'lai_esic' ou 'ouvsus_136'.",
    );
  }
  if (dSol !== null && dSol.epochDays > dRef.epochDays) {
    throw new RangeError("data_solicitacao_fila não pode ser posterior a data_referencia.");
  }
  if (dProt !== null && dProt.epochDays > dRef.epochDays) {
    throw new RangeError("data_protocolo_pedido_info não pode ser posterior a data_referencia.");
  }

  const { params, version, provisional, canaisEmergencia, avisoLegal } =
    validateAndResolveParamsWbs74(paramsBundle, competencia, dRef.iso, "avaliarFilaRegulacaoSus");

  if (!Object.hasOwn(params, "filas_regulacao") || !isPlainObjectWbs74(params.filas_regulacao)) {
    throw new TypeError("Seção 'params.filas_regulacao' ausente ou inválida.");
  }
  if (!Object.hasOwn(params, "falta_sus") || !isPlainObjectWbs74(params.falta_sus)) {
    throw new TypeError("Seção 'params.falta_sus' ausente ou inválida.");
  }
  const fr = params.filas_regulacao;
  const fs = params.falta_sus;
  assertExactKeysWbs74(fr, WBS74_FILAS_PARAM_KEYS, "params.filas_regulacao");
  const prazoLaiDias = parseNonNegSafeIntParamWbs74(fr, "prazo_lai_dias", "filas_regulacao", false);
  const prorrogacaoLaiDias = parseNonNegSafeIntParamWbs74(
    fr,
    "prorrogacao_lai_dias",
    "filas_regulacao",
    true,
  );
  const prazoOuvsusDias = parseNonNegSafeIntParamWbs74(
    fr,
    "prazo_ouvsus_dias",
    "filas_regulacao",
    false,
  );
  const prorrogacaoOuvsusDias = parseNonNegSafeIntParamWbs74(
    fr,
    "prorrogacao_ouvsus_dias",
    "filas_regulacao",
    true,
  );
  const legalBasis = parseNonEmptyStrParamWbs74(fr, "legal_basis", "filas_regulacao");
  const ouvidoriaTel = parseNonEmptyStrParamWbs74(fs, "ouvidoria_sus_telefone", "falta_sus");
  const prazoOncoDiag = parseNonNegSafeIntParamWbs74(
    fs,
    "oncologia_prazo_diagnostico_dias",
    "falta_sus",
    false,
  );
  const prazoOncoTrat = parseNonNegSafeIntParamWbs74(
    fs,
    "oncologia_prazo_inicio_tratamento_dias",
    "falta_sus",
    false,
  );

  const diasNaFila = dSol !== null ? dRef.epochDays - dSol.epochDays : null;

  const prazoLaiMaximo = prazoLaiDias + prorrogacaoLaiDias;
  let prazoLaiTotal = null;
  let dataLimiteLai = null;
  let diasAtrasoLai = null;
  let statusLai = "nao_aplicavel";
  if (canalPedido === "lai_esic" && dProt !== null) {
    prazoLaiTotal = prazoLaiDias + (houveProrrogacao ? prorrogacaoLaiDias : 0);
    dataLimiteLai = addDaysFromEpochWbs74(dProt.epochDays, prazoLaiTotal);
    const diasDecorridos = dRef.epochDays - dProt.epochDays;
    diasAtrasoLai = Math.max(0, diasDecorridos - prazoLaiTotal);
    statusLai = diasDecorridos > prazoLaiTotal ? "vencido" : "no_prazo";
  }

  const prazoOuvsusMaximo = prazoOuvsusDias + prorrogacaoOuvsusDias;
  let prazoOuvsusTotal = null;
  let dataLimiteOuvsus = null;
  let diasAtrasoOuvsus = null;
  let statusOuvsus = "nao_aplicavel";
  if (canalPedido === "ouvsus_136" && dProt !== null) {
    prazoOuvsusTotal = prazoOuvsusDias + (houveProrrogacao ? prorrogacaoOuvsusDias : 0);
    dataLimiteOuvsus = addDaysFromEpochWbs74(dProt.epochDays, prazoOuvsusTotal);
    const diasDecorridos = dRef.epochDays - dProt.epochDays;
    diasAtrasoOuvsus = Math.max(0, diasDecorridos - prazoOuvsusTotal);
    statusOuvsus = diasDecorridos > prazoOuvsusTotal ? "vencido" : "no_prazo";
  }

  const escalonamento = [
    {
      ordem: 1,
      canal: "UBS / Central de Regulação Municipal (SMS) ou Estadual (SES)",
      acao: "Solicite comprovante formal de inserção na fila com data, classificação de prioridade, posição estimada e tempo médio de espera (diretrizes de transparência do PMAE).",
      documentos_sugeridos: [
        "Documento de identificação (apresentar apenas presencialmente).",
        "Cartão Nacional de Saúde (apresentar apenas presencialmente).",
        "Encaminhamento ou guia de regulação (guardar via própria).",
      ],
      url_oficial: WBS74_URL_MS,
    },
    {
      ordem: 2,
      canal: "Pedido LAI (e-SIC / Fala.BR)",
      acao: `Registre pedido de acesso à informação solicitando posição atual na fila, critérios objetivos de priorização e tempo médio de espera do procedimento (prazo de ${fmtDiasWbs74(prazoLaiDias)}, prorrogável por +${fmtDiasWbs74(prorrogacaoLaiDias)} com justificativa expressa).`,
      documentos_sugeridos: ["Data da solicitação na regulação e município/estado responsável."],
      url_oficial: WBS74_URL_FALABR,
    },
    {
      ordem: 3,
      canal: `OuvSUS ${ouvidoriaTel}`,
      acao: `Caso não haja resposta satisfatória ou o prazo LAI seja descumprido, registre manifestação no Disque Saúde / OuvSUS ${ouvidoriaTel} (prazo de ${fmtDiasWbs74(prazoOuvsusDias)}, prorrogável por +${fmtDiasWbs74(prorrogacaoOuvsusDias)}).`,
      documentos_sugeridos: [
        "Comprovante e data do pedido anterior (guardar fora de canais públicos).",
      ],
      url_oficial: WBS74_URL_OUVSUS,
    },
    {
      ordem: 4,
      canal: "Ministério Público / Defensoria Pública",
      acao: "Persistindo demora excessiva, ausência de transparência ou prazo legal vencido, procure a Defensoria Pública (DPE/DPU) ou o Ministério Público para apuração administrativa ou medidas cabíveis.",
      documentos_sugeridos: ["Histórico datado de encaminhamentos e comprovantes de reclamação."],
      url_oficial: null,
    },
  ];

  let alertaOncologia = null;
  if (tipoDemanda === "oncologia_suspeita_ou_confirmada") {
    alertaOncologia = {
      prazo_diagnostico_dias: prazoOncoDiag,
      prazo_inicio_tratamento_dias: prazoOncoTrat,
      base_legal: "Lei nº 13.896/2019 e Lei nº 12.732/2012",
      filtro_cnes_recomendado: "cacon_unacon",
      mensagem: `Demanda oncológica possui prazos legais específicos no SUS: até ${prazoOncoDiag} dias corridos para exames diagnósticos em caso de suspeita (Lei nº 13.896/2019) e até ${prazoOncoTrat} dias corridos para início do primeiro tratamento após laudo confirmatório (Lei nº 12.732/2012). Busque unidades habilitadas como CACON/UNACON.`,
    };
  }

  const direitosTransparencia = [
    "Direito de conhecer a posição na fila, os critérios objetivos de classificação de risco e o tempo médio estimado de espera para consultas, exames e cirurgias eletivas (PMAE — Portaria GM/MS nº 3.492/2024 e Portaria SAES/MS nº 1.640/2024).",
    `Prazo legal de resposta via LAI (e-SIC / Fala.BR): ${fmtDiasWbs74(prazoLaiDias)}, prorrogável por mais ${fmtDiasWbs74(prorrogacaoLaiDias)} mediante justificativa expressa (Lei nº 12.527/2011, art. 11, §§ 1º e 2º).`,
    `Prazo legal de resposta conclusiva via OuvSUS ${ouvidoriaTel}: ${fmtDiasWbs74(prazoOuvsusDias)}, prorrogável por mais ${fmtDiasWbs74(prorrogacaoOuvsusDias)} mediante justificativa expressa (Lei nº 13.460/2017, art. 16).`,
    "A transparência de filas não deve expor publicamente dados pessoais identificáveis de outros usuários do SUS, sendo vedada a violação de sigilo médico ou LGPD.",
  ];

  const citacoes = [
    {
      norma: "Lei nº 12.527/2011 (LAI)",
      dispositivo: "Art. 11, §§ 1º e 2º",
      url_oficial: WBS74_URL_LAI,
      resumo: `Estabelece prazo de resposta de ${fmtDiasWbs74(prazoLaiDias)}, prorrogável por mais ${fmtDiasWbs74(prorrogacaoLaiDias)} mediante justificativa expressa.`,
    },
    {
      norma: "Lei nº 13.460/2017",
      dispositivo: `Art. 16 (OuvSUS ${ouvidoriaTel})`,
      url_oficial: WBS74_URL_LEI_13460,
      resumo: `Fixa prazo de ${fmtDiasWbs74(prazoOuvsusDias)} para resposta conclusiva da ouvidoria pública, prorrogável por até +${fmtDiasWbs74(prorrogacaoOuvsusDias)}.`,
    },
    {
      norma: "Portaria GM/MS nº 3.492/2024 e Portaria SAES/MS nº 1.640/2024 (PMAE)",
      dispositivo: "Diretrizes de transparência e regulação de filas",
      url_oficial: WBS74_URL_MS,
      resumo:
        "Institui e regulamenta o Programa Mais Acesso a Especialistas (PMAE), reforçando transparência e acompanhamento do tempo de espera na atenção especializada.",
    },
  ];
  if (alertaOncologia !== null) {
    citacoes.push(
      {
        norma: "Lei nº 13.896/2019",
        dispositivo: "Art. 2º, § 3º",
        url_oficial: WBS74_URL_LEI_13896,
        resumo: `Prazo máximo de ${alertaOncologia.prazo_diagnostico_dias} dias corridos no SUS para exames diagnósticos em suspeita de neoplasia maligna.`,
      },
      {
        norma: "Lei nº 12.732/2012",
        dispositivo: "Art. 2º",
        url_oficial: WBS74_URL_LEI_12732,
        resumo: `Prazo máximo de ${alertaOncologia.prazo_inicio_tratamento_dias} dias corridos no SUS para início do tratamento oncológico após laudo.`,
      },
    );
  }

  return {
    competencia: version,
    provisional,
    tipo_demanda: tipoDemanda,
    canal_pedido: canalPedido,
    data_referencia_iso: dRef.iso,
    dias_na_fila: diasNaFila,
    prazo_lai_dias: prazoLaiDias,
    prorrogacao_lai_dias: prorrogacaoLaiDias,
    prazo_lai_maximo_dias: prazoLaiMaximo,
    prazo_lai_total_dias: prazoLaiTotal,
    data_limite_lai: dataLimiteLai,
    dias_atraso_lai: diasAtrasoLai,
    status_lai: statusLai,
    prazo_ouvsus_dias: prazoOuvsusDias,
    prorrogacao_ouvsus_dias: prorrogacaoOuvsusDias,
    prazo_ouvsus_maximo_dias: prazoOuvsusMaximo,
    prazo_ouvsus_total_dias: prazoOuvsusTotal,
    data_limite_ouvsus: dataLimiteOuvsus,
    dias_atraso_ouvsus: diasAtrasoOuvsus,
    status_ouvsus: statusOuvsus,
    escalonamento_administrativo: escalonamento,
    alerta_oncologia_sus: alertaOncologia,
    direitos_transparencia: direitosTransparencia,
    base_legal: legalBasis,
    citacoes,
    aviso_nao_medico: WBS74_AVISO_NAO_MEDICO_FILAS,
    aviso_zero_pii: WBS74_AVISO_ZERO_PII_FILAS,
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}

export function avaliarDireitosDoacaoSangueMedula(rawInput = {}, paramsBundle = {}) {
  const snap = snapshotAndValidateInputWbs74(
    rawInput,
    WBS74_DOACAO_ALLOWED_KEYS,
    "avaliarDireitosDoacaoSangueMedula",
  );
  const competencia = parseOptionalCompetenciaWbs74(snap);
  if (
    typeof snap.categoria_intervalo !== "string" ||
    !WBS74_CATEGORIAS_DOACAO.has(snap.categoria_intervalo)
  ) {
    throw new Error("'categoria_intervalo' inválido.");
  }
  const categoria = snap.categoria_intervalo;
  const idade = parseStrictIntWbs74(snap, "idade_anos", 0, 120, true, 0);
  const jaDoouAntes = parseStrictBoolWbs74(snap, "ja_doou_sangue_antes", false);
  const doacoes12m = parseStrictIntWbs74(
    snap,
    "doacoes_sangue_ultimos_12_meses",
    0,
    20,
    false,
    0,
  );
  let vinculo = "clt";
  if (Object.hasOwn(snap, "vinculo_trabalhista") && snap.vinculo_trabalhista !== undefined) {
    if (
      typeof snap.vinculo_trabalhista !== "string" ||
      !WBS74_VINCULOS.has(snap.vinculo_trabalhista)
    ) {
      throw new Error("'vinculo_trabalhista' inválido.");
    }
    vinculo = snap.vinculo_trabalhista;
  }
  const jaCadastradoRedome = parseStrictBoolWbs74(snap, "ja_cadastrado_redome", false);
  if (!Object.hasOwn(snap, "data_referencia") || snap.data_referencia === undefined) {
    throw new TypeError("Campo obrigatório ausente: 'data_referencia'.");
  }
  const dRef = parseStrictCalendarDateWbs74(snap.data_referencia, "data_referencia");

  let dUlt = null;
  if (
    Object.hasOwn(snap, "data_ultima_doacao_sangue") &&
    snap.data_ultima_doacao_sangue !== undefined &&
    snap.data_ultima_doacao_sangue !== null
  ) {
    dUlt = parseStrictCalendarDateWbs74(
      snap.data_ultima_doacao_sangue,
      "data_ultima_doacao_sangue",
    );
  }

  if (!jaDoouAntes) {
    if (dUlt !== null) {
      throw new Error(
        "data_ultima_doacao_sangue não deve ser informada quando ja_doou_sangue_antes=False.",
      );
    }
    if (doacoes12m > 0) {
      throw new Error(
        "doacoes_sangue_ultimos_12_meses deve ser 0 quando ja_doou_sangue_antes=False.",
      );
    }
  }
  if (dUlt !== null && dUlt.epochDays > dRef.epochDays) {
    throw new RangeError(
      "data_ultima_doacao_sangue não pode ser posterior a data_referencia.",
    );
  }
  if (
    dUlt !== null &&
    dRef.epochDays - dUlt.epochDays < WBS74_DOACAO_JANELA_12_MESES_DIAS &&
    doacoes12m === 0
  ) {
    throw new RangeError(
      "doacoes_sangue_ultimos_12_meses deve ser >= 1 quando data_ultima_doacao_sangue estiver nos últimos 365 dias.",
    );
  }

  const { params, version, provisional, canaisEmergencia, avisoLegal } =
    validateAndResolveParamsWbs74(
      paramsBundle,
      competencia,
      dRef.iso,
      "avaliarDireitosDoacaoSangueMedula",
    );
  if (
    !Object.hasOwn(params, "doacao_sangue_medula") ||
    !isPlainObjectWbs74(params.doacao_sangue_medula)
  ) {
    throw new TypeError("Seção 'params.doacao_sangue_medula' ausente ou inválida.");
  }
  const ds = params.doacao_sangue_medula;
  const lbl = "doacao_sangue_medula";
  assertExactKeysWbs74(ds, WBS74_DOACAO_PARAM_KEYS, "params.doacao_sangue_medula");
  const intervaloMasc = parseNonNegSafeIntParamWbs74(ds, "intervalo_sangue_masculino_dias", lbl, false);
  const maxMasc = parseNonNegSafeIntParamWbs74(ds, "max_doacoes_ano_masculino", lbl, false);
  const intervaloFem = parseNonNegSafeIntParamWbs74(ds, "intervalo_sangue_feminino_dias", lbl, false);
  const maxFem = parseNonNegSafeIntParamWbs74(ds, "max_doacoes_ano_feminino", lbl, false);
  const idadeMinSangue = parseNonNegSafeIntParamWbs74(ds, "idade_minima_sangue_anos", lbl, true);
  const idadeMaxPrimDoacao = parseNonNegSafeIntParamWbs74(
    ds,
    "idade_maxima_primeira_doacao_anos",
    lbl,
    false,
  );
  const idadeMaxSangue = parseNonNegSafeIntParamWbs74(ds, "idade_maxima_sangue_anos", lbl, false);
  const idadeMinRedome = parseNonNegSafeIntParamWbs74(ds, "idade_minima_redome_anos", lbl, true);
  const idadeMaxCadRedome = parseNonNegSafeIntParamWbs74(
    ds,
    "idade_maxima_cadastro_redome_anos",
    lbl,
    false,
  );
  const idadePermRedome = parseNonNegSafeIntParamWbs74(
    ds,
    "idade_permanencia_redome_anos",
    lbl,
    false,
  );
  const folgaClt = parseNonNegSafeIntParamWbs74(ds, "folga_clt_dias_por_12_meses", lbl, false);
  const folgaServ = parseNonNegSafeIntParamWbs74(ds, "folga_servidor_federal_dias", lbl, false);
  const legalBasis = parseNonEmptyStrParamWbs74(ds, "legal_basis", lbl);

  if (intervaloMasc > intervaloFem) {
    throw new RangeError(
      "intervalo_sangue_masculino_dias deve ser <= intervalo_sangue_feminino_dias.",
    );
  }
  if (!(idadeMinSangue < idadeMaxPrimDoacao && idadeMaxPrimDoacao <= idadeMaxSangue)) {
    throw new RangeError(
      "Idades de sangue inválidas: exige idade_minima < maxima_primeira_doacao <= maxima.",
    );
  }
  if (!(idadeMinRedome <= idadeMaxCadRedome && idadeMaxCadRedome <= idadePermRedome)) {
    throw new RangeError(
      "Idades REDOME inválidas: exige idade_minima <= maxima_cadastro <= permanencia.",
    );
  }

  const intervaloDias = categoria === "masculino" ? intervaloMasc : intervaloFem;
  const maxDoacoesAno = categoria === "masculino" ? maxMasc : maxFem;

  let enquadramentoSangue;
  if (idade < idadeMinSangue) {
    enquadramentoSangue = "menor_idade_administrativa";
  } else if (idade > idadeMaxSangue) {
    enquadramentoSangue = "acima_idade_maxima_administrativa";
  } else if (idade > idadeMaxPrimDoacao && !jaDoouAntes) {
    enquadramentoSangue = "primeira_doacao_acima_limite_etaria";
  } else {
    enquadramentoSangue = "elegivel_etariamente";
  }

  const requerAutorizacao = idade >= idadeMinSangue && idade < WBS74_MAIORIDADE_CIVIL_ANOS;

  const elegivelSangue = enquadramentoSangue === "elegivel_etariamente";
  let dataProximaJanela = null;
  let janelaLiberada = null;
  if (elegivelSangue && dUlt !== null) {
    dataProximaJanela = addDaysFromEpochWbs74(dUlt.epochDays, intervaloDias);
    janelaLiberada = dRef.epochDays - dUlt.epochDays >= intervaloDias;
  }

  const doacoesRestantes = elegivelSangue ? Math.max(0, maxDoacoesAno - doacoes12m) : 0;
  const limiteAnualAtingido = doacoes12m >= maxDoacoesAno;

  let enquadramentoRedome;
  if (jaCadastradoRedome && idade >= idadeMinRedome && idade <= idadePermRedome) {
    enquadramentoRedome = "permanencia_ativa";
  } else if (!jaCadastradoRedome && idade >= idadeMinRedome && idade <= idadeMaxCadRedome) {
    enquadramentoRedome = "elegivel_cadastro";
  } else {
    enquadramentoRedome = "fora_faixa_etaria_cadastro";
  }

  let direitosTrab;
  if (vinculo === "clt") {
    direitosTrab = {
      vinculo_trabalhista: "clt",
      folga_dias_por_12_meses: folgaClt,
      base_legal_folga: "CLT (Decreto-Lei nº 5.452/1943), art. 473, IV",
      observacao: `Direito a ${fmtDiasWbs74(folgaClt)} de falta justificada (remunerada) a cada 12 meses de trabalho, mediante comprovação emitida pelo hemocentro.`,
    };
  } else if (vinculo === "servidor_federal") {
    direitosTrab = {
      vinculo_trabalhista: "servidor_federal",
      folga_dias_por_12_meses: folgaServ,
      base_legal_folga: "Lei nº 8.112/1990, art. 97, I",
      observacao: `Concessão de ${fmtDiasWbs74(folgaServ)} de ausência justificada ao servidor público federal para doação de sangue, mediante comprovação.`,
    };
  } else {
    direitosTrab = {
      vinculo_trabalhista: "outro_regime",
      folga_dias_por_12_meses: null,
      base_legal_folga: "Estatuto local, acordo ou convenção coletiva (ACT/CCT)",
      observacao:
        "Para servidores estaduais/municipais ou outros vínculos, consulte o estatuto funcional aplicável ou norma coletiva (ACT/CCT) da categoria.",
    };
  }

  const isencaoConcurso =
    "Lei nº 13.656/2018, art. 1º, II: assegura isenção de taxa de inscrição em concursos públicos federais para doadores de medula óssea em entidades reconhecidas pelo Ministério da Saúde (REDOME), exigindo cadastro prévio e comprovação nos termos do edital.";

  const citacoes = [
    {
      norma:
        "Portaria de Consolidação GM/MS nº 5/2017 (atualizada pela Portaria GM/MS nº 11.685/2026)",
      dispositivo: "Anexo IV-B — Hemoterapia",
      url_oficial: WBS74_URL_MS_SANGUE,
      resumo:
        "Define parâmetros administrativos de idade e intervalos entre doações de sangue (sem substituir a triagem presencial no hemocentro).",
    },
    {
      norma: "STF ADI 5.543 (maio/2020)",
      dispositivo: "Não discriminação na triagem de doadores",
      url_oficial: WBS74_URL_STF,
      resumo:
        "Veda discriminação por orientação sexual ou identidade de gênero na doação de sangue; a triagem é individualizada por conduta de risco.",
    },
    {
      norma: "CLT (Decreto-Lei nº 5.452/1943)",
      dispositivo: "Art. 473, IV",
      url_oficial: WBS74_URL_CLT,
      resumo: `Garante ${fmtDiasWbs74(folgaClt)} de folga remunerada a cada 12 meses em caso de doação voluntária de sangue devidamente comprovada.`,
    },
    {
      norma: "Lei nº 8.112/1990",
      dispositivo: "Art. 97, I",
      url_oficial: WBS74_URL_LEI_8112,
      resumo: `Permite ao servidor público federal ausentar-se por ${fmtDiasWbs74(folgaServ)} para doação de sangue comprovada.`,
    },
    {
      norma: "Portaria GM/MS nº 685/2021 (REDOME)",
      dispositivo: "Faixa etária de cadastro e permanência",
      url_oficial: WBS74_URL_MS,
      resumo: `Cadastro de novos doadores entre ${idadeMinRedome} e ${idadeMaxCadRedome} anos, com permanência até ${idadePermRedome} anos.`,
    },
    {
      norma: "Lei nº 13.656/2018",
      dispositivo: "Art. 1º, II",
      url_oficial: WBS74_URL_LEI_13656,
      resumo:
        "Isenção de taxa de inscrição em concursos federais para doador de medula óssea cadastrado no REDOME, conforme comprovação exigida em edital.",
    },
  ];

  return {
    competencia: version,
    provisional,
    data_referencia_iso: dRef.iso,
    sangue: {
      enquadramento_etaria_administrativo: enquadramentoSangue,
      requer_autorizacao_responsavel: requerAutorizacao,
      intervalo_minimo_dias: intervaloDias,
      max_doacoes_12_meses: maxDoacoesAno,
      doacoes_restantes_12_meses: doacoesRestantes,
      data_proxima_janela_administrativa: dataProximaJanela,
      janela_intervalo_liberada: janelaLiberada,
      limite_anual_atingido: limiteAnualAtingido,
    },
    medula_ossea_redome: {
      enquadramento_etaria_cadastro: enquadramentoRedome,
      idade_minima_cadastro_anos: idadeMinRedome,
      idade_maxima_cadastro_anos: idadeMaxCadRedome,
      idade_permanencia_anos: idadePermRedome,
      isencao_concurso_federal_referencia: isencaoConcurso,
    },
    direitos_trabalhistas: direitosTrab,
    filtro_cnes_recomendado: "hemocentro",
    nota_nao_discriminacao_adi_5543: WBS74_NOTA_ADI_5543,
    nota_transicao_normativa_2026: WBS74_NOTA_TRANSICAO_2026,
    base_legal: legalBasis,
    citacoes,
    aviso_nao_medico: WBS74_AVISO_NAO_MEDICO_DOACAO,
    aviso_zero_pii: WBS74_AVISO_ZERO_PII_DOACAO,
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}
