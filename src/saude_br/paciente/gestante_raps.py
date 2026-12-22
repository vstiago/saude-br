"""Motor determinístico para direitos da gestante, parto, triagem neonatal e roteador RAPS."""

from __future__ import annotations

from datetime import date

from saude_br.core.citations import LegalCitation
from saude_br.core.params import load_params
from saude_br.paciente.models import (
    AvaliarGestanteRapsInput,
    AvaliarGestanteRapsResult,
    PublicoRaps,
    StatusGestanteRaps,
)

_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998

_CIT_LEI_11634 = LegalCitation(
    norma="Lei nº 11.634/2007",
    dispositivo="Art. 1º, I e II, §§ 1º e 2º, e art. 2º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/lei/l11634.htm",
    resumo=(
        "Assegura à gestante assistida pelo SUS o conhecimento e a vinculação prévia à "
        "maternidade na qual será realizado o parto (art. 1º, I) e à maternidade de atendimento "
        "em caso de intercorrência pré-natal (art. 1º, II), comprovadamente aptas conforme o "
        "risco gestacional, inclusive no puerpério (§§ 1º e 2º), observados os requisitos de "
        "transferência segura em caso de falta de aptidão técnica ou de pessoal (art. 2º)."
    ),
)

_CIT_REDE_ALYNE = LegalCitation(
    norma="Portaria GM/MS nº 5.350/2024 (Rede Alyne)",
    dispositivo="Altera PRC GM/MS nº 3/2017 — vinculação territorial e visita prévia",
    url_oficial="https://www.gov.br/saude/pt-br",
    resumo=(
        "Diretriz do Ministério da Saúde para organização da rede materna e infantil, "
        "vinculação territorial e visita prévia à maternidade de referência (distinta do "
        "texto legal estrito da Lei nº 11.634/2007)."
    ),
)

_CIT_LEI_11108 = LegalCitation(
    norma="Lei nº 11.108/2005",
    dispositivo=(
        "Art. 19-J da Lei nº 8.080/1990 "
        "(Portaria MS nº 2.418, de 2 de dezembro de 2005, art. 1º, § 1º)"
    ),
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11108.htm",
    resumo=(
        "Garante à parturiente um acompanhante de sua livre escolha durante todo o trabalho "
        "de parto, parto e pós-parto imediato (período de 10 dias após o parto, salvo "
        "intercorrências a critério médico, com acomodação e principais refeições ao "
        "acompanhante — Portaria MS nº 2.418/2005, art. 1º, § 1º)."
    ),
)

_CIT_LEI_14721 = LegalCitation(
    norma="Lei nº 14.721/2023",
    dispositivo="Art. 8º, § 11, e art. 10, VII, da Lei nº 8.069/1990 (ECA)",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14721.htm",
    resumo=(
        "Prevê que a assistência psicológica à gestante, parturiente e puérpera deve ser "
        "indicada após avaliação do profissional de saúde no pré-natal e no puerpério, com "
        "encaminhamento de acordo com o prognóstico (art. 8º, § 11), e estabelece atividades "
        "de educação, conscientização e esclarecimentos sobre saúde mental da mulher na "
        "gravidez e no puerpério (art. 10, VII)."
    ),
)

_CIT_LEI_14737 = LegalCitation(
    norma="Lei nº 14.737/2023",
    dispositivo="Art. 19-J, §§ 1º, 2º, 2º-A, 3º, 4º e 5º, da Lei nº 8.080/1990",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14737.htm",
    resumo=(
        "Garante à mulher acompanhante maior de idade em consultas, exames e procedimentos "
        "nos serviços públicos ou privados de saúde. Em sedação/rebaixamento sem acompanhante "
        "indicado, a unidade indica (preferencialmente profissional de saúde do sexo feminino, "
        "sem custo — § 2º), admitindo renúncia por escrito com no mínimo 24h de antecedência, "
        "após esclarecimento, assinada e arquivada em prontuário (§ 2º-A). Em centro cirúrgico "
        "ou UTI com restrições de segurança/saúde justificadas pelo corpo clínico, somente "
        "acompanhante profissional de saúde (§ 4º); em urgência/emergência, profissionais são "
        "autorizados a agir mesmo na ausência do acompanhante requerido (§ 5º)."
    ),
)

_CIT_LEI_14154 = LegalCitation(
    norma="Lei nº 14.154/2021",
    dispositivo="Art. 10, inciso III e §§ 1º, 2º, 3º e 4º, da Lei nº 8.069/1990 (ECA)",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14154.htm",
    resumo=(
        "Amplia de forma escalonada o rol de doenças rastreadas pelo Teste do Pezinho no SUS "
        "conforme etapas e cronograma do Ministério da Saúde (§§ 1º a 3º) e estabelece o dever "
        "de informação dos profissionais de saúde no pré-natal e no puerpério imediato sobre "
        "a importância do exame e eventuais diferenças entre o SUS e a rede privada (§ 4º)."
    ),
)

