"""Motor determinístico offline do índice oficial de PCDTs e recomendações CONITEC."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
import urllib.parse
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    LegalCitation,
)
from saude_br.sus.models import (
    ConitecPcdtItem,
    ConsultarConitecPcdtsInput,
    ConsultarConitecPcdtsResult,
)

CONITEC_PCDTS_SCHEMA_VERSION = 1
CONITEC_PCDTS_DATASET = "conitec_pcdts"
CONITEC_REQUIRED_ROW_LEN = 8

_ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "dataset",
        "snapshot_tag",
        "data_atualizacao",
        "tipos_documento",
        "statuses_recomendacao",
        "rows",
    }
)
_VALID_TIPOS: frozenset[str] = frozenset(
    {"pcdt", "ddt", "protocolo_uso", "diretriz", "recomendacao_tecnologia"}
)
_VALID_STATUSES: frozenset[str] = frozenset(
    {"incorporado", "nao_incorporado", "em_analise", "excluido", "vigente"}
)

_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$")
_ISO_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_MIN_YEAR = 1900
_MAX_YEAR = 2100

AVISO_NAO_CLINICO_CONITEC = (
    "Índice estritamente regulatório e informativo de portarias, PCDTs, DDTs e status de "
    "recomendação da CONITEC. Não realiza diagnóstico, indicação terapêutica, prescrição "
    "ou recomendação clínica; decisões de tratamento competem exclusivamente ao profissional "
    "de saúde habilitado."
)

_URL_CONITEC = "https://www.gov.br/conitec/"
_URL_LEI_8080 = "https://www.planalto.gov.br/ccivil_03/leis/l8080.htm"
_URL_STF_T1234 = (
    "https://portal.stf.jus.br/jurisprudenciaRepercussao/"
    "verAndamentoProcesso.asp?classeProcesso=RE&incidente=6335939&numeroProcesso=1366243&numeroTema=1234"
)
_URL_STF_ADI7265 = (
    "https://noticias.stf.jus.br/postsnoticias/"
    "stf-fixa-criterios-para-que-planos-de-saude-cubram-tratamentos-fora-da-lista-da-ans/"
)
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)

_CONITEC_CITATIONS: tuple[LegalCitation, ...] = (
    LegalCitation(
        norma="Portal da CONITEC — Ministério da Saúde",
        dispositivo="Protocolos Clínicos e Diretrizes Terapêuticas e Relatórios de Recomendação",
        url_oficial=_URL_CONITEC,
        resumo=(
            "Repositório oficial de portarias vigentes, PCDTs, DDTs, protocolos de uso e "
            "decisões de incorporação, alteração ou exclusão de tecnologias no SUS."
        ),
    ),
    LegalCitation(
        norma="Lei nº 8.080/1990, arts. 19-M a 19-U",
        dispositivo="Incorporação de tecnologias em saúde no SUS (prazo legal de 180 + 90 dias)",
        url_oficial=_URL_LEI_8080,
        resumo=(
            "Estabelece o processo administrativo de incorporação, exclusão ou alteração de "
            "tecnologias pela CONITEC no prazo de 180 dias, prorrogável por mais 90 dias."
        ),
    ),
    LegalCitation(
        norma="STF Súmulas Vinculantes nº 60 e nº 61",
        dispositivo="Temas 1.234 (RE 1.366.243) e 6 (RE 566.471) — medicamentos no SUS",
        url_oficial=_URL_STF_T1234,
        resumo=(
            "Define competência jurisdicional (União >= 210 SM anuais — Tema 1.234/SV 60) e os "
            "requisitos cumulativos para pedido excepcional de medicamentos registrados na ANVISA "
            "e não incorporados ao SUS (Tema 6/SV 61)."
        ),
    ),
    LegalCitation(
        norma="Lei nº 14.454/2022 e STF ADI 7.265",
        dispositivo="Rol ANS e relevância de negativa expressa / PAR pendente",
        url_oficial=_URL_STF_ADI7265,
        resumo=(
            "Na saúde suplementar, exige negativa expressa e ausência de análise pendente na ANS "
            "entre os critérios para cobertura excepcional extra-rol."
        ),
    ),
)

_PASSOS_CONITEC: tuple[ActionStep, ...] = (
    ActionStep(
        ordem=1,
        canal="Portal oficial da CONITEC — Ministério da Saúde",
        acao=(
            "Conferir a íntegra da portaria vigente, anexos atualizados e eventuais consultas "
            "públicas em andamento antes de protocolar solicitação."
        ),
        documentos_sugeridos=[
            "Número da portaria ou título do protocolo consultado",
            "Relatório técnico/prescrição emitida pelo profissional assistente (apenas presencial)",
        ],
        url_oficial=_URL_CONITEC,
    ),
    ActionStep(
        ordem=2,
        canal="Secretaria Estadual/Municipal de Saúde ou OuvSUS — Disque 136",
        acao=(
            "Em caso de negativa ou ausência de protocolo/tecnologia incorporada, exigir negativa "
            "administrativa escrita e registrar manifestação formal no Disque 136."
        ),
        documentos_sugeridos=["Comprovante de protocolo", "Negativa escrita, se houver"],
        url_oficial=_URL_OUVSUS,
    ),
)


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_valid_iso_date(raw: str) -> bool:
    if _CTRL_CHAR_RE.search(raw):
        return False
    m = _ISO_DATE_RE.fullmatch(raw)
    if not m:
        return False
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if year < _MIN_YEAR or year > _MAX_YEAR:
        return False
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _is_valid_official_url(raw: str) -> bool:
    if not raw or _CTRL_CHAR_RE.search(raw) or any(ch.isspace() for ch in raw) or "\\" in raw:
        return False
    if not raw.lower().startswith("https://"):
        return False
    raw_authority = re.split(r"[/?#]", raw[len("https://") :], maxsplit=1)[0]
    if not raw_authority or "@" in raw_authority:
        return False
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password or "@" in parsed.netloc:
        return False
    if ":" in raw_authority:
        raw_host_part, raw_port_part = raw_authority.split(":", 1)
        if ":" in raw_port_part or raw_port_part != "443":
            return False
    else:
        raw_host_part = raw_authority
    host = parsed.hostname
    if not host:
        return False
    host_l = host.lower()
    if host_l.startswith(".") or host_l.endswith("."):
        return False
    if raw_host_part.lower() != host_l:
        return False
    labels = host_l.split(".")
    if any(not _DNS_LABEL_RE.fullmatch(lbl) for lbl in labels):
        return False
    return host_l == "gov.br" or host_l.endswith(".gov.br")


def _require_strict_int(value: Any, label: str, min_val: int, max_val: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Payload CONITEC inválido: '{label}' deve ser inteiro estrito.")
    if value < min_val or value > max_val:
        raise ValueError(
            f"Payload CONITEC inválido: '{label}' fora da faixa [{min_val}, {max_val}]."
        )
    return value


def _validate_enum_table(raw: Any, label: str, allowed: frozenset[str]) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError(f"Payload CONITEC inválido: '{label}' deve ser lista de strings.")
    out: list[str] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, str) or item not in allowed:
            raise ValueError(f"Payload CONITEC inválido: '{label}[{idx}]' inválido ({item!r}).")
        out.append(item)
    return out


def validate_conitec_pcdts_payload(payload: Any) -> tuple[list[ConitecPcdtItem], str | None]:
    """Valida estritamente o payload decodificado de ``conitec-pcdts.json.gz``."""
    if not isinstance(payload, Mapping) or isinstance(payload, list):
        raise ValueError("Payload CONITEC inválido: objeto JSON esperado.")
    unknown = set(payload.keys()) - _ALLOWED_PAYLOAD_KEYS
    if unknown:
        keys_str = ", ".join(sorted(str(k) for k in unknown))
        raise ValueError(f"Payload CONITEC inválido: chave(s) desconhecida(s): {keys_str}.")

    if "schema_version" in payload:
        _require_strict_int(
            payload["schema_version"],
            "schema_version",
            CONITEC_PCDTS_SCHEMA_VERSION,
            CONITEC_PCDTS_SCHEMA_VERSION,
        )
    if "dataset" in payload and payload["dataset"] != CONITEC_PCDTS_DATASET:
        raise ValueError(f"Payload CONITEC inválido: 'dataset' deve ser '{CONITEC_PCDTS_DATASET}'.")
    if "snapshot_tag" in payload and not isinstance(payload["snapshot_tag"], str):
        raise ValueError("Payload CONITEC inválido: 'snapshot_tag' deve ser string.")

    data_atualizacao: str | None = None
    if "data_atualizacao" in payload and payload["data_atualizacao"] is not None:
        raw_da = payload["data_atualizacao"]
        if not isinstance(raw_da, str) or not _is_valid_iso_date(raw_da):
            raise ValueError(f"Payload CONITEC inválido: 'data_atualizacao' inválida ({raw_da!r}).")
        data_atualizacao = raw_da

    for req_key in ("tipos_documento", "statuses_recomendacao", "rows"):
        if req_key not in payload:
            raise ValueError(f"Payload CONITEC inválido: campo obrigatório '{req_key}' ausente.")

    tipos_table = _validate_enum_table(payload["tipos_documento"], "tipos_documento", _VALID_TIPOS)
    statuses_table = _validate_enum_table(
        payload["statuses_recomendacao"], "statuses_recomendacao", _VALID_STATUSES
    )

    raw_rows = payload["rows"]
    if not isinstance(raw_rows, list):
        raise ValueError("Payload CONITEC inválido: 'rows' deve ser lista.")

    items: list[ConitecPcdtItem] = []
    seen_ids: set[str] = set()
    for i, row in enumerate(raw_rows):
        if not isinstance(row, list) or len(row) != CONITEC_REQUIRED_ROW_LEN:
            raise ValueError(
                f"Payload CONITEC inválido: 'rows[{i}]' deve conter "
                f"{CONITEC_REQUIRED_ROW_LEN} elementos."
            )
        id_reg = row[0]
        if (
            not isinstance(id_reg, str)
            or _CTRL_CHAR_RE.search(id_reg)
            or ".." in id_reg
            or not _SAFE_ID_RE.fullmatch(id_reg)
        ):
            raise ValueError(
                f"Payload CONITEC inválido: 'rows[{i}][0]' id_registro inválido ({id_reg!r})."
            )
        if id_reg in seen_ids:
            raise ValueError(f"Payload CONITEC inválido: 'id_registro' duplicado ('{id_reg}').")
        seen_ids.add(id_reg)

        titulo = row[1]
        if not isinstance(titulo, str) or _CTRL_CHAR_RE.search(titulo) or not titulo.strip():
            raise ValueError(f"Payload CONITEC inválido: 'rows[{i}][1]' titulo inválido.")

        tipo_idx = _require_strict_int(row[2], f"rows[{i}][2]", 0, len(tipos_table) - 1)
        tipo_val = tipos_table[tipo_idx]

        portaria = row[3]
        if not isinstance(portaria, str) or _CTRL_CHAR_RE.search(portaria):
            raise ValueError(f"Payload CONITEC inválido: 'rows[{i}][3]' portaria_vigente inválida.")

        data_pub = row[4]
        if data_pub is not None and (
            not isinstance(data_pub, str) or not _is_valid_iso_date(data_pub)
        ):
            raise ValueError(
                f"Payload CONITEC inválido: 'rows[{i}][4]' data_publicacao inválida ({data_pub!r})."
            )

        status_idx = _require_strict_int(row[5], f"rows[{i}][5]", 0, len(statuses_table) - 1)
        status_val = statuses_table[status_idx]

        tecnologia = row[6]
        if (
            not isinstance(tecnologia, str)
            or _CTRL_CHAR_RE.search(tecnologia)
            or not tecnologia.strip()
        ):
            raise ValueError(
                f"Payload CONITEC inválido: 'rows[{i}][6]' tecnologia_ou_condicao inválida."
            )

        url_oficial = row[7]
        if not isinstance(url_oficial, str) or not _is_valid_official_url(url_oficial):
            raise ValueError(
                f"Payload CONITEC inválido: 'rows[{i}][7]' url_oficial inválida ({url_oficial!r})."
            )

        items.append(
            ConitecPcdtItem(
                id_registro=id_reg,
                titulo=titulo.strip(),
                tipo_documento=tipo_val,  # type: ignore[arg-type]
                portaria_vigente=portaria.strip(),
                data_publicacao=data_pub,
                status_recomendacao=status_val,  # type: ignore[arg-type]
                tecnologia_ou_condicao=tecnologia.strip(),
                url_oficial=url_oficial,
            )
        )

    return items, data_atualizacao


def _sort_key_conitec(item: ConitecPcdtItem, exact_hit: bool) -> tuple[int, int, int, str]:
    if item.data_publicacao is not None:
        date_null_rank = 0
        date_desc = -int(item.data_publicacao.replace("-", ""))
    else:
        date_null_rank = 1
        date_desc = 0
    return (0 if exact_hit else 1, date_null_rank, date_desc, item.id_registro)


def _query_conitec_payload(
    payload: Mapping[str, Any], inp: ConsultarConitecPcdtsInput
) -> tuple[int, list[ConitecPcdtItem], str | None]:
    all_items, data_atualizacao = validate_conitec_pcdts_payload(payload)
    needle = _fold(inp.consulta)
    if not needle:
        return 0, [], data_atualizacao

    ranked: list[tuple[tuple[int, int, int, str], ConitecPcdtItem]] = []
    for item in all_items:
        if inp.status != "todos" and item.status_recomendacao != inp.status:
            continue
        if inp.tipo_documento != "todos" and item.tipo_documento != inp.tipo_documento:
            continue
        titulo_norm = _fold(item.titulo)
        tec_norm = _fold(item.tecnologia_ou_condicao)
        port_norm = _fold(item.portaria_vigente)
        exact_hit = titulo_norm == needle or tec_norm == needle
        if not (exact_hit or needle in titulo_norm or needle in tec_norm or needle in port_norm):
            continue
        ranked.append((_sort_key_conitec(item, exact_hit), item))

    ranked.sort(key=lambda entry: entry[0])
    return len(ranked), [entry[1] for entry in ranked[: inp.limite]], data_atualizacao


def _query_conitec_sqlite(
    sqlite_path: Path, inp: ConsultarConitecPcdtsInput
) -> tuple[int, list[ConitecPcdtItem], str | None] | None:
    if not sqlite_path.exists():
        return None
    ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='conitec_pcdts'"
        ).fetchone()
        if not exists:
            return None

        data_atualizacao: str | None = None
        meta_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        if meta_exists:
            meta_row = conn.execute(
                "SELECT value FROM meta WHERE key = 'data_atualizacao_conitec_pcdts'"
            ).fetchone()
            if meta_row and _is_valid_iso_date(str(meta_row[0])):
                data_atualizacao = str(meta_row[0])

        needle = _fold(inp.consulta)
        if not needle:
            if data_atualizacao is None:
                max_row = conn.execute("SELECT MAX(data_publicacao) FROM conitec_pcdts").fetchone()
                if max_row and max_row[0] and _is_valid_iso_date(str(max_row[0])):
                    data_atualizacao = str(max_row[0])
            return 0, [], data_atualizacao

        where: list[str] = []
        params: list[Any] = []
        if inp.status != "todos":
            where.append("status_recomendacao = ?")
            params.append(inp.status)
        if inp.tipo_documento != "todos":
            where.append("tipo_documento = ?")
            params.append(inp.tipo_documento)

        like_pat = f"%{_escape_like(needle)}%"
        where.append(
            "(titulo_norm LIKE ? ESCAPE '\\' "
            "OR tecnologia_norm LIKE ? ESCAPE '\\' "
            "OR portaria_norm LIKE ? ESCAPE '\\')"
        )
        params.extend([like_pat, like_pat, like_pat])
        clause = " AND ".join(where)

        total = int(
            conn.execute(f"SELECT COUNT(*) FROM conitec_pcdts WHERE {clause}", params).fetchone()[0]
        )
        # Ordenação determinística antes do LIMIT (sem corte prematuro).
        rows = conn.execute(
            "SELECT id_registro, titulo, tipo_documento, portaria_vigente, "
            "data_publicacao, status_recomendacao, tecnologia_ou_condicao, url_oficial "
            f"FROM conitec_pcdts WHERE {clause} "
            "ORDER BY CASE WHEN titulo_norm = ? OR tecnologia_norm = ? THEN 0 ELSE 1 END ASC, "
            "CASE WHEN data_publicacao IS NULL OR data_publicacao = '' THEN 1 ELSE 0 END ASC, "
            "data_publicacao DESC, id_registro ASC LIMIT ?",
            [*params, needle, needle, inp.limite],
        ).fetchall()

        if data_atualizacao is None:
            max_row = conn.execute("SELECT MAX(data_publicacao) FROM conitec_pcdts").fetchone()
            if max_row and max_row[0] and _is_valid_iso_date(str(max_row[0])):
                data_atualizacao = str(max_row[0])
    finally:
        conn.close()

    items: list[ConitecPcdtItem] = []
    for r in rows:
        tipo_val = str(r[2])
        status_val = str(r[5])
        if tipo_val not in _VALID_TIPOS or status_val not in _VALID_STATUSES:
            raise ValueError("Registro SQLite CONITEC inválido: enum fora do domínio permitido.")
        data_pub = str(r[4]) if r[4] is not None and str(r[4]) != "" else None
        if data_pub is not None and not _is_valid_iso_date(data_pub):
            raise ValueError(f"Registro SQLite CONITEC inválido: data_publicacao ({data_pub!r}).")
        url_val = str(r[7])
        if not _is_valid_official_url(url_val):
            raise ValueError(f"Registro SQLite CONITEC inválido: url_oficial ({url_val!r}).")
        items.append(
            ConitecPcdtItem(
                id_registro=str(r[0]),
                titulo=str(r[1]),
                tipo_documento=tipo_val,  # type: ignore[arg-type]
                portaria_vigente=str(r[3]),
                data_publicacao=data_pub,
                status_recomendacao=status_val,  # type: ignore[arg-type]
                tecnologia_ou_condicao=str(r[6]),
                url_oficial=url_val,
            )
        )
    return total, items, data_atualizacao


def consultar_conitec_pcdts(
    input_data: ConsultarConitecPcdtsInput,
    *,
    sqlite_path: Path | None = None,
    payload: Mapping[str, Any] | None = None,
) -> ConsultarConitecPcdtsResult:
    """Consulta o índice oficial de PCDTs e recomendações CONITEC (metadados regulatórios)."""
    fonte_dados: str
    if payload is not None:
        total, items, data_atualizacao = _query_conitec_payload(payload, input_data)
        fonte_dados = "payload_local"
    elif sqlite_path is not None:
        sq_res = _query_conitec_sqlite(sqlite_path, input_data)
        if sq_res is None:
            total, items, data_atualizacao = 0, [], None
            fonte_dados = "catalogo_nao_baixado"
        else:
            total, items, data_atualizacao = sq_res
            fonte_dados = "sqlite_local"
    else:
        total, items, data_atualizacao = 0, [], None
        fonte_dados = "catalogo_nao_baixado"

    if fonte_dados == "catalogo_nao_baixado":
        resumo = (
            "Índice offline de PCDTs e recomendações CONITEC ainda não baixado neste ambiente. "
            "Consulte diretamente o portal oficial da CONITEC."
        )
    elif total > 0:
        dt_label = data_atualizacao or "não informada"
        resumo = (
            f"{total} registro(s) oficial(is) CONITEC/PCDT encontrado(s) "
            f"(exibindo {len(items)}, atualização: {dt_label})."
        )
    else:
        resumo = (
            "Nenhum registro oficial CONITEC/PCDT localizado no índice local para os filtros "
            "informados."
        )

    return ConsultarConitecPcdtsResult(
        consulta=input_data.consulta,
        status_filtrado=input_data.status,
        tipo_documento_filtrado=input_data.tipo_documento,
        limite=input_data.limite,
        fonte_dados=fonte_dados,  # type: ignore[arg-type]
        data_atualizacao=data_atualizacao,
        total_encontrados=total,
        registros=items,
        aviso_nao_clinico=AVISO_NAO_CLINICO_CONITEC,
        resumo=resumo,
        passos_praticos=list(_PASSOS_CONITEC),
        citacoes=list(_CONITEC_CITATIONS),
        canais_emergencia=list(CANAIS_EMERGENCIA),
        aviso_legal=AVISO_LEGAL_SAUDE,
    )


def _match_token_boundary(q_norm: str, target_norm: str, pattern: re.Pattern[str]) -> int | None:
    if not target_norm:
        return None
    if target_norm == q_norm:
        return 0
    if pattern.search(target_norm):
        return 1
    return None


def match_conitec_para_rename(
    query: str,
    *,
    extra_queries: Sequence[str] = (),
    conitec_payload: Mapping[str, Any] | None = None,
    sqlite_path: Path | None = None,
    limite: int = 5,
) -> tuple[list[ConitecPcdtItem], bool]:
    """Busca exata/por fronteira de token no índice CONITEC para apoio ao roteador RENAME.

    Retorna ``(matches, fonte_consultada)``. Nunca realiza match fuzzy ou substring solto
    (ex.: ``"asma"`` jamais corresponde a ``"plasmaférese"``).
    """
    if conitec_payload is None and sqlite_path is None:
        return [], False

    folded_queries: list[str] = []
    seen_q: set[str] = set()
    for raw_q in (query, *extra_queries):
        q_norm = _fold(raw_q)
        if len(q_norm) >= 2 and q_norm not in seen_q:
            seen_q.add(q_norm)
            folded_queries.append(q_norm)

    candidates: list[ConitecPcdtItem]
    if conitec_payload is not None:
        candidates, _da = validate_conitec_pcdts_payload(conitec_payload)
        fonte_ok = True
    else:
        assert sqlite_path is not None
        if not sqlite_path.exists():
            return [], False
        ro_uri = f"file:{urllib.parse.quote(str(sqlite_path.resolve()))}?mode=ro"
        conn = sqlite3.connect(ro_uri, uri=True)
        try:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='conitec_pcdts'"
            ).fetchone()
            if not exists:
                return [], False
            if not folded_queries:
                return [], True
            like_clauses: list[str] = []
            like_params: list[str] = []
            for q_norm in folded_queries:
                like_pat = f"%{_escape_like(q_norm)}%"
                like_clauses.append(
                    "(titulo_norm LIKE ? ESCAPE '\\' OR tecnologia_norm LIKE ? ESCAPE '\\')"
                )
                like_params.extend([like_pat, like_pat])
            where_sql = " OR ".join(like_clauses)
            rows = conn.execute(
                "SELECT id_registro, titulo, tipo_documento, portaria_vigente, "
                "data_publicacao, status_recomendacao, tecnologia_ou_condicao, url_oficial "
                f"FROM conitec_pcdts WHERE {where_sql}",
                like_params,
            ).fetchall()
        finally:
            conn.close()
        candidates = []
        for r in rows:
            tipo_val = str(r[2])
            status_val = str(r[5])
            if tipo_val not in _VALID_TIPOS or status_val not in _VALID_STATUSES:
                raise ValueError(
                    "Registro SQLite CONITEC inválido: enum fora do domínio permitido."
                )
            data_pub = str(r[4]) if r[4] is not None and str(r[4]) != "" else None
            if data_pub is not None and not _is_valid_iso_date(data_pub):
                raise ValueError(
                    f"Registro SQLite CONITEC inválido: data_publicacao ({data_pub!r})."
                )
            url_val = str(r[7])
            if not _is_valid_official_url(url_val):
                raise ValueError(f"Registro SQLite CONITEC inválido: url_oficial ({url_val!r}).")
            candidates.append(
                ConitecPcdtItem(
                    id_registro=str(r[0]),
                    titulo=str(r[1]),
                    tipo_documento=tipo_val,  # type: ignore[arg-type]
                    portaria_vigente=str(r[3]),
                    data_publicacao=data_pub,
                    status_recomendacao=status_val,  # type: ignore[arg-type]
                    tecnologia_ou_condicao=str(r[6]),
                    url_oficial=url_val,
                )
            )
        fonte_ok = True

    if not folded_queries:
        return [], fonte_ok

    patterns = [
        (q_norm, re.compile(rf"(?:^|[^A-Z0-9]){re.escape(q_norm)}(?:$|[^A-Z0-9])"))
        for q_norm in folded_queries
    ]
    ranked: list[tuple[tuple[int, int, int, str], ConitecPcdtItem]] = []
    for item in candidates:
        tit_norm = _fold(item.titulo)
        tec_norm = _fold(item.tecnologia_ou_condicao)
        best: int | None = None
        for q_norm, pattern in patterns:
            r_tit = _match_token_boundary(q_norm, tit_norm, pattern)
            r_tec = _match_token_boundary(q_norm, tec_norm, pattern)
            for cand_rank in (r_tit, r_tec):
                if cand_rank is not None and (best is None or cand_rank < best):
                    best = cand_rank
        if best is None:
            continue
        ranked.append((_sort_key_conitec(item, best == 0), item))

    ranked.sort(key=lambda entry: entry[0])
    return [entry[1] for entry in ranked[:limite]], fonte_ok


__all__ = [
    "AVISO_NAO_CLINICO_CONITEC",
    "CONITEC_PCDTS_DATASET",
    "CONITEC_PCDTS_SCHEMA_VERSION",
    "CONITEC_REQUIRED_ROW_LEN",
    "consultar_conitec_pcdts",
    "match_conitec_para_rename",
    "validate_conitec_pcdts_payload",
]
