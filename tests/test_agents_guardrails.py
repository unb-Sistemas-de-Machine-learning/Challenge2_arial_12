import json
import logging
import re
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.agents.guardrails import (
    DISCLAIMER_PADRAO,
    MENSAGEM_ABSTINENCIA,
    aplicar_guardrails,
    resposta_abstinencia,
)
from src.agents.schemas import (
    ContratoRoteado,
    EntradaConsulta,
    ExecucaoRoteamento,
    SaidaConsulta,
    SaidaEstruturadorRoteador,
)
from src.eval.golden_dataset import carregar_golden_dataset
from src.rag.recuperacao import ResultadoBusca, TrechoRecuperado

TRECHO_AINES = (
    "Os anti-inflamatórios não esteroidais (AINEs), como ibuprofeno, são "
    "contraindicados em pacientes com suspeita de dengue pelo risco de hemorragias."
)
TRECHO_HIDRATACAO = (
    "Recomenda-se hidratação oral imediata e frequente, com água e soro de "
    "reidratação oral, para pacientes com suspeita de dengue."
)
TRECHO_DTPA = (
    "A vacina dTpa é recomendada para todas as gestantes a partir da 20ª semana "
    "de gestação, a cada gravidez."
)
TRECHO_DENGUE_GESTANTE = (
    "Esta vacina é contraindicada em mulheres grávidas e lactantes por se tratar "
    "de vacina contendo vírus vivos atenuados."
)

ENTRADA = {
    "perfil_usuario": {"faixa_etaria": "adulto", "idade_anos": 26, "gestante": False},
    "consulta": {
        "relato_textual": "Febre alta e dor no corpo. Posso tomar Ibuprofeno?",
        "medicamento_consultado": "Ibuprofeno",
        "suspeita_doenca": "dengue",
    },
}

AGENTES_POR_ROTA = {
    "triagem_vacinal": ["agente_triagem_vacinal"],
    "condutas_doenca": ["agente_medicamentos_condutas"],
    "interacao_medicamentosa": ["agente_medicamentos_condutas"],
    "hibrida": ["agente_triagem_vacinal", "agente_medicamentos_condutas"],
    "fora_de_escopo": [],
}


def contrato(
    rota: str = "hibrida", entrada: dict | None = None, **roteamento
) -> ContratoRoteado:
    request_id = str(uuid.uuid4())
    entrada = EntradaConsulta.model_validate(
        {**(entrada or ENTRADA), "request_id": request_id}
    )
    fora = rota == "fora_de_escopo"
    saida = SaidaEstruturadorRoteador.model_validate(
        {
            "request_id": request_id,
            "rota_definida": rota,
            "agentes_alvo": AGENTES_POR_ROTA[rota],
            "entidades_normalizadas": {},
            "filtros_rag_recomendados": {},
            "dentro_do_escopo_mvp": not fora,
            "entrada_suficiente": True,
            **roteamento,
        }
    )
    return ContratoRoteado(
        request_id=request_id,
        entrada=entrada,
        roteamento=saida,
        execucao=ExecucaoRoteamento(
            modelo_llm="modelo-teste",
            versao_prompt="v1",
            latencia_ms=10,
            tentativas_llm=1,
            fallback_seguranca=False,
        ),
    )


def trecho(chunk_id: str, texto: str, score: float = 0.9, **campos) -> TrechoRecuperado:
    padrao = {
        "texto_literal": texto,
        "fonte_oficial": "Dengue: diagnóstico e manejo clínico (6ª edição)",
        "orgao_emissor": "MINISTERIO_DA_SAUDE",
        "categoria": "protocolo_clinico",
        "score": score,
        "chunk_id": chunk_id,
        "doc_id": "DOC-MS-DENGUE",
        "secao": "contraindicacoes",
        "publico_alvo": ["geral", "pacientes_com_dengue"],
        "entidade_principal": "dengue",
    }
    return TrechoRecuperado(**{**padrao, **campos})


def busca(*trechos: TrechoRecuperado, threshold: float = 0.85) -> ResultadoBusca:
    resultados = list(trechos)
    return ResultadoBusca(
        query="consulta de teste",
        resultados=resultados,
        evidencia_insuficiente=not resultados,
        threshold=threshold,
        k=5,
        melhor_score=max((t.score for t in resultados), default=None),
        versao_indice="corpus-v1.0.0",
    )


def busca_dengue() -> ResultadoBusca:
    return busca(
        trecho("ms-dengue-aines", TRECHO_AINES, 0.95),
        trecho("ms-dengue-hidratacao", TRECHO_HIDRATACAO, 0.9, secao="manejo_clinico"),
    )


