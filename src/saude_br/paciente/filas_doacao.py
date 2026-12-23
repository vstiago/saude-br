"""Motores determinísticos para filas de regulação SUS e direitos de doação (WBS 7.4)."""

from __future__ import annotations

from datetime import timedelta

from saude_br.core.citations import AVISO_LEGAL_SAUDE, CANAIS_EMERGENCIA, ActionStep, LegalCitation
from saude_br.core.params import load_params
from saude_br.paciente.models import (
    AlertaOncologiaSus,
    DireitosTrabalhistasDoacaoResult,
    DoacaoSangueMedulaInput,
    DoacaoSangueMedulaResult,
    EnquadramentoEtariaRedome,
    EnquadramentoEtariaSangue,
    FilaRegulacaoSusInput,
    FilaRegulacaoSusResult,
    MedulaRedomeResult,
    SangueAdministrativoResult,
    StatusPrazoRegulacao,
    _parse_strict_calendar_date,
)

_AVISO_ZERO_PII_FILAS = (
    "Política Zero-PII: não informe nome, CPF, CNS, RG, telefone, e-mail, número de protocolo "
    "da fila ou qualquer dado clínico. Todo o cálculo de prazos é puramente administrativo."
)

_AVISO_NAO_MEDICO_FILAS = (
    "Orientação estritamente administrativa sobre transparência e prazos legais de resposta "
    "(LAI, OuvSUS 136 e PMAE). Não constitui diagnóstico, triagem de sintomas ou priorização "
    "clínica de fila; em urgência ou emergência médica, procure atendimento imediato ou ligue 192."
)

_AVISO_ZERO_PII_DOACAO = (
    "Política Zero-PII: nenhum dado pessoal identificável ou histórico clínico é coletado, "
    "processado ou armazenado. A data da última doação serve apenas para aritmética local de "
    "intervalo administrativo."
)

_AVISO_NAO_MEDICO_DOACAO = (
    "ZERO triagem clínica: este módulo exibe apenas parâmetros administrativos objetivos "
    "(faixa etária, intervalos mínimos, limites anuais e direitos trabalhistas/REDOME). "
    "Ele NÃO avalia aptidão médica para doação; confirme sempre elegibilidade clínica e "
    "critérios vigentes na triagem presencial do hemocentro."
)

_NOTA_ADI_5543 = (
    "STF ADI 5.543 (maio/2020): a triagem em hemocentros deve basear-se exclusivamente em "
    "condutas de risco individuais, sendo vedada qualquer discriminação por orientação sexual "
    "ou identidade de gênero."
)

_NOTA_TRANSICAO_2026 = (
    "Portaria GM/MS nº 11.685, de 02/07/2026 (DOU 03/07/2026, Ed. 123-D), atualizou o "
    "Anexo IV-B da Portaria de Consolidação GM/MS nº 5/2017. Os parâmetros aqui exibidos "
    "são administrativos e devem ser confirmados junto ao hemocentro antes da doação."
)

_MAIORIDADE_CIVIL_ANOS = 18

_URL_LAI = "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2011/lei/l12527.htm"
_URL_FALABR = "https://falabr.cgu.gov.br/"
_URL_LEI_13460 = "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2017/lei/l13460.htm"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)
_URL_MS = "https://www.gov.br/saude/pt-br"
_URL_MS_SANGUE = "https://www.gov.br/saude/pt-br/composicao/saes/sangue"
_URL_LEI_13896 = "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm"
_URL_LEI_12732 = "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm"
_URL_CLT = "https://www.planalto.gov.br/ccivil_03/decreto-lei/del5452.htm"
_URL_LEI_8112 = "https://www.planalto.gov.br/ccivil_03/leis/l8112cons.htm"
_URL_LEI_13656 = "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13656.htm"
_URL_STF = "https://portal.stf.jus.br/"


def _fmt_dias(n: int) -> str:
    return f"{n} dia" if n == 1 else f"{n} dias"


