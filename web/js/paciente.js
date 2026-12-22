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

const CIT_LEI_13787 = {
  norma: "Lei nº 13.787/2018",
  dispositivo: "Art. 6º",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13787.htm",
  resumo:
    "Estabelece o prazo mínimo de 20 anos, a partir do último registro, para guarda obrigatória de prontuários de paciente (em meio físico ou eletrônico).",
};

const CIT_LGPD = {
  norma: "LGPD — Lei nº 13.709/2018",
  dispositivo: "Art. 19, incisos I e II",
  url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
  resumo:
    "Assegura acesso aos dados pessoais mediante declaração simplificada (formato imediato) ou declaração completa em até 15 dias contados da data do requerimento.",
};

const CIT_CFM = {
  norma: "Resolução CFM nº 1.821/2007 e Parecer CFM nº 3/2014",
  dispositivo: "Guarda, sigilo e acesso por sucessores/familiares",
  url_oficial: "https://portal.cfm.org.br/",
  resumo:
    "Regulamenta a guarda de prontuários e a liberação de cópias ao paciente, representante legal ou, após óbito, a sucessores/parentes até o 4º grau na ordem de vocação hereditária.",
};

const PRONTUARIO_PERFIS = new Set([
  "proprio_paciente",
  "representante_legal",
  "familiar_paciente_falecido",
  "terceiro_sem_procuracao",
]);
const PRONTUARIO_SERVICOS = new Set(["sus_publico", "privado_clinica_hospital"]);

function parseStrictBoolProntuario(value, fieldName, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") {
    throw new Error(
      `'${fieldName}' deve ser booleano (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  return value;
}

function parseStrictEnumProntuario(value, fieldName, allowed, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "string") {
    throw new Error(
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
  if (typeof value !== "number" || !Number.isInteger(value) || value < minVal || value > maxVal) {
    throw new Error(
      `'${fieldName}' deve ser inteiro entre ${minVal} e ${maxVal} (recebido: ${value}).`,
    );
  }
  return value;
}

export function avaliarAcessoProntuario(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new Error("Entrada inválida para avaliarAcessoProntuario.");
  }
  assertZeroPii(rawInput);
  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const pr = params.prontuario;
  const guardaAnos = Number(pr.guarda_minima_anos);
  const lgpdDias = Number(pr.lgpd_prazo_declaracao_completa_dias);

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
  const prazoLgpdExcedido = diasPedido > lgpdDias;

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
      "Familiar/sucessor de paciente falecido: acesso assegurado aos sucessores e parentes até o 4º grau na ordem de vocação hereditária (Parecer CFM nº 3/2014 e proteção de sigilo e interesse legítimo).",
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

  if (dentroPrazoGuarda) {
    criterios.push(
      `Dentro do prazo mínimo obrigatório de guarda (${anosRegistro} de ${guardaAnos} anos — Lei nº 13.787/2018, art. 6º).`,
    );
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

    passos.push(
      "Formalize o pedido por escrito ao setor de prontuários/SAME ou ao Encarregado de Dados (DPO) da unidade, guardando o número de protocolo e a data da solicitação.",
      tipoServico === "sus_publico"
        ? `Em caso de atraso ou negativa no SUS, registre reclamação na Ouvidoria da unidade e no Disque Saúde / OuvSUS ${params.falta_sus.ouvidoria_sus_telefone}.`
        : "Em clínica ou hospital privado, registre reclamação na Ouvidoria da instituição e no Procon (em especial diante de cobrança abusiva ou retenção por dívida).",
      "Diante de recusa injustificada ou impedimento ético, protocole denúncia no Conselho Regional de Medicina (CRM) da UF com cópia do protocolo do pedido.",
      "Em descumprimento dos prazos ou direitos do titular pela LGPD, registre demanda junto à Autoridade Nacional de Proteção de Dados (ANPD).",
      "Persistindo a recusa ou demora relevante, procure a Defensoria Pública (DPE/DPU) ou o Ministério Público para garantia do acesso.",
    );
  }

  const citacoes = [CIT_LEI_13787, CIT_LGPD, CIT_CFM];
  if (tipoServico === "sus_publico") {
    citacoes.push({
      norma: "Lei nº 13.460/2017",
      dispositivo: "Art. 16 — Ouvidoria-Geral do SUS (Disque 136)",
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
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}
