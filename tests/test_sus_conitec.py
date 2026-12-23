"""Testes do motor consultar_conitec_pcdts e integração com avaliar_acesso_rename_e_falta_sus."""

from __future__ import annotations

import copy
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from etl.common import init_saude_sqlite_schema
from etl.conitec import build_conitec_pcdts_artifacts
from pydantic import ValidationError

from saude_br.sus import (
    AVISO_NAO_CLINICO_CONITEC,
    AcessoRenameFaltaSusInput,
    ConsultarConitecPcdtsInput,
    avaliar_acesso_rename_e_falta_sus,
    consultar_conitec_pcdts,
    validate_conitec_pcdts_payload,
)


def _sample_conitec_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dataset": "conitec_pcdts",
        "snapshot_tag": "test-conitec",
        "data_atualizacao": "2026-12-10",
        "tipos_documento": ["pcdt", "ddt", "recomendacao_tecnologia"],
        "statuses_recomendacao": ["vigente", "incorporado", "nao_incorporado", "em_analise"],
        "rows": [
            [
                "PCDT-ASMA-01",
                "Asma",
                0,
                "Portaria Conjunta SAES/SCTIE/MS nº 43/2026",
                "2026-04-02",
                0,
                "Asma",
                "https://www.gov.br/conitec/pt-br/asma",
            ],
            [
                "PCDT-ASMA-02",
                "PCDT de Asma Grave",
                0,
                "Portaria Conjunta SAES/SCTIE/MS nº 50/2026",
                "2026-05-10",
                1,
                "Mepolizumabe para asma grave",
                "https://www.gov.br/conitec/pt-br/asma-grave",
            ],
            [
                "REC-ASMA-NULL",
                "Atualização Asma",
                2,
                "",
                None,
                3,
                "Tezepelumabe para asma",
                "https://www.gov.br/conitec/pt-br/tezepelumabe",
            ],
            [
                "DDT-PLASMA",
                "DDT de Plasmaférese",
                1,
                "Portaria SAS/MS nº 100/2025",
                "2025-11-20",
                0,
                "Plasmaférese terapêutica",
                "https://www.gov.br/conitec/pt-br/plasmaferese",
            ],
            [
                "REC-AMIDIP",
                "Recomendação Amidipirona",
                2,
                "Portaria SCTIE/MS nº 12/2024",
                "2024-03-10",
                2,
                "Amidipirona",
                "https://bvsms.saude.gov.br/bvs/saudelegis/sctie/2024/prt0012.html",
            ],
            [
                "PCDT-100PCT",
                "PCDT Teste 100%_Literal\\Path",
                0,
                "Portaria Especial 100%",
                "2026-01-01",
                0,
                "Condição_Teste",
                "https://www.in.gov.br/web/dou/-/teste-100",
            ],
        ],
    }


def test_search_filters_empty_fold_and_deterministic_sort() -> None:
    payload = _sample_conitec_payload()

    res = consultar_conitec_pcdts(ConsultarConitecPcdtsInput(consulta="asma"), payload=payload)
    assert res.fonte_dados == "payload_local"
    assert res.data_atualizacao == "2026-12-10"
    assert res.total_encontrados == 4
    # Exact normalized match primeiro, depois data desc (nulls last), depois id_registro asc.
    assert [r.id_registro for r in res.registros] == [
        "PCDT-ASMA-01",
        "PCDT-ASMA-02",
        "DDT-PLASMA",
        "REC-ASMA-NULL",
    ]
    assert res.aviso_nao_clinico == AVISO_NAO_CLINICO_CONITEC
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert {"192", "193", "188", "136", "0800 701 9656"}.issubset(
        {c.numero for c in res.canais_emergencia}
    )

    normas = [c.norma for c in res.citacoes]
    assert "Portal da CONITEC — Ministério da Saúde" in normas
    assert "Lei nº 8.080/1990, arts. 19-M a 19-U" in normas
    assert "STF Súmulas Vinculantes nº 60 e nº 61" in normas
    assert "Lei nº 14.454/2022 e STF ADI 7.265" in normas
    sv_cit = next(c for c in res.citacoes if c.norma == "STF Súmulas Vinculantes nº 60 e nº 61")
    assert "medicamentos" in sv_cit.resumo
    assert "RE 1.366.243" in sv_cit.dispositivo
    assert "RE 566.471" in sv_cit.dispositivo

    filt = consultar_conitec_pcdts(
        ConsultarConitecPcdtsInput(
            consulta="asma",
            status="incorporado",
            tipo_documento="pcdt",
        ),
        payload=payload,
    )
    assert [r.id_registro for r in filt.registros] == ["PCDT-ASMA-02"]

    # Busca por portaria (NFKD dobra "º" -> "o", idêntico em Python e JS)
    port = consultar_conitec_pcdts(
        ConsultarConitecPcdtsInput(consulta="portaria conjunta saes/sctie/ms nº 43"),
        payload=payload,
    )
    assert [r.id_registro for r in port.registros] == ["PCDT-ASMA-01"]

    # Empty-fold guard: não pode despejar o catálogo inteiro!
    empty_fold = consultar_conitec_pcdts(ConsultarConitecPcdtsInput(consulta="€€"), payload=payload)
    assert empty_fold.total_encontrados == 0
    assert empty_fold.registros == []

    # Catálogo ausente
    missing = consultar_conitec_pcdts(ConsultarConitecPcdtsInput(consulta="asma"))
    assert missing.fonte_dados == "catalogo_nao_baixado"
    assert missing.total_encontrados == 0


