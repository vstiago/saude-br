"""CLI principal do saude-br (Click + saída `--json` determinística)."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import click

from saude_br import __version__
from saude_br.ans import (
    ConsultarRolAnsInput,
    ReajustePlanoSaudeInput,
    auditar_reajuste_plano_saude,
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
    ConsultarMedicamentoInput,
    auditar_preco_cmed,
    consultar_medicamento_unificado,
)
from saude_br.paciente import DireitosPacienteInput, avaliar_direitos_paciente
from saude_br.sus import (
    AcessoRenameFaltaSusInput,
    BuscarFarmaciasPfpbInput,
    ConsultarChecklistPcdtInput,
    FarmaciaPopularInput,
    avaliar_acesso_rename_e_falta_sus,
    avaliar_farmacia_popular,
    buscar_farmacias_credenciadas_pfpb,
    consultar_checklist_lme_pcdt,
)
from saude_br.vacinas import CalendarioVacinalInput, consultar_calendario_vacinal_pni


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
    click.echo(json.dumps(load_params(competencia).model_dump(mode="json"), indent=2))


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
    result = sync_catalog(tag=tag, base_url=base_url)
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
    res = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta=consulta, uf=uf, limite=limite),
        sqlite_path=db if db.exists() else None,
    )
    _emit(res.model_dump(mode="json"), as_json)


@main.command("cmed")
@click.argument("consulta")
@click.option("--preco", required=True, type=Decimal, help="Valor cobrado em R$.")
@click.option("--uf", default="SP", show_default=True)
@click.option("--teto", default=None, type=Decimal, help="Override opcional do teto CMED em R$.")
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
    _emit(res.model_dump(mode="json"), as_json)


@main.command("cnes")
@click.option("--uf", default=None)
@click.option("--ibge", default=None)
@click.option("--municipio", default=None)
@click.option("--categoria", default="todas")
@click.option("--limite", default=15, type=int)
@click.option("--json", "as_json", is_flag=True)
def cnes_cmd(
    uf: str | None,
    ibge: str | None,
    municipio: str | None,
    categoria: str,
    limite: int,
    as_json: bool,
) -> None:
    """Localiza unidades SUS (UBS, UPA, CAPS, CEO, Farmácia SUS) no catálogo offline CNES."""
    db = get_sqlite_path()
    inp = CnesUnidadesInput.model_validate(
        {
            "uf": uf,
            "codigo_ibge": ibge,
            "municipio": municipio,
            "categoria": categoria,
            "limite": limite,
        }
    )
    res = buscar_unidades_sus_cnes(inp, sqlite_path=db if db.exists() else None)
    _emit(res.model_dump(mode="json"), as_json)


@main.command("farmacia-popular")
@click.option("--tipo", default="medicamento_continuo")
@click.option("--indicacao", default="hipertensao")
@click.option("--dias-receita", default=15, type=int)
@click.option("--json", "as_json", is_flag=True)
def farmacia_popular_cmd(tipo: str, indicacao: str, dias_receita: int, as_json: bool) -> None:
    """Avalia gratuidade nos 41 itens do Programa Farmácia Popular."""
    inp = FarmaciaPopularInput.model_validate(
        {
            "tipo_solicitacao": tipo,
            "indicacao_clinica": indicacao,
            "dias_desde_emissao_receita": dias_receita,
        }
    )
    _emit(avaliar_farmacia_popular(inp).model_dump(mode="json"), as_json)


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
    inp = BuscarFarmaciasPfpbInput.model_validate(
        {
            "uf": uf,
            "municipio": municipio,
            "busca_nome": busca,
            "limite": limite,
        }
    )
    res = buscar_farmacias_credenciadas_pfpb(inp, sqlite_path=db if db.exists() else None)
    _emit(res.model_dump(mode="json"), as_json)


@main.command("rename-sus")
@click.option("--componente", default="nao_sei")
@click.option("--grupo-ceaf", default="nao_informado")
@click.option("--falta", is_flag=True)
@click.option("--custo-anual", default=Decimal("0"), type=Decimal)
@click.option("--json", "as_json", is_flag=True)
def rename_sus_cmd(
    componente: str,
    grupo_ceaf: str,
    falta: bool,
    custo_anual: Decimal,
    as_json: bool,
) -> None:
    """Roteia medicamento no SUS (CBAF/CESAF/CEAF) e escalonamento em falta (STF/OuvSUS)."""
    inp = AcessoRenameFaltaSusInput.model_validate(
        {
            "componente_suspeito": componente,
            "grupo_ceaf": grupo_ceaf,
            "houve_falta_ou_negativa": falta,
            "custo_anual_estimado": custo_anual,
        }
    )
    _emit(avaliar_acesso_rename_e_falta_sus(inp).model_dump(mode="json"), as_json)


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
    inp = ConsultarChecklistPcdtInput.model_validate(
        {
            "pcdt_slug": pcdt_slug,
            "consulta": consulta,
            "tipo_solicitacao": tipo_solicitacao,
        }
    )
    res = consultar_checklist_lme_pcdt(inp)
    if not as_json and res.checklists:
        click.echo("\n\n---\n\n".join(c.checklist_imprimivel_texto for c in res.checklists))
        return
    _emit(res.model_dump(mode="json"), as_json)


@main.command("ans-reajuste")
@click.option("--tipo-plano", default="individual_familiar")
@click.option("--periodo", default="2026-2027")
@click.option("--percentual", required=True, type=Decimal)
@click.option("--json", "as_json", is_flag=True)
def ans_reajuste_cmd(
    tipo_plano: str,
    periodo: str,
    percentual: Decimal,
    as_json: bool,
) -> None:
    """Audita reajuste anual de plano de saúde frente ao teto ANS."""
    inp = ReajustePlanoSaudeInput.model_validate(
        {
            "tipo_plano": tipo_plano,
            "periodo_referencia": periodo,
            "percentual_aplicado": percentual,
        }
    )
    _emit(auditar_reajuste_plano_saude(inp).model_dump(mode="json"), as_json)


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
    from pydantic import ValidationError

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
    except ValidationError as exc:
        raise click.ClickException(str(exc)) from exc
    res = consultar_rol_ans_tuss(inp, sqlite_path=db if db.exists() else None)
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
    inp = CalendarioVacinalInput.model_validate(
        {
            "grupo": grupo,
            "gerar_ics": gerar_ics,
            "ano_referencia": ano,
            "mes_referencia": mes,
        }
    )
    res = consultar_calendario_vacinal_pni(inp)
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
    inp = DireitosPacienteInput.model_validate(payload)
    _emit(avaliar_direitos_paciente(inp).model_dump(mode="json"), as_json)


__all__ = ["main"]
