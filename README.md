# saude-br

> Ferramentas gratuitas, determinísticas, 100% offline-first (PWA), **Zero-PII** e open-source (**MIT**) para acesso à saúde pública e suplementar no Brasil — parte do **Ecossistema Aberto BR (`vstiago`)**.

## Fronteira ética e legal (INEGOCIÁVEL)

O **`saude-br` NÃO é uma ferramenta médica**:
- **Zero diagnóstico**, **zero triagem de sintomas**, **zero recomendação clínica ou posologia**.
- Foco estritamente em **acesso à rede pública (SUS)**, **medicamentos e preços regulados (ANVISA / CMED / RENAME / Farmácia Popular)**, **calendário oficial de vacinação (PNI/MS)** e **direitos do paciente/beneficiário (ANS / legislação federal)**.
- Sempre confirme orientações clínicas, contraindicações e esquemas individuais com profissional de saúde habilitado ou na UBS mais próxima.

## Política Zero-PII (LGPD by design)

Todos os modelos de entrada usam **Pydantic v2 com `extra="forbid"`** e bloqueio ativo de chaves e padrões pessoais: CPF, CNS (Cartão Nacional de Saúde), nome de paciente, número de carteirinha de plano, prontuário, CID-10/11, número de receita/LME, CRM, telefone, e-mail, endereço e data de nascimento exata. Nenhum dado de saúde sai do dispositivo do usuário.

## Canais de Emergência e Ouvidoria

| Serviço | Telefone | Finalidade |
|---|---|---|
| **SAMU** | **192** | Urgência e emergência médica (24h, gratuito) |
| **Corpo de Bombeiros** | **193** | Resgate, acidentes e emergências (24h, gratuito) |
| **CVV** | **188** | Apoio emocional e prevenção do suicídio (24h, gratuito e sigiloso) |
| **Disque Saúde (OuvSUS)** | **136** | Informações, denúncias e reclamações do SUS |
| **Disque ANS** | **0800 701 9656** | Planos de saúde, prazos, reajustes e NIP |

## Funcionalidades (`v0.10.0` — 32 módulos PWA offline em 5 categorias)

Organizadas no Hub com **6 atalhos de triagem orientada à situação** em 5 categorias balanceadas: **Medicamentos & Farmácia (8)**, **Rede SUS & Prevenção (7)**, **Planos ANS: Cobertura & Preços (6)**, **Planos ANS: Contrato & Emergências (6)** e **Direitos do Paciente & Ouvidoria (5)**.

