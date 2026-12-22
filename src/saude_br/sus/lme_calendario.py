"""Motor determinístico do Calendário de Renovação LME/CEAF com .ics Zero-PII."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from saude_br.core.citations import ActionStep, LegalCitation, StatutoryDeadline
from saude_br.core.params import load_params, load_pcdt_lme_checklists
from saude_br.sus.models import CalendarioLmeCeafInput, CalendarioLmeCeafResult

_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998
_MAX_RESULT_YEAR = 9999

_URL_PORTARIA_13 = "https://bvsms.saude.gov.br/bvs/saudelegis/gm/2020/prt0013_06_01_2020.html"
_URL_PRC_2 = "https://bvsms.saude.gov.br/bvs/saudelegis/gm/2017/prc0002_03_10_2017.html"
_URL_CONITEC_PCDT = (
    "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
    "protocolos-clinicos-e-diretrizes-terapeuticas"
)
_URL_OUVSUS = (
    "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus"
)


def _validate_reference_date(reference_date: date | None) -> None:
    if reference_date is None:
        return
    if type(reference_date) is not date:
        raise ValueError("reference_date deve ser date exato (não datetime).")
    if reference_date.year < _MIN_SAFE_YEAR or reference_date.year > _MAX_SAFE_YEAR:
        raise ValueError(
            f"reference_date deve estar entre os anos {_MIN_SAFE_YEAR} e {_MAX_SAFE_YEAR}."
        )


def _format_meses(n: int) -> str:
    return "1 mês" if n == 1 else f"{n} meses"


def _format_meses_ascii(n: int) -> str:
    return "1 mes" if n == 1 else f"{n} meses"


def _format_antecedencia(n: int) -> str:
    if n == 0:
        return "no próprio mês do fim da vigência"
    return f"{_format_meses(n)} antes do fim da vigência"


def add_months_clamped(d: date, months: int) -> date:
    """Soma meses a uma data ajustando o dia para o último dia válido do mês destino."""
    if type(d) is not date:
        raise ValueError("d deve ser date exato (não datetime).")
    if isinstance(months, bool) or not isinstance(months, int):
        raise ValueError("months deve ser inteiro exato.")
    total = (d.year * 12 + (d.month - 1)) + months
    year = total // 12
    month = (total % 12) + 1
    if year < _MIN_SAFE_YEAR or year > _MAX_RESULT_YEAR:
        raise ValueError(
            f"Data resultante fora da faixa segura ({_MIN_SAFE_YEAR}..{_MAX_RESULT_YEAR})."
        )
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _escape_ics(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", r"\;")
        .replace(",", r"\,")
        .replace("\r\n", " ")
        .replace("\n", " ")
        .replace("\r", " ")
    )


def _fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Dobra linhas iCalendar (RFC 5545 §3.1) em até 75 octetos UTF-8 com CRLF + espaço."""
    chunks: list[str] = []
    current: list[str] = []
    current_bytes = 0
    limit = max_octets
    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current and current_bytes + ch_bytes > limit:
            chunks.append("".join(current))
            current = [ch]
            current_bytes = ch_bytes
            limit = max_octets - 1
        else:
            current.append(ch)
            current_bytes += ch_bytes
    if current:
        chunks.append("".join(current))
    return "\r\n ".join(chunks)


