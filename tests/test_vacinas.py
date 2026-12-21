"""Testes do Calendário Nacional de Vacinação PNI/MS 2026 e exportação .ics Zero-PII."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from saude_br.vacinas import CalendarioVacinalInput, consultar_calendario_vacinal_pni


@pytest.mark.parametrize(
    "grupo",
    ["crianca", "adolescente", "adulto", "idoso", "gestante", "povos_indigenas"],
)
def test_all_pni_groups_return_official_entries(grupo: str) -> None:
    inp = CalendarioVacinalInput.model_validate({"grupo": grupo})
    res = consultar_calendario_vacinal_pni(inp)
    assert res.edicao_pni == "2026"
    assert res.total_vacinas >= 2
    assert res.ics_conteudo is None
    assert "sala de vacinas da UBS" in res.aviso_pni


def test_pni_ics_generation_is_rfc5545_and_zero_pii() -> None:
    res = consultar_calendario_vacinal_pni(
        CalendarioVacinalInput(
            grupo="crianca", gerar_ics=True, ano_referencia=2026, mes_referencia=3
        )
    )
    ics = res.ics_conteudo
    assert ics is not None
    assert ics.startswith("BEGIN:VCALENDAR\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert "BEGIN:VEVENT\r\n" in ics
    assert "Conferir vacina PNI na UBS - BCG" in ics
    assert "DTSTART;VALUE=DATE:20260301\r\n" in ics
    assert "DTSTART;VALUE=DATE:20260501\r\n" in ics  # Penta (+2 meses)


def test_pni_rejects_name_and_birth_date() -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        CalendarioVacinalInput.model_validate({"grupo": "crianca", "nome": "João"})
    with pytest.raises(ValidationError, match="Zero-PII"):
        CalendarioVacinalInput.model_validate({"grupo": "crianca", "data_nascimento": "2025-01-01"})
