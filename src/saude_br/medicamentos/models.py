"""Modelos Pydantic v2 Zero-PII para consulta unificada de medicamentos e auditoria CMED."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, field_validator

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    EmergencyChannel,
    LegalCitation,
)
from saude_br.core.params import ClasseRegulatoriaControlado, load_icms_uf
from saude_br.core.zero_pii import StrictZeroPIIModel


class _OutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_uf(value: str) -> str:
    uf = value.strip().upper()
    valid = set(load_icms_uf().ufs.keys())
    if uf not in valid:
        raise ValueError(f"UF inválida: '{value}'. Informe uma sigla brasileira válida (ex.: SP).")
    return uf


class ConsultarMedicamentoInput(StrictZeroPIIModel):
    """Entrada anônima para busca unificada ANVISA + CMED + RENAME + Farmácia Popular."""

    consulta: str = Field(..., min_length=2, max_length=120)
    uf: str = Field(default="SP", min_length=2, max_length=2)
    limite: int = Field(default=10, ge=1, le=30)

    @field_validator("uf")
    @classmethod
    def _check_uf(cls, value: str) -> str:
        return _validate_uf(value)


class AuditarPrecoCmedInput(StrictZeroPIIModel):
    """Entrada anônima para auditoria de sobrepreço frente ao teto CMED (PMC/PMVG)."""

    consulta: str = Field(..., min_length=2, max_length=120)
    preco_cobrado: Decimal = Field(..., gt=0)
    uf: str = Field(default="SP", min_length=2, max_length=2)
    compra_publica_pmvg: bool = False
    pmc_teto_override: Decimal | None = Field(default=None, gt=0)

    @field_validator("uf")
    @classmethod
    def _check_uf(cls, value: str) -> str:
        return _validate_uf(value)


class ClassificacaoReceitaInfo(_OutModel):
    """Classificação regulatória/sanitária de receita (sem orientação clínica)."""

    classe_regulatoria: ClasseRegulatoriaControlado
    classes_detectadas: list[ClasseRegulatoriaControlado] = Field(default_factory=list)
    tipo_receita_wbs52: TipoReceita | None = None
    validade_dias: int | None = None
    retencao_receita: bool
    exigencia_documental: str
    norma_base: str
    versao_lista_regulatoria: str
    data_atualizacao_lista: str
    rota_validador_receitas: str = "/validador-receitas/"
    nota_dispensacao: str
    observacoes_adendo: list[str] = Field(default_factory=list)


class MedicamentoMatchItem(_OutModel):
    principio_ativo: str
    principio_ativo_norm: str
    shard_key: str
    score: int
    farmacia_popular_gratuito: bool
    rename_cbaf: bool
    rename_cesaf: bool
    rename_ceaf: bool
    tem_generico: bool
    tem_preco_cmed: bool
    genericos_amostra: list[str] = Field(default_factory=list)
    similares_amostra: list[str] = Field(default_factory=list)
    pmc_uf_brl: str | None = None
    pmc_aliquota_usada: str | None = None
    pmvg_0_brl: str | None = None
    rename_componentes: list[str] = Field(default_factory=list)
    classificacao_receita: ClassificacaoReceitaInfo


class ConsultarMedicamentoResult(_OutModel):
    consulta_normalizada: str
    uf: str
    icms_uf_pct: str
    resultados: list[MedicamentoMatchItem]
    total_encontrados: int
    resumo: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


class AuditarPrecoCmedResult(_OutModel):
    status: Literal["dentro_do_teto", "acima_do_teto", "sem_referencia_cmed"]
    consulta_normalizada: str
    uf: str
    tipo_teto: Literal["PMC", "PMVG"]
    aliquota_icms_usada: str | None = None
    preco_cobrado_brl: str
    teto_cmed_brl: str | None = None
    diferenca_brl: str | None = None
    percentual_acima: str | None = None
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


TipoReceita = Literal[
    "simples",
    "antimicrobiano",
    "controle_especial_c1",
    "notificacao_b1_b2_azul",
    "notificacao_a_amarela",
    "retinoide_c2",
    "farmacia_popular_geral",
    "farmacia_popular_anticoncepcional",
]

FormatoReceita = Literal[
    "fisica",
    "digital_icp_brasil",
    "digital_sem_icp_brasil",
]

StatusValidacaoReceita = Literal[
    "valida",
    "vencida",
    "formato_invalido",
    "regular_com_ressalvas",
]


_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998


class ValidarReceitaInput(StrictZeroPIIModel):
    """Entrada anônima para validação administrativa de regras e validade de receitas."""

    tipo_receita: TipoReceita = "simples"
    data_emissao: date | None = None
    dias_desde_emissao: StrictInt | None = Field(default=None, ge=0, le=3650)
    formato_receita: FormatoReceita = "fisica"
    uso_em_outra_uf: StrictBool = False
    uso_prolongado_ou_anticonvulsivante: StrictBool = False

    @field_validator("data_emissao", mode="before")
    @classmethod
    def _validate_strict_data_emissao(cls, value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            raise ValueError("data_emissao não aceita datetime; use date ou string ISO AAAA-MM-DD.")
        if isinstance(value, date):
            parsed = value
        elif isinstance(value, str):
            if not _STRICT_ISO_DATE_RE.fullmatch(value):
                raise ValueError(
                    "data_emissao deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras."
                )
            parsed = date.fromisoformat(value)
        else:
            raise ValueError("data_emissao deve ser date ou string ISO AAAA-MM-DD.")
        if parsed.year < _MIN_SAFE_YEAR or parsed.year > _MAX_SAFE_YEAR:
            raise ValueError(
                f"data_emissao deve estar entre os anos {_MIN_SAFE_YEAR} e {_MAX_SAFE_YEAR}."
            )
        return parsed


class ValidarReceitaResult(_OutModel):
    """Resultado determinístico e estritamente administrativo da validação da receita."""

    status: StatusValidacaoReceita
    tipo_receita: TipoReceita
    receita_valida: bool
    validade_dias: int | None = None
    dias_restantes_ou_vencidos: int | None = None
    data_limite_iso: str | None = None
    quantidade_maxima_tratamento_dias: int | None = None
    retencao_via_obrigatoria: bool
    validade_nacional_outra_uf: bool
    exige_assinatura_icp_brasil: bool
    criterios_atendidos: list[str]
    alertas: list[str]
    pendencias: list[str]
    resumo: str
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

CanalRetirada = Literal[
    "Farmácia Credenciada PFPB",
    "UBS / CBAF",
    "CEAF / LME",
    "CESAF",
    "Varejo",
    "Não encontrado",
]

ReferenciaFonteCesta = Literal["preco_pago", "teto_cmed_pmc", "indisponivel"]
BaseCalculoEconomiaCesta = Literal["preco_pago", "teto_cmed_pmc", "misto", "indisponivel"]
CorrespondenciaApresentacaoCesta = Literal[
    "exata_concentracao",
    "principio_ativo",
    "concentracao_nao_encontrada",
    "indisponivel",
]

_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_STRICT_ASCII_DECIMAL_RE = re.compile(r"^[+-]?[0-9]+(?:[.,][0-9]+)?$")
_MAX_PRECO_REFERENCIA_BRL = Decimal("1000000")


def _parse_strict_preco_referencia_brl(value: Any) -> Decimal | None:
    """Valida preço unitário opcional em BRL (ASCII estrito, >= 0, <= 1.000.000, até 2 casas)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("'preco_referencia_pago_brl' não aceita valor booleano.")
    if isinstance(value, float):
        raise ValueError(
            "'preco_referencia_pago_brl' não aceita float; use Decimal ou string ASCII."
        )
    if isinstance(value, int):
        if value < 0:
            raise ValueError("'preco_referencia_pago_brl' não pode ser negativo.")
        dec = Decimal(value)
        if dec > _MAX_PRECO_REFERENCIA_BRL:
            raise ValueError("'preco_referencia_pago_brl' não pode exceder R$ 1.000.000,00.")
        return dec
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("'preco_referencia_pago_brl' deve ser número finito.")
        if value.is_signed():
            raise ValueError("'preco_referencia_pago_brl' não aceita valor negativo ou -0.")
        exp = value.as_tuple().exponent
        if isinstance(exp, int) and exp < -2:
            raise ValueError(
                "'preco_referencia_pago_brl' aceita no máximo 2 casas decimais (centavos exatos)."
            )
        if value > _MAX_PRECO_REFERENCIA_BRL:
            raise ValueError("'preco_referencia_pago_brl' não pode exceder R$ 1.000.000,00.")
        return value
    if isinstance(value, str):
        if _CTRL_CHAR_RE.search(value):
            raise ValueError(
                "'preco_referencia_pago_brl' não pode conter caracteres de controle ASCII."
            )
        if not _STRICT_ASCII_DECIMAL_RE.fullmatch(value):
            raise ValueError(
                "'preco_referencia_pago_brl' deve seguir formato decimal ASCII estrito "
                "(ex.: '29.90' ou '29,90')."
            )
        if value.startswith("-"):
            raise ValueError("'preco_referencia_pago_brl' não aceita valor negativo ou -0.")
        normalized = value.replace(",", ".")
        if "." in normalized and len(normalized.split(".", 1)[1]) > 2:
            raise ValueError(
                "'preco_referencia_pago_brl' aceita no máximo 2 casas decimais (centavos exatos)."
            )
        dec = Decimal(normalized)
        if not dec.is_finite() or dec > _MAX_PRECO_REFERENCIA_BRL:
            raise ValueError("'preco_referencia_pago_brl' não pode exceder R$ 1.000.000,00.")
        return dec
    raise ValueError("'preco_referencia_pago_brl' deve ser Decimal, int, string ASCII ou None.")


