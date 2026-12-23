"""CLI principal do saude-br (Click + saída `--json` determinística)."""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.error import HTTPError, URLError

import click
from pydantic import ValidationError

from saude_br import __version__
from saude_br.ans import (
    AuditarFaixasEtariasAnsInput,
    AvaliarManutencaoRescisaoAnsInput,
    AvaliarReembolsoDescredenciamentoAnsInput,
    AvaliarRnUrgenciaCarenciaAnsInput,
    ConsultarOperadoraAnsInput,
    ConsultarRolAnsInput,
    ReajustePlanoSaudeInput,
    auditar_faixas_etarias_ans,
    auditar_reajuste_plano_saude,
    avaliar_manutencao_rescisao_ans,
    avaliar_reembolso_descredenciamento_ans,
    avaliar_rn_e_urgencia_carencia_ans,
    consultar_operadora_ans,
    consultar_rol_ans_tuss,
)
from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes
from saude_br.core.catalog_store import (
    DEFAULT_SNAPSHOT_TAG,
    get_catalog_status,
    get_sqlite_path,
    sync_catalog,
)
from saude_br.core.params import list_competencias, load_params
from saude_br.medicamentos import (
    AuditarPrecoCmedInput,
    AvaliarImportacaoPfInput,
    ConsultarMedicamentoInput,
    PlanejarCestaMedicamentosInput,
    ValidarReceitaInput,
    auditar_preco_cmed,
    avaliar_importacao_excepcional_pf,
    consultar_medicamento_unificado,
    planejar_cesta_medicamentos,
    validar_receita_administrativa,
)
from saude_br.paciente import (
    AcessoProntuarioInput,
    AvaliarGestanteRapsInput,
    DireitosPacienteInput,
    DoacaoSangueMedulaInput,
    FilaRegulacaoSusInput,
    GerarRequerimentoInput,
    avaliar_acesso_prontuario,
    avaliar_direitos_doacao_sangue_medula,
    avaliar_direitos_paciente,
    avaliar_fila_regulacao_sus,
    avaliar_gestante_e_raps,
    gerar_requerimento_administrativo,
)
from saude_br.sus import (
    AcessoRenameFaltaSusInput,
    AvaliarTfdSusInput,
    BuscarFarmaciasPfpbInput,
    CalendarioLmeCeafInput,
    ConsultarChecklistPcdtInput,
    ConsultarConitecPcdtsInput,
    ConsultarOpmSigtapInput,
    FarmaciaPopularInput,
    avaliar_acesso_rename_e_falta_sus,
    avaliar_farmacia_popular,
    avaliar_tfd_sus,
    buscar_farmacias_credenciadas_pfpb,
    calcular_calendario_lme_ceaf,
    consultar_checklist_lme_pcdt,
    consultar_conitec_pcdts,
    consultar_opm_sigtap,
)
from saude_br.vacinas import CalendarioVacinalInput, consultar_calendario_vacinal_pni

_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class _DecimalParamType(click.ParamType[Decimal]):
    name = "decimal"

    def convert(
        self,
        value: Any,
        param: click.Parameter | None,
        ctx: click.Context | None,
    ) -> Decimal:
        if isinstance(value, bool):
            self.fail(f"{value!r} não é um número decimal válido.", param, ctx)
        if isinstance(value, Decimal):
            parsed = value
        else:
            try:
                parsed = Decimal(str(value).strip())
            except (InvalidOperation, ValueError):
                self.fail(f"{value!r} não é um número decimal válido.", param, ctx)
        if not parsed.is_finite():
            self.fail(f"{value!r} deve ser um número decimal finito.", param, ctx)
        return parsed


DECIMAL_TYPE = _DecimalParamType()


def _parse_strict_iso_date_opt(raw: str, flag_name: str) -> date:
    if not _STRICT_ISO_DATE_RE.fullmatch(raw):
        raise ValueError(
            f"{flag_name} deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras."
        )
    parsed = date.fromisoformat(raw)
    if parsed.year < 1900 or parsed.year > 9998:
        raise ValueError(f"{flag_name} deve estar entre os anos 1900 e 9998.")
    return parsed


def _emit(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        click.echo(str(payload.get("resumo", payload)))


@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    help=(
        "saude-br — ferramentas determinísticas, offline-first e Zero-PII para acesso ao SUS, "
        "medicamentos (ANVISA/CMED/RENAME/Farmácia Popular), planos de saúde (ANS) e vacinação."
    ),
)
@click.version_option(version=__version__, prog_name="saude-br")
def main() -> None:
    """Grupo raiz de comandos do saude-br."""


@main.command("serve")
def serve_cmd() -> None:
    """Inicia o servidor MCP v2 em modo stdio (read-only e Zero-PII)."""
    from saude_br.mcp_server import run_stdio_cli

    run_stdio_cli()


@main.command("mcp")
def mcp_alias_cmd() -> None:
    """Alias para `serve` — inicia o servidor MCP v2 em modo stdio."""
    from saude_br.mcp_server import run_stdio_cli

    run_stdio_cli()


@main.command("params")
@click.option("--list", "show_list", is_flag=True, help="Lista competências TOML disponíveis.")
@click.option("--competencia", default=None, help="Exibe parâmetros da competência informada.")
def params_cmd(show_list: bool, competencia: str | None) -> None:
    """Consulta tabelas normativas versionadas."""
    if show_list or not competencia:
        click.echo("\n".join(list_competencias()))
        return
    try:
        click.echo(json.dumps(load_params(competencia).model_dump(mode="json"), indent=2))
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.group("data")
def data_group() -> None:
    """Gerencia o snapshot offline SQLite (`saude.sqlite`) com verificação SHA-256."""


