# Changelog

Todas as mudanças notáveis do `saude-br` são documentadas neste arquivo.
O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [0.10.0] — 2027-01-02

### Adicionado / Melhorado
- **Unidades SUS — endereço completo, telefone e link de mapa (`#143`, PR `#148`):**
  - Adiciona `endereco_completo` e `link_mapa` (Zero-PII: apenas dados públicos do estabelecimento) com paridade byte a byte entre Python (`src/saude_br/cnes/engine.py`, `models.py`, tool MCP `buscar_unidades_sus_cnes`) e JS (`web/js/cnes.js`).
  - Atualiza `#unidades-sus` para tabela `Unidade · Endereço · Contato · Mapa · CNES` com container query (`@container (max-width: 719px)`) alternando para cartões em painel estreito/mobile, alvos de toque ≥ 44px, `rel="noopener noreferrer" referrerpolicy="no-referrer"`, normalização de telefone (sem `tel:` para ramais/separadores) e integração em "Copiar resumo" (`web/js/report.js`).
- **ETL CNES — resolução de município via tabela IBGE versionada (`#144`, PR `#149`):**
  - Adiciona `src/saude_br/data/ibge_municipios.csv` (5.571 municípios), `etl/cnes/municipios.py` e `scripts/update_ibge_municipios.py` (com `fetch_url_resilient`, HTTPS obrigatório e allowlist exata `servicodados.ibge.gov.br`).
  - Resolve `municipio` no `parse_cnes_input` via `CO_IBGE` (priorizado sobre `CO_MUNICIPIO_GESTOR`) com conferência de UF, registra estatísticas no manifesto e falha antes de escrever SQLite/shards quando > 0,5% das linhas ou qualquer UF fica 100% sem nome (validado em 81.420/81.420 = 100% no CSV oficial).
- **ETL CNES — auto-descoberta FTP de habilitações, schema real e guardas (`#145`, PR `#150`, PR `#155`):**
  - Adiciona `etl/cnes/habilitacoes.py` (`ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_AAAAMM.ZIP`, fallback `M → M-1 → M-2`, streaming com limite de 1 GiB e SHA-256 incremental), leitura multi-membro de `rlEstabSipac*` + `rlEstabServClass*` (ignorando `tb*`), suporte ao schema real (`COD_SUB_GRUPO_HABILITACAO`, `CMTP_FIM`, sentinelas `999999`/`99/9999`/`9999-99`, `MMYYYY`, `ST_ATIVO_SN`), `check_habilitacoes_quality` e `--auto-discover-cnes-habilitacoes` (default ativo em `.github/workflows/etl-saude-monthly.yml`).
- **Polimentos PWA/UX/a11y/segurança em Unidades SUS (`#152`, PR `#156`):**
  - Lista oficial ANATEL dos 67 DDDs em `isValidDdd`, suporte a `+55 0XX`, rejeição de placeholders repetidos e ramais com hífen em `formatTelefoneCnes`, validação estrita de `URL` em `formatCnesUnidadeResumo`/`safeCnesMapaUrl`, `aria-label` na tabela, espaços textuais em `tdUnidade`, KPI `"Nenhuma listada"`, aviso para snapshot sem municípios, impressão legível dos destinos de links e teste de `"Copiar resumo"` com 20 unidades.
- **Endurecimento ETL CNES, scripts e CI (`#153`, PR `#157`):**
  - `isascii() and isdigit()` em `cod6`/`cod7`, rejeição de controle/fórmulas CSV, escrita atômica e teto em `--input-json`, `exact_hosts` em redirects, mês `01..12` + `re.ASCII` + `Cc`/`Cf` + bloqueio de subdiretório relativo + `NamedTemporaryFile` no FTP, bloqueio de fallback `tb*` (Zero-PII), `_DecompressBudget` acumulado + razão `200:1`, filtro `CO_AMBULATORIAL_SUS`/`CO_HOSPITALAR_SUS` em `rlEstabServClass`, exclusão de `tp_unidade == "84"` do fallback `servico_habilitado`, `mkdir` pós-guardas, `cnes-manifest.json` atômico, `source_status.cnes_municipios`, log sanitizado, `verify_cnes_snapshot.py` estrito e encadeado em `publish_snapshot.sh`, e SHAs de 40 caracteres em `etl-saude-monthly.yml`.
- **Documentação, textos cidadãos e preparação `v0.10.0` (`Refs #146`, `Refs #154`, PR `#151`, PR `#158`):**
  - Atualiza card do Hub e `#panel-unidades-sus` (`web/index.html`) com endereço, telefone, mapa, precisão de coordenadas (5 casas CNES vs `0,01°` da consulta do usuário) e escopo de CRIE (`174/002`) e Hemocentro (`tipo 69` / `128/001`).
  - Documenta limitação FTP sem TLS e controles compensatórios em `etl/cnes/habilitacoes.py`, fontes IBGE/FTP CNES em `web/llms-full.txt` e variáveis de habilitações / `verify_cnes_snapshot.py` no `README.md`.
  - Bump coordenado para `0.10.0` (`pyproject.toml`, `uv.lock`, `__init__.py`, `catalog_store.py`, `server.json`, `web/llms-full.txt`, `README.md`) e Service Worker `saude-br-v0.10.0-1`.

