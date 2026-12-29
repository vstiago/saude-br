"""Motor determinístico do Calendário Nacional de Vacinação PNI/MS 2026 + .ics Zero-PII."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from ecobr_core.ics import IcsEvent, build_ics_calendar, escape_ics_text

from saude_br.core.citations import LegalCitation
from saude_br.core.params import load_calendario_pni
from saude_br.vacinas.models import (
    CalendarioVacinalInput,
    CalendarioVacinalResult,
    VacinaItem,
)


def _add_months(year: int, month: int, offset: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + offset
    return total // 12, (total % 12) + 1


def _escape_ics(value: str) -> str:
    return escape_ics_text(value, escape_newlines=False)


def build_zero_pii_ics(
    grupo: str,
    vacinas: Sequence[VacinaItem],
    ano_referencia: int,
    mes_referencia: int,
) -> str:
    """Gera arquivo iCalendar (RFC 5545, CRLF) 100% Zero-PII a partir de mês/ano anônimo."""
    ics_events: list[IcsEvent] = []
    for idx, vac in enumerate(vacinas, start=1):
        offset = vac.mes_offset if vac.mes_offset is not None else 0
        y, m = _add_months(ano_referencia, mes_referencia, offset)
        y_end, m_end = _add_months(y, m, 0)
        dt_start = f"{y:04d}{m:02d}01"
        dt_end = f"{y_end:04d}{m_end:02d}02"
        uid_seed = (
            f"saude-br|pni2026|{grupo}|{idx}|{vac.vacina}|{ano_referencia:04d}{mes_referencia:02d}"
        )
        uid_hash = hashlib.sha256(uid_seed.encode("utf-8")).hexdigest()[:16]
        ics_events.append(
            IcsEvent(
                uid=f"pni-{uid_hash}@saude-br.invalid",
                date_compact=dt_start,
                date_end_compact=dt_end,
                summary=f"Conferir vacina PNI na UBS - {vac.vacina}",
                description=(
                    f"Lembrete informativo PNI/MS 2026 ({grupo}). "
                    f"Momento de rotina: {vac.momento_rotina}. "
                    "Confirme esquema individual na sala de vacinas da UBS. Sem dados pessoais."
                ),
            )
        )
    return build_ics_calendar(
        prod_id="-//vstiago//saude-br PNI 2026//PT-BR",
        cal_name=None,
        include_method=True,
        fold_lines=False,
        escape_newlines=False,
        dt_stamp=f"{ano_referencia:04d}{mes_referencia:02d}01T090000Z",
        events=ics_events,
    )


def consultar_calendario_vacinal_pni(inp: CalendarioVacinalInput) -> CalendarioVacinalResult:
    """Consulta oficial do PNI/MS 2026 por grupo/ciclo de vida com .ics opcional Zero-PII."""
    pni = load_calendario_pni()
    raw_items = pni.grupos.get(inp.grupo, [])
    vacinas = [
        VacinaItem(
            vacina=v.vacina,
            doencas_protegidas=v.doencas_protegidas,
            momento_rotina=v.momento_rotina,
            doses=v.doses,
            mes_offset=v.mes_offset,
            observacao_oficial=v.observacao_oficial,
        )
        for v in raw_items
    ]
    ics = (
        build_zero_pii_ics(inp.grupo, vacinas, inp.ano_referencia, inp.mes_referencia)
        if inp.gerar_ics
        else None
    )
    citacoes = [
        LegalCitation(
            norma=f"Calendário Nacional de Vacinação {pni.meta.edicao} (PNI/MS)",
            dispositivo=f"Grupo: {inp.grupo}",
            url_oficial=pni.meta.url_oficial,
            resumo=pni.meta.fonte,
        )
    ]
    resumo = (
        f"{len(vacinas)} vacina(s)/esquema(s) oficial(is) do PNI/MS {pni.meta.edicao} para "
        f"'{inp.grupo}'. Confirme sempre a caderneta na sala de vacinas da UBS."
    )
    return CalendarioVacinalResult(
        edicao_pni=pni.meta.edicao,
        grupo=inp.grupo,
        vacinas=vacinas,
        total_vacinas=len(vacinas),
        ics_conteudo=ics,
        aviso_pni=pni.meta.aviso,
        resumo=resumo,
        citacoes=citacoes,
    )


__all__ = ["build_zero_pii_ics", "consultar_calendario_vacinal_pni"]
