"""Modelos de citação legal, prazos, canais de emergência e disclaimer não-médico."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AVISO_LEGAL_SAUDE = (
    "Resultado informativo determinístico baseado em normas públicas brasileiras (SUS, ANVISA, "
    "CMED, RENAME, Farmácia Popular, PNI e ANS) e dados anônimos declarados. O saude-br NÃO é "
    "ferramenta médica: não realiza diagnóstico, triagem de sintomas, prescrição ou recomendação "
    "de posologia. Sempre confirme orientações clínicas com profissional de saúde habilitado ou "
    "na UBS mais próxima; este conteúdo também não substitui orientação jurídica ou da Defensoria."
)


class EmergencyChannel(BaseModel):
    """Canal oficial de emergência, acolhimento ou ouvidoria de saúde."""

    model_config = ConfigDict(extra="forbid")

    servico: str
    numero: str
    descricao: str
    url_oficial: str


CANAIS_EMERGENCIA: tuple[EmergencyChannel, ...] = (
    EmergencyChannel(
        servico="SAMU",
        numero="192",
        descricao="Urgência e emergência médica 24h (ligação gratuita).",
        url_oficial="https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/s/samu-192",
    ),
    EmergencyChannel(
        servico="Corpo de Bombeiros",
        numero="193",
        descricao="Resgate, acidentes graves e emergências 24h (ligação gratuita).",
        url_oficial="https://www.gov.br/pt-br/servicos",
    ),
    EmergencyChannel(
        servico="CVV",
        numero="188",
        descricao="Apoio emocional e prevenção do suicídio 24h (gratuito e sigiloso).",
        url_oficial="https://cvv.org.br/",
    ),
    EmergencyChannel(
        servico="Disque Saúde (OuvSUS)",
        numero="136",
        descricao="Informações, denúncias e reclamações sobre o SUS e Farmácia Popular.",
        url_oficial=(
            "https://www.gov.br/pt-br/servicos/"
            "cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
        ),
    ),
    EmergencyChannel(
        servico="Disque ANS",
        numero="0800 701 9656",
        descricao="Atendimento, reclamações e NIP para planos de saúde privados.",
        url_oficial=(
            "https://www.gov.br/ans/pt-br/canais_atendimento/canais-de-atendimento-ao-consumidor-1"
        ),
    ),
)


class LegalCitation(BaseModel):
    """Referência normativa verificável com URL oficial."""

    model_config = ConfigDict(extra="forbid")

    norma: str
    dispositivo: str
    url_oficial: str
    resumo: str


class StatutoryDeadline(BaseModel):
    """Prazo legal ou regulatório aplicável ao acesso à saúde."""

    model_config = ConfigDict(extra="forbid")

    descricao: str
    prazo_quantidade: int
    unidade: Literal["horas", "dias_corridos", "dias_uteis", "meses", "anos"]
    data_limite: date | None = None
    base_legal: str


class ActionStep(BaseModel):
    """Passo prático objetivo para o cidadão em canal oficial."""

    model_config = ConfigDict(extra="forbid")

    ordem: int = Field(ge=1)
    canal: str
    acao: str
    documentos_sugeridos: list[str] = Field(default_factory=list)
    url_oficial: str | None = None


__all__ = [
    "AVISO_LEGAL_SAUDE",
    "CANAIS_EMERGENCIA",
    "ActionStep",
    "EmergencyChannel",
    "LegalCitation",
    "StatutoryDeadline",
]