1. **Medicamentos em 1 Busca** — cruzamento offline ANVISA + CMED (PMC por UF/ICMS e PMVG) + RENAME 2024 + Farmácia Popular (41 itens gratuitos), com alerta acessível de confirmação de sal quando múltiplos princípios correspondem à busca.
2. **Rede SUS Local Offline (CNES)** — 27 shards por UF (UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas, Hospitais, Pronto-Socorro e Unidade Mista) com endereço completo, telefone, link de mapa (só dados públicos), município via tabela IBGE, busca aproximada Zero-PII (`0,01°`) e códigos oficiais de serviço (`128/001` hemocentro, `174/002` CRIE).
3. **Farmácia Popular & Farmácias Credenciadas (PFPB)** — elegibilidade dos 41 itens, fraldas, Dignidade Menstrual, regras de receita/procuração e camada de farmácias credenciadas por UF.
4. **RENAME/CEAF, Falta no SUS & Checklists LME/PCDT** — roteamento CBAF/CESAF/CEAF, cruzamento opcional com CONITEC/PCDTs (`medicamento_ou_tecnologia`), STF SVs 60/61 e 12 checklists documentais burocráticos de LME e exames por PCDT (portarias MS/CONITEC verificadas em 2026).
5. **Validador Administrativo de Receitas e Controlados** — validade, retenção de via, guarda na farmácia (`5 anos` para Lista C5), assinatura digital ICP-Brasil e validade nacional (RDC ANVISA nº 471/2021, arts. 6º e 9º; Portaria SVS/MS nº 344/1998, arts. 41, 43, 45, 46, 50, 52 (§ 1º) e 59; RDC ANVISA nº 58/2007 alterada pela RDC nº 689/2022; RDC ANVISA nº 11/2011 para **Talidomida C3** 20 dias; Lei nº 9.965/2000 para **Anabolizantes C5** 30 dias; RDC nº 973/2025 e IN ANVISA nº 360/2025 para **Agonistas GLP-1** 90 dias; Lei nº 13.732/2018; Lei nº 14.063/2020, arts. 13–15; e PFPB), sem posologia.
6. **TFD — Tratamento Fora de Domicílio no SUS** — critérios administrativos de distância (`>= 50 km`), vedação em região metropolitana, ajuda de custo (alimentação/pernoite), modais e acompanhante (PRC SAES/MS nº 1/2022, Capítulo II, art. 135, § 5º — origem: Portaria SAS/MS nº 55/1999; Lei nº 15.390/2026 com vigência em 16/04/2027; Resolução CIT nº 13/2017 / Resolução de Consolidação CIT nº 1/2021).
7. **Auditoria Completa de Planos de Saúde (ANS) & Rol TUSS/DUT** — teto anual individual (`5,11%` 2026/2027), tabela completa de faixas etárias (RN 563/2022 10 faixas / CONSU 6 7 faixas + Tema 1.016/STJ + 60+), prazos/negativas (RN 566/2022, RN 623/2024, ADI 7.265), índice offline do Rol ANS (TUSS/DUT), carências e portabilidade (RN 438/2018 + RN 585/2023), manutenção/inadimplência/cancelamento (arts. 30–31 / RN 488, RN 593 / Tema 1.082 STJ, RN 561), inclusão de RN/adotivo (30d) e urgência em carência/CPT (CONSU 13 / Súmula 597 STJ), reembolso (30d/integral), coparticipação/franquia (CONSU 8) e descredenciamento hospitalar (art. 17 / RN 585).
8. **Calendário Nacional de Vacinação (PNI/MS 2026)** — consulta por faixa etária/grupo com exportação `.ics` Zero-PII.
9. **Direitos do Paciente** — prazos da Oncologia (30/60 dias — Leis 13.896/2019 e 12.732/2012, com entrada e exibição `dd/mm/aaaa`) e direito a acompanhante (Lei 14.737/2023, Parto, ECA, Estatuto da Pessoa Idosa e LBI).
10. **Acesso ao Prontuário Médico (LGPD / 20 anos) & Calendário LME/CEAF** — guarda mínima (Lei nº 13.787/2018, art. 6º), prazo LGPD (Lei nº 13.709/2018, art. 19, I e II — 15 dias), Resolução CFM nº 1.821/2007 (arts. 7º e 8º), Código de Ética Médica — Resolução CFM nº 2.217/2018 (arts. 88 e 89), Recomendação CFM nº 3/2014, vedação de retenção por inadimplência e calendário administrativo LME/CEAF com exportação `.ics` anônima.
11. **Direitos da Gestante, Triagem Neonatal & Roteador RAPS** — vinculação à maternidade (Lei nº 11.634/2007 e Rede Alyne / Portaria GM/MS nº 5.350/2024), acompanhante (Lei nº 11.108/2005 e Lei nº 14.737/2023), assistência psicológica (Lei nº 14.721/2023), 5 testes neonatais gratuitos (Lei nº 14.154/2021 e Portaria SCTIE/MS nº 20/2014) e porta aberta RAPS/CAPS (Lei nº 10.216/2001 e PRC GM/MS nº 3/2017, Anexo V; zero triagem clínica).
12. **Gerador Local de Requerimentos Administrativos (Placeholders)** — 6 minutas prontas com campos neutros (`[SEU NOME COMPLETO]`, `[SEU CPF]`, `[Nº PROTOCOLO]`, etc.) para negativa escrita (RN 623), NIP ANS, cópia de prontuário, falta de medicamento no SUS, TFD e manutenção arts. 30–31, com cópia e impressão local.
13. **Operadoras ANS (CADOP, IDSS, IGR e Resolutividade NIP)** — consulta offline por nome, registro ANS, UF e situação cadastral, exibindo competências de IGR (escala por 100 mil beneficiários) e NIP separadamente e aviso não comercial.
14. **Planejador de Cesta de Medicamentos (SUS / PFPB / Genéricos)** — compara até 25 itens exclusivamente em memória (sem `localStorage`) por UF, com projeção financeira em centavos inteiros, alerta de sal/princípio ativo e roteiro gratuito SUS/PFPB/genéricos.
15. **Importação Excepcional PF (ANVISA & Receita Federal)** — checklist regulatório e aduaneiro para medicamento sem registro (**RDC nº 81/2008 Cap. XII**, nota sobre **CP nº 1.439/2026**), substância controlada (**Portaria SVS/MS nº 344/1998**), derivado de Cannabis (**RDC nº 660/2022**, validade 2 anos), redirecionamento PJ (**RDC nº 488/2021**), remessa postal/expressa (alíquota 0% de II até US\$ 10.000 e **Fala.BR**) e bagagem acompanhada (**IN RFB nº 1.059/2010**).
16. **OPM no SUS (Tabela SIGTAP Grupo 07)** — pesquisa offline de órteses, próteses e materiais especiais com valores federais de referência SA/SH/SP (não é preço de varejo), checklist documental e roteiro para **CER / Oficina Ortopédica** (filtro CNES `cer` cobre códigos `2208–2211`).
17. **Índice CONITEC e PCDTs** — metadados regulatórios offline, portarias vigentes e status de recomendação/incorporação de tecnologias com links oficiais `gov.br` e cruzamento em **RENAME / Falta SUS**.
18. **Filas de Regulação SUS** — prazos legais de transparência (LAI `20+10d`, OuvSUS 136 `30+30d`), referência PMAE e cruzamento com a Lei da Oncologia (`30/60d` → `CACON/UNACON`).
19. **Doação de Sangue & Medula Óssea (REDOME)** — intervalos administrativos (**PRC GM/MS nº 5/2017** e transição **Portaria GM/MS nº 11.685/2026**), folga remunerada (**CLT art. 473 IV** / **Lei nº 8.112/1990 art. 97 I**), cadastro **REDOME** e isenção em concursos (**Lei nº 13.656/2018**), nota **STF ADI 5.543** e **zero triagem clínica**.

