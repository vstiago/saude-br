"""Testes do ETL CNES/DataSUS (CSV, ZIP, deduplicação, tipo 40 CEO e shards por UF)."""

from __future__ import annotations

import gzip
import json
import sqlite3
import zipfile
from pathlib import Path

from etl.cnes.build import CATEGORY_CODES, build_cnes_artifacts
from etl.common import init_saude_sqlite_schema, sha256_file

_SAMPLE_CNES_CSV = (
    "CO_CNES;NO_FANTASIA;NO_RAZAO_SOCIAL;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;"
    "NO_MUNICIPIO;NO_BAIRRO;NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;"
    "ST_ATENDIMENTO_SUS;CO_MOTIVO_DESAB;NU_LATITUDE;NU_LONGITUDE\n"
    "1111111;UBS CENTRO;PREF SP;02;SP;355030;SAO PAULO;SE;RUA A;100;01001000;1133334444;"
    "S;;-23,55052;-46,63331\n"
    "1111111;UBS CENTRO DUPLICADA;PREF SP;02;SP;355030;SAO PAULO;SE;RUA A;100;01001000;"
    "1133334444;S;;-23,55052;-46,63331\n"
    "2222222;CEO MUNICIPAL;PREF TERESINA;40;PI;221100;TERESINA;CENTRO;AV B;200;64000000;"
    "8633334444;S;;-5,08921;-42,80160\n"
    "3333333;UPA DESATIVADA;PREF SP;73;SP;355030;SAO PAULO;LAPA;RUA C;10;05000000;"
    "1122223333;S;01;-23,52;-46,70\n"
    "4444444;CLINICA PRIVADA;PARTICULAR;02;SP;355030;SAO PAULO;JARDINS;RUA D;5;01400000;"
    "1199990000;N;;-23,56;-46,66\n"
)


def test_build_cnes_artifacts_zip_and_ceo_type_40(tmp_path: Path) -> None:
    zip_path = tmp_path / "cnes_estabelecimentos_csv.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("tbEstabelecimento.csv", _SAMPLE_CNES_CSV.encode("utf-8"))

    out_dir = tmp_path / "out"
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    manifest = build_cnes_artifacts(
        cnes_input=zip_path,
        output_dir=out_dir,
        snapshot_tag="data-saude-test",
        sqlite_conn=conn,
    )

    assert manifest["total_ufs"] == 27
    assert manifest["total_unidades"] == 2  # dedup + exclui desativada + exclui não-SUS
    assert manifest["ufs"]["SP"]["total_unidades"] == 1
    assert manifest["ufs"]["PI"]["total_unidades"] == 1

    pi_meta = manifest["ufs"]["PI"]
    pi_path = out_dir / "cnes" / pi_meta["filename"]
    assert sha256_file(pi_path) == pi_meta["sha256"]
    pi_shard = json.loads(gzip.decompress(pi_path.read_bytes()).decode("utf-8"))
    row = pi_shard["rows"][0]
    assert row[0] == "2222222"
    assert row[2] == CATEGORY_CODES["ceo"]
    assert row[3] == "40"
    assert pi_shard["municipios"][row[6]] == "TERESINA"
    assert "CEO" in pi_shard["tipos"][row[4]]

    assert conn.execute("SELECT COUNT(*) FROM cnes_estabelecimentos").fetchone()[0] == 2
    assert (
        conn.execute(
            "SELECT categoria FROM cnes_estabelecimentos WHERE co_cnes = '2222222'"
        ).fetchone()[0]
        == "ceo"
    )
    conn.close()


def test_cnes_noronha_and_missing_sus_col(tmp_path: Path) -> None:
    from etl.cnes.parse import parse_cnes_input

    csv_path = tmp_path / "cnes_noronha.csv"
    csv_path.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO;"
        "NU_LATITUDE;NU_LONGITUDE\n"
        "9000001;USF NORONHA;02;PE;260545;FERNANDO DE NORONHA;-3.8400;-32.4300\n"
        "9000002;FARMACIA PRIVADA;43;PE;260545;FERNANDO DE NORONHA;-3.8500;-32.4200\n",
        encoding="utf-8",
    )
    rows = list(parse_cnes_input(csv_path, sus_only=True))
    assert len(rows) == 1
    assert rows[0].co_cnes == "9000001"
    assert rows[0].longitude == -32.43


# --- WBS 10.2: nome do município via tabela IBGE (CSV oficial não traz NO_MUNICIPIO) ---

