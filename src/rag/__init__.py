"""Ingestão, indexação e recuperação de documentos."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.rag.recuperacao import (
        CATEGORIAS_POR_TIPO,
        K_PADRAO,
        LIMIAR_PADRAO,
        ErroIndiceIndisponivel,
        ErroModeloIncompativel,
        ErroRecuperacao,
        FiltrosBusca,
        Recuperador,
        ResultadoBusca,
        TipoFiltro,
        TrechoRecuperado,
        buscar,
    )

__all__ = [
    "CATEGORIAS_POR_TIPO",
    "K_PADRAO",
    "LIMIAR_PADRAO",
    "ErroIndiceIndisponivel",
    "ErroModeloIncompativel",
    "ErroRecuperacao",
    "FiltrosBusca",
    "Recuperador",
    "ResultadoBusca",
    "TipoFiltro",
    "TrechoRecuperado",
    "buscar",
]


def __getattr__(nome: str) -> Any:
    """Importação sob demanda para evitar RuntimeWarning em ``python -m``."""
    if nome in __all__:
        from src.rag import recuperacao

        return getattr(recuperacao, nome)
    raise AttributeError(f"module {__name__!r} has no attribute {nome!r}")
