"""Modelos Pydantic v2 Zero-PII para Direitos do Paciente (Oncologia 30/60d e Acompanhante)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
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


__all__ = [
    "AcessoProntuarioInput",
    "AcessoProntuarioResult",
    "AvaliarGestanteRapsInput",
    "AvaliarGestanteRapsResult",
    "DireitosPacienteInput",
    "DireitosPacienteResult",
    "EtapaGestacao",
    "EtapaOncologia",
    "GerarRequerimentoInput",
    "GerarRequerimentoResult",
    "ModalidadeInternacaoRaps",
    "ModoDireitosPaciente",
    "ModoGestanteRaps",
    "PerfilAcompanhante",
    "PerfilSolicitanteProntuario",
    "PublicoRaps",
    "RedeAtendimentoOncologia",
    "StatusAcessoProntuario",
    "StatusDireitosPaciente",
    "StatusGestanteRaps",
    "TipoModeloRequerimento",
    "TipoServicoAcompanhante",
    "TipoServicoProntuario",
]
