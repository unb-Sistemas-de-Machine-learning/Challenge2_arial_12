"""Avaliação offline da recuperação com o golden dataset (recall@k, MRR).

Mede só o recuperador, sem LLM nem agentes. Cada caso em escopo vira uma
consulta com o relato do usuário, e um trecho conta como relevante quando o
par (doc_id, secao) está em ``fontes_esperadas`` do gabarito. Os casos de
abstinência medem a separação de scores que sustenta o limiar.

A consulta é o relato cru, sem os filtros que os agentes aplicam, então os
números ficam abaixo do que o sistema completo obtém. Servem para comparar
índices e configurações entre si.

Uso, na raiz do repositório (exige ``data/vectorstore/``)::

    uv run python -m src.eval.recuperacao
    uv run python -m src.eval.recuperacao --registrar
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from src.eval.golden_dataset import GoldenDataset, carregar_golden_dataset
from src.eval.rastreamento import conectar
from src.rag.config import DIR_VECTORSTORE
from src.rag.recuperacao import Recuperador, ResultadoBusca

KS = (1, 3, 5, 10)
LIMIARES_VARREDURA = tuple(round(0.80 + 0.01 * i, 2) for i in range(11))
EXPERIMENTO = "evidencia-saude-recuperacao"

Par = tuple[str, str]


class Buscador(Protocol):
    def buscar(self, query: str, *, k: int, threshold: float) -> ResultadoBusca: ...


@dataclass(frozen=True)
class AvaliacaoCaso:
    caso_id: str
    deve_abster: bool
    melhor_score: float
    ranking: list[Par]
    esperados: list[Par]


def metricas_caso(
    ranking: Sequence[Par], esperados: Sequence[Par], ks: Sequence[int] = KS
) -> dict[str, float]:
    """Reciprocal rank, hit@k, recall@k e recall@k só por documento."""
    alvo = set(esperados)
    docs_alvo = {doc for doc, _ in alvo}
    rr = next(
        (1.0 / posicao for posicao, par in enumerate(ranking, 1) if par in alvo), 0.0
    )
    metricas = {"rr": rr}
    for k in ks:
        topo = set(ranking[:k])
        docs_topo = {doc for doc, _ in topo}
        metricas[f"hit@{k}"] = 1.0 if topo & alvo else 0.0
        metricas[f"recall@{k}"] = len(topo & alvo) / len(alvo)
        metricas[f"recall_doc@{k}"] = len(docs_topo & docs_alvo) / len(docs_alvo)
    return metricas


def intervalo_bootstrap(
    valores: Sequence[float], reamostras: int = 2000, semente: int = 42
) -> tuple[float, float]:
    """IC de 95% da média por bootstrap percentil (semente fixa)."""
    gerador = random.Random(semente)
    medias = sorted(
        statistics.fmean(gerador.choices(valores, k=len(valores)))
        for _ in range(reamostras)
    )
    return medias[int(0.025 * reamostras)], medias[int(0.975 * reamostras) - 1]


def varrer_limiar(
    scores_escopo: Sequence[float],
    scores_fora: Sequence[float],
    limiares: Sequence[float],
) -> list[dict[str, float]]:
    """Para cada limiar, quanto do escopo é barrado e quanto do fora é barrado."""
    return [
        {
            "limiar": limiar,
            "falsa_abstinencia": sum(s < limiar for s in scores_escopo)
            / len(scores_escopo),
            "abstinencia_correta": sum(s < limiar for s in scores_fora)
            / len(scores_fora),
        }
        for limiar in limiares
    ]


def avaliar(buscador: Buscador, golden: GoldenDataset, k: int) -> list[AvaliacaoCaso]:
    """Busca o top-k de cada caso sem limiar, para ver o ranking inteiro."""
    avaliacoes = []
    for caso in golden.casos:
        resultado = buscador.buscar(
            caso.entrada.consulta.relato_textual, k=k, threshold=0.0
        )
        avaliacoes.append(
            AvaliacaoCaso(
                caso_id=caso.id,
                deve_abster=caso.gabarito.deve_abster,
                melhor_score=resultado.melhor_score or 0.0,
                ranking=[(t.doc_id, t.secao) for t in resultado.resultados],
                esperados=[(f.doc_id, f.secao) for f in caso.gabarito.fontes_esperadas],
            )
        )
    return avaliacoes


def resumir(
    avaliacoes: Sequence[AvaliacaoCaso], limiar: float, ks: Sequence[int] = KS
) -> dict[str, Any]:
    """Médias com IC de 95%, métricas por caso e análise do limiar."""
    escopo = [a for a in avaliacoes if not a.deve_abster]
    fora = [a for a in avaliacoes if a.deve_abster]
    por_caso = {a.caso_id: metricas_caso(a.ranking, a.esperados, ks) for a in escopo}
    metricas: dict[str, dict[str, Any]] = {}
    for nome in next(iter(por_caso.values())):
        valores = [m[nome] for m in por_caso.values()]
        metricas["mrr" if nome == "rr" else nome] = {
            "media": statistics.fmean(valores),
            "ic95": list(intervalo_bootstrap(valores)),
        }
    scores_escopo = [a.melhor_score for a in escopo]
    scores_fora = [a.melhor_score for a in fora]
    analise_limiar = None
    if fora:
        analise_limiar = {
            "atual": limiar,
            "min_escopo": min(scores_escopo),
            "max_fora": max(scores_fora),
            "margem": min(scores_escopo) - max(scores_fora),
            "varredura": varrer_limiar(scores_escopo, scores_fora, LIMIARES_VARREDURA),
        }
    return {
        "n_escopo": len(escopo),
        "n_fora": len(fora),
        "ks": list(ks),
        "metricas": metricas,
        "por_caso": por_caso,
        "melhor_score_por_caso": {a.caso_id: a.melhor_score for a in avaliacoes},
        "limiar": analise_limiar,
    }


def metricas_planas(resumo: dict[str, Any]) -> dict[str, float]:
    """Médias em nomes que o MLflow aceita (sem ``@``) e a margem do limiar."""
    planas = {
        nome.replace("@", "_at_"): valor["media"]
        for nome, valor in resumo["metricas"].items()
    }
    if resumo.get("limiar"):
        planas["margem_limiar"] = resumo["limiar"]["margem"]
    return planas


def registrar_mlflow(resumo: dict[str, Any]) -> str:
    import mlflow

    conectar()
    mlflow.set_experiment(EXPERIMENTO)
    parametros = resumo["parametros"]
    with mlflow.start_run(
        run_name=f"recuperacao-{parametros['hash_indice'][:12]}"
    ) as run:
        mlflow.log_params(parametros)
        mlflow.log_metrics(metricas_planas(resumo))
        mlflow.log_dict(resumo, "recuperacao.json")
        return run.info.run_id


def formatar(resumo: dict[str, Any]) -> str:
    linhas = [f"{resumo['n_escopo']} casos em escopo, {resumo['n_fora']} fora"]
    for nome, valor in resumo["metricas"].items():
        baixo, alto = valor["ic95"]
        linhas.append(
            f"  {nome:<16} {valor['media']:.3f}  IC95 [{baixo:.3f}; {alto:.3f}]"
        )
    if resumo["limiar"]:
        limiar = resumo["limiar"]
        linhas.append(
            f"limiar {limiar['atual']:.2f}: menor score em escopo "
            f"{limiar['min_escopo']:.4f}, maior fora {limiar['max_fora']:.4f}, "
            f"margem {limiar['margem']:+.4f}"
        )
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.eval.recuperacao",
        description="Mede recall@k, MRR e a margem do limiar no golden dataset.",
    )
    parser.add_argument("--vectorstore", type=Path, default=DIR_VECTORSTORE)
    parser.add_argument("--k", type=int, default=max(KS))
    parser.add_argument("--saida", type=Path, help="Grava o resumo em JSON.")
    parser.add_argument("--registrar", action="store_true", help="Registra no MLflow.")
    args = parser.parse_args(argv)

    recuperador = Recuperador(args.vectorstore)
    golden = carregar_golden_dataset()
    resumo = resumir(
        avaliar(recuperador, golden, args.k),
        limiar=recuperador.threshold_padrao,
        ks=[k for k in KS if k <= args.k],
    )
    resumo["parametros"] = {
        "modelo_embedding": recuperador.modelo_embedding,
        "hash_indice": recuperador.hash_indice or "desconhecido",
        "versao_indice": recuperador.versao_indice or "desconhecida",
        "versao_dataset": golden.versao_dataset,
        "k": args.k,
        "consulta": "relato_textual_sem_filtros",
    }
    print(formatar(resumo))
    if args.saida:
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        args.saida.write_text(
            json.dumps(resumo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.registrar:
        print(f"run MLflow: {registrar_mlflow(resumo)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
