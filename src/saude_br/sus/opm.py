"""Motor determinístico offline de busca SIGTAP Grupo 07 (OPM) e roteamento SUS."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import urllib.parse
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    LegalCitation,
)
from saude_br.core.money import format_brl_from_cents
from saude_br.core.params import format_nota_monitoramento, load_params
from saude_br.sus.models import (
    ConsultarOpmSigtapInput,
    ConsultarOpmSigtapResult,
    OpmRoteiroAcesso,
    OpmSigtapItem,
    OpmViaRoteamento,
)

OPM_SIGTAP_SCHEMA_VERSION = 1
OPM_SIGTAP_DATASET = "sigtap_opm"
OPM_MAX_CENTAVOS = 999_999_999_999
OPM_REQUIRED_ROW_LEN = 11

_ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "dataset",
        "snapshot_tag",
        "competencia",
        "subgrupos",
        "formas_organizacao",
        "modalidades_vocab",
        "rows",
    }
)
_CO_PROCEDIMENTO_RE = re.compile(r"^07[0-9]{8}$")
_CO_SUBGRUPO_RE = re.compile(r"^07[0-9]{2}$")
_CO_FORMA_RE = re.compile(r"^07[0-9]{4}$")
_COMPETENCIA_RE = re.compile(r"^[0-9]{4}-(?:0[1-9]|1[0-2])$")
_EXACT_10_DIGITS_RE = re.compile(r"^[0-9]{10}$")
_OSTOMIA_RE = re.compile(
    r"(?:^|[^A-Z0-9])(?:"
    r"ESTOMAS?(?:$|[^A-Z0-9])|"
    r"ESTOMIAS?(?:$|[^A-Z0-9])|"
    r"ESTOMIZAD|"
    r"OSTOMIAS?(?:$|[^A-Z0-9])|"
    r"OSTOMIZAD|"
    r"COLOSTOMI|ILEOSTOMI|UROSTOMI|TRAQUEOSTOMI|GASTROSTOMI|CISTOSTOMI|JEJUNOSTOMI"
    r")"
)

AVISO_NAO_CLINICO_OPM = (
    "Conteúdo estritamente informativo sobre catálogo público SUS (SIGTAP Grupo 07) e fluxo "
    "administrativo de acesso. Não há indicação clínica de modelo, medida, ajuste ou prescrição "
    "de órtese, prótese ou material especial; a definição técnica cabe exclusivamente ao "
    "profissional de saúde habilitado."
)

AVISO_VALORES_SIGTAP_OPM = (
    "Os valores exibidos (SA, SH e SP) são valores de referência de repasse federal registrados "
    "na Tabela SIGTAP/DataSUS e NÃO representam preço de varejo pago pelo cidadão. Órteses, "
    "próteses e materiais especiais elegíveis são fornecidos gratuitamente pelo SUS."
)

CHECKLIST_DOCUMENTAL_OPM: tuple[str, ...] = (
    "Prescrição ou laudo técnico emitido por profissional de saúde habilitado "
    "(com descrição do item e justificativa funcional)",
    "Documento oficial de identificação com foto "
    "(apenas para apresentação presencial na unidade SUS)",
    "Cartão Nacional de Saúde (CNS / Cartão SUS) — levar presencialmente; "
    "não informe neste aplicativo",
    "Comprovante de residência atualizado "
    "(apenas para apresentação presencial na UBS ou regulação)",
)

_URL_SIGTAP = "https://sigtap.datasus.gov.br/"
_URL_PCD_MS = (
    "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/s/saude-da-pessoa-com-deficiencia"
)
_URL_OSTOMIA_SAS400 = "https://bvsms.saude.gov.br/bvs/saudelegis/sas/2009/prt0400_16_11_2009.html"
_URL_LBI = "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2015/lei/l13146.htm"
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)

_AVISO_VIAS_MISTAS = (
    " Atenção: os resultados combinam itens de fluxos administrativos distintos "
    "(CER/Oficina Ortopédica e Serviço de Atenção às Pessoas Ostomizadas); "
    "confira a via específica de cada procedimento."
)

_OPM_CITATIONS: tuple[LegalCitation, ...] = (
    LegalCitation(
        norma="DataSUS — Tabela SIGTAP (Grupo 07: OPM)",
        dispositivo="Órteses, Próteses e Materiais Especiais (valores de referência SA/SH/SP)",
        url_oficial=_URL_SIGTAP,
        resumo=(
            "Catálogo público oficial de procedimentos, subgrupos, formas de organização e "
            "valores de repasse do SUS."
        ),
    ),
    LegalCitation(
        norma="Portaria de Consolidação GM/MS nº 3/2017, Anexo VI",
        dispositivo=(
            "Rede de Cuidados à Pessoa com Deficiência "
            "(origem: Portaria GM/MS nº 793/2012 — CER e Oficina Ortopédica)"
        ),
        url_oficial=_URL_PCD_MS,
        resumo=(
            "Organiza o fluxo assistencial e os pontos de atenção habilitados "
            "(CNES 2208-2211) para reabilitação e dispensação de OPM no SUS."
        ),
    ),
    LegalCitation(
        norma="Portaria SAS/MS nº 400, de 16/11/2009",
        dispositivo=(
            "Diretrizes Nacionais para a Atenção à Saúde das Pessoas Ostomizadas (Atenção I e II)"
        ),
        url_oficial=_URL_OSTOMIA_SAS400,
        resumo=(
            "Estabelece o atendimento especializado e o fornecimento gratuito de equipamentos "
            "coletores e adjuvantes às pessoas estomizadas no SUS."
        ),
    ),
    LegalCitation(
        norma="Lei nº 13.146/2015 (LBI — Estatuto da Pessoa com Deficiência)",
        dispositivo=(
            "Direito à tecnologia assistiva, órteses, próteses e meios auxiliares de locomoção"
        ),
        url_oficial=_URL_LBI,
        resumo=(
            "Assegura o acesso gratuito a tecnologias assistivas e atendimento multiprofissional "
            "no âmbito do SUS."
        ),
    ),
)


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _classify_via(no_procedimento: str, no_forma_organizacao: str) -> OpmViaRoteamento:
    haystack = _fold(f"{no_procedimento} {no_forma_organizacao}")
    if _OSTOMIA_RE.search(haystack):
        return "servico_ostomizados"
    return "cer_oficina_ortopedica"


def _build_roteiro(via: OpmViaRoteamento) -> OpmRoteiroAcesso:
    if via == "servico_ostomizados":
        return OpmRoteiroAcesso(
            via="servico_ostomizados",
            titulo="UBS → Regulação → Serviço de Atenção às Pessoas Ostomizadas",
            fluxo_administrativo=[
                "1. Unidade Básica de Saúde (UBS): apresentar prescrição/laudo técnico e "
                "solicitar encaminhamento ao serviço especializado de referência.",
                "2. Regulação municipal ou estadual: registrar solicitação de cadastro e "
                "acompanhar protocolo junto à Secretaria de Saúde.",
                "3. Serviço de Atenção às Pessoas Ostomizadas (Portaria SAS/MS nº 400/2009): "
                "efetivar cadastro presencial para recebimento periódico gratuito dos equipamentos "
                "coletores e adjuvantes. Atenção: o filtro CNES 'cer' cobre apenas habilitações "
                "2208-2211 (CER II-IV e Oficina Ortopédica) e não lista necessariamente serviços "
                "autônomos de ostomia; confirme a unidade de referência na UBS ou na regulação "
                "local.",
            ],
            filtro_cnes_recomendado="cer",
            observacao_gratuidade=(
                "O fornecimento mensal de bolsas coletoras e adjuvantes de proteção e segurança "
                "é gratuito pelo SUS. O filtro CNES 'cer' abrange apenas CER II-IV e Oficina "
                "Ortopédica (2208-2211), não substituindo a confirmação do serviço autônomo "
                "de ostomia na UBS/regulação local."
            ),
        )
    return OpmRoteiroAcesso(
        via="cer_oficina_ortopedica",
        titulo="UBS → Regulação → CER / Oficina Ortopédica",
        fluxo_administrativo=[
            "1. Unidade Básica de Saúde (UBS): apresentar prescrição/laudo técnico e "
            "solicitar encaminhamento pela atenção primária.",
            "2. Regulação municipal ou estadual (SISREG/sistema local): acompanhar agendamento "
            "de avaliação multiprofissional e guardar o comprovante de protocolo.",
            "3. CER (Centro Especializado em Reabilitação) ou Oficina Ortopédica: realizar "
            "avaliação administrativa/funcional da equipe habilitada para dispensação, "
            "confecção ou adaptação pelo SUS.",
        ],
        filtro_cnes_recomendado="cer",
        observacao_gratuidade=(
            "A entrega e manutenção previstas na Rede de Cuidados à Pessoa com Deficiência "
            "são gratuitas pelo SUS."
        ),
    )


def _build_passos(via: OpmViaRoteamento) -> list[ActionStep]:
    destino = (
        "Serviço de Atenção às Pessoas Ostomizadas (Portaria SAS/MS nº 400/2009)"
        if via == "servico_ostomizados"
        else "CER (Centro Especializado em Reabilitação) ou Oficina Ortopédica"
    )
    acao_passo_2 = (
        "Acompanhar protocolo na regulação municipal/estadual e confirmar a unidade de "
        "referência de atenção às pessoas estomizadas. O filtro 'cer' no localizador CNES "
        "exibe apenas CER II-IV e Oficina Ortopédica (2208-2211) e não abrange todos os "
        "serviços autônomos de ostomia."
        if via == "servico_ostomizados"
        else (
            "Acompanhar protocolo na regulação municipal/estadual e confirmar unidades "
            "habilitadas usando o filtro 'cer' no localizador CNES."
        )
    )
    url_passo_2 = _URL_OSTOMIA_SAS400 if via == "servico_ostomizados" else _URL_SIGTAP
    return [
        ActionStep(
            ordem=1,
            canal="Unidade Básica de Saúde (UBS) de referência",
            acao="Solicitar encaminhamento administrativo apresentando laudo/prescrição técnica.",
            documentos_sugeridos=list(CHECKLIST_DOCUMENTAL_OPM),
            url_oficial=_URL_PCD_MS,
        ),
        ActionStep(
            ordem=2,
            canal=f"Regulação SUS e {destino}",
            acao=acao_passo_2,
            documentos_sugeridos=["Comprovante de protocolo da regulação"],
            url_oficial=url_passo_2,
        ),
        ActionStep(
            ordem=3,
            canal="Ouvidoria-Geral do SUS — Disque 136",
            acao=(
                "Em caso de demora injustificada, recusa sem justificativa escrita ou falta "
                "de insumo, registrar manifestação formal com o protocolo de atendimento."
            ),
            documentos_sugeridos=["Protocolo de solicitação", "Negativa escrita, se houver"],
            url_oficial=_URL_OUVSUS,
        ),
    ]


def _require_strict_int(value: Any, label: str, min_val: int, max_val: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Payload SIGTAP OPM inválido: '{label}' deve ser inteiro estrito.")
    if value < min_val or value > max_val:
        raise ValueError(
            f"Payload SIGTAP OPM inválido: '{label}' fora da faixa [{min_val}, {max_val}]."
        )
    return value


def _validate_str_table(raw: Any, label: str) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError(f"Payload SIGTAP OPM inválido: '{label}' deve ser lista de strings.")
    out: list[str] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, str):
            raise ValueError(f"Payload SIGTAP OPM inválido: '{label}[{idx}]' deve ser string.")
        out.append(item)
    return out


def validate_opm_sigtap_payload(payload: Any) -> tuple[list[OpmSigtapItem], str | None]:
    """Valida estritamente o payload decodificado de ``opm-sigtap.json.gz``."""
    if not isinstance(payload, Mapping) or isinstance(payload, list):
        raise ValueError("Payload SIGTAP OPM inválido: objeto JSON esperado.")
    unknown = set(payload.keys()) - _ALLOWED_PAYLOAD_KEYS
    if unknown:
        keys_str = ", ".join(sorted(str(k) for k in unknown))
        raise ValueError(f"Payload SIGTAP OPM inválido: chave(s) desconhecida(s): {keys_str}.")

    if "schema_version" in payload:
        _require_strict_int(
            payload["schema_version"],
            "schema_version",
            OPM_SIGTAP_SCHEMA_VERSION,
            OPM_SIGTAP_SCHEMA_VERSION,
        )
    if "dataset" in payload and payload["dataset"] != OPM_SIGTAP_DATASET:
        raise ValueError(f"Payload SIGTAP OPM inválido: 'dataset' deve ser '{OPM_SIGTAP_DATASET}'.")
    if "snapshot_tag" in payload and not isinstance(payload["snapshot_tag"], str):
        raise ValueError("Payload SIGTAP OPM inválido: 'snapshot_tag' deve ser string.")

    competencia: str | None = None
    if "competencia" in payload and payload["competencia"] is not None:
        raw_comp = payload["competencia"]
        if not isinstance(raw_comp, str) or not _COMPETENCIA_RE.fullmatch(raw_comp):
            raise ValueError(f"Payload SIGTAP OPM inválido: 'competencia' inválida ({raw_comp!r}).")
        competencia = raw_comp

    for req_key in ("subgrupos", "formas_organizacao", "modalidades_vocab", "rows"):
        if req_key not in payload:
            raise ValueError(f"Payload SIGTAP OPM inválido: campo obrigatório '{req_key}' ausente.")

    subgrupos = _validate_str_table(payload["subgrupos"], "subgrupos")
    formas = _validate_str_table(payload["formas_organizacao"], "formas_organizacao")
    modalidades_vocab = _validate_str_table(payload["modalidades_vocab"], "modalidades_vocab")

    raw_rows = payload["rows"]
    if not isinstance(raw_rows, list):
        raise ValueError("Payload SIGTAP OPM inválido: 'rows' deve ser lista.")

    items: list[OpmSigtapItem] = []
    seen_codes: set[str] = set()
    for i, row in enumerate(raw_rows):
        if not isinstance(row, list) or len(row) != OPM_REQUIRED_ROW_LEN:
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}]' deve conter "
                f"{OPM_REQUIRED_ROW_LEN} elementos."
            )
        co_proc = row[0]
        if not isinstance(co_proc, str) or not _CO_PROCEDIMENTO_RE.fullmatch(co_proc):
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][0]' código inválido ({co_proc!r})."
            )
        if co_proc in seen_codes:
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'co_procedimento' duplicado ('{co_proc}')."
            )
        seen_codes.add(co_proc)

        no_proc = row[1]
        if not isinstance(no_proc, str) or not no_proc.strip():
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][1]' no_procedimento inválido."
            )

        subgrupo = row[2]
        if (
            not isinstance(subgrupo, str)
            or not _CO_SUBGRUPO_RE.fullmatch(subgrupo)
            or subgrupo != co_proc[:4]
        ):
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][2]' subgrupo inválido ({subgrupo!r})."
            )
        sub_idx = _require_strict_int(row[3], f"rows[{i}][3]", 0, len(subgrupos) - 1)

        co_forma = row[4]
        if (
            not isinstance(co_forma, str)
            or not _CO_FORMA_RE.fullmatch(co_forma)
            or co_forma != co_proc[:6]
        ):
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][4]' "
                f"co_forma_organizacao inválido ({co_forma!r})."
            )
        forma_idx = _require_strict_int(row[5], f"rows[{i}][5]", 0, len(formas) - 1)

        raw_mod_idxs = row[6]
        if not isinstance(raw_mod_idxs, list):
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][6]' modalidades deve ser lista."
            )
        modalidades: list[str] = []
        seen_mod_idxs: set[int] = set()
        for j, m_idx_raw in enumerate(raw_mod_idxs):
            m_idx = _require_strict_int(
                m_idx_raw, f"rows[{i}][6][{j}]", 0, len(modalidades_vocab) - 1
            )
            if m_idx in seen_mod_idxs:
                raise ValueError(
                    f"Payload SIGTAP OPM inválido: índice de modalidade duplicado "
                    f"({m_idx}) em 'rows[{i}][6][{j}]'."
                )
            seen_mod_idxs.add(m_idx)
            modalidades.append(modalidades_vocab[m_idx])

        vl_sa = _require_strict_int(row[7], f"rows[{i}][7]", 0, OPM_MAX_CENTAVOS)
        vl_sh = _require_strict_int(row[8], f"rows[{i}][8]", 0, OPM_MAX_CENTAVOS)
        vl_sp = _require_strict_int(row[9], f"rows[{i}][9]", 0, OPM_MAX_CENTAVOS)

        row_comp = row[10]
        if not isinstance(row_comp, str) or not _COMPETENCIA_RE.fullmatch(row_comp):
            raise ValueError(
                f"Payload SIGTAP OPM inválido: 'rows[{i}][10]' competencia inválida ({row_comp!r})."
            )
        if competencia is None or row_comp > competencia:
            competencia = row_comp

        no_subgrupo = subgrupos[sub_idx]
        no_forma = formas[forma_idx]
        via = _classify_via(no_proc, no_forma)
        items.append(
            OpmSigtapItem(
                co_procedimento=co_proc,
                no_procedimento=no_proc,
                subgrupo=subgrupo,
                no_subgrupo=no_subgrupo,
                co_forma_organizacao=co_forma,
                no_forma_organizacao=no_forma,
                modalidades=modalidades,
                valor_sa_centavos=vl_sa,
                valor_sh_centavos=vl_sh,
                valor_sp_centavos=vl_sp,
                valor_sa_brl=format_brl_from_cents(vl_sa),
                valor_sh_brl=format_brl_from_cents(vl_sh),
                valor_sp_brl=format_brl_from_cents(vl_sp),
                competencia=row_comp,
                via_roteamento=via,
                filtro_cnes_recomendado="cer",
            )
        )

    return items, competencia


def _query_opm_payload(
    payload: Mapping[str, Any], inp: ConsultarOpmSigtapInput
) -> tuple[int, list[OpmSigtapItem], str | None, bool]:
    all_items, competencia = validate_opm_sigtap_payload(payload)
    needle = _fold(inp.consulta)
    is_exact_10 = bool(_EXACT_10_DIGITS_RE.fullmatch(inp.consulta))

    ranked: list[tuple[int, str, OpmSigtapItem]] = []
    for item in all_items:
        if inp.subgrupo != "todos" and item.subgrupo != inp.subgrupo:
            continue
        exact_hit = item.co_procedimento == inp.consulta
        if is_exact_10 or not needle:
            if not exact_hit:
                continue
        else:
            hit = (
                exact_hit
                or needle in item.co_procedimento
                or needle in _fold(item.no_procedimento)
                or needle in _fold(item.no_forma_organizacao)
                or needle in _fold(item.no_subgrupo)
            )
            if not hit:
                continue
        ranked.append((0 if exact_hit else 1, item.co_procedimento, item))

    ranked.sort(key=lambda entry: (entry[0], entry[1]))
    vias_encontradas = {entry[2].via_roteamento for entry in ranked}
    total = len(ranked)
    return (
        total,
        [entry[2] for entry in ranked[: inp.limite]],
        competencia,
        len(vias_encontradas) > 1,
    )


def _query_opm_sqlite(
    sqlite_path: Path, inp: ConsultarOpmSigtapInput
) -> tuple[int, list[OpmSigtapItem], str | None, bool] | None:
    if not sqlite_path.exists():
        return None
    ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sigtap_opm'"
        ).fetchone()
        if not exists:
            return None

        competencia: str | None = None
        meta_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        if meta_exists:
            meta_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'competencia_sigtap_opm'"
            ).fetchone()
            if meta_row and _COMPETENCIA_RE.fullmatch(str(meta_row[0])):
                competencia = str(meta_row[0])

        needle = _fold(inp.consulta)
        is_exact_10 = bool(_EXACT_10_DIGITS_RE.fullmatch(inp.consulta))

        where: list[str] = []
        params: list[Any] = []
        if inp.subgrupo != "todos":
            where.append("subgrupo = ?")
            params.append(inp.subgrupo)

        if is_exact_10 or not needle:
            where.append("co_procedimento = ?")
            params.append(inp.consulta)
        else:
            like_pat = f"%{_escape_like(needle)}%"
            where.append(
                "(co_procedimento = ? "
                "OR co_procedimento LIKE ? ESCAPE '\\' "
                "OR no_procedimento_norm LIKE ? ESCAPE '\\' "
                "OR no_forma_organizacao_norm LIKE ? ESCAPE '\\' "
                "OR no_subgrupo_norm LIKE ? ESCAPE '\\')"
            )
            params.extend([inp.consulta, like_pat, like_pat, like_pat, like_pat])

        clause = " AND ".join(where)
        all_vias_rows = conn.execute(
            f"SELECT no_procedimento, no_forma_organizacao FROM sigtap_opm WHERE {clause}",
            params,
        ).fetchall()
        total = len(all_vias_rows)
        vias_encontradas = {_classify_via(str(r[0]), str(r[1])) for r in all_vias_rows}
        has_mixed_vias = len(vias_encontradas) > 1
        # Ordenação determinística antes do LIMIT (sem corte prematuro).
        rows = conn.execute(
            "SELECT co_procedimento, no_procedimento, subgrupo, no_subgrupo, "
            "co_forma_organizacao, no_forma_organizacao, modalidades, "
            "valor_sa_centavos, valor_sh_centavos, valor_sp_centavos, competencia "
            f"FROM sigtap_opm WHERE {clause} "
            "ORDER BY CASE WHEN co_procedimento = ? THEN 0 ELSE 1 END ASC, "
            "co_procedimento ASC LIMIT ?",
            [*params, inp.consulta, inp.limite],
        ).fetchall()

        if competencia is None:
            max_comp_row = conn.execute("SELECT MAX(competencia) FROM sigtap_opm").fetchone()
            if max_comp_row and max_comp_row[0]:
                cand = str(max_comp_row[0])
                if _COMPETENCIA_RE.fullmatch(cand):
                    competencia = cand
    finally:
        conn.close()

    items: list[OpmSigtapItem] = []
    for r in rows:
        co_proc = str(r[0])
        no_proc = str(r[1])
        subgrupo = str(r[2])
        no_subgrupo = str(r[3])
        co_forma = str(r[4])
        no_forma = str(r[5])
        mods_raw = str(r[6])
        modalidades = [m for m in mods_raw.split("|") if m] if mods_raw else []
        vl_sa = int(r[7])
        vl_sh = int(r[8])
        vl_sp = int(r[9])
        row_comp = str(r[10])
        via = _classify_via(no_proc, no_forma)
        items.append(
            OpmSigtapItem(
                co_procedimento=co_proc,
                no_procedimento=no_proc,
                subgrupo=subgrupo,
                no_subgrupo=no_subgrupo,
                co_forma_organizacao=co_forma,
                no_forma_organizacao=no_forma,
                modalidades=modalidades,
                valor_sa_centavos=vl_sa,
                valor_sh_centavos=vl_sh,
                valor_sp_centavos=vl_sp,
                valor_sa_brl=format_brl_from_cents(vl_sa),
                valor_sh_brl=format_brl_from_cents(vl_sh),
                valor_sp_brl=format_brl_from_cents(vl_sp),
                competencia=row_comp,
                via_roteamento=via,
                filtro_cnes_recomendado="cer",
            )
        )
    return total, items, competencia, has_mixed_vias


def consultar_opm_sigtap(
    input_data: ConsultarOpmSigtapInput,
    *,
    sqlite_path: Path | None = None,
    payload: Mapping[str, Any] | None = None,
    competencia_normativa: str | None = None,
    reference_date: date | None = None,
) -> ConsultarOpmSigtapResult:
    """Consulta procedimentos do Grupo 07 SIGTAP (OPM) e orienta o roteamento no SUS."""
    norm_params = load_params(competencia_normativa, reference_date=reference_date)
    nota_monitoramento = format_nota_monitoramento(norm_params.monitoramento_normativo.pl_1936_2024)
    if payload is not None:
        total, items, competencia, has_mixed_vias = _query_opm_payload(payload, input_data)
        fonte_dados: str = "payload_local"
    elif sqlite_path is not None:
        sq_res = _query_opm_sqlite(sqlite_path, input_data)
        if sq_res is None:
            total, items, competencia, has_mixed_vias = 0, [], None, False
            fonte_dados = "catalogo_nao_baixado"
        else:
            total, items, competencia, has_mixed_vias = sq_res
            fonte_dados = "sqlite_local"
    else:
        total, items, competencia, has_mixed_vias = 0, [], None, False
        fonte_dados = "catalogo_nao_baixado"

    if items:
        via_principal: OpmViaRoteamento = items[0].via_roteamento
    elif _OSTOMIA_RE.search(_fold(input_data.consulta)):
        via_principal = "servico_ostomizados"
    else:
        via_principal = "cer_oficina_ortopedica"

    roteiro = _build_roteiro(via_principal)
    passos = _build_passos(via_principal)

    if fonte_dados == "catalogo_nao_baixado":
        resumo = (
            "Catálogo offline SIGTAP Grupo 07 (OPM) ainda não baixado neste ambiente. "
            f"Roteamento administrativo geral: {roteiro.titulo}."
        )
    elif total > 0:
        comp_label = competencia or "não informada"
        resumo = (
            f"{total} procedimento(s) OPM encontrado(s) no Grupo 07 da Tabela SIGTAP "
            f"(exibindo {len(items)}, competência: {comp_label}). "
            f"Roteamento administrativo: {roteiro.titulo}."
        )
        if has_mixed_vias:
            resumo += _AVISO_VIAS_MISTAS
    else:
        resumo = (
            "Nenhum procedimento OPM localizado no catálogo local para a busca informada. "
            f"Roteamento administrativo geral: {roteiro.titulo}."
        )

    return ConsultarOpmSigtapResult(
        consulta=input_data.consulta,
        subgrupo_filtrado=input_data.subgrupo,
        limite=input_data.limite,
        fonte_dados=fonte_dados,  # type: ignore[arg-type]
        competencia=competencia,
        total_encontrados=total,
        procedimentos=items,
        roteiro_acesso=roteiro,
        filtro_cnes_recomendado="cer",
        checklist_documental=list(CHECKLIST_DOCUMENTAL_OPM),
        aviso_nao_clinico=AVISO_NAO_CLINICO_OPM,
        aviso_valores_sigtap=AVISO_VALORES_SIGTAP_OPM,
        resumo=resumo,
        nota_monitoramento_normativo=nota_monitoramento,
        passos_praticos=passos,
        citacoes=list(_OPM_CITATIONS),
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


__all__ = [
    "AVISO_NAO_CLINICO_OPM",
    "AVISO_VALORES_SIGTAP_OPM",
    "CHECKLIST_DOCUMENTAL_OPM",
    "OPM_MAX_CENTAVOS",
    "OPM_REQUIRED_ROW_LEN",
    "OPM_SIGTAP_DATASET",
    "OPM_SIGTAP_SCHEMA_VERSION",
    "consultar_opm_sigtap",
    "validate_opm_sigtap_payload",
]