def test_sqlite_escape_like_and_order_before_limit(tmp_path: Path) -> None:
    payload = _sample_conitec_payload()
    src = tmp_path / "fixture.json"
    records = [
        {
            "id_registro": r[0],
            "titulo": r[1],
            "tipo_documento": payload["tipos_documento"][r[2]],
            "portaria_vigente": r[3],
            "data_publicacao": r[4],
            "status_recomendacao": payload["statuses_recomendacao"][r[5]],
            "tecnologia_ou_condicao": r[6],
            "url_oficial": r[7],
        }
        for r in payload["rows"]
    ]
    src.write_text(
        json.dumps({"data_atualizacao": "2026-12-10", "records": records}, ensure_ascii=False),
        encoding="utf-8",
    )
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    build_conitec_pcdts_artifacts(
        input_path=src,
        output_dir=tmp_path / "out",
        snapshot_tag="sq-test",
        sqlite_conn=conn,
    )
    conn.close()

    # % _ \ devem ser tratados como literais via ESCAPE '\'.
    pct = consultar_conitec_pcdts(
        ConsultarConitecPcdtsInput(consulta="100%_Literal\\Path"),
        sqlite_path=db_path,
    )
    assert [r.id_registro for r in pct.registros] == ["PCDT-100PCT"]

    # Ordenação exata antes do LIMIT.
    limited = consultar_conitec_pcdts(
        ConsultarConitecPcdtsInput(consulta="asma", limite=2),
        sqlite_path=db_path,
    )
    assert limited.total_encontrados == 4
    assert [r.id_registro for r in limited.registros] == ["PCDT-ASMA-01", "PCDT-ASMA-02"]


def test_strict_input_and_payload_validation() -> None:
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "a"})
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma\n"})
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma\x85"})
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma", "limite": True})
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma", "status": "outro"})
    with pytest.raises(ValidationError):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma", "extra": 1})
    with pytest.raises(ValidationError, match="Zero-PII"):
        ConsultarConitecPcdtsInput.model_validate({"consulta": "asma", "cpf": "123.456.789-01"})

    base = _sample_conitec_payload()

    dup = copy.deepcopy(base)
    dup["rows"].append(copy.deepcopy(dup["rows"][0]))
    with pytest.raises(ValueError, match="duplicado"):
        validate_conitec_pcdts_payload(dup)

    neg_idx = copy.deepcopy(base)
    neg_idx["rows"][0][2] = -1
    with pytest.raises(ValueError, match="faixa"):
        validate_conitec_pcdts_payload(neg_idx)

    for bad_url_val in (
        "https://evil.example/pcdt",
        "https://:@www.gov.br/conitec/",
        "https://www.gov.br:0443/conitec/",
        "https://www.gov.br/conitec/\x85",
        "https://www.gov.br/conitec/\u00a0",
    ):
        bad_url = copy.deepcopy(base)
        bad_url["rows"][0][7] = bad_url_val
        with pytest.raises(ValueError, match="url_oficial"):
            validate_conitec_pcdts_payload(bad_url)

    bad_date = copy.deepcopy(base)
    bad_date["rows"][0][4] = "2026-02-30"
    with pytest.raises(ValueError, match="data_publicacao"):
        validate_conitec_pcdts_payload(bad_date)

    bad_enum = copy.deepcopy(base)
    bad_enum["statuses_recomendacao"].append("invalido")
    with pytest.raises(ValueError, match="statuses_recomendacao"):
        validate_conitec_pcdts_payload(bad_enum)

    bad_arity = copy.deepcopy(base)
    bad_arity["rows"][0].pop()
    with pytest.raises(ValueError, match="8 elementos"):
        validate_conitec_pcdts_payload(bad_arity)

    with pytest.raises(ValidationError):
        AcessoRenameFaltaSusInput.model_validate({"medicamento_ou_tecnologia": " " * 200})
    with pytest.raises(ValidationError):
        AcessoRenameFaltaSusInput.model_validate(
            {"medicamento_ou_tecnologia": "   " + "a" * 120 + "   "}
        )
    with pytest.raises(ValidationError):
        AcessoRenameFaltaSusInput.model_validate({"medicamento_ou_tecnologia": "asma\x85"})


