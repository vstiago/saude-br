"""Motor determinístico para avaliação regulatória e aduaneira de importação excepcional PF.

Cobre exclusivamente regras administrativas, documentais e aduaneiras públicas:
- RDC ANVISA nº 81/2008 (Capítulo XII) — medicamento sem registro para uso próprio/individual
  (menciona Consulta Pública ANVISA nº 1.439/2026 de 30/11/2026 como proposta em consulta,
  ainda NÃO vigente).
- RDC ANVISA nº 488/2021 — importação por unidade de saúde / pessoa jurídica (não confundir
  com importação pessoal PF; orientação oficial ANVISA de 14/11/2026).
- RDC ANVISA nº 660/2022 (art. 5º, § 3º, e art. 8º) — derivados de Cannabis (validade
  parametrizada em `importacao_pf.validade_autorizacao_cannabis_anos`, vedação a planta
  in natura/flores).
- Portaria SVS/MS nº 344/1998 — substâncias controladas (autorização prévia obrigatória).
- Decreto-Lei nº 1.804/1980, Portaria MF nº 156/1999 (redação Portarias MF nº 1.086/2024 e
  nº 1.342/2026), IN RFB nº 1.737/2017 e guia Receita Federal — alíquota 0% de II em remessa
  expressa/postal PF até `importacao_pf.limite_aliquota_zero_ii_usd`.
- IN RFB nº 1.059/2010 — bagagem acompanhada de viajante (NÃO se aplica a regra postal/aérea).
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from saude_br.core.citations import ActionStep, LegalCitation
from saude_br.core.params import format_nota_monitoramento, load_params
from saude_br.medicamentos.models import (
    AvaliarImportacaoPfInput,
    AvaliarImportacaoPfResult,
    StatusAutorizacaoCannabis,
    StatusImportacaoPf,
)

AVISO_ETICO_IMPORTACAO_PF = (
    "Aviso ético: este resultado tem caráter estritamente administrativo e aduaneiro. "
    "Não recomenda uso de medicamento ou substância, terapia, marca, fabricante, "
    "fornecedor, intermediário ou importador comercial."
)

_URL_ANVISA_IMPORTACAO = (
    "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/importacao-de-medicamentos"
)
_URL_ANVISA_CANNABIS = "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados/cannabis"
_URL_ANVISA_CONTROLADOS = "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados"
_URL_GOVBR_IMPORTAR_CANNABIS = (
    "https://www.gov.br/pt-br/servicos/solicitar-autorizacao-para-importacao-excepcional-"
    "de-produtos-a-base-de-canabidiol"
)
_URL_RFB_MEDICAMENTOS = (
    "https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/"
    "manuais/remessas-postal-e-expressa/como-importar-medicamentos"
)
_URL_FALABR = "https://falabr.cgu.gov.br/"
_URL_LEGISLACAO_PLANALTO = "https://www.planalto.gov.br/ccivil_03/decreto-lei/del1804.htm"


def _is_leap_year(year: int) -> bool:
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def _add_years_feb29_to_feb28(origin: date, years: int) -> date:
    """Soma anos civis; 29/02 em ano não bissexto converte deterministicamente para 28/02."""
    target_year = origin.year + years
    if origin.month == 2 and origin.day == 29 and not _is_leap_year(target_year):
        return date(target_year, 2, 28)
    return date(target_year, origin.month, origin.day)


def _to_cents(value: Decimal) -> int:
    q = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(q * 100)


def _format_usd_from_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    abs_cents = abs(cents)
    whole = abs_cents // 100
    frac = abs_cents % 100
    whole_str = f"{whole:,}".replace(",", ".")
    return f"{sign}US$ {whole_str},{frac:02d}"


def _build_citations(validade_anos: int) -> list[LegalCitation]:
    unidade_anos = "ano" if validade_anos == 1 else "anos"
    return [
        LegalCitation(
            norma="RDC ANVISA nº 81/2008",
            dispositivo="Capítulo XII (Importação excepcional por pessoa física para uso próprio)",
            url_oficial=_URL_ANVISA_IMPORTACAO,
            resumo=(
                "Regulamento técnico de bens e produtos importados para fins de vigilância "
                "sanitária; Capítulo XII disciplina a importação para uso próprio/individual "
                "por pessoa física. Em 30/11/2026 foi aberta a Consulta Pública ANVISA "
                "nº 1.439/2026 (proposta ainda em consulta pública, não vigente)."
            ),
        ),
        LegalCitation(
            norma="RDC ANVISA nº 488/2021",
            dispositivo="Importação por unidade de saúde / pessoa jurídica",
            url_oficial=_URL_ANVISA_IMPORTACAO,
            resumo=(
                "Disciplina importação excepcional de produtos sem registro por unidades de "
                "saúde e pessoas jurídicas; não pode ser roteada indistintamente pelo canal PF."
            ),
        ),
        LegalCitation(
            norma="RDC ANVISA nº 660/2022",
            dispositivo=(
                "Art. 5º, § 3º (lista simplificada) e art. 8º "
                f"(cadastro válido por {validade_anos} {unidade_anos})"
            ),
            url_oficial=_URL_ANVISA_CANNABIS,
            resumo=(
                "Define critérios para importação excepcional de produto derivado de Cannabis "
                "por pessoa física para uso próprio, com cadastro eletrônico gov.br e vedação "
                "à importação de planta in natura, partes da planta ou flores."
            ),
        ),
        LegalCitation(
            norma="Portaria SVS/MS nº 344/1998",
            dispositivo="Controle especial e autorização prévia sanitária",
            url_oficial=_URL_ANVISA_CONTROLADOS,
            resumo=(
                "Exige autorização prévia excepcional da ANVISA antes do embarque para "
                "substâncias e medicamentos sujeitos a controle especial."
            ),
        ),
        LegalCitation(
            norma="Decreto-Lei nº 1.804/1980",
            dispositivo="Art. 2º, II (Regime de Tributação Simplificada — RTS)",
            url_oficial=_URL_LEGISLACAO_PLANALTO,
            resumo=(
                "Base legal do Regime de Tributação Simplificada para remessas postais e "
                "expressas destinadas a pessoa física."
            ),
        ),
        LegalCitation(
            norma="Portaria MF nº 156/1999",
            dispositivo="Redação das Portarias MF nº 1.086/2024 e nº 1.342/2026",
            url_oficial=_URL_RFB_MEDICAMENTOS,
            resumo=(
                "Prevê alíquota de 0% de Imposto de Importação (II) para medicamentos "
                "importados por remessa postal ou expressa para uso humano próprio/individual."
            ),
        ),
        LegalCitation(
            norma="IN RFB nº 1.737/2017",
            dispositivo="Tratamento tributário e controle aduaneiro de remessas internacionais",
            url_oficial=_URL_RFB_MEDICAMENTOS,
            resumo=(
                "Regulamenta despacho aduaneiro de remessas expressas e postais, incluindo "
                "apresentação de receita médica e comprovação de uso individual."
            ),
        ),
        LegalCitation(
            norma="IN RFB nº 1.059/2010",
            dispositivo="Bagagem acompanhada de viajante",
            url_oficial=_URL_RFB_MEDICAMENTOS,
            resumo=(
                "Disciplina controles aduaneiros sobre bens trazidos em bagagem acompanhada, "
                "distintos da regra postal/aérea de alíquota zero para remessas."
            ),
        ),
        LegalCitation(
            norma="Receita Federal — Como importar medicamentos?",
            dispositivo="Guia oficial e canal Fala.BR (Ouvidoria RFB)",
            url_oficial=_URL_RFB_MEDICAMENTOS,
            resumo=(
                "Orienta comprovação de uso próprio/individual, exclusões (veterinário, "
                "suplementos e cosméticos) e contestação no Fala.BR em caso de devolução "
                "indevida antes da reexportação física."
            ),
        ),
    ]


def avaliar_importacao_excepcional_pf(
    inp: AvaliarImportacaoPfInput,
) -> AvaliarImportacaoPfResult:
    """Avalia regras burocráticas e aduaneiras de importação excepcional PF sem análise clínica."""
    params = load_params(inp.competencia)
    ip = params.importacao_pf
    validade_anos = ip.validade_autorizacao_cannabis_anos
    limite_usd_cents = ip.limite_aliquota_zero_ii_usd * 100
    limite_usd_fmt = _format_usd_from_cents(limite_usd_cents)

    valor_cents = _to_cents(inp.valor_estimado_usd) if inp.valor_estimado_usd is not None else None
    valor_fmt = _format_usd_from_cents(valor_cents) if valor_cents is not None else None

    documentos: list[str] = []
    passos: list[ActionStep] = []
    alertas: list[str] = []
    pendencias: list[str] = []
    citacoes = _build_citations(validade_anos)

    aliquota_zero_ii_aplicavel: bool | None = False
    excede_limite_zero_ii: bool | None = None
    status_cannabis: StatusAutorizacaoCannabis = "nao_aplicavel"
    data_emissao_iso = inp.data_emissao_autorizacao_cannabis
    data_validade_iso: str | None = None
    data_referencia_iso = inp.data_referencia
    dias_restantes: int | None = None

    # 1. Regime regulatório (PF vs PJ)
    if inp.destino_uso == "unidade_saude_pj":
        regime_regulatorio = "RDC ANVISA nº 488/2021 (unidade de saúde / pessoa jurídica)"
        regime_aduaneiro = (
            "Não aplicável a alíquota zero de II de pessoa física (operações PJ seguem "
            "despacho comum/siscomex conforme enquadramento sanitário)."
        )
        aliquota_zero_ii_aplicavel = False
        excede_limite_zero_ii = None
        alertas.append(
            "Conforme orientação oficial da ANVISA (14/11/2026), importações destinadas a "
            "unidades de saúde ou pessoas jurídicas (RDC ANVISA nº 488/2021) NÃO podem ser "
            "roteadas indistintamente pelo canal de pessoa física (RDC nº 81/2008 Cap. XII "
            "ou RDC nº 660/2022)."
        )
        alertas.append(
            f"A regra aduaneira de alíquota 0% de II até {limite_usd_fmt} destina-se "
            "exclusivamente a pessoa física para uso humano próprio/individual e NÃO se "
            "aplica a pessoa jurídica ou estoque institucional."
        )
        if data_emissao_iso is not None:
            alertas.append(
                f"A validade de {validade_anos} ano(s) da RDC ANVISA nº 660/2022 aplica-se "
                "apenas ao cadastro eletrônico PF para uso próprio; para PJ, confirme os "
                "requisitos e prazos da autorização específica da RDC nº 488/2021."
            )
        pendencias.append(
            "Reenquadrar a operação no fluxo institucional da RDC ANVISA nº 488/2021 "
            "(responsável técnico/habilitação PJ), vedado o uso do canal simplificado PF."
        )
        documentos.extend(
            [
                "Habilitação institucional / documentação da unidade de saúde solicitante (PJ).",
                "Dossiê técnico-administrativo exigido pela RDC ANVISA nº 488/2021.",
                "Comprovação de ausência de registro/disponibilidade quando aplicável pela norma.",
                "Declaração/licenciamento de importação no Siscomex/Portal Único.",
            ]
        )
        passos.extend(
            [
                ActionStep(
                    ordem=1,
                    canal="ANVISA — Importação por Unidade de Saúde (RDC nº 488/2021)",
                    acao=(
                        "Protocolar a solicitação pelo canal específico de pessoa jurídica / "
                        "unidade de saúde, e não pelo formulário de importação individual PF."
                    ),
                    documentos_sugeridos=[
                        "Protocolo institucional conforme RDC nº 488/2021",
                        "Documentação do responsável técnico legalmente habilitado",
                    ],
                    url_oficial=_URL_ANVISA_IMPORTACAO,
                ),
                ActionStep(
                    ordem=2,
                    canal="Receita Federal / Portal Único de Comércio Exterior",
                    acao=(
                        "Verificar o regime tributário e aduaneiro aplicável a pessoa jurídica "
                        "(a isenção/alíquota zero PF não se aplica)."
                    ),
                    documentos_sugeridos=["Fatura comercial e licenciamento sanitário"],
                    url_oficial=_URL_RFB_MEDICAMENTOS,
                ),
            ]
        )
    else:
        # Pessoa Física — uso próprio ou individual
        if inp.categoria_produto == "medicamento_sem_registro":
            regime_regulatorio = (
                "RDC ANVISA nº 81/2008, Capítulo XII (uso próprio/individual — pessoa física)"
            )
            documentos.extend(
                [
                    "Receita ou prescrição médica legível compatível com a quantidade importada.",
                    "Relatório/laudo médico justificando o uso individual (quando solicitado).",
                    "Comprovante de compra/fatura comercial (invoice) e conhecimento de embarque.",
                    "Documento oficial de identificação na conferência aduaneira/courier.",
                ]
            )
            alertas.append(
                "Nota normativa: a Consulta Pública ANVISA nº 1.439/2026 (publicada em "
                "30/11/2026) apresenta proposta de revisão da importação excepcional para uso "
                "próprio, mas ainda é proposta em consulta pública e NÃO está vigente."
            )
            if not inp.possui_autorizacao_anvisa:
                alertas.append(
                    "Embora parte das importações de medicamentos sem registro para uso próprio "
                    "siga rito simplificado pela RDC nº 81/2008 Cap. XII, confirme previamente "
                    "no portal da ANVISA se o item exige autorização prévia específica antes "
                    "do embarque (especialmente se contiver substância controlada)."
                )
            passos.append(
                ActionStep(
                    ordem=1,
                    canal="ANVISA — Importação Excepcional PF",
                    acao=(
                        "Confirmar se a substância exige autorização prévia ou se enquadra no "
                        "rito simplificado do Capítulo XII da RDC ANVISA nº 81/2008."
                    ),
                    documentos_sugeridos=[
                        "Receita médica válida",
                        "Relatório médico (se solicitado pela fiscalização)",
                    ],
                    url_oficial=_URL_ANVISA_IMPORTACAO,
                )
            )
        elif inp.categoria_produto == "substancia_controlada_344":
            regime_regulatorio = (
                "Portaria SVS/MS nº 344/1998 + RDC ANVISA nº 81/2008 "
                "(autorização prévia excepcional obrigatória)"
            )
            documentos.extend(
                [
                    "Autorização prévia excepcional da ANVISA emitida ANTES do embarque.",
                    "Receita médica válida e laudo/relatório médico detalhando o tratamento.",
                    "Fatura comercial (invoice) e documentação de transporte compatível.",
                    "Identificação do responsável pela importação individual na liberação.",
                ]
            )
            alertas.append(
                "Substâncias sujeitas à Portaria SVS/MS nº 344/1998 exigem autorização prévia "
                "excepcional da ANVISA emitida ANTES do embarque; remessa sem autorização pode "
                "ser retida, devolvida ou destruída."
            )
            if not inp.possui_autorizacao_anvisa:
                pendencias.append(
                    "Obter autorização prévia excepcional da ANVISA antes do embarque "
                    "(Portaria SVS/MS nº 344/1998 + RDC ANVISA nº 81/2008)."
                )
            passos.append(
                ActionStep(
                    ordem=1,
                    canal="ANVISA — Substâncias Controladas (Portaria nº 344/1998)",
                    acao=(
                        "Solicitar e aguardar a autorização prévia excepcional da ANVISA "
                        "antes de autorizar o embarque ou viajar com a substância controlada."
                    ),
                    documentos_sugeridos=[
                        "Receita médica válida",
                        "Laudo/relatório médico",
                        "Formulário oficial ANVISA",
                    ],
                    url_oficial=_URL_ANVISA_CONTROLADOS,
                )
            )
        else:
            # derivado_cannabis_rdc660
            regime_regulatorio = (
                "RDC ANVISA nº 660/2022 (art. 5º, § 3º, lista simplificada; "
                f"art. 8º, cadastro gov.br válido por {validade_anos} anos)"
            )
            documentos.extend(
                [
                    "Autorização/cadastro eletrônico gov.br da ANVISA (RDC nº 660/2022, art. 8º).",
                    "Prescrição médica válida compatível com o produto derivado de Cannabis.",
                    "Fatura comercial (invoice) e conhecimento de transporte em nome do titular "
                    "ou responsável legal cadastrado.",
                    "Em caso de produto fora da lista simplificada (art. 5º, § 3º), documentação "
                    "técnica adicional exigida no peticionamento eletrônico.",
                ]
            )
            alertas.append(
                "Vedação expressa (RDC ANVISA nº 660/2022): é proibida a importação de planta "
                "de Cannabis in natura, partes da planta ou flores."
            )
            alertas.append(
                f"O cadastro/autorização eletrônica gov.br (RDC nº 660/2022, art. 8º) tem "
                f"validade de {validade_anos} ano(s) a partir da emissão (regra de ano "
                "bissexto: 29/02 vence em 28/02 no ano não bissexto correspondente)."
            )
            if data_emissao_iso is not None and data_referencia_iso is not None:
                emissao_dt = date.fromisoformat(data_emissao_iso)
                ref_dt = date.fromisoformat(data_referencia_iso)
                validade_dt = _add_years_feb29_to_feb28(emissao_dt, validade_anos)
                data_validade_iso = validade_dt.isoformat()
                dias_restantes = (validade_dt - ref_dt).days
                if dias_restantes >= 0:
                    status_cannabis = "vigente"
                    if not inp.possui_autorizacao_anvisa:
                        pendencias.append(
                            "Confirmar o deferimento do cadastro/autorização gov.br na ANVISA "
                            "(possui_autorizacao_anvisa está marcado como falso)."
                        )
                else:
                    status_cannabis = "expirada"
                    pendencias.append(
                        f"Autorização RDC nº 660/2022 expirada em {data_validade_iso} "
                        f"({abs(dias_restantes)} dia(s) vencido(s)); renovar cadastro eletrônico "
                        "no portal gov.br antes de nova importação."
                    )
            elif inp.possui_autorizacao_anvisa:
                status_cannabis = "sem_data_emissao"
                alertas.append(
                    "Informe 'data_emissao_autorizacao_cannabis' e 'data_referencia' para "
                    f"calcular o vencimento exato de {validade_anos} ano(s) da autorização."
                )
            else:
                status_cannabis = "ausente"
                pendencias.append(
                    "Solicitar previamente o cadastro eletrônico gov.br da ANVISA "
                    f"(RDC nº 660/2022, art. 8º, validade de {validade_anos} anos)."
                )
            passos.append(
                ActionStep(
                    ordem=1,
                    canal="Portal gov.br — ANVISA (RDC nº 660/2022)",
                    acao=(
                        "Solicitar ou verificar a vigência do cadastro eletrônico para "
                        "importação excepcional de produto derivado de Cannabis."
                    ),
                    documentos_sugeridos=[
                        "Prescrição médica válida",
                        "Dados do produto (não é permitida planta in natura ou flores)",
                    ],
                    url_oficial=_URL_GOVBR_IMPORTAR_CANNABIS,
                )
            )

        if data_emissao_iso is not None and inp.categoria_produto != "derivado_cannabis_rdc660":
            alertas.append(
                f"A validade de {validade_anos} ano(s) informada para "
                "'data_emissao_autorizacao_cannabis' aplica-se somente à categoria "
                "'derivado_cannabis_rdc660' (RDC ANVISA nº 660/2022, art. 8º)."
            )

        if not inp.possui_prescricao_valida:
            pendencias.append(
                "Obter prescrição médica válida antes de iniciar a importação excepcional."
            )

        # 2. Regime aduaneiro (PF)
        if inp.modalidade_transporte == "remessa_expressa_ou_postal":
            regime_aduaneiro = (
                "Remessa expressa ou postal (RTS — Decreto-Lei nº 1.804/1980, Portaria MF "
                f"nº 156/1999 e IN RFB nº 1.737/2017): alíquota 0% de II até {limite_usd_fmt} "
                "para uso humano próprio/individual."
            )
            alertas.append(
                "A alíquota 0% de II abrange uso humano próprio/individual (incluindo importação "
                "por outra pessoa física para uso individual, ex.: pais para filhos, e casos de "
                "doenças raras/negligenciadas sem similar nacional). NÃO abrange produtos de uso "
                "veterinário, suplementos alimentares nem cosméticos."
            )
            alertas.append(
                "Atenção a custos locais: mesmo com alíquota 0% de Imposto de Importação (II), "
                "podem incidir ICMS estadual e taxas de despacho postal/courier."
            )
            alertas.append(
                "Em caso de devolução indevida da remessa pela fiscalização, registre "
                "manifestação urgente no Fala.BR (Ouvidoria da Receita Federal) ANTES da "
                "reexportação física do pacote."
            )
            if valor_cents is None:
                aliquota_zero_ii_aplicavel = None
                excede_limite_zero_ii = None
                alertas.append(
                    f"Valor estimado em USD não informado: confirme se a remessa respeita o "
                    f"teto de {limite_usd_fmt} para enquadramento na alíquota 0% de II."
                )
            elif valor_cents <= limite_usd_cents:
                aliquota_zero_ii_aplicavel = True
                excede_limite_zero_ii = False
            else:
                aliquota_zero_ii_aplicavel = False
                excede_limite_zero_ii = True
                pendencias.append(
                    f"Valor estimado ({valor_fmt}) excede o limite de {limite_usd_fmt} para "
                    "alíquota 0% de II em remessa expressa/postal; verificar regime comum de "
                    "importação junto à Receita Federal."
                )
            passos.append(
                ActionStep(
                    ordem=2,
                    canal="Receita Federal — Remessas Expressas/Postais",
                    acao=(
                        f"Apresentar receita e comprovação de uso individual; conferir "
                        f"enquadramento até {limite_usd_fmt} (alíquota 0% de II) e eventual "
                        "incidência de ICMS estadual/taxas de courier."
                    ),
                    documentos_sugeridos=[
                        "Receita médica",
                        "Fatura comercial (invoice)",
                        "Autorização ANVISA (quando exigida)",
                    ],
                    url_oficial=_URL_RFB_MEDICAMENTOS,
                )
            )
            passos.append(
                ActionStep(
                    ordem=3,
                    canal="Fala.BR — Ouvidoria da Receita Federal",
                    acao=(
                        "Caso ocorra retenção ou indicação de devolução indevida, protocolar "
                        "contestação no Fala.BR antes da reexportação física da remessa."
                    ),
                    documentos_sugeridos=[
                        "Comprovante de rastreamento",
                        "Receita e autorização ANVISA",
                    ],
                    url_oficial=_URL_FALABR,
                )
            )
        else:
            # bagagem_acompanhada
            regime_aduaneiro = (
                "Bagagem acompanhada de viajante (IN RFB nº 1.059/2010): a regra de alíquota "
                f"0% de II até {limite_usd_fmt} de remessa postal/expressa NÃO se aplica."
            )
            aliquota_zero_ii_aplicavel = False
            excede_limite_zero_ii = None
            alertas.append(
                f"A regra de alíquota 0% de II até {limite_usd_fmt} vale apenas para remessa "
                "postal/expressa e NÃO se aplica à bagagem acompanhada de viajante "
                "(IN RFB nº 1.059/2010)."
            )
            alertas.append(
                "Em viagem internacional, transporte medicamentos na embalagem original com "
                "prescrição/relatório médico compatível e confira limites para substâncias "
                "controladas antes do embarque (e regras do país de origem/trânsito)."
            )
            passos.append(
                ActionStep(
                    ordem=2,
                    canal="Receita Federal — Bagagem Acompanhada (IN RFB nº 1.059/2010)",
                    acao=(
                        "Portar receita/relatório médico e manter o produto na embalagem original "
                        "durante a fiscalização de bagagem; verificar se exige autorização prévia."
                    ),
                    documentos_sugeridos=[
                        "Receita/relatório médico",
                        "Embalagem original",
                        "Autorização ANVISA (se controlado ou derivado de Cannabis)",
                    ],
                    url_oficial=_URL_RFB_MEDICAMENTOS,
                )
            )

    status: StatusImportacaoPf
    if inp.destino_uso == "unidade_saude_pj":
        status = "redirecionar_pj_rdc488"
    elif pendencias:
        status = "atencao_pendencias"
    else:
        status = "regular_checklist_completo"

    if status == "redirecionar_pj_rdc488":
        resumo = (
            "Destino unidade de saúde/PJ: redirecionar para o regime da RDC ANVISA nº 488/2021 "
            "(vedado rotear pelo canal PF e sem aplicação da alíquota 0% de II de pessoa física)."
        )
    elif status == "atencao_pendencias":
        resumo = (
            f"{regime_regulatorio} — há {len(pendencias)} pendência(s) administrativa(s) ou "
            "aduaneira(s) antes da importação."
        )
    else:
        resumo = (
            f"{regime_regulatorio} — checklist administrativo inicial atendido; "
            "confira alertas aduaneiros e exigências sanitárias antes do embarque."
        )

    return AvaliarImportacaoPfResult(
        status=status,
        categoria_produto=inp.categoria_produto,
        modalidade_transporte=inp.modalidade_transporte,
        destino_uso=inp.destino_uso,
        regime_regulatorio=regime_regulatorio,
        regime_aduaneiro=regime_aduaneiro,
        aliquota_zero_ii_aplicavel=aliquota_zero_ii_aplicavel,
        excede_limite_aliquota_zero_ii=excede_limite_zero_ii,
        valor_estimado_usd=valor_fmt,
        limite_aliquota_zero_ii_usd=limite_usd_fmt,
        validade_autorizacao_cannabis_anos=validade_anos,
        status_autorizacao_cannabis=status_cannabis,
        data_emissao_autorizacao_cannabis_iso=data_emissao_iso,
        data_validade_autorizacao_cannabis_iso=data_validade_iso,
        data_referencia_iso=data_referencia_iso,
        dias_restantes_ou_vencidos_cannabis=dias_restantes,
        documentos_exigidos=documentos,
        passos_administrativos=passos,
        alertas=alertas,
        pendencias=pendencias,
        resumo=resumo,
        nota_monitoramento_normativo=format_nota_monitoramento(
            params.monitoramento_normativo.cp_anvisa_1439_2026
        ),
        aviso_etico=AVISO_ETICO_IMPORTACAO_PF,
        citacoes=citacoes,
        versao_parametros=params.meta.version,
        provisional=params.meta.provisional,
    )


__all__ = [
    "AVISO_ETICO_IMPORTACAO_PF",
    "avaliar_importacao_excepcional_pf",
]