## [0.9.2] — 2026-12-27

### Corrigido / Melhorado
- **Auto-descoberta SIGTAP OPM (`#101`, PR `#127`):**
  - Mantém HTTPS estrito em `etl/common.py`; adiciona `SIGTAP_ALLOWED_HTTP_HOSTS` restrito a `sigtap.datasus.gov.br` e `ftp2.datasus.gov.br`, ordenação HTTPS-first com fallback HTTP/80 e fallback FTP passivo oficial (`ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/TabelaUnificada_YYYYMM*.zip`) com limites de tamanho/streaming, escrita atômica e SHA-256.
- **Auto-descoberta CONITEC PCDTs (`#102`, PR `#128`):**
  - Adiciona `CONITEC_HTML_CATALOG_PAGES` (`/pcdt`, `/ddt`, `/protocolos-de-uso-pu`, `/diretrizes-brasileiras-db`), parser stdlib `HTMLParser` (`parse_conitec_html_table`) resiliente às variantes de marcação/datas do portal gov.br e fallback multi-página tolerante a erros/timeouts isolados de backend.
- **Workflow ETL mensal e script local (PR `#44`):**
  - Moderniza `.github/workflows/etl-saude-monthly.yml` (`anvisa_url`/`cmed_url` com fallback `vars.*`, `timeout-minutes: 25`, piso CNES `65000`, `BUILD_ARGS` condicional, `shopt -s nullglob` e correção do par `ans/rol-ans.json.gz`).
  - Adiciona `scripts/publish_snapshot.sh` (`100755`) com paridade completa de camadas (`v0.9.2`), precedência `FILE > URL > AUTO_DISCOVER` e propagação de `GH_REPO` para `scripts/prune_data_releases.py`.
- **Ecossistema, tipagem JS e Service Worker (`Refs #121`, PR `#129`):**
  - Sincroniza `ecobr-kit` para `v0.2.10` (`ecosystem.json` incluindo `campo-br`, `share-card.js`, `tokens.css`), incorpora anotações JSDoc/`jsconfig.json`/`tsc` no CI e adiciona `data-share-sub="true"` em `.ans-kpi-sub` e `kpi-box` + `data-share-*` em `.cesta-kpi-card` (`saude-br-v0.9.2-1`).

## [0.9.1] — 2026-12-25

### Corrigido / Melhorado
- **UX, Layout e Responsividade Mobile (`#118`, PR `#123`):**
  - `#cesta-medicamentos`: título formatado com `formatPctPtBr(res.resumo)` (`ICMS modal 18,0%` alinhado aos metadados) e linha 2 de `.form-grid.cesta-form-grid` alinhada pela base (`align-self: stretch`) mantendo `0px` de deslocamento ao abrir o autocomplete.
  - Hub e barra de emergência: telefones discáveis `<a href="tel:...">` (`192`, `193`, `188`, `136`, `0800 701 9656`), `white-space: nowrap` em `.hub-crisis-note a` (`CVV 188`), grade `.tool-directory-grid` explícita em 3 colunas (`821px–1095px`) e 2 colunas (`761px–820px`), alvos de toque de `36px` unificados até `959px`, chips `2×2` em `#oncologia-prazos` (`<= 480px`), máscaras laterais de rolagem mais nítidas e remoção do seletor morto `#panel-requerimentos .card-subtle:has(#result-requerimentos[hidden])`.
- **Edge Cases de Formulários, Relatórios e Catálogos Offline (`#119`, PR `#124`):**
  - `#requerimentos`: `buildPanelPlainTextSummary` preserva quebras de linha `\n` da minuta em `<pre class="req-template-text">` ao copiar o resumo.
  - `#medicamentos`: escopo unificado de `#panel-medicamentos` preserva `med-uf` no link compartilhável e reúne `#result-med-busca` + `#result-cmed-audit` no resumo; `#cmed-manual-details` expande automaticamente ao hidratar link com `cmed-teto`.
  - `#falta-sus`: parâmetro opcional `tipo_solicitacao` (`abertura` | `renovacao`) adicionado com paridade Python/MCP/JS/WebMCP, cards CEAF recolhidos em `<details>` quando `checklists.length > 1` e formatação completa de `prazos_legais` em `appendList`.
  - Planos ANS, Paciente, LME e catálogos offline: limpa `#ans-faixas-indice` ao alternar `RN 563 → CONSU 6`, esclarece `#ans-prazos-seg` com `#ans-prazos-seg-hint`, compara coparticipação × procedimento com `compareDecimalStrings` (BigInt em escala arbitrária), segura KPI em digitação parcial e avisa data futura em `#oncologia-prazos`, exibe validade de exames reativamente sem datas em `#calendario-lme`, só memoiza `absentManifests` em HTTP `404`/`410`, emite `#privacidade` em handoff estático de `falta-sus` com `pcdt_slug`, e exibe KPIs concisos em `#importacao-pf` (`RDC 660/2022`, `Port. 344 + RDC 81`, `RDC 81/2008`, `RDC 488/2021 (PJ)`).