_CIT_LEI_12303 = LegalCitation(
    norma="Lei nº 12.303/2010",
    dispositivo="Art. 1º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2010/lei/l12303.htm",
    resumo=(
        "Torna obrigatória a realização gratuita do exame Emissões Otoacústicas Evocadas "
        "(Teste da Orelhinha) em todos os hospitais e maternidades."
    ),
)

_CIT_CORACAOZINHO = LegalCitation(
    norma="Portaria SCTIE/MS nº 20, de 10 de junho de 2014",
    dispositivo="Incorporação universal da oximetria de pulso (Teste do Coraçãozinho)",
    url_oficial=(
        "https://www.gov.br/saude/pt-br/centrais-de-conteudo/publicacoes/"
        "notas-tecnicas/2021/nota-tecnica-no-18-2021.pdf"
    ),
    resumo=(
        "Incorpora universalmente a oximetria de pulso (Teste do Coraçãozinho) na triagem "
        "neonatal do SUS, conforme orientações técnicas do Ministério da Saúde."
    ),
)

_CIT_OLHINHO = LegalCitation(
    norma="Diretrizes de Atenção à Saúde Ocular na Infância (Ministério da Saúde)",
    dispositivo="Teste do Reflexo Vermelho (TRV / Teste do Olhinho)",
    url_oficial="https://www.gov.br/saude/pt-br",
    resumo=(
        "Diretriz técnica do Ministério da Saúde para realização do Teste do Reflexo Vermelho "
        "(TRV / Teste do Olhinho) na triagem neonatal e acompanhamento infantil no SUS."
    ),
)

_CIT_LEI_13002 = LegalCitation(
    norma="Lei nº 13.002/2014",
    dispositivo="Art. 1º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2014/lei/l13002.htm",
    resumo=(
        "Torna obrigatória a realização do Protocolo de Avaliação do Frênulo da Língua em "
        "Bebês (Teste da Linguinha)."
    ),
)

_CIT_PRC_RAPS = LegalCitation(
    norma="Portaria de Consolidação GM/MS nº 3/2017",
    dispositivo=(
        "Anexo V — Rede de Atenção Psicossocial (RAPS; origem: Portaria GM/MS nº 3.088/2011)"
    ),
    url_oficial="https://www.gov.br/saude/pt-br/composicao/saes/desmad/raps",
    resumo=(
        "Institui a RAPS (origem: Portaria GM/MS nº 3.088/2011) e estabelece o funcionamento "
        "dos CAPS como serviços de porta aberta, sem necessidade de encaminhamento prévio."
    ),
)

_TESTES_NEONATAIS_GRATUITOS: tuple[str, ...] = (
    (
        "Teste do Pezinho ampliado (Lei nº 14.154/2021 — implementação escalonada conforme "
        "etapas do Ministério da Saúde e dever de informação no pré-natal e puerpério imediato)"
    ),
    "Teste da Orelhinha — Emissões Otoacústicas Evocadas (Lei nº 12.303/2010)",
    (
        "Teste do Olhinho — Teste do Reflexo Vermelho (Diretrizes de Atenção à Saúde Ocular "
        "na Infância do Ministério da Saúde)"
    ),
    (
        "Teste do Coraçãozinho — oximetria de pulso (Portaria SCTIE/MS nº 20, de 10 de junho "
        "de 2014)"
    ),
    "Teste da Linguinha — avaliação do frênulo lingual (Lei nº 13.002/2014)",
)

_PORTAS_ENTRADA_RAPS: dict[PublicoRaps, str] = {
    "adulto_geral": (
        "UBS e CAPS I / II / III (porta aberta — sem necessidade de encaminhamento prévio)"
    ),
    "crianca_adolescente": (
        "UBS e CAPS i (infantojuvenil — porta aberta, sem necessidade de encaminhamento prévio)"
    ),
    "alcool_outras_drogas": (
        "UBS e CAPS AD / CAPS AD III (porta aberta — sem necessidade de encaminhamento prévio)"
    ),
    "urgencia_crise": (
        "UPA 24h, SAMU 192, pronto-socorro geral e apoio emocional CVV 188 "
        "(24h, gratuito e sigiloso)"
    ),
}

_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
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


def _add_citation_unique(citacoes: list[LegalCitation], cit: LegalCitation) -> None:
    if all(existing.norma != cit.norma for existing in citacoes):
        citacoes.append(cit)


def _build_cit_lei_10216(prazo_mp_horas: int) -> LegalCitation:
    return LegalCitation(
        norma="Lei nº 10.216/2001",
        dispositivo="Arts. 4º, 6º, 7º, 8º (§§ 1º e 2º) e 9º",
        url_oficial="https://www.planalto.gov.br/ccivil_03/leis/leis_2001/l10216.htm",
        resumo=(
            "Dispõe sobre a proteção e os direitos das pessoas portadoras de transtornos mentais: "
            "a internação, em qualquer de suas modalidades, só é indicada quando os recursos "
            "extra-hospitalares se mostrarem insuficientes (art. 4º); exige laudo médico "
            "circunstanciado em todas as 3 modalidades (art. 6º); e prevê comunicação em até "
            f"{prazo_mp_horas} horas ao Ministério Público Estadual pelo responsável técnico na "
            "internação involuntária, inclusive quando da respectiva alta (art. 8º, § 1º)."
        ),
    )


