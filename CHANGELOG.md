# Changelog

Todas as mudanças notáveis do `saude-br` são documentadas neste arquivo.
O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e [Versionamento Semântico](https://semver.org/lang/pt-BR/).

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