- **Linguagem Cidadã, TOML e Acessibilidade (`#120`, PR `#125`):**
  - Remoção do marcador interno `(WBS 5.2)` em `src/saude_br/data/controlados_antimicrobianos.toml` (regeração de `web/data/params.json`).
  - `appendNormativeNote` delegando para `formatNormativeNoteText` (sem duplicação textual na nota do PL nº 5.875/2013).
  - Minutas exclusivas do SUS (`falta_medicamento_sus` e `solicitacao_tfd`) atualizadas com `[UNIDADE DE SAÚDE]` e `≥ 50 km` em paridade byte-a-byte Python ↔ JS.
  - `#vac-grupo` convertido para `<input type="hidden" aria-label="Público-alvo do calendário">` com `VALID_VAC_GRUPOS` e rótulo cidadão em resumos/PDF; kickers/descrições do Hub suavizados para `opm-sigtap` e `operadoras-ans`.
- **Testabilidade e Service Worker (`#121`, PR `#122`):**
  - Novo módulo puro `web/js/app-helpers.js` testado diretamente em Node (`validateCmedAuditAmounts`, `scrubLegacyRedirectFields`, `formatCnesResumoUi`, `compareDecimalStrings`, `formatNormativeNoteText`) e precacheado no Service Worker `saude-br-v0.9.1-1`.
  - Otimização de `test_build_site_copies_sigtap_and_conitec_tolerantly` (mock de `generate_og_cards`, mantendo a validação real dos 33 OG PNGs em `test_build_site_seo_social_cards_and_jsonld`).

## [0.9.0] — 2026-12-23

### Adicionado
- **Hub de 5 Categorias (32 ferramentas), Triagem Orientada à Dor & SEO Estático (`WBS 9.7`, `#110`):**
  - Reorganização do Hub, `#quick-calc-select`, diretório de rodapé, `web/js/catalog.js` e `MODULE_SPECS` em 5 categorias balanceadas (`8/7/6/6/5`): **Medicamentos & Farmácia (8)**, **Rede SUS & Prevenção (7)**, **Planos ANS: Cobertura & Preços (6)**, **Planos ANS: Contrato & Emergências (6)** e **Direitos do Paciente & Ouvidoria (5)**.
  - Substituição dos 3 atalhos genéricos por **6 atalhos de triagem rápida orientada à situação** com tags de ferramentas, `aria-pressed`, filtragem por `triageGroups` e grade responsiva (`3×2` desktop / `2×3` tablet / `1` coluna mobile).
  - Service Worker atualizado para `saude-br-v0.9.0-hub1` preservando todos os `SHARD_CACHES` e `./vendor/ecobr/compare-core.js`, `sitemap.xml` regenerado para `2026-12-23` e bump coordenado para `0.9.0` (`pyproject.toml`, `uv.lock`, `__init__.py`, `catalog_store.py`, `server.json`, `llms-full.txt`, `README.md`).
- **Shell Reativo `.split-grid` & Barra de Sessão em Memória (`WBS 9.2`):** layout responsivo `.split-grid` / `.result-sheet` / `.preset-row`, chrome mobile compacto, `data-show-when`, máscara `dd/mm/aaaa` (zero `<input type="date">`), `session-sync-bar` estritamente em memória (`Map` adapter, zero `localStorage`/`sessionStorage`) e bloqueio `data-no-persist="true"` em campos clínicos/termos de busca.
- **Desmembramento e Modernização Completa das 32 Rotas (`WBS 9.3`–`WBS 9.6`):**
  - **Medicamentos (`WBS 9.3`):** busca + auditoria CMED unificadas, divulgação progressiva na Farmácia Popular, RENAME/Falta SUS + checklist LME/PCDT unificados (impressão isolada) e cesta em memória com autocomplete WAI-ARIA 1.2.
  - **Planos ANS (`WBS 9.4`):** grade de 10/7 faixas etárias em `plano-saude`, Rol TUSS sob demanda + ADI 7.265 em `prazos-rol-ans` e desmembramento de 3 rotas legadas em 8 rotas focadas (`24 → 29`) cobertas por `LEGACY_HASH_MAP`.
  - **Paciente, Gestante, RAPS, LME, Requerimentos e Filas (`WBS 9.5`):** desmembramento de 3 rotas legadas em 6 rotas focadas (`29 → 32`) — `oncologia-prazos`, `direito-acompanhante`, `acesso-prontuario`, `calendario-lme`, `gestante-neonatal` e `saude-mental-raps` — além de modernização de `requerimentos` e `filas-regulacao`.
  - **10 Ferramentas Mantidas & `compare-core.js` (`WBS 9.6`):** modernização de 6 calculadores puros (`validador-receitas`, `importacao-pf`, `vacinas`, `tfd-sus`, `doacao-sangue-medula`, `carencias-portabilidade-ans`) e 4 catálogos (`unidades-sus`, `conitec-pcdts`, `opm-sigtap`, `operadoras-ans`) com comparador local via `vendor/ecobr/compare-core.js`.

