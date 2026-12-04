"""Fixtures compartilhadas entre os arquivos de teste."""

import pytest

from tests import test_agents_imunizacao, test_agents_medicamentos_condutas
from tests.test_agents_medicamentos_condutas import RecuperadorTeste


def _trechos(modulo) -> list:
    """Os trechos reais dos PDFs, conferidos pelo teste de cada agente."""
    fixture = modulo.trechos_oficiais
    funcao = getattr(fixture, "__wrapped__", None) or fixture.__pytest_wrapped__.obj
    return funcao()


@pytest.fixture(scope="session")
def recuperador_oficial() -> RecuperadorTeste:
    """Recuperador de teste com os trechos oficiais dos dois agentes."""
    trechos = [
        *_trechos(test_agents_imunizacao),
        *_trechos(test_agents_medicamentos_condutas),
    ]
    unicos = {t.chunk_id: t for t in trechos}
    return RecuperadorTeste(list(unicos.values()))
