/**
 * Motor determinístico offline de Direitos do Paciente (Oncologia 30/60d e Acompanhante).
 * Paridade com src/saude_br/paciente/engine.py.
 */

import { addDaysIso, assertZeroPii } from "./core.js";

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