### Corrigido / Melhorado
- **Correções P0, ADI 7.265 e Privacidade (`WBS 9.1`):** controles completos RN 566/ADI 7.265 em `prazos-rol-ans`, carregamento lazy de manifestos no boot, remoção de jargão técnico da UI, impressão limpa em `requerimentos` e saneamento de chaves clínicas em links compartilháveis.
- **Polimento pós-revisão:** concordância de gênero em `cnesResumoUi` (`"a base da UF"`) e largura total (`field-full`) em `#ans-modo` (`carencias-portabilidade-ans`).
- Paridade `30/30` de schema MCP ↔ WebMCP preservada em todas as 30 ferramentas `readOnlyHint=True`.

## [0.8.0] — 2026-12-23

### Adicionado
- **Validador de Receitas C3, C5 e GLP-1 & Monitoramento Normativo (`WBS 8.3`, `#93`):** suporte completo em TOML (`2026-10.toml` / `2027-01.toml`), Python, JS, CLI, MCP e WebMCP para **`lista_c3`** (Talidomida — 20 dias, unidade pública SUS, RDC ANVISA nº 11/2011), **`lista_c5`** (Anabolizantes — 30 dias e `guarda_farmacia_anos = 5`, Lei nº 9.965/2000) e **`retencao_glp1`** (5 agonistas GLP-1 sem exenatida — 90 dias, RDC nº 973/2025 e IN ANVISA nº 360/2025), além de `nota_fiscalizacao_ans` (**RN ANS nº 659/2025**) e `nota_monitoramento_normativo` com prefixos explícitos de não vigência (`[consulta_publica_nao_vigente]`, `[projeto_de_lei_em_tramitacao]`, `[em_transicao]`).
- **Conectores Live ETL & Códigos Oficiais CNES (`WBS 8.4`, `#94`):** códigos oficiais de serviço CNES para hemocentro (`128/001`) e CRIE (`174/002`), `LiveSourceError`, allowlist HTTPS/redirect com proteção SSRF, HTMLParser para descoberta live ancorada por filename, ordenação numérica de versões, proteções contra ZIP bomb e auto-descoberta opcional fail-closed para SIGTAP OPM e CONITEC PCDTs em `etl/build_all.py` e `.github/workflows/etl-saude-monthly.yml`.
- **Refinamentos de UX no PWA & Release `v0.8.0` (`WBS 8.5`, `#95`):**
  - Opções `lista_c3`, `lista_c5` e `retencao_glp1` em `#rec-tipo` com exibição de `guarda_farmacia_anos`.
  - Campo opcional `medicamento_ou_tecnologia` em `#form-falta-sus` integrado a `avaliarAcessoRenameEFaltaSus` para cruzamento com CONITEC/PCDTs (links verificados com `isSafeGovBrHttpsUrl`).
  - Categorias `pronto_socorro` e `unidade_mista` em `#cnes-categoria`.
  - Destaque explícito de competências distintas (`competencia_igr` vs `competencia_nip`) e exibição de `nota_fiscalizacao_ans` em painéis ANS.
  - Aviso acessível (`role="status"`) de confirmação de sal em buscas ambíguas de medicamentos (busca unificada e cesta com `outros_principios_encontrados`).
  - Exibição acessível (`role="note"`) de `nota_monitoramento_normativo` em Importação PF, Prontuário e OPM SIGTAP preservando prefixos de status.
  - Service Worker atualizado para `saude-br-v0.8.0-hub1` preservando todos os `SHARD_CACHES`.

### Corrigido / Melhorado
- **Hardening de segurança, Zero-PII & CLI (`WBS 8.1`, `#91`):** regex de telefone reforçada após DDD, `_DecimalParamType` estrito (`click.ParamType[Decimal]`), validação de `--tag` em `data sync`, conversão uniforme de erros para `ClickException`, hardening de `parseBrDecimal` e `validateSafeDataBaseUrl`, e leitura única de `canais_emergencia`.
- **Paridade 30/30 de schema MCP ↔ WebMCP (`WBS 8.2`, `#92`):** enums completos, limites alinhados, `additionalProperties: false`, formatos ISO de data e validação estrita de `anos_no_plano_origem` e `tipo_solicitacao` (PFPB) cobertos por `test_webmcp_30_tools_schema_parity`.

## [0.7.0] — 2026-12-23

