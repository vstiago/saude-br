"""Testes unitários do Calendário de Renovação LME/CEAF com .ics Zero-PII."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.sus import (
    CalendarioLmeCeafInput,
    add_months_clamped,
    build_lme_zero_pii_ics,
    calcular_calendario_lme_ceaf,
)
from saude_br.sus.lme_calendario import _escape_ics, _fold_ics_line


def test_add_months_clamped_end_of_month_and_leap_year() -> None:
    assert add_months_clamped(date(2026, 8, 31), 6) == date(2027, 2, 28)
    assert add_months_clamped(date(2026, 10, 31), 4) == date(2027, 2, 28)
    assert add_months_clamped(date(2026, 9, 30), 5) == date(2027, 2, 28)
    assert add_months_clamped(date(2027, 8, 31), 6) == date(2028, 2, 29)
    assert add_months_clamped(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months_clamped(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months_clamped(date(2026, 3, 31), 1) == date(2026, 4, 30)
    with pytest.raises(ValueError, match="faixa segura"):
        add_months_clamped(date(9998, 12, 31), 24)
    with pytest.raises(ValueError, match="datetime"):
        add_months_clamped(datetime(2026, 1, 1, 12, 0), 1)
    with pytest.raises(ValueError, match="inteiro"):
        add_months_clamped(date(2026, 1, 1), True)


def test_ics_escape_and_utf8_folding_rfc5545() -> None:
    escaped = _escape_ics("A\\B;C,D\r\nE\nF\rG")
    assert escaped == r"A\\B\;C\,D E F G"
    sample = "DESCRIPTION:" + "éçã€" * 30
    folded = _fold_ics_line(sample)
    for raw_line in folded.split("\r\n"):
        assert len(raw_line.encode("utf-8")) <= 75
    assert folded.replace("\r\n ", "") == sample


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
    # Garante exclusivamente CRLF (nenhum LF ou CR solto).
    stripped_crlf = ics.replace("\r\n", "")
    assert "\n" not in stripped_crlf
    assert "\r" not in stripped_crlf
    # RFC 5545 §3.1: toda linha física possui no máximo 75 octetos UTF-8.
    for raw_line in ics.split("\r\n")[:-1]:
        assert len(raw_line.encode("utf-8")) <= 75
    unfolded = ics.replace("\r\n ", "")
    assert ics.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n")
    assert ics.endswith("END:VCALENDAR\r\n")
    assert unfolded.count("BEGIN:VEVENT") == 4
    assert unfolded.count("END:VEVENT") == 4
    assert "DTSTART;VALUE=DATE:20261030\r\n" in unfolded
    assert "DTEND;VALUE=DATE:20261031\r\n" in unfolded
    assert "DTSTART;VALUE=DATE:20270228\r\n" in unfolded
    assert "DTEND;VALUE=DATE:20270301\r\n" in unfolded
    assert "UID:lme-" in unfolded
    assert "@saude-br.invalid\r\n" in unfolded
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
    ics_lower = res.ics_conteudo.replace("\r\n ", "").lower()
    assert "artrite" not in ics_lower
    assert "reumatoide" not in ics_lower
    assert "artrite_reumatoide" not in ics_lower
    assert "cpf" not in ics_lower
    assert "cns" not in ics_lower
    assert "numero_protocolo" not in ics_lower
    assert "protocolo nº" not in ics_lower

    res_miss = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(pcdt_slug="protocolo_inexistente")
    )
    assert res_miss.pcdt_encontrado is False
    assert res_miss.validade_exames_pcdt_meses is None


def test_calendario_lme_dynamic_params_no_hardcoded_90_or_136(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "rename": base.rename.model_copy(
                update={"lme_validade_protocolo_dias": 120, "lme_vigencia_autorizacao_meses": 9}
            ),
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.sus.lme_calendario.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(
            data_emissao_lme=date(2026, 8, 1),
            data_inicio_vigencia=date(2026, 8, 31),
            gerar_ics=True,
        )
    )
    assert res.data_limite_protocolo_iso == "2026-11-29"
    assert res.data_fim_vigencia_iso == "2027-05-31"
    assert "120 dias" in res.resumo
    assert "9 meses" in res.resumo
    assert "90 dias" not in res.resumo
    all_docs = [doc for passo in res.passos_praticos for doc in passo.documentos_sugeridos]
    assert any("120 dias" in d for d in all_docs)
    assert all("90 dias" not in d for d in all_docs)
    assert any("999" in passo.canal for passo in res.passos_praticos)
    assert all("136" not in passo.canal for passo in res.passos_praticos)
    assert res.ics_conteudo is not None
    unfolded = res.ics_conteudo.replace("\r\n ", "")
    assert "120 dias" in unfolded
    assert "9 meses" in unfolded
    assert "90 dias" not in unfolded


def test_calendario_lme_vigencia_1_mes_pluralization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "rename": base.rename.model_copy(update={"lme_vigencia_autorizacao_meses": 1}),
        }
    )
    monkeypatch.setattr(
        "saude_br.sus.lme_calendario.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(data_inicio_vigencia=date(2026, 8, 1), gerar_ics=True)
    )
    assert "1 mês" in res.resumo
    assert "1 meses" not in res.resumo
    assert any("no próprio mês do fim da vigência" in p.base_legal for p in res.prazos_legais)
    assert all("0 meses antes" not in p.base_legal for p in res.prazos_legais)
    assert all("1 meses" not in p.acao for p in res.passos_praticos)
    assert all("1 meses" not in c.resumo for c in res.citacoes)
    assert res.ics_conteudo is not None
    assert "(1 mes)" in res.ics_conteudo
    assert "1 meses" not in res.ics_conteudo


def test_calendario_lme_competencia_2027_provisional() -> None:
    res = calcular_calendario_lme_ceaf(
        CalendarioLmeCeafInput(data_emissao_lme=date(2027, 1, 10)),
        reference_date=date(2027, 1, 15),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True


def test_calendario_lme_reference_date_and_overflow_guards() -> None:
    with pytest.raises(ValueError, match="não pode ser futura"):
        calcular_calendario_lme_ceaf(
            CalendarioLmeCeafInput(data_emissao_lme=date(2026, 10, 15)),
            reference_date=date(2026, 10, 1),
        )
    with pytest.raises(ValueError, match="datetime"):
        calcular_calendario_lme_ceaf(
            CalendarioLmeCeafInput(), reference_date=datetime(2026, 10, 1, 9, 0)
        )
    with pytest.raises(ValueError, match="1900"):
        calcular_calendario_lme_ceaf(CalendarioLmeCeafInput(), reference_date=date(1899, 12, 31))
    with pytest.raises(ValueError, match="9998"):
        calcular_calendario_lme_ceaf(CalendarioLmeCeafInput(), reference_date=date(9999, 1, 1))
    with pytest.raises(ValueError, match="limite"):
        build_lme_zero_pii_ics(
            data_limite_protocolo=date(9999, 12, 31),
            data_inicio_renovacao=None,
            data_protocolo_renovacao=None,
            data_fim_vigencia=None,
            validade_protocolo_dias=90,
            vigencia_meses=6,
        )
    with pytest.raises(ValueError, match="inteiro > 0"):
        build_lme_zero_pii_ics(
            data_limite_protocolo=date(2026, 10, 1),
            data_inicio_renovacao=None,
            data_protocolo_renovacao=None,
            data_fim_vigencia=None,
            validade_protocolo_dias=0,
            vigencia_meses=6,
        )
    with pytest.raises(ValueError, match="datetime"):
        build_lme_zero_pii_ics(
            data_limite_protocolo=datetime(2026, 10, 1, 12, 0),
            data_inicio_renovacao=None,
            data_protocolo_renovacao=None,
            data_fim_vigencia=None,
            validade_protocolo_dias=90,
            vigencia_meses=6,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"gerar_ics": 1},
        {"gerar_ics": 0},
        {"gerar_ics": "true"},
        {"gerar_ics": "false"},
        {"gerar_ics": None},
        {"data_emissao_lme": datetime(2026, 10, 1, 12, 0)},
        {"data_emissao_lme": date(1899, 12, 31)},
        {"data_emissao_lme": date(9999, 1, 1)},
        {"data_emissao_lme": "1899-12-31"},
        {"data_emissao_lme": "9999-01-01"},
        {"data_emissao_lme": " 2026-10-01 "},
        {"data_emissao_lme": "2026-10-01\n"},
        {"data_emissao_lme": "2026-02-29"},
        {"data_emissao_lme": "2026-02-30"},
        {"data_emissao_lme": "01/10/2026"},
        {"data_emissao_lme": 20261001},
        {"data_emissao_lme": 10.5},
        {"data_emissao_lme": True},
        {"data_inicio_vigencia": datetime(2026, 10, 1, 12, 0)},
        {"data_inicio_vigencia": " 2026-10-01 "},
        {"data_inicio_vigencia": "2026-02-30"},
        {"data_inicio_vigencia": "9999-01-01"},
        {"pcdt_slug": 123},
        {"pcdt_slug": True},
        {"pcdt_slug": b"asma"},
        {"pcdt_slug": "asma\n"},
        {"pcdt_slug": "asma\x00"},
        {"pcdt_slug": " " + "a" * 80},
        {"campo_extra": 1},
    ],
)
def test_calendario_lme_strict_validation(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CalendarioLmeCeafInput.model_validate(payload)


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