def _fnv1a_hex(text: str) -> str:
    """Hash FNV-1a 32-bit em paridade síncrona exata com web/js/sus.js."""
    h = 0x811C9DC5
    for ch in text:
        h ^= ord(ch)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def build_lme_zero_pii_ics(
    *,
    data_limite_protocolo: date | None,
    data_inicio_renovacao: date | None,
    data_protocolo_renovacao: date | None,
    data_fim_vigencia: date | None,
    validade_protocolo_dias: int,
    vigencia_meses: int,
) -> str | None:
    """Gera iCalendar (RFC 5545, CRLF) estritamente anônimo apenas para as datas presentes."""
    if (
        isinstance(validade_protocolo_dias, bool)
        or not isinstance(validade_protocolo_dias, int)
        or validade_protocolo_dias <= 0
    ):
        raise ValueError("validade_protocolo_dias deve ser inteiro > 0.")
    if (
        isinstance(vigencia_meses, bool)
        or not isinstance(vigencia_meses, int)
        or vigencia_meses <= 0
    ):
        raise ValueError("vigencia_meses deve ser inteiro > 0.")
    for field_label, dt_val in (
        ("data_limite_protocolo", data_limite_protocolo),
        ("data_inicio_renovacao", data_inicio_renovacao),
        ("data_protocolo_renovacao", data_protocolo_renovacao),
        ("data_fim_vigencia", data_fim_vigencia),
    ):
        if dt_val is not None and type(dt_val) is not date:
            raise ValueError(f"{field_label} deve ser date exato (não datetime).")
    events: list[tuple[str, date, str, str]] = []
    if data_limite_protocolo is not None:
        events.append(
            (
                "limite_protocolo_lme",
                data_limite_protocolo,
                "Prazo administrativo: protocolar LME na Farmacia Estadual (CEAF)",
                (
                    f"Lembrete administrativo anonimo: prazo de {validade_protocolo_dias} dias "
                    "corridos da emissao do LME para protocolo no CEAF (Portaria GM/MS n 13/2020). "
                    "Confirme documentos localmente. Sem dados pessoais, CID ou medicamento."
                ),
            )
        )
    if data_inicio_renovacao is not None:
        events.append(
            (
                "inicio_renovacao_ceaf",
                data_inicio_renovacao,
                "Agendar consulta/exames para renovacao CEAF",
                (
                    "Lembrete administrativo anonimo: inicio da janela sugerida para agendar "
                    "consulta e exames exigidos na renovacao do LME/CEAF. "
                    "Sem dados pessoais, CID ou medicamento."
                ),
            )
        )
    if data_protocolo_renovacao is not None:
        events.append(
            (
                "protocolo_renovacao_lme",
                data_protocolo_renovacao,
                "Protocolar renovacao LME no CEAF",
                (
                    "Lembrete administrativo anonimo: janela sugerida para protocolar novo LME "
                    "na Farmacia Estadual (CEAF) antes do vencimento. "
                    "Sem dados pessoais, CID ou medicamento."
                ),
            )
        )
    if data_fim_vigencia is not None:
        events.append(
            (
                "fim_vigencia_lme",
                data_fim_vigencia,
                f"Fim da vigencia da autorizacao LME ({_format_meses_ascii(vigencia_meses)})",
                (
                    "Lembrete administrativo anonimo: encerramento previsto da vigencia da "
                    "autorizacao do LME no CEAF (Portaria GM/MS n 13/2020). Confirme situacao "
                    "na farmacia estadual. Sem dados pessoais, CID ou medicamento."
                ),
            )
        )

    if not events:
        return None

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//vstiago//saude-br LME CEAF//PT-BR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for event_key, event_date, summary, description in events:
        event_iso = event_date.isoformat()
        dt_start = event_date.strftime("%Y%m%d")
        try:
            dt_end_date = event_date + timedelta(days=1)
        except OverflowError as exc:
            raise ValueError(
                f"Data do evento '{event_key}' ({event_iso}) excede limite do calendário."
            ) from exc
        dt_end = dt_end_date.strftime("%Y%m%d")
        uid_hash = _fnv1a_hex(f"saude-br|lme-ceaf|{event_key}|{event_iso}")
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:lme-{uid_hash}@saude-br.invalid",
                f"DTSTAMP:{dt_start}T090000Z",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{_escape_ics(summary)}",
                f"DESCRIPTION:{_escape_ics(description)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold_ics_line(line) for line in lines) + "\r\n"


