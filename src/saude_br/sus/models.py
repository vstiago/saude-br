"""Modelos Pydantic v2 Zero-PII para Farmácia Popular, RENAME/CEAF e Falta no SUS."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    ValidationInfo,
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
from saude_br.core.zero_pii import StrictZeroPIIModel, scan_payload_zero_pii


class _OutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


PfpbTipoSolicitacao = Literal[
    "medicamento_continuo",
    "diabetes_dcv_dapagliflozina",
    "anticoncepcional",
    "fralda_geriatrica",
    "dignidade_menstrual",
]

PfpbIndicacao = Literal[
    "hipertensao",
    "diabetes",
    "diabetes_dcv",
    "asma",
    "osteoporose",
    "dislipidemia",
    "rinite",
    "parkinson",
    "glaucoma",
    "anticoncepcao",
    "incontinencia_fraldas",
    "dignidade_menstrual",
    "outra_fora_elenco",
]

SusStatus = Literal[
    "direito_configurado",
    "requer_documentacao",
    "via_administrativa_ou_judicial",
    "via_judicial_excepcional",
    "fora_do_elenco_ou_criterio",
]


class FarmaciaPopularInput(StrictZeroPIIModel):
    tipo_solicitacao: PfpbTipoSolicitacao = "medicamento_continuo"
    indicacao_clinica: PfpbIndicacao = "hipertensao"
    idade: int = Field(default=40, ge=0, le=120)
    cpf_regular: bool = True
    possui_receita_valida: bool = True
    origem_receita: Literal["sus", "particular", "sem_receita"] = "sus"
    dias_desde_emissao_receita: int = Field(default=15, ge=0, le=1000)
    pcd_com_laudo: bool = False
    retirada_por_terceiro: bool = False
    possui_procuracao_ou_responsavel_legal: bool = False
    pessoa_que_menstrua: bool = False
    cadunico_ativo: bool = False
    renda_familiar_total: Decimal = Field(default=Decimal("0.00"), ge=0)
    numero_membros_familia: int = Field(default=1, ge=1, le=30)
    estudante_rede_publica: bool = False
    situacao_rua: bool = False
    possui_autorizacao_meu_sus: bool = False
    dias_desde_emissao_autorizacao: int = Field(default=0, ge=0, le=1000)


class FarmaciaPopularResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SusStatus
    elegivel: bool
    gratuidade_percentual: int
    total_itens_gratuitos_programa: int
    validade_documento_dias: int
    documento_dentro_validade: bool
    quantidade_orientativa: str
    itens_relacionados: list[str]
    resumo: str
    criterios_atendidos: list[str]
    pendencias: list[str]
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


_CONITEC_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class AcessoRenameFaltaSusInput(StrictZeroPIIModel):
    componente_suspeito: Literal[
        "nao_sei",
        "cbaf_basico",
        "cesaf_estrategico",
        "ceaf_especializado",
        "oncologia_cacon_unacon",
        "hospitalar",
        "nao_incorporado",
    ] = "nao_sei"
    grupo_ceaf: Literal["nao_informado", "grupo_1a", "grupo_1b", "grupo_2", "grupo_3"] = (
        "nao_informado"
    )
    consta_na_rename: bool = True
    possui_registro_anvisa: bool = True
    possui_prescricao_dcb: bool = True
    possui_lme_preenchido: bool = False
    dias_desde_emissao_lme: int = Field(default=0, ge=0, le=1000)
    possui_exames_pcdt: bool = False
    possui_tcle: bool = False
    houve_falta_ou_negativa: bool = False
    possui_negativa_escrita: bool = False
    custo_anual_estimado: Decimal = Field(default=Decimal("0.00"), ge=0)
    renda_familiar_sm: Decimal = Field(default=Decimal("1.0"), ge=0)
    tratamento_oncologico: bool = False
    pcdt_slug: str | None = Field(default=None, max_length=64)
    tipo_solicitacao: Literal["abertura", "renovacao"] = "abertura"
    medicamento_ou_tecnologia: StrictStr | None = Field(default=None, max_length=120)

    @field_validator("medicamento_ou_tecnologia", mode="before")
    @classmethod
    def _validate_strict_medicamento_ou_tecnologia(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("medicamento_ou_tecnologia deve ser string ou nulo.")
        if _CONITEC_CONTROL_CHARS_RE.search(value):
            raise ValueError("medicamento_ou_tecnologia não aceita caracteres de controle ASCII.")
        if len(value) > 120:
            raise ValueError("medicamento_ou_tecnologia excede o limite de 120 caracteres.")
        return value


class PcdtChecklistItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str
    titulo: str
    grupo_ceaf_predominante: str
    portaria_oficial: str
    orgao_emissor: str
    url_oficial: str
    exige_tcle: bool
    validade_exames_meses: int
    tipo_solicitacao: Literal["abertura", "renovacao"]
    documentos_base_ceaf: list[str]
    documentos_especificos: list[str]
    exames_previstos_protocolo: list[str]
    documentos_renovacao: list[str]
    observacoes_administrativas: list[str]
    checklist_imprimivel_texto: str


class ConsultarChecklistPcdtInput(StrictZeroPIIModel):
    pcdt_slug: str | None = Field(default=None, max_length=64)
    consulta: str | None = Field(default=None, max_length=120)
    tipo_solicitacao: Literal["abertura", "renovacao"] = "abertura"


class ConsultarChecklistPcdtResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    versao_catalogo: str
    fonte_geral: str
    aviso_etico: str
    tipo_solicitacao: Literal["abertura", "renovacao"]
    lme_validade_protocolo_dias: int
    lme_vigencia_meses: int
    total_encontrados: int
    checklists: list[PcdtChecklistItemResult] = Field(default_factory=list)
    resumo: str
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


class AcessoRenameFaltaSusResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: SusStatus
    componente_rename: str
    nome_componente: str
    ente_financiador: str
    local_retirada: str
    exige_lme: bool
    lme_valido: bool | None = None
    competencia_judicial_sugerida: str | None = None
    teto_competencia_federal_anual_brl: str
    cabe_juizado_60sm: bool
    elegivel_defensoria_referencia: bool
    documentos_exigidos: list[str]
    checklist_pcdt: PcdtChecklistItemResult | None = None
    conitec_matches: list[ConitecPcdtItem] = Field(default_factory=list)
    nota_conitec: str | None = None
    resumo: str
    pendencias: list[str]
    prazos_legais: list[StatutoryDeadline]
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


_VALID_UFS: frozenset[str] = frozenset(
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


class BuscarFarmaciasPfpbInput(StrictZeroPIIModel):
    uf: str = Field(..., min_length=2, max_length=2)
    municipio: str | None = Field(default=None, max_length=120)
    busca_nome: str | None = Field(default=None, max_length=120)
    limite: int = Field(default=20, ge=1, le=50)

    @field_validator("uf")
    @classmethod
    def _normalize_uf(cls, value: str) -> str:
        uf_norm = value.strip().upper()
        if uf_norm not in _VALID_UFS:
            raise ValueError(f"UF inválida: {value!r}.")
        return uf_norm


class FarmaciaCredenciadaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cnpj: str
    nome_fantasia: str
    uf: str
    municipio: str
    bairro: str
    endereco: str
    cep: str
    telefone: str


class BuscarFarmaciasPfpbResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    uf: str
    total_encontradas: int
    farmacias: list[FarmaciaCredenciadaItem] = Field(default_factory=list)
    fonte_dados: str
    aviso_estoque_e_receita: str
    citacoes: list[LegalCitation] = Field(default_factory=list)
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


ModalTransporteTfd = Literal["terrestre", "fluvial", "aereo"]

_TFD_STRICT_DEC_RE = re.compile(r"^[+-]?[0-9]+(?:[.,][0-9]+)?$")


class AvaliarTfdSusInput(StrictZeroPIIModel):
    distancia_km: Decimal = Field(..., ge=Decimal("0"), le=Decimal("10000"), allow_inf_nan=False)
    deslocamento_regiao_metropolitana: StrictBool = False
    meios_tratamento_esgotados_municipio_origem: StrictBool = True
    atendimento_em_unidade_sus_ou_conveniada: StrictBool = True
    possui_agendamento_ou_referencia_sus: StrictBool = True
    necessita_pernoite: StrictBool = False
    necessita_acompanhante: StrictBool = False
    possui_justificativa_medica_acompanhante: StrictBool = False
    modal_transporte_indicado: ModalTransporteTfd = "terrestre"

    @field_validator("distancia_km", mode="before")
    @classmethod
    def _validate_strict_distancia(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("distancia_km não aceita valor booleano.")
        if isinstance(value, float):
            raise ValueError("distancia_km não aceita float; use Decimal, str ou int exato.")
        if isinstance(value, Decimal):
            return value
        if isinstance(value, int):
            return Decimal(value)
        if isinstance(value, str):
            raw = value.strip()
            if not _TFD_STRICT_DEC_RE.fullmatch(raw):
                raise ValueError(
                    "distancia_km deve seguir formato decimal ASCII simples "
                    "(ex.: '50', '50.00' ou '50,00')."
                )
            return Decimal(raw.replace(",", "."))
        raise ValueError("distancia_km deve ser Decimal, int ou str decimal válido.")


class AvaliarTfdSusResult(_OutModel):
    status: SusStatus
    elegivel: bool
    distancia_km: str
    distancia_minima_km: int
    distancia_atendida: bool
    acompanhante_elegivel: bool
    beneficios_previstos: list[str]
    documentos_exigidos: list[str]
    criterios_atendidos: list[str]
    pendencias: list[str]
    alertas: list[str]
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


_LME_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LME_MIN_SAFE_YEAR = 1900
_LME_MAX_SAFE_YEAR = 9998


def _validate_strict_lme_date(value: Any, field_name: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise ValueError(f"{field_name} não aceita datetime; use date ou string ISO AAAA-MM-DD.")
    if isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        if not _LME_STRICT_ISO_DATE_RE.fullmatch(value):
            raise ValueError(
                f"{field_name} deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras."
            )
        parsed = date.fromisoformat(value)
    else:
        raise ValueError(f"{field_name} deve ser date ou string ISO AAAA-MM-DD.")
    if parsed.year < _LME_MIN_SAFE_YEAR or parsed.year > _LME_MAX_SAFE_YEAR:
        raise ValueError(
            f"{field_name} deve estar entre os anos {_LME_MIN_SAFE_YEAR} e {_LME_MAX_SAFE_YEAR}."
        )
    return parsed


_LME_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


class CalendarioLmeCeafInput(StrictZeroPIIModel):
    data_emissao_lme: date | None = None
    data_inicio_vigencia: date | None = None
    pcdt_slug: StrictStr | None = Field(default=None, max_length=80)
    gerar_ics: StrictBool = False

    @field_validator("data_emissao_lme", "data_inicio_vigencia", mode="before")
    @classmethod
    def _validate_strict_dates(cls, value: Any, info: ValidationInfo) -> date | None:
        return _validate_strict_lme_date(value, info.field_name or "data")

    @field_validator("pcdt_slug", mode="before")
    @classmethod
    def _validate_strict_pcdt_slug(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("pcdt_slug deve ser string ou nulo.")
        if _LME_CONTROL_CHARS_RE.search(value):
            raise ValueError("pcdt_slug não aceita caracteres de controle.")
        if len(value) > 80:
            raise ValueError("pcdt_slug excede o limite de 80 caracteres.")
        return value


class CalendarioLmeCeafResult(_OutModel):
    data_emissao_lme_iso: str | None = None
    data_limite_protocolo_iso: str | None = None
    data_inicio_vigencia_iso: str | None = None
    data_inicio_renovacao_sugerida_iso: str | None = None
    data_protocolo_renovacao_sugerida_iso: str | None = None
    data_fim_vigencia_iso: str | None = None
    validade_exames_pcdt_meses: int | None = None
    pcdt_encontrado: bool = False
    ics_conteudo: str | None = None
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


OpmSubgrupo = Literal["todos", "0701", "0702"]
OpmViaRoteamento = Literal["cer_oficina_ortopedica", "servico_ostomizados"]

_OPM_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_OPM_EXACT_CODE_RE = re.compile(r"^07[0-9]{8}$")


class ConsultarOpmSigtapInput(StrictZeroPIIModel):
    consulta: StrictStr = Field(..., min_length=2, max_length=120)
    subgrupo: OpmSubgrupo = "todos"
    limite: int = Field(default=15, strict=True, ge=1, le=50)

    @model_validator(mode="before")
    @classmethod
    def _reject_pii(cls, data: Any) -> Any:
        # Códigos oficiais SIGTAP Grupo 07 têm 10 dígitos iniciados por "07" (DDD inexistente),
        # que sem essa exceção estreita colidem com a heurística de telefone fixo de 10 dígitos.
        if isinstance(data, BaseModel):
            raw_map: dict[Any, Any] = dict(data.model_dump())
        elif hasattr(data, "items") and callable(data.items):
            raw_map = dict(data.items())
        else:
            return data
        consulta_val = raw_map.get("consulta")
        if (
            isinstance(consulta_val, str)
            and not _OPM_CONTROL_CHARS_RE.search(consulta_val)
            and _OPM_EXACT_CODE_RE.fullmatch(consulta_val.strip())
        ):
            masked = dict(raw_map)
            masked["consulta"] = "sigtap_opm_code"
            scan_payload_zero_pii(masked)
            return data
        scan_payload_zero_pii(raw_map)
        return data

    @field_validator("consulta", mode="before")
    @classmethod
    def _validate_strict_consulta(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("consulta deve ser string.")
        if _OPM_CONTROL_CHARS_RE.search(value):
            raise ValueError("consulta não aceita caracteres de controle ASCII.")
        trimmed = value.strip()
        if len(trimmed) < 2 or len(trimmed) > 120:
            raise ValueError("consulta deve ter entre 2 e 120 caracteres.")
        return trimmed

    @field_validator("limite", mode="before")
    @classmethod
    def _validate_strict_limite(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("limite deve ser inteiro estrito (sem booleano, float ou string).")
        return value


class OpmSigtapItem(_OutModel):
    co_procedimento: str
    no_procedimento: str
    subgrupo: str
    no_subgrupo: str
    co_forma_organizacao: str
    no_forma_organizacao: str
    modalidades: list[str]
    valor_sa_centavos: int
    valor_sh_centavos: int
    valor_sp_centavos: int
    valor_sa_brl: str
    valor_sh_brl: str
    valor_sp_brl: str
    competencia: str
    via_roteamento: OpmViaRoteamento
    filtro_cnes_recomendado: Literal["cer"] = "cer"


class OpmRoteiroAcesso(_OutModel):
    via: OpmViaRoteamento
    titulo: str
    fluxo_administrativo: list[str]
    filtro_cnes_recomendado: Literal["cer"] = "cer"
    observacao_gratuidade: str


class ConsultarOpmSigtapResult(_OutModel):
    consulta: str
    subgrupo_filtrado: OpmSubgrupo
    limite: int
    fonte_dados: Literal["sqlite_local", "payload_local", "catalogo_nao_baixado"]
    competencia: str | None = None
    total_encontrados: int
    procedimentos: list[OpmSigtapItem] = Field(default_factory=list)
    roteiro_acesso: OpmRoteiroAcesso
    filtro_cnes_recomendado: Literal["cer"] = "cer"
    checklist_documental: list[str]
    aviso_nao_clinico: str
    aviso_valores_sigtap: str
    resumo: str
    nota_monitoramento_normativo: str = ""
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


ConitecTipoDocumento = Literal[
    "pcdt",
    "ddt",
    "protocolo_uso",
    "diretriz",
    "recomendacao_tecnologia",
]
ConitecTipoDocumentoFiltro = Literal[
    "todos",
    "pcdt",
    "ddt",
    "protocolo_uso",
    "diretriz",
    "recomendacao_tecnologia",
]
ConitecStatusRecomendacao = Literal[
    "incorporado",
    "nao_incorporado",
    "em_analise",
    "excluido",
    "vigente",
]
ConitecStatusFiltro = Literal[
    "todos",
    "incorporado",
    "nao_incorporado",
    "em_analise",
    "excluido",
    "vigente",
]


class ConsultarConitecPcdtsInput(StrictZeroPIIModel):
    consulta: StrictStr = Field(..., min_length=2, max_length=120)
    status: ConitecStatusFiltro = "todos"
    tipo_documento: ConitecTipoDocumentoFiltro = "todos"
    limite: int = Field(default=15, strict=True, ge=1, le=50)

    @field_validator("consulta", mode="before")
    @classmethod
    def _validate_strict_consulta(cls, value: Any) -> Any:
        if not isinstance(value, str):
            raise ValueError("consulta deve ser string.")
        if _CONITEC_CONTROL_CHARS_RE.search(value):
            raise ValueError("consulta não aceita caracteres de controle ASCII.")
        trimmed = value.strip()
        if len(trimmed) < 2 or len(trimmed) > 120:
            raise ValueError("consulta deve ter entre 2 e 120 caracteres.")
        return trimmed

    @field_validator("limite", mode="before")
    @classmethod
    def _validate_strict_limite(cls, value: Any) -> Any:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("limite deve ser inteiro estrito (sem booleano, float ou string).")
        return value


class ConitecPcdtItem(_OutModel):
    id_registro: str
    titulo: str
    tipo_documento: ConitecTipoDocumento
    portaria_vigente: str
    data_publicacao: str | None = None
    status_recomendacao: ConitecStatusRecomendacao
    tecnologia_ou_condicao: str
    url_oficial: str


class ConsultarConitecPcdtsResult(_OutModel):
    consulta: str
    status_filtrado: ConitecStatusFiltro
    tipo_documento_filtrado: ConitecTipoDocumentoFiltro
    limite: int
    fonte_dados: Literal["sqlite_local", "payload_local", "catalogo_nao_baixado"]
    data_atualizacao: str | None = None
    total_encontrados: int
    registros: list[ConitecPcdtItem] = Field(default_factory=list)
    aviso_nao_clinico: str
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "AcessoRenameFaltaSusInput",
    "AcessoRenameFaltaSusResult",
    "AvaliarTfdSusInput",
    "AvaliarTfdSusResult",
    "BuscarFarmaciasPfpbInput",
    "BuscarFarmaciasPfpbResult",
    "CalendarioLmeCeafInput",
    "CalendarioLmeCeafResult",
    "ConitecPcdtItem",
    "ConitecStatusFiltro",
    "ConitecStatusRecomendacao",
    "ConitecTipoDocumento",
    "ConitecTipoDocumentoFiltro",
    "ConsultarChecklistPcdtInput",
    "ConsultarChecklistPcdtResult",
    "ConsultarConitecPcdtsInput",
    "ConsultarConitecPcdtsResult",
    "ConsultarOpmSigtapInput",
    "ConsultarOpmSigtapResult",
    "FarmaciaCredenciadaItem",
    "FarmaciaPopularInput",
    "FarmaciaPopularResult",
    "ModalTransporteTfd",
    "OpmRoteiroAcesso",
    "OpmSigtapItem",
    "OpmSubgrupo",
    "OpmViaRoteamento",
    "PcdtChecklistItemResult",
    "PfpbIndicacao",
    "PfpbTipoSolicitacao",
    "SusStatus",
]
