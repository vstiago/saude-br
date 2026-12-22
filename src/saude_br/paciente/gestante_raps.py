"""Motor determinístico para direitos da gestante, parto, triagem neonatal e roteador RAPS."""

from __future__ import annotations

from saude_br.core.citations import LegalCitation
from saude_br.paciente.models import (
    AvaliarGestanteRapsInput,
    AvaliarGestanteRapsResult,
    PublicoRaps,
    StatusGestanteRaps,
)

_CIT_LEI_11634 = LegalCitation(
    norma="Lei nº 11.634/2007",
    dispositivo="Art. 1º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/lei/l11634.htm",
    resumo=(
        "Assegura à gestante assistida pelo SUS o direito ao conhecimento e à vinculação "
        "prévia à maternidade na qual será realizado o parto."
    ),
)

_CIT_LEI_11108 = LegalCitation(
    norma="Lei nº 11.108/2005",
    dispositivo="Art. 19-J da Lei nº 8.080/1990 e Portaria MS nº 2.418/2005",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11108.htm",
    resumo=(
        "Garante à gestante um acompanhante de sua livre escolha durante todo o trabalho "
        "de parto, parto e pós-parto imediato (10 dias, conforme Portaria MS nº 2.418/2005)."
    ),
)

_CIT_LEI_14721 = LegalCitation(
    norma="Lei nº 14.721/2023",
    dispositivo="Art. 8º, § 4º, da Lei nº 8.069/1990 (ECA)",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14721.htm",
    resumo=(
        "Assegura assistência psicológica à gestante, parturiente e puérpera no SUS "
        "durante o pré-natal, o parto e o pós-parto."
    ),
)

_CIT_LEI_14737 = LegalCitation(
    norma="Lei nº 14.737/2023",
    dispositivo="Art. 19-J da Lei nº 8.080/1990",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14737.htm",
    resumo=(
        "Garante à mulher acompanhante maior de idade em consultas, exames e procedimentos "
        "nos serviços públicos ou privados de saúde."
    ),
)

