"""Gerador local determinístico de requerimentos administrativos Zero-PII (placeholders)."""

from __future__ import annotations

from dataclasses import dataclass

from saude_br.core.citations import LegalCitation
from saude_br.paciente.models import (
    GerarRequerimentoInput,
    GerarRequerimentoResult,
    TipoModeloRequerimento,
)

_CIT_RN_623 = LegalCitation(
    norma="RN ANS nº 623/2024",
    dispositivo="Regras de atendimento e resposta conclusiva por escrito",
    url_oficial="https://www.gov.br/ans/pt-br/assuntos/consumidor",
    resumo=(
        "Determina que a operadora forneça resposta conclusiva e fundamentada por escrito "
        "em caso de negativa de cobertura, informando protocolo e motivo regulatório."
    ),
)

_CIT_NIP_ANS = LegalCitation(
    norma="RN ANS nº 483/2022 e Disque ANS",
    dispositivo="Notificação de Intermediação Preliminar (NIP)",
    url_oficial=(
        "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1"
    ),
    resumo=(
        "Mecanismo oficial de mediação administrativa entre beneficiário e operadora junto à ANS "
        "(Disque ANS 0800 701 9656 ou portal eletrônico)."
    ),
)

_CIT_LEI_13787 = LegalCitation(
    norma="Lei nº 13.787/2018",
    dispositivo="Art. 6º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13787.htm",
    resumo=(
        "Fixa prazo mínimo obrigatório de 20 anos, a partir do último registro, para guarda "
        "de prontuários de paciente em meio físico ou eletrônico."
    ),
)

_CIT_LGPD_19 = LegalCitation(
    norma="LGPD — Lei nº 13.709/2018",
    dispositivo="Art. 19, incisos I e II",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm",
    resumo=(
        "Garante acesso do titular aos seus dados pessoais de forma imediata (declaração "
        "simplificada) ou em até 15 dias (declaração completa)."
    ),
)

_CIT_LEI_8080 = LegalCitation(
    norma="Lei nº 8.080/1990",
    dispositivo="Arts. 6º, I, 'd', e 19-M",
    url_oficial="https://www.planalto.gov.br/ccivil_03/leis/l8080.htm",
    resumo=(
        "Prevê assistência terapêutica integral, inclusive farmacêutica, no âmbito do SUS, "
        "conforme protocolos clínicos e relações oficiais de medicamentos."
    ),
)

_CIT_OUVSUS = LegalCitation(
    norma="Lei nº 13.460/2017",
    dispositivo="Art. 16 — Ouvidoria-Geral do SUS (Disque 136)",
    url_oficial=(
        "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
    ),
    resumo="Canal oficial para reclamações, denúncias e solicitações formais ao SUS.",
)

_CIT_TFD_55 = LegalCitation(
    norma="Portaria SAS/MS nº 55/1999",
    dispositivo="Arts. 1º e 7º",
    url_oficial="https://bvsms.saude.gov.br/bvs/saudelegis/sas/1999/prt0055_24_02_1999.html",
    resumo=(
        "Disciplina o Tratamento Fora de Domicílio (TFD) no SUS para distâncias superiores a "
        "50 km, quando esgotados os meios de tratamento no município de origem."
    ),
)

_CIT_LEI_9656_30_31 = LegalCitation(
    norma="Lei nº 9.656/1998",
    dispositivo="Arts. 30 e 31",
    url_oficial="https://www.planalto.gov.br/ccivil_03/leis/l9656.htm",
    resumo=(
        "Assegura ao ex-empregado demitido sem justa causa ou aposentado que contribuiu para "
        "o plano coletivo o direito de manutenção nas mesmas condições, assumindo "
        "pagamento integral."
    ),
)

_CIT_RN_488 = LegalCitation(
    norma="RN ANS nº 488/2022",
    dispositivo="Direito de manutenção para demitidos e aposentados",
    url_oficial="https://www.gov.br/ans/pt-br/assuntos/consumidor",
    resumo=(
        "Regulamenta prazos de opção (30 dias após comunicação inequívoca), condições de "
        "contribuição e manutenção dos dependentes."
    ),
)


@dataclass(frozen=True, slots=True)
class _RequerimentoSpec:
    titulo: str
    destinatario_sugerido: str
    base_legal: str
    texto_modelo: str
    checklist_anexos: tuple[str, ...]
    orientacao_envio: str
    placeholders_utilizados: tuple[str, ...]
    resumo: str
    citacoes: tuple[LegalCitation, ...]