# Cabeçalho igual ao `cnes_estabelecimentos.csv` oficial (dez/2026): só CO_IBGE/CO_UF.
_OFFICIAL_HEADER = (
    'CO_CNES;"CO_UNIDADE";CO_UF;CO_IBGE;"NO_RAZAO_SOCIAL";"NO_FANTASIA";TP_UNIDADE;'
    '"CO_CEP";"NO_LOGRADOURO";"NU_ENDERECO";"NO_BAIRRO";"NU_TELEFONE";NU_LATITUDE;'
    'NU_LONGITUDE;"CO_MOTIVO_DESAB"\r\n'
)


def _official_row(cnes: str, ibge: str, uf_code: str, nome: str, tipo: str = "02") -> str:
    return (
        f'"{cnes}";"{ibge}{cnes}";"{uf_code}";"{ibge}";"PREFEITURA";"{nome}";"{tipo}";'
        f'"69900000";"RUA A";"10";"CENTRO";"(68)32230000";"-9.97";"-67.81";\r\n'
    )


def _write_official_zip(path: Path, rows: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "cnes_estabelecimentos.csv", (_OFFICIAL_HEADER + "".join(rows)).encode("latin-1")
        )
    return path


def test_ibge_table_loads_all_municipios() -> None:
    from etl.cnes.municipios import load_ibge_municipios

    table = load_ibge_municipios()
    assert len(table) == 5571
    assert table["530010"].nome == "Brasília"
    assert table["510183"].nome == "Boa Esperança do Norte"
    assert table["510183"].uf == "MT"
    assert table["261160"].nome == "Recife"
    assert table["120040"].nome == "Rio Branco"
    assert sum(1 for m in table.values() if m.uf == "SP") == 645


def test_build_resolves_municipio_from_ibge_table_on_official_layout(tmp_path: Path) -> None:
    from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes

    zip_path = _write_official_zip(
        tmp_path / "cnes_estabelecimentos_csv.zip",
        [
            _official_row("1000001", "261160", "26", "UBS BOA VIAGEM"),
            _official_row("1000002", "261160", "26", "UPA IMBIRIBEIRA", "73"),
            _official_row("1000003", "120040", "12", "UBS BOSQUE"),
            _official_row("1000004", "355030", "35", "UBS SÉ"),
        ],
    )
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    out_dir = tmp_path / "out"
    manifest = build_cnes_artifacts(
        cnes_input=zip_path, output_dir=out_dir, snapshot_tag="t", sqlite_conn=conn
    )
    assert manifest["total_unidades"] == 4
    assert manifest["municipios_resolvidos"] == 4
    assert manifest["municipios_resolvidos_tabela_ibge"] == 4
    assert manifest["municipios_sem_nome"] == 0
    assert manifest["ufs"]["PE"]["municipios_sem_nome"] == 0

    pe = json.loads(gzip.decompress((out_dir / "cnes" / "cnes-PE.json.gz").read_bytes()))
    assert pe["municipios"] == ["Recife"]  # deduplicado por UF
    assert {r[5] for r in pe["rows"]} == {"261160"}
    ac = json.loads(gzip.decompress((out_dir / "cnes" / "cnes-AC.json.gz").read_bytes()))
    assert ac["municipios"] == ["Rio Branco"]

    by_name = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PE", municipio="recife"), shard_data=pe
    )
    assert by_name.total_encontradas == 2
    assert {u.municipio for u in by_name.unidades} == {"Recife"}
    assert (
        buscar_unidades_sus_cnes(
            CnesUnidadesInput(uf="AC", municipio="Rio Branco"), shard_data=ac
        ).total_encontradas
        == 1
    )

    db_rows = dict(conn.execute("SELECT co_cnes, municipio FROM cnes_estabelecimentos"))
    assert db_rows == {
        "1000001": "Recife",
        "1000002": "Recife",
        "1000003": "Rio Branco",
        "1000004": "São Paulo",
    }
    conn.close()


def test_csv_municipio_name_has_priority_and_uf_mismatch_is_not_resolved(tmp_path: Path) -> None:
    from etl.cnes.parse import CnesMunicipioStats, parse_cnes_input

    csv_path = tmp_path / "cnes.csv"
    csv_path.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_IBGE;NO_MUNICIPIO\n"
        "9000001;UBS A;02;PE;261160;RECIFE (CSV)\n"
        "9000002;UBS B;02;PE;261160;\n"
        # Código de Recife (PE) numa linha de AC: não aceitar o nome de outra UF.
        "9000003;UBS C;02;AC;261160;\n",
        encoding="utf-8",
    )
    stats = CnesMunicipioStats()
    rows = {r.co_cnes: r for r in parse_cnes_input(csv_path, municipio_stats=stats)}
    assert rows["9000001"].municipio == "RECIFE (CSV)"
    assert rows["9000002"].municipio == "Recife"
    assert rows["9000003"].municipio == ""
    assert (stats.total, stats.nome_do_csv, stats.nome_da_tabela_ibge) == (3, 1, 1)
    assert (stats.sem_nome, stats.uf_divergente) == (1, 1)
    assert stats.sem_nome_por_uf == {"AC": 1}


