"""Testes da avaliação offline da recuperação."""

from __future__ import annotations

import json

import pytest

from src.eval import recuperacao
from src.eval.golden_dataset import GoldenDataset
from src.eval.recuperacao import (
    avaliar,
    intervalo_bootstrap,
    metricas_caso,
    metricas_planas,
    resumir,
    varrer_limiar,
)
from src.rag.recuperacao import ResultadoBusca, TrechoRecuperado

A = ("DOC-A", "contraindicacoes")
B = ("DOC-B", "manejo_clinico")
C = ("DOC-C", "indicacoes")


def test_relevante_na_primeira_posicao() -> None:
    m = metricas_caso([A, C], [A], ks=(1, 3))
    assert m["rr"] == 1.0
    assert m["hit@1"] == 1.0
    assert m["recall@3"] == 1.0


def test_relevante_na_terceira_posicao() -> None:
    m = metricas_caso([C, C, A], [A], ks=(1, 3))
    assert m["rr"] == pytest.approx(1 / 3)
    assert m["hit@1"] == 0.0
    assert m["hit@3"] == 1.0


def test_recall_conta_cada_par_esperado() -> None:
    m = metricas_caso([A, C, C], [A, B], ks=(3,))
    assert m["recall@3"] == 0.5


def test_recall_por_documento_ignora_a_secao() -> None:
    mesma_doc_outra_secao = ("DOC-A", "indicacoes")
    m = metricas_caso([mesma_doc_outra_secao], [A], ks=(1,))
    assert m["recall@1"] == 0.0
    assert m["recall_doc@1"] == 1.0


def test_sem_relevante_zera_tudo() -> None:
    m = metricas_caso([C], [A], ks=(1,))
    assert m == {"rr": 0.0, "hit@1": 0.0, "recall@1": 0.0, "recall_doc@1": 0.0}


def test_bootstrap_e_deterministico_e_contem_a_media() -> None:
    valores = [1.0, 0.0, 1.0, 1.0, 0.5]
    baixo, alto = intervalo_bootstrap(valores)
    assert (baixo, alto) == intervalo_bootstrap(valores)
    assert baixo <= sum(valores) / len(valores) <= alto


def test_varredura_do_limiar() -> None:
    linhas = varrer_limiar([0.86, 0.90], [0.80, 0.84], [0.85, 0.87])
    assert linhas[0] == {
        "limiar": 0.85,
        "falsa_abstinencia": 0.0,
        "abstinencia_correta": 1.0,
    }
    assert linhas[1]["falsa_abstinencia"] == 0.5


def _trecho(doc_id: str, secao: str, score: float) -> TrechoRecuperado:
    return TrechoRecuperado(
        texto_literal="trecho",
        fonte_oficial="Fonte de teste",
        orgao_emissor="MINISTERIO_DA_SAUDE",
        categoria="calendario_vacinal",
        score=score,
        chunk_id=f"{doc_id}-{secao}",
        doc_id=doc_id,
        secao=secao,
        publico_alvo=["adulto"],
        entidade_principal="teste",
    )


class BuscadorGabarito:
    """Devolve as fontes esperadas em 1º lugar; fora do escopo, score baixo."""

    modelo_embedding = "teste/gabarito"
    hash_indice = "f" * 64
    versao_indice = "corpus-v1.0.0"
    threshold_padrao = 0.85

    def __init__(self, golden: GoldenDataset) -> None:
        self._por_query = {
            c.entrada.consulta.relato_textual: c.gabarito.fontes_esperadas
            for c in golden.casos
        }
        self.chamadas: list[dict] = []

    def buscar(self, query: str, *, k: int, threshold: float) -> ResultadoBusca:
        self.chamadas.append({"k": k, "threshold": threshold})
        fontes = self._por_query[query]
        trechos = [_trecho(f.doc_id, f.secao, 0.95) for f in fontes] or [
            _trecho("DOC-OUTRO", "indicacoes", 0.70)
        ]
        return ResultadoBusca(
            query=query,
            resultados=trechos[:k],
            evidencia_insuficiente=False,
            threshold=threshold,
            k=k,
            melhor_score=trechos[0].score,
        )


def test_avaliar_pede_ranking_sem_limiar(golden) -> None:
    buscador = BuscadorGabarito(golden)
    avaliacoes = avaliar(buscador, golden, k=10)
    assert len(avaliacoes) == len(golden.casos)
    assert {c["threshold"] for c in buscador.chamadas} == {0.0}


def test_resumo_com_recuperador_perfeito(golden) -> None:
    resumo = resumir(avaliar(BuscadorGabarito(golden), golden, k=10), limiar=0.85)
    assert resumo["n_escopo"] == 16
    assert resumo["n_fora"] == 3
    assert resumo["metricas"]["mrr"]["media"] == 1.0
    assert resumo["metricas"]["hit@1"]["media"] == 1.0
    assert resumo["limiar"]["margem"] == pytest.approx(0.25)
    assert resumo["limiar"]["max_fora"] == 0.70


def test_metricas_planas_usam_nomes_aceitos_pelo_mlflow(golden) -> None:
    resumo = resumir(avaliar(BuscadorGabarito(golden), golden, k=10), limiar=0.85)
    planas = metricas_planas(resumo)
    assert planas["hit_at_5"] == 1.0
    assert planas["margem_limiar"] == pytest.approx(0.25)
    assert all("@" not in nome for nome in planas)


def test_cli_grava_resumo_e_registra_no_mlflow(golden, tmp_path, monkeypatch) -> None:
    from mlflow.tracking import MlflowClient

    uri = f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setattr(recuperacao, "Recuperador", lambda _: BuscadorGabarito(golden))
    saida = tmp_path / "recuperacao.json"

    assert recuperacao.main(["--saida", str(saida), "--registrar"]) == 0

    resumo = json.loads(saida.read_text(encoding="utf-8"))
    assert resumo["parametros"]["modelo_embedding"] == "teste/gabarito"
    client = MlflowClient(tracking_uri=uri)
    experimento = client.get_experiment_by_name(recuperacao.EXPERIMENTO)
    (run,) = client.search_runs([experimento.experiment_id])
    assert run.data.metrics["mrr"] == 1.0
    assert run.data.params["hash_indice"] == "f" * 64
