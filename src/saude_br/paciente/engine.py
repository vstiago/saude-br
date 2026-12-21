"""Motor determinístico de Direitos do Paciente (Oncologia 30/60d e Direito a Acompanhante)."""

from __future__ import annotations

from datetime import timedelta

from saude_br.core.citations import AVISO_LEGAL_SAUDE, CANAIS_EMERGENCIA, LegalCitation
from saude_br.paciente.models import (
    DireitosPacienteInput,
    DireitosPacienteResult,
    PerfilAcompanhante,
    StatusDireitosPaciente,
)

_CIT_LEI_13896 = LegalCitation(
    norma="Lei nº 13.896/2019",
    dispositivo="Art. 2º, § 3º (altera Lei nº 12.732/2012)",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm",
    resumo=(
        "Prazo máximo de 30 dias corridos no SUS para realização de exames diagnósticos "
        "em casos de suspeita de neoplasia maligna."
    ),
)

_CIT_LEI_12732 = LegalCitation(
    norma="Lei nº 12.732/2012",
    dispositivo="Art. 2º",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
    resumo=(
        "Prazo máximo de 60 dias corridos no SUS para início do primeiro tratamento "
        "oncológico após confirmação diagnóstica em laudo patológico."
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

_CIT_LEI_11108 = LegalCitation(
    norma="Lei nº 11.108/2005",
    dispositivo="Art. 19-J da Lei nº 8.080/1990 e Portaria MS nº 2.418/2005",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11108.htm",
    resumo=(
        "Garante à gestante um acompanhante de sua livre escolha durante todo o trabalho "
        "de parto, parto e pós-parto imediato (10 dias, conforme Portaria MS nº 2.418/2005)."
    ),
)

_CIT_ECA = LegalCitation(
    norma="Lei nº 8.069/1990 (ECA)",
    dispositivo="Art. 12",
    url_oficial="https://www.planalto.gov.br/ccivil_03/leis/l8069.htm",
    resumo=(
        "Estabelecimentos de atenção à saúde devem proporcionar condições para permanência "
        "em tempo integral de um dos pais ou responsável na internação de criança ou adolescente."
    ),
)

_CIT_IDOSO = LegalCitation(
    norma="Lei nº 10.741/2003 (Estatuto da Pessoa Idosa)",
    dispositivo="Art. 16",
    url_oficial="https://www.planalto.gov.br/ccivil_03/leis/2003/l10.741.htm",
    resumo=(
        "À pessoa idosa internada ou em observação é assegurado o direito a acompanhante, "
        "salvo impossibilidade clínica segundo o critério médico devidamente justificado."
    ),
)

_CIT_LBI = LegalCitation(
    norma="Lei nº 13.146/2015 (LBI)",
    dispositivo="Art. 22",
    url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2015/lei/l13146.htm",
    resumo=(
        "À pessoa com deficiência internada ou em observação é assegurado acompanhante ou "
        "atendente pessoal, com justificativa escrita em caso de impedimento clínico."
    ),
)

_COMPANION_SPECS: dict[PerfilAcompanhante, tuple[LegalCitation, str, list[str]]] = {
    "mulher_lei_14737": (
        _CIT_LEI_14737,
        (
            "Direito garantido à mulher a acompanhante maior de idade, de livre escolha, "
            "em consultas, exames e procedimentos realizados em serviços públicos ou privados, "
            "independentemente de notificação prévia."
        ),
        [
            "Em casos de sedação ou rebaixamento do nível de consciência, se a paciente não "
            "indicar acompanhante, a unidade deve designar profissional de saúde, "
            "preferencialmente do sexo feminino (renúncia apenas expressa por escrito com "
            "antecedência mínima de 24h, nos termos do art. 19-J, § 2º-A).",
            "Em centro cirúrgico ou UTI com restrição sanitária/de segurança, apenas "
            "profissional de saúde pode acompanhar.",
            "Em urgência e emergência, a defesa da vida prevalece sobre a espera pelo "
            "acompanhante.",
        ],
    ),
    "gestante_parto_lei_11108": (
        _CIT_LEI_11108,
        (
            "Direito garantido à gestante a um acompanhante de livre escolha durante todo o "
            "trabalho de parto, parto e pós-parto imediato (10 dias conforme Portaria MS "
            "nº 2.418/2005)."
        ),
        [
            "A escolha do acompanhante cabe exclusivamente à gestante (independentemente "
            "de gênero ou grau de parentesco).",
        ],
    ),
    "crianca_adolescente_eca": (
        _CIT_ECA,
        (
            "Direito garantido à permanência em tempo integral de um dos pais ou responsável "
            "durante internação de criança ou adolescente."
        ),
        [
            "Eventual restrição em setores de isolamento deve ser justificada tecnicamente "
            "pela equipe, garantindo alternativas seguras de acompanhamento.",
        ],
    ),
    "pessoa_idosa_60_mais": (
        _CIT_IDOSO,
        (
            "Direito garantido à pessoa idosa (60+) internada ou em observação a "
            "acompanhante em tempo integral."
        ),
        [
            "Somente pode ser restringido segundo o critério médico, por impossibilidade "
            "clínica devidamente justificada por escrito pelo profissional responsável.",
        ],
    ),
    "pessoa_com_deficiencia_lbi": (
        _CIT_LBI,
        (
            "Direito garantido à pessoa com deficiência internada ou em observação a "
            "acompanhante ou atendente pessoal."
        ),
        [
            "Na impossibilidade de permanência, o órgão ou instituição deve justificar "
            "por escrito e adotar condições adequadas de acessibilidade.",
        ],
    ),
}


def _avaliar_oncologia(inp: DireitosPacienteInput) -> DireitosPacienteResult:
    if inp.etapa_oncologia == "suspeita_diagnostico_30d":
        prazo = 30
        cit = _CIT_LEI_13896
        etapa_label = "realização dos exames diagnósticos (suspeita de câncer)"
    else:
        prazo = 60
        cit = _CIT_LEI_12732
        etapa_label = "início do primeiro tratamento oncológico após laudo"

    saldo = prazo - inp.dias_corridos_espera
    data_limite = (
        (inp.data_solicitacao_ou_laudo + timedelta(days=prazo)).isoformat()
        if inp.data_solicitacao_ou_laudo is not None
        else None
    )
    excedido = inp.dias_corridos_espera > prazo
    status: StatusDireitosPaciente = "prazo_excedido" if excedido else "direito_assegurado"

    passos = [
        "Solicite protocolo formal por escrito na unidade/central de regulação com data "
        "da solicitação ou do laudo.",
        "Registre manifestação na Ouvidoria da Secretaria de Saúde (municipal ou estadual) "
        "e no Disque Saúde / OuvSUS 136.",
    ]
    if inp.rede_atendimento == "plano_saude":
        passos.append(
            "Para plano de saúde privado, acione a operadora com protocolo e, em caso de "
            "atraso ou negativa, registre NIP na ANS pelo 0800 701 9656."
        )
    if excedido:
        passos.extend(
            [
                "Guarde encaminhamentos, exames e protocolos (sem expor dados em redes públicas).",
                "Em caso de descumprimento persistente, procure Defensoria Pública (DPE/DPU) "
                "ou Ministério Público para garantia administrativa ou judicial da vaga.",
            ]
        )

    excecoes: list[str] = []
    if inp.rede_atendimento == "plano_saude":
        excecoes.append(
            "As Leis 12.732/2012 e 13.896/2019 disciplinam diretamente o SUS; em planos "
            "privados aplicam-se complementarmente os prazos máximos da RN 566/2022 da ANS."
        )

    if excedido:
        resumo = (
            f"Prazo legal de {prazo} dias corridos excedido em {abs(saldo)} dia(s) para "
            f"{etapa_label} ({cit.norma})."
        )
    else:
        resumo = (
            f"Dentro do prazo legal de {prazo} dias corridos para {etapa_label}: "
            f"restam {saldo} dia(s) ({cit.norma})."
        )

    return DireitosPacienteResult(
        modo="oncologia_30_60",
        status=status,
        prazo_legal_dias=prazo,
        dias_restantes_ou_excedidos=saldo,
        data_limite_iso=data_limite,
        excecoes_legais=excecoes,
        passos_praticos=passos,
        resumo=resumo,
        citacoes=[cit],
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def _avaliar_acompanhante(inp: DireitosPacienteInput) -> DireitosPacienteResult:
    cit, base_resumo, excecoes = _COMPANION_SPECS[inp.perfil_acompanhante]
    excecoes_out = list(excecoes)
    restricao_valida = (
        inp.perfil_acompanhante == "mulher_lei_14737" and inp.ambiente_restrito_centro_cirurgico_uti
    )

    if inp.ambiente_restrito_centro_cirurgico_uti and not restricao_valida:
        excecoes_out.insert(
            0,
            "Observação: a exceção sanitária expressa de centro cirúrgico/UTI do art. 19-J, "
            "§ 2º, aplica-se diretamente à Lei nº 14.737/2023; para os demais perfis, eventual "
            "restrição exige justificativa clínica formal por escrito.",
        )

    if restricao_valida:
        status: StatusDireitosPaciente = "atencao_excecao_tecnica"
        garantido = False
        resumo = (
            f"Atenção à exceção sanitária ({cit.norma}): em centro cirúrgico ou UTI com "
            "restrição de segurança à saúde, o acompanhamento é restrito a profissional de saúde."
        )
    elif inp.houve_recusa_unidade:
        status = "recusa_irregular"
        garantido = True
        resumo = (
            f"Possível recusa irregular ({cit.norma}): {base_resumo} "
            "Exija justificativa formal por escrito."
        )
    else:
        status = "direito_assegurado"
        garantido = True
        resumo = f"{base_resumo} ({cit.norma})."

    if inp.perfil_acompanhante == "mulher_lei_14737" and inp.envolve_sedacao_ou_rebaixamento:
        excecoes_out.insert(
            0,
            "ATENÇÃO (sedação/rebaixamento de consciência): na falta de indicação pela "
            "paciente, a unidade deve designar profissional de saúde, preferencialmente do "
            "sexo feminino (renúncia somente por escrito com 24h de antecedência, § 2º-A).",
        )

    passos = [
        "Informe à recepção o exercício do direito legal ao acompanhante "
        "(acompanhante maior de idade quando exigido; a Lei nº 14.737/2023 dispensa aviso prévio).",
    ]
    if inp.houve_recusa_unidade and not restricao_valida:
        passos.extend(
            [
                "Peça a negativa ou justificativa técnica por escrito, com nome do setor "
                "e data/hora (sem compartilhar dados clínicos em canais públicos).",
                (
                    "Registre reclamação na Ouvidoria da unidade e no Disque Saúde / OuvSUS 136."
                    if inp.tipo_servico == "sus_publico"
                    else "Registre reclamação na Ouvidoria do serviço/operadora, Disque ANS "
                    "0800 701 9656 ou Procon local."
                ),
                "Se persistir o impedimento, acione Defensoria Pública ou Ministério Público.",
            ]
        )

    return DireitosPacienteResult(
        modo="direito_acompanhante",
        status=status,
        direito_acompanhante_garantido=garantido,
        excecoes_legais=excecoes_out,
        passos_praticos=passos,
        resumo=resumo,
        citacoes=[cit],
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def avaliar_direitos_paciente(inp: DireitosPacienteInput) -> DireitosPacienteResult:
    """Avalia prazos oncológicos (30/60 dias) e direito legal a acompanhante (Zero-PII)."""
    if inp.modo == "direito_acompanhante":
        return _avaliar_acompanhante(inp)
    return _avaliar_oncologia(inp)


__all__ = ["avaliar_direitos_paciente"]
