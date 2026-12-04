import json
from pathlib import Path

import pytest

from src.agents import orquestrador as orquestrador_agentes
from src.agents.llm import ErroLLM
from src.api import orquestrador
from src.api.orquestrador import consultar
from src.rag.recuperacao import ResultadoBusca
from tests.test_agents_estruturador_roteador import LLMFalso, LLMQueFalha, saida_llm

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


def test_rota_de_medicamentos_chega_ao_alerta_grave(recuperador_oficial) -> None:
    resposta = consultar(
        _ENTRADAS["GD-06"],
        recuperador=recuperador_oficial,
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


def test_rota_vacinal_responde_pelo_agente_vacinal(recuperador_oficial) -> None:
    resposta = consultar(
        _ENTRADAS["GD-01"],
        recuperador=recuperador_oficial,
        cliente_llm=LLMFalso(ROTA_VACINAL),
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


def test_llm_fora_do_ar_sobe_o_erro(recuperador_oficial) -> None:
    # A API transforma em 503; nunca vira uma resposta inventada.
    with pytest.raises(ErroLLM):
        consultar(
            _ENTRADAS["GD-06"],
            recuperador=recuperador_oficial,
            cliente_llm=LLMQueFalha(),
        )


def test_guardrails_recebem_as_buscas_feitas(recuperador_oficial, monkeypatch) -> None:
    recebidas = []

    def guardrails_espiao(contrato, buscas, saidas, **kwargs):
        recebidas.extend(buscas)
        return guardrails_real(contrato, buscas, saidas, **kwargs)

    guardrails_real = orquestrador_agentes.aplicar_guardrails
    monkeypatch.setattr(orquestrador_agentes, "aplicar_guardrails", guardrails_espiao)

    consultar(
        _ENTRADAS["GD-06"],
        recuperador=recuperador_oficial,
        cliente_llm=LLMFalso(ROTA_MEDICAMENTOS),
    )

    assert recebidas
    assert len(recebidas) == recuperador_oficial.chamadas
    assert all(isinstance(b, ResultadoBusca) for b in recebidas)


def test_api_usa_o_orquestrador_comum_do_benchmark(monkeypatch) -> None:
    from types import SimpleNamespace

    chamadas = []
    resposta_final = object()
    recuperador = object()
    llm = object()

    def executar(entrada, **kwargs):
        chamadas.append((entrada, kwargs))
        return SimpleNamespace(resposta=resposta_final)

    monkeypatch.setattr(orquestrador, "executar_consulta", executar)
    entrada = _ENTRADAS["GD-06"]
    assert (
        consultar(entrada, recuperador=recuperador, cliente_llm=llm) is resposta_final
    )
    assert chamadas == [(entrada, {"cliente": llm, "recuperador": recuperador})]
