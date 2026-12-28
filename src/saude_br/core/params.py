"""Loader tipado (Pydantic v2) das tabelas normativas TOML versionadas do saude-br."""

from __future__ import annotations

import re
import tomllib
from datetime import date
from decimal import Decimal
from functools import lru_cache
from importlib import resources
from typing import Literal

from ecobr_core.params import is_competencia_toml, load_toml_versions
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator


class _FrozenStrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MetaParams(_FrozenStrictModel):
    version: str
    effective_from: date
    provisional: bool
    description: str
    legal_sources: list[str]


class SalarioMinimoParams(_FrozenStrictModel):
    valor: Decimal
    fonte: str


class FarmaciaPopularParams(_FrozenStrictModel):
    versao_regulamento: str
    total_itens_gratuitos: int
    total_indicacoes: int
    validade_receita_geral_dias: int
    validade_receita_anticoncepcional_dias: int
    validade_receita_fralda_dias: int
    validade_autorizacao_dignidade_dias: int
    intervalo_dispensacao_medicamento_dias: int
    fralda_idade_minima: int
    fralda_max_unidades_dia: int
    fralda_intervalo_retirada_dias: int
    fralda_max_unidades_por_retirada: int
    dignidade_idade_min: int
    dignidade_idade_max: int
    dignidade_renda_per_capita_geral: Decimal
    dignidade_renda_per_capita_estudante_fracao_sm: Decimal
    dignidade_absorventes_por_ciclo_duplo: int
    dignidade_intervalo_renovacao_dias: int
    dignidade_dispensa_responsavel_menor_16: bool
    legal_basis: str


class RenameParams(_FrozenStrictModel):
    edicao_rename: str
    portaria_rename: str
    lme_validade_protocolo_dias: int
    lme_vigencia_autorizacao_meses: int
    conitec_prazo_analise_dias: int
    conitec_prorrogacao_dias: int
    legal_basis: str


class FaltaSusParams(_FrozenStrictModel):
    ouvidoria_sus_telefone: str
    ouvidoria_prazo_resposta_dias: int
    ouvidoria_prorrogacao_dias: int
    stf_t1234_competencia_federal_sm_anual: int
    stf_t1234_ressarcimento_uniao_min_sm_anual: int
    stf_t1234_ressarcimento_geral_pct: int
    stf_t1234_ressarcimento_oncologico_pct: int
    juizado_fazenda_limite_sm: int
    juizado_federal_limite_sm: int
    defensoria_renda_referencia_sm: int
    oncologia_prazo_diagnostico_dias: int
    oncologia_prazo_inicio_tratamento_dias: int
    conitec_prazo_analise_dias: int
    conitec_prorrogacao_dias: int
    legal_basis: str


class AnsPrazosRn566(_FrozenStrictModel):
    urgencia_emergencia_dias_uteis: int
    laboratorio_analises_clinicas_dias_uteis: int
    consulta_basica_dias_uteis: int
    consulta_odontologica_dias_uteis: int
    terapias_multidisciplinares_dias_uteis: int
    exames_diagnostico_terapia_ambulatorial_dias_uteis: int
    hospital_dia_dias_uteis: int
    consulta_especialidade_dias_uteis: int
    procedimento_alta_complexidade_dias_uteis: int
    internacao_eletiva_dias_uteis: int


class AnsRn623(_FrozenStrictModel):
    resposta_urgencia_dias_uteis: int
    resposta_assistencial_geral_dias_uteis: int
    resposta_alta_complexidade_internacao_dias_uteis: int
    resposta_nao_assistencial_dias_uteis: int


class AnsCarencias(_FrozenStrictModel):
    urgencia_emergencia_horas: int
    geral_dias: int
    parto_a_termo_dias: int
    cpt_meses: int


