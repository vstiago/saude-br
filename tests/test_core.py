"""Testes unitários do núcleo Zero-PII, aritmética Decimal e citações/emergência."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.core import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    FORBIDDEN_PII_KEYS,
    ActionStep,
    LegalCitation,
    StatutoryDeadline,
    StrictZeroPIIModel,
    format_brl,
    format_brl_from_cents,
    from_cents,
    quantize_brl,
    to_cents,
    validate_no_pii_text,
)


class _SampleInput(StrictZeroPIIModel):
    consulta: str = "losartana"


@pytest.mark.parametrize(
    "forbidden_key",
    sorted(
        {
            "cpf",
            "cns",
            "cartao_sus",
            "numero_cns",
            "numero_carteirinha",
            "carteirinha",
            "prontuario",
            "cid",
            "cid10",
            "cid11",
            "numero_receita",
            "numero_lme",
            "crm",
            "nome",
            "nome_completo",
            "nome_paciente",
            "telefone",
            "email",
            "data_nascimento",
            "endereco",
            "cep",
        }
    ),
)
def test_rejects_forbidden_pii_keys(forbidden_key: str) -> None:
    assert forbidden_key in FORBIDDEN_PII_KEYS
    with pytest.raises(ValidationError, match="Zero-PII"):
        _SampleInput.model_validate({"consulta": "dipirona", forbidden_key: "valor"})


def test_rejects_extra_unknown_key() -> None:
    with pytest.raises(ValidationError):
        _SampleInput.model_validate({"consulta": "dipirona", "campo_desconhecido": 1})


@pytest.mark.parametrize(
    "bad_text",
    [
        "123.456.789-01",
        "12345678901",
        "700123456789012",  # CNS 15 dígitos
        "700 1234 5678 9012",  # CNS com espaços
        "paciente@example.com",
        "(11) 98765-4321",
        "(11) 98765 4321",
        "CID-10: E11.9",
        "CID_10: E11.9",
        "cid11 A00",
        "12.345.678-X",
    ],
)
def test_rejects_pii_patterns_in_text(bad_text: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        _SampleInput.model_validate({"consulta": bad_text})


@pytest.mark.parametrize("variant_key", ["e-mail", "cid_10", "cpf_paciente", "cns-titular"])
def test_rejects_normalized_and_prefixed_pii_keys(variant_key: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        _SampleInput.model_validate({"consulta": "dipirona", variant_key: "valor"})


def test_allows_cpf_regular_boolean_non_pii() -> None:
    from saude_br.sus.models import FarmaciaPopularInput

    obj = FarmaciaPopularInput.model_validate(
        {"indicacao_clinica": "hipertensao", "cpf_regular": True}
    )
    assert obj.cpf_regular is True
    with pytest.raises(ValidationError, match="Zero-PII"):
        FarmaciaPopularInput.model_validate({"cpf_regular": "123.456.789-01"})


def test_rejects_pii_in_nested_structures() -> None:
    with pytest.raises(ValueError, match="Zero-PII"):
        validate_no_pii_text("meu CNS é 700123456789012", field_name="texto")

    class _Nested(StrictZeroPIIModel):
        itens: list[dict[str, str]]

    with pytest.raises(ValidationError, match="Zero-PII"):
        _Nested.model_validate({"itens": [{"cpf": "000.000.000-00"}]})

    class _WithSet(StrictZeroPIIModel):
        tags: set[str]

    with pytest.raises(ValidationError, match="Zero-PII"):
        _WithSet.model_validate({"tags": {"123.456.789-01"}})


def test_allows_reference_date_and_drug_names() -> None:
    assert validate_no_pii_text("2026-10-01") == "2026-10-01"
    obj = _SampleInput.model_validate({"consulta": "losartana potássica 50 mg"})
    assert obj.consulta == "losartana potássica 50 mg"


def test_decimal_and_cents_helpers() -> None:
    assert quantize_brl(Decimal("12.345")) == Decimal("12.35")
    assert to_cents("1621.00") == 162100
    assert to_cents(Decimal("12.345")) == 1235
    assert to_cents(10) == 1000
    assert from_cents(162100) == Decimal("1621.00")
    assert format_brl(Decimal("1621.00")) == "R$ 1.621,00"
    assert format_brl(Decimal("-1.86")) == "-R$ 1,86"
    assert format_brl_from_cents(123456) == "R$ 1.234,56"
    with pytest.raises(ValueError, match="booleano"):
        to_cents(True)
    with pytest.raises(ValueError, match="booleano"):
        from_cents(False)
    with pytest.raises(ValueError, match="float"):
        to_cents(12.34)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="float"):
        from_cents(1234.0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="inválido"):
        to_cents("abc")
    with pytest.raises(ValueError, match="não finito"):
        to_cents(Decimal("NaN"))


def test_disclaimer_and_emergency_channels() -> None:
    assert "NÃO é ferramenta médica" in AVISO_LEGAL_SAUDE
    assert "diagnóstico" in AVISO_LEGAL_SAUDE
    assert "posologia" in AVISO_LEGAL_SAUDE
    numbers = {c.numero for c in CANAIS_EMERGENCIA}
    assert {"192", "193", "188", "136", "0800 701 9656"}.issubset(numbers)

    cit = LegalCitation(
        norma="Lei nº 8.080/1990",
        dispositivo="Art. 19-M",
        url_oficial="https://www.planalto.gov.br/ccivil_03/leis/l8080.htm",
        resumo="Assistência terapêutica integral.",
    )
    assert cit.norma == "Lei nº 8.080/1990"
    dl = StatutoryDeadline(
        descricao="Prazo teste",
        prazo_quantidade=10,
        unidade="dias_uteis",
        base_legal="RN 566/2022",
    )
    assert dl.prazo_quantidade == 10
    step = ActionStep(ordem=1, canal="OuvSUS 136", acao="Registrar protocolo.")
    assert step.ordem == 1