def test_build_fails_when_municipio_resolution_below_threshold(tmp_path: Path) -> None:
    import pytest

    rows = [_official_row(f"{1000000 + i}", "261160", "26", f"UBS {i}") for i in range(199)]
    rows.append(_official_row("2000000", "269999", "26", "UBS CODIGO INEXISTENTE"))
    ok_zip = _write_official_zip(tmp_path / "ok.zip", rows)
    # 1/200 = 0,5% sem nome: no limite, passa.
    manifest = build_cnes_artifacts(cnes_input=ok_zip, output_dir=tmp_path / "ok", snapshot_tag="t")
    assert manifest["municipios_sem_nome"] == 1

    bad_zip = _write_official_zip(
        tmp_path / "bad.zip",
        [*rows, _official_row("2000001", "269998", "26", "UBS OUTRO CODIGO INEXISTENTE")],
    )
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    with pytest.raises(ValueError, match=r"abaixo do mínimo.*269999 \(1\)"):
        build_cnes_artifacts(
            cnes_input=bad_zip, output_dir=tmp_path / "bad", snapshot_tag="t", sqlite_conn=conn
        )
    # Falha antes de qualquer escrita: nem SQLite nem diretório/shards.
    assert conn.execute("SELECT COUNT(*) FROM cnes_estabelecimentos").fetchone()[0] == 0
    assert not (tmp_path / "bad" / "cnes").exists()
    conn.close()


def test_build_fails_when_an_uf_has_no_municipio_names(tmp_path: Path) -> None:
    import pytest

    rows = [_official_row(f"{1000000 + i}", "261160", "26", f"UBS {i}") for i in range(999)]
    # Uma única linha de AC com código desconhecido: 0,1% no total, mas 100% da UF.
    rows.append(_official_row("3000000", "129999", "12", "UBS AC SEM NOME"))
    zip_path = _write_official_zip(tmp_path / "uf.zip", rows)
    with pytest.raises(ValueError, match="100% das linhas sem município: AC"):
        build_cnes_artifacts(cnes_input=zip_path, output_dir=tmp_path / "out", snapshot_tag="t")


def test_update_ibge_municipios_script_validates_table() -> None:
    import pytest
    from etl.common import IBGE_UF_BY_PREFIX
    from scripts import update_ibge_municipios as upd

    assert upd.IBGE_UF_BY_PREFIX == IBGE_UF_BY_PREFIX
    assert sum(upd.EXPECTED_MUNICIPIOS_POR_UF.values()) == 5571
    rows = upd.check_csv(upd.DEFAULT_OUTPUT)
    assert len(rows) == 5571

    # Registro novo sem microrregião (caso Boa Esperança do Norte): UF pelo prefixo do código.
    records = [{"id": int(r[1]), "nome": r[2]} for r in rows]
    assert upd.build_rows(records) == rows
    with pytest.raises(ValueError, match="MT: 141"):
        upd.build_rows([r for r in records if r["id"] != 5101837])
    with pytest.raises(ValueError, match="UF divergente"):
        upd.build_rows(
            [
                *records[1:],
                {
                    "id": records[0]["id"],
                    "nome": "X",
                    "microrregiao": {"mesorregiao": {"UF": {"sigla": "SP"}}},
                },
            ]
        )
    with pytest.raises(ValueError, match="duplicado"):
        upd.build_rows([*records, records[0]])
    for bad_name in (
        "Re\x80cife",
        "Re\x9fcife",
        "Re\u200bcife",
        "Re\u202ecife",
        "Re\u2066cife",
        "\ufeffRecife",
    ):
        with pytest.raises(ValueError, match="caractere de controle"):
            upd.build_rows([*records[1:], {"id": records[0]["id"], "nome": bad_name}])


def test_update_ibge_municipios_fetch_records_rejects_unsafe_urls() -> None:
    import pytest
    from etl.common import LiveSourceError
    from scripts import update_ibge_municipios as upd

    for bad_url in (
        "http://servicodados.ibge.gov.br/api/v1/localidades/municipios",
        "file:///etc/passwd",
        "https://evil.example/api/v1/localidades/municipios",
        "https://www.gov.br/api/v1/localidades/municipios",
        "https://sub.servicodados.ibge.gov.br/api/v1/localidades/municipios",
        "https://127.0.0.1/api/v1/localidades/municipios",
    ):
        with pytest.raises(LiveSourceError):
            upd.fetch_records(bad_url)


