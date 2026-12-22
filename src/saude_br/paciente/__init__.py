"""Domínio de Direitos do Paciente (Oncologia 30/60 dias e Direito a Acompanhante)."""

from saude_br.paciente.engine import avaliar_direitos_paciente
from saude_br.paciente.gestante_raps import avaliar_gestante_e_raps
from saude_br.paciente.models import (
    AcessoProntuarioInput,
    AcessoProntuarioResult,
    AvaliarGestanteRapsInput,
    AvaliarGestanteRapsResult,
    DireitosPacienteInput,
    DireitosPacienteResult,
    GerarRequerimentoInput,
    GerarRequerimentoResult,
    TipoModeloRequerimento,
)
from saude_br.paciente.prontuario import avaliar_acesso_prontuario
from saude_br.paciente.requerimentos import gerar_requerimento_administrativo

__all__ = [
    "AcessoProntuarioInput",
    "AcessoProntuarioResult",
    "AvaliarGestanteRapsInput",
    "AvaliarGestanteRapsResult",
    "DireitosPacienteInput",
    "DireitosPacienteResult",
    "GerarRequerimentoInput",
    "GerarRequerimentoResult",
    "TipoModeloRequerimento",
    "avaliar_acesso_prontuario",
    "avaliar_direitos_paciente",
    "avaliar_gestante_e_raps",
    "gerar_requerimento_administrativo",
]