_CIT_LEI_14154 = LegalCitation(
    norma="Lei nº 14.154/2021",
    dispositivo="Art. 10, § 1º, do ECA (ampliação escalonada do Teste do Pezinho)",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14154.htm",
    resumo=(
        "Amplia o rol de doenças rastreadas pelo Teste do Pezinho no SUS de forma escalonada, "
        "conforme etapas e cronograma do Ministério da Saúde."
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
    dispositivo="Anexo V — Rede de Atenção Psicossocial (RAPS)",
    url_oficial="https://www.gov.br/saude/pt-br/composicao/saes/desmad/raps",
    resumo=(
        "Institui a RAPS e estabelece o funcionamento dos CAPS como serviços de porta aberta, "
        "sem necessidade de encaminhamento prévio."
    ),
)

_CIT_LEI_10216 = LegalCitation(
    norma="Lei nº 10.216/2001",
    dispositivo="Arts. 6º a 9º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/leis/leis_2001/l10216.htm",
    resumo=(
        "Dispõe sobre a proteção e os direitos das pessoas portadoras de transtornos mentais, "
        "exigindo laudo médico circunstanciado para internação e comunicação ao Ministério "
        "Público estadual em até 72 horas na modalidade involuntária."
    ),
)

_TESTES_NEONATAIS_GRATUITOS: tuple[str, ...] = (
    (
        "Teste do Pezinho ampliado (Lei nº 14.154/2021 — implementação escalonada conforme "
        "etapas do Ministério da Saúde)"
    ),
    "Teste da Orelhinha — Emissões Otoacústicas Evocadas (Lei nº 12.303/2010)",
    "Teste do Olhinho — reflexo vermelho (protocolos do Ministério da Saúde)",
    "Teste do Coraçãozinho — oximetria de pulso (protocolos do Ministério da Saúde)",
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

_PRAZO_MP_HORAS = 72


def _avaliar_gestante_neonatal(inp: AvaliarGestanteRapsInput) -> AvaliarGestanteRapsResult:
    status: StatusGestanteRaps = "direito_assegurado"
    direitos: list[str] = []
    testes: list[str] = []
    alertas: list[str] = []
    passos: list[str] = []
    citacoes: list[LegalCitation] = []
    base_resumo: str

    if inp.etapa_gestacao == "pre_natal":
        direitos.extend(
            [
                "Acompanhamento pré-natal gratuito e contínuo na Atenção Primária (UBS) do SUS.",
                (
                    "Assistência psicológica à gestante e puérpera no pré-natal, parto e "
                    "pós-parto (Lei nº 14.721/2023)."
                ),
                (
                    "Direito a acompanhante maior de idade em consultas, exames e procedimentos "
                    "em serviços públicos ou privados (Lei nº 14.737/2023)."
                ),
                (
                    "Direito ao conhecimento e à vinculação prévia à maternidade de referência "
                    "para o parto (Lei nº 11.634/2007)."
                ),
            ]
        )
        citacoes.extend([_CIT_LEI_14721, _CIT_LEI_14737, _CIT_LEI_11634])
        passos.extend(
            [
                (
                    "Mantenha o registro de consultas e exames na Caderneta da Gestante junto "
                    "à UBS de referência (sem expor dados pessoais em canais públicos)."
                ),
                (
                    "Caso deseje, solicite à equipe do pré-natal o acesso ao acompanhamento "
                    "psicológico previsto na Lei nº 14.721/2023."
                ),
                (
                    "Informe à recepção o exercício do direito a acompanhante maior de idade "
                    "em consultas e exames (a Lei nº 14.737/2023 dispensa aviso prévio)."
                ),
            ]
        )
        base_resumo = (
            "Direitos assegurados no pré-natal do SUS: acompanhamento pré-natal, assistência "
            "psicológica no pré-natal e puerpério (Lei nº 14.721/2023) e acompanhante maior "
            "de idade em consultas e exames (Lei nº 14.737/2023)."
        )
    elif inp.etapa_gestacao == "vinculacao_maternidade":
        direitos.extend(
            [
                (
                    "Vinculação prévia à maternidade de referência no SUS ('vaga sempre'), "
                    "garantindo conhecimento antecipado do local do parto (Lei nº 11.634/2007)."
                ),
                "Direito à visita antecipada à maternidade vinculada antes do parto.",
                (
                    "Direito a acompanhante de livre escolha durante trabalho de parto, parto "
                    "e pós-parto imediato (Lei nº 11.108/2005 e Portaria MS nº 2.418/2005)."
                ),
            ]
        )
        citacoes.extend([_CIT_LEI_11634, _CIT_LEI_11108])
        passos.extend(
            [
                (
                    "Solicite na UBS/pré-natal o registro formal da maternidade de referência "
                    "na Caderneta da Gestante."
                ),
                (
                    "Consulte a maternidade vinculada para agendar visita antecipada e conhecer "
                    "as rotinas de acolhimento e acesso."
                ),
            ]
        )
        if not inp.maternidade_vinculada_informada:
            status = "atencao_ou_irregularidade"
            alertas.append(
                "Maternidade de referência não informada: a gestante tem direito legal ao "
                "conhecimento e à vinculação prévia à maternidade onde será realizado o parto "
                "(Lei nº 11.634/2007)."
            )
            passos.append(
                "Peça a indicação formal da maternidade vinculada na UBS; se não houver resposta, "
                "registre manifestação na Ouvidoria municipal de saúde e no OuvSUS 136."
            )
            base_resumo = (
                "Atenção: maternidade de referência ainda não informada. A vinculação prévia "
                "('vaga sempre') é direito legal no SUS (Lei nº 11.634/2007)."
            )
        else:
            base_resumo = (
                "Vinculação prévia à maternidade assegurada no SUS ('vaga sempre'), com direito "
                "a visita antecipada (Lei nº 11.634/2007)."
            )
    elif inp.etapa_gestacao == "parto_pos_parto":
        direitos.extend(
            [
                (
                    "Acompanhante de livre escolha durante todo o trabalho de parto, parto e "
                    "pós-parto imediato (10 dias — Lei nº 11.108/2005 e Portaria MS nº 2.418/2005),"
                    " independentemente de gênero ou parentesco."
                ),
                (
                    "Assistência psicológica à gestante, parturiente e puérpera no pré-natal, "
                    "parto e pós-parto (Lei nº 14.721/2023)."
                ),
                (
                    "Acompanhante maior de idade em exames e procedimentos correlatos nos serviços "
                    "públicos ou privados (Lei nº 14.737/2023)."
                ),
            ]
        )
        citacoes.extend([_CIT_LEI_11108, _CIT_LEI_14721, _CIT_LEI_14737])
        passos.extend(
            [
                (
                    "Informe à maternidade a escolha do acompanhante para o trabalho de parto, "
                    "parto e pós-parto imediato."
                ),
                (
                    "Caso deseje, solicite à equipe da unidade acesso ao acompanhamento "
                    "psicológico no pós-parto (Lei nº 14.721/2023)."
                ),
            ]
        )
        base_resumo = (
            "Direitos assegurados no parto e pós-parto: acompanhante de livre escolha por até "
            "10 dias no pós-parto imediato (Lei nº 11.108/2005 e Portaria MS nº 2.418/2005) e "
            "assistência psicológica (Lei nº 14.721/2023)."
        )
    else:
        testes.extend(_TESTES_NEONATAIS_GRATUITOS)
        direitos.extend(
            [
                (
                    "Realização gratuita dos 5 testes de triagem neonatal no SUS: Pezinho ampliado,"
                    " Orelhinha, Olhinho, Coraçãozinho e Linguinha."
                ),
                (
                    "Continuidade da assistência psicológica materna no pós-parto/puerpério "
                    "(Lei nº 14.721/2023)."
                ),
            ]
        )
        citacoes.extend([_CIT_LEI_14154, _CIT_LEI_12303, _CIT_LEI_13002, _CIT_LEI_14721])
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
        base_resumo = (
            "Triagem neonatal gratuita assegurada no SUS com os 5 testes obrigatórios/protocolares:"
            " Pezinho ampliado (Lei nº 14.154/2021, escalonado), Orelhinha (Lei nº 12.303/2010), "
            "Olhinho, Coraçãozinho e Linguinha (Lei nº 13.002/2014)."
        )

    if inp.houve_recusa_vaga_ou_acompanhante:
        status = "atencao_ou_irregularidade"
        alertas.append(
            "RECUSA IRREGULAR: a negativa de vaga em maternidade vinculada (Lei nº 11.634/2007) "
            "ou de acompanhante legal (Leis nº 11.108/2005 e nº 14.737/2023) viola direitos "
            "garantidos."
        )
        passos.extend(
            [
                (
                    "Solicite a recusa ou justificativa formal por escrito, com identificação do "
                    "setor, data e hora (sem expor dados pessoais em canais públicos)."
                ),
                (
                    "Registre reclamação no Disque Saúde / OuvSUS 136 e na Ouvidoria da unidade "
                    "ou Secretaria de Saúde."
                ),
                (
                    "Acione a Defensoria Pública (DPE/DPU) ou o Ministério Público para garantia "
                    "imediata da vaga ou do direito a acompanhante."
                ),
                (
                    "Se houver plano de saúde privado envolvido, registre também NIP na ANS pelo "
                    "telefone 0800 701 9656."
                ),
            ]
        )
        resumo = (
            f"Atenção — possível irregularidade por recusa de vaga ou acompanhante: {base_resumo}"
        )
    else:
        resumo = base_resumo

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
    )


def _avaliar_raps(inp: AvaliarGestanteRapsInput) -> AvaliarGestanteRapsResult:
    porta = _PORTAS_ENTRADA_RAPS[inp.publico_raps]
    status: StatusGestanteRaps = "direito_assegurado"
    direitos: list[str] = [
        (
            "Acesso aos serviços da RAPS (UBS e CAPS) em regime de porta aberta, sem necessidade "
            "de encaminhamento prévio (Portaria de Consolidação GM/MS nº 3/2017, Anexo V)."
        ),
        (
            "Atenção em saúde mental orientada ao cuidado em liberdade, ao sigilo e ao respeito "
            "à dignidade da pessoa (Lei nº 10.216/2001)."
        ),
    ]
    alertas: list[str] = []
    passos: list[str] = []

    prazo_mp_horas: int | None = None
    prazo_mp_excedido: bool | None = None

    if inp.publico_raps == "urgencia_crise":
        alertas.append(
            "Em urgência ou crise imediata, acione apoio agora: CVV 188 (apoio emocional 24h, "
            "gratuito e sigiloso), SAMU 192 ou Corpo de Bombeiros 193."
        )
        passos.append(
            "Apoio imediato e gratuito 24h: ligue CVV 188 (apoio emocional sigiloso), SAMU 192 "
            "(emergência médica) ou Corpo de Bombeiros 193 (resgate)."
        )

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
            "(Portaria de Consolidação GM/MS nº 3/2017, Anexo V)."
        )
        passos.append(
            "Solicite registro formal por escrito caso o atendimento em CAPS seja condicionado a "
            "encaminhamento prévio e registre manifestação no OuvSUS 136 ou na Ouvidoria "
            "municipal de saúde."
        )

    if inp.modalidade_internacao == "voluntaria":
        direitos.extend(
            [
                (
                    "Internação voluntária exige consentimento expresso da pessoa, mediante termo "
                    "assinado no ato de admissão (Lei nº 10.216/2001, art. 7º)."
                ),
                (
                    "O término da internação voluntária ocorre por solicitação escrita da própria "
                    "pessoa internada ou por determinação do médico assistente (art. 7º, parágrafo "
                    "único)."
                ),
            ]
        )
    elif inp.modalidade_internacao == "involuntaria":
        prazo_mp_horas = _PRAZO_MP_HORAS
        prazo_mp_excedido = (
            not inp.comunicacao_mp_realizada
            and inp.horas_desde_internacao_involuntaria > _PRAZO_MP_HORAS
        )
        direitos.extend(
            [
                (
                    "Internação involuntária exige laudo médico circunstanciado caracterizando "
                    "os motivos (Lei nº 10.216/2001, art. 6º)."
                ),
                (
                    "Comunicação obrigatória pelo responsável técnico do estabelecimento ao "
                    "Ministério Público estadual no prazo máximo de 72 horas (art. 8º, § 1º), "
                    "bem como seu término."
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
                "involuntária sem confirmação de comunicação ao Ministério Público estadual "
                "(prazo máximo: 72 horas)."
            )
            passos.append(
                "Acione imediatamente o Ministério Público estadual, a Defensoria Pública "
                "(DPE/DPU) e registre manifestação no OuvSUS 136 informando o descumprimento "
                "do prazo de 72 horas."
            )
        elif inp.comunicacao_mp_realizada:
            passos.append(
                "Solicite comprovante ou protocolo da comunicação realizada ao Ministério "
                "Público estadual (sem expor dados pessoais em canais públicos)."
            )
        else:
            restantes = _PRAZO_MP_HORAS - inp.horas_desde_internacao_involuntaria
            passos.append(
                f"Acompanhamento de prazo: restam {restantes} hora(s) dentro do limite legal de "
                "72h para o responsável técnico comunicar a internação involuntária ao Ministério "
                "Público estadual (art. 8º, § 1º)."
            )
    elif inp.modalidade_internacao == "compulsoria":
        direitos.extend(
            [
                (
                    "Internação compulsória é determinada exclusivamente pela Justiça, mediante "
                    "laudo médico circunstanciado e observando a legislação vigente "
                    "(Lei nº 10.216/2001, art. 9º)."
                ),
                (
                    "A pessoa internada mantém todos os direitos à dignidade, ao sigilo e à "
                    "assistência integral, cabendo ao juiz competente zelar pelas condições de "
                    "segurança do estabelecimento."
                ),
            ]
        )
        passos.append(
            "Acompanhe os atos processuais com apoio de advogado ou da Defensoria Pública "
            "(DPE/DPU)."
        )

    passos.append(
        "Para informações, elogios ou reclamações sobre a rede pública, utilize o Disque Saúde / "
        "OuvSUS 136."
    )

    if prazo_mp_excedido:
        resumo = (
            f"Prazo legal de 72h excedido ({inp.horas_desde_internacao_involuntaria}h) para "
            "comunicação da internação involuntária ao Ministério Público estadual "
            f"(Lei nº 10.216/2001, art. 8º, § 1º). Porta de entrada RAPS: {porta}."
        )
    elif inp.unidade_exigiu_encaminhamento_caps:
        resumo = (
            "Atenção: exigência indevida de encaminhamento prévio. Na RAPS, o atendimento é "
            f"porta aberta. Porta de entrada: {porta}."
        )
    elif inp.modalidade_internacao == "involuntaria":
        resumo = (
            "Internação involuntária exige laudo médico circunstanciado e comunicação ao "
            "Ministério Público estadual em até 72h (Lei nº 10.216/2001, art. 8º, § 1º). "
            f"Porta de entrada RAPS: {porta}."
        )
    elif inp.modalidade_internacao == "compulsoria":
        resumo = (
            "Internação compulsória é determinada exclusivamente pela Justiça, com respeito à "
            f"dignidade da pessoa (Lei nº 10.216/2001, art. 9º). Porta de entrada RAPS: {porta}."
        )
    elif inp.modalidade_internacao == "voluntaria":
        resumo = (
            "Internação voluntária depende de consentimento expresso e termina a pedido escrito "
            "ou do médico assistente (Lei nº 10.216/2001, art. 7º). "
            f"Porta de entrada RAPS: {porta}."
        )
    else:
        resumo = f"Roteador RAPS (sem triagem clínica): porta de entrada recomendada — {porta}."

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
        citacoes=[_CIT_PRC_RAPS, _CIT_LEI_10216],
    )


def avaliar_gestante_e_raps(inp: AvaliarGestanteRapsInput) -> AvaliarGestanteRapsResult:
    """Avalia direitos da gestante/neonatal no SUS e orienta porta de entrada na RAPS."""
    if inp.modo == "saude_mental_raps":
        return _avaliar_raps(inp)
    return _avaliar_gestante_neonatal(inp)


__all__ = ["avaliar_gestante_e_raps"]
