"""Domínio de Direitos do Paciente (Oncologia 30/60 dias e Direito a Acompanhante)."""

from saude_br.paciente.engine import avaliar_direitos_paciente
from saude_br.paciente.filas_doacao import (
    avaliar_direitos_doacao_sangue_medula,
    avaliar_fila_regulacao_sus,
)
from saude_br.paciente.gestante_raps import avaliar_gestante_e_raps
from saude_br.paciente.models import (
    AcessoProntuarioInput,
    AcessoProntuarioResult,
    AlertaOncologiaSus,
    AvaliarGestanteRapsInput,
    AvaliarGestanteRapsResult,
    DireitosPacienteInput,
    DireitosPacienteResult,
    DireitosTrabalhistasDoacaoResult,
    DoacaoSangueMedulaInput,
    DoacaoSangueMedulaResult,
    FilaRegulacaoSusInput,
    FilaRegulacaoSusResult,
    GerarRequerimentoInput,
    GerarRequerimentoResult,
    MedulaRedomeResult,
    SangueAdministrativoResult,
    TipoModeloRequerimento,
)
from saude_br.paciente.prontuario import avaliar_acesso_prontuario
from saude_br.paciente.requerimentos import gerar_requerimento_administrativo

__all__ = [
    "AcessoProntuarioInput",
    "AcessoProntuarioResult",
    "AlertaOncologiaSus",
    "AvaliarGestanteRapsInput",
    "AvaliarGestanteRapsResult",
    "DireitosPacienteInput",
    "DireitosPacienteResult",
    "DireitosTrabalhistasDoacaoResult",
    "DoacaoSangueMedulaInput",
    "DoacaoSangueMedulaResult",
    "FilaRegulacaoSusInput",
    "FilaRegulacaoSusResult",
    "GerarRequerimentoInput",
    "GerarRequerimentoResult",
    "MedulaRedomeResult",
    "SangueAdministrativoResult",
    "TipoModeloRequerimento",
    "avaliar_acesso_prontuario",
    "avaliar_direitos_doacao_sangue_medula",
    "avaliar_direitos_paciente",
    "avaliar_fila_regulacao_sus",
    "avaliar_gestante_e_raps",
    "gerar_requerimento_administrativo",
]
