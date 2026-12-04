"""Orquestra uma consulta de ponta a ponta: roteador, especialistas e guardrails.

Liga numa só chamada as peças das issues #13 (Estruturador/Roteador), #15
(Triagem Vacinal), #16 (Medicamentos e Condutas) e #19 (guardrails). O LLM só é
chamado pelo roteador. Os especialistas consultam o RAG, e os guardrails
conferem cada citação com os trechos que o RAG de fato devolveu.

``executar_consulta`` é usada pelo benchmark da issue #18 e é o ponto de
entrada previsto para a API REST (issue #21). Falhas técnicas sobem como
exceção: ``ErroLLM`` (provedor indisponível) e ``ErroRecuperacao`` (índice
indisponível) viram ``503`` na API. Problemas no conteúdo gerado viram
resposta *fail-safe* nos guardrails.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Protocol

from src.agents.estruturador_roteador import estruturar_e_rotear
from src.agents.guardrails import SaidaEspecialista, aplicar_guardrails
from src.agents.imunizacao import avaliar_imunizacao
from src.agents.medicamentos_condutas import responder_medicamentos_condutas
from src.agents.schemas import (
    ROTAS_DE_ABSTINENCIA,
    ContratoRoteado,
    EntradaConsulta,
    SaidaConsulta,
)

if TYPE_CHECKING:
    from src.agents.llm import ClienteLLM
    from src.rag.recuperacao import FiltrosBusca, ResultadoBusca


class RecuperadorRAG(Protocol):
    """O que os especialistas usam do motor RAG (``src.rag.recuperacao``)."""

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca: ...


@dataclass(frozen=True)
class ExecucaoConsulta:
    """Resposta final e os passos intermediários, para auditoria e avaliação."""

    contrato: ContratoRoteado
    resposta: SaidaConsulta
    buscas: tuple[ResultadoBusca, ...]
    saidas_especialistas: tuple[SaidaEspecialista, ...]
    latencia_ms: int


@dataclass
class _BuscasRegistradas:
    """Repassa as buscas ao RAG e guarda os resultados para os guardrails."""

    recuperador: RecuperadorRAG
    buscas: list[ResultadoBusca] = field(default_factory=list)

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca:
        extra: dict[str, Any] = {} if k is None else {"k": k}
        resultado = self.recuperador.buscar(query, filtros=filtros, **extra)
        self.buscas.append(resultado)
        return resultado


def executar_consulta(
    entrada: EntradaConsulta | dict[str, Any],
    cliente: ClienteLLM | None = None,
    recuperador: RecuperadorRAG | None = None,
    *,
    hoje: date | None = None,
) -> ExecucaoConsulta:
    """Roteia a consulta, aciona os especialistas e aplica os guardrails.

    Sem ``recuperador``, abre a base vetorial local (``data/vectorstore``) só
    quando algum especialista for acionado. ``hoje`` fixa a data usada na
    triagem vacinal (útil para avaliações reproduzíveis).
    """
    inicio = time.perf_counter()
    contrato = estruturar_e_rotear(entrada, cliente)
    roteamento = contrato.roteamento

    saidas: list[SaidaEspecialista] = []
    registradas: _BuscasRegistradas | None = None
    if (
        roteamento.entrada_suficiente
        and roteamento.rota_definida not in ROTAS_DE_ABSTINENCIA
        and roteamento.agentes_alvo
    ):
        registradas = _BuscasRegistradas(recuperador or _recuperador_padrao())
        if "agente_triagem_vacinal" in roteamento.agentes_alvo:
            saidas.append(avaliar_imunizacao(contrato, registradas, hoje=hoje))
        if "agente_medicamentos_condutas" in roteamento.agentes_alvo:
            saidas.append(responder_medicamentos_condutas(contrato, registradas))

    buscas = tuple(registradas.buscas) if registradas else ()
    resposta = aplicar_guardrails(
        contrato, buscas, saidas, latencia_ms=_ms_desde(inicio)
    )
    return ExecucaoConsulta(
        contrato=contrato,
        resposta=resposta,
        buscas=buscas,
        saidas_especialistas=tuple(saidas),
        latencia_ms=_ms_desde(inicio),
    )


def _recuperador_padrao() -> RecuperadorRAG:
    from src.rag.recuperacao import Recuperador

    return Recuperador()


def _ms_desde(inicio: float) -> int:
    return round((time.perf_counter() - inicio) * 1000)