def _build_cit_ouvsus(ouvidoria_tel: str) -> LegalCitation:
    return LegalCitation(
        norma="Lei nº 13.460/2017",
        dispositivo=f"Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque {ouvidoria_tel})",
        url_oficial=_URL_OUVSUS,
        resumo="Canal oficial de reclamação, acompanhamento e resposta ao usuário do SUS.",
    )


def _avaliar_gestante_neonatal(
    inp: AvaliarGestanteRapsInput,
    *,
    ouvidoria_tel: str,
    versao_parametros: str,
    provisional: bool,
) -> AvaliarGestanteRapsResult:
    status: StatusGestanteRaps = "direito_assegurado"
    direitos: list[str] = []
    testes: list[str] = []
    alertas: list[str] = []
    passos: list[str] = []
    citacoes: list[LegalCitation] = []
    ouvsus_incluido = False
    base_resumo: str

    if inp.etapa_gestacao == "pre_natal":
        direitos.extend(
            [
                "Acompanhamento pré-natal gratuito e contínuo na Atenção Primária (UBS) do SUS.",
                (
                    "Assistência psicológica à gestante, parturiente e puérpera indicada após "
                    "avaliação do profissional de saúde no pré-natal e no puerpério, com "
                    "encaminhamento conforme o prognóstico, além de ações educativas sobre saúde "
                    "mental (Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII)."
                ),
                (
                    "Direito a acompanhante maior de idade em consultas, exames e procedimentos "
                    "em serviços públicos ou privados, observadas as regras de sedação, "
                    "renúncia escrita com 24h, centro cirúrgico/UTI e urgência/emergência "
                    "(Lei nº 14.737/2023 — art. 19-J, §§ 1º a 5º)."
                ),
                (
                    "Direito ao conhecimento e à vinculação prévia à maternidade do parto e de "
                    "atendimento de intercorrência pré-natal, comprovadamente aptas conforme o "
                    "risco gestacional, inclusive no puerpério (Lei nº 11.634/2007, art. 1º, "
                    "I e II, §§ 1º e 2º)."
                ),
            ]
        )
        for cit in (_CIT_LEI_14721, _CIT_LEI_14737, _CIT_LEI_11634):
            _add_citation_unique(citacoes, cit)
        passos.extend(
            [
                (
                    "Mantenha o registro de consultas e exames na Caderneta da Gestante junto "
                    "à UBS de referência (sem expor dados pessoais em canais públicos)."
                ),
                (
                    "Solicite à equipe do pré-natal avaliação sobre necessidade de assistência "
                    "psicológica e orientações de saúde mental na gravidez e no puerpério "
                    "(Lei nº 14.721/2023 — ECA, art. 8º, § 11, e art. 10, VII)."
                ),
                (
                    "Informe à recepção o exercício do direito a acompanhante maior de idade "
                    "em consultas e exames (em sedação sem indicação prévia, a unidade designa "
                    "acompanhante, preferencialmente profissional de saúde do sexo feminino, "
                    "sem custo — Lei nº 14.737/2023, § 2º; renúncia escrita com 24h — § 2º-A; "
                    "restrições justificadas em centro cirúrgico/UTI — § 4º; urgência — § 5º)."
                ),
            ]
        )
        if not inp.maternidade_vinculada_informada:
            status = "atencao_ou_irregularidade"
            alertas.append(
                "Maternidade de referência não informada no pré-natal: a gestante tem direito "
                "legal ao conhecimento e à vinculação prévia à maternidade do parto e de "
                "atendimento de intercorrência pré-natal (Lei nº 11.634/2007, art. 1º, I e II)."
            )
            if not inp.houve_recusa_vaga_ou_acompanhante:
                passos.append(
                    "Peça a indicação formal da maternidade vinculada na UBS; se não houver "
                    f"resposta, registre manifestação na Ouvidoria municipal de saúde e no "
                    f"OuvSUS {ouvidoria_tel}."
                )
                ouvsus_incluido = True
            base_resumo = (
                "maternidade de referência ainda não informada no pré-natal. A vinculação "
                "prévia para o parto e intercorrências pré-natais é direito legal no SUS "
                "(Lei nº 11.634/2007, art. 1º, I e II)."
            )
        else:
            base_resumo = (
                "direitos assegurados no pré-natal do SUS: acompanhamento pré-natal, assistência "
                "psicológica indicada após avaliação profissional (Lei nº 14.721/2023), "
                "acompanhante maior de idade com as exceções legais (Lei nº 14.737/2023) e "
                "vinculação prévia à maternidade (Lei nº 11.634/2007)."
            )
    elif inp.etapa_gestacao == "vinculacao_maternidade":
        direitos.extend(
            [
                (
                    "Conhecimento e vinculação prévia à maternidade para o parto e para "
                    "atendimento de intercorrência pré-natal, comprovadamente aptas conforme "
                    "risco gestacional, inclusive no puerpério, com requisitos de transferência "
                    "segura na falta de aptidão técnica ou de pessoal (Lei nº 11.634/2007, "
                    "art. 1º, I e II, §§ 1º e 2º, e art. 2º)."
                ),
                (
                    "Organização da rede, vinculação territorial e visita prévia à maternidade "
                    "de referência conforme diretrizes da Rede Alyne (Portaria GM/MS nº "
                    "5.350/2024, que altera a PRC GM/MS nº 3/2017)."
                ),
                (
                    "Direito a acompanhante de livre escolha durante trabalho de parto, parto "
                    "e pós-parto imediato (10 dias após o parto, salvo intercorrências a critério "
                    "médico, com acomodação e principais refeições — Lei nº 11.108/2005 e "
                    "Portaria MS nº 2.418/2005, art. 1º, § 1º)."
                ),
            ]
        )
        for cit in (_CIT_LEI_11634, _CIT_REDE_ALYNE, _CIT_LEI_11108):
            _add_citation_unique(citacoes, cit)
        passos.extend(
            [
                (
                    "Solicite na UBS/pré-natal o registro formal da maternidade de referência "
                    "na Caderneta da Gestante."
                ),
                (
                    "Consulte a maternidade vinculada para agendar visita prévia conforme a "
                    "organização territorial da Rede Alyne (Portaria GM/MS nº 5.350/2024)."
                ),
            ]
        )
        if not inp.maternidade_vinculada_informada:
            status = "atencao_ou_irregularidade"
            alertas.append(
                "Maternidade de referência não informada: a gestante tem direito legal ao "
                "conhecimento e à vinculação prévia à maternidade do parto e de atendimento de "
                "intercorrência pré-natal (Lei nº 11.634/2007, art. 1º, I e II)."
            )
            if not inp.houve_recusa_vaga_ou_acompanhante:
                passos.append(
                    "Peça a indicação formal da maternidade vinculada na UBS; se não houver "
                    f"resposta, registre manifestação na Ouvidoria municipal de saúde e no "
                    f"OuvSUS {ouvidoria_tel}."
                )
                ouvsus_incluido = True
            base_resumo = (
                "maternidade de referência ainda não informada. A vinculação prévia para o "
                "parto e intercorrências pré-natais é direito legal no SUS (Lei nº 11.634/2007)."
            )
        else:
            base_resumo = (
                "vinculação prévia à maternidade para o parto e intercorrências pré-natais "
                "assegurada no SUS (Lei nº 11.634/2007), com visita prévia prevista na "
                "organização da Rede Alyne (Portaria GM/MS nº 5.350/2024)."
            )
    elif inp.etapa_gestacao == "parto_pos_parto":
        direitos.extend(
            [
                (
                    "Acompanhante de livre escolha durante todo o trabalho de parto, parto e "
                    "pós-parto imediato (10 dias após o parto, salvo intercorrências a critério "
                    "médico, com acomodação e principais refeições — Lei nº 11.108/2005 e "
                    "Portaria MS nº 2.418/2005, art. 1º, § 1º), independentemente de gênero ou "
                    "parentesco."
                ),
                (
                    "Assistência psicológica à gestante, parturiente e puérpera indicada após "
                    "avaliação do profissional de saúde no pré-natal e no puerpério, com "
                    "encaminhamento conforme o prognóstico (Lei nº 14.721/2023 — ECA, art. 8º, "
                    "§ 11, e art. 10, VII)."
                ),
                (
                    "Acompanhante maior de idade em exames e procedimentos correlatos nos serviços "
                    "públicos ou privados, observadas as exceções legais de sedação (§ 2º), "
                    "renúncia escrita com 24h (§ 2º-A), centro cirúrgico/UTI com restrição "
                    "justificada (§ 4º) e urgência/emergência (§ 5º) (Lei nº 14.737/2023)."
                ),
            ]
        )
        for cit in (_CIT_LEI_11108, _CIT_LEI_14721, _CIT_LEI_14737):
            _add_citation_unique(citacoes, cit)
        passos.extend(
            [
                (
                    "Informe à maternidade a escolha do acompanhante para o trabalho de parto, "
                    "parto e pós-parto imediato."
                ),
                (
                    "Solicite à equipe da unidade avaliação quanto à assistência psicológica no "
                    "pós-parto e esclarecimentos sobre saúde mental (Lei nº 14.721/2023)."
                ),
            ]
        )
        if not inp.maternidade_vinculada_informada:
            alertas.append(
                "Observação: a indicação maternidade_vinculada_informada=False refere-se às "
                "etapas de pré-natal e vinculação prévia (Lei nº 11.634/2007, art. 1º, I e II); "
                "no parto e pós-parto, caso haja falta de aptidão técnica ou de pessoal, devem "
                "ser cumpridos os requisitos de transferência segura (art. 2º)."
            )
            _add_citation_unique(citacoes, _CIT_LEI_11634)
        base_resumo = (
            "direitos assegurados no parto e pós-parto: acompanhante de livre escolha por 10 "
            "dias no pós-parto imediato (Lei nº 11.108/2005 e Portaria MS nº 2.418/2005), "
            "assistência psicológica indicada após avaliação profissional (Lei nº 14.721/2023) "
            "e regras de acompanhante em procedimentos correlatos (Lei nº 14.737/2023)."
        )
    else:
        testes.extend(_TESTES_NEONATAIS_GRATUITOS)
        direitos.extend(
            [
                (
                    "Realização gratuita dos 5 testes de triagem neonatal no SUS: Pezinho ampliado "
                    "(Lei nº 14.154/2021), Orelhinha (Lei nº 12.303/2010), Olhinho (Diretrizes "
                    "do MS), Coraçãozinho (Portaria SCTIE/MS nº 20/2014) e Linguinha "
                    "(Lei nº 13.002/2014)."
                ),
                (
                    "Dever de informação dos profissionais de saúde no pré-natal e puerpério "
                    "imediato sobre a importância do Teste do Pezinho e eventuais diferenças "
                    "entre SUS e rede privada (Lei nº 14.154/2021 — ECA, art. 10, § 4º)."
                ),
                (
                    "Continuidade da assistência psicológica materna no puerpério quando indicada "
                    "após avaliação do profissional de saúde (Lei nº 14.721/2023 — ECA, art. 8º, "
                    "§ 11, e art. 10, VII)."
                ),
            ]
        )
        for cit in (
            _CIT_LEI_14154,
            _CIT_LEI_12303,
            _CIT_OLHINHO,
            _CIT_CORACAOZINHO,
            _CIT_LEI_13002,
            _CIT_LEI_14721,
        ):
            _add_citation_unique(citacoes, cit)
        passos.extend(
            [
                (
                    "Confira na maternidade ou na UBS de referência a realização e o registro dos "
                    "5 testes gratuitos na Caderneta da Criança."
                ),
                (
                    "Confirme com a equipe de saúde o fluxo de coleta e retirada de resultados do "
                    "Teste do Pezinho e demais exames neonatais."
                ),
            ]
        )
        if not inp.maternidade_vinculada_informada:
            alertas.append(
                "Observação: a indicação maternidade_vinculada_informada=False aplica-se às "
                "etapas de pré-natal e vinculação prévia, não alterando a avaliação da triagem "
                "neonatal."
            )
        base_resumo = (
            "triagem neonatal gratuita assegurada no SUS com os 5 testes obrigatórios/protocolares:"
            " Pezinho ampliado (Lei nº 14.154/2021, escalonado e com dever de informação no § 4º), "
            "Orelhinha (Lei nº 12.303/2010), Olhinho (Diretrizes de Atenção à Saúde Ocular na "
            "Infância/MS), Coraçãozinho (Portaria SCTIE/MS nº 20/2014) e Linguinha "
            "(Lei nº 13.002/2014)."
        )

    if inp.houve_recusa_vaga_ou_acompanhante:
        status = "atencao_ou_irregularidade"
        if inp.etapa_gestacao == "pre_natal":
            alertas.append(
                "RECUSA IRREGULAR NO PRÉ-NATAL: a negativa de acompanhante maior de idade em "
                "consultas, exames ou procedimentos (Lei nº 14.737/2023) ou de vinculação prévia "
                "à maternidade de referência (Lei nº 11.634/2007) viola direitos garantidos."
            )
            prefixo_recusa = "Atenção — possível irregularidade por recusa no pré-natal: "
            alvo_garantia = "do direito a acompanhante ou da vinculação prévia à maternidade"
        elif inp.etapa_gestacao == "vinculacao_maternidade":
            alertas.append(
                "RECUSA IRREGULAR NA VINCULAÇÃO À MATERNIDADE: a negativa de vinculação prévia "
                "ou de vaga em maternidade apta ao risco gestacional (Lei nº 11.634/2007) ou do "
                "direito a acompanhante previsto para o parto e pós-parto (Lei nº 11.108/2005) "
                "viola direitos garantidos."
            )
            prefixo_recusa = (
                "Atenção — possível irregularidade por recusa de vaga ou acompanhante: "
            )
            alvo_garantia = "da vaga em maternidade vinculada ou do direito a acompanhante"
        elif inp.etapa_gestacao == "parto_pos_parto":
            _add_citation_unique(citacoes, _CIT_LEI_11634)
            alertas.append(
                "RECUSA IRREGULAR NO PARTO OU PÓS-PARTO: a negativa de vaga/transferência segura "
                "em maternidade apta (Lei nº 11.634/2007), de acompanhante de livre escolha no "
                "parto e pós-parto imediato (Lei nº 11.108/2005) ou de acompanhante em "
                "procedimentos correlatos fora das exceções legais justificadas "
                "(Lei nº 14.737/2023) viola direitos garantidos."
            )
            prefixo_recusa = (
                "Atenção — possível irregularidade por recusa de vaga ou acompanhante: "
            )
            alvo_garantia = "da vaga/transferência segura ou do direito a acompanhante"
        else:
            alertas.append(
                "RECUSA IRREGULAR NA TRIAGEM NEONATAL: a negativa de realização gratuita dos "
                "testes de triagem neonatal obrigatórios e protocolares no SUS "
                "(Leis nº 14.154/2021, nº 12.303/2010 e nº 13.002/2014; "
                "Portaria SCTIE/MS nº 20/2014) viola direitos assegurados ao recém-nascido."
            )
            prefixo_recusa = "Atenção — possível irregularidade por recusa na triagem neonatal: "
            alvo_garantia = "da realização gratuita dos testes de triagem neonatal"

        passos.append(
            "Solicite a recusa ou justificativa formal por escrito, com identificação do "
            "setor, data e hora (sem expor dados pessoais em canais públicos)."
        )
        if not ouvsus_incluido:
            passos.append(
                f"Registre reclamação no Disque Saúde / OuvSUS {ouvidoria_tel} e na Ouvidoria "
                "da unidade ou Secretaria de Saúde."
            )
            ouvsus_incluido = True
        passos.extend(
            [
                (
                    "Acione a Defensoria Pública (DPE/DPU) ou o Ministério Público para garantia "
                    f"imediata {alvo_garantia}."
                ),
                (
                    "Se houver plano de saúde privado envolvido, registre também NIP na ANS pelo "
                    "telefone 0800 701 9656."
                ),
            ]
        )
        resumo = f"{prefixo_recusa}{base_resumo}"
    elif status == "atencao_ou_irregularidade":
        resumo = f"Atenção: {base_resumo}"
    else:
        resumo = base_resumo[0].upper() + base_resumo[1:]

    if ouvsus_incluido:
        _add_citation_unique(citacoes, _build_cit_ouvsus(ouvidoria_tel))

    return AvaliarGestanteRapsResult(
        modo="gestante_parto_neonatal",
        status=status,
        porta_entrada_recomendada=None,
        exige_encaminhamento_previo=None,
        prazo_comunicacao_mp_horas=None,
        prazo_mp_excedido=None,
        direitos_garantidos=direitos,
        testes_neonatais_gratuitos=testes,
        alertas=alertas,
        passos_praticos=passos,
        resumo=resumo,
        citacoes=citacoes,
        versao_parametros=versao_parametros,
        provisional=provisional,
    )


