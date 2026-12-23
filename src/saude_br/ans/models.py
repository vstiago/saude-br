"""Modelos Pydantic v2 Zero-PII para auditoria de planos de saúde privados (ANS)."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    EmergencyChannel,
    LegalCitation,
    StatutoryDeadline,
)
from saude_br.core.money import to_cents
from saude_br.core.zero_pii import StrictZeroPIIModel


class _OutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


AnsStatus = Literal[
    "regular",
    "atencao_ou_indicio_abusividade",
    "direito_configurado",
    "elegivel_com_ressalvas",
    "pendente_prazo",
    "nao_aplicavel",
]


class ReajustePlanoSaudeInput(StrictZeroPIIModel):
    tipo_plano: Literal["individual_familiar", "coletivo_adesao", "coletivo_empresarial"] = (
        "individual_familiar"
    )
    periodo_referencia: str = Field(default="2026-2027", min_length=9, max_length=9)
    percentual_aplicado: Decimal = Field(..., ge=Decimal("-20"), le=Decimal("300"))
    vidas_no_contrato: int | None = Field(default=None, ge=1)
    contrato_anterior_2004: bool = False
    idade_beneficiario: int | None = Field(default=None, ge=0, le=120)
    reajuste_por_idade_aplicado: bool = False
    valor_primeira_faixa: Decimal | None = Field(default=None, gt=0)
    valor_setima_faixa: Decimal | None = Field(default=None, gt=0)
    valor_decima_faixa: Decimal | None = Field(default=None, gt=0)


class ReajustePlanoSaudeResult(_OutModel):
    status: AnsStatus
    tipo_plano: str
    periodo_referencia: str
    teto_ans_pct: str | None = None
    percentual_aplicado: str
    excesso_sobre_teto_pp: str | None = None
    razao_10a_1a: str | None = None
    variacao_1a_7a_pct: str | None = None
    variacao_7a_10a_pct: str | None = None
    violacoes_detectadas: list[str]
    resumo: str
    nota_fiscalizacao_ans: str = ""
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


AnsCategoriaAtendimento = Literal[
    "urgencia_emergencia",
    "laboratorio_analises_clinicas",
    "consulta_basica",
    "consulta_odontologica",
    "terapias_multidisciplinares",
    "exames_diagnostico_terapia_ambulatorial",
    "hospital_dia",
    "consulta_especialidade",
    "procedimento_alta_complexidade",
    "internacao_eletiva",
]


AnsSegmentacao = Literal["AMB", "HCO", "HSO", "OD", "REF", "PAC"]


class ConsultarRolAnsInput(StrictZeroPIIModel):
    consulta: str = Field(..., min_length=2, max_length=120)
    segmentacao: Literal["todas", "AMB", "HCO", "HSO", "OD", "REF", "PAC"] = "todas"
    apenas_com_dut: bool = False
    limite: int = Field(default=20, ge=1, le=50)


class RolAnsProcedimentoItem(_OutModel):
    codigo_tuss: str
    procedimento: str
    segmentacoes: list[str]
    dut: str
    grupo: str
    subgrupo: str
    vigencia: str
    rn_alteracao: str


class RolAnsVerificacaoResult(_OutModel):
    termo_consultado: str
    encontrado_no_rol: bool
    fonte_dados: str
    versao_rol: str | None = None
    procedimento_principal: RolAnsProcedimentoItem | None = None
    possui_dut: bool = False
    compativel_com_segmentacao: bool | None = None
    encaminhamento_extra_rol: str | None = None


class ConsultarRolAnsResult(_OutModel):
    consulta: str
    segmentacao_filtrada: str
    apenas_com_dut: bool
    versao_rol: str | None = None
    fonte_dados: str
    total_encontrados: int
    procedimentos: list[RolAnsProcedimentoItem] = Field(default_factory=list)
    resumo: str
    citacoes: list[LegalCitation] = Field(default_factory=list)
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


class PrazosCoberturaAnsInput(StrictZeroPIIModel):
    tipo_demanda: Literal["prazo_atendimento", "negativa_cobertura_rol", "negativa_fora_do_rol"] = (
        "prazo_atendimento"
    )
    categoria_atendimento: AnsCategoriaAtendimento = "consulta_especialidade"
    plano_segmentacao_compativel: bool = True
    carencia_cumprida: bool = True
    dias_uteis_espera: int = Field(default=0, ge=0, le=365)
    dias_uteis_sem_resposta_operadora: int = Field(default=0, ge=0, le=365)
    prescricao_profissional_habilitado: bool = True
    sem_negativa_expressa_ou_par_ans: bool = False
    sem_alternativa_adequada_no_rol: bool = False
    evidencia_cientifica_alto_nivel: bool = False
    registro_anvisa: bool = False
    codigo_tuss_ou_procedimento: str | None = Field(default=None, max_length=120)
    segmentacao_plano: Literal["nao_informada", "AMB", "HCO", "HSO", "OD", "REF", "PAC"] = (
        "nao_informada"
    )


class PrazosCoberturaAnsResult(_OutModel):
    status: AnsStatus
    prazo_maximo_rn566_dias_uteis: int
    prazo_resposta_rn623_dias_uteis: int
    prazo_rn566_excedido: bool
    prazo_rn623_excedido: bool
    criterios_adi7265_atendidos: int
    criterios_adi7265_pendentes: list[str]
    rol_ans_verificacao: RolAnsVerificacaoResult | None = None
    direitos: list[str]
    ressalvas: list[str]
    resumo: str
    nota_fiscalizacao_ans: str = ""
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


class CarenciasPortabilidadeAnsInput(StrictZeroPIIModel):
    modo: Literal["carencia", "portabilidade"] = "portabilidade"
    # Carência
    tipo_procedimento_carencia: Literal[
        "urgencia_emergencia", "geral_ambulatorial_hospitalar", "parto_a_termo", "cpt_preexistente"
    ] = "geral_ambulatorial_hospitalar"
    horas_desde_contratacao: int = Field(default=48, ge=0, le=100000)
    dias_desde_contratacao: int = Field(default=30, ge=0, le=20000)
    # Portabilidade
    plano_ativo_e_adimplente: bool = True
    pos_1999_ou_adaptado: bool = True
    primeira_portabilidade: bool = True
    cumpriu_cpt: bool = False
    ampliou_cobertura_na_anterior: bool = False
    anos_no_plano_origem: Decimal = Field(default=Decimal("2.0"), ge=0, le=80)
    perda_vinculo_ou_extincao: bool = False
    dias_desde_ciencia_perda_vinculo: int = Field(default=0, ge=0, le=1000)
    descredenciamento_hospital_rn585: bool = False
    dias_desde_descredenciamento: int = Field(default=0, ge=0, le=1000)


class CarenciasPortabilidadeAnsResult(_OutModel):
    status: AnsStatus
    elegivel: bool
    carencia_maxima_legal: str | None = None
    permanencia_minima_exigida_anos: int | None = None
    exige_faixa_preco_compativel: bool | None = None
    criterios_atendidos: list[str]
    pendencias: list[str]
    resumo: str
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


AnsRegimeFaixas = Literal["rn563_10_faixas", "consu6_7_faixas"]


class AuditarFaixasEtariasAnsInput(StrictZeroPIIModel):
    regime: AnsRegimeFaixas = "rn563_10_faixas"
    valores_faixas: list[Decimal]
    faixa_atual_indice: int | None = None
    idade_beneficiario: int | None = Field(default=None, ge=0, le=120)
    reajuste_por_idade_aplicado: bool = False
    anos_no_plano_pre2004: int | None = Field(default=None, ge=0, le=80)

    @model_validator(mode="after")
    def _validate_faixas(self) -> AuditarFaixasEtariasAnsInput:
        expected = 10 if self.regime == "rn563_10_faixas" else 7
        if len(self.valores_faixas) != expected:
            raise ValueError(
                f"O regime '{self.regime}' exige exatamente {expected} valores em "
                f"'valores_faixas' (recebido: {len(self.valores_faixas)})."
            )
        for idx, val in enumerate(self.valores_faixas, start=1):
            if not val.is_finite() or val <= 0 or to_cents(val) <= 0:
                raise ValueError(
                    f"Valor da {idx}ª faixa deve ser estritamente maior que R$ 0,00 "
                    f"(recebido: {val})."
                )
        if self.faixa_atual_indice is not None and not (1 <= self.faixa_atual_indice <= expected):
            raise ValueError(
                f"'faixa_atual_indice' deve estar entre 1 e {expected} para o regime "
                f"'{self.regime}' (recebido: {self.faixa_atual_indice})."
            )
        return self


class FaixaEtariaAuditoriaItem(_OutModel):
    indice: int
    rotulo: str
    valor_informado_brl: str
    variacao_anterior_pct: str | None = None
    razao_sobre_primeira: str
    teto_legal_referencia_brl: str | None = None
    excesso_mensal_brl: str | None = None


class AuditarFaixasEtariasAnsResult(_OutModel):
    status: AnsStatus
    regime: str
    razao_ultima_primeira: str
    limite_razao_ultima_primeira: str
    variacao_1a_7a_pct: str | None = None
    variacao_7a_10a_pct: str | None = None
    teto_ultima_faixa_brl: str
    excesso_mensal_estimado_brl: str
    excesso_anual_estimado_brl: str
    tabela_faixas: list[FaixaEtariaAuditoriaItem]
    violacoes_detectadas: list[str]
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


AnsManutencaoModo = Literal[
    "demitido_aposentado",
    "inadimplencia_rescisao",
    "cancelamento_pedido",
]

AnsTipoDesligamento = Literal[
    "demissao_sem_justa_causa",
    "demissao_justa_causa",
    "pedido_demissao",
    "aposentadoria",
]

AnsTipoContratoRescisao = Literal[
    "individual_familiar",
    "coletivo_adesao",
    "coletivo_empresarial",
]

AnsCanalCancelamento = Literal["digital", "telefone", "presencial"]


class AvaliarManutencaoRescisaoAnsInput(StrictZeroPIIModel):
    modo: AnsManutencaoModo = "demitido_aposentado"
    # Demitido / aposentado (Lei 9.656/98 arts. 30 e 31; RN ANS nº 488/2022)
    tipo_desligamento: AnsTipoDesligamento = "demissao_sem_justa_causa"
    meses_contribuicao_titular: int = Field(default=0, ge=0, le=720)
    contribuicao_apenas_coparticipacao_ou_franquia: bool = False
    assume_pagamento_integral: bool = True
    dias_desde_comunicacao_empregador: int = Field(default=0, ge=0, le=3650)
    houve_comunicacao_inequivoca: bool = True
    admitido_novo_emprego_com_plano: bool = False
    # Inadimplência / rescisão (Lei 9.656/98 art. 13 p.u. II; RN 593/2023; STJ Tema 1.082)
    tipo_contrato_rescisao: AnsTipoContratoRescisao = "individual_familiar"
    dias_inadimplencia_ultimos_12m: int = Field(default=0, ge=0, le=365)
    notificacao_previa_valida: bool = False
    notificacao_ate_50_dia: bool = False
    em_internacao_ou_tratamento_doenca_grave: bool = False
    # Cancelamento a pedido (RN ANS nº 561/2022)
    canal_solicitacao: AnsCanalCancelamento = "digital"
    operadora_emitiu_comprovante: bool = True
    operadora_condicionou_a_quitacao: bool = False


class AvaliarManutencaoRescisaoAnsResult(_OutModel):
    status: AnsStatus
    modo: str
    elegivel_ou_regular: bool
    tempo_permanencia_meses: int | None = None
    permanencia_vitalicia: bool = False
    prazo_opcao_dias: int | None = None
    dias_restantes_opcao: int | None = None
    alertas: list[str]
    criterios_atendidos: list[str]
    pendencias: list[str]
    resumo: str
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


AnsDependentesUrgenciaModo = Literal[
    "inclusao_recem_nascido",
    "inclusao_filho_adotivo",
    "urgencia_em_carencia_cpt",
]

AnsMotivoUrgencia = Literal[
    "acidente_pessoal",
    "complicacao_gestacional",
    "urgencia_emergencia_geral",
]


class AvaliarRnUrgenciaCarenciaAnsInput(StrictZeroPIIModel):
    modo: AnsDependentesUrgenciaModo = "inclusao_recem_nascido"
    # Inclusão RN / Filho adotivo (Lei 9.656/98, art. 12, III, "a"/"b" e VII)
    data_evento_parto_ou_adocao: date | None = None
    dias_desde_evento: int = Field(default=0, ge=0, le=3650)
    possui_segmentacao_hospitalar_obstetricia: bool = True
    carencia_parto_titular_cumprida: bool = True
    idade_filho_adotivo_anos: int | None = Field(default=None, ge=0, le=17)
    # Urgência / emergência em carência ou CPT (Lei 9.656/98, art. 35-C; CONSU 13; Súmula 597 STJ)
    horas_desde_contratacao: int = Field(default=0, ge=0, le=20000)
    dias_desde_contratacao: int = Field(default=0, ge=0, le=36500)
    em_carencia_geral_ou_cpt: bool = True
    motivo_urgencia: AnsMotivoUrgencia = "urgencia_emergencia_geral"
    possui_segmentacao_hospitalar: bool = True
    operadora_limitou_12h_ou_negou: bool = False


class AvaliarRnUrgenciaCarenciaAnsResult(_OutModel):
    status: AnsStatus
    modo: str
    direito_configurado: bool
    prazo_limite_dias: int | None = None
    dias_restantes_ou_excedidos: int | None = None
    data_limite_iso: str | None = None
    cobertura_integral_obrigatoria: bool | None = None
    limite_ambulatorial_horas: int | None = None
    obrigacao_remocao_segura_sus: bool = False
    criterios_atendidos: list[str]
    alertas: list[str]
    pendencias: list[str]
    resumo: str
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


AnsReembolsoRedeModo = Literal[
    "reembolso",
    "coparticipacao_franquia",
    "descredenciamento_hospitalar",
]

AnsMotivoReembolso = Literal[
    "livre_escolha_contratual",
    "indisponibilidade_rede_rn566",
    "urgencia_emergencia_sem_rede",
]


class AvaliarReembolsoDescredenciamentoAnsInput(StrictZeroPIIModel):
    modo: AnsReembolsoRedeModo = "reembolso"
    # Reembolso (Lei 9.656/98 art. 12 VI; RN ANS nº 566/2022)
    motivo_reembolso: AnsMotivoReembolso = "livre_escolha_contratual"
    valor_pago_brl: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    valor_unidade_servico_brl: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    multiplo_reembolso: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    quantidade_us: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    dias_corridos_desde_protocolo: int = Field(default=0, ge=0, le=3650)
    # Coparticipação / franquia (Resolução CONSU nº 8/1998)
    valor_procedimento_brl: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)
    valor_coparticipacao_cobrado_brl: Decimal | None = Field(
        default=None, ge=0, allow_inf_nan=False
    )
    possui_teto_contratual_claro: bool = True
    internacao_cobranca_percentual: bool = False
    # Descredenciamento hospitalar (Lei 9.656/98 art. 17 §§ 1º-2º; RN ANS nº 585/2023)
    dias_aviso_previo_operadora: int = Field(default=30, ge=0, le=3650)
    substituto_equivalente_informado: bool = True
    substituto_mesmo_municipio_ou_limitrofe: bool = True
    beneficiario_internado_no_hospital: bool = False
    dias_desde_descredenciamento: int = Field(default=0, ge=0, le=3650)


class AvaliarReembolsoDescredenciamentoAnsResult(_OutModel):
    status: AnsStatus
    modo: str
    regular: bool
    valor_reembolso_estimado_brl: str | None = None
    diferenca_nao_reembolsada_brl: str | None = None
    percentual_coparticipacao: str | None = None
    prazo_reembolso_excedido: bool | None = None
    portabilidade_especial_rn585_disponivel: bool | None = None
    dias_restantes_portabilidade_rn585: int | None = None
    criterios_atendidos: list[str]
    alertas: list[str]
    pendencias: list[str]
    resumo: str
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


UF = Literal[
    "AC",
    "AL",
    "AM",
    "AP",
    "BA",
    "CE",
    "DF",
    "ES",
    "GO",
    "MA",
    "MG",
    "MS",
    "MT",
    "PA",
    "PB",
    "PE",
    "PI",
    "PR",
    "RJ",
    "RN",
    "RO",
    "RR",
    "RS",
    "SC",
    "SE",
    "SP",
    "TO",
]

VALID_UF_SET: frozenset[str] = frozenset(
    {
        "AC",
        "AL",
        "AM",
        "AP",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MG",
        "MS",
        "MT",
        "PA",
        "PB",
        "PE",
        "PI",
        "PR",
        "RJ",
        "RN",
        "RO",
        "RR",
        "RS",
        "SC",
        "SE",
        "SP",
        "TO",
    }
)

AnsOperadoraSituacao = Literal["ativa", "cancelada"]
AnsOperadoraSituacaoFiltro = Literal["todas", "ativa", "cancelada"]
_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class ConsultarOperadoraAnsInput(StrictZeroPIIModel):
    """Entrada estrita para consulta offline de operadoras ANS (CADOP, IDSS e IGR/NIP)."""

    consulta: StrictStr
    uf: UF | None = None
    situacao: AnsOperadoraSituacaoFiltro = "todas"
    limite: StrictInt = Field(default=10, ge=1, le=50)

    @field_validator("consulta", mode="before")
    @classmethod
    def _validate_consulta_strict(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("'consulta' deve ser string.")
        if _CTRL_CHAR_RE.search(value):
            raise ValueError("'consulta' não pode conter caracteres de controle ASCII.")
        stripped = value.strip()
        if not (2 <= len(stripped) <= 120):
            raise ValueError("'consulta' deve ter entre 2 e 120 caracteres.")
        return stripped

    @field_validator("uf", mode="before")
    @classmethod
    def _validate_uf_strict(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str) or value not in VALID_UF_SET:
            raise ValueError(
                f"'uf' inválida: {value!r}. Informe uma das 27 siglas oficiais em maiúsculas."
            )
        return value

    @field_validator("situacao", mode="before")
    @classmethod
    def _validate_situacao_strict(cls, value: object) -> str:
        if not isinstance(value, str) or value not in {"todas", "ativa", "cancelada"}:
            raise ValueError(
                f"'situacao' inválida: {value!r}. Use 'todas', 'ativa' ou 'cancelada'."
            )
        return value


class OperadoraAnsItem(_OutModel):
    """Dados institucionais públicos de uma operadora regulada pela ANS."""

    registro_ans: str
    razao_social: str
    nome_fantasia: str
    modalidade: str
    uf: str
    municipio: str
    situacao: AnsOperadoraSituacao
    nota_idss: str | None = None
    ano_base_idss: str | None = None
    igr: str | None = None
    competencia_igr: str | None = None
    resolutividade_nip_pct: str | None = None
    competencia_nip: str | None = None
    data_registro_ans: str | None = None
    data_cancelamento: str | None = None


class ConsultarOperadoraAnsResult(_OutModel):
    """Resultado da consulta offline de operadoras ANS com aviso não comercial e citações."""

    consulta: str
    uf_filtrada: str | None = None
    situacao_filtrada: AnsOperadoraSituacaoFiltro
    limite: int
    fonte_dados: Literal["catalogo_local", "sqlite_local", "catalogo_nao_baixado"]
    ano_base_idss: str | None = None
    competencia_igr: str | None = None
    competencia_nip: str | None = None
    total_encontrado: int
    resultados: list[OperadoraAnsItem] = Field(default_factory=list)
    resumo: str
    nota_fiscalizacao_ans: str = ""
    aviso_nao_comercial: str
    citacoes: list[LegalCitation] = Field(default_factory=list)
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "UF",
    "VALID_UF_SET",
    "AnsCanalCancelamento",
    "AnsCategoriaAtendimento",
    "AnsDependentesUrgenciaModo",
    "AnsManutencaoModo",
    "AnsMotivoReembolso",
    "AnsMotivoUrgencia",
    "AnsOperadoraSituacao",
    "AnsOperadoraSituacaoFiltro",
    "AnsReembolsoRedeModo",
    "AnsRegimeFaixas",
    "AnsSegmentacao",
    "AnsStatus",
    "AnsTipoContratoRescisao",
    "AnsTipoDesligamento",
    "AuditarFaixasEtariasAnsInput",
    "AuditarFaixasEtariasAnsResult",
    "AvaliarManutencaoRescisaoAnsInput",
    "AvaliarManutencaoRescisaoAnsResult",
    "AvaliarReembolsoDescredenciamentoAnsInput",
    "AvaliarReembolsoDescredenciamentoAnsResult",
    "AvaliarRnUrgenciaCarenciaAnsInput",
    "AvaliarRnUrgenciaCarenciaAnsResult",
    "CarenciasPortabilidadeAnsInput",
    "CarenciasPortabilidadeAnsResult",
    "ConsultarOperadoraAnsInput",
    "ConsultarOperadoraAnsResult",
    "ConsultarRolAnsInput",
    "ConsultarRolAnsResult",
    "FaixaEtariaAuditoriaItem",
    "OperadoraAnsItem",
    "PrazosCoberturaAnsInput",
    "PrazosCoberturaAnsResult",
    "ReajustePlanoSaudeInput",
    "ReajustePlanoSaudeResult",
    "RolAnsProcedimentoItem",
    "RolAnsVerificacaoResult",
]
