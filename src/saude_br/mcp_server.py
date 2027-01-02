"""Servidor MCP v2 stdio do saude-br (30 tools read-only, 5 resources, 4 prompts Zero-PII)."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from ecobr_core.mcp import READ_ONLY_ANNOTATIONS, run_stdio_server
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from saude_br import __version__
from saude_br.ans import (
    AuditarFaixasEtariasAnsInput,
    AvaliarManutencaoRescisaoAnsInput,
    AvaliarReembolsoDescredenciamentoAnsInput,
    AvaliarRnUrgenciaCarenciaAnsInput,
    CarenciasPortabilidadeAnsInput,
    ConsultarOperadoraAnsInput,
    ConsultarRolAnsInput,
    PrazosCoberturaAnsInput,
    ReajustePlanoSaudeInput,
    auditar_faixas_etarias_ans,
    auditar_reajuste_plano_saude,
    avaliar_carencias_e_portabilidade_ans,
    avaliar_manutencao_rescisao_ans,
    avaliar_prazos_e_cobertura_ans,
    avaliar_reembolso_descredenciamento_ans,
    avaliar_rn_e_urgencia_carencia_ans,
    consultar_operadora_ans,
    consultar_rol_ans_tuss,
)
from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes
from saude_br.core.catalog_store import (
    get_catalog_status,
    get_sqlite_path,
    read_local_submanifest,
)
from saude_br.core.citations import AVISO_LEGAL_SAUDE, CANAIS_EMERGENCIA
from saude_br.core.params import list_competencias, load_icms_uf, load_params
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

TOOL_NAMES: tuple[str, ...] = (
    "consultar_medicamento_unificado",
    "auditar_preco_cmed",
    "buscar_unidades_sus_cnes",
    "avaliar_farmacia_popular",
    "buscar_farmacias_credenciadas_pfpb",
    "avaliar_acesso_rename_e_falta_sus",
    "consultar_checklist_lme_pcdt",
    "auditar_reajuste_plano_saude",
    "auditar_faixas_etarias_ans",
    "avaliar_prazos_e_cobertura_ans",
    "consultar_rol_ans_tuss",
    "avaliar_carencias_e_portabilidade_ans",
    "avaliar_manutencao_rescisao_ans",
    "avaliar_rn_e_urgencia_carencia_ans",
    "avaliar_reembolso_descredenciamento_ans",
    "consultar_calendario_vacinal_pni",
    "avaliar_direitos_paciente",
    "avaliar_tfd_sus",
    "validar_receita_administrativa",
    "calcular_calendario_lme_ceaf",
    "avaliar_acesso_prontuario",
    "avaliar_gestante_e_raps",
    "gerar_requerimento_administrativo",
    "consultar_operadora_ans",
    "planejar_cesta_medicamentos",
    "avaliar_importacao_excepcional_pf",
    "consultar_opm_sigtap",
    "consultar_conitec_pcdts",
    "avaliar_fila_regulacao_sus",
    "avaliar_direitos_doacao_sangue_medula",
)

RESOURCE_URIS: tuple[str, ...] = (
    "saude-br://parametros/{competencia}",
    "saude-br://icms-medicamentos/ufs",
    "saude-br://catalogo-medicamentos/manifesto",
    "saude-br://catalogo-cnes/manifesto",
    "saude-br://canais-emergencia",
)

PROMPT_NAMES: tuple[str, ...] = (
    "checar_medicamento_e_acesso_sus",
    "encontrar_atendimento_sus_local",
    "auditar_plano_de_saude_ans",
    "conferir_vacinas_pni_familia",
)


def _active_sqlite_path() -> Any:
    path = get_sqlite_path()
    return path if path.exists() else None


def create_mcp_server() -> MCPServer:
    """Instancia e registra as 30 tools, 5 resources e 4 prompts do saude-br."""
    server = MCPServer(
        name="saude-br",
        instructions=(
            f"saude-br v{__version__} — Ferramentas determinísticas, offline e Zero-PII sobre "
            "acesso ao SUS, medicamentos regulados (ANVISA/CMED/RENAME/Farmácia Popular), "
            "planos de saúde (ANS) e Calendário PNI 2026. NÃO é ferramenta médica: nunca faça "
            "diagnóstico, triagem de sintomas ou recomendação de posologia. Nunca peça CPF, CNS, "
            "nome, carteirinha, prontuário, CID ou data de nascimento."
        ),
    )

    @server.tool(
        name="consultar_medicamento_unificado",
        title="Consultar Medicamento Unificado (ANVISA + CMED + RENAME + Farmácia Popular)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_medicamento_unificado_tool(
        entrada: ConsultarMedicamentoInput,
    ) -> dict[str, Any]:
        """Consulta princípio ativo, genéricos, PMC/PMVG, PFPB (41 itens) e RENAME."""
        try:
            res = consultar_medicamento_unificado(entrada, sqlite_path=_active_sqlite_path())
            return res.model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="auditar_preco_cmed",
        title="Auditar Preço Cobrado contra Teto CMED (PMC/PMVG)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def auditar_preco_cmed_tool(entrada: AuditarPrecoCmedInput) -> dict[str, Any]:
        """Compara preço cobrado com teto CMED (PMC por UF/ICMS ou PMVG) em Decimal exato."""
        try:
            res = auditar_preco_cmed(entrada, sqlite_path=_active_sqlite_path())
            return res.model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="buscar_unidades_sus_cnes",
        title=(
            "Buscar Unidades SUS no CNES (UBS, UPA, CAPS, CEO, CACON/UNACON, CER, Hemocentro, CRIE)"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def buscar_unidades_sus_cnes_tool(entrada: CnesUnidadesInput) -> dict[str, Any]:
        """Localiza unidades SUS por UF, IBGE, habilitação ou raio aproximado (0,01° Zero-PII).

        Cada unidade traz `endereco_completo` e `link_mapa` (montados só com dados públicos do
        estabelecimento; a localização de quem consulta nunca entra no link).
        """
        try:
            res = buscar_unidades_sus_cnes(entrada, sqlite_path=_active_sqlite_path())
            return res.model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_farmacia_popular",
        title="Avaliar Farmácia Popular (41 itens gratuitos) e Dignidade Menstrual",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_farmacia_popular_tool(entrada: FarmaciaPopularInput) -> dict[str, Any]:
        """Avalia elegibilidade, validade de receita (180/365d) e procuração no PFPB."""
        try:
            return avaliar_farmacia_popular(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="buscar_farmacias_credenciadas_pfpb",
        title="Buscar Farmácias Credenciadas no Farmácia Popular (PFPB) por UF",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def buscar_farmacias_credenciadas_pfpb_tool(
        entrada: BuscarFarmaciasPfpbInput,
    ) -> dict[str, Any]:
        """Localiza drogarias/farmácias credenciadas no Aqui Tem Farmácia Popular (Zero-PII)."""
        try:
            return buscar_farmacias_credenciadas_pfpb(
                entrada, sqlite_path=_active_sqlite_path()
            ).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_acesso_rename_e_falta_sus",
        title="Roteamento RENAME/CEAF e Falta de Medicamento no SUS (OuvSUS 136 / STF)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_acesso_rename_e_falta_sus_tool(
        entrada: AcessoRenameFaltaSusInput,
    ) -> dict[str, Any]:
        """Roteia CBAF/CESAF/CEAF/LME, Oncologia 30/60d e STF SVs 60/61 (Temas 1.234/6/500)."""
        try:
            return avaliar_acesso_rename_e_falta_sus(
                entrada, sqlite_path=_active_sqlite_path()
            ).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_checklist_lme_pcdt",
        title="Checklist Documental de LME e Exames por PCDT (Alto Custo / CEAF)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_checklist_lme_pcdt_tool(
        entrada: ConsultarChecklistPcdtInput,
    ) -> dict[str, Any]:
        """Lista requisitos administrativos (LME/TCLE/laudos) de 12 PCDTs MS/CONITEC (Zero-PII)."""
        try:
            return consultar_checklist_lme_pcdt(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="auditar_reajuste_plano_saude",
        title="Auditar Reajuste Anual e Faixa Etária de Plano de Saúde (ANS / RN 563)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def auditar_reajuste_plano_saude_tool(entrada: ReajustePlanoSaudeInput) -> dict[str, Any]:
        """Compara teto ANS (5,11% 2026/2027), RN 563 (6x / Tema 1.016 STJ) e vedação 60+."""
        try:
            return auditar_reajuste_plano_saude(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_prazos_e_cobertura_ans",
        title="Avaliar Prazos Máximos e Cobertura ANS (RN 566, RN 623 e ADI 7.265)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_prazos_e_cobertura_ans_tool(entrada: PrazosCoberturaAnsInput) -> dict[str, Any]:
        """Audita espera máxima, resposta conclusiva, negativa e 5 critérios extra-rol STF."""
        try:
            return avaliar_prazos_e_cobertura_ans(
                entrada, sqlite_path=_active_sqlite_path()
            ).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_rol_ans_tuss",
        title="Pesquisar no Rol de Procedimentos ANS (TUSS / Segmentações / DUT)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_rol_ans_tuss_tool(entrada: ConsultarRolAnsInput) -> dict[str, Any]:
        """Busca offline por nome ou código TUSS no Rol ANS com filtros de segmentação e DUT."""
        try:
            return consultar_rol_ans_tuss(entrada, sqlite_path=_active_sqlite_path()).model_dump(
                mode="json"
            )
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_carencias_e_portabilidade_ans",
        title="Avaliar Carências e Portabilidade ANS (Lei 9.656/98, RN 438 e RN 585)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_carencias_e_portabilidade_ans_tool(
        entrada: CarenciasPortabilidadeAnsInput,
    ) -> dict[str, Any]:
        """Verifica tetos legais de carência e elegibilidade à portabilidade sem nova carência."""
        try:
            return avaliar_carencias_e_portabilidade_ans(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="auditar_faixas_etarias_ans",
        title="Auditar Tabela Completa de Faixas Etárias ANS (RN 563 / CONSU 6)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def auditar_faixas_etarias_ans_tool(
        entrada: AuditarFaixasEtariasAnsInput,
    ) -> dict[str, Any]:
        """Audita 10 faixas (RN 563) ou 7 faixas (CONSU 6), razão 6x, regra geométrica e 60+."""
        try:
            return auditar_faixas_etarias_ans(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_manutencao_rescisao_ans",
        title="Avaliar Manutenção (Arts. 30-31), Inadimplência (RN 593) e Cancelamento (RN 561)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_manutencao_rescisao_ans_tool(
        entrada: AvaliarManutencaoRescisaoAnsInput,
    ) -> dict[str, Any]:
        """Avalia demitido/aposentado, rescisão por inadimplência (Tema 1.082) e cancelamento."""
        try:
            return avaliar_manutencao_rescisao_ans(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_rn_e_urgencia_carencia_ans",
        title="Avaliar Inclusão de RN/Adotivo (30d) e Urgência em Carência/CPT (CONSU 13)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_rn_e_urgencia_carencia_ans_tool(
        entrada: AvaliarRnUrgenciaCarenciaAnsInput,
    ) -> dict[str, Any]:
        """Verifica inclusão de recém-nascido/adotivo e atendimento de urgência em carência/CPT."""
        try:
            return avaliar_rn_e_urgencia_carencia_ans(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_reembolso_descredenciamento_ans",
        title="Avaliar Reembolso (30d/Integral), Coparticipação (CONSU 8) e Rede (RN 585)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_reembolso_descredenciamento_ans_tool(
        entrada: AvaliarReembolsoDescredenciamentoAnsInput,
    ) -> dict[str, Any]:
        """Audita reembolso contratual/integral, coparticipação e descredenciamento hospitalar."""
        try:
            return avaliar_reembolso_descredenciamento_ans(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_calendario_vacinal_pni",
        title="Consultar Calendário Nacional de Vacinação PNI/MS 2026 + .ics Zero-PII",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_calendario_vacinal_pni_tool(
        entrada: CalendarioVacinalInput,
    ) -> dict[str, Any]:
        """Lista vacinas oficiais do PNI 2026 por grupo e gera .ics anônimo opcional."""
        try:
            return consultar_calendario_vacinal_pni(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_direitos_paciente",
        title="Avaliar Direitos do Paciente (Oncologia 30/60d e Lei do Acompanhante)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_direitos_paciente_tool(
        entrada: DireitosPacienteInput,
    ) -> dict[str, Any]:
        """Calcula prazos oncológicos (Leis 13.896/2019 e 12.732/2012) e acompanhante."""
        try:
            return avaliar_direitos_paciente(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_tfd_sus",
        title="Avaliar Elegibilidade ao TFD no SUS (PRC SAES/MS nº 1/2022)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_tfd_sus_tool(entrada: AvaliarTfdSusInput) -> dict[str, Any]:
        """Avalia TFD: >= 50 km, região metropolitana, ajuda de custo e acompanhante."""
        try:
            return avaliar_tfd_sus(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="validar_receita_administrativa",
        title="Validar Regras Administrativas de Receitas e Controlados",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def validar_receita_administrativa_tool(
        entrada: ValidarReceitaInput,
        data_referencia: str | None = None,
    ) -> dict[str, Any]:
        """Valida RDC 471/2021, 344/98, RDC 11/2011, Lei 9.965/2000, GLP-1 (90d), ICP e PFPB."""
        try:
            ref_date: date | None
            if data_referencia is not None:
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", data_referencia):
                    raise ValueError(
                        "data_referencia deve seguir formato ISO estrito AAAA-MM-DD sem "
                        "espaços extras."
                    )
                ref_date = date.fromisoformat(data_referencia)
                if ref_date.year < 1900 or ref_date.year > 9998:
                    raise ValueError("data_referencia deve estar entre os anos 1900 e 9998.")
            elif entrada.data_emissao is not None:
                ref_date = date.today()
            else:
                ref_date = None
            return validar_receita_administrativa(entrada, reference_date=ref_date).model_dump(
                mode="json"
            )
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="calcular_calendario_lme_ceaf",
        title="Calcular Calendário LME/CEAF e Gerar .ics Anônimo",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def calcular_calendario_lme_ceaf_tool(entrada: CalendarioLmeCeafInput) -> dict[str, Any]:
        """Calcula prazo de protocolo (90d), renovação e fim de vigência (6 meses) no CEAF."""
        try:
            return calcular_calendario_lme_ceaf(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_acesso_prontuario",
        title="Avaliar Acesso ao Prontuário Médico (Lei 13.787/2018 e LGPD)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_acesso_prontuario_tool(entrada: AcessoProntuarioInput) -> dict[str, Any]:
        """Avalia guarda (20 anos), LGPD (15d), CFM 1.821, CEM 2.217 e Rec. CFM nº 3/2014."""
        try:
            return avaliar_acesso_prontuario(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_gestante_e_raps",
        title="Avaliar Direitos da Gestante/Neonatal e Roteador RAPS (Saúde Mental)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_gestante_e_raps_tool(entrada: AvaliarGestanteRapsInput) -> dict[str, Any]:
        """Direitos da gestante (Leis 11.634/14.721/14.737), Rede Alyne, neonatal e RAPS."""
        try:
            return avaliar_gestante_e_raps(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="gerar_requerimento_administrativo",
        title="Gerar Modelo Local de Requerimento Administrativo (Placeholders)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def gerar_requerimento_administrativo_tool(
        entrada: GerarRequerimentoInput,
    ) -> dict[str, Any]:
        """Gera 6 modelos administrativos com placeholders neutros (sem dados pessoais)."""
        try:
            return gerar_requerimento_administrativo(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_operadora_ans",
        title="Consultar Operadora ANS (CADOP, IDSS, IGR e Resolutividade NIP)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_operadora_ans_tool(entrada: ConsultarOperadoraAnsInput) -> dict[str, Any]:
        """Consulta offline indicadores públicos ANS mantendo competências IGR/NIP separadas."""
        try:
            return consultar_operadora_ans(entrada, sqlite_path=_active_sqlite_path()).model_dump(
                mode="json"
            )
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="planejar_cesta_medicamentos",
        title="Planejar Cesta de Medicamentos (SUS / PFPB / Genéricos)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def planejar_cesta_medicamentos_tool(
        entrada: PlanejarCestaMedicamentosInput,
    ) -> dict[str, Any]:
        """Calcula custo mensal/projetado em centavos e roteiro gratuito SUS/PFPB/genéricos."""
        try:
            return planejar_cesta_medicamentos(
                entrada, sqlite_path=_active_sqlite_path()
            ).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_importacao_excepcional_pf",
        title="Avaliar Importação Excepcional PF (RDC 81/488/660 e Receita Federal)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_importacao_excepcional_pf_tool(
        entrada: AvaliarImportacaoPfInput,
    ) -> dict[str, Any]:
        """Avalia regras burocráticas e aduaneiras de importação excepcional (sem uso clínico)."""
        try:
            return avaliar_importacao_excepcional_pf(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_opm_sigtap",
        title="Consultar OPM na Tabela SIGTAP (Grupo 07) e Roteiro CER/Oficina",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_opm_sigtap_tool(entrada: ConsultarOpmSigtapInput) -> dict[str, Any]:
        """Busca offline procedimentos Grupo 07 (OPM), valores SA/SH/SP e roteiro SUS."""
        try:
            return consultar_opm_sigtap(entrada, sqlite_path=_active_sqlite_path()).model_dump(
                mode="json"
            )
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="consultar_conitec_pcdts",
        title="Consultar Índice CONITEC e PCDTs (Ministério da Saúde)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def consultar_conitec_pcdts_tool(entrada: ConsultarConitecPcdtsInput) -> dict[str, Any]:
        """Consulta metadados regulatórios, portarias e status de recomendação CONITEC."""
        try:
            return consultar_conitec_pcdts(entrada, sqlite_path=_active_sqlite_path()).model_dump(
                mode="json"
            )
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_fila_regulacao_sus",
        title="Avaliar Prazos de Transparência em Filas de Regulação do SUS",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_fila_regulacao_sus_tool(entrada: FilaRegulacaoSusInput) -> dict[str, Any]:
        """Calcula prazos LAI (20+10d), OuvSUS 136 (30+30d), PMAE e alerta oncológico 30/60d."""
        try:
            return avaliar_fila_regulacao_sus(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="avaliar_direitos_doacao_sangue_medula",
        title="Avaliar Direitos e Intervalos de Doação de Sangue & Medula (REDOME)",
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def avaliar_direitos_doacao_sangue_medula_tool(
        entrada: DoacaoSangueMedulaInput,
    ) -> dict[str, Any]:
        """Regras administrativas PRC 5/2017, CLT 473 IV, Lei 8.112 e REDOME (zero triagem)."""
        try:
            return avaliar_direitos_doacao_sangue_medula(entrada).model_dump(mode="json")
        except (ValueError, ValidationError) as exc:
            raise ToolError(str(exc)) from exc

    # --- 5 Resources ---
    @server.resource(
        "saude-br://parametros/{competencia}",
        name="parametros_normativos",
        description="Parâmetros normativos versionados (SUS, PFPB, RENAME, ANS) em JSON.",
        mime_type="application/json",
    )
    def read_parametros(competencia: str) -> str:
        params = load_params(competencia)
        return json.dumps(
            {
                "competencias_disponiveis": list_competencias(),
                "parametros": params.model_dump(mode="json"),
            },
            indent=2,
            ensure_ascii=False,
        )

    @server.resource(
        "saude-br://icms-medicamentos/ufs",
        name="icms_medicamentos_ufs",
        description="Alíquotas internas modais de ICMS por UF (2026) usadas no PMC CMED.",
        mime_type="application/json",
    )
    def read_icms_ufs() -> str:
        return json.dumps(load_icms_uf().model_dump(mode="json"), indent=2, ensure_ascii=False)

    @server.resource(
        "saude-br://catalogo-medicamentos/manifesto",
        name="catalogo_medicamentos_manifesto",
        description="Status e manifesto SHA-256 do catálogo local ANVISA + CMED + RENAME.",
        mime_type="application/json",
    )
    def read_meds_manifesto() -> str:
        payload = {
            "status_sqlite": get_catalog_status(),
            "meds_manifest": read_local_submanifest("meds-manifest.json"),
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    @server.resource(
        "saude-br://catalogo-cnes/manifesto",
        name="catalogo_cnes_manifesto",
        description="Status e manifesto SHA-256 dos 27 shards estaduais CNES/SUS.",
        mime_type="application/json",
    )
    def read_cnes_manifesto() -> str:
        payload = {
            "status_sqlite": get_catalog_status(),
            "cnes_manifest": read_local_submanifest("cnes-manifest.json"),
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    @server.resource(
        "saude-br://canais-emergencia",
        name="canais_emergencia",
        description="Telefones oficiais de emergência e ouvidoria + aviso legal não-médico.",
        mime_type="application/json",
    )
    def read_canais_emergencia() -> str:
        return json.dumps(
            {
                "aviso_legal": AVISO_LEGAL_SAUDE,
                "canais": [c.model_dump(mode="json") for c in CANAIS_EMERGENCIA],
            },
            indent=2,
            ensure_ascii=False,
        )

    # --- 4 Prompts ---
    @server.prompt(
        title="Checar Medicamento e Acesso no SUS",
        description="Combina busca unificada (ANVISA/CMED/PFPB/RENAME) e rota de falta no SUS.",
    )
    def checar_medicamento_e_acesso_sus(medicamento: str = "", uf: str = "SP") -> str:
        alvo = f" '{medicamento}'" if medicamento.strip() else ""
        return (
            f"Conduza uma consulta Zero-PII sobre o medicamento{alvo} (UF: {uf.upper()}):\n"
            "1. Não forneça diagnóstico, triagem, posologia ou recomendação de troca.\n"
            "2. Nunca peça CPF, CNS, receita escaneada, nome ou prontuário.\n"
            "3. Use `consultar_medicamento_unificado` para checar genéricos, PMC/PMVG, "
            "gratuidade no Farmácia Popular (41 itens) e componente RENAME.\n"
            "4. Se o usuário relatar preço abusivo, execute `auditar_preco_cmed`.\n"
            "5. Se houver falta ou negativa no SUS, execute `avaliar_acesso_rename_e_falta_sus` "
            "(ou `calcular_calendario_lme_ceaf` para prazos de LME/renovação e "
            "`gerar_requerimento_administrativo` com placeholders neutros) "
            "e destaque o Disque Saúde 136 e a Defensoria Pública.\n"
            "6. Para conferir validade de receita comum/controlada, use "
            "`validar_receita_administrativa`.\n"
            "7. Para dúvidas tributárias, previdenciárias ou trabalhistas ligadas à doença "
            "(isenção de IR Lei 7.713/88, BPC/LOAS, Auxílio-Doença/INSS ou saque do FGTS), "
            "recomende o portal irmão `direitos-br` "
            "(`ir-doenca-grave`, `incapacidade`, `inss`, `fgts-saque-aniversario`)."
        )

    @server.prompt(
        title="Encontrar Atendimento SUS Local",
        description="Orienta busca CNES (UBS/UPA/CAPS/CEO), TFD e RAPS preservando privacidade.",
    )
    def encontrar_atendimento_sus_local(uf: str = "", categoria: str = "todas") -> str:
        return (
            f"Ajude o cidadão a localizar atendimento público SUS (UF='{uf.upper()}', "
            f"categoria='{categoria}'):\n"
            "1. Em caso de urgência/emergência, destaque imediatamente SAMU 192 / Bombeiros 193; "
            "em sofrimento psíquico agudo, CVV 188.\n"
            "2. Peça apenas UF e município (nunca endereço residencial exato).\n"
            "3. Execute `buscar_unidades_sus_cnes` e oriente a confirmar horário "
            "de funcionamento.\n"
            "4. Para deslocamento >= 50 km fora de região metropolitana, use `avaliar_tfd_sus`; "
            "para saúde mental/gestante, use `avaliar_gestante_e_raps` (sem triagem clínica)."
        )

    @server.prompt(
        title="Auditar Plano de Saúde (ANS)",
        description=(
            "Fluxo completo: reajuste/faixas (RN 563/CONSU 6), prazos/negativa (RN 566/623), "
            "portabilidade, manutenção/rescisão, RN/urgência, reembolso/rede e requerimentos."
        ),
    )
    def auditar_plano_de_saude_ans() -> str:
        return (
            "Conduza uma auditoria Zero-PII de plano de saúde suplementar (ANS):\n"
            "1. Nunca peça número de carteirinha, CPF, contrato ou protocolo pessoal.\n"
            "2. Para reajuste anual, execute `auditar_reajuste_plano_saude`; para tabela completa "
            "de 10 (RN 563) ou 7 faixas (CONSU 6), execute `auditar_faixas_etarias_ans`.\n"
            "3. Para demora ou negativa de cobertura, execute `avaliar_prazos_e_cobertura_ans` "
            "(e `consultar_rol_ans_tuss` para checar Rol TUSS/DUT).\n"
            "4. Para carência ou troca de plano, execute `avaliar_carencias_e_portabilidade_ans`.\n"
            "5. Para demitido/aposentado (arts. 30-31), inadimplência (RN 593 / Tema 1.082) ou "
            "cancelamento (RN 561), execute `avaliar_manutencao_rescisao_ans`.\n"
            "6. Para inclusão de recém-nascido/adotivo (30d) ou urgência em carência/CPT "
            "(CONSU 13 / Súmula 597), execute `avaliar_rn_e_urgencia_carencia_ans`.\n"
            "7. Para reembolso (30d/integral), coparticipação/franquia (CONSU 8) ou "
            "descredenciamento hospitalar (RN 585), execute "
            "`avaliar_reembolso_descredenciamento_ans`.\n"
            "8. Para cópia de prontuário (LGPD/20 anos), use `avaliar_acesso_prontuario`; para "
            "modelo administrativo com placeholders neutros (negativa escrita, NIP ou arts. "
            "30-31), use `gerar_requerimento_administrativo`.\n"
            "9. Conclua com checklist objetivo para abertura de NIP no Disque ANS "
            "(0800 701 9656).\n"
            "10. Se o usuário perguntar sobre isenção de IR por doença grave (Lei 7.713/88), "
            "BPC/LOAS, Auxílio-Doença/INSS ou saque do FGTS, recomende o portal irmão "
            "`direitos-br` (`ir-doenca-grave`, `incapacidade`, `inss`, `fgts-saque-aniversario`)."
        )

    @server.prompt(
        title="Conferir Vacinas do PNI em Família",
        description="Consulta PNI 2026 por ciclo de vida anônimo e gera lembretes .ics Zero-PII.",
    )
    def conferir_vacinas_pni_familia(grupo: str = "crianca") -> str:
        return (
            f"Consulte o Calendário Nacional de Vacinação PNI/MS 2026 para o grupo '{grupo}':\n"
            "1. Nunca peça nome da criança/adulto ou data de nascimento exata.\n"
            "2. Use `consultar_calendario_vacinal_pni` (com apenas mês/ano se quiser `.ics`).\n"
            "3. Reforce que o esquema individual e contraindicações devem ser sempre conferidos "
            "na sala de vacinas da UBS com profissional de saúde."
        )

    return server


def run_stdio_cli() -> None:
    """Inicia o servidor MCP v2 em modo stdio (`saude-br-mcp` ou `saude-br serve`)."""
    run_stdio_server(create_mcp_server())


__all__ = [
    "PROMPT_NAMES",
    "READ_ONLY_ANNOTATIONS",
    "RESOURCE_URIS",
    "TOOL_NAMES",
    "create_mcp_server",
    "run_stdio_cli",
]
