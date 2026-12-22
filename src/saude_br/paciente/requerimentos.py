"""Gerador local determinístico de requerimentos administrativos Zero-PII (placeholders)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from saude_br.core.citations import LegalCitation
from saude_br.core.params import load_params
from saude_br.paciente.models import (
    GerarRequerimentoInput,
    GerarRequerimentoResult,
    TipoModeloRequerimento,
)

_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998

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

_CIT_CFM_1821 = LegalCitation(
    norma="Resolução CFM nº 1.821/2007",
    dispositivo="Arts. 7º e 8º",
    url_oficial="https://sistemas.cfm.org.br/normas/visualizar/resolucoes/BR/2007/1821",
    resumo=(
        "Fixa o prazo mínimo de 20 anos para prontuários em papel não digitalizados (art. 8º) e "
        "prevê guarda permanente para os arquivados em meio óptico, microfilmado ou digitalizado "
        "(art. 7º), harmonizado pela Lei nº 13.787/2018, art. 6º."
    ),
)

_CIT_CEM_2217 = LegalCitation(
    norma="Código de Ética Médica — Resolução CFM nº 2.217/2018",
    dispositivo="Arts. 88 e 89",
    url_oficial="https://sistemas.cfm.org.br/normas/arquivos/resolucoes/BR/2018/2217_2018.pdf",
    resumo=(
        "Veda negar ao paciente acesso a seu prontuário ou deixar de lhe fornecer cópia (art. 88) "
        "e protege o sigilo fora das hipóteses legais ou éticas de liberação (art. 89)."
    ),
)

_CIT_RECOMENDACAO_CFM_3_2014 = LegalCitation(
    norma="Recomendação CFM nº 3/2014",
    dispositivo="Acesso ao prontuário de paciente falecido (28/03/2014)",
    url_oficial="https://sistemas.cfm.org.br/normas/visualizar/recomendacoes/BR/2014/3",
    resumo=(
        "Orienta a disponibilização do prontuário de paciente falecido ao cônjuge/companheiro "
        "sobrevivente e sucessores legítimos em linha reta ou colateral até o 4º grau na ordem "
        "de vocação hereditária, salvo objeção expressa anterior do paciente."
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

_CIT_TFD_PRC = LegalCitation(
    norma="PRC SAES/MS nº 1/2022 (origem: Portaria SAS/MS nº 55/1999)",
    dispositivo=(
        "Capítulo II, arts. 135 (§§ 1º, 2º, 4º e 5º), 138 e 142 "
        "(distância >= 50 km e vedação em região metropolitana); "
        "Portaria SAS/MS nº 55/1999, art. 7º (acompanhante)"
    ),
    url_oficial=(
        "https://www.in.gov.br/en/web/dou/-/"
        "portaria-de-consolidacao-n-1-de-22-de-fevereiro-de-2022-389846459"
    ),
    resumo=(
        "Consolida o Tratamento Fora de Domicílio (TFD) no SUS para distâncias >= 50 km fora "
        "de região metropolitana, quando esgotados os meios de tratamento no município de origem."
    ),
)

_CIT_LEI_15390_2026 = LegalCitation(
    norma="Lei nº 15.390/2026 (altera Lei nº 8.080/1990)",
    dispositivo=(
        "Capítulo IX, arts. 19-X (§ 5º: >= 50 km e vedação na mesma região metropolitana) "
        "e 19-Y; vigência em 16/04/2027"
    ),
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2026/lei/l15390.htm",
    resumo=(
        "Incorpora o TFD à Lei nº 8.080/1990 com vigência em 16/04/2027, mantendo o mínimo "
        "de >= 50 km e a vedação dentro da mesma região metropolitana."
    ),
)

_CIT_CIT_13_2017 = LegalCitation(
    norma="Resolução CIT nº 13/2017 (consolidada na Resolução de Consolidação CIT nº 1/2021)",
    dispositivo="Diretrizes do Transporte Sanitário Eletivo no âmbito do SUS",
    url_oficial=(
        "https://www.gov.br/saude/pt-br/acesso-a-informacao/gestao-do-sus/"
        "articulacao-interfederativa/cit/resolucoes/2021/"
        "resolucao-consolidacao-cit-01-2021.pdf"
    ),
    resumo=(
        "Orienta a oferta pactuada de transporte sanitário eletivo municipal/regional para "
        "deslocamentos em região metropolitana ou inferiores a 50 km."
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


def _validate_reference_date(reference_date: date | None) -> None:
    if reference_date is None:
        return
    if type(reference_date) is not date:
        raise ValueError("reference_date deve ser date exato (não datetime).")
    if reference_date.year < _MIN_SAFE_YEAR or reference_date.year > _MAX_SAFE_YEAR:
        raise ValueError(
            f"reference_date deve estar entre os anos {_MIN_SAFE_YEAR} e {_MAX_SAFE_YEAR}."
        )


def _build_cit_ouvsus(ouvidoria_tel: str) -> LegalCitation:
    return LegalCitation(
        norma="Lei nº 13.460/2017",
        dispositivo=f"Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque {ouvidoria_tel})",
        url_oficial=(
            "https://www.gov.br/pt-br/servicos/"
            "cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
        ),
        resumo="Canal oficial para reclamações, denúncias e solicitações formais ao SUS.",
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


def _build_spec(
    tipo_modelo: TipoModeloRequerimento,
    ouvidoria_tel: str,
) -> _RequerimentoSpec:
    if tipo_modelo == "negativa_escrita_rn623":
        return _RequerimentoSpec(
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
                "Preencha os campos entre colchetes somente fora deste aplicativo (em seu "
                "computador ou impresso). Envie pelo canal oficial da operadora/Ouvidoria, guarde "
                "o número de protocolo e, se não houver resposta adequada, registre NIP no Disque "
                "ANS 0800 701 9656."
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
                "Modelo local gerado para solicitação de negativa por escrito (RN ANS nº 623/2024),"
                " com placeholders neutros e sem coleta de dados pessoais."
            ),
            citacoes=(_CIT_RN_623,),
        )
    if tipo_modelo == "nip_ans":
        return _RequerimentoSpec(
            titulo="Roteiro de Notificação de Intermediação Preliminar — NIP (ANS)",
            destinatario_sugerido=(
                "Agência Nacional de Saúde Suplementar (ANS) — Disque 0800 701 9656"
            ),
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
                "Preencha os campos entre colchetes apenas no canal oficial da ANS (portal "
                "gov.br/ans ou Disque ANS 0800 701 9656). Não envie dados pessoais ou documentos "
                "por ferramentas de terceiros."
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
        )
    if tipo_modelo == "copia_prontuario_lgpd":
        return _RequerimentoSpec(
            titulo="Requerimento de Cópia de Prontuário Médico (Lei nº 13.787/2018 e LGPD)",
            destinatario_sugerido=(
                "SAME / Setor de Prontuários ou Encarregado de Dados (DPO) de "
                "[OPERADORA OU UNIDADE DE SAÚDE]"
            ),
            base_legal=(
                "Lei nº 13.787/2018 (art. 6º), LGPD — Lei nº 13.709/2018 (art. 19, I e II), "
                "Resolução CFM nº 1.821/2007 (arts. 7º e 8º), Código de Ética Médica — "
                "Resolução CFM nº 2.217/2018 (arts. 88 e 89) e Recomendação CFM nº 3/2014"
            ),
            texto_modelo=(
                "A(o) [OPERADORA OU UNIDADE DE SAÚDE]\n"
                "SAME / Setor de Prontuários e Encarregado de Dados (LGPD)\n\n"
                "Assunto: Requisição de cópia integral do prontuário e registros de atendimento\n\n"
                "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], "
                "com fundamento na Lei nº 13.787/2018 (art. 6º — guarda mínima de 20 anos), "
                "na Resolução CFM nº 1.821/2007 (arts. 7º e 8º), no Código de Ética Médica — "
                "Resolução CFM nº 2.217/2018 (arts. 88 e 89) e na Lei Geral de Proteção de "
                "Dados — LGPD (Lei nº 13.709/2018, art. 19, incisos I e II), venho requerer "
                "cópia integral (preferencialmente em meio digital) de meu prontuário médico, "
                "laudos e exames referentes ao período solicitado em [DATA] "
                "(protocolo nº [Nº PROTOCOLO]).\n\n"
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
                "Procuração ou documento de representação legal, se solicitado por terceiro "
                "autorizado",
                "Comprovação de óbito e vínculo sucessório, em caso de paciente falecido "
                "(Recomendação CFM nº 3/2014)",
            ),
            orientacao_envio=(
                "Entregue diretamente ao setor de prontuários/SAME ou ao Encarregado de Dados "
                "(DPO) da instituição e guarde o protocolo datado. É vedada retenção por "
                "inadimplência."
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
                "Modelo local gerado para solicitação de cópia de prontuário (Lei nº 13.787/2018, "
                "art. 6º; LGPD, art. 19, I e II; CFM nº 1.821/2007; CEM nº 2.217/2018 e "
                "Recomendação CFM nº 3/2014), com placeholders neutros."
            ),
            citacoes=(
                _CIT_LEI_13787,
                _CIT_CFM_1821,
                _CIT_LGPD_19,
                _CIT_CEM_2217,
                _CIT_RECOMENDACAO_CFM_3_2014,
            ),
        )
    if tipo_modelo == "falta_medicamento_sus":
        return _RequerimentoSpec(
            titulo=(
                f"Solicitação / Reclamação por Falta de Medicamento no SUS (OuvSUS {ouvidoria_tel})"
            ),
            destinatario_sugerido=(
                "Ouvidoria da Secretaria de Saúde de [MUNICÍPIO/UF] / "
                f"[OPERADORA OU UNIDADE DE SAÚDE] e OuvSUS {ouvidoria_tel}"
            ),
            base_legal=(
                f"Lei nº 8.080/1990 (arts. 6º e 19-M) e Lei nº 13.460/2017 (OuvSUS {ouvidoria_tel})"
            ),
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
                "Preencha fora deste aplicativo e protocole na Ouvidoria municipal/estadual de "
                f"saúde, pelo Disque Saúde / OuvSUS {ouvidoria_tel} ou na Defensoria Pública em "
                "caso de desabastecimento persistente."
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
                f"(OuvSUS {ouvidoria_tel}), com placeholders neutros e sem coleta de dados "
                "pessoais."
            ),
            citacoes=(_CIT_LEI_8080, _build_cit_ouvsus(ouvidoria_tel)),
        )
    if tipo_modelo == "solicitacao_tfd":
        return _RequerimentoSpec(
            titulo="Solicitação Administrativa de TFD — Tratamento Fora de Domicílio (SUS)",
            destinatario_sugerido="Setor de TFD / Secretaria Municipal de Saúde de [MUNICÍPIO/UF]",
            base_legal=(
                "PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º "
                "(origem: Portaria SAS/MS nº 55/1999, incl. art. 7º); "
                "Lei nº 15.390/2026 (vigência 16/04/2027) e "
                "Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021"
            ),
            texto_modelo=(
                "À SECRETARIA DE SAÚDE DE [MUNICÍPIO/UF]\n"
                "Setor de Tratamento Fora de Domicílio (TFD)\n\n"
                "Assunto: Requerimento de Tratamento Fora de Domicílio (TFD) — "
                "Protocolo nº [Nº PROTOCOLO]\n\n"
                "Eu, [SEU NOME COMPLETO], CPF nº [SEU CPF], residente em [MUNICÍPIO/UF], "
                "venho requerer avaliação e concessão dos benefícios previstos no programa "
                "de Tratamento Fora de Domicílio (PRC SAES/MS nº 1/2022, Capítulo II, "
                "art. 135, § 5º — origem: Portaria SAS/MS nº 55/1999) para realização de "
                "[PROCEDIMENTO/MEDICAMENTO] na unidade [OPERADORA OU UNIDADE DE SAÚDE], "
                "agendada para [DATA].\n\n"
                "Informo que os meios de atendimento necessários não estão disponíveis no "
                "município de origem, que a distância até o município de destino é igual ou "
                "superior a 50 km (>= 50 km) e que o deslocamento ocorre fora de região "
                "metropolitana. Solicito registro formal deste pedido com número de protocolo e "
                "resposta escrita quanto à concessão de transporte, ajuda de custo "
                "(alimentação e, se cabível, pernoite — vedada diária durante internação) e "
                "eventual acompanhante mediante indicação médica anexada (Portaria SAS/MS "
                "nº 55/1999, art. 7º).\n\n"
                "[MUNICÍPIO/UF], [DATA].\n\n"
                "________________________________________\n"
                "[SEU NOME COMPLETO]\n"
                "CPF: [SEU CPF]"
            ),
            checklist_anexos=(
                "Laudo / formulário TFD preenchido e assinado pelo médico da rede SUS",
                "Comprovante de agendamento ou referência formal na unidade SUS de destino",
                "Justificativa médica para acompanhante (quando aplicável — Portaria SAS/MS "
                "nº 55/1999, art. 7º, consolidada na PRC SAES/MS nº 1/2022, Capítulo II)",
                "Documento oficial com foto e comprovante de residência (somente na SMS/SES)",
            ),
            orientacao_envio=(
                "Preencha os campos entre colchetes apenas no formulário impresso ou arquivo local "
                "e entregue presencialmente no setor de TFD da Secretaria Municipal/Estadual de "
                "Saúde. Para distâncias menores que 50 km ou região metropolitana, consulte o "
                "transporte sanitário eletivo (Resolução CIT nº 13/2017 / Resolução de "
                "Consolidação CIT nº 1/2021)."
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
                "Modelo local gerado para requerimento de TFD no SUS (PRC SAES/MS nº 1/2022, "
                "Capítulo II, art. 135, § 5º — origem: Portaria SAS/MS nº 55/1999; >= 50 km), "
                "com placeholders neutros e sem coleta de dados pessoais."
            ),
            citacoes=(_CIT_TFD_PRC, _CIT_LEI_15390_2026, _CIT_CIT_13_2017),
        )
    return _RequerimentoSpec(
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
    )


def gerar_requerimento_administrativo(
    inp: GerarRequerimentoInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> GerarRequerimentoResult:
    """Gera modelo administrativo local com placeholders neutros (Zero-PII)."""
    _validate_reference_date(reference_date)
    params = load_params(competencia, reference_date=reference_date)
    ouvidoria_tel = params.falta_sus.ouvidoria_sus_telefone.strip()
    if not ouvidoria_tel:
        raise ValueError("Parâmetro 'ouvidoria_sus_telefone' deve ser string não vazia.")
    spec = _build_spec(inp.tipo_modelo, ouvidoria_tel)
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