def test_parse_ibge_municipios_rejects_non_ascii_formula_and_control() -> None:
    import pytest
    from etl.cnes.municipios import parse_ibge_municipios_csv

    header = "codigo_ibge6,codigo_ibge7,nome,uf\n"
    for bad_row in (
        "261160,261160X,Recife,PE\n",
        "٢٦١١٦٠,٢٦١١٦٠٦,Recife,PE\n",
        "261160,261160٦,Recife,PE\n",
        "261160,2611606,=CMD,PE\n",
        "261160,2611606, +SUM,PE\n",
        "261160,2611606,-1,PE\n",
        "261160,2611606,@foo,PE\n",
        "261160,2611606,Re\x07cife,PE\n",
        "261160,2611606,Re\x7fcife,PE\n",
        "261160,2611606,Re\x80cife,PE\n",
        "261160,2611606,Re\x9fcife,PE\n",
        "261160,2611606,Re\u200bcife,PE\n",
        "261160,2611606,Re\u202ecife,PE\n",
        "261160,2611606,Re\u2066cife,PE\n",
        "261160,2611606,\ufeffRecife,PE\n",
    ):
        with pytest.raises(ValueError):
            parse_ibge_municipios_csv(header + bad_row)


def test_update_ibge_municipios_atomic_write_input_cap_and_redirect(tmp_path: Path) -> None:
    import json
    import urllib.request

    import pytest
    from etl.common import LiveSourceError, _SafeAllowlistedRedirectHandler
    from scripts import update_ibge_municipios as upd

    rows = upd.check_csv(upd.DEFAULT_OUTPUT)
    out_csv = tmp_path / "nested" / "ibge_municipios.csv"
    in_json = tmp_path / "municipios.json"
    in_json.write_text(
        json.dumps([{"id": int(r[1]), "nome": r[2]} for r in rows], ensure_ascii=False),
        encoding="utf-8",
    )
    assert upd.main(["--input-json", str(in_json), "--output", str(out_csv)]) == 0
    assert out_csv.read_text(encoding="utf-8") == upd.render_csv(rows)
    assert not list(out_csv.parent.glob(".*.tmp"))

    big_json = tmp_path / "big.json"
    with pytest.raises(SystemExit, match="excede o limite"):
        big_json.write_bytes(b"[" + b" " * 32)
        upd._read_input_json_bounded(big_json, max_bytes=16)

    handler = _SafeAllowlistedRedirectHandler(
        allowed_host_suffixes=("servicodados.ibge.gov.br",),
        allow_http_hosts=frozenset(),
        exact_hosts=frozenset({"servicodados.ibge.gov.br"}),
    )
    req = urllib.request.Request("https://servicodados.ibge.gov.br/api/v1/localidades/municipios")
    with pytest.raises(LiveSourceError, match="allowlist exata"):
        handler.redirect_request(
            req,
            None,
            302,
            "Found",
            {},
            "https://sub.servicodados.ibge.gov.br/api/v1/localidades/municipios",
        )


def test_js_municipio_name_filter_on_generated_shard(tmp_path: Path) -> None:
    import gzip
    import json
    import shutil
    import subprocess

    import pytest

    if shutil.which("node") is None:
        pytest.skip("node não disponível")
    rows = [
        _official_row("1000001", "261160", "26", "UBS RECIFE CENTRO"),
        _official_row("1000002", "260410", "26", "UBS CARUARU NORTE"),
    ]
    zip_path = _write_official_zip(tmp_path / "cnes.zip", rows)
    build_cnes_artifacts(cnes_input=zip_path, output_dir=tmp_path / "out", snapshot_tag="t")
    shard_gz = (tmp_path / "out" / "cnes" / "cnes-PE.json.gz").read_bytes()
    shard = json.loads(gzip.decompress(shard_gz))
    script = r"""
import fs from "node:fs";
import { buscarUnidadesSusCnes } from "./web/js/cnes.js";
const shard = JSON.parse(fs.readFileSync(0, "utf8"));
const res = buscarUnidadesSusCnes({ uf: "PE", municipio: "caruaru", limite: 10 }, shard, {});
process.stdout.write(JSON.stringify(res.unidades.map((u) => [u.co_cnes, u.municipio])));
"""
    repo_root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        input=json.dumps(shard),
        text=True,
        capture_output=True,
        cwd=repo_root,
        check=True,
    )
    assert json.loads(proc.stdout) == [["1000002", "Caruaru"]]