def calcular_calendario_lme_ceaf(
    inp: CalendarioLmeCeafInput,
    *,
    competencia: str | None = None,
    reference_date: date | None = None,
) -> CalendarioLmeCeafResult:
    """Calcula prazos administrativos do LME/CEAF e gera arquivo .ics Zero-PII opcional."""
    _validate_reference_date(reference_date)
    params = load_params(competencia, reference_date=reference_date)
    rn = params.rename
    validade_protocolo_dias = rn.lme_validade_protocolo_dias
    vigencia_meses = rn.lme_vigencia_autorizacao_meses
    ouvidoria_tel = params.falta_sus.ouvidoria_sus_telefone.strip()
    if (
        isinstance(validade_protocolo_dias, bool)
        or not isinstance(validade_protocolo_dias, int)
        or validade_protocolo_dias <= 0
    ):
        raise ValueError("Parâmetro 'lme_validade_protocolo_dias' deve ser inteiro > 0.")
    if (
        isinstance(vigencia_meses, bool)
        or not isinstance(vigencia_meses, int)
        or vigencia_meses <= 0
    ):
        raise ValueError("Parâmetro 'lme_vigencia_autorizacao_meses' deve ser inteiro > 0.")
    if not ouvidoria_tel:
        raise ValueError("Parâmetro 'ouvidoria_sus_telefone' deve ser string não vazia.")

    if (
        reference_date is not None
        and inp.data_emissao_lme is not None
        and inp.data_emissao_lme > reference_date
    ):
        raise ValueError(
            f"data_emissao_lme ({inp.data_emissao_lme.isoformat()}) não pode ser futura em "
            f"relação à data de referência ({reference_date.isoformat()})."
        )

    inicio_renovacao_meses = max(1, vigencia_meses - 2)
    protocolo_renovacao_meses = max(1, vigencia_meses - 1)
    antecedencia_inicio_meses = max(0, vigencia_meses - inicio_renovacao_meses)
    antecedencia_protocolo_meses = max(0, vigencia_meses - protocolo_renovacao_meses)

    data_limite_protocolo: date | None = None
    data_inicio_renovacao: date | None = None
    data_protocolo_renovacao: date | None = None
    data_fim_vigencia: date | None = None

    prazos: list[StatutoryDeadline] = []

    if inp.data_emissao_lme is not None:
        try:
            data_limite_protocolo = inp.data_emissao_lme + timedelta(days=validade_protocolo_dias)
        except OverflowError as exc:
            raise ValueError("data_limite_protocolo excede a faixa segura do calendário.") from exc
        if data_limite_protocolo.year > _MAX_RESULT_YEAR:
            raise ValueError("data_limite_protocolo excede a faixa segura do calendário.")
        prazos.append(
            StatutoryDeadline(
                descricao="Validade do LME para protocolar no CEAF",
                prazo_quantidade=validade_protocolo_dias,
                unidade="dias_corridos",
                data_limite=data_limite_protocolo,
                base_legal="Portaria GM/MS nº 13/2020 (altera PRC GM/MS nº 2/2017, Anexo XXVIII)",
            )
        )

    if inp.data_inicio_vigencia is not None:
        data_inicio_renovacao = add_months_clamped(inp.data_inicio_vigencia, inicio_renovacao_meses)
        data_protocolo_renovacao = add_months_clamped(
            inp.data_inicio_vigencia, protocolo_renovacao_meses
        )
        data_fim_vigencia = add_months_clamped(inp.data_inicio_vigencia, vigencia_meses)
        prazos.extend(
            [
                StatutoryDeadline(
                    descricao="Início sugerido para agendar consulta/exames de renovação CEAF",
                    prazo_quantidade=inicio_renovacao_meses,
                    unidade="meses",
                    data_limite=data_inicio_renovacao,
                    base_legal=(
                        "Orientação administrativa "
                        f"({_format_antecedencia(antecedencia_inicio_meses)})"
                    ),
                ),
                StatutoryDeadline(
                    descricao="Prazo sugerido para protocolar renovação do LME no CEAF",
                    prazo_quantidade=protocolo_renovacao_meses,
                    unidade="meses",
                    data_limite=data_protocolo_renovacao,
                    base_legal=(
                        "Orientação administrativa "
                        f"({_format_antecedencia(antecedencia_protocolo_meses)})"
                    ),
                ),
                StatutoryDeadline(
                    descricao="Fim da vigência da autorização LME",
                    prazo_quantidade=vigencia_meses,
                    unidade="meses",
                    data_limite=data_fim_vigencia,
                    base_legal=(
                        "Portaria GM/MS nº 13/2020 (altera PRC GM/MS nº 2/2017, Anexo XXVIII)"
                    ),
                ),
            ]
        )

    validade_exames_pcdt_meses: int | None = None
    pcdt_encontrado = False
    qtd_docs_renovacao = 0
    if inp.pcdt_slug is not None:
        slug_norm = inp.pcdt_slug.strip().lower()
        if slug_norm:
            catalog = load_pcdt_lme_checklists()
            for entry in catalog.pcdts:
                if entry.slug == slug_norm:
                    pcdt_encontrado = True
                    validade_exames_pcdt_meses = entry.validade_exames_meses
                    qtd_docs_renovacao = len(catalog.meta.documentos_base_ceaf) + len(
                        entry.documentos_renovacao
                    )
                    break

    ics_conteudo = (
        build_lme_zero_pii_ics(
            data_limite_protocolo=data_limite_protocolo,
            data_inicio_renovacao=data_inicio_renovacao,
            data_protocolo_renovacao=data_protocolo_renovacao,
            data_fim_vigencia=data_fim_vigencia,
            validade_protocolo_dias=validade_protocolo_dias,
            vigencia_meses=vigencia_meses,
        )
        if inp.gerar_ics
        else None
    )

    passos: list[ActionStep] = [
        ActionStep(
            ordem=1,
            canal="Farmácia Estadual de Alto Custo (CEAF)",
            acao=(
                f"Protocolar o LME em até {validade_protocolo_dias} dias corridos da emissão e "
                "guardar o comprovante com data e número de atendimento."
            ),
            documentos_sugeridos=[
                "LME preenchido e assinado",
                "Prescrição por princípio ativo (DCB)",
                "Documentos pessoais apenas presencialmente na farmácia",
            ],
            url_oficial=_URL_PORTARIA_13,
        ),
        ActionStep(
            ordem=2,
            canal="Serviço de saúde prescritor e rede de exames",
            acao=(
                f"Planejar consulta e exames periódicos com antecedência (sugestão: "
                f"{_format_meses(inicio_renovacao_meses)} após início da vigência) para "
                f"protocolar a renovação antes do término ({_format_meses(vigencia_meses)})."
            ),
            documentos_sugeridos=[
                f"Novo LME dentro do prazo de {validade_protocolo_dias} dias",
                "Nova prescrição em 2 vias (DCB)",
                "Laudos periódicos previstos na portaria aplicável",
            ],
            url_oficial=_URL_CONITEC_PCDT,
        ),
        ActionStep(
            ordem=3,
            canal=f"Ouvidoria-Geral do SUS — Disque {ouvidoria_tel}",
            acao=(
                "Em caso de atraso na avaliação, desabastecimento ou recusa sem justificativa "
                "escrita, registrar manifestação formal com protocolo."
            ),
            documentos_sugeridos=[
                "Comprovante de protocolo no CEAF",
                "Negativa escrita, se houver",
            ],
            url_oficial=_URL_OUVSUS,
        ),
    ]

    citacoes = [
        LegalCitation(
            norma="Portaria GM/MS nº 13/2020",
            dispositivo="Altera a PRC GM/MS nº 2/2017 (Anexo XXVIII — CEAF)",
            url_oficial=_URL_PORTARIA_13,
            resumo=(
                f"Define validade de {validade_protocolo_dias} dias corridos para protocolo do LME "
                f"e vigência de {_format_meses(vigencia_meses)} da autorização no CEAF."
            ),
        ),
        LegalCitation(
            norma="Portaria de Consolidação GM/MS nº 2/2017",
            dispositivo="Anexo XXVIII — Componente Especializado da Assistência Farmacêutica",
            url_oficial=_URL_PRC_2,
            resumo="Disciplina critérios administrativos de solicitação, avaliação e renovação.",
        ),
        LegalCitation(
            norma="Protocolos Clínicos e Diretrizes Terapêuticas (PCDT/CONITEC)",
            dispositivo="Referências administrativas de exames e documentos",
            url_oficial=_URL_CONITEC_PCDT,
            resumo="Confirme localmente a validade exigida para laudos e exames pela SES.",
        ),
    ]

    partes_resumo: list[str] = []
    if data_limite_protocolo is not None:
        partes_resumo.append(
            f"Protocolo inicial do LME até {data_limite_protocolo.isoformat()} "
            f"({validade_protocolo_dias} dias corridos da emissão)."
        )
    if (
        data_inicio_renovacao is not None
        and data_protocolo_renovacao is not None
        and data_fim_vigencia is not None
    ):
        partes_resumo.append(
            f"Renovação sugerida: agendar consulta/exames em {data_inicio_renovacao.isoformat()}, "
            f"protocolar em {data_protocolo_renovacao.isoformat()} e fim da vigência em "
            f"{data_fim_vigencia.isoformat()} ({_format_meses(vigencia_meses)})."
        )
    if not partes_resumo:
        partes_resumo.append(
            "Informe data_emissao_lme e/ou data_inicio_vigencia para calcular os prazos "
            "administrativos e gerar eventos anônimos em arquivo .ics."
        )
    if pcdt_encontrado and validade_exames_pcdt_meses is not None:
        partes_resumo.append(
            f"Referência administrativa do protocolo localizado: validade orientativa de exames "
            f"de {validade_exames_pcdt_meses} meses e {qtd_docs_renovacao} item(ns) no checklist "
            "combinado de renovação (confirmar regra estadual)."
        )
    elif inp.pcdt_slug is not None and inp.pcdt_slug.strip():
        partes_resumo.append(
            "Identificador de protocolo não localizado no catálogo local; "
            "mantidos prazos gerais do CEAF."
        )
    if inp.gerar_ics and ics_conteudo is None:
        partes_resumo.append(
            "Arquivo .ics não gerado porque nenhuma data de referência foi informada."
        )
    elif ics_conteudo is not None:
        partes_resumo.append(
            "Arquivo .ics anônimo gerado (sem dados pessoais, CID, doença ou nome de medicamento)."
        )

    return CalendarioLmeCeafResult(
        data_emissao_lme_iso=(
            inp.data_emissao_lme.isoformat() if inp.data_emissao_lme is not None else None
        ),
        data_limite_protocolo_iso=(
            data_limite_protocolo.isoformat() if data_limite_protocolo is not None else None
        ),
        data_inicio_vigencia_iso=(
            inp.data_inicio_vigencia.isoformat() if inp.data_inicio_vigencia is not None else None
        ),
        data_inicio_renovacao_sugerida_iso=(
            data_inicio_renovacao.isoformat() if data_inicio_renovacao is not None else None
        ),
        data_protocolo_renovacao_sugerida_iso=(
            data_protocolo_renovacao.isoformat() if data_protocolo_renovacao is not None else None
        ),
        data_fim_vigencia_iso=(
            data_fim_vigencia.isoformat() if data_fim_vigencia is not None else None
        ),
        validade_exames_pcdt_meses=validade_exames_pcdt_meses,
        pcdt_encontrado=pcdt_encontrado,
        ics_conteudo=ics_conteudo,
        resumo=" ".join(partes_resumo),
        prazos_legais=prazos,
        passos_praticos=passos,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = [
    "add_months_clamped",
    "build_lme_zero_pii_ics",
    "calcular_calendario_lme_ceaf",
]
