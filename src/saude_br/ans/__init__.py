"""Domínio ANS: auditoria de reajuste, faixas etárias (RN 563), prazos/cobertura e portabilidade."""

from saude_br.ans.engine import (
    auditar_reajuste_plano_saude,
    avaliar_carencias_e_portabilidade_ans,
    avaliar_prazos_e_cobertura_ans,
)
from saude_br.ans.models import (
    CarenciasPortabilidadeAnsInput,
    CarenciasPortabilidadeAnsResult,
    PrazosCoberturaAnsInput,
    PrazosCoberturaAnsResult,
    ReajustePlanoSaudeInput,
    ReajustePlanoSaudeResult,
)

__all__ = [
    "CarenciasPortabilidadeAnsInput",
    "CarenciasPortabilidadeAnsResult",
    "PrazosCoberturaAnsInput",
    "PrazosCoberturaAnsResult",
    "ReajustePlanoSaudeInput",
    "ReajustePlanoSaudeResult",
    "auditar_reajuste_plano_saude",
    "avaliar_carencias_e_portabilidade_ans",
    "avaliar_prazos_e_cobertura_ans",
]