def test_rename_integration_token_boundary_and_backwards_compat(tmp_path: Path) -> None:
    payload = _sample_conitec_payload()

    # Retrocompatibilidade 100%: sem conitec_payload/sqlite_path.
    compat = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(componente_suspeito="ceaf_especializado", pcdt_slug="asma")
    )
    assert compat.checklist_pcdt is not None
    assert compat.conitec_matches == []
    assert compat.nota_conitec is None

    # Com conitec_payload e pcdt_slug="asma":
    # - checklist_pcdt detalhado permanece como prioridade
    # - DDT de Plasmaférese (contém substring "asma") NÃO pode dar falso positivo!
    asma_res = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(componente_suspeito="ceaf_especializado", pcdt_slug="asma"),
        conitec_payload=payload,
    )
    assert asma_res.checklist_pcdt is not None
    assert [m.id_registro for m in asma_res.conitec_matches] == [
        "PCDT-ASMA-01",
        "PCDT-ASMA-02",
        "REC-ASMA-NULL",
    ]
    assert "DDT-PLASMA" not in [m.id_registro for m in asma_res.conitec_matches]
    assert asma_res.nota_conitec is not None
    assert "prioritária" in asma_res.nota_conitec

    # Anti-substring falso positivo: "dipirona" NÃO pode casar com "Amidipirona"!
    dip_res = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="cbaf_basico",
            medicamento_ou_tecnologia="dipirona",
        ),
        conitec_payload=payload,
    )
    assert dip_res.conitec_matches == []
    assert dip_res.nota_conitec is not None
    assert "Nenhum registro oficial CONITEC" in dip_res.nota_conitec

    # Também funciona via SQLite.
    src = tmp_path / "fixture.json"
    src.write_text(
        json.dumps(
            {
                "data_atualizacao": "2026-12-10",
                "records": [
                    {
                        "id_registro": r[0],
                        "titulo": r[1],
                        "tipo_documento": payload["tipos_documento"][r[2]],
                        "portaria_vigente": r[3],
                        "data_publicacao": r[4],
                        "status_recomendacao": payload["statuses_recomendacao"][r[5]],
                        "tecnologia_ou_condicao": r[6],
                        "url_oficial": r[7],
                    }
                    for r in payload["rows"]
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    build_conitec_pcdts_artifacts(
        input_path=src,
        output_dir=tmp_path / "out",
        snapshot_tag="sq-rename",
        sqlite_conn=conn,
    )
    conn.close()

    sq_res = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            medicamento_ou_tecnologia="asma",
        ),
        sqlite_path=db_path,
    )
    assert [m.id_registro for m in sq_res.conitec_matches] == [
        "PCDT-ASMA-01",
        "PCDT-ASMA-02",
        "REC-ASMA-NULL",
    ]

    # pcdt_slug="dpoc" deve casar título oficial sem sigla parentética "(DPOC)".
    dpoc_payload = copy.deepcopy(payload)
    dpoc_payload["rows"].append(
        [
            "PCDT-DPOC-01",
            "Doença Pulmonar Obstrutiva Crônica",
            0,
            "Portaria Conjunta SAES/SCTIE/MS nº 29/2025",
            "2025-11-28",
            0,
            "Doença Pulmonar Obstrutiva Crônica",
            "https://www.gov.br/conitec/pt-br/dpoc",
        ]
    )
    dpoc_res = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(componente_suspeito="ceaf_especializado", pcdt_slug="dpoc"),
        conitec_payload=dpoc_payload,
    )
    assert [m.id_registro for m in dpoc_res.conitec_matches] == ["PCDT-DPOC-01"]

    # Linha SQLite corrompida deve lançar ValueError (nunca ser ignorada silenciosamente).
    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE conitec_pcdts SET url_oficial = ? WHERE id_registro = ?",
        ("https://evil.example/bad", "PCDT-ASMA-01"),
    )
    conn.commit()
    conn.close()
    with pytest.raises(ValueError, match="url_oficial"):
        avaliar_acesso_rename_e_falta_sus(
            AcessoRenameFaltaSusInput(
                componente_suspeito="ceaf_especializado",
                medicamento_ou_tecnologia="asma",
            ),
            sqlite_path=db_path,
        )
