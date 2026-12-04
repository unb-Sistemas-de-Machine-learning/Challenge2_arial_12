"""Adapta o orquestrador comum dos agentes para o contrato da API (#21).

O benchmark (#18) e a API executam o mesmo fluxo. A API devolve apenas a
resposta final; os passos intermediários continuam disponíveis à avaliação.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.agents.llm import ClienteLLM
from src.agents.orquestrador import executar_consulta
from src.agents.schemas import EntradaConsulta, SaidaConsulta


def consultar(
    entrada: EntradaConsulta | Mapping[str, Any],
    *,
    recuperador: Any,
    cliente_llm: ClienteLLM | None = None,
) -> SaidaConsulta:
    """Executa o mesmo pipeline avaliado pelo benchmark e devolve sua resposta."""
    return executar_consulta(
        dict(entrada) if isinstance(entrada, Mapping) else entrada,
        cliente=cliente_llm,
        recuperador=recuperador,
    ).resposta