class ItemCestaMedicamentoInput(StrictZeroPIIModel):
    """Item anônimo de uma cesta de medicamentos (sem dados pessoais ou clínicos)."""

    consulta: StrictStr
    caixas_por_mes: StrictInt = Field(ge=1, le=30)
    preco_referencia_pago_brl: Decimal | None = None

    @field_validator("consulta", mode="before")
    @classmethod
    def _validate_consulta_strict(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("'consulta' deve ser string.")
        if _CTRL_CHAR_RE.search(value):
            raise ValueError("'consulta' não pode conter caracteres de controle ASCII.")
        stripped = value.strip()
        if not (2 <= len(stripped) <= 120):
            raise ValueError("'consulta' deve ter entre 2 e 120 caracteres.")
        return stripped

    @field_validator("preco_referencia_pago_brl", mode="before")
    @classmethod
    def _validate_preco_strict(cls, value: Any) -> Decimal | None:
        return _parse_strict_preco_referencia_brl(value)


class PlanejarCestaMedicamentosInput(StrictZeroPIIModel):
    """Entrada anônima para planejamento offline de cesta de medicamentos."""

    itens: list[ItemCestaMedicamentoInput] = Field(min_length=1, max_length=25)
    uf: UF
    meses_projecao: StrictInt = Field(default=12, ge=1, le=24)

    @field_validator("itens", mode="before")
    @classmethod
    def _validate_itens_list(cls, value: Any) -> Any:
        if not isinstance(value, list):
            raise ValueError("'itens' deve ser uma lista.")
        return value

    @field_validator("uf", mode="before")
    @classmethod
    def _validate_uf_strict(cls, value: Any) -> str:
        if not isinstance(value, str) or value not in VALID_UF_SET:
            raise ValueError(
                f"'uf' inválida: {value!r}. Informe uma das 27 siglas oficiais em maiúsculas."
            )
        return value


class ItemCestaMedicamentoResult(_OutModel):
    """Análise regulatória e financeira determinística de um item da cesta."""

    indice: int = Field(ge=0)
    consulta: str
    consulta_normalizada: str
    status: Literal["encontrado", "nao_encontrado"]
    caixas_por_mes: int = Field(ge=1, le=30)
    principio_ativo: str | None = None
    principio_ativo_norm: str | None = None
    shard_key: str | None = None
    score: int | None = None
    outros_principios_encontrados: list[str] = Field(default_factory=list)
    apresentacao_referencia: str | None = None
    apresentacao_correspondencia: CorrespondenciaApresentacaoCesta = "indisponivel"
    pmc_referencia_produto: str | None = None
    pmc_aliquota_usada: str | None = None
    pmc_unitario_brl: str | None = None
    menor_generico_produto: str | None = None
    menor_generico_laboratorio: str | None = None
    menor_generico_unitario_brl: str | None = None
    preco_referencia_pago_brl: str | None = None
    referencia_fonte: ReferenciaFonteCesta = "indisponivel"
    alerta_acima_pmc: bool = False
    excesso_unitario_pmc_brl: str | None = None
    excesso_mensal_pmc_brl: str | None = None
    farmacia_popular_gratuito: bool = False
    rename_cbaf: bool = False
    rename_cesaf: bool = False
    rename_ceaf: bool = False
    eh_gratuito_sus_pfpb: bool = False
    tem_generico_registrado: bool = False
    canal_principal: CanalRetirada
    canais_disponiveis: list[CanalRetirada]
    custo_mensal_referencia_pago_brl: str | None = None
    custo_projetado_referencia_pago_brl: str | None = None
    custo_mensal_pmc_brl: str | None = None
    custo_projetado_pmc_brl: str | None = None
    custo_mensal_menor_generico_brl: str | None = None
    custo_projetado_menor_generico_brl: str | None = None
    custo_mensal_sus_pfpb_brl: str | None = None
    custo_projetado_sus_pfpb_brl: str | None = None
    economia_mensal_generico_brl: str | None = None
    economia_projetada_generico_brl: str | None = None
    economia_mensal_sus_pfpb_brl: str | None = None
    economia_projetada_sus_pfpb_brl: str | None = None
    observacoes: list[str] = Field(default_factory=list)


class RoteiroCanalItem(_OutModel):
    """Agrupamento determinístico dos itens da cesta por canal de retirada."""

    canal: CanalRetirada
    gratuito_sus_pfpb: bool
    orientacao: str
    itens: list[str]
    quantidade_itens: int = Field(ge=1)


class PlanejarCestaMedicamentosResult(_OutModel):
    """Resultado consolidado offline do planejador de cesta de medicamentos."""

    uf: UF
    icms_uf_pct: str
    cmed_aliquota_coluna: str
    meses_projecao: int = Field(ge=1, le=24)
    total_itens: int = Field(ge=1)
    itens_encontrados: int = Field(ge=0)
    itens_nao_encontrados: int = Field(ge=0)
    itens_gratuitos_sus_pfpb: int = Field(ge=0)
    itens_com_generico_registrado: int = Field(ge=0)
    itens_com_generico: int = Field(ge=0)
    itens_sem_generico: int = Field(ge=0)
    itens_com_preco_cmed: int = Field(ge=0)
    itens_sem_preco_cmed: int = Field(ge=0)
    itens_com_preco_pago: int = Field(ge=0)
    itens_acima_pmc: int = Field(ge=0)
    itens_excluidos_soma_custo: int = Field(ge=0)
    base_calculo_economia: BaseCalculoEconomiaCesta
    total_mensal_referencia_pago_brl: str | None = None
    total_projetado_referencia_pago_brl: str | None = None
    total_mensal_pmc_brl: str | None = None
    total_projetado_pmc_brl: str | None = None
    total_mensal_referencia_base_brl: str | None = None
    total_projetado_referencia_base_brl: str | None = None
    total_mensal_menor_generico_brl: str | None = None
    total_projetado_menor_generico_brl: str | None = None
    total_mensal_sus_pfpb_brl: str | None = None
    total_projetado_sus_pfpb_brl: str | None = None
    economia_mensal_generico_brl: str | None = None
    economia_projetada_generico_brl: str | None = None
    economia_mensal_sus_pfpb_brl: str | None = None
    economia_projetada_sus_pfpb_brl: str | None = None
    nota_economia: str
    itens: list[ItemCestaMedicamentoResult]
    roteiro_canais: list[RoteiroCanalItem]
    resumo: str
    aviso_nao_substituicao: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "UF",
    "VALID_UF_SET",
    "AuditarPrecoCmedInput",
    "AuditarPrecoCmedResult",
    "BaseCalculoEconomiaCesta",
    "CanalRetirada",
    "ClasseRegulatoriaControlado",
    "ClassificacaoReceitaInfo",
    "ConsultarMedicamentoInput",
    "ConsultarMedicamentoResult",
    "CorrespondenciaApresentacaoCesta",
    "FormatoReceita",
    "ItemCestaMedicamentoInput",
    "ItemCestaMedicamentoResult",
    "MedicamentoMatchItem",
    "PlanejarCestaMedicamentosInput",
    "PlanejarCestaMedicamentosResult",
    "ReferenciaFonteCesta",
    "RoteiroCanalItem",
    "StatusValidacaoReceita",
    "TipoReceita",
    "ValidarReceitaInput",
    "ValidarReceitaResult",
]
