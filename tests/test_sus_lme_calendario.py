"""Testes unitários do Calendário de Renovação LME/CEAF com .ics Zero-PII."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from saude_br.sus import (
    CalendarioLmeCeafInput,
    add_months_clamped,
    calcular_calendario_lme_ceaf,
)


def test_add_months_clamped_end_of_month_and_leap_year() -> None:
    assert add_months_clamped(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert add_months_clamped(date(2026, 10, 31), 4) == date(2027, 2, 28)
    assert add_months_clamped(date(2026, 9, 30), 5) == date(2027, 2, 28)
    assert add_months_clamped(date(2027, 8, 31), 6) == date(2028, 2, 29)
    assert add_months_clamped(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months_clamped(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months_clamped(date(2026, 3, 31), 1) == date(2026, 4, 30)


def test_calendario_lme_both_dates_and_ics_rfc5545_structure() -> None:
    inp = CalendarioLmeCeafInput(
        data_emissao_lme=date(2026, 8, 1),
        data_inicio_vigencia=date(2026, 8, 31),
        gerar_ics=True,
    )
    res = calcular_calendario_lme_ceaf(inp)

    assert res.data_emissao_lme_iso == "2026-08-01"
    assert res.data_limite_protocolo_iso == "2026-10-30"
    assert res.data_inicio_vigencia_iso == "2026-08-31"
    assert res.data_inicio_renovacao_sugerida_iso == "2026-12-31"
    assert res.data_protocolo_renovacao_sugerida_iso == "2027-01-31"
    assert res.data_fim_vigencia_iso == "2027-02-28"
    assert res.pcdt_encontrado is False
    assert res.validade_exames_pcdt_meses is None
    assert len(res.prazos_legais) == 4
    assert res.versao_parametros == "2026-10"
    assert res.provisional is False
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert {c.numero for c in res.canais_emergencia} >= {
        "192",
        "193",
        "188",
        "136",
        "0800 701 9656",
    }

    ics = res.ics_conteudo
    assert ics is not None
    assert ics.endswith("\r\n")
    # Garante exclusivamente CRLF (nenhum LF solto).
    assert "\n" not in ics.replace("\r\n", "")
    assert ics.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert ics.count("BEGIN:VEVENT") == 4
    assert ics.count("END:VEVENT") == 4
    assert "DTSTART;VALUE=DATE:20261030\r\n" in ics
    assert "DTEND;VALUE=DATE:20261031\r\n" in ics
    assert "DTSTART;VALUE=DATE:20270228\r\n" in ics
    assert "DTEND;VALUE=DATE:20270301\r\n" in ics
    assert "UID:lme-" in ics
    assert "@saude-br.invalid\r\n" in ics
    # Determinístico: segunda chamada retorna conteúdo byte a byte idêntico.
    assert calcular_calendario_lme_ceaf(inp).ics_conteudo == ics


def test_calendario_lme_leap_year_2028() -> None:
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(
            data_inicio_vigencia=date(2027, 8, 31),
            gerar_ics=True,
        )
    )
    assert res.data_limite_protocolo_iso is None
    assert res.data_inicio_renovacao_sugerida_iso == "2027-12-31"
    assert res.data_protocolo_renovacao_sugerida_iso == "2028-01-31"
    assert res.data_fim_vigencia_iso == "2028-02-29"
    assert res.ics_conteudo is not None
    assert res.ics_conteudo.count("BEGIN:VEVENT") == 3
    assert "DTSTART;VALUE=DATE:20280229\r\n" in res.ics_conteudo
    assert "DTEND;VALUE=DATE:20280301\r\n" in res.ics_conteudo


def test_calendario_lme_only_emissao_or_no_dates() -> None:
    res_em = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(data_emissao_lme=date(2026, 10, 1), gerar_ics=True)
    )
    assert res_em.data_limite_protocolo_iso == "2026-12-30"
    assert res_em.data_fim_vigencia_iso is None
    assert res_em.ics_conteudo is not None
    assert res_em.ics_conteudo.count("BEGIN:VEVENT") == 1
    assert "protocolar LME na Farmacia Estadual (CEAF)" in res_em.ics_conteudo

    res_none = calcular_calendario_lme_ceaf(CalendarioLmeCeafInput(gerar_ics=True))
    assert res_none.ics_conteudo is None
    assert res_none.prazos_legais == []
    assert "nenhuma data" in res_none.resumo.lower()

    res_no_ics = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(data_emissao_lme=date(2026, 10, 1), gerar_ics=False)
    )
    assert res_no_ics.ics_conteudo is None


def test_calendario_lme_pcdt_lookup_does_not_leak_disease_into_ics() -> None:
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(
            data_emissao_lme=date(2026, 10, 1),
            data_inicio_vigencia=date(2026, 10, 31),
            pcdt_slug="  ARTRITE_REUMATOIDE  ",
            gerar_ics=True,
        )
    )
    assert res.pcdt_encontrado is True
    assert res.validade_exames_pcdt_meses == 6
    assert res.data_inicio_renovacao_sugerida_iso == "2027-02-28"
    assert res.ics_conteudo is not None
    ics_lower = res.ics_conteudo.lower()
    assert "artrite" not in ics_lower
    assert "reumatoide" not in ics_lower
    assert "artrite_reumatoide" not in ics_lower

    res_miss = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(pcdt_slug="protocolo_inexistente")
    )
    assert res_miss.pcdt_encontrado is False
    assert res_miss.validade_exames_pcdt_meses is None


def test_calendario_lme_competencia_2027_provisional() -> None:
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(data_emissao_lme=date(2027, 1, 10)),
        reference_date=date(2027, 1, 15),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("cpf", "123.456.789-01"),
        ("cns", "700123456789012"),
        ("nome", "Maria Silva"),
        ("data_nascimento", "1990-01-01"),
        ("prontuario", "PR-123"),
        ("numero_lme", "LME-999"),
        ("cid10", "M05.9"),
    ],
)
def test_calendario_lme_rejects_pii_keys(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        CalendarioLmeCeafInput.model_validate({field: value})


def test_calendario_lme_rejects_inline_pii_in_slug() -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        CalendarioLmeCeafInput.model_validate({"pcdt_slug": "CID-10: M05.9"})
