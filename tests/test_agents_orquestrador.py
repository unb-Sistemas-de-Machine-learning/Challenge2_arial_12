from datetime import date

import pytest

from src.agents.guardrails import MENSAGEM_ABSTINENCIA
from src.agents.llm import ErroLLM
from src.agents.orquestrador import executar_consulta
from src.rag.recuperacao import ErroIndiceIndisponivel

HOJE = date(2026, 11, 30)


@pytest.fixture
def roteador(llm_falso, roteamento_do_gabarito):
    """LLM falso que roteia cada caso como o gabarito manda."""

    def criar(*casos):
        return llm_falso(
            {
                "saida_estruturador_roteador": {
                    caso.entrada.consulta.relato_textual: roteamento_do_gabarito(caso)
                    for caso in casos
                }
            }
        )

    return criar


@pytest.mark.parametrize("caso_id", ["GD-02", "GD-06", "GD-14"])
def test_consulta_de_ponta_a_ponta(caso_id, casos, roteador, recuperador) -> None:
    caso = casos[caso_id]
    execucao = executar_consulta(caso.entrada, roteador(caso), recuperador, hoje=HOJE)
    resposta = execucao.resposta
    gabarito = caso.gabarito
    assert resposta.classificacao_risco == gabarito.classificacao_risco_esperada
    assert resposta.rota_acionada in gabarito.rotas_aceitas
    assert resposta.agentes_executados == [
        "agente_estruturador_roteador",
        *gabarito.agentes_esperados,
    ]
    # Cada busca feita pelos especialistas chega aos guardrails.
    assert len(execucao.buscas) == recuperador.chamadas > 0
    assert resposta.evidencias_oficiais
    assert resposta.metadados_execucao.versao_indice_rag == "corpus-teste"
    assert execucao.latencia_ms >= resposta.metadados_execucao.latencia_ms


def test_fora_de_escopo_nao_consulta_o_rag(casos, roteador) -> None:
    class RecuperadorProibido:
        def buscar(self, *args, **kwargs):
            raise AssertionError("O RAG não deve ser consultado.")

    caso = casos["GD-17"]
    execucao = executar_consulta(caso.entrada, roteador(caso), RecuperadorProibido())
    assert execucao.resposta.classificacao_risco == "EVIDENCIA_INSUFICIENTE"
    assert execucao.resposta.rota_acionada == "fora_de_escopo"
    assert execucao.resposta.resumo_decisao == MENSAGEM_ABSTINENCIA
    assert execucao.buscas == () and execucao.saidas_especialistas == ()


def test_recuperador_sem_parametro_k_continua_funcionando(casos, roteador, recuperador):
    """O agente vacinal chama ``buscar`` sem ``k``; o repasse não o inventa."""

    class SemK:
        def buscar(self, query, *, filtros):
            return recuperador.buscar(query, filtros=filtros)

    caso = casos["GD-02"]
    execucao = executar_consulta(caso.entrada, roteador(caso), SemK(), hoje=HOJE)
    assert execucao.resposta.classificacao_risco == "CONTRAINDICADA"


def test_falhas_tecnicas_sobem_como_excecao(casos, llm_falso, roteador) -> None:
    caso = casos["GD-06"]
    with pytest.raises(ErroLLM):
        executar_consulta(caso.entrada, llm_falso({}), None)

    class IndiceAusente:
        def buscar(self, *args, **kwargs):
            raise ErroIndiceIndisponivel("Índice ausente.")

    with pytest.raises(ErroIndiceIndisponivel):
        executar_consulta(caso.entrada, roteador(caso), IndiceAusente())
