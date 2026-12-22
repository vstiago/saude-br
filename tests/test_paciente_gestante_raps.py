"""Testes unitários de direitos da gestante, parto, triagem neonatal e roteador RAPS."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.paciente import AvaliarGestanteRapsInput, avaliar_gestante_e_raps
from saude_br.paciente.models import (
    EtapaGestacao,
    ModalidadeInternacaoRaps,
    PublicoRaps,
)

EXPECTED_EMERGENCY_NUMBERS: set[str] = {"192", "193", "188", "136", "0800 701 9656"}


def _ouvsus_steps(passos: list[str], tel: str = "136") -> list[str]:
    return [p for p in passos if f"OuvSUS {tel}" in p]


def test_gestante_pre_natal() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="pre_natal",
        )
    )
    assert res.modo == "gestante_parto_neonatal"
    assert res.status == "direito_assegurado"
    assert res.versao_parametros == "2026-10"
    assert res.provisional is False
    assert res.porta_entrada_recomendada is None
    assert res.exige_encaminhamento_previo is None
    assert res.prazo_comunicacao_mp_horas is None
    assert res.prazo_mp_excedido is None
    assert res.testes_neonatais_gratuitos == []
    assert res.alertas == []
    cits = {c.norma: c for c in res.citacoes}
    assert "Lei nº 14.721/2023" in cits
    assert "art. 8º, § 11" in cits["Lei nº 14.721/2023"].dispositivo.lower()
    assert "art. 10, vii" in cits["Lei nº 14.721/2023"].dispositivo.lower()
    assert "após avaliação do profissional de saúde" in cits["Lei nº 14.721/2023"].resumo
    assert "Lei nº 14.737/2023" in cits
    for trecho in ("§ 2º", "§ 2º-A", "§ 4º", "§ 5º"):
        assert trecho in cits["Lei nº 14.737/2023"].resumo
    assert "Lei nº 11.634/2007" in cits
    assert "I e II" in cits["Lei nº 11.634/2007"].dispositivo
    assert "art. 2º" in cits["Lei nº 11.634/2007"].dispositivo
    assert any("após avaliação do profissional de saúde" in d for d in res.direitos_garantidos)
    assert any("24h" in d for d in res.direitos_garantidos)
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res.canais_emergencia})


def test_gestante_vinculacao_maternidade_informada_e_ausente() -> None:
    res_ok = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="vinculacao_maternidade",
            maternidade_vinculada_informada=True,
        )
    )
    assert res_ok.status == "direito_assegurado"
    assert res_ok.alertas == []
    joined_dir = " ".join(res_ok.direitos_garantidos)
    assert "vaga sempre" not in joined_dir.lower()
    assert "vaga sempre" not in res_ok.resumo.lower()
    assert "intercorrência pré-natal" in joined_dir
    assert "transferência segura" in joined_dir
    assert "Rede Alyne" in joined_dir
    assert "5.350/2024" in joined_dir
    cits = {c.norma: c for c in res_ok.citacoes}
    assert "Lei nº 11.634/2007" in cits
    assert "Portaria GM/MS nº 5.350/2024 (Rede Alyne)" in cits
    assert "Lei nº 11.108/2005" in cits
    assert "visita prévia" not in cits["Lei nº 11.634/2007"].resumo.lower()
    assert "visita prévia" in cits["Portaria GM/MS nº 5.350/2024 (Rede Alyne)"].resumo.lower()

    res_sem = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="vinculacao_maternidade",
            maternidade_vinculada_informada=False,
        )
    )
    assert res_sem.status == "atencao_ou_irregularidade"
    assert any("11.634/2007" in a for a in res_sem.alertas)
    assert len(_ouvsus_steps(res_sem.passos_praticos)) == 1
    assert any("13.460/2017" in c.norma for c in res_sem.citacoes)
    assert "vaga sempre" not in res_sem.resumo.lower()


def test_gestante_parto_pos_parto() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="parto_pos_parto",
        )
    )
    assert res.status == "direito_assegurado"
    cits = {c.norma: c for c in res.citacoes}
    assert "Lei nº 11.108/2005" in cits
    assert "Portaria MS nº 2.418" in cits["Lei nº 11.108/2005"].dispositivo
    assert "acomodação e principais refeições" in cits["Lei nº 11.108/2005"].resumo
    assert "Lei nº 14.721/2023" in cits
    assert "Lei nº 14.737/2023" in cits
    assert any("10 dias após o parto" in d for d in res.direitos_garantidos)
    assert any("2.418/2005" in d for d in res.direitos_garantidos)


def test_gestante_triagem_neonatal_5_testes_e_citacoes_oficiais() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="triagem_neonatal",
        )
    )
    assert res.status == "direito_assegurado"
    assert len(res.testes_neonatais_gratuitos) == 5
    joined = " | ".join(res.testes_neonatais_gratuitos)
    assert "Teste do Pezinho ampliado" in joined
    assert "14.154/2021" in joined
    assert "Teste da Orelhinha" in joined
    assert "12.303/2010" in joined
    assert "Teste do Olhinho" in joined
    assert "Diretrizes de Atenção à Saúde Ocular na Infância" in joined
    assert "Teste do Coraçãozinho" in joined
    assert "Portaria SCTIE/MS nº 20, de 10 de junho de 2014" in joined
    assert "Teste da Linguinha" in joined
    assert "13.002/2014" in joined

    cits = {c.norma: c for c in res.citacoes}
    assert "Lei nº 14.154/2021" in cits
    assert "§ 4º" in cits["Lei nº 14.154/2021"].resumo
    assert "dever de informação" in cits["Lei nº 14.154/2021"].resumo
    assert "3 dias úteis" not in " ".join(c.resumo for c in res.citacoes)
    assert "Portaria SCTIE/MS nº 20, de 10 de junho de 2014" in cits
    assert (
        cits["Portaria SCTIE/MS nº 20, de 10 de junho de 2014"].url_oficial
        == "https://www.gov.br/saude/pt-br/centrais-de-conteudo/publicacoes/"
        "notas-tecnicas/2021/nota-tecnica-no-18-2021.pdf"
    )
    assert "Diretrizes de Atenção à Saúde Ocular na Infância (Ministério da Saúde)" in cits


@pytest.mark.parametrize(
    ("etapa", "normas_esperadas", "trecho_proibido"),
    [
        ("pre_natal", ("14.737/2023", "11.634/2007"), "11.108/2005"),
        ("vinculacao_maternidade", ("11.634/2007", "11.108/2005"), "14.737/2023"),
        ("parto_pos_parto", ("11.634/2007", "11.108/2005", "14.737/2023"), None),
        (
            "triagem_neonatal",
            ("14.154/2021", "12.303/2010", "13.002/2014", "Portaria SCTIE/MS nº 20/2014"),
            "maternidade vinculada",
        ),
    ],
)
def test_gestante_recusa_escopada_e_citacoes_consistentes(
    etapa: EtapaGestacao,
    normas_esperadas: tuple[str, ...],
    trecho_proibido: str | None,
) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao=etapa,
            maternidade_vinculada_informada=(etapa != "vinculacao_maternidade"),
            houve_recusa_vaga_ou_acompanhante=True,
        )
    )
    assert res.status == "atencao_ou_irregularidade"
    assert any("RECUSA IRREGULAR" in a for a in res.alertas)
    normas_list = [c.norma for c in res.citacoes]
    assert len(normas_list) == len(set(normas_list)), f"Citações duplicadas: {normas_list}"
    normas_joined = " ".join(normas_list)
    for norma in normas_esperadas:
        assert norma in " ".join(res.alertas)
        if "Portaria SCTIE" in norma:
            assert "Portaria SCTIE/MS nº 20" in normas_joined
        else:
            assert norma in normas_joined
    if trecho_proibido is not None:
        assert trecho_proibido not in " ".join(res.alertas)
    assert res.resumo.count("Atenção —") == 1
    assert ": Atenção" not in res.resumo
    assert len(_ouvsus_steps(res.passos_praticos)) == 1
    passos = " ".join(res.passos_praticos)
    assert "por escrito" in passos
    assert "DPE/DPU" in passos
    assert "Ministério Público" in passos
    assert "0800 701 9656" in passos


def test_gestante_flags_fora_de_contexto() -> None:
    res_pn = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="pre_natal",
            maternidade_vinculada_informada=False,
        )
    )
    assert res_pn.status == "atencao_ou_irregularidade"
    assert any("11.634/2007" in a for a in res_pn.alertas)
    assert len(_ouvsus_steps(res_pn.passos_praticos)) == 1

    res_parto = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="parto_pos_parto",
            maternidade_vinculada_informada=False,
        )
    )
    assert res_parto.status == "direito_assegurado"
    assert any("maternidade_vinculada_informada=False" in a for a in res_parto.alertas)
    assert any("11.634/2007" in c.norma for c in res_parto.citacoes)

    res_neo = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="triagem_neonatal",
            maternidade_vinculada_informada=False,
        )
    )
    assert res_neo.status == "direito_assegurado"
    assert any("maternidade_vinculada_informada=False" in a for a in res_neo.alertas)


@pytest.mark.parametrize(
    ("publico", "trecho_esperado"),
    [
        ("adulto_geral", "CAPS I / II / III"),
        ("crianca_adolescente", "CAPS i"),
        ("alcool_outras_drogas", "CAPS AD / CAPS AD III"),
        ("urgencia_crise", "CVV 188"),
    ],
)
def test_raps_todos_publicos_porta_aberta(publico: PublicoRaps, trecho_esperado: str) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            publico_raps=publico,
        )
    )
    assert res.modo == "saude_mental_raps"
    assert res.status == "direito_assegurado"
    assert res.exige_encaminhamento_previo is False
    assert res.porta_entrada_recomendada is not None
    assert trecho_esperado in res.porta_entrada_recomendada
    assert res.testes_neonatais_gratuitos == []
    assert res.prazo_comunicacao_mp_horas is None
    assert res.prazo_mp_excedido is None
    assert res.versao_parametros == "2026-10"
    assert res.provisional is False
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res.canais_emergencia})
    assert any("3.088/2011" in c.dispositivo for c in res.citacoes)
    assert any("art. 4º" in d for d in res.direitos_garantidos)
    assert len(_ouvsus_steps(res.passos_praticos)) == 1
    passos = " ".join(res.passos_praticos)
    assert "188" in passos
    assert "192" in passos
    assert "193" in passos
    assert "136" in passos
    if publico == "urgencia_crise":
        alertas = " ".join(res.alertas)
        assert "188" in alertas
        assert "192" in alertas
        assert "193" in alertas


def test_raps_exigencia_indevida_encaminhamento_caps_sem_duplicar_ouvsus() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            publico_raps="adulto_geral",
            unidade_exigiu_encaminhamento_caps=True,
        )
    )
    assert res.status == "atencao_ou_irregularidade"
    assert res.exige_encaminhamento_previo is False
    assert any("porta aberta" in a for a in res.alertas)
    assert any("3.088/2011" in a for a in res.alertas)
    assert len(_ouvsus_steps(res.passos_praticos)) == 1


def test_raps_modalidades_voluntaria_e_compulsoria() -> None:
    res_vol = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="voluntaria",
        )
    )
    assert res_vol.status == "direito_assegurado"
    assert res_vol.prazo_comunicacao_mp_horas is None
    assert res_vol.prazo_mp_excedido is None
    assert any("laudo médico circunstanciado" in d for d in res_vol.direitos_garantidos)
    assert any("art. 6º" in d for d in res_vol.direitos_garantidos)
    assert any("declaração assinada" in d for d in res_vol.direitos_garantidos)
    assert any("art. 7º" in d for d in res_vol.direitos_garantidos)

    res_comp = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="compulsoria",
        )
    )
    assert res_comp.status == "direito_assegurado"
    assert res_comp.prazo_comunicacao_mp_horas is None
    assert res_comp.prazo_mp_excedido is None
    assert any("art. 6º" in d for d in res_comp.direitos_garantidos)
    assert any(
        "levará em conta as condições de segurança do estabelecimento, quanto à salvaguarda "
        "do paciente, dos demais internados e funcionários" in d
        for d in res_comp.direitos_garantidos
    )
    assert any("art. 9º" in d for d in res_comp.direitos_garantidos)


@pytest.mark.parametrize(
    "modalidade",
    ["nenhuma_ambulatorial", "voluntaria", "compulsoria"],
)
def test_raps_prazo_mp_fora_de_contexto_gera_alerta(
    modalidade: ModalidadeInternacaoRaps,
) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao=modalidade,
            horas_desde_internacao_involuntaria=100,
            comunicacao_mp_realizada=False,
        )
    )
    assert res.status == "direito_assegurado"
    assert res.prazo_comunicacao_mp_horas is None
    assert res.prazo_mp_excedido is None
    assert any("apenas à modalidade 'involuntaria'" in a for a in res.alertas)


@pytest.mark.parametrize(
    ("horas", "comunicada", "esperado_excedido", "esperado_status"),
    [
        (71, False, False, "direito_assegurado"),
        (72, False, False, "direito_assegurado"),
        (73, False, True, "prazo_excedido"),
        (71, True, False, "direito_assegurado"),
        (72, True, False, "direito_assegurado"),
        (73, True, False, "direito_assegurado"),
    ],
)
def test_raps_internacao_involuntaria_prazo_72h(
    horas: int,
    comunicada: bool,
    esperado_excedido: bool,
    esperado_status: str,
) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=horas,
            comunicacao_mp_realizada=comunicada,
        )
    )
    assert res.prazo_comunicacao_mp_horas == 72
    assert res.prazo_mp_excedido is esperado_excedido
    assert res.status == esperado_status
    assert any("laudo médico circunstanciado" in d for d in res.direitos_garantidos)
    assert any("inclusive quando da respectiva alta" in d for d in res.direitos_garantidos)
    assert len(_ouvsus_steps(res.passos_praticos)) == 1
    if esperado_excedido:
        assert any("PRAZO EXCEDIDO" in a for a in res.alertas)
        idx_mp = next(
            i for i, p in enumerate(res.passos_praticos) if "URGENTE — prazo legal excedido" in p
        )
        idx_porta = next(i for i, p in enumerate(res.passos_praticos) if "Porta de entrada" in p)
        assert idx_mp < idx_porta


def test_raps_precedencia_prazo_excedido_sobre_encaminhamento() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=73,
            comunicacao_mp_realizada=False,
            unidade_exigiu_encaminhamento_caps=True,
        )
    )
    assert res.status == "prazo_excedido"
    assert len(res.alertas) == 2
    assert len(_ouvsus_steps(res.passos_praticos)) == 1
    idx_mp = next(
        i for i, p in enumerate(res.passos_praticos) if "URGENTE — prazo legal excedido" in p
    )
    idx_porta = next(i for i, p in enumerate(res.passos_praticos) if "Porta de entrada" in p)
    assert idx_mp < idx_porta


def test_gestante_raps_dynamic_params_no_hardcoded_72_or_136(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "gestante_raps": base.gestante_raps.model_copy(
                update={"prazo_comunicacao_mp_horas": 48}
            ),
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.gestante_raps.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=49,
            comunicacao_mp_realizada=False,
        )
    )
    assert res.prazo_comunicacao_mp_horas == 48
    assert res.prazo_mp_excedido is True
    assert res.status == "prazo_excedido"
    blob = " | ".join(
        [
            res.resumo,
            *res.direitos_garantidos,
            *res.alertas,
            *res.passos_praticos,
            *(f"{c.dispositivo} {c.resumo}" for c in res.citacoes),
        ]
    )
    assert "48" in blob
    assert "999" in blob
    assert "72h" not in blob
    assert "72 hora" not in blob
    assert "136" not in blob
    assert len(_ouvsus_steps(res.passos_praticos, tel="999")) == 1


def test_gestante_raps_competencia_2027_provisional_e_reference_date() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(),
        reference_date=date(2027, 2, 1),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True

    with pytest.raises(ValueError, match="date exato"):
        avaliar_gestante_e_raps(
            AvaliarGestanteRapsInput(),
            reference_date=datetime(2026, 10, 1, 12, 0),
        )
    with pytest.raises(ValueError, match="1900"):
        avaliar_gestante_e_raps(
            AvaliarGestanteRapsInput(),
            reference_date=date(1899, 12, 31),
        )
    with pytest.raises(ValueError, match="9998"):
        avaliar_gestante_e_raps(
            AvaliarGestanteRapsInput(),
            reference_date=date(9999, 1, 1),
        )


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("data_nascimento", "1990-01-01"),
        ("cid10", "F32.1"),
        ("cpf", "123.456.789-01"),
        ("nome", "Maria Silva"),
        ("cns", "700123456789012"),
        ("telefone", "(11) 98765-4321"),
        ("email", "paciente@example.com"),
        ("numero_carteirinha", "000123456789"),
        ("numero_protocolo", "PROT-123"),
        ("numero_contrato", "CONT-456"),
    ],
)
def test_gestante_raps_rejeita_zero_pii(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarGestanteRapsInput.model_validate({pii_key: pii_val})


@pytest.mark.parametrize(
    "payload",
    [
        {"horas_desde_internacao_involuntaria": -1},
        {"horas_desde_internacao_involuntaria": 8761},
        {"horas_desde_internacao_involuntaria": True},
        {"horas_desde_internacao_involuntaria": False},
        {"horas_desde_internacao_involuntaria": "72"},
        {"horas_desde_internacao_involuntaria": 72.0},
        {"horas_desde_internacao_involuntaria": 72.5},
        {"horas_desde_internacao_involuntaria": None},
        {"maternidade_vinculada_informada": "false"},
        {"maternidade_vinculada_informada": 0},
        {"maternidade_vinculada_informada": 1},
        {"maternidade_vinculada_informada": None},
        {"houve_recusa_vaga_ou_acompanhante": "true"},
        {"houve_recusa_vaga_ou_acompanhante": 1},
        {"houve_recusa_vaga_ou_acompanhante": 0},
        {"houve_recusa_vaga_ou_acompanhante": None},
        {"comunicacao_mp_realizada": "false"},
        {"comunicacao_mp_realizada": 1},
        {"comunicacao_mp_realizada": None},
        {"unidade_exigiu_encaminhamento_caps": "true"},
        {"unidade_exigiu_encaminhamento_caps": 0},
        {"unidade_exigiu_encaminhamento_caps": None},
        {"campo_desconhecido": 1},
    ],
)
def test_gestante_raps_rejeita_tipos_faixas_e_extras_invalidos(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AvaliarGestanteRapsInput.model_validate(payload)