class AnsPortabilidade(_FrozenStrictModel):
    primeira_permanencia_anos: int
    primeira_permanencia_com_cpt_anos: int
    subsequente_permanencia_anos: int
    subsequente_ampliacao_permanencia_anos: int
    validade_relatorio_guia_ans_dias: int
    resposta_operadora_destino_dias: int
    cancelamento_plano_origem_dias: int
    perda_vinculo_prazo_dias: int
    descredenciamento_hospitalar_rn585_dias: int


class AnsManutencaoRescisao(_FrozenStrictModel):
    demitido_fracao_numerador: int
    demitido_fracao_denominador: int
    demitido_min_meses: int
    demitido_max_meses: int
    aposentado_vitalicio_min_anos: int
    prazo_opcao_beneficiario_dias: int
    inadimplencia_limite_dias: int
    inadimplencia_janela_meses: int
    inadimplencia_notificacao_ate_dia: int


class AnsDependentesUrgencia(_FrozenStrictModel):
    inclusao_rn_prazo_dias: int
    cobertura_rn_pos_parto_dias: int
    inclusao_adotivo_prazo_dias: int
    inclusao_adotivo_idade_max_anos: int
    urgencia_limite_ambulatorial_horas: int


class AnsReembolsoRede(_FrozenStrictModel):
    reembolso_prazo_dias_corridos: int
    descredenciamento_aviso_previo_dias: int
    descredenciamento_portabilidade_especial_dias: int


class AnsParams(_FrozenStrictModel):
    teto_reajuste_individual_pct: Decimal
    teto_reajuste_periodo: str
    rn563_max_razao_10a_1a: Decimal
    rn563_idade_ultima_faixa: int
    estatuto_idoso_idade_vedacao: int
    rn563_faixas: list[str]
    consu6_faixas: list[str]
    consu6_max_razao_7a_1a: Decimal
    consu6_idade_vedacao_apos_10_anos: int
    reembolso_indisponibilidade_dias_corridos: int
    legal_basis: str
    historico_tetos: dict[str, Decimal]
    prazos_rn566: AnsPrazosRn566
    rn623: AnsRn623
    carencias: AnsCarencias
    portabilidade: AnsPortabilidade
    manutencao_rescisao: AnsManutencaoRescisao
    dependentes_urgencia: AnsDependentesUrgencia
    reembolso_rede: AnsReembolsoRede


class TfdParams(_FrozenStrictModel):
    distancia_minima_km: int
    exige_esgotamento_meios_origem: bool
    exige_atendimento_rede_sus: bool
    ouvidoria_sus_telefone: str
    legal_basis: str


class ReceitasParams(_FrozenStrictModel):
    validade_antimicrobiano_dias: int
    validade_controle_especial_c1_dias: int
    validade_notificacao_b_dias: int
    validade_notificacao_a_dias: int
    validade_retinoide_c2_dias: int
    validade_lista_c3_dias: StrictInt = Field(gt=0)
    validade_lista_c5_dias: StrictInt = Field(gt=0)
    guarda_farmacia_lista_c5_anos: StrictInt = Field(gt=0)
    validade_retencao_glp1_dias: StrictInt = Field(gt=0)
    validade_farmacia_popular_geral_dias: int
    validade_farmacia_popular_anticoncepcional_dias: int
    max_dias_tratamento_lista_a: int
    max_dias_tratamento_retinoide_c2: int
    max_dias_tratamento_lista_b: int
    max_dias_tratamento_lista_b2: int
    max_dias_tratamento_c1: int
    max_dias_tratamento_anticonvulsivante_c1: int
    max_dias_tratamento_antimicrobiano_continuo: int
    legal_basis: str


class ProntuarioParams(_FrozenStrictModel):
    guarda_minima_anos: int
    lgpd_prazo_declaracao_completa_dias: int
    legal_basis: str


class GestanteRapsParams(_FrozenStrictModel):
    prazo_comunicacao_mp_horas: int
    legal_basis: str