def avaliar_fila_regulacao_sus(input_data: FilaRegulacaoSusInput) -> FilaRegulacaoSusResult:
    """Avalia prazos de transparência LAI/OuvSUS e escalonamento em filas do SUS."""
    d_ref = _parse_strict_calendar_date(input_data.data_referencia, "data_referencia")
    params = load_params(input_data.competencia, reference_date=d_ref)
    fr = params.filas_regulacao
    fs = params.falta_sus

    dias_na_fila: int | None = None
    if input_data.data_solicitacao_fila is not None:
        d_sol = _parse_strict_calendar_date(
            input_data.data_solicitacao_fila, "data_solicitacao_fila"
        )
        dias_na_fila = (d_ref - d_sol).days

    d_prot = (
        _parse_strict_calendar_date(
            input_data.data_protocolo_pedido_info, "data_protocolo_pedido_info"
        )
        if input_data.data_protocolo_pedido_info is not None
        else None
    )

    # LAI (Lei nº 12.527/2011, art. 11, §§ 1º e 2º)
    prazo_lai_maximo = fr.prazo_lai_dias + fr.prorrogacao_lai_dias
    if input_data.canal_pedido == "lai_esic" and d_prot is not None:
        prazo_lai_ativo = fr.prazo_lai_dias + (
            fr.prorrogacao_lai_dias if input_data.houve_prorrogacao_justificada else 0
        )
        prazo_lai_total: int | None = prazo_lai_ativo
        data_limite_lai: str | None = (d_prot + timedelta(days=prazo_lai_ativo)).isoformat()
        dias_decorridos_lai = (d_ref - d_prot).days
        dias_atraso_lai: int | None = max(0, dias_decorridos_lai - prazo_lai_ativo)
        status_lai: StatusPrazoRegulacao = (
            "vencido" if dias_decorridos_lai > prazo_lai_ativo else "no_prazo"
        )
    else:
        prazo_lai_total = None
        data_limite_lai = None
        dias_atraso_lai = None
        status_lai = "nao_aplicavel"

    # OuvSUS 136 (Lei nº 13.460/2017, art. 16)
    prazo_ouvsus_maximo = fr.prazo_ouvsus_dias + fr.prorrogacao_ouvsus_dias
    if input_data.canal_pedido == "ouvsus_136" and d_prot is not None:
        prazo_ouvsus_ativo = fr.prazo_ouvsus_dias + (
            fr.prorrogacao_ouvsus_dias if input_data.houve_prorrogacao_justificada else 0
        )
        prazo_ouvsus_total: int | None = prazo_ouvsus_ativo
        data_limite_ouvsus: str | None = (d_prot + timedelta(days=prazo_ouvsus_ativo)).isoformat()
        dias_decorridos_ouvsus = (d_ref - d_prot).days
        dias_atraso_ouvsus: int | None = max(0, dias_decorridos_ouvsus - prazo_ouvsus_ativo)
        status_ouvsus: StatusPrazoRegulacao = (
            "vencido" if dias_decorridos_ouvsus > prazo_ouvsus_ativo else "no_prazo"
        )
    else:
        prazo_ouvsus_total = None
        data_limite_ouvsus = None
        dias_atraso_ouvsus = None
        status_ouvsus = "nao_aplicavel"

    escalonamento = [
        ActionStep(
            ordem=1,
            canal="UBS / Central de Regulação Municipal (SMS) ou Estadual (SES)",
            acao=(
                "Solicite comprovante formal de inserção na fila com data, classificação de "
                "prioridade, posição estimada e tempo médio de espera (diretrizes de "
                "transparência do PMAE)."
            ),
            documentos_sugeridos=[
                "Documento de identificação (apresentar apenas presencialmente).",
                "Cartão Nacional de Saúde (apresentar apenas presencialmente).",
                "Encaminhamento ou guia de regulação (guardar via própria).",
            ],
            url_oficial=_URL_MS,
        ),
        ActionStep(
            ordem=2,
            canal="Pedido LAI (e-SIC / Fala.BR)",
            acao=(
                "Registre pedido de acesso à informação solicitando posição atual na fila, "
                "critérios objetivos de priorização e tempo médio de espera do procedimento "
                f"(prazo de {_fmt_dias(fr.prazo_lai_dias)}, prorrogável por "
                f"+{_fmt_dias(fr.prorrogacao_lai_dias)} com justificativa expressa)."
            ),
            documentos_sugeridos=[
                "Data da solicitação na regulação e município/estado responsável.",
            ],
            url_oficial=_URL_FALABR,
        ),
        ActionStep(
            ordem=3,
            canal=f"OuvSUS {fs.ouvidoria_sus_telefone}",
            acao=(
                "Caso não haja resposta satisfatória ou o prazo LAI seja descumprido, "
                f"registre manifestação no Disque Saúde / OuvSUS {fs.ouvidoria_sus_telefone} "
                f"(prazo de {_fmt_dias(fr.prazo_ouvsus_dias)}, prorrogável por "
                f"+{_fmt_dias(fr.prorrogacao_ouvsus_dias)})."
            ),
            documentos_sugeridos=[
                "Comprovante e data do pedido anterior (guardar fora de canais públicos).",
            ],
            url_oficial=_URL_OUVSUS,
        ),
        ActionStep(
            ordem=4,
            canal="Ministério Público / Defensoria Pública",
            acao=(
                "Persistindo demora excessiva, ausência de transparência ou prazo legal vencido, "
                "procure a Defensoria Pública (DPE/DPU) ou o Ministério Público para apuração "
                "administrativa ou medidas cabíveis."
            ),
            documentos_sugeridos=[
                "Histórico datado de encaminhamentos e comprovantes de reclamação.",
            ],
            url_oficial=None,
        ),
    ]

    alerta_oncologia: AlertaOncologiaSus | None = None
    if input_data.tipo_demanda == "oncologia_suspeita_ou_confirmada":
        prazo_diag = fs.oncologia_prazo_diagnostico_dias
        prazo_trat = fs.oncologia_prazo_inicio_tratamento_dias
        alerta_oncologia = AlertaOncologiaSus(
            prazo_diagnostico_dias=prazo_diag,
            prazo_inicio_tratamento_dias=prazo_trat,
            base_legal="Lei nº 13.896/2019 e Lei nº 12.732/2012",
            filtro_cnes_recomendado="cacon_unacon",
            mensagem=(
                f"Demanda oncológica possui prazos legais específicos no SUS: até {prazo_diag} "
                f"dias corridos para exames diagnósticos em caso de suspeita (Lei nº 13.896/2019) "
                f"e até {prazo_trat} dias corridos para início do primeiro tratamento após laudo "
                "confirmatório (Lei nº 12.732/2012). Busque unidades habilitadas como CACON/UNACON."
            ),
        )

    direitos_transparencia = [
        (
            "Direito de conhecer a posição na fila, os critérios objetivos de classificação de "
            "risco e o tempo médio estimado de espera para consultas, exames e cirurgias eletivas "
            "(PMAE — Portaria GM/MS nº 3.492/2024 e Portaria SAES/MS nº 1.640/2024)."
        ),
        (
            f"Prazo legal de resposta via LAI (e-SIC / Fala.BR): {_fmt_dias(fr.prazo_lai_dias)}, "
            f"prorrogável por mais {_fmt_dias(fr.prorrogacao_lai_dias)} mediante justificativa "
            "expressa (Lei nº 12.527/2011, art. 11, §§ 1º e 2º)."
        ),
        (
            f"Prazo legal de resposta conclusiva via OuvSUS {fs.ouvidoria_sus_telefone}: "
            f"{_fmt_dias(fr.prazo_ouvsus_dias)}, prorrogável por mais "
            f"{_fmt_dias(fr.prorrogacao_ouvsus_dias)} mediante justificativa expressa "
            "(Lei nº 13.460/2017, art. 16)."
        ),
        (
            "A transparência de filas não deve expor publicamente dados pessoais identificáveis "
            "de outros usuários do SUS, sendo vedada a violação de sigilo médico ou LGPD."
        ),
    ]

    citacoes = [
        LegalCitation(
            norma="Lei nº 12.527/2011 (LAI)",
            dispositivo="Art. 11, §§ 1º e 2º",
            url_oficial=_URL_LAI,
            resumo=(
                f"Estabelece prazo de resposta de {_fmt_dias(fr.prazo_lai_dias)}, prorrogável "
                f"por mais {_fmt_dias(fr.prorrogacao_lai_dias)} mediante justificativa expressa."
            ),
        ),
        LegalCitation(
            norma="Lei nº 13.460/2017",
            dispositivo=f"Art. 16 (OuvSUS {fs.ouvidoria_sus_telefone})",
            url_oficial=_URL_LEI_13460,
            resumo=(
                f"Fixa prazo de {_fmt_dias(fr.prazo_ouvsus_dias)} para resposta conclusiva da "
                f"ouvidoria pública, prorrogável por até +{_fmt_dias(fr.prorrogacao_ouvsus_dias)}."
            ),
        ),
        LegalCitation(
            norma="Portaria GM/MS nº 3.492/2024 e Portaria SAES/MS nº 1.640/2024 (PMAE)",
            dispositivo="Diretrizes de transparência e regulação de filas",
            url_oficial=_URL_MS,
            resumo=(
                "Institui e regulamenta o Programa Mais Acesso a Especialistas (PMAE), reforçando "
                "transparência e acompanhamento do tempo de espera na atenção especializada."
            ),
        ),
    ]
    if alerta_oncologia is not None:
        citacoes.extend(
            [
                LegalCitation(
                    norma="Lei nº 13.896/2019",
                    dispositivo="Art. 2º, § 3º",
                    url_oficial=_URL_LEI_13896,
                    resumo=(
                        f"Prazo máximo de {alerta_oncologia.prazo_diagnostico_dias} dias corridos "
                        "no SUS para exames diagnósticos em suspeita de neoplasia maligna."
                    ),
                ),
                LegalCitation(
                    norma="Lei nº 12.732/2012",
                    dispositivo="Art. 2º",
                    url_oficial=_URL_LEI_12732,
                    resumo=(
                        f"Prazo máximo de {alerta_oncologia.prazo_inicio_tratamento_dias} dias "
                        "corridos no SUS para início do tratamento oncológico após laudo."
                    ),
                ),
            ]
        )

    return FilaRegulacaoSusResult(
        competencia=params.meta.version,
        provisional=params.meta.provisional,
        tipo_demanda=input_data.tipo_demanda,
        canal_pedido=input_data.canal_pedido,
        data_referencia_iso=d_ref.isoformat(),
        dias_na_fila=dias_na_fila,
        prazo_lai_dias=fr.prazo_lai_dias,
        prorrogacao_lai_dias=fr.prorrogacao_lai_dias,
        prazo_lai_maximo_dias=prazo_lai_maximo,
        prazo_lai_total_dias=prazo_lai_total,
        data_limite_lai=data_limite_lai,
        dias_atraso_lai=dias_atraso_lai,
        status_lai=status_lai,
        prazo_ouvsus_dias=fr.prazo_ouvsus_dias,
        prorrogacao_ouvsus_dias=fr.prorrogacao_ouvsus_dias,
        prazo_ouvsus_maximo_dias=prazo_ouvsus_maximo,
        prazo_ouvsus_total_dias=prazo_ouvsus_total,
        data_limite_ouvsus=data_limite_ouvsus,
        dias_atraso_ouvsus=dias_atraso_ouvsus,
        status_ouvsus=status_ouvsus,
        escalonamento_administrativo=escalonamento,
        alerta_oncologia_sus=alerta_oncologia,
        direitos_transparencia=direitos_transparencia,
        base_legal=fr.legal_basis,
        citacoes=citacoes,
        aviso_nao_medico=_AVISO_NAO_MEDICO_FILAS,
        aviso_zero_pii=_AVISO_ZERO_PII_FILAS,
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def avaliar_direitos_doacao_sangue_medula(
    input_data: DoacaoSangueMedulaInput,
) -> DoacaoSangueMedulaResult:
    """Avalia intervalos administrativos e direitos de doação (zero triagem clínica)."""
    d_ref = _parse_strict_calendar_date(input_data.data_referencia, "data_referencia")
    params = load_params(input_data.competencia, reference_date=d_ref)
    ds = params.doacao_sangue_medula

    if input_data.categoria_intervalo == "masculino":
        intervalo_dias = ds.intervalo_sangue_masculino_dias
        max_doacoes_ano = ds.max_doacoes_ano_masculino
    else:
        intervalo_dias = ds.intervalo_sangue_feminino_dias
        max_doacoes_ano = ds.max_doacoes_ano_feminino

    idade = input_data.idade_anos
    if idade < ds.idade_minima_sangue_anos:
        enquadramento_sangue: EnquadramentoEtariaSangue = "menor_idade_administrativa"
    elif idade > ds.idade_maxima_sangue_anos:
        enquadramento_sangue = "acima_idade_maxima_administrativa"
    elif idade > ds.idade_maxima_primeira_doacao_anos and not input_data.ja_doou_sangue_antes:
        enquadramento_sangue = "primeira_doacao_acima_limite_etaria"
    else:
        enquadramento_sangue = "elegivel_etariamente"

    requer_autorizacao = ds.idade_minima_sangue_anos <= idade < _MAIORIDADE_CIVIL_ANOS

    elegivel_sangue = enquadramento_sangue == "elegivel_etariamente"
    data_proxima_janela: str | None = None
    janela_liberada: bool | None = None
    if elegivel_sangue and input_data.data_ultima_doacao_sangue is not None:
        d_ult = _parse_strict_calendar_date(
            input_data.data_ultima_doacao_sangue, "data_ultima_doacao_sangue"
        )
        data_proxima_janela = (d_ult + timedelta(days=intervalo_dias)).isoformat()
        janela_liberada = (d_ref - d_ult).days >= intervalo_dias

    doacoes_restantes = (
        max(0, max_doacoes_ano - input_data.doacoes_sangue_ultimos_12_meses)
        if elegivel_sangue
        else 0
    )
    limite_anual_atingido = input_data.doacoes_sangue_ultimos_12_meses >= max_doacoes_ano

    if (
        input_data.ja_cadastrado_redome
        and ds.idade_minima_redome_anos <= idade <= ds.idade_permanencia_redome_anos
    ):
        enquadramento_redome: EnquadramentoEtariaRedome = "permanencia_ativa"
    elif (
        not input_data.ja_cadastrado_redome
        and ds.idade_minima_redome_anos <= idade <= ds.idade_maxima_cadastro_redome_anos
    ):
        enquadramento_redome = "elegivel_cadastro"
    else:
        enquadramento_redome = "fora_faixa_etaria_cadastro"

    if input_data.vinculo_trabalhista == "clt":
        direitos_trab = DireitosTrabalhistasDoacaoResult(
            vinculo_trabalhista="clt",
            folga_dias_por_12_meses=ds.folga_clt_dias_por_12_meses,
            base_legal_folga="CLT (Decreto-Lei nº 5.452/1943), art. 473, IV",
            observacao=(
                f"Direito a {_fmt_dias(ds.folga_clt_dias_por_12_meses)} de falta justificada "
                "(remunerada) a cada 12 meses de trabalho, mediante comprovação emitida "
                "pelo hemocentro."
            ),
        )
    elif input_data.vinculo_trabalhista == "servidor_federal":
        direitos_trab = DireitosTrabalhistasDoacaoResult(
            vinculo_trabalhista="servidor_federal",
            folga_dias_por_12_meses=ds.folga_servidor_federal_dias,
            base_legal_folga="Lei nº 8.112/1990, art. 97, I",
            observacao=(
                f"Concessão de {_fmt_dias(ds.folga_servidor_federal_dias)} de ausência justificada "
                "ao servidor público federal para doação de sangue, mediante comprovação."
            ),
        )
    else:
        direitos_trab = DireitosTrabalhistasDoacaoResult(
            vinculo_trabalhista="outro_regime",
            folga_dias_por_12_meses=None,
            base_legal_folga="Estatuto local, acordo ou convenção coletiva (ACT/CCT)",
            observacao=(
                "Para servidores estaduais/municipais ou outros vínculos, consulte o estatuto "
                "funcional aplicável ou norma coletiva (ACT/CCT) da categoria."
            ),
        )

    isencao_concurso = (
        "Lei nº 13.656/2018, art. 1º, II: assegura isenção de taxa de inscrição em concursos "
        "públicos federais para doadores de medula óssea em entidades reconhecidas pelo "
        "Ministério da Saúde (REDOME), exigindo cadastro prévio e comprovação nos termos do edital."
    )

    citacoes = [
        LegalCitation(
            norma="Portaria de Consolidação GM/MS nº 5/2017 (atualizada pela Portaria GM/MS "
            "nº 11.685/2026)",
            dispositivo="Anexo IV-B — Hemoterapia",
            url_oficial=_URL_MS_SANGUE,
            resumo=(
                "Define parâmetros administrativos de idade e intervalos entre doações de sangue "
                "(sem substituir a triagem presencial no hemocentro)."
            ),
        ),
        LegalCitation(
            norma="STF ADI 5.543 (maio/2020)",
            dispositivo="Não discriminação na triagem de doadores",
            url_oficial=_URL_STF,
            resumo=(
                "Veda discriminação por orientação sexual ou identidade de gênero na doação de "
                "sangue; a triagem é individualizada por conduta de risco."
            ),
        ),
        LegalCitation(
            norma="CLT (Decreto-Lei nº 5.452/1943)",
            dispositivo="Art. 473, IV",
            url_oficial=_URL_CLT,
            resumo=(
                f"Garante {_fmt_dias(ds.folga_clt_dias_por_12_meses)} de folga remunerada a cada "
                "12 meses em caso de doação voluntária de sangue devidamente comprovada."
            ),
        ),
        LegalCitation(
            norma="Lei nº 8.112/1990",
            dispositivo="Art. 97, I",
            url_oficial=_URL_LEI_8112,
            resumo=(
                f"Permite ao servidor público federal ausentar-se por "
                f"{_fmt_dias(ds.folga_servidor_federal_dias)} para doação de sangue comprovada."
            ),
        ),
        LegalCitation(
            norma="Portaria GM/MS nº 685/2021 (REDOME)",
            dispositivo="Faixa etária de cadastro e permanência",
            url_oficial=_URL_MS,
            resumo=(
                f"Cadastro de novos doadores entre {ds.idade_minima_redome_anos} e "
                f"{ds.idade_maxima_cadastro_redome_anos} anos, com permanência até "
                f"{ds.idade_permanencia_redome_anos} anos."
            ),
        ),
        LegalCitation(
            norma="Lei nº 13.656/2018",
            dispositivo="Art. 1º, II",
            url_oficial=_URL_LEI_13656,
            resumo=(
                "Isenção de taxa de inscrição em concursos federais para doador de medula óssea "
                "cadastrado no REDOME, conforme comprovação exigida em edital."
            ),
        ),
    ]

    return DoacaoSangueMedulaResult(
        competencia=params.meta.version,
        provisional=params.meta.provisional,
        data_referencia_iso=d_ref.isoformat(),
        sangue=SangueAdministrativoResult(
            enquadramento_etaria_administrativo=enquadramento_sangue,
            requer_autorizacao_responsavel=requer_autorizacao,
            intervalo_minimo_dias=intervalo_dias,
            max_doacoes_12_meses=max_doacoes_ano,
            doacoes_restantes_12_meses=doacoes_restantes,
            data_proxima_janela_administrativa=data_proxima_janela,
            janela_intervalo_liberada=janela_liberada,
            limite_anual_atingido=limite_anual_atingido,
        ),
        medula_ossea_redome=MedulaRedomeResult(
            enquadramento_etaria_cadastro=enquadramento_redome,
            idade_minima_cadastro_anos=ds.idade_minima_redome_anos,
            idade_maxima_cadastro_anos=ds.idade_maxima_cadastro_redome_anos,
            idade_permanencia_anos=ds.idade_permanencia_redome_anos,
            isencao_concurso_federal_referencia=isencao_concurso,
        ),
        direitos_trabalhistas=direitos_trab,
        filtro_cnes_recomendado="hemocentro",
        nota_nao_discriminacao_adi_5543=_NOTA_ADI_5543,
        nota_transicao_normativa_2026=_NOTA_TRANSICAO_2026,
        base_legal=ds.legal_basis,
        citacoes=citacoes,
        aviso_nao_medico=_AVISO_NAO_MEDICO_DOACAO,
        aviso_zero_pii=_AVISO_ZERO_PII_DOACAO,
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


__all__ = [
    "avaliar_direitos_doacao_sangue_medula",
    "avaliar_fila_regulacao_sus",
]
