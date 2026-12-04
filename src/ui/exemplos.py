"""Respostas de exemplo do painel de resposta (issue #17).

São cinco respostas no formato da Seção 5 do contrato
(``docs/arquitetura/contrato-json-e-metadados-rag.md``), uma para cada valor
de ``classificacao_risco``. Servem aos testes e à pré-visualização do painel
enquanto a API (issue #21) não existe.

Todos os textos são fictícios e neutros: não citam vacina, remédio ou doença
reais e **não são orientação de saúde**. Os campos de vocabulário fechado
(órgão emissor, categoria, seção) usam valores válidos do contrato, mas o
título de cada documento deixa claro que ele é fictício.
"""

from __future__ import annotations

import copy
import os

from src.ui.cliente import DISCLAIMER_PADRAO

VARIAVEL_PREVISUALIZACAO = "EVIDENCIA_PREVISUALIZACAO"
TIMESTAMP_EXEMPLO = "2026-11-30T12:00:00Z"


def previsualizacao_ativa() -> bool:
    """Indica se a pré-visualização do painel está ligada (valor ``1``)."""
    return os.environ.get(VARIAVEL_PREVISUALIZACAO, "").strip() == "1"


def _evidencia(numero: int, orgao_emissor: str, categoria: str, secao: str) -> dict:
    return {
        "evidencia_id": f"EV-0{numero}",
        "chunk_id": f"exemplo-ficticio-0{numero}",
        "orgao_emissor": orgao_emissor,
        "titulo_documento": f"Documento fictício de teste {numero}",
        "categoria": categoria,
        "secao": secao,
        "publico_alvo": ["geral"],
        "trecho_literal": (
            f"Trecho fictício de teste da evidência EV-0{numero}, sem conteúdo clínico."
        ),
        "score_similaridade": 0.9,
    }


def _vacina(letra: str, status: str, evidencia_id: str) -> dict:
    return {
        "vacina": f"Vacina fictícia {letra}",
        "status": status,
        "justificativa": f"Justificativa fictícia de teste da vacina {letra}.",
        "evidencia_ids": [evidencia_id],
    }


def _medicamento(letra: str, status: str, evidencia_id: str) -> dict:
    return {
        "medicamento": f"Medicamento fictício {letra}",
        "status": status,
        "justificativa": f"Justificativa fictícia de teste do medicamento {letra}.",
        "evidencia_ids": [evidencia_id],
    }


def _orientacao(tipo: str, numero: int, evidencia_id: str) -> dict:
    return {
        "texto": f"Texto fictício de teste {tipo} {numero}.",
        "evidencia_ids": [evidencia_id],
    }


def _resposta(
    numero: int,
    classificacao: str,
    rota: str,
    agentes: list[str],
    *,
    vacinal: dict | None = None,
    clinico: dict | None = None,
    evidencias: list[dict] | None = None,
) -> dict:
    return {
        "request_id": f"00000000-0000-4000-8000-00000000000{numero}",
        "timestamp_resposta": TIMESTAMP_EXEMPLO,
        "rota_acionada": rota,
        "agentes_executados": ["agente_estruturador_roteador", *agentes],
        "classificacao_risco": classificacao,
        "resumo_decisao": (
            f"Resumo fictício de teste do selo {classificacao}. "
            "Não é orientação de saúde."
        ),
        "detalhamento_vacinal": vacinal,
        "detalhamento_clinico_medicamentoso": clinico,
        "evidencias_oficiais": evidencias or [],
        "disclaimer_medico": DISCLAIMER_PADRAO,
        "metadados_execucao": {
            "versao_pipeline": "exemplo",
            "versao_prompt": None,
            "versao_indice_rag": None,
            "modelo_llm": None,
            "latencia_ms": 0,
        },
    }


EXEMPLOS: dict[str, dict] = {
    # O caso mais simples: uma vacina indicada.
    "INDICADA": _resposta(
        1,
        "INDICADA",
        "triagem_vacinal",
        ["agente_triagem_vacinal"],
        vacinal={
            "vacinas_em_dia": ["Vacina fictícia Z"],
            "vacinas_pendentes": [_vacina("A", "INDICADA", "EV-01")],
        },
        evidencias=[
            _evidencia(1, "MINISTERIO_DA_SAUDE", "calendario_vacinal", "indicacoes"),
        ],
    ),
    # Uma indicada e outra contraindicada: vence a mais grave.
    "CONTRAINDICADA": _resposta(
        2,
        "CONTRAINDICADA",
        "triagem_vacinal",
        ["agente_triagem_vacinal"],
        vacinal={
            "vacinas_em_dia": [],
            "vacinas_pendentes": [
                _vacina("A", "INDICADA", "EV-01"),
                _vacina("B", "CONTRAINDICADA", "EV-02"),
            ],
        },
        evidencias=[
            _evidencia(1, "MINISTERIO_DA_SAUDE", "calendario_vacinal", "indicacoes"),
            _evidencia(2, "ANVISA", "bula_vacina", "contraindicacoes"),
        ],
    ),
    # Rota híbrida: os dois blocos de detalhamento ao mesmo tempo.
    "ALERTA_RISCO_GRAVE": _resposta(
        3,
        "ALERTA_RISCO_GRAVE",
        "hibrida",
        ["agente_triagem_vacinal", "agente_medicamentos_condutas"],
        vacinal={
            "vacinas_em_dia": [],
            "vacinas_pendentes": [_vacina("C", "AVALIAR_COM_MEDICO", "EV-01")],
        },
        clinico={
            "medicamentos_avaliados": [
                _medicamento("B", "CONTRAINDICADO", "EV-02"),
                _medicamento("D", "INDICADO", "EV-03"),
            ],
            "doenca_ou_condicao_contexto": "Condição fictícia de teste",
            "condutas_seguras": [
                _orientacao("da conduta", 1, "EV-02"),
                _orientacao("da conduta", 2, "EV-03"),
            ],
            "sinais_de_alarme": [
                _orientacao("do sinal", 1, "EV-02"),
                _orientacao("do sinal", 2, "EV-02"),
            ],
        },
        evidencias=[
            _evidencia(1, "MINISTERIO_DA_SAUDE", "nota_tecnica", "esquema_vacinal"),
            _evidencia(2, "ANVISA", "bula_medicamento", "contraindicacoes"),
            _evidencia(3, "ANVISA", "bula_medicamento", "indicacoes"),
        ],
    ),
    # Bloco clínico só com condutas, sem remédio avaliado (rota de condutas).
    "ORIENTACAO_GERAL": _resposta(
        4,
        "ORIENTACAO_GERAL",
        "condutas_doenca",
        ["agente_medicamentos_condutas"],
        clinico={
            "medicamentos_avaliados": [],
            "doenca_ou_condicao_contexto": "Condição fictícia de teste",
            "condutas_seguras": [
                _orientacao("da conduta", 1, "EV-01"),
                _orientacao("da conduta", 2, "EV-01"),
            ],
            "sinais_de_alarme": [],
        },
        evidencias=[
            _evidencia(
                1, "MINISTERIO_DA_SAUDE", "protocolo_clinico", "condutas_gerais"
            ),
        ],
    ),
    # Sem fonte, sem recomendação (Seção 5.2, regra 1).
    "EVIDENCIA_INSUFICIENTE": _resposta(
        5,
        "EVIDENCIA_INSUFICIENTE",
        "evidencia_insuficiente",
        [],
    ),
}


def exemplo(classificacao: str) -> dict:
    """Cópia da resposta de exemplo do selo pedido (a tela pode alterá-la)."""
    return copy.deepcopy(EXEMPLOS[classificacao])