class ImportacaoPfParams(_FrozenStrictModel):
    validade_autorizacao_cannabis_anos: StrictInt = Field(gt=0)
    limite_aliquota_zero_ii_usd: StrictInt = Field(gt=0)
    legal_basis: str

    @field_validator("legal_basis")
    @classmethod
    def _validate_non_empty_legal_basis(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("legal_basis não pode ser vazia.")
        return value


class FilasRegulacaoParams(_FrozenStrictModel):
    prazo_lai_dias: StrictInt = Field(gt=0)
    prorrogacao_lai_dias: StrictInt = Field(ge=0)
    prazo_ouvsus_dias: StrictInt = Field(gt=0)
    prorrogacao_ouvsus_dias: StrictInt = Field(ge=0)
    legal_basis: str

    @field_validator("legal_basis")
    @classmethod
    def _validate_non_empty_legal_basis(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("legal_basis não pode ser vazia.")
        return value


class DoacaoSangueMedulaParams(_FrozenStrictModel):
    intervalo_sangue_masculino_dias: StrictInt = Field(gt=0)
    max_doacoes_ano_masculino: StrictInt = Field(gt=0)
    intervalo_sangue_feminino_dias: StrictInt = Field(gt=0)
    max_doacoes_ano_feminino: StrictInt = Field(gt=0)
    idade_minima_sangue_anos: StrictInt = Field(ge=0)
    idade_maxima_primeira_doacao_anos: StrictInt = Field(gt=0)
    idade_maxima_sangue_anos: StrictInt = Field(gt=0)
    idade_minima_redome_anos: StrictInt = Field(ge=0)
    idade_maxima_cadastro_redome_anos: StrictInt = Field(gt=0)
    idade_permanencia_redome_anos: StrictInt = Field(gt=0)
    folga_clt_dias_por_12_meses: StrictInt = Field(gt=0)
    folga_servidor_federal_dias: StrictInt = Field(gt=0)
    legal_basis: str

    @field_validator("legal_basis")
    @classmethod
    def _validate_non_empty_legal_basis(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("legal_basis não pode ser vazia.")
        return value

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> DoacaoSangueMedulaParams:
        if self.intervalo_sangue_masculino_dias > self.intervalo_sangue_feminino_dias:
            raise ValueError(
                "intervalo_sangue_masculino_dias deve ser <= intervalo_sangue_feminino_dias."
            )
        if not (
            self.idade_minima_sangue_anos
            < self.idade_maxima_primeira_doacao_anos
            <= self.idade_maxima_sangue_anos
        ):
            raise ValueError(
                "Idades de sangue inválidas: exige idade_minima < maxima_primeira_doacao <= maxima."
            )
        if not (
            self.idade_minima_redome_anos
            <= self.idade_maxima_cadastro_redome_anos
            <= self.idade_permanencia_redome_anos
        ):
            raise ValueError(
                "Idades REDOME inválidas: exige idade_minima <= maxima_cadastro <= permanencia."
            )
        return self


StatusMonitoramentoNormativo = Literal[
    "vigente",
    "em_transicao",
    "consulta_publica_nao_vigente",
    "projeto_de_lei_em_tramitacao",
]


class NotaNormativaVigenteParams(_FrozenStrictModel):
    norma: str
    status: Literal["vigente"]
    vigencia_inicio: date
    resumo: str

    @field_validator("norma", "resumo")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Campo de nota normativa não pode ser vazio.")
        return value


class ItemMonitoramentoNaoVigenteParams(_FrozenStrictModel):
    norma: str
    status: Literal["em_transicao", "consulta_publica_nao_vigente", "projeto_de_lei_em_tramitacao"]
    resumo: str
    data_ato: str | None = None
    publicacao_dou: str | None = None
    periodo_contribuicoes: str | None = None

    @field_validator("norma", "resumo")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Campo de monitoramento normativo não pode ser vazio.")
        return value

    @field_validator("data_ato", "publicacao_dou", "periodo_contribuicoes")
    @classmethod
    def _validate_optional_non_empty(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Campo opcional de monitoramento normativo não pode ser vazio.")
        return value


class MonitoramentoNormativoParams(_FrozenStrictModel):
    rn_ans_659_2025: NotaNormativaVigenteParams
    cp_anvisa_1439_2026: ItemMonitoramentoNaoVigenteParams
    portaria_gm_ms_11685_2026: ItemMonitoramentoNaoVigenteParams
    pl_5875_2013: ItemMonitoramentoNaoVigenteParams
    pl_1936_2024: ItemMonitoramentoNaoVigenteParams

    @model_validator(mode="after")
    def _validate_expected_statuses(self) -> MonitoramentoNormativoParams:
        if self.cp_anvisa_1439_2026.status != "consulta_publica_nao_vigente":
            raise ValueError("cp_anvisa_1439_2026 deve ter status 'consulta_publica_nao_vigente'.")
        if self.portaria_gm_ms_11685_2026.status != "em_transicao":
            raise ValueError("portaria_gm_ms_11685_2026 deve ter status 'em_transicao'.")
        if self.pl_5875_2013.status != "projeto_de_lei_em_tramitacao":
            raise ValueError("pl_5875_2013 deve ter status 'projeto_de_lei_em_tramitacao'.")
        if self.pl_1936_2024.status != "projeto_de_lei_em_tramitacao":
            raise ValueError("pl_1936_2024 deve ter status 'projeto_de_lei_em_tramitacao'.")
        return self


def format_nota_fiscalizacao_ans(monitoramento: MonitoramentoNormativoParams) -> str:
    """Formata a nota vigente da RN ANS nº 659/2025 a partir dos parâmetros versionados."""
    rn = monitoramento.rn_ans_659_2025
    return f"{rn.norma}: {rn.resumo}"


def format_nota_monitoramento(item: ItemMonitoramentoNaoVigenteParams) -> str:
    """Formata nota de monitoramento normativo com rótulo explícito de status não vinculante."""
    return f"[{item.status}] {item.norma} — {item.resumo}"


class SaudeParams(_FrozenStrictModel):
    meta: MetaParams
    salario_minimo: SalarioMinimoParams
    farmacia_popular: FarmaciaPopularParams
    rename: RenameParams
    falta_sus: FaltaSusParams
    ans: AnsParams
    tfd: TfdParams
    receitas: ReceitasParams
    prontuario: ProntuarioParams
    gestante_raps: GestanteRapsParams
    importacao_pf: ImportacaoPfParams
    filas_regulacao: FilasRegulacaoParams
    doacao_sangue_medula: DoacaoSangueMedulaParams
    monitoramento_normativo: MonitoramentoNormativoParams


class IcmsMeta(_FrozenStrictModel):
    referencia: str
    descricao: str
    nota_confaz_87: str
    fonte: str


class IcmsUfEntry(_FrozenStrictModel):
    nome: str
    aliquota_pct: Decimal
    cmed_aliquota_coluna: str
    observacao: str


class IcmsUfTable(_FrozenStrictModel):
    meta: IcmsMeta
    ufs: dict[str, IcmsUfEntry]


class PfpbMeta(_FrozenStrictModel):
    versao: str
    total_itens: int
    total_indicacoes: int
    base_legal: str
    url_oficial: str


class PfpbItem(_FrozenStrictModel):
    id: int = Field(ge=1)
    indicacao: str
    principio_ativo: str
    principio_ativo_norm: str
    apresentacao: str
    tipo: Literal["medicamento", "insumo"]
    gratuidade_pct: int = 100


class FarmaciaPopularElenco(_FrozenStrictModel):
    meta: PfpbMeta
    itens: list[PfpbItem]


class PniMeta(_FrozenStrictModel):
    edicao: str
    fonte: str
    url_oficial: str
    aviso: str


class PniVacina(_FrozenStrictModel):
    vacina: str
    doencas_protegidas: str
    momento_rotina: str
    doses: str
    mes_offset: int | None = None
    observacao_oficial: str


PniGrupo = Literal[
    "crianca",
    "adolescente",
    "adulto",
    "idoso",
    "gestante",
    "povos_indigenas",
]


class CalendarioPni(_FrozenStrictModel):
    meta: PniMeta
    grupos: dict[PniGrupo, list[PniVacina]]


_DATA_PACKAGE = "saude_br.data"
DEFAULT_COMPETENCIA = "2026-10"


@lru_cache(maxsize=1)
def _load_all_competencia_params() -> dict[str, SaudeParams]:
    loaded = load_toml_versions(
        _DATA_PACKAGE,
        SaudeParams,
        get_effective_from=lambda item: item.meta.effective_from,
        filename_filter=is_competencia_toml,
    )
    return {item.meta.version: item for item in loaded}


@lru_cache(maxsize=1)
def list_competencias() -> tuple[str, ...]:
    """Lista todas as versões normativas `YYYY-MM.toml` disponíveis em ordem crescente."""
    return tuple(sorted(_load_all_competencia_params().keys()))


def _read_toml(filename: str) -> dict[str, object]:
    raw_bytes = resources.files(_DATA_PACKAGE).joinpath(filename).read_bytes()
    return tomllib.loads(raw_bytes.decode("utf-8"))


@lru_cache(maxsize=8)
def _load_params_by_version(version: str) -> SaudeParams:
    by_version = _load_all_competencia_params()
    if version not in by_version:
        available = ", ".join(list_competencias())
        raise ValueError(f"Competência normativa inválida: '{version}'. Disponíveis: {available}.")
    return by_version[version]


def load_params(
    competencia: str | None = None,
    *,
    reference_date: date | None = None,
) -> SaudeParams:
    """Carrega parâmetros normativos por competência explícita ou data de referência."""
    if competencia is not None:
        return _load_params_by_version(competencia)
    if reference_date is None:
        return _load_params_by_version(DEFAULT_COMPETENCIA)

    selected: SaudeParams | None = None
    for ver in list_competencias():
        candidate = _load_params_by_version(ver)
        if candidate.meta.effective_from <= reference_date:
            selected = candidate
    if selected is None:
        return _load_params_by_version(list_competencias()[0])
    return selected


@lru_cache(maxsize=1)
def load_icms_uf() -> IcmsUfTable:
    """Carrega a tabela oficial de alíquotas modais de ICMS por UF."""
    return IcmsUfTable.model_validate(_read_toml("icms_uf.toml"))


@lru_cache(maxsize=1)
def load_farmacia_popular_elenco() -> FarmaciaPopularElenco:
    """Carrega os 41 itens gratuitos estruturados do Programa Farmácia Popular."""
    return FarmaciaPopularElenco.model_validate(_read_toml("farmacia_popular_elenco.toml"))


@lru_cache(maxsize=1)
def load_calendario_pni() -> CalendarioPni:
    """Carrega o Calendário Nacional de Vacinação (PNI/MS 2026)."""
    return CalendarioPni.model_validate(_read_toml("calendario_pni_2026.toml"))


class PcdtMeta(_FrozenStrictModel):
    versao: str
    descricao: str
    aviso_etico: str
    fonte_geral: str
    lme_validade_protocolo_dias: int
    lme_vigencia_meses: int
    documentos_base_ceaf: list[str]


class PcdtChecklistEntry(_FrozenStrictModel):
    slug: str
    titulo: str
    grupo_ceaf_predominante: Literal["grupo_1a", "grupo_1b", "grupo_2", "misto_1a_1b_2"]
    portaria_oficial: str
    orgao_emissor: str
    url_oficial: str
    exige_tcle: bool
    validade_exames_meses: int
    documentos_especificos: list[str]
    exames_previstos_protocolo: list[str]
    documentos_renovacao: list[str]
    observacoes_administrativas: list[str]


class PcdtLmeCatalog(_FrozenStrictModel):
    meta: PcdtMeta
    pcdts: list[PcdtChecklistEntry]


@lru_cache(maxsize=1)
def load_pcdt_lme_checklists() -> PcdtLmeCatalog:
    """Carrega os checklists estritamente administrativos de LME e exames por PCDT."""
    return PcdtLmeCatalog.model_validate(_read_toml("pcdt_lme_checklists.toml"))


ClasseRegulatoriaControlado = Literal[
    "lista_a",
    "lista_b1",
    "lista_b2",
    "lista_c1",
    "lista_c2",
    "lista_c3",
    "lista_c5",
    "antimicrobiano",
    "retencao_glp1",
    "isento_ou_simples",
]

ClasseRegulatoriaAtiva = Literal[
    "lista_a",
    "lista_b1",
    "lista_b2",
    "lista_c1",
    "lista_c2",
    "lista_c3",
    "lista_c5",
    "antimicrobiano",
    "retencao_glp1",
]

TipoReceitaWbs52 = Literal[
    "simples",
    "antimicrobiano",
    "controle_especial_c1",
    "notificacao_b1_b2_azul",
    "notificacao_a_amarela",
    "retinoide_c2",
    "lista_c3",
    "lista_c5",
    "retencao_glp1",
    "farmacia_popular_geral",
    "farmacia_popular_anticoncepcional",
]

_EXPECTED_CONTROLADOS_FLAG_BITS: dict[ClasseRegulatoriaControlado, int] = {
    "lista_a": 64,
    "lista_b1": 128,
    "lista_b2": 256,
    "lista_c1": 512,
    "lista_c2": 1024,
    "lista_c3": 2048,
    "lista_c5": 4096,
    "antimicrobiano": 8192,
    "retencao_glp1": 16384,
    "isento_ou_simples": 0,
}

_ALL_CONTROLADOS_CLASSES: frozenset[ClasseRegulatoriaControlado] = frozenset(
    _EXPECTED_CONTROLADOS_FLAG_BITS.keys()
)

_ACTIVE_CONTROLADOS_CLASSES: frozenset[ClasseRegulatoriaAtiva] = frozenset(
    {
        "lista_a",
        "lista_b1",
        "lista_b2",
        "lista_c1",
        "lista_c2",
        "lista_c3",
        "lista_c5",
        "antimicrobiano",
        "retencao_glp1",
    }
)

_NORM_DCB_RE = re.compile(r"^[A-Z0-9]+(?: [A-Z0-9]+)*$")


class ControladosMeta(_FrozenStrictModel):
    versao_lista: str
    data_atualizacao: date
    controlados_flags_version: int = Field(ge=1)
    descricao: str
    nota_in_360: str
    nota_isento_ou_simples: str
    fontes_oficiais: list[str]
    precedencia_classes: list[ClasseRegulatoriaControlado]


class ClasseControladoRegra(_FrozenStrictModel):
    flag_bit: int = Field(ge=0)
    prioridade: int = Field(ge=1)
    rotulo: str
    tipo_receita_wbs52: TipoReceitaWbs52 | None = None
    validade_dias: int | None = Field(default=None, ge=1)
    retencao_receita: bool
    exigencia_documental: str
    norma_base: str
    observacoes_adendo: list[str] = Field(default_factory=list)


class ControladosAntimicrobianosTable(_FrozenStrictModel):
    meta: ControladosMeta
    classes: dict[ClasseRegulatoriaControlado, ClasseControladoRegra]
    substancias: dict[ClasseRegulatoriaAtiva, list[str]]
    observacoes_substancias: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_integrity(self) -> ControladosAntimicrobianosTable:
        prec = self.meta.precedencia_classes
        if len(prec) != len(set(prec)) or set(prec) != _ALL_CONTROLADOS_CLASSES:
            raise ValueError(
                "precedencia_classes deve listar exatamente as 10 classes regulatórias "
                "sem duplicatas."
            )
        if set(self.classes.keys()) != _ALL_CONTROLADOS_CLASSES:
            raise ValueError("classes deve conter exatamente as 10 classes regulatórias.")
        for cls_name, rule in self.classes.items():
            expected_bit = _EXPECTED_CONTROLADOS_FLAG_BITS[cls_name]
            if rule.flag_bit != expected_bit:
                raise ValueError(
                    f"flag_bit inválido para '{cls_name}': {rule.flag_bit} "
                    f"(esperado {expected_bit})."
                )
        if set(self.substancias.keys()) != _ACTIVE_CONTROLADOS_CLASSES:
            raise ValueError(
                "substancias deve conter exatamente as 9 classes ativas (sem isento_ou_simples)."
            )
        seen: dict[str, str] = {}
        for cls_name, dcb_list in self.substancias.items():
            if not dcb_list:
                raise ValueError(f"Lista de substâncias vazia para '{cls_name}'.")
            if dcb_list != sorted(dcb_list):
                raise ValueError(f"Lista '{cls_name}' deve estar ordenada alfabeticamente.")
            local_seen: set[str] = set()
            for dcb in dcb_list:
                if not _NORM_DCB_RE.fullmatch(dcb):
                    raise ValueError(
                        f"DCB não normalizada em '{cls_name}': {dcb!r} "
                        "(use apenas ASCII maiúsculo e espaço simples)."
                    )
                if dcb in local_seen:
                    raise ValueError(f"Substância duplicada em '{cls_name}': {dcb!r}.")
                if dcb in seen:
                    raise ValueError(
                        f"Substância '{dcb}' duplicada entre '{seen[dcb]}' e '{cls_name}'."
                    )
                local_seen.add(dcb)
                seen[dcb] = cls_name
        for obs_dcb, obs_list in self.observacoes_substancias.items():
            if obs_dcb not in seen:
                raise ValueError(
                    f"observacoes_substancias referencia DCB inexistente: {obs_dcb!r}."
                )
            if not obs_list or any(not isinstance(s, str) or not s.strip() for s in obs_list):
                raise ValueError(
                    f"observacoes_substancias para {obs_dcb!r} deve conter strings não vazias."
                )
        return self


@lru_cache(maxsize=1)
def load_controlados_antimicrobianos() -> ControladosAntimicrobianosTable:
    """Carrega a tabela curada de controlados, antimicrobianos e agonistas GLP-1."""
    return ControladosAntimicrobianosTable.model_validate(
        _read_toml("controlados_antimicrobianos.toml")
    )


__all__ = [
    "DEFAULT_COMPETENCIA",
    "AnsCarencias",
    "AnsDependentesUrgencia",
    "AnsManutencaoRescisao",
    "AnsParams",
    "AnsPortabilidade",
    "AnsPrazosRn566",
    "AnsReembolsoRede",
    "AnsRn623",
    "CalendarioPni",
    "ClasseControladoRegra",
    "ClasseRegulatoriaAtiva",
    "ClasseRegulatoriaControlado",
    "ControladosAntimicrobianosTable",
    "ControladosMeta",
    "DoacaoSangueMedulaParams",
    "FaltaSusParams",
    "FarmaciaPopularElenco",
    "FarmaciaPopularParams",
    "FilasRegulacaoParams",
    "GestanteRapsParams",
    "IcmsMeta",
    "IcmsUfEntry",
    "IcmsUfTable",
    "ImportacaoPfParams",
    "ItemMonitoramentoNaoVigenteParams",
    "MetaParams",
    "MonitoramentoNormativoParams",
    "NotaNormativaVigenteParams",
    "PcdtChecklistEntry",
    "PcdtLmeCatalog",
    "PcdtMeta",
    "PfpbItem",
    "PfpbMeta",
    "PniGrupo",
    "PniMeta",
    "PniVacina",
    "ProntuarioParams",
    "ReceitasParams",
    "RenameParams",
    "SalarioMinimoParams",
    "SaudeParams",
    "StatusMonitoramentoNormativo",
    "TfdParams",
    "TipoReceitaWbs52",
    "format_nota_fiscalizacao_ans",
    "format_nota_monitoramento",
    "list_competencias",
    "load_calendario_pni",
    "load_controlados_antimicrobianos",
    "load_farmacia_popular_elenco",
    "load_icms_uf",
    "load_params",
    "load_pcdt_lme_checklists",
]
