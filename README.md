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

## Escopo do MVP (`v0.1.0`)

1. **Medicamentos em 1 Busca** — cruzamento offline ANVISA + CMED (PMC por UF/ICMS e PMVG) + RENAME 2024 + Farmácia Popular (41 itens gratuitos).
2. **Rede SUS Local Offline (CNES)** — 27 shards por UF (UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas e Hospitais) com busca aproximada Zero-PII (`0,01°`).
3. **Farmácia Popular, RENAME/CEAF & Falta no SUS** — elegibilidade dos 41 itens, fraldas, Dignidade Menstrual, roteamento LME/PCDT e STF SVs 60/61.
4. **Auditoria de Planos de Saúde (ANS)** — teto anual individual (`5,11%` 2026/2027), faixas etárias (RN 563/2022 + Tema 1.016/STJ), prazos/negativas (RN 566/2022, RN 623/2024, ADI 7.265), carências e portabilidade (RN 438/2018 + RN 585/2023).
5. **Calendário Nacional de Vacinação (PNI/MS 2026)** — consulta por faixa etária/grupo com exportação `.ics` Zero-PII.

## Arquitetura

- **Core Python (`src/saude_br/`):** regras puras com `Decimal` (zero float), Pydantic v2 `StrictZeroPIIModel`, TOMLs versionados.
- **ETL (`etl/`):** pipelines streaming que geram `saude.sqlite.gz` (CLI/MCP) + shards `.json.gz` com SHA-256 (PWA offline same-origin).
- **CLI & MCP (`uvx saude-br`):** 9 tools `readOnlyHint=True`, 5 resources e 4 prompts com guardrails clínicos.
- **PWA (`web/`):** 100% offline-first, Zero-CDN, Service Worker com `SHA-256` + `DecompressionStream("gzip")`, WebMCP (`navigator.modelContext`).

## Desenvolvimento local

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src tests scripts etl
uv run pytest -v
```

## Licença

[MIT](LICENSE) © 2026 vstiago
