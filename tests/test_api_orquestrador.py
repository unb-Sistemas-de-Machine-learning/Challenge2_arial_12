import json
from pathlib import Path

import pytest

from src.agents.llm import ErroLLM
from src.api import orquestrador
from src.api.orquestrador import RecuperadorQueGuarda, consultar
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca
from tests import test_agents_imunizacao, test_agents_medicamentos_condutas
from tests.test_agents_estruturador_roteador import LLMFalso, LLMQueFalha, saida_llm
from tests.test_agents_medicamentos_condutas import RecuperadorTeste

_GOLDEN = json.loads(
    (Path(__file__).parent / "eval" / "golden_dataset.json").read_text("utf-8")
)
_ENTRADAS = {caso["id"]: caso["entrada"] for caso in _GOLDEN["casos"]}

ROTA_MEDICAMENTOS = saida_llm(
    rota_definida="interacao_medicamentosa",
    agentes_alvo=["agente_medicamentos_condutas"],
    entidades_normalizadas={
        "medicamentos_dcb": ["ibuprofeno"],
        "vacinas": [],
        "doencas_suspeitas": ["dengue"],
        "sintomas": ["febre"],
    },
)
ROTA_VACINAL = saida_llm()
FORA_DE_ESCOPO = saida_llm(
    rota_definida="fora_de_escopo",
    agentes_alvo=[],
    entidades_normalizadas={
        "medicamentos_dcb": ["clonazepam"],
        "vacinas": [],
        "doencas_suspeitas": [],
        "sintomas": [],
    },
    dentro_do_escopo_mvp=False,
    motivo_insuficiencia="Fora do recorte do MVP.",
)


def _trechos(modulo) -> list:
    """Os trechos reais dos PDFs, conferidos pelo teste de cada agente."""
    fixture = modulo.trechos_oficiais
    funcao = getattr(fixture, "__wrapped__", None) or fixture.__pytest_wrapped__.obj
    return funcao()


@pytest.fixture(scope="module")
def recuperador() -> RecuperadorTeste:
    trechos = [
        *_trechos(test_agents_imunizacao),
        *_trechos(test_agents_medicamentos_condutas),
    ]
    unicos = {t.chunk_id: t for t in trechos}
    return RecuperadorTeste(list(unicos.values()))


def test_rota_de_medicamentos_chega_ao_alerta_grave(recuperador) -> None:
    resposta = consultar(
        _ENTRADAS["GD-06"],
        recuperador=recuperador,
        cliente_llm=LLMFalso(ROTA_MEDICAMENTOS),
    )

    assert resposta.classificacao_risco == "ALERTA_RISCO_GRAVE"
    assert resposta.agentes_executados == [
        "agente_estruturador_roteador",
        "agente_medicamentos_condutas",
    ]
    clinico = resposta.detalhamento_clinico_medicamentoso
    assert [m.medicamento for m in clinico.medicamentos_avaliados] == ["ibuprofeno"]
    assert resposta.evidencias_oficiais


def test_rota_vacinal_responde_pelo_agente_vacinal(recuperador) -> None:
    resposta = consultar(
        _ENTRADAS["GD-01"], recuperador=recuperador, cliente_llm=LLMFalso(ROTA_VACINAL)
    )

    assert resposta.classificacao_risco == "INDICADA"
    assert resposta.agentes_executados == [
        "agente_estruturador_roteador",
        "agente_triagem_vacinal",
    ]
    assert resposta.detalhamento_vacinal is not None
    assert resposta.detalhamento_clinico_medicamentoso is None


def test_fora_de_escopo_nao_chama_agente_nem_busca() -> None:
    class RecuperadorProibido:
        def buscar(self, *args, **kwargs):
            raise AssertionError("Fora de escopo não pode buscar no RAG.")

    resposta = consultar(
        _ENTRADAS["GD-17"],
        recuperador=RecuperadorProibido(),
        cliente_llm=LLMFalso(FORA_DE_ESCOPO),
    )

    assert resposta.classificacao_risco == "EVIDENCIA_INSUFICIENTE"
    assert resposta.rota_acionada == "fora_de_escopo"
    assert resposta.evidencias_oficiais == []


def test_llm_fora_do_ar_sobe_o_erro(recuperador) -> None:
    # A API transforma em 503; nunca vira uma resposta inventada.
    with pytest.raises(ErroLLM):
        consultar(
            _ENTRADAS["GD-06"], recuperador=recuperador, cliente_llm=LLMQueFalha()
        )


def test_guardrails_recebem_as_buscas_feitas(recuperador, monkeypatch) -> None:
    recebidas = []

    def guardrails_espiao(contrato, buscas, saidas, **kwargs):
        recebidas.extend(buscas)
        return guardrails_real(contrato, buscas, saidas, **kwargs)

    guardrails_real = orquestrador.aplicar_guardrails
    monkeypatch.setattr(orquestrador, "aplicar_guardrails", guardrails_espiao)
    guarda = RecuperadorQueGuarda(recuperador)
    monkeypatch.setattr(orquestrador, "RecuperadorQueGuarda", lambda _: guarda)

    consultar(
        _ENTRADAS["GD-06"],
        recuperador=recuperador,
        cliente_llm=LLMFalso(ROTA_MEDICAMENTOS),
    )

    assert recebidas
    assert recebidas == guarda.buscas
    assert all(isinstance(b, ResultadoBusca) for b in recebidas)


def test_recuperador_que_guarda_repassa_o_k() -> None:
    class RecuperadorEco:
        def __init__(self):
            self.chamadas = []

        def buscar(self, query, *, filtros, k=None):
            self.chamadas.append(k)
            return ResultadoBusca(
                query=query,
                resultados=[],
                evidencia_insuficiente=True,
                threshold=0.85,
                k=k or 5,
            )

    eco = RecuperadorEco()
    guarda = RecuperadorQueGuarda(eco)
    guarda.buscar("a", filtros=FiltrosBusca())
    guarda.buscar("b", filtros=FiltrosBusca(), k=3)

    assert eco.chamadas == [None, 3]
    assert [b.query for b in guarda.buscas] == ["a", "b"]