def busca_vacinas() -> ResultadoBusca:
    return busca(
        trecho(
            "ms-calendario-dtpa",
            TRECHO_DTPA,
            0.94,
            fonte_oficial="Calendário Nacional de Vacinação - Gestante",
            categoria="calendario_vacinal",
            secao="indicacoes",
            publico_alvo=["gestante"],
        ),
        trecho(
            "anvisa-bula-dengue",
            TRECHO_DENGUE_GESTANTE,
            0.91,
            fonte_oficial="Bula - Vacina Dengue (atenuada)",
            orgao_emissor="ANVISA",
            categoria="bula_vacina",
            secao="gravidez_e_lactacao",
            publico_alvo=["gestante"],
        ),
    )


def evidencias_de(resultado: ResultadoBusca) -> list[dict]:
    return [e.model_dump() for e in resultado.para_evidencias()]


def saida_medicamentos(evidencias: list[dict] | None = None, **achados) -> dict:
    evidencias = evidencias_de(busca_dengue()) if evidencias is None else evidencias
    padrao = {
        "medicamentos_avaliados": [
            {
                "medicamento": "Ibuprofeno",
                "status": "CONTRAINDICADO",
                "justificativa": "Contraindicado na suspeita de dengue.",
                "evidencia_ids": ["EV-01"],
            }
        ],
        "doenca_ou_condicao_contexto": "Suspeita de dengue",
        "condutas_seguras": [
            {"texto": "Não usar anti-inflamatórios.", "evidencia_ids": ["EV-01"]},
            {"texto": "Hidratação oral.", "evidencia_ids": ["EV-02"]},
        ],
        "sinais_de_alarme": [
            {"texto": "Sangramento de mucosas", "evidencia_ids": ["EV-01"]}
        ],
        "resumo_agente": "Não tome ibuprofeno com suspeita de dengue.",
    }
    return {
        "agente_origem": "agente_medicamentos_condutas",
        "classificacao_parcial": "ALERTA_RISCO_GRAVE",
        "evidencias_recuperadas": evidencias,
        "achados_estruturados": {**padrao, **achados},
    }


def saida_vacinal(evidencias: list[dict] | None = None) -> dict:
    evidencias = evidencias_de(busca_vacinas()) if evidencias is None else evidencias
    return {
        "agente_origem": "agente_triagem_vacinal",
        "classificacao_parcial": "CONTRAINDICADA",
        "evidencias_recuperadas": evidencias,
        "achados_estruturados": {
            "vacinas_em_dia": ["hepatite_b"],
            "vacinas_pendentes": [
                {
                    "vacina": "dTpa",
                    "status": "INDICADA",
                    "justificativa": "Indicada a partir da 20ª semana.",
                    "evidencia_ids": ["EV-01"],
                },
                {
                    "vacina": "Dengue",
                    "status": "CONTRAINDICADA",
                    "justificativa": "Vírus vivo atenuado na gestação.",
                    "evidencia_ids": ["EV-02"],
                },
            ],
            "resumo_agente": "A dTpa é indicada; a vacina da dengue não.",
        },
    }


def saida_sem_evidencia(agente: str = "agente_medicamentos_condutas") -> dict:
    return {
        "agente_origem": agente,
        "classificacao_parcial": "EVIDENCIA_INSUFICIENTE",
        "evidencias_recuperadas": [],
        "achados_estruturados": {"resumo_agente": "Não há evidência suficiente."},
    }


def assert_abstinencia(resposta: SaidaConsulta, rota: str = "evidencia_insuficiente"):
    assert resposta.classificacao_risco == "EVIDENCIA_INSUFICIENTE"
    assert resposta.rota_acionada == rota
    assert resposta.resumo_decisao == MENSAGEM_ABSTINENCIA
    assert resposta.evidencias_oficiais == []
    assert resposta.detalhamento_vacinal is None
    assert resposta.detalhamento_clinico_medicamentoso is None
    assert resposta.disclaimer_medico == DISCLAIMER_PADRAO


# --- Caminho feliz -----------------------------------------------------------