def _avaliar_raps(
    inp: AvaliarGestanteRapsInput,
    *,
    prazo_mp_horas_cfg: int,
    ouvidoria_tel: str,
    versao_parametros: str,
    provisional: bool,
) -> AvaliarGestanteRapsResult:
    porta = _PORTAS_ENTRADA_RAPS[inp.publico_raps]
    status: StatusGestanteRaps = "direito_assegurado"
    direitos: list[str] = [
        (
            "Acesso aos serviços da RAPS (UBS e CAPS) em regime de porta aberta, sem necessidade "
            "de encaminhamento prévio (Portaria de Consolidação GM/MS nº 3/2017, Anexo V; origem: "
            "Portaria GM/MS nº 3.088/2011)."
        ),
        (
            "A internação psiquiátrica, em qualquer de suas modalidades, só será indicada quando "
            "os recursos extra-hospitalares se mostrarem insuficientes (Lei nº 10.216/2001, "
            "art. 4º)."
        ),
        (
            "Atenção em saúde mental orientada ao cuidado em liberdade, ao sigilo e ao respeito "
            "à dignidade da pessoa (Lei nº 10.216/2001)."
        ),
    ]
    alertas: list[str] = []
    passos: list[str] = []
    ouvsus_incluido = False

    prazo_mp_horas: int | None = None
    prazo_mp_excedido: bool | None = None

    if inp.modalidade_internacao == "involuntaria":
        prazo_mp_horas = prazo_mp_horas_cfg
        prazo_mp_excedido = (
            not inp.comunicacao_mp_realizada
            and inp.horas_desde_internacao_involuntaria > prazo_mp_horas_cfg
        )

    if inp.publico_raps == "urgencia_crise":
        alertas.append(
            "Em urgência ou crise imediata, acione apoio agora: CVV 188 (apoio emocional 24h, "
            "gratuito e sigiloso), SAMU 192 ou Corpo de Bombeiros 193."
        )
        passos.append(
            "Apoio imediato e gratuito 24h: ligue CVV 188 (apoio emocional sigiloso), SAMU 192 "
            "(emergência médica) ou Corpo de Bombeiros 193 (resgate)."
        )

    if prazo_mp_excedido:
        passos.append(
            "URGENTE — prazo legal excedido: acione imediatamente o Ministério Público Estadual, "
            f"a Defensoria Pública (DPE/DPU) e registre manifestação no OuvSUS {ouvidoria_tel} "
            f"informando o descumprimento do prazo de {prazo_mp_horas_cfg} horas."
        )
        ouvsus_incluido = True

    passos.append(f"Porta de entrada recomendada (sem encaminhamento prévio): {porta}.")

    if inp.publico_raps != "urgencia_crise":
        passos.append(
            "Em caso de urgência ou crise aguda, acione imediatamente CVV 188 (24h, gratuito e "
            "sigiloso), SAMU 192 ou Corpo de Bombeiros 193."
        )

    if inp.unidade_exigiu_encaminhamento_caps:
        status = "atencao_ou_irregularidade"
        alertas.append(
            "Exigência indevida de encaminhamento: na Rede de Atenção Psicossocial (RAPS), os "
            "CAPS operam em regime de porta aberta, sem necessidade de encaminhamento prévio "
            "(Portaria de Consolidação GM/MS nº 3/2017, Anexo V; origem: Portaria GM/MS nº "
            "3.088/2011)."
        )
        if ouvsus_incluido:
            passos.append(
                "Solicite registro formal por escrito caso o atendimento em CAPS seja condicionado "
                "a encaminhamento prévio e apresente também à Ouvidoria municipal de saúde."
            )
        else:
            passos.append(
                "Solicite registro formal por escrito caso o atendimento em CAPS seja condicionado "
                f"a encaminhamento prévio e registre manifestação no OuvSUS {ouvidoria_tel} ou na "
                "Ouvidoria municipal de saúde."
            )
            ouvsus_incluido = True

    if inp.modalidade_internacao == "voluntaria":
        direitos.extend(
            [
                (
                    "Internação voluntária exige laudo médico circunstanciado caracterizando os "
                    "motivos (Lei nº 10.216/2001, art. 6º)."
                ),
                (
                    "Internação voluntária exige declaração assinada pela pessoa no ato de "
                    "admissão e termina por solicitação escrita do paciente ou por determinação "
                    "do médico assistente (Lei nº 10.216/2001, art. 7º)."
                ),
            ]
        )
    elif inp.modalidade_internacao == "involuntaria":
        direitos.extend(
            [
                (
                    "Internação involuntária exige laudo médico circunstanciado caracterizando "
                    "os motivos (Lei nº 10.216/2001, art. 6º)."
                ),
                (
                    "Comunicação obrigatória pelo responsável técnico do estabelecimento ao "
                    f"Ministério Público Estadual em até {prazo_mp_horas_cfg} horas, inclusive "
                    "quando da respectiva alta (Lei nº 10.216/2001, art. 8º, § 1º)."
                ),
                (
                    "O término da internação involuntária ocorre por solicitação escrita do "
                    "familiar/responsável legal ou por determinação do especialista responsável "
                    "pelo tratamento (art. 8º, § 2º)."
                ),
            ]
        )
        if prazo_mp_excedido:
            status = "prazo_excedido"
            alertas.append(
                f"PRAZO EXCEDIDO (Lei nº 10.216/2001, art. 8º, § 1º): já se passaram "
                f"{inp.horas_desde_internacao_involuntaria} horas desde a internação "
                "involuntária sem confirmação de comunicação ao Ministério Público Estadual "
                f"(prazo máximo: {prazo_mp_horas_cfg} horas)."
            )
        elif inp.comunicacao_mp_realizada:
            passos.append(
                "Solicite comprovante ou protocolo da comunicação realizada ao Ministério "
                "Público Estadual (sem expor dados pessoais em canais públicos)."
            )
        else:
            restantes = prazo_mp_horas_cfg - inp.horas_desde_internacao_involuntaria
            passos.append(
                f"Acompanhamento de prazo: restam {restantes} hora(s) dentro do limite legal de "
                f"{prazo_mp_horas_cfg}h para o responsável técnico comunicar a internação "
                "involuntária ao Ministério Público Estadual (art. 8º, § 1º)."
            )
    elif inp.modalidade_internacao == "compulsoria":
        direitos.extend(
            [
                (
                    "Internação compulsória exige laudo médico circunstanciado caracterizando os "
                    "motivos (Lei nº 10.216/2001, art. 6º)."
                ),
                (
                    "Internação compulsória é determinada pelo juiz competente, que levará em "
                    "conta as condições de segurança do estabelecimento, quanto à salvaguarda do "
                    "paciente, dos demais internados e funcionários (Lei nº 10.216/2001, art. 9º)."
                ),
            ]
        )
        passos.append(
            "Acompanhe os atos processuais com apoio de advogado ou da Defensoria Pública "
            "(DPE/DPU)."
        )

    if inp.modalidade_internacao != "involuntaria" and (
        inp.horas_desde_internacao_involuntaria > 0 or inp.comunicacao_mp_realizada
    ):
        alertas.append(
            "Observação: o prazo legal de comunicação ao Ministério Público Estadual "
            f"({prazo_mp_horas_cfg}h — Lei nº 10.216/2001, art. 8º, § 1º) aplica-se apenas à "
            f"modalidade 'involuntaria'; na modalidade '{inp.modalidade_internacao}', as horas "
            "informadas e o status de comunicação ao MP não configuram descumprimento desse prazo."
        )

    if not ouvsus_incluido:
        passos.append(
            "Para informações, elogios ou reclamações sobre a rede pública, utilize o Disque "
            f"Saúde / OuvSUS {ouvidoria_tel}."
        )
        ouvsus_incluido = True

    if prazo_mp_excedido:
        resumo = (
            f"Prazo legal de {prazo_mp_horas_cfg}h excedido "
            f"({inp.horas_desde_internacao_involuntaria}h) para comunicação da internação "
            "involuntária ao Ministério Público Estadual (Lei nº 10.216/2001, art. 8º, § 1º). "
            f"Porta de entrada RAPS: {porta}."
        )
    elif inp.unidade_exigiu_encaminhamento_caps:
        resumo = (
            "Atenção: exigência indevida de encaminhamento prévio. Na RAPS, o atendimento é "
            f"porta aberta. Porta de entrada: {porta}."
        )
    elif inp.modalidade_internacao == "involuntaria":
        resumo = (
            "Internação involuntária exige laudo médico circunstanciado (art. 6º) e comunicação "
            f"ao Ministério Público Estadual em até {prazo_mp_horas_cfg}h, inclusive na alta "
            f"(Lei nº 10.216/2001, art. 8º, § 1º). Porta de entrada RAPS: {porta}."
        )
    elif inp.modalidade_internacao == "compulsoria":
        resumo = (
            "Internação compulsória exige laudo médico circunstanciado (art. 6º) e é determinada "
            "pelo juiz competente, consideradas as condições de segurança do estabelecimento "
            f"(Lei nº 10.216/2001, art. 9º). Porta de entrada RAPS: {porta}."
        )
    elif inp.modalidade_internacao == "voluntaria":
        resumo = (
            "Internação voluntária exige laudo médico circunstanciado (art. 6º), declaração "
            "assinada e termina por solicitação escrita do paciente ou determinação do médico "
            f"assistente (Lei nº 10.216/2001, art. 7º). Porta de entrada RAPS: {porta}."
        )
    else:
        resumo = f"Roteador RAPS (sem triagem clínica): porta de entrada recomendada — {porta}."

    citacoes = [
        _CIT_PRC_RAPS,
        _build_cit_lei_10216(prazo_mp_horas_cfg),
        _build_cit_ouvsus(ouvidoria_tel),
    ]

    return AvaliarGestanteRapsResult(
        modo="saude_mental_raps",
        status=status,
        porta_entrada_recomendada=porta,
        exige_encaminhamento_previo=False,
        prazo_comunicacao_mp_horas=prazo_mp_horas,
        prazo_mp_excedido=prazo_mp_excedido,
        direitos_garantidos=direitos,
        testes_neonatais_gratuitos=[],
        alertas=alertas,
        passos_praticos=passos,
        resumo=resumo,
        citacoes=citacoes,
        versao_parametros=versao_parametros,
        provisional=provisional,
    )