### Adicionado
- **Habilitações CNES (`WBS 7.1`, `#67`):** bitmask de 4 bits (`CACON/UNACON` códigos `1706–1713`, `CER` códigos `2208–2211` incluindo Oficina Ortopédica, `Hemocentro` tipo `69`, `CRIE`) restrita a colunas canônicas `DS_*` / códigos numéricos (nunca `NO_FANTASIA`), com filtro `habilitacao` na CLI (`cnes --habilitacao`), MCP, WebMCP e PWA.
- **OPM SIGTAP Grupo 07 (`WBS 7.2`, `#68`):** pipeline ETL streaming (`etl/sigtap/opm.py`) com layout posicional DataSUS e CSV, orçamento gzip < 250 KB, valores em centavos inteiros exatos (SA/SH/SP de referência federal) e motor Python ↔ JS (`consultar_opm_sigtap` / `consultarOpmSigtap`) com roteiro CER/Oficina Ortopédica e atenção a ostomias.
- **Índice CONITEC e PCDTs (`WBS 7.3`, `#69`):** pipeline ETL streaming (`etl/conitec/pcdts.py`) com validação estrita `https://` `gov.br`, orçamento gzip < 250 KB, motor Python ↔ JS (`consultar_conitec_pcdts` / `consultarConitecPcdts`) e cruzamento opcional em `avaliar_acesso_rename_e_falta_sus`.
- **Filas de Regulação SUS e Doação de Sangue & Medula (`WBS 7.4`, `#70`):** seções TOML `[filas_regulacao]` e `[doacao_sangue_medula]` em `2026-10.toml` e `2027-01.toml`, motores Python ↔ JS (`avaliar_fila_regulacao_sus` / `avaliarFilaRegulacaoSus` com prazos LAI `20+10d`, OuvSUS 136 `30+30d`, PMAE e oncologia `30/60d`; e `avaliar_direitos_doacao_sangue_medula` / `avaliarDireitosDoacaoSangueMedula` com PRC GM/MS nº 5/2017, transição Portaria GM/MS nº 11.685/2026, CLT art. 473 IV, Lei nº 8.112/1990 art. 97 I, REDOME, Lei nº 13.656/2018, nota STF ADI 5.543 e **zero triagem clínica**).
- **Consolidação ETL Mensal, PWA/SW, 30 Tools MCP/WebMCP & SEO 24 Rotas (`WBS 7.5`, `#71`):**
  - Integração opcional de habilitações CNES, SIGTAP OPM e CONITEC PCDTs em `etl/build_all.py`, `.github/workflows/etl-saude-monthly.yml` e cópia tolerante em `.github/workflows/pages.yml` (`--sigtap-dir`, `--conitec-dir`).
  - Service Worker atualizado para `saude-br-v0.7.0-hub1` preservando `saude-br-sigtap-opm-v1` e `saude-br-conitec-pcdts-v1` em `SHARD_CACHES` e `bypassPathPrefixes`.
  - **30 ferramentas `readOnlyHint=True`** em MCP e WebMCP com paridade 1:1 de schema/enums/required, novos comandos CLI (`opm-sigtap`, `conitec-pcdts`, `filas-regulacao`, `doacao-sangue-medula`), **24 rotas estáticas SEO** (`/opm-sigtap/`, `/conitec-pcdts/`, `/filas-regulacao/`, `/doacao-sangue-medula/`) e links contextuais (`OPM → CER`, `Falta SUS → CONITEC`, `Vacinas → CRIE`, `Oncologia/Filas → CACON/UNACON`, `Doação → Hemocentros`).

## [0.6.0] — 2026-12-23

