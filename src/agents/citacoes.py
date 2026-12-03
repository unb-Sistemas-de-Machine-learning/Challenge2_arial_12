"""Numeração das evidências citadas (EV-01, EV-02...), compartilhada pelos agentes.

Cada trecho recuperado vira uma ``EvidenciaRecuperada`` na ordem em que é citado
pela primeira vez. O mesmo ``chunk_id`` citado de novo reaproveita o código que
já recebeu, para a resposta não repetir a mesma evidência.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.agents.schemas import EvidenciaRecuperada
    from src.rag.recuperacao import TrechoRecuperado


class RegistroDeEvidencias:
    """Numera trechos como EV-01, EV-02... sem repetir ``chunk_id``."""

    def __init__(self) -> None:
        self._por_chunk: dict[str, EvidenciaRecuperada] = {}

    @property
    def evidencias(self) -> list[EvidenciaRecuperada]:
        """Evidências numeradas, na ordem da primeira citação."""
        return list(self._por_chunk.values())

    def citar(self, trecho: TrechoRecuperado) -> str:
        """Devolve o ``evidencia_id`` do trecho, numerando-o se for novo."""
        if trecho.chunk_id not in self._por_chunk:
            evidencia_id = f"EV-{len(self._por_chunk) + 1:02d}"
            self._por_chunk[trecho.chunk_id] = trecho.para_evidencia(evidencia_id)
        return self._por_chunk[trecho.chunk_id].evidencia_id

    def citar_todos(self, trechos: Iterable[TrechoRecuperado]) -> list[str]:
        """``evidencia_id`` de cada trecho, na mesma ordem."""
        return [self.citar(trecho) for trecho in trechos]
