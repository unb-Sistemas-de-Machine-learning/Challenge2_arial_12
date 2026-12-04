"""Orquestrador da consulta (issue #21).

Faz o caminho inteiro de uma pergunta: o Agente Estruturador/Roteador lê a
entrada e escolhe os agentes, cada agente escolhido responde com o RAG e os
guardrails montam a resposta final da Seção 5 do contrato
(``docs/arquitetura/contrato-json-e-metadados-rag.md``), ou a abstinência.

Erros técnicos (LLM fora do ar, índice indisponível) sobem como estão, para a
API responder ``503``. Conteúdo ruim dos agentes não é erro: os guardrails
transformam em abstinência.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

from src.agents.estruturador_roteador import estruturar_e_rotear
from src.agents.guardrails import aplicar_guardrails
from src.agents.imunizacao import avaliar_imunizacao
from src.agents.llm import ClienteLLM
from src.agents.medicamentos_condutas import responder_medicamentos_condutas
from src.agents.schemas import (
    AgenteEspecialista,
    ContratoRoteado,
    EntradaConsulta,
    SaidaConsulta,
)
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca


class RecuperadorQueGuarda:
    """Repassa as buscas ao recuperador real e guarda cada resultado.

    Os guardrails só aceitam uma fonte que veio de uma busca de verdade, por
    isso recebem tudo o que os agentes buscaram.
    """

    def __init__(self, recuperador: Any) -> None:
        self._recuperador = recuperador
        self.buscas: list[ResultadoBusca] = []

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca:
        if k is None:
            resultado = self._recuperador.buscar(query, filtros=filtros)
        else:
            resultado = self._recuperador.buscar(query, filtros=filtros, k=k)
        self.buscas.append(resultado)
        return resultado


AGENTES: dict[AgenteEspecialista, Callable[[ContratoRoteado, Any], Any]] = {
    "agente_triagem_vacinal": avaliar_imunizacao,
    "agente_medicamentos_condutas": responder_medicamentos_condutas,
}


def consultar(
    entrada: EntradaConsulta | Mapping[str, Any],
    *,
    recuperador: Any,
    cliente_llm: ClienteLLM | None = None,
) -> SaidaConsulta:
    """Responde a consulta passando por estruturador, agentes e guardrails.

    ``recuperador`` é o cliente do RAG (``Recuperador`` em produção). Sem
    ``cliente_llm``, o estruturador usa o LLM configurado no ambiente.
    """
    inicio = time.perf_counter()
    contrato = estruturar_e_rotear(
        dict(entrada) if isinstance(entrada, Mapping) else entrada, cliente_llm
    )
    guarda = RecuperadorQueGuarda(recuperador)
    saidas = [
        AGENTES[agente](contrato, guarda) for agente in contrato.roteamento.agentes_alvo
    ]
    latencia_ms = int((time.perf_counter() - inicio) * 1000)
    return aplicar_guardrails(contrato, guarda.buscas, saidas, latencia_ms=latencia_ms)
