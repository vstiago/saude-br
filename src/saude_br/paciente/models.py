"""Modelos Pydantic v2 Zero-PII para Direitos do Paciente (Oncologia 30/60d e Acompanhante)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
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
)
from saude_br.core.zero_pii import StrictZeroPIIModel


class _OutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


ModoDireitosPaciente = Literal["oncologia_30_60", "direito_acompanhante"]
EtapaOncologia = Literal["suspeita_diagnostico_30d", "pos_laudo_tratamento_60d"]
RedeAtendimentoOncologia = Literal["sus", "plano_saude"]
PerfilAcompanhante = Literal[
    "mulher_lei_14737",
    "gestante_parto_lei_11108",
    "crianca_adolescente_eca",
    "pessoa_idosa_60_mais",
    "pessoa_com_deficiencia_lbi",
]
TipoServicoAcompanhante = Literal["sus_publico", "privado_conveniado"]
StatusDireitosPaciente = Literal[
    "direito_assegurado",
    "prazo_excedido",
    "recusa_irregular",
    "atencao_excecao_tecnica",
]


class DireitosPacienteInput(StrictZeroPIIModel):
    """Entrada estritamente anônima para prazos oncológicos e direito a acompanhante."""

    modo: ModoDireitosPaciente = "oncologia_30_60"

    # Parâmetros de Oncologia (Leis 13.896/2019 e 12.732/2012)
    etapa_oncologia: EtapaOncologia = "pos_laudo_tratamento_60d"
    dias_corridos_espera: int = Field(default=0, ge=0, le=3650)
    data_solicitacao_ou_laudo: date | None = None
    rede_atendimento: RedeAtendimentoOncologia = "sus"

    # Parâmetros de Direito a Acompanhante (Leis 14.737/2023, 11.108/2005, ECA, Idoso, LBI)
    perfil_acompanhante: PerfilAcompanhante = "mulher_lei_14737"
    tipo_servico: TipoServicoAcompanhante = "sus_publico"
    envolve_sedacao_ou_rebaixamento: bool = False
    ambiente_restrito_centro_cirurgico_uti: bool = False
    houve_recusa_unidade: bool = False


class DireitosPacienteResult(BaseModel):
    """Saída determinística com fundamentação legal e passos administrativos."""

    model_config = ConfigDict(extra="forbid")

    modo: ModoDireitosPaciente
    status: StatusDireitosPaciente
    prazo_legal_dias: int | None = None
    dias_restantes_ou_excedidos: int | None = None
    data_limite_iso: str | None = None
    direito_acompanhante_garantido: bool | None = None
    excecoes_legais: list[str] = Field(default_factory=list)
    passos_praticos: list[str] = Field(default_factory=list)
    resumo: str
    citacoes: list[LegalCitation] = Field(default_factory=list)
    canais_emergencia: list[EmergencyChannel] = Field(default_factory=list)
    aviso_legal: str


PerfilSolicitanteProntuario = Literal[
    "proprio_paciente",
    "representante_legal",
    "familiar_paciente_falecido",
    "terceiro_sem_procuracao",
]
TipoServicoProntuario = Literal["sus_publico", "privado_clinica_hospital"]
StatusAcessoProntuario = Literal[
    "direito_assegurado",
    "prazo_excedido",
    "recusa_irregular",
    "negado_sigilo",
    "fora_prazo_guarda",
]


class AcessoProntuarioInput(StrictZeroPIIModel):
    """Entrada estritamente anônima para direitos de acesso ao prontuário médico."""

    perfil_solicitante: PerfilSolicitanteProntuario = "proprio_paciente"
    tipo_servico: TipoServicoProntuario = "sus_publico"
    anos_desde_ultimo_registro: StrictInt = Field(default=0, ge=0, le=100)
    dias_corridos_desde_pedido: StrictInt = Field(default=0, ge=0, le=3650)
    houve_recusa_ou_cobranca_abusiva: StrictBool = False
    retencao_por_inadimplencia: StrictBool = False


class AcessoProntuarioResult(_OutModel):
    """Saída determinística sobre guarda e acesso ao prontuário (Lei 13.787 e LGPD)."""

    status: StatusAcessoProntuario
    acesso_garantido: bool
    guarda_minima_anos: int
    dentro_prazo_guarda: bool
    lgpd_prazo_dias: int
    prazo_lgpd_excedido: bool
    criterios_atendidos: list[str]
    alertas: list[str]
    passos_praticos: list[str]
    resumo: str
    nota_monitoramento_normativo: str = ""
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


ModoGestanteRaps = Literal["gestante_parto_neonatal", "saude_mental_raps"]
EtapaGestacao = Literal[
    "pre_natal",
    "vinculacao_maternidade",
    "parto_pos_parto",
    "triagem_neonatal",
]
PublicoRaps = Literal[
    "adulto_geral",
    "crianca_adolescente",
    "alcool_outras_drogas",
    "urgencia_crise",
]
ModalidadeInternacaoRaps = Literal[
    "nenhuma_ambulatorial",
    "voluntaria",
    "involuntaria",
    "compulsoria",
]
StatusGestanteRaps = Literal[
    "direito_assegurado",
    "atencao_ou_irregularidade",
    "prazo_excedido",
]


class AvaliarGestanteRapsInput(StrictZeroPIIModel):
    """Entrada estritamente anônima para direitos da gestante/neonatal e roteador RAPS."""

    modo: ModoGestanteRaps = "gestante_parto_neonatal"

    # Direitos da gestante, parto e triagem neonatal no SUS
    etapa_gestacao: EtapaGestacao = "vinculacao_maternidade"
    maternidade_vinculada_informada: StrictBool = True
    houve_recusa_vaga_ou_acompanhante: StrictBool = False

    # Roteador administrativo de saúde mental RAPS (zero triagem clínica)
    publico_raps: PublicoRaps = "adulto_geral"
    modalidade_internacao: ModalidadeInternacaoRaps = "nenhuma_ambulatorial"
    horas_desde_internacao_involuntaria: StrictInt = Field(default=0, ge=0, le=8760)
    comunicacao_mp_realizada: StrictBool = False
    unidade_exigiu_encaminhamento_caps: StrictBool = False


class AvaliarGestanteRapsResult(_OutModel):
    """Saída determinística sobre direitos da gestante, triagem neonatal e RAPS."""

    modo: ModoGestanteRaps
    status: StatusGestanteRaps
    porta_entrada_recomendada: str | None = None
    exige_encaminhamento_previo: bool | None = None
    prazo_comunicacao_mp_horas: int | None = None
    prazo_mp_excedido: bool | None = None
    direitos_garantidos: list[str]
    testes_neonatais_gratuitos: list[str]
    alertas: list[str]
    passos_praticos: list[str]
    resumo: str
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


TipoModeloRequerimento = Literal[
    "negativa_escrita_rn623",
    "nip_ans",
    "copia_prontuario_lgpd",
    "falta_medicamento_sus",
    "solicitacao_tfd",
    "manutencao_plano_arts_30_31",
]


class GerarRequerimentoInput(StrictZeroPIIModel):
    """Entrada estritamente anônima para geração local de modelos de requerimento."""

    tipo_modelo: TipoModeloRequerimento
    incluir_checklist_anexos: StrictBool = True


class GerarRequerimentoResult(_OutModel):
    """Modelo administrativo com placeholders neutros (sem coleta ou preenchimento de PII)."""

    tipo_modelo: TipoModeloRequerimento
    titulo: str
    destinatario_sugerido: str
    base_legal: str
    texto_modelo: str
    checklist_anexos: list[str]
    orientacao_envio: str
    placeholders_utilizados: list[str]
    resumo: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\ufeff]")
_STRICT_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_STRICT_BR_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998
_DOACAO_JANELA_12_MESES_DIAS = 365


def _reject_control_chars_in_mapping(data: Any) -> Any:
    if isinstance(data, Mapping):
        for k, v in data.items():
            if isinstance(v, str) and _CONTROL_CHARS_RE.search(v):
                raise ValueError(f"Campo '{k}' contém caractere de controle não permitido.")
    return data


def _parse_strict_calendar_date(raw: str, field_name: str) -> date:
    if _CONTROL_CHARS_RE.search(raw):
        raise ValueError(f"Campo '{field_name}' contém caractere de controle não permitido.")
    iso_match = _STRICT_ISO_DATE_RE.fullmatch(raw)
    br_match = _STRICT_BR_DATE_RE.fullmatch(raw)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
    elif br_match:
        d, m, y = int(br_match.group(1)), int(br_match.group(2)), int(br_match.group(3))
    else:
        raise ValueError(f"Data inválida em '{field_name}': use YYYY-MM-DD ou DD/MM/AAAA.")
    if y < _MIN_SAFE_YEAR or y > _MAX_SAFE_YEAR:
        raise ValueError(
            f"Ano fora da faixa segura em '{field_name}' ({_MIN_SAFE_YEAR}-{_MAX_SAFE_YEAR})."
        )
    try:
        return date(y, m, d)
    except ValueError as exc:
        raise ValueError(f"Data inexistente no calendário em '{field_name}': '{raw}'.") from exc


TipoDemandaRegulacao = Literal[
    "consulta_especializada",
    "exame_diagnostico",
    "cirurgia_eletiva",
    "oncologia_suspeita_ou_confirmada",
]
CanalPedidoRegulacao = Literal["nenhum", "lai_esic", "ouvsus_136"]
StatusPrazoRegulacao = Literal["nao_aplicavel", "no_prazo", "vencido"]


class FilaRegulacaoSusInput(StrictZeroPIIModel):
    """Entrada anônima para prazos de transparência em filas de regulação do SUS."""

    competencia: StrictStr | None = None
    tipo_demanda: TipoDemandaRegulacao
    data_solicitacao_fila: StrictStr | None = None
    data_protocolo_pedido_info: StrictStr | None = None
    canal_pedido: CanalPedidoRegulacao = "nenhum"
    houve_prorrogacao_justificada: StrictBool = False
    data_referencia: StrictStr

    @model_validator(mode="before")
    @classmethod
    def _check_raw_control_chars(cls, data: Any) -> Any:
        return _reject_control_chars_in_mapping(data)

    @field_validator("competencia")
    @classmethod
    def _validate_competencia(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("competencia não pode ser string vazia.")
        return value

    @field_validator("data_referencia")
    @classmethod
    def _validate_data_referencia(cls, value: str) -> str:
        _parse_strict_calendar_date(value, "data_referencia")
        return value

    @field_validator("data_solicitacao_fila", "data_protocolo_pedido_info")
    @classmethod
    def _validate_optional_dates(cls, value: str | None, info: Any) -> str | None:
        if value is not None:
            _parse_strict_calendar_date(value, str(info.field_name))
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> FilaRegulacaoSusInput:
        ref = _parse_strict_calendar_date(self.data_referencia, "data_referencia")
        if self.canal_pedido == "nenhum":
            if self.houve_prorrogacao_justificada:
                raise ValueError(
                    "houve_prorrogacao_justificada requer canal_pedido 'lai_esic' ou 'ouvsus_136'."
                )
            if self.data_protocolo_pedido_info is not None:
                raise ValueError(
                    "data_protocolo_pedido_info requer canal_pedido 'lai_esic' ou 'ouvsus_136'."
                )
        elif self.data_protocolo_pedido_info is None:
            raise ValueError(
                "data_protocolo_pedido_info é obrigatório quando canal_pedido "
                "é 'lai_esic' ou 'ouvsus_136'."
            )
        if self.data_solicitacao_fila is not None:
            sol = _parse_strict_calendar_date(self.data_solicitacao_fila, "data_solicitacao_fila")
            if sol > ref:
                raise ValueError("data_solicitacao_fila não pode ser posterior a data_referencia.")
        if self.data_protocolo_pedido_info is not None:
            prot = _parse_strict_calendar_date(
                self.data_protocolo_pedido_info, "data_protocolo_pedido_info"
            )
            if prot > ref:
                raise ValueError(
                    "data_protocolo_pedido_info não pode ser posterior a data_referencia."
                )
            # Nota: permite-se data_protocolo_pedido_info < data_solicitacao_fila para
            # pedidos gerais de transparência da fila protocolados antes de um encaminhamento.
        return self


class AlertaOncologiaSus(_OutModel):
    """Referência normativa oncológica (Leis nº 13.896/2019 e nº 12.732/2012)."""

    prazo_diagnostico_dias: int
    prazo_inicio_tratamento_dias: int
    base_legal: str
    filtro_cnes_recomendado: str
    mensagem: str


class FilaRegulacaoSusResult(_OutModel):
    """Saída determinística de transparência, prazos LAI/OuvSUS e escalonamento no SUS."""

    competencia: str
    provisional: bool
    tipo_demanda: TipoDemandaRegulacao
    canal_pedido: CanalPedidoRegulacao
    data_referencia_iso: str
    dias_na_fila: int | None
    prazo_lai_dias: int
    prorrogacao_lai_dias: int
    prazo_lai_maximo_dias: int
    prazo_lai_total_dias: int | None
    data_limite_lai: str | None
    dias_atraso_lai: int | None
    status_lai: StatusPrazoRegulacao
    prazo_ouvsus_dias: int
    prorrogacao_ouvsus_dias: int
    prazo_ouvsus_maximo_dias: int
    prazo_ouvsus_total_dias: int | None
    data_limite_ouvsus: str | None
    dias_atraso_ouvsus: int | None
    status_ouvsus: StatusPrazoRegulacao
    escalonamento_administrativo: list[ActionStep]
    alerta_oncologia_sus: AlertaOncologiaSus | None
    direitos_transparencia: list[str]
    base_legal: str
    citacoes: list[LegalCitation]
    aviso_nao_medico: str
    aviso_zero_pii: str
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


CategoriaIntervaloDoacao = Literal["masculino", "feminino"]
VinculoTrabalhistaDoacao = Literal["clt", "servidor_federal", "outro_regime"]
EnquadramentoEtariaSangue = Literal[
    "elegivel_etariamente",
    "menor_idade_administrativa",
    "primeira_doacao_acima_limite_etaria",
    "acima_idade_maxima_administrativa",
]
EnquadramentoEtariaRedome = Literal[
    "elegivel_cadastro",
    "permanencia_ativa",
    "fora_faixa_etaria_cadastro",
]


class DoacaoSangueMedulaInput(StrictZeroPIIModel):
    """Entrada estritamente administrativa para intervalos e direitos de doação."""

    competencia: StrictStr | None = None
    categoria_intervalo: CategoriaIntervaloDoacao
    idade_anos: StrictInt = Field(ge=0, le=120)
    ja_doou_sangue_antes: StrictBool = False
    data_ultima_doacao_sangue: StrictStr | None = None
    doacoes_sangue_ultimos_12_meses: StrictInt = Field(default=0, ge=0, le=20)
    vinculo_trabalhista: VinculoTrabalhistaDoacao = "clt"
    ja_cadastrado_redome: StrictBool = False
    data_referencia: StrictStr

    @model_validator(mode="before")
    @classmethod
    def _check_raw_control_chars(cls, data: Any) -> Any:
        return _reject_control_chars_in_mapping(data)

    @field_validator("competencia")
    @classmethod
    def _validate_competencia(cls, value: str | None) -> str | None:
        if value is not None and not value:
            raise ValueError("competencia não pode ser string vazia.")
        return value

    @field_validator("data_referencia")
    @classmethod
    def _validate_data_referencia(cls, value: str) -> str:
        _parse_strict_calendar_date(value, "data_referencia")
        return value

    @field_validator("data_ultima_doacao_sangue")
    @classmethod
    def _validate_ultima_doacao(cls, value: str | None) -> str | None:
        if value is not None:
            _parse_strict_calendar_date(value, "data_ultima_doacao_sangue")
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> DoacaoSangueMedulaInput:
        ref = _parse_strict_calendar_date(self.data_referencia, "data_referencia")
        if not self.ja_doou_sangue_antes:
            if self.data_ultima_doacao_sangue is not None:
                raise ValueError(
                    "data_ultima_doacao_sangue não deve ser informada quando "
                    "ja_doou_sangue_antes=False."
                )
            if self.doacoes_sangue_ultimos_12_meses > 0:
                raise ValueError(
                    "doacoes_sangue_ultimos_12_meses deve ser 0 quando ja_doou_sangue_antes=False."
                )
        if self.data_ultima_doacao_sangue is not None:
            ult = _parse_strict_calendar_date(
                self.data_ultima_doacao_sangue, "data_ultima_doacao_sangue"
            )
            if ult > ref:
                raise ValueError(
                    "data_ultima_doacao_sangue não pode ser posterior a data_referencia."
                )
            # Fronteira estrita de calendário UTC: 0 <= (ref - ult).days < 365
            # exige ao menos 1 doação registrada nos últimos 12 meses.
            if (ref - ult).days < _DOACAO_JANELA_12_MESES_DIAS and (
                self.doacoes_sangue_ultimos_12_meses == 0
            ):
                raise ValueError(
                    "doacoes_sangue_ultimos_12_meses deve ser >= 1 quando "
                    "data_ultima_doacao_sangue estiver nos últimos 365 dias."
                )
        return self


class SangueAdministrativoResult(_OutModel):
    """Parâmetros administrativos de intervalo e idade para doação de sangue."""

    enquadramento_etaria_administrativo: EnquadramentoEtariaSangue
    requer_autorizacao_responsavel: bool
    intervalo_minimo_dias: int
    max_doacoes_12_meses: int
    doacoes_restantes_12_meses: int
    data_proxima_janela_administrativa: str | None
    janela_intervalo_liberada: bool | None
    limite_anual_atingido: bool


class MedulaRedomeResult(_OutModel):
    """Parâmetros etários administrativos do REDOME e isenção em concursos federais."""

    enquadramento_etaria_cadastro: EnquadramentoEtariaRedome
    idade_minima_cadastro_anos: int
    idade_maxima_cadastro_anos: int
    idade_permanencia_anos: int
    isencao_concurso_federal_referencia: str


class DireitosTrabalhistasDoacaoResult(_OutModel):
    """Direito administrativo de folga remunerada para doação voluntária de sangue."""

    vinculo_trabalhista: VinculoTrabalhistaDoacao
    folga_dias_por_12_meses: int | None
    base_legal_folga: str
    observacao: str


class DoacaoSangueMedulaResult(_OutModel):
    """Saída determinística administrativa sobre doação de sangue e medula (zero triagem)."""

    competencia: str
    provisional: bool
    data_referencia_iso: str
    sangue: SangueAdministrativoResult
    medula_ossea_redome: MedulaRedomeResult
    direitos_trabalhistas: DireitosTrabalhistasDoacaoResult
    filtro_cnes_recomendado: str
    nota_nao_discriminacao_adi_5543: str
    nota_transicao_normativa_2026: str
    base_legal: str
    citacoes: list[LegalCitation]
    aviso_nao_medico: str
    aviso_zero_pii: str
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "AcessoProntuarioInput",
    "AcessoProntuarioResult",
    "AlertaOncologiaSus",
    "AvaliarGestanteRapsInput",
    "AvaliarGestanteRapsResult",
    "CanalPedidoRegulacao",
    "CategoriaIntervaloDoacao",
    "DireitosPacienteInput",
    "DireitosPacienteResult",
    "DireitosTrabalhistasDoacaoResult",
    "DoacaoSangueMedulaInput",
    "DoacaoSangueMedulaResult",
    "EnquadramentoEtariaRedome",
    "EnquadramentoEtariaSangue",
    "EtapaGestacao",
    "EtapaOncologia",
    "FilaRegulacaoSusInput",
    "FilaRegulacaoSusResult",
    "GerarRequerimentoInput",
    "GerarRequerimentoResult",
    "MedulaRedomeResult",
    "ModalidadeInternacaoRaps",
    "ModoDireitosPaciente",
    "ModoGestanteRaps",
    "PerfilAcompanhante",
    "PerfilSolicitanteProntuario",
    "PublicoRaps",
    "RedeAtendimentoOncologia",
    "SangueAdministrativoResult",
    "StatusAcessoProntuario",
    "StatusDireitosPaciente",
    "StatusGestanteRaps",
    "StatusPrazoRegulacao",
    "TipoDemandaRegulacao",
    "TipoModeloRequerimento",
    "TipoServicoAcompanhante",
    "TipoServicoProntuario",
    "VinculoTrabalhistaDoacao",
]