@data_group.command("status")
@click.option("--json", "as_json", is_flag=True, help="Saída JSON estruturada.")
def data_status_cmd(as_json: bool) -> None:
    """Mostra o status e contagens do snapshot offline local."""
    status = get_catalog_status()
    if as_json:
        click.echo(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        state = "DISPONÍVEL" if status["disponivel"] else "AUSENTE"
        click.echo(f"Catálogo offline: {state} ({status['sqlite_path']})")


@data_group.command("sync")
@click.option("--tag", default=DEFAULT_SNAPSHOT_TAG, help="Tag da release data-saude-YYYY-MM.")
@click.option("--base-url", default=None, help="URL base alternativa (ex.: espelho ou file://).")
@click.option("--json", "as_json", is_flag=True, help="Saída JSON estruturada.")
def data_sync_cmd(tag: str, base_url: str | None, as_json: bool) -> None:
    """Baixa e valida (SHA-256) o catálogo SQLite offline."""
    if not tag.strip() or ".." in tag or "/" in tag or "\\" in tag or _CONTROL_CHAR_RE.search(tag):
        raise click.ClickException(f"Tag de snapshot inválida/insegura: '{tag}'.")
    try:
        result = sync_catalog(tag=tag, base_url=base_url)
    except (ValidationError, ValueError, HTTPError, URLError) as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo(f"Snapshot sincronizado: {result['snapshot_tag']} -> {result['sqlite_path']}")


@main.command("medicamentos")
@click.argument("consulta")
@click.option("--uf", default="SP", show_default=True)
@click.option("--limite", default=10, type=int)
@click.option("--json", "as_json", is_flag=True)
def medicamentos_cmd(consulta: str, uf: str, limite: int, as_json: bool) -> None:
    """Busca unificada ANVISA + CMED + RENAME + Farmácia Popular."""
    db = get_sqlite_path()
    try:
        res = consultar_medicamento_unificado(
            ConsultarMedicamentoInput(consulta=consulta, uf=uf, limite=limite),
            sqlite_path=db if db.exists() else None,
        )
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("cmed")
@click.argument("consulta")
@click.option("--preco", required=True, type=DECIMAL_TYPE, help="Valor cobrado em R$.")
@click.option("--uf", default="SP", show_default=True)
@click.option(
    "--teto", default=None, type=DECIMAL_TYPE, help="Override opcional do teto CMED em R$."
)
@click.option("--pmvg", is_flag=True, help="Auditar contra PMVG (compra pública).")
@click.option("--json", "as_json", is_flag=True)
def cmed_cmd(
    consulta: str,
    preco: Decimal,
    uf: str,
    teto: Decimal | None,
    pmvg: bool,
    as_json: bool,
) -> None:
    """Audita preço cobrado frente ao teto regulado CMED (PMC/PMVG)."""
    db = get_sqlite_path()
    try:
        res = auditar_preco_cmed(
            AuditarPrecoCmedInput(
                consulta=consulta,
                preco_cobrado=preco,
                uf=uf,
                compra_publica_pmvg=pmvg,
                pmc_teto_override=teto,
            ),
            sqlite_path=db if db.exists() else None,
        )
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("cnes")
@click.option("--uf", default=None)
@click.option("--ibge", default=None)
@click.option("--municipio", default=None)
@click.option("--categoria", default="todas")
@click.option(
    "--habilitacao",
    default="todas",
    type=click.Choice(["todas", "cacon_unacon", "cer", "hemocentro", "crie"]),
    show_default=True,
    help="Filtro de habilitação SUS (nota: 'cer' cobre 2208-2211, incl. Oficina Ortopédica).",
)
@click.option("--limite", default=15, type=int)
@click.option("--json", "as_json", is_flag=True)
def cnes_cmd(
    uf: str | None,
    ibge: str | None,
    municipio: str | None,
    categoria: str,
    habilitacao: str,
    limite: int,
    as_json: bool,
) -> None:
    """Localiza unidades SUS (UBS, UPA, CAPS, CEO, CACON/UNACON, CER, Hemocentro, CRIE)."""
    db = get_sqlite_path()
    try:
        inp = CnesUnidadesInput.model_validate(
            {
                "uf": uf,
                "codigo_ibge": ibge,
                "municipio": municipio,
                "categoria": categoria,
                "habilitacao": habilitacao,
                "limite": limite,
            }
        )
        res = buscar_unidades_sus_cnes(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("farmacia-popular")
@click.option("--tipo", default="medicamento_continuo")
@click.option("--indicacao", default="hipertensao")
@click.option("--dias-receita", default=15, type=int)
@click.option("--json", "as_json", is_flag=True)
def farmacia_popular_cmd(tipo: str, indicacao: str, dias_receita: int, as_json: bool) -> None:
    """Avalia gratuidade nos 41 itens do Programa Farmácia Popular."""
    try:
        inp = FarmaciaPopularInput.model_validate(
            {
                "tipo_solicitacao": tipo,
                "indicacao_clinica": indicacao,
                "dias_desde_emissao_receita": dias_receita,
            }
        )
        res = avaliar_farmacia_popular(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("farmacias-pfpb")
@click.option("--uf", required=True)
@click.option("--municipio", default=None)
@click.option("--busca", default=None)
@click.option("--limite", default=20, type=int)
@click.option("--json", "as_json", is_flag=True)
def farmacias_pfpb_cmd(
    uf: str,
    municipio: str | None,
    busca: str | None,
    limite: int,
    as_json: bool,
) -> None:
    """Busca farmácias credenciadas no Aqui Tem Farmácia Popular por UF/município."""
    db = get_sqlite_path()
    try:
        inp = BuscarFarmaciasPfpbInput.model_validate(
            {
                "uf": uf,
                "municipio": municipio,
                "busca_nome": busca,
                "limite": limite,
            }
        )
        res = buscar_farmacias_credenciadas_pfpb(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("rename-sus")
@click.option("--componente", default="nao_sei")
@click.option("--grupo-ceaf", default="nao_informado")
@click.option("--falta", is_flag=True)
@click.option("--custo-anual", default=Decimal("0"), type=DECIMAL_TYPE)
@click.option(
    "--medicamento",
    default=None,
    help="Nome opcional do medicamento/tecnologia para cruzamento CONITEC/PCDTs.",
)
@click.option("--json", "as_json", is_flag=True)
def rename_sus_cmd(
    componente: str,
    grupo_ceaf: str,
    falta: bool,
    custo_anual: Decimal,
    medicamento: str | None,
    as_json: bool,
) -> None:
    """Roteia medicamento no SUS (CBAF/CESAF/CEAF) e escalonamento em falta (STF/OuvSUS)."""
    db = get_sqlite_path()
    payload: dict[str, Any] = {
        "componente_suspeito": componente,
        "grupo_ceaf": grupo_ceaf,
        "houve_falta_ou_negativa": falta,
        "custo_anual_estimado": custo_anual,
    }
    if medicamento is not None:
        payload["medicamento_ou_tecnologia"] = medicamento
    try:
        inp = AcessoRenameFaltaSusInput.model_validate(payload)
        res = avaliar_acesso_rename_e_falta_sus(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("pcdt")
@click.option("--slug", "pcdt_slug", default=None, help="Slug exato do PCDT (ex.: asma).")
@click.option("--consulta", default=None, help="Busca textual pelo nome do protocolo.")
@click.option(
    "--tipo",
    "tipo_solicitacao",
    default="abertura",
    type=click.Choice(["abertura", "renovacao"]),
)
@click.option("--json", "as_json", is_flag=True)
def pcdt_cmd(
    pcdt_slug: str | None,
    consulta: str | None,
    tipo_solicitacao: str,
    as_json: bool,
) -> None:
    """Consulta checklists administrativos de LME e exames por PCDT (CEAF / Alto Custo)."""
    try:
        inp = ConsultarChecklistPcdtInput.model_validate(
            {
                "pcdt_slug": pcdt_slug,
                "consulta": consulta,
                "tipo_solicitacao": tipo_solicitacao,
            }
        )
        res = consultar_checklist_lme_pcdt(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not as_json and res.checklists:
        click.echo("\n\n---\n\n".join(c.checklist_imprimivel_texto for c in res.checklists))
        return
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-reajuste")
@click.option("--tipo-plano", default="individual_familiar")
@click.option("--periodo", default="2026-2027")
@click.option("--percentual", required=True, type=DECIMAL_TYPE)
@click.option("--json", "as_json", is_flag=True)
def ans_reajuste_cmd(
    tipo_plano: str,
    periodo: str,
    percentual: Decimal,
    as_json: bool,
) -> None:
    """Audita reajuste anual de plano de saúde frente ao teto ANS."""
    try:
        inp = ReajustePlanoSaudeInput.model_validate(
            {
                "tipo_plano": tipo_plano,
                "periodo_referencia": periodo,
                "percentual_aplicado": percentual,
            }
        )
        res = auditar_reajuste_plano_saude(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("rol-ans")
@click.option("--consulta", required=True, help="Procedimento ou código TUSS.")
@click.option(
    "--segmentacao",
    default="todas",
    type=click.Choice(["todas", "AMB", "HCO", "HSO", "OD", "REF", "PAC"]),
)
@click.option("--apenas-com-dut", is_flag=True)
@click.option("--limite", default=20, type=int)
@click.option("--json", "as_json", is_flag=True)
def rol_ans_cmd(
    consulta: str,
    segmentacao: str,
    apenas_com_dut: bool,
    limite: int,
    as_json: bool,
) -> None:
    """Pesquisa offline no Rol de Procedimentos ANS (TUSS / segmentações / DUT)."""
    db = get_sqlite_path()
    try:
        inp = ConsultarRolAnsInput.model_validate(
            {
                "consulta": consulta,
                "segmentacao": segmentacao,
                "apenas_com_dut": apenas_com_dut,
                "limite": limite,
            }
        )
        res = consultar_rol_ans_tuss(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-faixas")
@click.option(
    "--regime",
    default="rn563_10_faixas",
    type=click.Choice(["rn563_10_faixas", "consu6_7_faixas"]),
    show_default=True,
)
@click.option(
    "--valores",
    required=True,
    help="Valores mensais separados por vírgula (10 valores RN 563 ou 7 valores CONSU 6).",
)
@click.option(
    "--faixa-atual",
    default=None,
    type=int,
    help="Índice da faixa atual (1..10 ou 1..7).",
)
@click.option("--idade", default=None, type=int, help="Idade do beneficiário (0..120).")
@click.option("--reajuste-idade", is_flag=True, help="Indica reajuste por mudança de faixa etária.")
@click.option(
    "--anos-pre2004",
    default=None,
    type=int,
    help="Anos de participação no plano pré-2004 (CONSU 6).",
)
@click.option("--json", "as_json", is_flag=True)
def ans_faixas_cmd(
    regime: str,
    valores: str,
    faixa_atual: int | None,
    idade: int | None,
    reajuste_idade: bool,
    anos_pre2004: int | None,
    as_json: bool,
) -> None:
    """Audita tabela completa de faixas etárias ANS (RN 563 / CONSU 6)."""
    parts = [p.strip() for p in valores.split(",") if p.strip()]
    parsed_valores: list[Decimal] = []
    for part in parts:
        try:
            parsed_valores.append(Decimal(part))
        except InvalidOperation as exc:
            raise click.ClickException(f"Valor decimal inválido em --valores: '{part}'.") from exc
    payload: dict[str, Any] = {
        "regime": regime,
        "valores_faixas": parsed_valores,
        "faixa_atual_indice": faixa_atual,
        "idade_beneficiario": idade,
        "reajuste_por_idade_aplicado": reajuste_idade,
        "anos_no_plano_pre2004": anos_pre2004,
    }
    try:
        inp = AuditarFaixasEtariasAnsInput.model_validate(payload)
        res = auditar_faixas_etarias_ans(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-manutencao")
@click.option(
    "--modo",
    default="demitido_aposentado",
    type=click.Choice(["demitido_aposentado", "inadimplencia_rescisao", "cancelamento_pedido"]),
    show_default=True,
)
@click.option("--tipo-desligamento", default="demissao_sem_justa_causa", show_default=True)
@click.option("--meses-contribuicao", default=0, type=int)
@click.option("--apenas-coparticipacao", is_flag=True)
@click.option("--nao-assume-integral", is_flag=True)
@click.option("--dias-comunicacao", default=0, type=int)
@click.option("--sem-comunicacao-inequivoca", is_flag=True)
@click.option("--novo-emprego-com-plano", is_flag=True)
@click.option("--tipo-contrato", default="individual_familiar", show_default=True)
@click.option("--dias-inadimplencia", default=0, type=int)
@click.option("--notificacao-valida", is_flag=True)
@click.option("--notificacao-ate-50", is_flag=True)
@click.option("--internacao-doenca-grave", is_flag=True)
@click.option("--canal", default="digital", show_default=True)
@click.option("--sem-comprovante", is_flag=True)
@click.option("--condicionou-quitacao", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def ans_manutencao_cmd(
    modo: str,
    tipo_desligamento: str,
    meses_contribuicao: int,
    apenas_coparticipacao: bool,
    nao_assume_integral: bool,
    dias_comunicacao: int,
    sem_comunicacao_inequivoca: bool,
    novo_emprego_com_plano: bool,
    tipo_contrato: str,
    dias_inadimplencia: int,
    notificacao_valida: bool,
    notificacao_ate_50: bool,
    internacao_doenca_grave: bool,
    canal: str,
    sem_comprovante: bool,
    condicionou_quitacao: bool,
    as_json: bool,
) -> None:
    """Avalia manutenção (arts. 30-31 / RN 488), inadimplência (RN 593) e cancelamento (RN 561)."""
    payload: dict[str, Any] = {
        "modo": modo,
        "tipo_desligamento": tipo_desligamento,
        "meses_contribuicao_titular": meses_contribuicao,
        "contribuicao_apenas_coparticipacao_ou_franquia": apenas_coparticipacao,
        "assume_pagamento_integral": not nao_assume_integral,
        "dias_desde_comunicacao_empregador": dias_comunicacao,
        "houve_comunicacao_inequivoca": not sem_comunicacao_inequivoca,
        "admitido_novo_emprego_com_plano": novo_emprego_com_plano,
        "tipo_contrato_rescisao": tipo_contrato,
        "dias_inadimplencia_ultimos_12m": dias_inadimplencia,
        "notificacao_previa_valida": notificacao_valida,
        "notificacao_ate_50_dia": notificacao_ate_50,
        "em_internacao_ou_tratamento_doenca_grave": internacao_doenca_grave,
        "canal_solicitacao": canal,
        "operadora_emitiu_comprovante": not sem_comprovante,
        "operadora_condicionou_a_quitacao": condicionou_quitacao,
    }
    try:
        inp = AvaliarManutencaoRescisaoAnsInput.model_validate(payload)
        res = avaliar_manutencao_rescisao_ans(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-dependentes-urgencia")
@click.option(
    "--modo",
    default="inclusao_recem_nascido",
    type=click.Choice(
        ["inclusao_recem_nascido", "inclusao_filho_adotivo", "urgencia_em_carencia_cpt"]
    ),
    show_default=True,
)
@click.option("--data-evento", default=None, help="Data ISO (AAAA-MM-DD) do parto ou adoção.")
@click.option("--dias-desde-evento", default=0, type=int)
@click.option("--sem-obstetricia", is_flag=True)
@click.option("--carencia-parto-pendente", is_flag=True)
@click.option("--idade-adotivo", default=None, type=int)
@click.option("--horas-contratacao", default=0, type=int)
@click.option("--dias-contratacao", default=0, type=int)
@click.option("--sem-carencia-geral-cpt", is_flag=True)
@click.option("--motivo-urgencia", default="urgencia_emergencia_geral", show_default=True)
@click.option("--sem-hospitalar", is_flag=True)
@click.option("--limitou-12h-ou-negou", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def ans_dependentes_urgencia_cmd(
    modo: str,
    data_evento: str | None,
    dias_desde_evento: int,
    sem_obstetricia: bool,
    carencia_parto_pendente: bool,
    idade_adotivo: int | None,
    horas_contratacao: int,
    dias_contratacao: int,
    sem_carencia_geral_cpt: bool,
    motivo_urgencia: str,
    sem_hospitalar: bool,
    limitou_12h_ou_negou: bool,
    as_json: bool,
) -> None:
    """Avalia inclusão de RN/adotivo (30d) e urgência em carência/CPT (CONSU 13 / Súmula 597)."""
    payload: dict[str, Any] = {
        "modo": modo,
        "dias_desde_evento": dias_desde_evento,
        "possui_segmentacao_hospitalar_obstetricia": not sem_obstetricia,
        "carencia_parto_titular_cumprida": not carencia_parto_pendente,
        "idade_filho_adotivo_anos": idade_adotivo,
        "horas_desde_contratacao": horas_contratacao,
        "dias_desde_contratacao": dias_contratacao,
        "em_carencia_geral_ou_cpt": not sem_carencia_geral_cpt,
        "motivo_urgencia": motivo_urgencia,
        "possui_segmentacao_hospitalar": not sem_hospitalar,
        "operadora_limitou_12h_ou_negou": limitou_12h_ou_negou,
    }
    if data_evento:
        payload["data_evento_parto_ou_adocao"] = data_evento
    try:
        inp = AvaliarRnUrgenciaCarenciaAnsInput.model_validate(payload)
        res = avaliar_rn_e_urgencia_carencia_ans(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-reembolso-rede")
@click.option(
    "--modo",
    default="reembolso",
    type=click.Choice(["reembolso", "coparticipacao_franquia", "descredenciamento_hospitalar"]),
    show_default=True,
)
@click.option("--motivo-reembolso", default="livre_escolha_contratual", show_default=True)
@click.option("--valor-pago", default=None, type=DECIMAL_TYPE)
@click.option("--valor-us", default=None, type=DECIMAL_TYPE)
@click.option("--multiplo", default=None, type=DECIMAL_TYPE)
@click.option("--qtd-us", default=None, type=DECIMAL_TYPE)
@click.option("--dias-protocolo", default=0, type=int)
@click.option("--valor-procedimento", default=None, type=DECIMAL_TYPE)
@click.option("--valor-coparticipacao", default=None, type=DECIMAL_TYPE)
@click.option("--sem-teto-claro", is_flag=True)
@click.option("--internacao-percentual", is_flag=True)
@click.option("--dias-aviso-previo", default=30, type=int)
@click.option("--sem-substituto-equivalente", is_flag=True)
@click.option("--municipio-diferente", is_flag=True)
@click.option("--internado", is_flag=True)
@click.option("--dias-descredenciamento", default=0, type=int)
@click.option("--json", "as_json", is_flag=True)
def ans_reembolso_rede_cmd(
    modo: str,
    motivo_reembolso: str,
    valor_pago: Decimal | None,
    valor_us: Decimal | None,
    multiplo: Decimal | None,
    qtd_us: Decimal | None,
    dias_protocolo: int,
    valor_procedimento: Decimal | None,
    valor_coparticipacao: Decimal | None,
    sem_teto_claro: bool,
    internacao_percentual: bool,
    dias_aviso_previo: int,
    sem_substituto_equivalente: bool,
    municipio_diferente: bool,
    internado: bool,
    dias_descredenciamento: int,
    as_json: bool,
) -> None:
    """Audita reembolso (30d/integral), coparticipação (CONSU 8) e descredenciamento (RN 585)."""
    payload: dict[str, Any] = {
        "modo": modo,
        "motivo_reembolso": motivo_reembolso,
        "valor_pago_brl": valor_pago,
        "valor_unidade_servico_brl": valor_us,
        "multiplo_reembolso": multiplo,
        "quantidade_us": qtd_us,
        "dias_corridos_desde_protocolo": dias_protocolo,
        "valor_procedimento_brl": valor_procedimento,
        "valor_coparticipacao_cobrado_brl": valor_coparticipacao,
        "possui_teto_contratual_claro": not sem_teto_claro,
        "internacao_cobranca_percentual": internacao_percentual,
        "dias_aviso_previo_operadora": dias_aviso_previo,
        "substituto_equivalente_informado": not sem_substituto_equivalente,
        "substituto_mesmo_municipio_ou_limitrofe": not municipio_diferente,
        "beneficiario_internado_no_hospital": internado,
        "dias_desde_descredenciamento": dias_descredenciamento,
    }
    try:
        inp = AvaliarReembolsoDescredenciamentoAnsInput.model_validate(payload)
        res = avaliar_reembolso_descredenciamento_ans(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("vacinas")
@click.option("--grupo", default="adulto")
@click.option("--ics", "gerar_ics", is_flag=True)
@click.option("--ano", default=2026, type=int)
@click.option("--mes", default=1, type=int)
@click.option("--json", "as_json", is_flag=True)
def vacinas_cmd(
    grupo: str,
    gerar_ics: bool,
    ano: int,
    mes: int,
    as_json: bool,
) -> None:
    """Consulta o Calendário Nacional de Vacinação PNI/MS 2026 (+ .ics Zero-PII)."""
    try:
        inp = CalendarioVacinalInput.model_validate(
            {
                "grupo": grupo,
                "gerar_ics": gerar_ics,
                "ano_referencia": ano,
                "mes_referencia": mes,
            }
        )
        res = consultar_calendario_vacinal_pni(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if gerar_ics and not as_json and res.ics_conteudo:
        click.echo(res.ics_conteudo, nl=False)
        return
    _emit(res.model_dump(mode="json"), as_json)


@main.command("direitos-paciente")
@click.option("--modo", default="oncologia_30_60")
@click.option("--etapa", default="pos_laudo_tratamento_60d")
@click.option("--dias", default=0, type=int)
@click.option("--data", "data_ref", default=None, help="Data ISO (AAAA-MM-DD) do pedido ou laudo.")
@click.option("--rede", default="sus")
@click.option("--perfil", default="mulher_lei_14737")
@click.option("--tipo-servico", default="sus_publico")
@click.option("--sedacao", is_flag=True)
@click.option("--ambiente-restrito", is_flag=True)
@click.option("--recusa", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def direitos_paciente_cmd(
    modo: str,
    etapa: str,
    dias: int,
    data_ref: str | None,
    rede: str,
    perfil: str,
    tipo_servico: str,
    sedacao: bool,
    ambiente_restrito: bool,
    recusa: bool,
    as_json: bool,
) -> None:
    """Avalia prazos oncológicos (30/60d) e direito legal a acompanhante."""
    payload: dict[str, Any] = {
        "modo": modo,
        "etapa_oncologia": etapa,
        "dias_corridos_espera": dias,
        "rede_atendimento": rede,
        "perfil_acompanhante": perfil,
        "tipo_servico": tipo_servico,
        "envolve_sedacao_ou_rebaixamento": sedacao,
        "ambiente_restrito_centro_cirurgico_uti": ambiente_restrito,
        "houve_recusa_unidade": recusa,
    }
    if data_ref:
        payload["data_solicitacao_ou_laudo"] = data_ref
    try:
        inp = DireitosPacienteInput.model_validate(payload)
        res = avaliar_direitos_paciente(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("tfd")
@click.option("--distancia", required=True, type=DECIMAL_TYPE, help="Distância em km (0..10000).")
@click.option(
    "--meios-nao-esgotados",
    is_flag=True,
    help="Indica que ainda há meios de tratamento no município de origem.",
)
@click.option(
    "--fora-sus",
    is_flag=True,
    help="Indica atendimento particular fora da rede SUS/conveniada.",
)
@click.option(
    "--sem-agendamento",
    is_flag=True,
    help="Indica ausência de agendamento ou referência formal na rede SUS.",
)
@click.option("--pernoite", is_flag=True, help="Indica necessidade de pernoite.")
@click.option("--acompanhante", is_flag=True, help="Indica necessidade de acompanhante.")
@click.option(
    "--justificativa-acompanhante",
    is_flag=True,
    help="Indica justificativa médica expressa para acompanhante.",
)
@click.option(
    "--modal",
    default="terrestre",
    type=click.Choice(["terrestre", "fluvial", "aereo"]),
    show_default=True,
)
@click.option(
    "--regiao-metropolitana",
    is_flag=True,
    help="Indica deslocamento em região metropolitana (vedado no TFD federal).",
)
@click.option("--json", "as_json", is_flag=True)
def tfd_cmd(
    distancia: Decimal,
    meios_nao_esgotados: bool,
    fora_sus: bool,
    sem_agendamento: bool,
    pernoite: bool,
    acompanhante: bool,
    justificativa_acompanhante: bool,
    modal: str,
    regiao_metropolitana: bool,
    as_json: bool,
) -> None:
    """Avalia TFD (PRC SAES/MS nº 1/2022, Cap. II, art. 135, § 5º; origem: Portaria 55/1999)."""
    payload: dict[str, Any] = {
        "distancia_km": distancia,
        "deslocamento_regiao_metropolitana": regiao_metropolitana,
        "meios_tratamento_esgotados_municipio_origem": not meios_nao_esgotados,
        "atendimento_em_unidade_sus_ou_conveniada": not fora_sus,
        "possui_agendamento_ou_referencia_sus": not sem_agendamento,
        "necessita_pernoite": pernoite,
        "necessita_acompanhante": acompanhante,
        "possui_justificativa_medica_acompanhante": justificativa_acompanhante,
        "modal_transporte_indicado": modal,
    }
    try:
        inp = AvaliarTfdSusInput.model_validate(payload)
        _emit(avaliar_tfd_sus(inp).model_dump(mode="json"), as_json)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.command("receitas")
@click.option(
    "--tipo",
    "tipo_receita",
    default="simples",
    type=click.Choice(
        [
            "simples",
            "antimicrobiano",
            "controle_especial_c1",
            "notificacao_b1_b2_azul",
            "notificacao_a_amarela",
            "retinoide_c2",
            "lista_c3",
            "lista_c5",
            "retencao_glp1",
            "farmacia_popular_geral",
            "farmacia_popular_anticoncepcional",
        ]
    ),
    show_default=True,
)
@click.option(
    "--data-emissao",
    default=None,
    help="Data ISO (AAAA-MM-DD) de emissão da receita (opcional).",
)
@click.option(
    "--dias",
    default=None,
    type=int,
    help="Dias corridos desde a emissão (opcional se --data-emissao for informada).",
)
@click.option(
    "--formato",
    "formato_receita",
    default="fisica",
    type=click.Choice(["fisica", "digital_icp_brasil", "digital_sem_icp_brasil"]),
    show_default=True,
)
@click.option("--outra-uf", is_flag=True, help="Uso da receita em UF diferente da emissão.")
@click.option(
    "--uso-prolongado",
    is_flag=True,
    help="Sinaliza tratamento prolongado (antimicrobiano) ou anticonvulsivante (C1).",
)
@click.option(
    "--data-referencia",
    default=None,
    help="Data ISO (AAAA-MM-DD) de referência opcional (padrão: hoje se --data-emissao informada).",
)
@click.option("--json", "as_json", is_flag=True)
def receitas_cmd(
    tipo_receita: str,
    data_emissao: str | None,
    dias: int | None,
    formato_receita: str,
    outra_uf: bool,
    uso_prolongado: bool,
    data_referencia: str | None,
    as_json: bool,
) -> None:
    """Valida receitas (RDC 471/2021, 344/98, RDC 11/2011, Lei 9.965/2000, GLP-1 e PFPB)."""
    payload: dict[str, Any] = {
        "tipo_receita": tipo_receita,
        "formato_receita": formato_receita,
        "uso_em_outra_uf": outra_uf,
        "uso_prolongado_ou_anticonvulsivante": uso_prolongado,
    }
    if data_emissao is not None:
        payload["data_emissao"] = data_emissao
    if dias is not None:
        payload["dias_desde_emissao"] = dias
    elif data_emissao is None:
        payload["dias_desde_emissao"] = 0
    try:
        ref_date: date | None
        if data_referencia is not None:
            ref_date = _parse_strict_iso_date_opt(data_referencia, "--data-referencia")
        elif data_emissao is not None:
            ref_date = date.today()
        else:
            ref_date = None
        inp = ValidarReceitaInput.model_validate(payload)
        res = validar_receita_administrativa(inp, reference_date=ref_date)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("lme-calendario")
@click.option(
    "--data-emissao",
    default=None,
    help="Data ISO (AAAA-MM-DD) de emissão do LME.",
)
@click.option(
    "--data-inicio-vigencia",
    default=None,
    help="Data ISO (AAAA-MM-DD) de início da vigência da autorização CEAF.",
)
@click.option("--pcdt-slug", default=None, help="Slug opcional do PCDT (ex.: asma).")
@click.option("--ics", "gerar_ics", is_flag=True, help="Gera arquivo .ics anônimo.")
@click.option("--json", "as_json", is_flag=True)
def lme_calendario_cmd(
    data_emissao: str | None,
    data_inicio_vigencia: str | None,
    pcdt_slug: str | None,
    gerar_ics: bool,
    as_json: bool,
) -> None:
    """Calcula prazos administrativos do LME/CEAF e exporta lembrete .ics anônimo."""
    payload: dict[str, Any] = {
        "pcdt_slug": pcdt_slug,
        "gerar_ics": gerar_ics,
    }
    if data_emissao is not None:
        payload["data_emissao_lme"] = data_emissao
    if data_inicio_vigencia is not None:
        payload["data_inicio_vigencia"] = data_inicio_vigencia
    try:
        inp = CalendarioLmeCeafInput.model_validate(payload)
        res = calcular_calendario_lme_ceaf(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if gerar_ics and not as_json and res.ics_conteudo:
        click.echo(res.ics_conteudo, nl=False)
        return
    _emit(res.model_dump(mode="json"), as_json)


@main.command("prontuario")
@click.option(
    "--perfil",
    default="proprio_paciente",
    type=click.Choice(
        [
            "proprio_paciente",
            "representante_legal",
            "familiar_paciente_falecido",
            "terceiro_sem_procuracao",
        ]
    ),
    show_default=True,
)
@click.option(
    "--tipo-servico",
    default="sus_publico",
    type=click.Choice(["sus_publico", "privado_clinica_hospital"]),
    show_default=True,
)
@click.option("--anos-ultimo-registro", default=0, type=int)
@click.option("--dias-desde-pedido", default=0, type=int)
@click.option("--recusa-ou-cobranca-abusiva", is_flag=True)
@click.option("--retencao-inadimplencia", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def prontuario_cmd(
    perfil: str,
    tipo_servico: str,
    anos_ultimo_registro: int,
    dias_desde_pedido: int,
    recusa_ou_cobranca_abusiva: bool,
    retencao_inadimplencia: bool,
    as_json: bool,
) -> None:
    """Avalia prontuário (Lei 13.787, LGPD art. 19, CFM 1.821, CEM 2.217 e Rec. CFM 3/2014)."""
    payload: dict[str, Any] = {
        "perfil_solicitante": perfil,
        "tipo_servico": tipo_servico,
        "anos_desde_ultimo_registro": anos_ultimo_registro,
        "dias_corridos_desde_pedido": dias_desde_pedido,
        "houve_recusa_ou_cobranca_abusiva": recusa_ou_cobranca_abusiva,
        "retencao_por_inadimplencia": retencao_inadimplencia,
    }
    try:
        inp = AcessoProntuarioInput.model_validate(payload)
        _emit(avaliar_acesso_prontuario(inp).model_dump(mode="json"), as_json)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.command("gestante-raps")
@click.option(
    "--modo",
    default="gestante_parto_neonatal",
    type=click.Choice(["gestante_parto_neonatal", "saude_mental_raps"]),
    show_default=True,
)
@click.option(
    "--etapa",
    default="vinculacao_maternidade",
    type=click.Choice(
        ["pre_natal", "vinculacao_maternidade", "parto_pos_parto", "triagem_neonatal"]
    ),
    show_default=True,
)
@click.option("--sem-maternidade-informada", is_flag=True)
@click.option("--recusa-vaga-ou-acompanhante", is_flag=True)
@click.option(
    "--publico-raps",
    default="adulto_geral",
    type=click.Choice(
        ["adulto_geral", "crianca_adolescente", "alcool_outras_drogas", "urgencia_crise"]
    ),
    show_default=True,
)
@click.option(
    "--modalidade-internacao",
    default="nenhuma_ambulatorial",
    type=click.Choice(["nenhuma_ambulatorial", "voluntaria", "involuntaria", "compulsoria"]),
    show_default=True,
)
@click.option("--horas-involuntaria", default=0, type=int)
@click.option("--comunicacao-mp-realizada", is_flag=True)
@click.option("--exigiu-encaminhamento-caps", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def gestante_raps_cmd(
    modo: str,
    etapa: str,
    sem_maternidade_informada: bool,
    recusa_vaga_ou_acompanhante: bool,
    publico_raps: str,
    modalidade_internacao: str,
    horas_involuntaria: int,
    comunicacao_mp_realizada: bool,
    exigiu_encaminhamento_caps: bool,
    as_json: bool,
) -> None:
    """Avalia gestante/neonatal (Leis 11.634/14.721/14.737/14.154, Rede Alyne) e RAPS."""
    payload: dict[str, Any] = {
        "modo": modo,
        "etapa_gestacao": etapa,
        "maternidade_vinculada_informada": not sem_maternidade_informada,
        "houve_recusa_vaga_ou_acompanhante": recusa_vaga_ou_acompanhante,
        "publico_raps": publico_raps,
        "modalidade_internacao": modalidade_internacao,
        "horas_desde_internacao_involuntaria": horas_involuntaria,
        "comunicacao_mp_realizada": comunicacao_mp_realizada,
        "unidade_exigiu_encaminhamento_caps": exigiu_encaminhamento_caps,
    }
    try:
        inp = AvaliarGestanteRapsInput.model_validate(payload)
        _emit(avaliar_gestante_e_raps(inp).model_dump(mode="json"), as_json)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@main.command("requerimento")
@click.option(
    "--modelo",
    required=True,
    type=click.Choice(
        [
            "negativa_escrita_rn623",
            "nip_ans",
            "copia_prontuario_lgpd",
            "falta_medicamento_sus",
            "solicitacao_tfd",
            "manutencao_plano_arts_30_31",
        ]
    ),
    help="Tipo de modelo administrativo com placeholders neutros.",
)
@click.option(
    "--sem-checklist",
    is_flag=True,
    help="Omitir a lista sugerida de anexos.",
)
@click.option("--json", "as_json", is_flag=True)
def requerimento_cmd(
    modelo: str,
    sem_checklist: bool,
    as_json: bool,
) -> None:
    """Gera modelo local de requerimento administrativo com placeholders (Zero-PII)."""
    payload: dict[str, Any] = {
        "tipo_modelo": modelo,
        "incluir_checklist_anexos": not sem_checklist,
    }
    try:
        inp = GerarRequerimentoInput.model_validate(payload)
        res = gerar_requerimento_administrativo(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not as_json:
        click.echo(res.texto_modelo)
        return
    _emit(res.model_dump(mode="json"), as_json)


@main.command("operadoras-ans")
@click.option("--consulta", required=True, help="Nome fantasia, razão social ou registro ANS.")
@click.option("--uf", default=None, help="Sigla da UF (opcional, ex.: SP).")
@click.option(
    "--situacao",
    default="todas",
    type=click.Choice(["todas", "ativa", "cancelada"]),
    show_default=True,
)
@click.option("--limite", default=10, type=int, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def operadoras_ans_cmd(
    consulta: str,
    uf: str | None,
    situacao: str,
    limite: int,
    as_json: bool,
) -> None:
    """Consulta offline operadoras ANS (CADOP, IDSS, IGR e resolutividade NIP)."""
    db = get_sqlite_path()
    payload: dict[str, Any] = {
        "consulta": consulta,
        "situacao": situacao,
        "limite": limite,
    }
    if uf is not None:
        payload["uf"] = uf
    try:
        inp = ConsultarOperadoraAnsInput.model_validate(payload)
        res = consultar_operadora_ans(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("cesta-medicamentos")
@click.option(
    "--itens-json",
    default=None,
    help=(
        "Lista JSON de itens: "
        "[{'consulta':'...','caixas_por_mes':1,'preco_referencia_pago_brl':'10.00'}]."
    ),
)
@click.option(
    "--item",
    "item_specs",
    multiple=True,
    help="Atalho repetível no formato 'consulta[:caixas[:preco_brl]]'.",
)
@click.option("--uf", required=True, help="Sigla da UF (maiúsculas, ex.: SP).")
@click.option(
    "--meses", default=12, type=int, show_default=True, help="Horizonte em meses (1..24)."
)
@click.option("--json", "as_json", is_flag=True)
def cesta_medicamentos_cmd(
    itens_json: str | None,
    item_specs: tuple[str, ...],
    uf: str,
    meses: int,
    as_json: bool,
) -> None:
    """Planeja cesta de medicamentos offline (SUS/PFPB/genéricos e projeção em centavos)."""
    if bool(itens_json) == bool(item_specs):
        raise click.ClickException("Informe exatamente uma opção: --itens-json OU --item.")
    itens_payload: list[dict[str, Any]] = []
    try:
        if itens_json is not None:
            parsed = json.loads(itens_json)
            if not isinstance(parsed, list):
                raise ValueError("--itens-json deve ser uma lista JSON.")
            itens_payload = parsed
        else:
            for spec in item_specs:
                parts = spec.split(":")
                if len(parts) > 3:
                    raise ValueError(
                        f"Formato inválido em --item '{spec}'. Use 'consulta[:caixas[:preco_brl]]'."
                    )
                entry: dict[str, Any] = {"consulta": parts[0], "caixas_por_mes": 1}
                if len(parts) >= 2 and parts[1].strip():
                    entry["caixas_por_mes"] = int(parts[1].strip())
                if len(parts) == 3 and parts[2].strip():
                    entry["preco_referencia_pago_brl"] = parts[2].strip()
                itens_payload.append(entry)
        inp = PlanejarCestaMedicamentosInput.model_validate(
            {
                "itens": itens_payload,
                "uf": uf,
                "meses_projecao": meses,
            }
        )
        db = get_sqlite_path()
        res = planejar_cesta_medicamentos(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError, json.JSONDecodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("importacao-pf")
@click.option(
    "--categoria",
    required=True,
    type=click.Choice(
        [
            "medicamento_sem_registro",
            "substancia_controlada_344",
            "derivado_cannabis_rdc660",
        ]
    ),
)
@click.option(
    "--modalidade",
    required=True,
    type=click.Choice(["remessa_expressa_ou_postal", "bagagem_acompanhada"]),
)
@click.option(
    "--valor-usd",
    default=None,
    help="Valor estimado em USD (ASCII estrito, ex.: '150.00' ou '10000,00').",
)
@click.option(
    "--destino",
    default="uso_proprio_ou_individual",
    type=click.Choice(["uso_proprio_ou_individual", "unidade_saude_pj"]),
    show_default=True,
)
@click.option("--sem-prescricao", is_flag=True, help="Indica ausência de prescrição médica válida.")
@click.option(
    "--autorizacao-anvisa",
    is_flag=True,
    help="Indica autorização prévia / cadastro gov.br ANVISA já emitido.",
)
@click.option(
    "--data-emissao-cannabis",
    default=None,
    help="Data de emissão da autorização RDC 660 (AAAA-MM-DD ou dd/mm/aaaa).",
)
@click.option(
    "--data-referencia",
    default=None,
    help=(
        "Data de referência explícita (AAAA-MM-DD ou dd/mm/aaaa; obrigatória com data de emissão)."
    ),
)
@click.option("--competencia", default=None, help="Competência normativa TOML (opcional).")
@click.option("--json", "as_json", is_flag=True)
def importacao_pf_cmd(
    categoria: str,
    modalidade: str,
    valor_usd: str | None,
    destino: str,
    sem_prescricao: bool,
    autorizacao_anvisa: bool,
    data_emissao_cannabis: str | None,
    data_referencia: str | None,
    competencia: str | None,
    as_json: bool,
) -> None:
    """Avalia regras regulatórias e aduaneiras de importação excepcional PF (RDC 81/488/660)."""
    payload: dict[str, Any] = {
        "categoria_produto": categoria,
        "modalidade_transporte": modalidade,
        "destino_uso": destino,
        "possui_prescricao_valida": not sem_prescricao,
        "possui_autorizacao_anvisa": autorizacao_anvisa,
    }
    if valor_usd is not None:
        payload["valor_estimado_usd"] = valor_usd
    if data_emissao_cannabis is not None:
        payload["data_emissao_autorizacao_cannabis"] = data_emissao_cannabis
    if data_referencia is not None:
        payload["data_referencia"] = data_referencia
    if competencia is not None:
        payload["competencia"] = competencia
    try:
        inp = AvaliarImportacaoPfInput.model_validate(payload)
        res = avaliar_importacao_excepcional_pf(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("opm-sigtap")
@click.option("--consulta", required=True, help="Termo ou código SIGTAP Grupo 07 (10 dígitos).")
@click.option(
    "--subgrupo",
    default="todos",
    type=click.Choice(["todos", "0701", "0702"]),
    show_default=True,
)
@click.option("--limite", default=15, type=int, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def opm_sigtap_cmd(
    consulta: str,
    subgrupo: str,
    limite: int,
    as_json: bool,
) -> None:
    """Consulta procedimentos do Grupo 07 SIGTAP (OPM) e roteiro CER/Oficina Ortopédica."""
    db = get_sqlite_path()
    try:
        inp = ConsultarOpmSigtapInput.model_validate(
            {
                "consulta": consulta,
                "subgrupo": subgrupo,
                "limite": limite,
            }
        )
        res = consultar_opm_sigtap(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("conitec-pcdts")
@click.option("--consulta", required=True, help="Condição, tecnologia, título ou portaria.")
@click.option(
    "--status",
    default="todos",
    type=click.Choice(
        ["todos", "incorporado", "nao_incorporado", "em_analise", "excluido", "vigente"]
    ),
    show_default=True,
)
@click.option(
    "--tipo-documento",
    default="todos",
    type=click.Choice(
        ["todos", "pcdt", "ddt", "protocolo_uso", "diretriz", "recomendacao_tecnologia"]
    ),
    show_default=True,
)
@click.option("--limite", default=15, type=int, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def conitec_pcdts_cmd(
    consulta: str,
    status: str,
    tipo_documento: str,
    limite: int,
    as_json: bool,
) -> None:
    """Consulta o índice oficial de PCDTs e recomendações CONITEC (metadados regulatórios)."""
    db = get_sqlite_path()
    try:
        inp = ConsultarConitecPcdtsInput.model_validate(
            {
                "consulta": consulta,
                "status": status,
                "tipo_documento": tipo_documento,
                "limite": limite,
            }
        )
        res = consultar_conitec_pcdts(inp, sqlite_path=db if db.exists() else None)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("filas-regulacao")
@click.option("--competencia", default=None, help="Competência normativa TOML (opcional).")
@click.option(
    "--tipo-demanda",
    required=True,
    type=click.Choice(
        [
            "consulta_especializada",
            "exame_diagnostico",
            "cirurgia_eletiva",
            "oncologia_suspeita_ou_confirmada",
        ]
    ),
)
@click.option(
    "--data-solicitacao",
    default=None,
    help="Data da solicitação na fila (YYYY-MM-DD ou DD/MM/AAAA).",
)
@click.option(
    "--data-protocolo",
    default=None,
    help="Data do protocolo LAI/OuvSUS (obrigatória se --canal != nenhum).",
)
@click.option(
    "--canal",
    default="nenhum",
    type=click.Choice(["nenhum", "lai_esic", "ouvsus_136"]),
    show_default=True,
)
@click.option("--prorrogado", is_flag=True, help="Indica prorrogação legal justificada.")
@click.option(
    "--data-referencia",
    required=True,
    help="Data de referência explícita (YYYY-MM-DD ou DD/MM/AAAA).",
)
@click.option("--json", "as_json", is_flag=True)
def filas_regulacao_cmd(
    competencia: str | None,
    tipo_demanda: str,
    data_solicitacao: str | None,
    data_protocolo: str | None,
    canal: str,
    prorrogado: bool,
    data_referencia: str,
    as_json: bool,
) -> None:
    """Avalia prazos de transparência em filas do SUS (LAI 20+10d, OuvSUS 30+30d e oncologia)."""
    payload: dict[str, Any] = {
        "tipo_demanda": tipo_demanda,
        "canal_pedido": canal,
        "houve_prorrogacao_justificada": prorrogado,
        "data_referencia": data_referencia,
    }
    if competencia is not None:
        payload["competencia"] = competencia
    if data_solicitacao is not None:
        payload["data_solicitacao_fila"] = data_solicitacao
    if data_protocolo is not None:
        payload["data_protocolo_pedido_info"] = data_protocolo
    try:
        inp = FilaRegulacaoSusInput.model_validate(payload)
        res = avaliar_fila_regulacao_sus(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


@main.command("doacao-sangue-medula")
@click.option("--competencia", default=None, help="Competência normativa TOML (opcional).")
@click.option(
    "--categoria",
    required=True,
    type=click.Choice(["masculino", "feminino"]),
    help="Categoria administrativa de intervalo (PRC 5/2017).",
)
@click.option("--idade", required=True, type=int, help="Idade em anos inteiros (0..120).")
@click.option("--ja-doou", is_flag=True, help="Indica se já doou sangue anteriormente.")
@click.option(
    "--data-ultima-doacao",
    default=None,
    help="Data da última doação (YYYY-MM-DD ou DD/MM/AAAA).",
)
@click.option("--doacoes-12m", default=0, type=int, show_default=True)
@click.option(
    "--vinculo",
    default="clt",
    type=click.Choice(["clt", "servidor_federal", "outro_regime"]),
    show_default=True,
)
@click.option("--redome", is_flag=True, help="Indica se já possui cadastro ativo no REDOME.")
@click.option(
    "--data-referencia",
    required=True,
    help="Data de referência explícita (YYYY-MM-DD ou DD/MM/AAAA).",
)
@click.option("--json", "as_json", is_flag=True)
def doacao_sangue_medula_cmd(
    competencia: str | None,
    categoria: str,
    idade: int,
    ja_doou: bool,
    data_ultima_doacao: str | None,
    doacoes_12m: int,
    vinculo: str,
    redome: bool,
    data_referencia: str,
    as_json: bool,
) -> None:
    """Consulta intervalos administrativos e direitos de doação de sangue e medula (REDOME)."""
    payload: dict[str, Any] = {
        "categoria_intervalo": categoria,
        "idade_anos": idade,
        "ja_doou_sangue_antes": ja_doou,
        "doacoes_sangue_ultimos_12_meses": doacoes_12m,
        "vinculo_trabalhista": vinculo,
        "ja_cadastrado_redome": redome,
        "data_referencia": data_referencia,
    }
    if competencia is not None:
        payload["competencia"] = competencia
    if data_ultima_doacao is not None:
        payload["data_ultima_doacao_sangue"] = data_ultima_doacao
    try:
        inp = DoacaoSangueMedulaInput.model_validate(payload)
        res = avaliar_direitos_doacao_sangue_medula(inp)
    except (ValidationError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    _emit(res.model_dump(mode="json"), as_json)


__all__ = ["main"]