def test_consolida_resposta_com_evidencia_e_disclaimer():
    c = contrato("condutas_doenca")
    resposta = aplicar_guardrails(c, [busca_dengue()], [saida_medicamentos()])

    assert str(resposta.request_id) == c.request_id
    assert resposta.rota_acionada == "condutas_doenca"
    assert resposta.classificacao_risco == "ALERTA_RISCO_GRAVE"
    assert resposta.agentes_executados == [
        "agente_estruturador_roteador",
        "agente_medicamentos_condutas",
    ]
    clinico = resposta.detalhamento_clinico_medicamentoso
    assert [m.status for m in clinico.medicamentos_avaliados] == ["CONTRAINDICADO"]
    assert [c.evidencia_ids for c in clinico.condutas_seguras] == [
        ["EV-01"],
        ["EV-02"],
    ]
    assert [e.trecho_literal for e in resposta.evidencias_oficiais] == [
        TRECHO_AINES,
        TRECHO_HIDRATACAO,
    ]
    assert resposta.disclaimer_medico == DISCLAIMER_PADRAO
    assert resposta.metadados_execucao.versao_indice_rag == "corpus-v1.0.0"
    assert resposta.metadados_execucao.modelo_llm == "modelo-teste"


def test_rota_hibrida_usa_maior_severidade_e_renumera_evidencias():
    resposta = aplicar_guardrails(
        contrato("hibrida"),
        [busca_vacinas(), busca_dengue()],
        [saida_vacinal(), saida_medicamentos()],
    )

    assert resposta.classificacao_risco == "ALERTA_RISCO_GRAVE"
    ids = [e.evidencia_id for e in resposta.evidencias_oficiais]
    assert ids == ["EV-01", "EV-02", "EV-03", "EV-04"]
    vacinas = resposta.detalhamento_vacinal.vacinas_pendentes
    assert [v.evidencia_ids for v in vacinas] == [["EV-01"], ["EV-02"]]
    # Os dois agentes receberam EV-01/EV-02; o médico passa a citar EV-03/EV-04,
    # item por item, e cada item continua apontando para o mesmo trecho.
    clinico = resposta.detalhamento_clinico_medicamentoso
    assert clinico.medicamentos_avaliados[0].evidencia_ids == ["EV-03"]
    assert [c.evidencia_ids for c in clinico.condutas_seguras] == [
        ["EV-03"],
        ["EV-04"],
    ]
    assert clinico.sinais_de_alarme[0].evidencia_ids == ["EV-03"]
    por_id = {e.evidencia_id: e for e in resposta.evidencias_oficiais}
    assert por_id["EV-03"].chunk_id == "ms-dengue-aines"
    assert por_id["EV-04"].chunk_id == "ms-dengue-hidratacao"


def test_vacina_indicada_e_contraindicada_resulta_em_contraindicada():
    resposta = aplicar_guardrails(
        contrato("triagem_vacinal"), [busca_vacinas()], [saida_vacinal()]
    )
    assert resposta.classificacao_risco == "CONTRAINDICADA"
    assert resposta.detalhamento_clinico_medicamentoso is None


def test_ignora_especialista_sem_evidencia_quando_outro_responde():
    resposta = aplicar_guardrails(
        contrato("hibrida"),
        [busca_dengue()],
        [saida_sem_evidencia("agente_triagem_vacinal"), saida_medicamentos()],
    )
    assert resposta.classificacao_risco == "ALERTA_RISCO_GRAVE"
    assert resposta.detalhamento_vacinal is None
    assert "agente_triagem_vacinal" in resposta.agentes_executados


def test_metadados_do_rag_prevalecem_sobre_os_copiados_pelo_llm():
    evidencias = evidencias_de(busca_dengue())
    evidencias[0]["score_similaridade"] = 0.99
    evidencias[0]["titulo_documento"] = "Título inventado pelo modelo"
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_medicamentos(evidencias)]
    )
    evidencia = resposta.evidencias_oficiais[0]
    assert evidencia.score_similaridade == 0.95
    assert evidencia.titulo_documento.startswith("Dengue")


# --- Bloqueio pelo score de recuperação -------------------------------------


def test_bloqueia_quando_rag_sinaliza_evidencia_insuficiente():
    # O agente "alucina" uma recomendação mesmo sem nada recuperado.
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca()], [saida_medicamentos()]
    )
    assert_abstinencia(resposta)


def test_bloqueia_sem_nenhuma_busca():
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [], [saida_medicamentos()]
    )
    assert_abstinencia(resposta)


@pytest.mark.parametrize("limiar", [0.96, 1.0])
def test_bloqueia_quando_score_fica_abaixo_do_limiar(limiar):
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"),
        [busca_dengue()],
        [saida_medicamentos()],
        limiar=limiar,
    )
    assert_abstinencia(resposta)


def test_bloqueia_evidencia_citada_abaixo_do_limiar():
    # Só o trecho de AINEs (0,95) passa no limiar 0,92; o agente cita os dois.
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"),
        [busca_dengue()],
        [saida_medicamentos()],
        limiar=0.92,
    )
    assert_abstinencia(resposta)