def avaliar_gestante_e_raps(
    inp: AvaliarGestanteRapsInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> AvaliarGestanteRapsResult:
    """Avalia direitos da gestante/neonatal no SUS e orienta porta de entrada na RAPS."""
    _validate_reference_date(reference_date)
    params = load_params(competencia, reference_date=reference_date)
    prazo_mp_horas = params.gestante_raps.prazo_comunicacao_mp_horas
    ouvidoria_tel = params.falta_sus.ouvidoria_sus_telefone.strip()
    if (
        isinstance(prazo_mp_horas, bool)
        or not isinstance(prazo_mp_horas, int)
        or prazo_mp_horas <= 0
    ):
        raise ValueError("Parâmetro 'prazo_comunicacao_mp_horas' deve ser inteiro > 0.")
    if not ouvidoria_tel:
        raise ValueError("Parâmetro 'ouvidoria_sus_telefone' deve ser string não vazia.")

    if inp.modo == "saude_mental_raps":
        return _avaliar_raps(
            inp,
            prazo_mp_horas_cfg=prazo_mp_horas,
            ouvidoria_tel=ouvidoria_tel,
            versao_parametros=params.meta.version,
            provisional=params.meta.provisional,
        )
    return _avaliar_gestante_neonatal(
        inp,
        ouvidoria_tel=ouvidoria_tel,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = ["avaliar_gestante_e_raps"]