### Adicionado
- **Operadoras ANS — CADOP, IDSS, IGR e TR/NIP (`WBS 6.1`, `#63`):** pipeline ETL streaming (`etl/ans/operadoras.py`) gerando `ans/operadoras-ans.json.gz`, manifesto SHA-256 e tabela SQLite `ans_operadoras`, motor Python ↔ JS (`consultar_operadora_ans` / `consultarOperadoraAns`) mantendo `competencia_igr` e `competencia_nip` estritamente separados, escala IGR por 100 mil beneficiários e aviso não comercial.
- **Planejador de Cesta de Medicamentos (`WBS 6.2`, `#64`):** motor determinístico em centavos inteiros Python ↔ JS (`planejar_cesta_medicamentos` / `planejarCestaMedicamentos`) para até 25 itens por UF, roteiro gratuito SUS/PFPB/genéricos, detecção de ambiguidade de sal (`outros_principios_encontrados`), aviso de não substituição e estado PWA estritamente em memória (zero `localStorage`).
- **Controlados, Antimicrobianos e GLP-1 (`WBS 6.3`, `#65`, PR #84):** catálogo TOML versionado (`controlados_antimicrobianos.toml`), flags 15-bit em `meds/`, tabela SQLite `anvisa_controlados`, `classificacao_receita` em `consultar_medicamento_unificado` com `versao_lista_regulatoria` e link contextual para `/validador-receitas/`, além de follow-ups da revisão (`nome e endereço do paciente` em `lista_c5` conforme Lei nº 9.965/2000 e validação densa em `validateControladosTable`).
- **Importação Excepcional PF, ETL Mensal & Integração `v0.6.0` (`WBS 6.4`, `#66`):**
  - Seção `[importacao_pf]` em `2026-10.toml` e `2027-01.toml` (`validade_autorizacao_cannabis_anos = 2`, `limite_aliquota_zero_ii_usd = 10000`) exportada em `web/data/params.json`.
  - Motor Python ↔ JS (`avaliar_importacao_excepcional_pf` / `avaliarImportacaoExcepcionalPf`) cobrindo **RDC ANVISA nº 81/2008 Cap. XII** (com nota sobre **CP nº 1.439/2026** como proposta não vigente), redirecionamento PJ (**RDC nº 488/2021**), **Portaria SVS/MS nº 344/1998**, **RDC nº 660/2022** (arts. 5º § 3º e 8º, regra bissexto `29/02 → 28/02`, vedação a planta *in natura*/flores), remessa postal/expressa (alíquota 0% de II até US\$ 10.000, ICMS/courier, **Fala.BR**) e bagagem acompanhada (**IN RFB nº 1.059/2010**).
  - Orquestração opcional de Operadoras ANS em `etl/build_all.py`, publicação em `.github/workflows/etl-saude-monthly.yml` e cópia tolerante em `.github/workflows/pages.yml` (`--ans-dir`).
  - Integração completa: CLI (`operadoras-ans`, `cesta-medicamentos`, `importacao-pf`), **26 ferramentas MCP e WebMCP `readOnlyHint=True`** com paridade 1:1 de schema e **20 rotas estáticas SEO** no PWA (`/operadoras-ans/`, `/cesta-medicamentos/`, `/importacao-pf/`).

## [0.5.0] — 2026-12-22

### Adicionado
- **TFD — Tratamento Fora de Domicílio no SUS (`#58`, PR #77):** avaliação objetiva de elegibilidade (`>= 50 km`, exclusão de deslocamento em mesma região metropolitana via `deslocamento_regiao_metropolitana`, esgotamento de meios na origem, rede pública/conveniada SUS, acompanhante e bate-volta), citações oficiais da **PRC SAES/MS nº 1/2022, Cap. II, arts. 135, 138 e 142** (origem: Portaria SAS/MS nº 55/1999), nota de transição da **Lei nº 15.390/2026** (vigência em 16/04/2027) e encaminhamento alternativo ao Transporte Sanitário Eletivo (**Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021**).
- **Validador administrativo de receitas e controlados (`#59`, PR #78):** regras de validade, retenção, assinatura ICP-Brasil e limites de tratamento para receitas simples, antimicrobianos (**RDC ANVISA nº 471/2021, arts. 6º e 9º**), Lista C1 (**Portaria SVS/MS nº 344/1998, arts. 52 § 1º e 59**), Lista A (arts. 41 e 43), Lista B1/B2 (arts. 45 e 46; B2 até 30 dias pela **RDC ANVISA nº 58/2007**, redação **RDC nº 689/2022**), retinoides C2 (art. 50, parâmetro próprio `max_dias_tratamento_retinoide_c2`), Farmácia Popular (PFPB) e validade nacional (**Lei nº 13.732/2018** e **Lei nº 14.063/2020, arts. 13–15**).
- **Calendário de renovação LME/CEAF (`.ics` Zero-PII) e acesso ao prontuário médico (`#60`, PR #79):** exportação determinística RFC 5545 em UTF-8 (sem dados pessoais) com parâmetros dinâmicos de vigência/protocolo, e auditoria de guarda mínima e prazos de resposta do prontuário (**Lei nº 13.787/2018, art. 6º**, **LGPD art. 19, I e II**, **Resolução CFM nº 1.821/2007, arts. 7º e 8º**, **CEM Res. CFM nº 2.217/2018, arts. 88 e 89** e **Recomendação CFM nº 3/2014** para acesso pós-óbito).
- **Direitos da gestante, parto, triagem neonatal e roteador RAPS (`#61`, PR #80):** cobertura normativa de pré-natal, vinculação à maternidade (**Lei nº 11.634/2007** e **Rede Alyne / Portaria GM/MS nº 5.350/2024**), acompanhamento (**Lei nº 11.108/2005**, **Portaria MS nº 2.418/2005** e **Lei nº 14.737/2023, art. 19-J §§ 1º–5º**), assistência psicológica (**Lei nº 14.721/2023**), triagem neonatal (**Lei nº 14.154/2021, art. 10 §§ 1º–4º**, **Portaria SCTIE/MS nº 20/2014** e Diretrizes MS) e saúde mental (**PRC GM/MS nº 3/2017, Anexo V**, **Lei nº 10.216/2001, arts. 4º, 6º, 7º, 8º §§ 1º–2º e 9º**, parâmetro `[gestante_raps].prazo_comunicacao_mp_horas = 72`).
- **Gerador local de requerimentos administrativos Zero-PII e integração `v0.5.0` (`#62`, PR #81):** 6 modelos com placeholders (negativa RN 623, NIP ANS, cópia de prontuário LGPD, falta de medicamento SUS, solicitação TFD e manutenção arts. 30–31), totalizando **17 rotas estáticas PWA** e **23 ferramentas MCP/WebMCP `readOnlyHint=True`**, com CLI (`tfd --regiao-metropolitana`, `receitas --data-referencia`, `lme`, `prontuario`, `gestante`, `raps`, `requerimento`).

### Corrigido / Melhorado
- **Validação estrita e paridade Python ↔ JS:** `StrictBool`/`StrictInt`, gramática decimal ASCII única (`Decimal` × `BigInt`), datas ISO estritas (`1900..9998`), checagem obrigatória de `data_emissao` × `data_referencia`/hoje em CLI, MCP, WebMCP e UI, validação estrita de `paramsBundle` (`Object.hasOwn`, `Reflect.ownKeys`, `-0`), `validity.badInput` na UI e **944 passed, 1 skipped** (`mypy --strict` em 89 arquivos).

## [0.4.0] — 2026-12-22

### Adicionado
- **Auditor de reajuste por faixa etária ANS (`#53`, PR #72):** validação exata em centavos das 10 faixas (**RN ANS nº 563/2022**), regra dos 6× entre 1ª e 10ª faixa e proporção das 3 últimas faixas (com divisão inteira exata contra erro de arredondamento), além de alerta 60+ (**Lei nº 10.741/2003, art. 15, § 3º**).
- **Manutenção de plano para demitidos/aposentados e rescisão (`#54`, PR #73):** prazos de permanência (**Lei nº 9.656/1998, arts. 30 e 31** e **RN ANS nº 488/2022**), cancelamento a pedido (**RN ANS nº 561/2022**) e notificação de inadimplência (**RN ANS nº 593/2023**, 60 dias).
- **RN e urgência/emergência em carência (`#55`, PR #74):** cobertura de recém-nascido (30 dias, isenção de carência), complicação gestacional e atendimento de urgência/emergência nas primeiras 12h (**Lei nº 9.656/1998, arts. 12 e 35-C**, **Resolução CONSU nº 13/1998** e **STJ Súmula nº 597**).
- **Reembolso e descredenciamento hospitalar (`#56`, PR #75):** prazos de reembolso por indisponibilidade (**RN ANS nº 566/2022**), comunicação prévia de 30 dias em substituição de rede hospitalar e portabilidade especial (**Lei nº 9.656/1998, art. 17** e **RN ANS nº 585/2023**).
- **Integração e release `v0.4.0` (`#57`, PR #76):** 12 módulos no PWA e **17 ferramentas MCP/WebMCP `readOnlyHint=True`**.

## [0.3.0] — 2026-12-21

### Adicionado
- **Checklists documentais de LME e exames por PCDT (`#21`, PR #33):** catálogo TOML versionado com 12 protocolos de maior demanda no CEAF e portarias oficiais verificadas até 2026 (estritamente administrativo/burocrático), busca sem acento, abertura e renovação, texto imprimível determinístico, tool `consultar_checklist_lme_pcdt` (MCP/WebMCP), comando CLI `saude-br pcdt`, vínculo opcional `pcdt_slug` em `avaliar_acesso_rename_e_falta_sus` e seção offline no PWA (`/falta-sus/`).
- **Índice offline do Rol de Procedimentos ANS — TUSS/DUT (`#20`, PR #34):** pipeline ETL CSV/XLSX (`etl/ans/`, integração opcional em `etl/build_all.py`), suporte a TUSS Tabela 22, empacotamento compacto `ans/rol-ans.json.gz` + manifesto SHA-256 + tabela SQLite `rol_ans` (com `versao_rol` em `meta`), loader `loadRolAns` com regex estrita de filename e `CacheStorage`, tool `consultar_rol_ans_tuss` (MCP/WebMCP), comando CLI `saude-br rol-ans`, integração com `avaliar_prazos_e_cobertura_ans` (DUT e encaminhamento extra-rol ADI 7.265 / Lei nº 14.454/2022) e seção offline no PWA (`/plano-saude/`).

### Corrigido / Melhorado
- **Total de 13 ferramentas `readOnlyHint=True`** unificadas em MCP, WebMCP, CLI, `llms.txt` e `llms-full.txt`.
- **Impressão limpa (`@media print`):** painéis ocultos permanecem ocultos ao usar o botão **Imprimir checklist**.
- **Paridade Python ↔ JS reforçada:** ASCII-fold consistente com o ETL (`_fold_ans` / `foldAnsText`), `direitos` e `ressalvas` espelhados na verificação do Rol ANS e validações de borda ampliadas.

## [0.2.0] — 2026-12-21

### Adicionado
- **Direitos do Paciente (`#16`, PR #29):** cálculo dos prazos legais da Oncologia (30 dias diagnóstico / 60 dias tratamento) e verificação do direito a acompanhante (Lei nº 14.737/2023, parto/Lei nº 11.108/2005, ECA, Estatuto da Pessoa Idosa e LBI).
- **Farmácias Credenciadas PFPB (`#17`, PR #31):** pipeline ETL, shards por UF com verificação SHA-256, tool `buscar_farmacias_credenciadas_pfpb` (MCP/WebMCP/CLI) e seção offline no PWA.
- **Integração ao Ecossistema Aberto BR (`#18`):** registro de `saude-br` no `ecobr-kit@v0.2.2` (`ecosystem.json`), entrada no hub `vstiago.github.io` (PR #12) e ressincronização de `web/vendor/ecobr`.
- **Integração bidirecional com `direitos-br` (`#19`):** `sister-callout` no `direitos-br` (PR #68), bloco de links profundos contextuais no painel de Direitos do Paciente (`ir-doenca-grave`, `incapacidade`, `inss`, `fgts-saque-aniversario`, `passe-livre-pcd`) e recomendações nos prompts MCP.

### Corrigido / Melhorado
- **Resiliência do ETL (PR #30):** retry com backoff exponencial e respeito a `Retry-After` em `etl/common.py`.
- **Linguagem cidadã:** remoção do jargão `"Zero-PII"` das saídas `.ics` do PNI (`PRODID` e `DESCRIPTION`) e do campo `precisao_coordenadas` do CNES (mantendo paridade Python↔JS).

## [0.1.0] — 2026-12-20

### Adicionado
- **Fundação & Zero-PII (`#1`–`#3`):** scaffold `uv`, licença MIT, CI, `StrictZeroPIIModel` (Pydantic v2 `extra="forbid"`), aritmética exata `Decimal`/centavos, canais de emergência (`192`, `193`, `188`, `136`, `0800 701 9656`), tabelas TOML versionadas (`ICMS/UF 2026`, `Farmácia Popular 41 itens`, `PNI 2026`, `ANS 2026-2027`) e exportador `web/data/params.json`.
- **Pipelines ETL (`#4`–`#6`):** ingestão ANVISA + CMED (`TA_PRECO_MEDICAMENTO.csv`, com override opcional `--cmed-xls`) + RENAME + PFPB (índice global + 27 shards), CNES/DataSUS (incl. tipo `40` CEO, 27 shards UF), builder unificado com manifestos SHA-256, workflow mensal e poda de releases antigas.
- **Motores de Domínio Python + JS (`#7`–`#11`):**
  - Medicamentos em 1 busca & auditoria de preço teto CMED (PMC/PMVG por UF/ICMS);
  - Localizador offline CNES com quantização de coordenadas em `0,01°` e alerta CVV 188 para CAPS;
  - Farmácia Popular (41 itens gratuitos, Dignidade Menstrual, validade 180/365d, procuração) e roteamento RENAME/CEAF/LME/Falta SUS (Oncologia 30/60d e STF Temas 1.234/6/500);
  - Auditoria ANS completa (teto `5,11%` 2026–2027, RN 563 / Tema 1.016 STJ / vedação 60+, RN 566/623, ADI 7.265 e portabilidade RN 438/585);
  - Calendário Nacional de Vacinação PNI/MS 2026 (6 grupos) + exportador `.ics` RFC 5545 Zero-PII.
- **CLI Click, Sync SHA-256 & Servidor MCP v2 (`#12`):** `saude-br` CLI, download verificado por SHA-256 de snapshots `data-saude-*`, servidor stdio MCP v2 com 9 tools `readOnlyHint=True`, 5 resources e 4 prompts.
- **PWA Offline-First & Páginas Estáticas (`#13`–`#14`):** identidade visual clínica carmim/coral (`#b4233d` / `#ff7b8e`), `ecobr-kit` core vendored, Service Worker (`cachePrefix: "saude-br-"`, `bypassPathPrefixes: ["/data/cnes/", "/data/meds/"]`), WebMCP (9 tools), `llms.txt`/`llms-full.txt`, 6 rotas estáticas SEO, cards OG, `sitemap.xml`, `robots.txt`, `404.html`, auditoria Zero-CDN/CSP e workflow `pages.yml`.
- **Qualidade & Release (`#15`):** suíte de paridade Python↔Node.js (`tests/test_parity_js.py`), matriz negativa Zero-PII & ética/emergência para todas as 9 tools MCP (`tests/test_zero_pii_and_ethics.py`) e metadados `server.json` (`io.github.vstiago/saude-br`).

### Planejado (Roadmap)
- **v0.2.0 (`#16`–`#19`):** Direitos do paciente (acompanhante, prontuário, oncologia), Farmácia Popular credenciada, integração opcional com `direitos-br`, registro no `ecobr-kit` e card no hub `vstiago.github.io`.
- **v0.3.0 (`#20`–`#21`):** Rol ANS / DUTs e checklists PCDT / LME.