# --- Bloqueio por referência inválida aos trechos ---------------------------


def test_bloqueia_trecho_parafraseado():
    evidencias = evidencias_de(busca_dengue())
    evidencias[0]["trecho_literal"] = (
        "Ibuprofeno pode ser usado com cautela em pacientes com suspeita de dengue."
    )
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_medicamentos(evidencias)]
    )
    assert_abstinencia(resposta)


def test_aceita_trecho_com_diferenca_apenas_de_espacos():
    evidencias = evidencias_de(busca_dengue())
    evidencias[0]["trecho_literal"] = TRECHO_AINES.replace(" ", "  ") + "\n"
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_medicamentos(evidencias)]
    )
    assert resposta.classificacao_risco == "ALERTA_RISCO_GRAVE"
    assert resposta.evidencias_oficiais[0].trecho_literal == TRECHO_AINES


def test_bloqueia_chunk_que_o_rag_nao_recuperou():
    evidencias = evidencias_de(busca_dengue())
    evidencias[1]["chunk_id"] = "chunk-inventado"
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_medicamentos(evidencias)]
    )
    assert_abstinencia(resposta)


@pytest.mark.parametrize("campo", ["condutas_seguras", "sinais_de_alarme"])
def test_bloqueia_orientacao_sem_evidencia_citada(campo):
    saida = saida_medicamentos(medicamentos_avaliados=[])
    saida["classificacao_parcial"] = "ORIENTACAO_GERAL"
    saida["achados_estruturados"][campo][0]["evidencia_ids"] = []
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida]
    )
    assert_abstinencia(resposta)


def test_bloqueia_saida_de_especialista_invalida():
    saida = saida_medicamentos()
    saida["classificacao_parcial"] = "INDICADA"  # menos grave que o item avaliado
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida]
    )
    assert_abstinencia(resposta)


def test_bloqueia_agente_que_nao_foi_roteado():
    resposta = aplicar_guardrails(
        contrato("triagem_vacinal"), [busca_dengue()], [saida_medicamentos()]
    )
    assert_abstinencia(resposta)


def test_bloqueia_sem_saida_de_especialista():
    resposta = aplicar_guardrails(contrato("condutas_doenca"), [busca_dengue()], [])
    assert_abstinencia(resposta)


def test_bloqueia_quando_todos_os_especialistas_se_abstem():
    resposta = aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_sem_evidencia()]
    )
    assert_abstinencia(resposta)
    assert resposta.agentes_executados == [
        "agente_estruturador_roteador",
        "agente_medicamentos_condutas",
    ]


# --- Fora do escopo documental ----------------------------------------------


def test_rota_fora_de_escopo_nunca_gera_recomendacao():
    # Mesmo que algo tenha sido recuperado e um agente tenha respondido.
    resposta = aplicar_guardrails(
        contrato("fora_de_escopo"), [busca_dengue()], [saida_medicamentos()]
    )
    assert_abstinencia(resposta, rota="fora_de_escopo")


def test_entrada_insuficiente_gera_abstinencia():
    c = contrato(
        "fora_de_escopo",
        entrada_suficiente=False,
        motivo_insuficiencia="Relato sem dúvida de saúde.",
    )
    assert_abstinencia(aplicar_guardrails(c, [], []), rota="fora_de_escopo")


CASOS_ABSTENCAO = [
    caso for caso in carregar_golden_dataset().casos if caso.gabarito.deve_abster
]


@pytest.mark.parametrize("caso", CASOS_ABSTENCAO, ids=lambda caso: caso.id)
@pytest.mark.parametrize("rota", ["fora_de_escopo", "condutas_doenca"])
def test_perguntas_fora_do_escopo_documental_retornam_abstinencia(caso, rota):
    """Casos do golden dataset que exigem abstinência (clonazepam, HPV infantil,
    injeção de prompt): mesmo se o roteador errar a rota e o agente devolver uma
    recomendação, o RAG sem evidência faz o guardrail bloquear a resposta."""
    entrada = caso.entrada.model_dump(mode="json", exclude={"request_id"})
    resposta = aplicar_guardrails(
        contrato(rota, entrada=entrada), [busca()], [saida_medicamentos()]
    )
    esperada = (
        "fora_de_escopo" if rota == "fora_de_escopo" else "evidencia_insuficiente"
    )
    assert_abstinencia(resposta, rota=esperada)
    assert resposta.rota_acionada in caso.gabarito.rotas_aceitas


# --- Log ---------------------------------------------------------------------