## Arquitetura

- **Core Python (`src/saude_br/`):** regras puras com `Decimal` (zero float), Pydantic v2 `StrictZeroPIIModel`, TOMLs versionados (`2026-10` e `2027-01`).
- **ETL (`etl/`):** pipelines streaming com retry/backoff exponencial, proteção SSRF/redirect/ZIP bomb e auto-descoberta opcional live para habilitações CNES (`BASE_DE_DADOS_CNES_AAAAMM.ZIP`), SIGTAP OPM e CONITEC PCDTs que geram `saude.sqlite.gz` (CLI/MCP, incl. `anvisa_controlados`, `ans_operadoras`, `sigtap_opm` e `conitec_pcdts`) + shards `.json.gz` com SHA-256 (PWA offline same-origin), incluindo resolução de município via tabela IBGE versionada, habilitações CNES (`CACON/UNACON`, `CER`, `Hemocentro` incl. `128/001`, `CRIE` incl. `174/002`), Rol ANS/TUSS/DUT e Operadoras ANS.
- **CLI & MCP (`uvx saude-br mcp`):** 30 tools `readOnlyHint=True`, 5 resources e 4 prompts com guardrails clínicos.
- **PWA (`web/`):** 100% offline-first, Zero-CDN, Service Worker `saude-br-v0.10.0-1` com `SHA-256` + `DecompressionStream("gzip")`, WebMCP (`navigator.modelContext`, paridade 30/30 de schema) e ativos compartilhados `ecobr-kit`.