_TEMPLATES: dict[TipoModeloRequerimento, _RequerimentoSpec] = {
    "negativa_escrita_rn623": _RequerimentoSpec(
        titulo="Solicitação de Negativa de Cobertura por Escrito (RN ANS nº 623/2024)",
        destinatario_sugerido="SAC / Ouvidoria de [OPERADORA OU UNIDADE DE SAÚDE]",
        base_legal="RN ANS nº 623/2024 e Lei nº 9.656/1998",
        texto_modelo=(
            "À [OPERADORA OU UNIDADE DE SAÚDE]\n"
            "Setor de Atendimento / Ouvidoria\n\n"
            "Assunto: Solicitação de resposta conclusiva e negativa por escrito — "
            "Protocolo nº [Nº PROTOCOLO]\n\n"
            "Eu, [SEU NOME COMPLETO], inscrito(a) no CPF sob o nº [SEU CPF], "
            "beneficiário(a) residente em [MUNICÍPIO/UF], venho solicitar formalmente "
            "a entrega por escrito da justificativa detalhada para a recusa, "
            "limitação ou demora na autorização de [PROCEDIMENTO/MEDICAMENTO], "
            "requerida em [DATA] (protocolo nº [Nº PROTOCOLO]).\n\n"
            "Nos termos da Resolução Normativa ANS nº 623/2024, solicito que a "
            "resposta seja encaminhada por escrito, em linguagem clara e acessível, "
            "contendo:\n"
            "1. O motivo específico da negativa, indicando a cláusula contratual "
            "ou o dispositivo normativo/regulatório aplicável;\n"
            "2. O número de protocolo do atendimento e a data da decisão;\n"
            "3. A informação sobre eventual prazo de reanálise pela Ouvidoria.\n\n"
            "Aguardo o envio da resposta escrita nos prazos previstos pela ANS.\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Cópia do pedido ou prescrição emitida por profissional habilitado",
            "Número do protocolo de atendimento anterior da operadora",
            "Comprovante de envio da solicitação (e-mail, print ou protocolo)",
        ),
        orientacao_envio=(
            "Preencha os campos entre colchetes somente fora deste aplicativo (em seu computador "
            "ou impresso). Envie pelo canal oficial da operadora/Ouvidoria, guarde o número de "
            "protocolo e, se não houver resposta adequada, registre NIP no Disque ANS "
            "0800 701 9656."
        ),
        placeholders_utilizados=(
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[Nº PROTOCOLO]",
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[MUNICÍPIO/UF]",
            "[PROCEDIMENTO/MEDICAMENTO]",
            "[DATA]",
        ),
        resumo=(
            "Modelo local gerado para solicitação de negativa por escrito (RN ANS nº 623/2024), "
            "com placeholders neutros e sem coleta de dados pessoais."
        ),
        citacoes=(_CIT_RN_623,),
    ),
    "nip_ans": _RequerimentoSpec(
        titulo="Roteiro de Notificação de Intermediação Preliminar — NIP (ANS)",
        destinatario_sugerido="Agência Nacional de Saúde Suplementar (ANS) — Disque 0800 701 9656",
        base_legal="RN ANS nº 483/2022, RN ANS nº 566/2022 e RN ANS nº 623/2024",
        texto_modelo=(
            "À AGÊNCIA NACIONAL DE SAÚDE SUPLEMENTAR (ANS)\n"
            "Notificação de Intermediação Preliminar (NIP)\n\n"
            "Beneficiário(a): [SEU NOME COMPLETO] — CPF: [SEU CPF]\n"
            "Município/UF: [MUNICÍPIO/UF]\n"
            "Operadora reclamada: [OPERADORA OU UNIDADE DE SAÚDE]\n"
            "Protocolo anterior na operadora: [Nº PROTOCOLO]\n"
            "Data da solicitação inicial: [DATA]\n\n"
            "DESCRIÇÃO OBJETIVA DA DEMANDA:\n"
            "Solicito intermediação preliminar junto à [OPERADORA OU UNIDADE DE SAÚDE] "
            "em razão de atraso ou negativa de cobertura referente a "
            "[PROCEDIMENTO/MEDICAMENTO], cuja autorização foi pedida em [DATA] "
            "(protocolo nº [Nº PROTOCOLO]).\n\n"
            "DESFECHO SOLICITADO:\n"
            "1. Autorização e agendamento regular do atendimento nos prazos máximos "
            "da RN ANS nº 566/2022; ou\n"
            "2. Apresentação de justificativa regulatória fundamentada por escrito "
            "(RN ANS nº 623/2024), quando aplicável.\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Número do protocolo prévio registrado na operadora",
            "Negativa por escrito ou comprovante de tentativa de agendamento",
            "Pedido ou relatório emitido por profissional habilitado",
            "Comprovante de pagamento/adimplência da última mensalidade, se aplicável",
        ),
        orientacao_envio=(
            "Preencha os campos entre colchetes apenas no canal oficial da ANS (portal gov.br/ans "
            "ou Disque ANS 0800 701 9656). Não envie dados pessoais ou documentos por ferramentas "
            "de terceiros."
        ),
        placeholders_utilizados=(
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[MUNICÍPIO/UF]",
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[Nº PROTOCOLO]",
            "[DATA]",
            "[PROCEDIMENTO/MEDICAMENTO]",
        ),
        resumo=(
            "Roteiro local gerado para abertura de NIP na ANS (Disque 0800 701 9656), "
            "com placeholders neutros e sem coleta de dados pessoais."
        ),
        citacoes=(_CIT_NIP_ANS, _CIT_RN_623),
    ),
    "copia_prontuario_lgpd": _RequerimentoSpec(
        titulo="Requerimento de Cópia de Prontuário Médico (Lei nº 13.787/2018 e LGPD)",
        destinatario_sugerido=(
            "SAME / Setor de Prontuários ou Encarregado de Dados (DPO) de "
            "[OPERADORA OU UNIDADE DE SAÚDE]"
        ),
        base_legal="Lei nº 13.787/2018 (art. 6º) e LGPD — Lei nº 13.709/2018 (art. 19, I e II)",
        texto_modelo=(
            "A(o) [OPERADORA OU UNIDADE DE SAÚDE]\n"
            "SAME / Setor de Prontuários e Encarregado de Dados (LGPD)\n\n"
            "Assunto: Requisição de cópia integral do prontuário e registros de atendimento\n\n"
            "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], "
            "com fundamento na Lei nº 13.787/2018 (art. 6º — guarda mínima de 20 anos) "
            "e na Lei Geral de Proteção de Dados — LGPD (Lei nº 13.709/2018, art. 19, "
            "incisos I e II), venho requerer cópia integral (preferencialmente em meio "
            "digital) de meu prontuário médico, laudos e exames referentes ao período "
            "solicitado em [DATA] (protocolo nº [Nº PROTOCOLO]).\n\n"
            "Solicito o fornecimento nos prazos legais (acesso simplificado imediato "
            "ou declaração/cópia completa em até 15 dias contados deste requerimento), "
            "com emissão de comprovante escrito de protocolo.\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Documento oficial de identificação com foto (apresentar apenas presencialmente "
            "ou no canal seguro da unidade)",
            "Procuração ou documento de representação legal, se solicitado por terceiro autorizado",
            "Comprovação de óbito e vínculo sucessório, em caso de paciente falecido",
        ),
        orientacao_envio=(
            "Entregue diretamente ao setor de prontuários/SAME ou ao Encarregado de Dados (DPO) "
            "da instituição e guarde o protocolo datado. É vedada retenção por inadimplência."
        ),
        placeholders_utilizados=(
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[MUNICÍPIO/UF]",
            "[DATA]",
            "[Nº PROTOCOLO]",
        ),
        resumo=(
            "Modelo local gerado para solicitação de cópia de prontuário (Lei nº 13.787/2018 "
            "e LGPD art. 19), com placeholders neutros e sem coleta de dados pessoais."
        ),
        citacoes=(_CIT_LEI_13787, _CIT_LGPD_19),
    ),
    "falta_medicamento_sus": _RequerimentoSpec(
        titulo="Solicitação / Reclamação por Falta de Medicamento no SUS (OuvSUS 136)",
        destinatario_sugerido=(
            "Ouvidoria da Secretaria de Saúde de [MUNICÍPIO/UF] / "
            "[OPERADORA OU UNIDADE DE SAÚDE] e OuvSUS 136"
        ),
        base_legal="Lei nº 8.080/1990 (arts. 6º e 19-M) e Lei nº 13.460/2017 (OuvSUS 136)",
        texto_modelo=(
            "À SECRETARIA DE SAÚDE DE [MUNICÍPIO/UF] / OUVIDORIA DO SUS\n"
            "Unidade de referência: [OPERADORA OU UNIDADE DE SAÚDE]\n\n"
            "Assunto: Registro de falta e solicitação de fornecimento de medicamento no SUS — "
            "Protocolo nº [Nº PROTOCOLO]\n\n"
            "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], usuário(a) do SUS residente em "
            "[MUNICÍPIO/UF], venho registrar a falta/indisponibilidade de "
            "[PROCEDIMENTO/MEDICAMENTO] na unidade [OPERADORA OU UNIDADE DE SAÚDE], "
            "verificada em [DATA].\n\n"
            "Diante da necessidade de continuidade da assistência terapêutica integral "
            "(Lei nº 8.080/1990), solicito:\n"
            "1. Previsão formal por escrito da data de reposição ou local alternativo "
            "para retirada na rede pública;\n"
            "2. Fornecimento de declaração escrita da indisponibilidade ou negativa, "
            "contendo data, identificação da unidade e protocolo nº [Nº PROTOCOLO].\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Prescrição médica/odontológica válida contendo o princípio ativo (DCB)",
            "Documento oficial com foto e Cartão SUS (apresentar apenas presencialmente "
            "ou em canal oficial seguro)",
            "Comprovante de protocolo anterior ou declaração de falta da farmácia pública",
            "LME e documentos do PCDT, se medicamento do CEAF / Alto Custo",
        ),
        orientacao_envio=(
            "Preencha fora deste aplicativo e protocole na Ouvidoria municipal/estadual de saúde, "
            "pelo Disque Saúde / OuvSUS 136 ou na Defensoria Pública em caso de desabastecimento "
            "persistente."
        ),
        placeholders_utilizados=(
            "[MUNICÍPIO/UF]",
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[Nº PROTOCOLO]",
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[PROCEDIMENTO/MEDICAMENTO]",
            "[DATA]",
        ),
        resumo=(
            "Modelo local gerado para solicitação/reclamação por falta de medicamento no SUS "
            "(OuvSUS 136), com placeholders neutros e sem coleta de dados pessoais."
        ),
        citacoes=(_CIT_LEI_8080, _CIT_OUVSUS),
    ),
    "solicitacao_tfd": _RequerimentoSpec(
        titulo="Solicitação Administrativa de TFD — Tratamento Fora de Domicílio (SUS)",
        destinatario_sugerido="Setor de TFD / Secretaria Municipal de Saúde de [MUNICÍPIO/UF]",
        base_legal="Portaria SAS/MS nº 55/1999 (arts. 1º e 7º)",
        texto_modelo=(
            "À SECRETARIA DE SAÚDE DE [MUNICÍPIO/UF]\n"
            "Setor de Tratamento Fora de Domicílio (TFD)\n\n"
            "Assunto: Requerimento de Tratamento Fora de Domicílio (TFD) — "
            "Protocolo nº [Nº PROTOCOLO]\n\n"
            "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], "
            "venho requerer avaliação e concessão dos benefícios previstos no programa "
            "de Tratamento Fora de Domicílio (Portaria SAS/MS nº 55/1999) para "
            "realização de [PROCEDIMENTO/MEDICAMENTO] na unidade "
            "[OPERADORA OU UNIDADE DE SAÚDE], agendada para [DATA].\n\n"
            "Informo que os meios de atendimento necessários não estão disponíveis no "
            "município de origem e que a distância até o município de destino supera "
            "50 km. Solicito registro formal deste pedido com número de protocolo e "
            "resposta escrita quanto à concessão de transporte, ajuda de custo "
            "(alimentação e, se cabível, pernoite) e eventual acompanhante mediante "
            "indicação médica anexada.\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Laudo / formulário TFD preenchido e assinado pelo médico da rede SUS",
            "Comprovante de agendamento ou referência formal na unidade SUS de destino",
            "Justificativa médica para acompanhante (quando aplicável, art. 7º)",
            "Documento oficial com foto e comprovante de residência (somente na SMS/SES)",
        ),
        orientacao_envio=(
            "Preencha os campos entre colchetes apenas no formulário impresso ou arquivo local "
            "e entregue presencialmente no setor de TFD da Secretaria Municipal/Estadual de Saúde."
        ),
        placeholders_utilizados=(
            "[MUNICÍPIO/UF]",
            "[Nº PROTOCOLO]",
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[PROCEDIMENTO/MEDICAMENTO]",
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[DATA]",
        ),
        resumo=(
            "Modelo local gerado para requerimento de TFD no SUS (Portaria SAS/MS nº 55/1999), "
            "com placeholders neutros e sem coleta de dados pessoais."
        ),
        citacoes=(_CIT_TFD_55,),
    ),
    "manutencao_plano_arts_30_31": _RequerimentoSpec(
        titulo="Solicitação de Manutenção no Plano de Saúde (Arts. 30 e 31 da Lei nº 9.656/1998)",
        destinatario_sugerido="Setor de RH / [OPERADORA OU UNIDADE DE SAÚDE]",
        base_legal="Lei nº 9.656/1998 (arts. 30 e 31) e RN ANS nº 488/2022",
        texto_modelo=(
            "A(o) [OPERADORA OU UNIDADE DE SAÚDE] / SETOR DE RECURSOS HUMANOS\n\n"
            "Assunto: Opção pela manutenção no plano coletivo (Arts. 30 e 31 da "
            "Lei nº 9.656/1998) — Protocolo nº [Nº PROTOCOLO]\n\n"
            "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], "
            "comunico formalmente minha opção pela manutenção na condição de "
            "beneficiário(a) do plano coletivo de saúde vinculado a "
            "[OPERADORA OU UNIDADE DE SAÚDE], nos termos dos arts. 30 e/ou 31 da "
            "Lei nº 9.656/1998 e da Resolução Normativa ANS nº 488/2022, dentro do "
            "prazo legal contado da comunicação de [DATA].\n\n"
            "Declaro ciência quanto à assunção do pagamento integral da mensalidade "
            "correspondente à cobertura assistencial anterior, solicitando:\n"
            "1. Confirmação por escrito do deferimento e do período de permanência;\n"
            "2. Demonstrativo claro dos valores e boletos de cobrança;\n"
            "3. Número de protocolo formal deste requerimento.\n\n"
            "[MUNICÍPIO/UF], [DATA].\n\n"
            "________________________________________\n"
            "[SEU NOME COMPLETO]\n"
            "CPF: [SEU CPF]"
        ),
        checklist_anexos=(
            "Cópia da comunicação de desligamento/aposentadoria com opção pelo plano",
            "Comprovantes de contribuição mensal ao plano (holerites ou extratos)",
            "Protocolo de entrega/recebimento pelo RH e pela operadora",
        ),
        orientacao_envio=(
            "Preencha fora deste aplicativo e entregue dentro do prazo de 30 dias após a "
            "comunicação inequívoca do empregador. Guarde comprovante datado de envio e, se "
            "houver recusa, acione o Disque ANS 0800 701 9656."
        ),
        placeholders_utilizados=(
            "[OPERADORA OU UNIDADE DE SAÚDE]",
            "[Nº PROTOCOLO]",
            "[SEU NOME COMPLETO]",
            "[SEU CPF]",
            "[MUNICÍPIO/UF]",
            "[DATA]",
        ),
        resumo=(
            "Modelo local gerado para manutenção de ex-empregado/aposentado no plano coletivo "
            "(arts. 30-31 / RN ANS nº 488/2022), com placeholders neutros."
        ),
        citacoes=(_CIT_LEI_9656_30_31, _CIT_RN_488),
    ),
}


def gerar_requerimento_administrativo(inp: GerarRequerimentoInput) -> GerarRequerimentoResult:
    """Gera modelo administrativo local com placeholders neutros (Zero-PII)."""
    spec = _TEMPLATES[inp.tipo_modelo]
    checklist = list(spec.checklist_anexos) if inp.incluir_checklist_anexos else []
    return GerarRequerimentoResult(
        tipo_modelo=inp.tipo_modelo,
        titulo=spec.titulo,
        destinatario_sugerido=spec.destinatario_sugerido,
        base_legal=spec.base_legal,
        texto_modelo=spec.texto_modelo,
        checklist_anexos=checklist,
        orientacao_envio=spec.orientacao_envio,
        placeholders_utilizados=list(spec.placeholders_utilizados),
        resumo=spec.resumo,
        citacoes=list(spec.citacoes),
    )


__all__ = ["gerar_requerimento_administrativo"]