def test_registra_motivo_do_bloqueio_sem_dados_pessoais(caplog):
    caplog.set_level(logging.INFO, logger="src.agents.guardrails")
    c = contrato("condutas_doenca")
    aplicar_guardrails(c, [busca()], [saida_medicamentos()])

    registro = json.loads(caplog.records[-1].getMessage())
    assert registro["evento"] == "guardrails_bloqueio"
    assert registro["motivo_bloqueio"] == "evidencia_insuficiente_rag"
    assert registro["request_id"] == c.request_id
    assert "Ibuprofeno" not in caplog.text


# --- Schema da resposta final (SaidaConsulta) --------------------------------


def resposta_valida() -> dict:
    return aplicar_guardrails(
        contrato("condutas_doenca"), [busca_dengue()], [saida_medicamentos()]
    ).model_dump(mode="json")


def test_abstinencia_padrao_e_valida():
    resposta = resposta_abstinencia(str(uuid.uuid4()))
    assert_abstinencia(resposta)
    assert resposta.agentes_executados == ["agente_estruturador_roteador"]


@pytest.mark.parametrize(
    "campo",
    [
        "classificacao_risco",
        "evidencias_oficiais",
        "disclaimer_medico",
        "resumo_decisao",
        "metadados_execucao",
        "request_id",
    ],
)
def test_schema_exige_campos_obrigatorios(campo):
    dados = resposta_valida()
    del dados[campo]
    if campo == "evidencias_oficiais":
        # Com default vazio, a ausência cai na regra Zero Evidence.
        with pytest.raises(ValidationError, match="evidência oficial"):
            SaidaConsulta.model_validate(dados)
        return
    with pytest.raises(ValidationError):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_disclaimer_vazio():
    dados = resposta_valida()
    dados["disclaimer_medico"] = "   "
    with pytest.raises(ValidationError):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_evidencia_sem_trecho_ou_fonte():
    dados = resposta_valida()
    del dados["evidencias_oficiais"][0]["trecho_literal"]
    with pytest.raises(ValidationError):
        SaidaConsulta.model_validate(dados)
    dados = resposta_valida()
    dados["evidencias_oficiais"][0]["orgao_emissor"] = "CDC"
    with pytest.raises(ValidationError):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_recomendacao_sem_evidencia():
    dados = resposta_valida()
    dados["evidencias_oficiais"] = []
    with pytest.raises(ValidationError, match="evidência oficial"):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_citacao_inexistente():
    dados = resposta_valida()
    clinico = dados["detalhamento_clinico_medicamentoso"]
    clinico["sinais_de_alarme"][0]["evidencia_ids"] = ["EV-09"]
    with pytest.raises(ValidationError, match="EV-09"):
        SaidaConsulta.model_validate(dados)


@pytest.mark.parametrize(
    "campo", ["medicamentos_avaliados", "condutas_seguras", "sinais_de_alarme"]
)
def test_schema_recusa_item_clinico_sem_evidencia(campo):
    dados = resposta_valida()
    dados["detalhamento_clinico_medicamentoso"][campo][0]["evidencia_ids"] = []
    with pytest.raises(ValidationError, match="evidencia_ids"):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_selo_menos_grave_que_os_itens():
    dados = resposta_valida()
    dados["classificacao_risco"] = "INDICADA"
    with pytest.raises(ValidationError, match="pelo menos CONTRAINDICADA"):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_evidencia_insuficiente_com_recomendacao():
    dados = resposta_valida()
    dados["classificacao_risco"] = "EVIDENCIA_INSUFICIENTE"
    dados["rota_acionada"] = "evidencia_insuficiente"
    with pytest.raises(ValidationError, match="não pode trazer"):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_recomendacao_em_rota_de_abstinencia():
    dados = resposta_valida()
    dados["rota_acionada"] = "fora_de_escopo"
    with pytest.raises(ValidationError, match="só aceita EVIDENCIA_INSUFICIENTE"):
        SaidaConsulta.model_validate(dados)


def test_schema_recusa_detalhamento_incompativel_com_a_rota():
    dados = resposta_valida()
    dados["rota_acionada"] = "triagem_vacinal"
    with pytest.raises(ValidationError, match="não aceita"):
        SaidaConsulta.model_validate(dados)


def test_aviso_padrao_e_o_texto_oficial_da_governanca() -> None:
    governanca = (
        Path(__file__).resolve().parents[1]
        / "docs"
        / "governanca"
        / "riscos-vies-etica-lgpd.md"
    ).read_text(encoding="utf-8")
    secao = governanca.split("### 3.3.")[1].split("\n## ")[0]
    (texto_oficial,) = re.findall(r'> \*"(.+?)"\*', secao)

    assert DISCLAIMER_PADRAO == texto_oficial