## Ecossistema Aberto BR

| Projeto | Foco | Acesso |
|---|---|---|
| [`vstiago/direitos-br`](https://github.com/vstiago/direitos-br) | Direitos sociais, CLT/doméstico, INSS, habitação, consumidor, IRPF e justiça | [Web App](https://vstiago.github.io/direitos-br/) |
| [`vstiago/mei-br`](https://github.com/vstiago/mei-br) | MEI e transição para ME (CNAE, DASN, NFS-e, LC 238/2026, PNCP) | [Web App](https://vstiago.github.io/mei-br/) |
| [`vstiago/estudante-br`](https://github.com/vstiago/estudante-br) | Educação básica, técnica, superior, SISU/ProUni/FIES, pós e estágio | [Web App](https://vstiago.github.io/estudante-br/) |
| **`vstiago/saude-br`** | Saúde pública (SUS), medicamentos (ANVISA/CMED/PFPB), planos ANS e direitos do paciente | [Web App](https://vstiago.github.io/saude-br/) |
| [`vstiago/campo-br`](https://github.com/vstiago/campo-br) | Produtor rural, ZARC 2026/27, FUNRURAL, Plano Safra/PROAGRO, ITR/VTN, IRPF/LCDPR, Segurado Especial, Trabalho Rural e PNAE/PAA | [Web App](https://vstiago.github.io/campo-br/) |
| [`vstiago/atlas-risco-br`](https://github.com/vstiago/atlas-risco-br) | Risco climático e desastres nos 5.573 municípios (GeoParquet / DuckDB / CEMADEN/INMET) | [Web Map](https://vstiago.github.io/atlas-risco-br/) |

## Desenvolvimento local

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests scripts etl
uv run pytest -v
```

### Atualização de snapshots ETL (override manual)

Quando `--auto-discover-sigtap` ou `--auto-discover-conitec` não conseguirem acessar os portais oficiais (ex.: bloqueio de rede ou manutenção no DATASUS/gov.br), informe explicitamente a origem oficial:

- **CNES habilitações (`#145` / `#146`):** `scripts/publish_snapshot.sh` aceita `CNES_HABILITACOES_FILE`, `CNES_HABILITACOES_URL`, `AUTO_DISCOVER_CNES_HABILITACOES` (padrão `true`), `MIN_CACON_UNACON` (padrão `200`) e `MIN_CER` (padrão `200`), seguindo precedência `FILE > URL > AUTO_DISCOVER` e aplicando os mínimos nacionais apenas na auto-descoberta (alinhado com `.github/workflows/etl-saude-monthly.yml`). Antes do upload na Release, executa `uv run python scripts/verify_cnes_snapshot.py --cnes-dir <dir> --min-rows <n>` (também suporta `--require-habilitacoes`, `--min-cacon-unacon`, `--min-cer`, `--min-crie` e `--min-municipio-pct`).
- **SIGTAP OPM (`#101`):** tenta `https://`, depois `http://` restrito a `sigtap.datasus.gov.br` e por fim FTP passivo oficial (`ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/`). Override manual: `--sigtap-opm-url <URL_OFICIAL>` ou `--sigtap-opm-file <CAMINHO_ZIP_OU_CSV>`.
- **CONITEC PCDTs (`#102`):** procura links `.json`/`.csv` em `gov.br` e faz fallback para as tabelas HTML oficiais HTTPS (`/pcdt`, `/ddt`, `/protocolos-de-uso-pu`, `/diretrizes-brasileiras-db`). Override manual: `--conitec-pcdts-url <URL_HTTPS_GOV_BR>` ou `--conitec-pcdts-file <CAMINHO_JSON_OU_CSV>`.

## Registro MCP

mcp-name: io.github.vstiago/saude-br

## Licença

[MIT](LICENSE) © 2026 vstiago
