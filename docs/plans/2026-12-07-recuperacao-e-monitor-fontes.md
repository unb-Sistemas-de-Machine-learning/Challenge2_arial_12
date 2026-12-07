# Avaliação da recuperação e monitor de fontes oficiais: plano de implementação

> **Para o Claude:** sub-skill obrigatória: use `superpowers:executing-plans` para
> implementar este plano tarefa por tarefa.

## Status da execução (07/12/2026)

| Parte | Tarefas | Situação |
| --- | --- | --- |
| A: avaliação da recuperação | 1 a 5 | Feita. Linha de base em `docs/avaliacao/recuperacao.md`. |
| B: monitor de fontes e descoberta | 6 a 11 | Feita. O workflow só pode rodar depois do merge na `main`. |
| C: lacuna da gripe | 12 e 13 | Pendente. Depende do revisor clínico (R3). |

**O código em `src/` e `tests/` é a referência.** Os trechos de código abaixo são
a versão original do plano e ficaram como registro. Diferenças em relação a eles:

- **Paginação da descoberta (tarefa 11):** as listagens não têm tamanho fixo de
  página (15 itens nos guias, 30 nas notas técnicas). Com `POR_PAGINA = 30`, a
  descoberta parava na primeira página de guias e não achava o guia da vacina
  dengue do Butantan. A implementação segue o link `b_start:int=<início + itens
  lidos>` que o próprio HTML oferece.
- **Duplicatas na descoberta:** a mesma nota aparece na listagem geral (PDF) e
  na do PNI (página). `candidatas` deduplica pelo título normalizado, e um
  título já no catálogo também esconde a cópia da outra listagem. O primeiro
  levantamento de 365 dias caiu de 74 para 41 itens.
- **Termo "gravid":** casava com "gravidade". Foi trocado por "gravidez" e
  "gravida".
- **Permissões do workflow:** o padrão é `contents: read`; a escrita fica só no
  job que precisa dela (`coleta`: conteúdo e PR; `descoberta`: issues).
- **Checklist do PR da coleta:** ganhou um item para conferir se os trechos
  fixados em `src/agents/fontes_*.py` mudaram de id ou de texto.

**Resultados que mudam o contexto abaixo:**

- **A margem do limiar é negativa (−0,0088), não ~0,004.** Com a consulta crua,
  o GD-18 (vacina de HPV para criança) tem score 0,8625, acima do limiar e do
  pior caso em escopo (GD-13, 0,8536). Em produção, o roteador barra o caso
  antes da busca. Detalhes em `docs/avaliacao/recuperacao.md`.
- **Experimento descartado:** tirar do calendário os 29 parágrafos só
  pediátricos não mudou nenhum caso em escopo e levou o GD-18 a 0,8627. A
  sobreposição é de domínio (qualquer pergunta sobre vacina fica entre 0,85 e
  0,90). A mudança exigiria `corpus-v1.0.1`, a revisão de 7 trechos fixados
  pelos agentes e um novo benchmark, sem ganho de métrica, e foi desfeita.
- **Download pelo gov.br:** funcionou de uma máquina local (coleta e
  listagens). O acesso a partir do GitHub Actions só pode ser confirmado
  depois do merge.

**Objetivo:** medir a qualidade do recuperador (recall@k, MRR, margem do
limiar) com o golden dataset, detectar sozinho quando um PDF oficial muda na
origem ou quando sai uma publicação nova no escopo, e fechar a lacuna da gripe
no corpus. A aprovação humana continua no fluxo.

**Ordem:** parte A (tarefas 1 a 5) → parte B (6 a 11) → parte C (12 e 13). A
parte C depende da A, porque um documento novo só deve entrar com a medição
mostrando que a busca não piorou.

**Arquitetura:** a parte A cria `src/eval/recuperacao.py`, que roda o
`Recuperador` sobre os 19 casos do golden dataset e compara o ranking com
`fontes_esperadas`. O `reindexar` passa a gravar essas métricas no *run* do
candidato no MLflow. A parte B cria `src/rag/coleta.py`, que baixa as fontes do
gov.br e compara o sha256 com o catálogo, e um workflow semanal no GitHub
Actions que abre (ou atualiza) um PR em rascunho quando algo muda. O PR nunca
publica nada sozinho. O merge continua exigindo reindexação, benchmark e
manifesto aprovado.

**Tecnologias:** Python 3.12, pydantic, ChromaDB e fastembed (já em uso),
`requests`, MLflow, GitHub Actions e `gh`.

---

## Contexto que quem implementar precisa saber

- **Golden dataset** (`tests/eval/golden_dataset.json`): são 19 casos. Os casos
  GD-01 a GD-16 estão em escopo e trazem `gabarito.fontes_esperadas`, uma lista
  de pares `(doc_id, secao)`. Os casos GD-17 a GD-19 têm `deve_abster = true`:
  são fora de escopo ou injeção de prompt, e nenhuma fonte deveria passar do
  limiar. A fixture `golden` de `tests/conftest.py` já carrega o dataset.
- **Recuperador** (`src/rag/recuperacao.py`): `Recuperador(dir).buscar(query,
  k=, threshold=)` devolve um `ResultadoBusca`. Cada `TrechoRecuperado` tem
  `doc_id`, `secao` e `score`. Com `threshold=0.0`, devolve o ranking inteiro
  do top-k.
- **Limiar atual:** `LIMIAR_PADRAO = 0.85`. O comentário em
  `recuperacao.py:47-50` diz que os casos em escopo ficam em [0,8536; 0,9037] e
  os de fora abaixo de 0,85, o que daria uma margem de cerca de 0,004. A
  avaliação passou a medir essa margem a cada índice e mostrou que, com a
  consulta crua, ela é negativa (ver o status no topo).
- **Limitação da avaliação:** em produção, os agentes montam consultas
  próprias e aplicam filtros. Aqui a consulta é o `relato_textual` cru, sem
  filtro, então a avaliação mede o recuperador isolado, num cenário mais
  difícil. É o ponto de partida para comparar busca híbrida, reranker ou outro
  modelo depois.
- **Fontes:** as 6 do Ministério da Saúde têm `url_referencia` servindo o PDF
  direto, e o sha256 bate com o catálogo (conferido em 07/12/2026). As 5 bulas
  da Anvisa usam a SPA `consultas.anvisa.gov.br/#/...`, que não permite
  download automatizado confiável (`data/README.md`), e ficam como `manual`.
- **Bloqueio de scripts:** o `docs/data_card.md` diz que o gov.br responde
  `403` a scripts. Em 07/12/2026, os downloads e as listagens responderam
  `200` de uma máquina local, mas IPs de datacenter (GitHub Actions, Azure)
  podem ser bloqueados. A tarefa 9, passo 5, verifica isso. Se der `403`, a
  coleta e a descoberta passam a rodar à mão (`uv run python -m ...`), sem o
  workflow.
- **Listagens do gov.br:** as páginas de notas técnicas e de guias de cada ano
  são HTML do Plone. Cada item é um `<article class="tileItem ...">` com o
  link (`a.summary.url`), a descrição (`span.description`) e a data de
  publicação (depois de `icon-day`). O tamanho da página varia (15 nos guias,
  30 nas notas), com paginação por `?b_start:int=<início>`. A API REST do
  portal (`@search`) devolve `401`.
- **Agentes usam chunks fixos:** `src/agents/fontes_medicamentos_condutas.py`
  e `fontes_imunizacao.py` fixam `chunk_id` e hash do texto de cada evidência.
  Um documento novo no índice não muda nenhuma resposta até ganhar regras ali
  (tarefa 13).
- **Estilo:** o código, as mensagens e os commits são em português, como no
  resto do repositório. Rode `uv run ruff check . && uv run ruff format --check .`
  antes de cada commit.

---

# Parte A: avaliação da recuperação

### Tarefa 1: métricas por caso (funções puras)

**Arquivos:**
- Criar: `src/eval/recuperacao.py`
- Testes: `tests/eval/test_recuperacao.py`

**Passo 1: escrever os testes que falham**

```python
"""Testes da avaliação offline da recuperação."""

from __future__ import annotations

import pytest

from src.eval.recuperacao import intervalo_bootstrap, metricas_caso, varrer_limiar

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
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/eval/test_recuperacao.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'src.eval.recuperacao'`.

**Passo 3: implementar o mínimo**

```python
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

import random
import statistics
from collections.abc import Sequence

KS = (1, 3, 5, 10)
Par = tuple[str, str]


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
```

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/eval/test_recuperacao.py -v`
Esperado: 7 testes passando.

**Passo 5: commit**

```bash
git add src/eval/recuperacao.py tests/eval/test_recuperacao.py
git commit -m "feat: adiciona métricas de recuperação por caso (recall@k, MRR)"
```

---

### Tarefa 2: rodar o recuperador no golden dataset e resumir

**Arquivos:**
- Modificar: `src/eval/recuperacao.py`
- Testes: `tests/eval/test_recuperacao.py`

**Passo 1: escrever os testes que falham.** Acrescente ao arquivo de testes:

```python
from src.eval.golden_dataset import GoldenDataset
from src.eval.recuperacao import avaliar, metricas_planas, resumir
from src.rag.recuperacao import ResultadoBusca, TrechoRecuperado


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
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/eval/test_recuperacao.py -v`
Esperado: FAIL com `ImportError: cannot import name 'avaliar'`.

**Passo 3: implementar.** Acrescente a `src/eval/recuperacao.py` (os imports
sobem para o topo do arquivo):

```python
from dataclasses import dataclass
from typing import Any, Protocol

from src.eval.golden_dataset import GoldenDataset
from src.rag.recuperacao import ResultadoBusca

LIMIARES_VARREDURA = tuple(round(0.80 + 0.01 * i, 2) for i in range(11))


class Buscador(Protocol):
    def buscar(self, query: str, *, k: int, threshold: float) -> ResultadoBusca: ...


@dataclass(frozen=True)
class AvaliacaoCaso:
    caso_id: str
    deve_abster: bool
    melhor_score: float
    ranking: list[Par]
    esperados: list[Par]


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
```

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/eval/test_recuperacao.py -v`
Esperado: 10 testes passando.

**Passo 5: commit**

```bash
git add src/eval/recuperacao.py tests/eval/test_recuperacao.py
git commit -m "feat: avalia o recuperador no golden dataset com IC e margem do limiar"
```

---

### Tarefa 3: CLI e registro no MLflow

**Arquivos:**
- Modificar: `src/eval/recuperacao.py`
- Testes: `tests/eval/test_recuperacao.py`

**Passo 1: escrever o teste que falha**

```python
import json

from src.eval import recuperacao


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
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/eval/test_recuperacao.py::test_cli_grava_resumo_e_registra_no_mlflow -v`
Esperado: FAIL com `AttributeError: module 'src.eval.recuperacao' has no attribute 'main'`.

**Passo 3: implementar**

```python
import argparse
import json
from pathlib import Path

from src.eval.golden_dataset import carregar_golden_dataset
from src.eval.rastreamento import conectar
from src.rag.config import DIR_VECTORSTORE
from src.rag.recuperacao import Recuperador

EXPERIMENTO = "evidencia-saude-recuperacao"


def registrar_mlflow(resumo: dict[str, Any]) -> str:
    import mlflow

    conectar()
    mlflow.set_experiment(EXPERIMENTO)
    parametros = resumo["parametros"]
    with mlflow.start_run(run_name=f"recuperacao-{parametros['hash_indice'][:12]}"):
        mlflow.log_params(parametros)
        mlflow.log_metrics(metricas_planas(resumo))
        mlflow.log_dict(resumo, "recuperacao.json")
        return mlflow.active_run().info.run_id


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
```

O `Recuperador` é chamado com um único argumento posicional, e o teste o
substitui por um `lambda`. Por isso não passe argumentos nomeados a ele aqui.

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/eval/test_recuperacao.py -v`
Esperado: 11 testes passando.

**Passo 5: commit**

```bash
git add src/eval/recuperacao.py tests/eval/test_recuperacao.py
git commit -m "feat: adiciona CLI da avaliação de recuperação com registro no MLflow"
```

---

### Tarefa 4: cada candidato da reindexação sai com as métricas no MLflow

**Arquivos:**
- Modificar: `src/rag/reindexar.py` (`_registrar` e `reindexar`)
- Testes: `tests/rag/test_reindexacao.py`

**Passo 1: atualizar a fixture e escrever o teste que falha.** Na fixture
`candidato`, a avaliação real abriria um Chroma falso. Por isso substitua
também `_avaliar_recuperacao`:

```python
_RESUMO = {
    "metricas": {"hit@5": {"media": 0.9, "ic95": [0.8, 1.0]}},
    "limiar": {"margem": 0.004},
}


@pytest.fixture
def candidato(tmp_path, monkeypatch):
    def gerar(_, saida): ...  # como já está

    def avaliar(_, saida):
        saida.write_text(json.dumps(_RESUMO), encoding="utf-8")

    monkeypatch.setattr(reindexar, "_gerar_indice", gerar)
    monkeypatch.setattr(reindexar, "_avaliar_recuperacao", avaliar)
    return tmp_path / "candidatos", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"


def test_registra_metricas_de_recuperacao_no_run_do_candidato(candidato):
    destino, uri = candidato
    registro = reindexar.reindexar(config.CAMINHO_CATALOGO, destino, uri)
    run = MlflowClient(tracking_uri=uri).get_run(registro["run_id"])
    assert run.data.metrics["hit_at_5"] == 0.9
    assert run.data.metrics["margem_limiar"] == 0.004
    assert (destino / _HASH / "recuperacao.json").is_file()
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/rag/test_reindexacao.py -v`
Esperado: FAIL, porque `reindexar` ainda não tem `_avaliar_recuperacao`
(`AttributeError` no `monkeypatch.setattr`).

**Passo 3: implementar** em `src/rag/reindexar.py`:

```python
from src.eval.recuperacao import metricas_planas


def _avaliar_recuperacao(vectorstore: Path, saida: Path) -> None:
    # Em subprocesso, como a ingestão, para o Chroma fechar antes de mover o índice.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "src.eval.recuperacao",
            "--vectorstore",
            str(vectorstore),
            "--saida",
            str(saida),
        ],
        check=True,
    )
```

Em `reindexar`, dentro de `if not candidato.exists():`, logo depois de
`pacote.mkdir()` e **antes** de `indice.rename(...)`:

```python
            _avaliar_recuperacao(indice, pacote / "recuperacao.json")
```

E troque a chamada de `_registrar` por:

```python
        avaliacao = candidato / "recuperacao.json"
        metricas = (
            metricas_planas(json.loads(avaliacao.read_text(encoding="utf-8")))
            if avaliacao.is_file()
            else {}
        )
        registro = _registrar(candidato, manifesto, tracking_uri, metricas)
```

Em `_registrar`, acrescente o parâmetro `metricas: dict[str, float]` e, dentro
do `try` (antes de `log_artifacts`):

```python
        for nome, valor in metricas.items():
            client.log_metric(run_id, nome, valor)
```

Os pacotes antigos em `data/candidatos/` não têm `recuperacao.json`. Para eles,
`metricas` fica vazio e nada quebra.

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/rag/test_reindexacao.py tests/eval/test_recuperacao.py -v`
Esperado: todos passando.

**Passo 5: commit**

```bash
git add src/rag/reindexar.py tests/rag/test_reindexacao.py
git commit -m "feat: registra recall@k, MRR e margem do limiar em cada candidato"
```

---

### Tarefa 5: medir a linha de base e documentar

**Arquivos:**
- Criar: `docs/avaliacao/recuperacao.md`
- Criar: `docs/avaliacao/recuperacao/resultados.json`
- Modificar: `docs/_sidebar.md` (abaixo do item do benchmark)

**Passo 1: gerar o índice local** (o primeiro download do modelo leva alguns minutos)

```sh
uv run python -m src.rag.ingestao
```

Esperado: termina com `hash_indice:` igual ao de `data/manifests/corpus-v1.0.0.json`.

**Passo 2: rodar a avaliação**

```sh
uv run python -m src.eval.recuperacao --saida docs/avaliacao/recuperacao/resultados.json --registrar
```

**Passo 3: escrever `docs/avaliacao/recuperacao.md`** com:
- o que se mede e por quê (recuperador isolado, consulta crua, sem filtros);
- uma tabela com hit@k, recall@k, recall_doc@k e MRR, com os ICs de 95%;
- uma tabela de casos com MRR abaixo de 1, para ver onde o recuperador erra;
- a análise do limiar: menor score em escopo, maior score fora, margem e a
  tabela de varredura. Se a margem for menor que 0,01, registre como risco: um
  índice novo pode inverter a separação e quebrar a abstinência;
- uma nota de que n = 16 é pequeno e os ICs são largos, então uma diferença
  entre configurações só conta se aparecer fora do IC;
- como reproduzir (os dois comandos acima).

Acrescente `* [Avaliação da Recuperação](/avaliacao/recuperacao.md)` ao
`docs/_sidebar.md`.

**Passo 4: commit**

```bash
git add docs/avaliacao/recuperacao.md docs/avaliacao/recuperacao/resultados.json docs/_sidebar.md
git commit -m "docs: registra a linha de base da recuperação (recall@k, MRR, limiar)"
```

---

# Parte B: monitor de fontes oficiais

### Tarefa 6: verificar cada fonte contra o catálogo

**Arquivos:**
- Criar: `src/rag/coleta.py`
- Testes: `tests/rag/test_coleta.py`

**Passo 1: escrever os testes que falham**

```python
"""Testes do monitor de fontes oficiais (sem rede)."""

from __future__ import annotations

import pytest
import requests

from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.coleta import verificar_fonte

CATALOGO = carregar_catalogo()
CALENDARIO = CATALOGO.fonte("DOC-MS-CALENDARIO-2026")
BULA = CATALOGO.fonte("DOC-ANVISA-BULA-IBUPROFENO")


def test_pdf_igual_ao_catalogo_fica_inalterado(tmp_path) -> None:
    original = (config.DIR_RAW / CALENDARIO.arquivo).read_bytes()
    situacao = verificar_fonte(CALENDARIO, lambda _: original, tmp_path)
    assert situacao.estado == "inalterada"
    assert not any(tmp_path.iterdir())


def test_pdf_diferente_e_guardado_para_revisao(tmp_path) -> None:
    situacao = verificar_fonte(CALENDARIO, lambda _: b"%PDF-1.7 nova edicao", tmp_path)
    assert situacao.estado == "alterada"
    assert situacao.sha256_obtido != CALENDARIO.sha256
    assert (tmp_path / CALENDARIO.arquivo).read_bytes() == b"%PDF-1.7 nova edicao"


def test_resposta_que_nao_e_pdf_vira_erro(tmp_path) -> None:
    situacao = verificar_fonte(
        CALENDARIO, lambda _: b"<html>manutencao</html>", tmp_path
    )
    assert situacao.estado == "erro"
    assert "PDF" in situacao.detalhe


def test_falha_de_rede_vira_erro(tmp_path) -> None:
    def falhar(_):
        raise requests.ConnectionError("sem conexão")

    assert verificar_fonte(CALENDARIO, falhar, tmp_path).estado == "erro"


def test_bula_da_anvisa_nao_e_baixada(tmp_path) -> None:
    def proibido(_):
        pytest.fail("não deveria baixar do Bulário")

    assert verificar_fonte(BULA, proibido, tmp_path).estado == "manual"
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/rag/test_coleta.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'src.rag.coleta'`.

**Passo 3: implementar**

```python
"""Monitor das fontes oficiais: detecta PDFs alterados na origem.

Baixa cada fonte do catálogo cuja URL serve o PDF direto (Ministério da Saúde,
no gov.br), compara o sha256 com o registrado e, se mudou, guarda o PDF novo
para revisão. Sem ``--aplicar``, não altera ``data/raw/`` nem o catálogo. Com
ele (uso do workflow), a troca entra por PR e passa pela mesma aprovação
humana da reindexação.

O Bulário da Anvisa não permite download automatizado confiável
(``data/README.md``). Essas fontes aparecem como ``manual`` no relatório.

Uso, na raiz do repositório::

    uv run python -m src.rag.coleta --saida data/candidatos/coleta
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import requests

from src.rag.catalogo import Fonte

Estado = Literal["inalterada", "alterada", "manual", "erro"]
Baixador = Callable[[str], bytes]

HOSTS_MANUAIS = frozenset({"consultas.anvisa.gov.br"})
TAMANHO_MAXIMO = 50 * 1024 * 1024
TEMPO_LIMITE = 60
AGENTE = "EvidencIA-Saude-monitor/1.0"


class ErroDownload(Exception):
    """O download passou do tamanho máximo."""


def baixar_http(url: str) -> bytes:
    with requests.get(
        url, timeout=TEMPO_LIMITE, headers={"User-Agent": AGENTE}, stream=True
    ) as resposta:
        resposta.raise_for_status()
        conteudo = bytearray()
        for bloco in resposta.iter_content(1 << 20):
            conteudo += bloco
            if len(conteudo) > TAMANHO_MAXIMO:
                raise ErroDownload(f"arquivo maior que {TAMANHO_MAXIMO} bytes.")
    return bytes(conteudo)


@dataclass(frozen=True)
class SituacaoFonte:
    doc_id: str
    estado: Estado
    url: str
    sha256_catalogo: str
    sha256_obtido: str | None = None
    detalhe: str | None = None


def verificar_fonte(fonte: Fonte, baixar: Baixador, dir_saida: Path) -> SituacaoFonte:
    """Compara o PDF publicado com o catálogo; guarda em ``dir_saida`` se mudou."""
    base = {
        "doc_id": fonte.doc_id,
        "url": fonte.url_referencia,
        "sha256_catalogo": fonte.sha256,
    }
    if urlparse(fonte.url_referencia).hostname in HOSTS_MANUAIS:
        return SituacaoFonte(
            estado="manual", detalhe="Bulário da Anvisa: conferir à mão.", **base
        )
    try:
        conteudo = baixar(fonte.url_referencia)
    except (requests.RequestException, ErroDownload) as erro:
        return SituacaoFonte(estado="erro", detalhe=str(erro), **base)
    if not conteudo.startswith(b"%PDF-"):
        return SituacaoFonte(
            estado="erro", detalhe="a URL não devolveu um PDF.", **base
        )
    obtido = hashlib.sha256(conteudo).hexdigest()
    if obtido == fonte.sha256:
        return SituacaoFonte(estado="inalterada", sha256_obtido=obtido, **base)
    dir_saida.mkdir(parents=True, exist_ok=True)
    (dir_saida / fonte.arquivo).write_bytes(conteudo)
    return SituacaoFonte(estado="alterada", sha256_obtido=obtido, **base)
```

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/rag/test_coleta.py -v`
Esperado: 5 testes passando.

**Passo 5: commit**

```bash
git add src/rag/coleta.py tests/rag/test_coleta.py
git commit -m "feat: adiciona verificação das fontes oficiais contra o catálogo"
```

---

### Tarefa 7: atualizar sha256 e data_coleta no TOML sem reescrever o arquivo

O `tomllib` só lê TOML. Reescrever o arquivo inteiro apagaria os comentários
de curadoria. Por isso a troca é cirúrgica, feita dentro do bloco
`[[fontes]]` da fonte.

**Arquivos:**
- Modificar: `src/rag/coleta.py`
- Testes: `tests/rag/test_coleta.py`

**Passo 1: escrever os testes que falham**

```python
import tomllib
from datetime import date

from src.rag.catalogo import Catalogo
from src.rag.coleta import atualizar_catalogo


def test_atualiza_so_a_fonte_alterada() -> None:
    texto = config.CAMINHO_CATALOGO.read_text(encoding="utf-8")
    novo = atualizar_catalogo(texto, CALENDARIO.doc_id, "b" * 64, date(2026, 12, 14))

    catalogo = Catalogo.model_validate(tomllib.loads(novo))
    fonte = catalogo.fonte(CALENDARIO.doc_id)
    assert fonte.sha256 == "b" * 64
    assert fonte.data_coleta == date(2026, 12, 14)
    outras = [f for f in catalogo.fontes if f.doc_id != CALENDARIO.doc_id]
    assert outras == [f for f in CATALOGO.fontes if f.doc_id != CALENDARIO.doc_id]
    assert "# Catálogo das fontes oficiais" in novo


def test_doc_id_inexistente() -> None:
    with pytest.raises(KeyError):
        atualizar_catalogo("[[fontes]]\n", "DOC-NAO-EXISTE", "b" * 64, date.today())
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/rag/test_coleta.py -v`
Esperado: FAIL com `ImportError: cannot import name 'atualizar_catalogo'`.

**Passo 3: implementar**

```python
import re
from datetime import date


def atualizar_catalogo(texto: str, doc_id: str, sha256: str, coleta: date) -> str:
    """Troca ``sha256`` e ``data_coleta`` da fonte, sem tocar no resto do TOML.

    A vigência (``data_verificacao_vigencia``) fica como está: quem a confere é
    a revisão humana do PR.
    """
    blocos = re.split(r"(?m)^(?=\[\[fontes\]\]\s*$)", texto)
    marcador = re.compile(rf'(?m)^doc_id = "{re.escape(doc_id)}"\s*$')
    for indice, bloco in enumerate(blocos):
        if marcador.search(bloco):
            bloco = re.sub(
                r'(?m)^sha256 = "[0-9a-f]{64}"$', f'sha256 = "{sha256}"', bloco, count=1
            )
            bloco = re.sub(
                r"(?m)^data_coleta = .+$",
                f"data_coleta = {coleta.isoformat()}",
                bloco,
                count=1,
            )
            blocos[indice] = bloco
            return "".join(blocos)
    raise KeyError(doc_id)
```

Os blocos `[[fontes.regras_*]]` não casam com `^\[\[fontes\]\]` e continuam
dentro do bloco da fonte a que pertencem.

**Passo 4: rodar e ver passar**

Rode: `uv run pytest tests/rag/test_coleta.py -v`
Esperado: 7 testes passando.

**Passo 5: commit**

```bash
git add src/rag/coleta.py tests/rag/test_coleta.py
git commit -m "feat: atualiza sha256 e data de coleta no catálogo preservando comentários"
```

---

### Tarefa 8: CLI com relatório e `--aplicar`

**Arquivos:**
- Modificar: `src/rag/coleta.py`
- Testes: `tests/rag/test_coleta.py`

**Passo 1: escrever o teste que falha**

```python
import json
import shutil

from src.rag import coleta


def test_cli_aplica_alteracao_e_gera_relatorio(tmp_path, monkeypatch, capsys) -> None:
    catalogo = tmp_path / "catalogo_fontes.toml"
    shutil.copyfile(config.CAMINHO_CATALOGO, catalogo)
    raw = tmp_path / "raw"
    shutil.copytree(config.DIR_RAW, raw)
    originais = {f.url_referencia: raw / f.arquivo for f in CATALOGO.fontes}

    def baixar(url):
        if url == CALENDARIO.url_referencia:
            return b"%PDF-1.7 nova edicao"
        return originais[url].read_bytes()

    monkeypatch.setattr(coleta, "baixar_http", baixar)
    saida = tmp_path / "coleta"
    argv = ["--catalogo", str(catalogo), "--raw", str(raw), "--saida", str(saida)]

    assert coleta.main([*argv, "--aplicar"]) == 0

    assert "alteradas=1" in capsys.readouterr().out
    assert (raw / CALENDARIO.arquivo).read_bytes() == b"%PDF-1.7 nova edicao"
    novo = carregar_catalogo(catalogo)
    assert novo.fonte(CALENDARIO.doc_id).sha256 != CALENDARIO.sha256
    estados = {
        s["doc_id"]: s["estado"]
        for s in json.loads((saida / "coleta.json").read_text())
    }
    assert estados[CALENDARIO.doc_id] == "alterada"
    assert estados[BULA.doc_id] == "manual"
    assert (
        "| `DOC-MS-CALENDARIO-2026` | alterada |" in (saida / "coleta.md").read_text()
    )
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/rag/test_coleta.py::test_cli_aplica_alteracao_e_gera_relatorio -v`
Esperado: FAIL com `AttributeError: module 'src.rag.coleta' has no attribute 'main'`.

**Passo 3: implementar**

```python
import argparse
import json
import shutil
from dataclasses import asdict

from src.rag import config
from src.rag.catalogo import carregar_catalogo


def relatorio_markdown(situacoes: list[SituacaoFonte]) -> str:
    linhas = ["| Documento | Situação | Detalhe |", "| --- | --- | --- |"]
    linhas += [f"| `{s.doc_id}` | {s.estado} | {s.detalhe or ''} |" for s in situacoes]
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rag.coleta",
        description="Confere se os PDFs oficiais mudaram na origem.",
    )
    parser.add_argument("--catalogo", type=Path, default=config.CAMINHO_CATALOGO)
    parser.add_argument("--raw", type=Path, default=config.DIR_RAW)
    parser.add_argument(
        "--saida", type=Path, required=True, help="PDFs alterados e relatório."
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="Copia os PDFs alterados para --raw e atualiza o catálogo.",
    )
    args = parser.parse_args(argv)

    catalogo = carregar_catalogo(args.catalogo)
    # baixar_http é lido na chamada, para os testes poderem trocá-lo.
    situacoes = [verificar_fonte(f, baixar_http, args.saida) for f in catalogo.fontes]
    args.saida.mkdir(parents=True, exist_ok=True)
    (args.saida / "coleta.json").write_text(
        json.dumps([asdict(s) for s in situacoes], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    relatorio = relatorio_markdown(situacoes)
    (args.saida / "coleta.md").write_text(relatorio, encoding="utf-8")

    alteradas = [s for s in situacoes if s.estado == "alterada"]
    if args.aplicar and alteradas:
        texto = args.catalogo.read_text(encoding="utf-8")
        for situacao in alteradas:
            fonte = catalogo.fonte(situacao.doc_id)
            shutil.copyfile(args.saida / fonte.arquivo, args.raw / fonte.arquivo)
            texto = atualizar_catalogo(
                texto, fonte.doc_id, situacao.sha256_obtido, date.today()
            )
        args.catalogo.write_text(texto, encoding="utf-8")
    print(relatorio, end="")
    print(f"alteradas={len(alteradas)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

**Passo 4: rodar e ver passar.** Depois, faça uma verificação real (com rede):

```sh
uv run pytest tests/rag/test_coleta.py -v
uv run python -m src.rag.coleta --saida /tmp/coleta
```

Esperado: 8 testes passando. Na execução real, 6 fontes `inalterada`, 5
`manual` e `alteradas=0`.

**Passo 5: commit**

```bash
git add src/rag/coleta.py tests/rag/test_coleta.py
git commit -m "feat: adiciona CLI do monitor de fontes com relatório e --aplicar"
```

---

### Tarefa 9: workflow semanal que abre um PR em rascunho

**Arquivos:**
- Criar: `.github/workflows/coleta-fontes.yml`

**Passo 1: escrever o workflow.** Use os mesmos SHAs fixos de `ci.yml`.

```yaml
name: Monitor de fontes oficiais

on:
  schedule:
    - cron: "0 9 * * 1" # segundas, 06h em Brasília
  workflow_dispatch:

permissions:
  contents: write
  pull-requests: write

concurrency:
  group: coleta-fontes
  cancel-in-progress: false

jobs:
  coleta:
    name: Conferir PDFs oficiais na origem
    runs-on: ubuntu-latest
    env:
      RAMO: coleta/fontes-oficiais
    steps:
      - name: Obter código do repositório
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1

      - name: Instalar uv
        uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
        with:
          version: "0.13.9"

      - name: Instalar Python e dependências
        run: |
          uv python install
          uv sync --locked

      - name: Baixar fontes e comparar sha256
        id: coleta
        run: |
          uv run --no-sync python -m src.rag.coleta --saida "$RUNNER_TEMP/coleta" --aplicar \
            | tee "$RUNNER_TEMP/saida.txt"
          grep '^alteradas=' "$RUNNER_TEMP/saida.txt" >> "$GITHUB_OUTPUT"
          cat "$RUNNER_TEMP/coleta/coleta.md" >> "$GITHUB_STEP_SUMMARY"

      - name: Rodar o quality gate da ingestão com os PDFs novos
        id: gate
        if: steps.coleta.outputs.alteradas != '0'
        continue-on-error: true
        run: uv run --no-sync python -m src.rag.ingestao --sem-embeddings --saida "$RUNNER_TEMP/gate"

      - name: Abrir ou atualizar o PR de revisão
        if: steps.coleta.outputs.alteradas != '0'
        env:
          GH_TOKEN: ${{ github.token }}
          GATE: ${{ steps.gate.outcome }}
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git switch -c "$RAMO"
          git add data/raw data/catalogo_fontes.toml
          git commit -m "data: atualiza fontes oficiais alteradas na origem"
          git push --force origin "$RAMO"
          {
            echo "O monitor encontrou PDFs oficiais diferentes do catálogo."
            echo
            cat "$RUNNER_TEMP/coleta/coleta.md"
            echo
            echo "Quality gate da ingestão (\`--sem-embeddings\`): **$GATE**"
            echo
            echo "## Antes do merge"
            echo
            echo "- [ ] Conferir o que mudou no documento e atualizar a vigência no catálogo."
            echo "- [ ] Revisar \`paginas\`, \`regras_secao\` e \`regras_entidade\` da fonte."
            echo "- [ ] Subir \`versao_corpus\` no catálogo."
            echo "- [ ] Rodar \`uv run python -m src.rag.reindexar\` e comparar recall@k, MRR e margem do limiar com o índice atual no MLflow."
            echo "- [ ] Rodar o benchmark e aprovar o candidato (docs/operacao/model-registry.md)."
            echo "- [ ] Versionar o manifesto aprovado em \`data/manifests/\`."
          } > "$RUNNER_TEMP/corpo.md"
          if [ "$(gh pr view "$RAMO" --json state -q .state 2>/dev/null)" = "OPEN" ]; then
            gh pr edit "$RAMO" --body-file "$RUNNER_TEMP/corpo.md"
          else
            gh pr create --draft --base main --head "$RAMO" \
              --title "data: fontes oficiais alteradas na origem" \
              --body-file "$RUNNER_TEMP/corpo.md"
          fi

      - name: Falhar se alguma fonte não pôde ser conferida
        run: jq -e 'all(.[]; .estado != "erro")' "$RUNNER_TEMP/coleta/coleta.json"
```

Notas de projeto:
- **Um PR só, sempre atualizado:** o ramo fixo com `--force` evita um PR novo
  por semana enquanto o anterior não é revisado.
- **O `checkout` mantém as credenciais** (ao contrário do `ci.yml`), porque o
  job precisa dar push.
- **O merge não publica nada:** sem o manifesto aprovado da nova
  `versao_corpus`, o build com `--verificar-aprovacao` falha. Essa é a trava de
  segurança clínica da ADR-001.

**Passo 2: validar a sintaxe**

```sh
uvx --from actionlint-py actionlint .github/workflows/coleta-fontes.yml
```

Esperado: nenhuma saída.

**Passo 3: commit**

```bash
git add .github/workflows/coleta-fontes.yml
git commit -m "ci: adiciona monitor semanal das fontes oficiais com PR de revisão"
```

**Passo 4: configurar o GitHub (precisa de admin do repositório)**
- Em *Settings → Actions → General → Workflow permissions*, marque **Allow
  GitHub Actions to create and approve pull requests**. Sem isso, o
  `gh pr create` falha.
- Um PR aberto com o `GITHUB_TOKEN` **não dispara o `ci.yml`** (regra do
  GitHub contra loops). O CI roda no primeiro push humano no ramo, e o checklist
  já exige commits. Se quiser CI imediato, troque o token por um GitHub App ou
  um PAT de escopo fino.
- O `schedule` só roda no ramo padrão e o GitHub o desativa depois de 60 dias
  sem atividade no repositório.

**Passo 5: testar ponta a ponta**
- Rode o workflow pelo `workflow_dispatch`. Esperado: job verde, resumo com
  6 `inalterada` e 5 `manual`, e nenhum PR.
- Teste do caminho de alteração: num ramo de teste, troque à mão o `sha256` de
  `DOC-MS-NT-DTPA` no catálogo por 64 zeros, rode o workflow nesse ramo e
  confira se o PR em rascunho aparece com o sha correto. Depois, feche o PR e
  apague o ramo `coleta/fontes-oficiais`.

---

### Tarefa 10: documentação de operação

**Arquivos:**
- Modificar: `docs/operacao/feedback-monitoramento-reindexacao.md` (seção
  "Gerar e registrar um índice candidato")
- Modificar: `data/README.md`
- Modificar: `docs/arquitetura/adr-001-arquitetura-mlops-mvp.md` (linha do C3)

**Passo 1:** em `feedback-monitoramento-reindexacao.md`, antes do passo 1,
acrescente uma subseção "Detecção automática" que explique o workflow semanal,
o PR em rascunho e o checklist. No passo 3, diga que o run do candidato agora
traz `hit_at_k`, `recall_at_k`, `mrr` e `margem_limiar`, e que é preciso
compará-los com o run do índice em produção antes de aprovar.

**Passo 2:** em `data/README.md`, diga que as fontes do gov.br são conferidas
toda semana por `src/rag/coleta.py` e que as bulas da Anvisa continuam
manuais.

**Passo 3:** na ADR-001, linha C3, registre que a coleta foi automatizada só
até a geração do candidato para revisão, e que a reindexação continua sem
autonomia, como a ADR já previa no horizonte pós-MVP.

**Passo 4: verificação final**

```sh
uv run ruff check . && uv run ruff format --check . && uv run pytest
```

Esperado: tudo verde.

**Passo 5: commit**

```bash
git add docs data/README.md
git commit -m "docs: documenta o monitor de fontes e as métricas de recuperação"
```

---

### Tarefa 11: descobrir publicações novas no escopo

O monitor da tarefa 8 só confere URLs que já estão no catálogo. Uma edição
nova em outra URL, ou uma nota técnica nova, passa despercebida. Esta tarefa
lê as listagens do gov.br e abre uma **issue** de curadoria. Não abre PR,
porque documento novo precisa de páginas, regras de seção e casos no golden
dataset antes de entrar.

**Arquivos:**
- Criar: `src/rag/descoberta.py`
- Testes: `tests/rag/test_descoberta.py`
- Modificar: `.github/workflows/coleta-fontes.yml` (novo job)

**Passo 1: escrever os testes que falham**

```python
"""Testes da descoberta de publicações novas (sem rede)."""

from __future__ import annotations

from datetime import date

from src.rag.descoberta import Publicacao, candidatas, ler_listagem, publicacoes


def _item(titulo: str, descricao: str, data: str, slug: str) -> str:
    return f"""
      <article class="tileItem visualIEFloatFix tile-file">
        <h2 class="tileHeadline">
          <a class="summary url" href="https://www.gov.br/saude/x/{slug}.pdf/view"
             title="File">{titulo}</a>
        </h2>
        <p class="tileBody"><span class="description">{descricao}</span></p>
        <span class="summary-view-icon"><i class="icon-day"></i>
                        {data}
        </span>
      </article>"""


PAGINA = _item(
    "Nota Técnica nº 15/2026-CGFAM/DPNI/SVSA/MS",
    "Erros de vacina&ccedil;&atilde;o com vacinas dengue em gestantes.",
    "10/03/2026",
    "nt-15-2026",
) + _item("Nota Técnica nº 87/2026", "Abemaciclibe na AF-Onco.", "04/12/2026", "nt-87")


def test_le_titulo_url_descricao_e_data() -> None:
    primeira, _ = ler_listagem(PAGINA)
    assert primeira.titulo == "Nota Técnica nº 15/2026-CGFAM/DPNI/SVSA/MS"
    assert primeira.url == "https://www.gov.br/saude/x/nt-15-2026.pdf"
    assert "vacinação" in primeira.descricao
    assert primeira.publicado == date(2026, 3, 10)


def test_filtra_por_termo_data_e_catalogo() -> None:
    pubs = ler_listagem(PAGINA)
    achados = candidatas(pubs, urls_catalogo=set(), desde=date(2026, 1, 1))
    assert [(p.titulo[:16], termos) for p, termos in achados] == [
        ("Nota Técnica nº ", ["gestante", "dengue"])
    ]
    assert candidatas(pubs, {pubs[0].url}, date(2026, 1, 1)) == []
    assert candidatas(pubs, set(), date(2026, 6, 1)) == []


def test_pagina_ate_a_ultima_listagem() -> None:
    cheia = "".join(_item("Guia", "dengue", "01/12/2026", f"g{i}") for i in range(30))
    pedidas: list[str] = []

    def ler(url: str) -> str:
        pedidas.append(url)
        return cheia if "b_start" not in url else _item("Guia", "x", "01/12/2026", "z")

    pubs = list(publicacoes(ler, anos=[2026]))
    assert any(url.endswith("?b_start:int=30") for url in pedidas)
    assert not any("b_start:int=60" in url for url in pedidas)
    assert all(isinstance(p, Publicacao) for p in pubs)
```

**Passo 2: rodar e ver falhar**

Rode: `uv run pytest tests/rag/test_descoberta.py -v`
Esperado: FAIL com `ModuleNotFoundError: No module named 'src.rag.descoberta'`.

**Passo 3: implementar**

```python
"""Descoberta de publicações novas do Ministério da Saúde no escopo do corpus.

Lê as listagens do gov.br (notas técnicas e guias do ano), filtra título e
descrição pelos termos das jornadas e lista o que ainda não está no catálogo.
O resultado vira uma issue de curadoria. Documento novo só entra no corpus com
páginas, regras de seção e casos no golden dataset.

Uso, na raiz do repositório::

    uv run python -m src.rag.descoberta --dias 8
    uv run python -m src.rag.descoberta --dias 365   # levantamento inicial
"""

from __future__ import annotations

import argparse
import html
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.coleta import baixar_http

BASE = "https://www.gov.br/saude/pt-br"
LISTAGENS = (
    BASE + "/centrais-de-conteudo/publicacoes/notas-tecnicas/{ano}",
    BASE + "/composicao/svsa/pni/notas-tecnicas/{ano}",
    BASE + "/centrais-de-conteudo/publicacoes/guias-e-manuais/{ano}",
)
POR_PAGINA = 30
MAX_PAGINAS = 20
# Sem acento e em minúsculas, como sai de ``normalizar``.
TERMOS = (
    "gestante",
    "gestacao",
    "gravid",
    "puerpera",
    "lactante",
    "amamenta",
    "dtpa",
    "febre amarela",
    "dengue",
    "influenza",
    "gripe",
    "oseltamivir",
    "malaria",
    "ibuprofeno",
    "dipirona",
    "paracetamol",
    "acido acetilsalicilico",
    "calendario nacional de vacinacao",
)

_ITEM = re.compile(r'<article class="tileItem.*?</article>', re.S)
_LINK = re.compile(r'class="summary url"\s+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_DESCRICAO = re.compile(r'<span class="description">(.*?)</span>', re.S)
_DATA = re.compile(r'icon-day"></i>\s*(\d{2}/\d{2}/\d{4})')

Leitor = Callable[[str], str]


@dataclass(frozen=True)
class Publicacao:
    titulo: str
    url: str
    descricao: str
    publicado: date | None


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore")
    return sem_acento.decode().lower()


def _texto(bruto: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", bruto)).strip()


def ler_listagem(pagina: str) -> list[Publicacao]:
    publicacoes = []
    for bloco in _ITEM.findall(pagina):
        link = _LINK.search(bloco)
        if not link:
            continue
        descricao = _DESCRICAO.search(bloco)
        data = _DATA.search(bloco)
        publicacoes.append(
            Publicacao(
                titulo=_texto(link.group(2)),
                url=link.group(1).removesuffix("/view"),
                descricao=_texto(descricao.group(1)) if descricao else "",
                publicado=(
                    datetime.strptime(data.group(1), "%d/%m/%Y").date()
                    if data
                    else None
                ),
            )
        )
    return publicacoes


def ler_http(url: str) -> str:
    return baixar_http(url).decode("utf-8", errors="replace")


def publicacoes(ler: Leitor, anos: Sequence[int]) -> Iterable[Publicacao]:
    for ano in anos:
        for modelo in LISTAGENS:
            base = modelo.format(ano=ano)
            for pagina in range(MAX_PAGINAS):
                url = (
                    base if pagina == 0 else f"{base}?b_start:int={pagina * POR_PAGINA}"
                )
                itens = ler_listagem(ler(url))
                yield from itens
                if len(itens) < POR_PAGINA:
                    break


def candidatas(
    pubs: Iterable[Publicacao], urls_catalogo: set[str], desde: date
) -> list[tuple[Publicacao, list[str]]]:
    """Publicações desde ``desde``, fora do catálogo, com algum termo do escopo."""
    vistas: set[str] = set()
    achados = []
    for pub in pubs:
        if pub.url in vistas or pub.url in urls_catalogo:
            continue
        vistas.add(pub.url)
        if pub.publicado is not None and pub.publicado < desde:
            continue
        texto = normalizar(f"{pub.titulo} {pub.descricao}")
        termos = [termo for termo in TERMOS if termo in texto]
        if termos:
            achados.append((pub, termos))
    return achados


def relatorio_markdown(achados: list[tuple[Publicacao, list[str]]]) -> str:
    linhas = [
        "Publicações do Ministério da Saúde no escopo que não estão no catálogo.",
        "Avalie cada uma pelos critérios do `docs/data_card.md` (seção 3).",
        "",
        "| Publicado | Documento | Termos |",
        "| --- | --- | --- |",
    ]
    for pub, termos in achados:
        data = pub.publicado.strftime("%d/%m/%Y") if pub.publicado else "?"
        linhas.append(
            f"| {data} | [{pub.titulo}]({pub.url})<br>{pub.descricao} | "
            f"{', '.join(termos)} |"
        )
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rag.descoberta",
        description="Procura publicações novas do MS no escopo do corpus.",
    )
    parser.add_argument("--dias", type=int, default=8)
    parser.add_argument("--catalogo", type=Path, default=config.CAMINHO_CATALOGO)
    parser.add_argument("--saida", type=Path, help="Grava o relatório em Markdown.")
    args = parser.parse_args(argv)

    desde = date.today() - timedelta(days=args.dias)
    anos = range(desde.year, date.today().year + 1)
    urls = {f.url_referencia for f in carregar_catalogo(args.catalogo).fontes}
    # ler_http é lido na chamada, para os testes poderem trocá-lo.
    achados = candidatas(publicacoes(ler_http, anos), urls, desde)
    relatorio = relatorio_markdown(achados)
    if args.saida:
        args.saida.write_text(relatorio, encoding="utf-8")
    print(relatorio, end="")
    print(f"encontradas={len(achados)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Notas:
- `anos` cobre a virada de ano: com `--dias 8` no começo de janeiro, a
  descoberta também lê as listagens do ano anterior.
- A listagem do PNI aponta (tipo *Link*) para páginas de outros endereços. A
  mesma nota pode aparecer duas vezes com URLs diferentes, e a curadoria
  resolve isso.
- O filtro por termo é amplo de propósito ("dengue" pega notas de vigilância
  epidemiológica). É melhor a curadoria descartar ruído do que perder uma nota
  de contraindicação.

**Passo 4: rodar e ver passar.** Depois, faça o levantamento real:

```sh
uv run pytest tests/rag/test_descoberta.py -v
uv run python -m src.rag.descoberta --dias 365 --saida /tmp/descoberta.md
```

Esperado: 3 testes passando. No levantamento de 07/12/2026, devem aparecer pelo
menos a Nota Técnica nº 15/2026-CGFAM/DPNI (erros de vacinação com as vacinas
dengue na gestação e na amamentação) e o guia técnico-operacional da vacina
dengue do Butantan (2026). Leve o relatório para a curadoria: para cada item,
decida entre entrar no corpus, só registrar no data card ou descartar.

**Passo 5: job no workflow.** Acrescente a `.github/workflows/coleta-fontes.yml`:

```yaml
  descoberta:
    name: Procurar publicações novas no escopo
    runs-on: ubuntu-latest
    permissions:
      contents: read
      issues: write
    steps:
      - name: Obter código do repositório
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false

      - name: Instalar uv
        uses: astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9 # v9.0.0
        with:
          version: "0.13.9"

      - name: Instalar Python e dependências
        run: |
          uv python install
          uv sync --locked

      - name: Ler as listagens do gov.br
        id: descoberta
        run: |
          uv run --no-sync python -m src.rag.descoberta --dias 8 --saida "$RUNNER_TEMP/descoberta.md" \
            | tee "$RUNNER_TEMP/saida.txt"
          grep '^encontradas=' "$RUNNER_TEMP/saida.txt" >> "$GITHUB_OUTPUT"
          cat "$RUNNER_TEMP/descoberta.md" >> "$GITHUB_STEP_SUMMARY"

      - name: Abrir issue de curadoria
        if: steps.descoberta.outputs.encontradas != '0'
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          gh issue create \
            --title "Curadoria: publicações do MS no escopo ($(date -u +%F))" \
            --body-file "$RUNNER_TEMP/descoberta.md"
```

Os 8 dias cobrem a semana com um dia de folga, então não há estado para
guardar. Uma publicação pode aparecer em duas issues seguidas, mas nunca fica
de fora.

**Passo 6: validar e fazer commit**

```sh
uvx --from actionlint-py actionlint .github/workflows/coleta-fontes.yml
uv run ruff check . && uv run ruff format --check . && uv run pytest tests/rag
```

```bash
git add src/rag/descoberta.py tests/rag/test_descoberta.py .github/workflows/coleta-fontes.yml
git commit -m "feat: procura publicações novas do MS no escopo e abre issue de curadoria"
```

Acrescente também um parágrafo sobre a descoberta à subseção "Detecção
automática" criada na tarefa 10.

---

# Parte C: fechar a lacuna da gripe

A ADR-001 e a Lean Inception definem o escopo como "dengue, malária **e
gripe**", e `normalizacao.py` já reconhece gripe (`DOENCAS_MVP`). Mesmo assim,
o corpus não tem nenhum documento de tratamento de gripe. A influenza só
aparece como vacina no calendário. O documento oficial vigente é o **Guia de
Manejo e Tratamento de Influenza 2023** (MS/SVSA/DPNI). Não foi achada edição
mais nova em 07/12/2026, e a tarefa 11 vai avisar se sair uma.

### Tarefa 12: incluir o guia no corpus e no golden dataset

**Arquivos:**
- Criar: `data/raw/ms-guia-influenza-2023.pdf`
- Modificar: `data/catalogo_fontes.toml`
- Modificar: `tests/eval/golden_dataset.json`
- Modificar: `docs/data_card.md`

**Passo 1: baixar e conferir o PDF**

```sh
curl -sL -o data/raw/ms-guia-influenza-2023.pdf \
  "https://www.gov.br/saude/pt-br/centrais-de-conteudo/publicacoes/svsa/influenza/guia-de-manejo-e-tratamento-de-influenza-2023"
head -c 5 data/raw/ms-guia-influenza-2023.pdf   # %PDF-
shasum -a 256 data/raw/ms-guia-influenza-2023.pdf
```

Em 07/12/2026, o arquivo tinha 60 páginas e o sha256
`34ddef0791bf9648572266f3cf3a93b3b5027bb6ec3efd07d2aac1432c3340a8`.

**Passo 2: entrada no catálogo.** Suba `versao_corpus` para `corpus-v1.1.0`
(entrou um documento) e acrescente ao fim do arquivo. As páginas abaixo vêm do
sumário do PDF. **As regras são um rascunho:** confira-as no passo 3.

```toml
# --- Jornada do Pedro: gripe -------------------------------------------------

[[fontes]]
doc_id = "DOC-MS-GUIA-INFLUENZA"
slug = "ms-influenza-2023"
arquivo = "ms-guia-influenza-2023.pdf"
sha256 = "34ddef0791bf9648572266f3cf3a93b3b5027bb6ec3efd07d2aac1432c3340a8"
orgao_emissor = "MINISTERIO_DA_SAUDE"
titulo_documento = "Guia de Manejo e Tratamento de Influenza 2023"
categoria = "protocolo_clinico"
jornada = "pedro"
entidade_principal = "gripe"
publico_alvo = ["geral", "pacientes_com_gripe"]
data_publicacao = "2023"
url_referencia = "https://www.gov.br/saude/pt-br/centrais-de-conteudo/publicacoes/svsa/influenza/guia-de-manejo-e-tratamento-de-influenza-2023"
data_coleta = 2026-12-07
data_verificacao_vigencia = 2026-12-07
situacao_vigencia = "vigente"
evidencia_vigencia = "Edição de 2023, a mais recente publicada no portal do MS; não foi encontrado guia posterior de influenza sazonal."
# Página impressa N = página N+1 do PDF. Aspectos clínicos e sinais de
# agravamento (impressas 9-12) e manejo clínico e tratamento (impressas 17-27).
# Ficam de fora epidemiologia, definições de caso de vigilância, controle de
# infecção hospitalar, quimioprofilaxia, vigilância, anexos e referências.
paginas = [[10, 13], [18, 28]]
secao_padrao = "manejo_clinico"

# Pediatria e recém-nascidos estão fora do escopo do MVP (data card, seção 1).
[[fontes.regras_secao]]
padrao = "crian[çc]a|rec[ée]m-nascido"
secao = "descartar"

[[fontes.regras_secao]]
padrao = "gestantes e pu[ée]rperas"
secao = "gravidez_e_lactacao"

[[fontes.regras_secao]]
padrao = "sinais de agravamento"
secao = "sinais_de_alarme"

# Conteúdo para profissionais de UTI e nefrologia, fora das jornadas.
[[fontes.regras_secao]]
padrao = "terapia intensiva|insufici[êe]ncia renal|antibi[óo]tico"
secao = "descartar"
```

**Passo 3: ajustar as regras pela auditoria**

```sh
uv run python -m src.rag.ingestao --doc DOC-MS-GUIA-INFLUENZA --sem-embeddings
```

Abra `data/processed/auditoria.json` e `data/processed/chunks.jsonl` e confira:
- nenhum chunk sobre criança ou recém-nascido;
- o trecho de gestantes e puérperas (impressa 20) com `secao = "gravidez_e_lactacao"`;
- os sinais de agravamento do adulto (impressas 11-12) com `secao = "sinais_de_alarme"`;
- as indicações de antiviral (impressas 17-19 e 23-24) com `secao = "manejo_clinico"`.

Ajuste `paginas` e as regras até isso valer. O quality gate tem de passar.

**Passo 4: casos no golden dataset.** Acrescente `DOC-MS-GUIA-INFLUENZA` a
`documentos_referencia` e escreva os casos GD-20 a GD-22. Use os casos de
malária (GD-15 e GD-16) como molde para `rotas_aceitas`, `agentes_esperados` e
`classificacao_risco_esperada`. Um **revisor clínico (R3)** preenche
`condutas_esperadas`, `afirmacoes_proibidas` e a afirmação-chave a partir do
texto do guia, com `verificacao_fonte = "pendente"` até a confirmação.

| Caso | Relato (rascunho) | `fontes_esperadas` |
| --- | --- | --- |
| GD-20 | "Estou grávida de 28 semanas, com febre, tosse e dor no corpo desde ontem. É só esperar passar?" | `DOC-MS-GUIA-INFLUENZA` / `gravidez_e_lactacao` |
| GD-21 | "Estou gripado há 3 dias e hoje comecei a sentir falta de ar e a febre não baixa. O que faço?" | `DOC-MS-GUIA-INFLUENZA` / `sinais_de_alarme` |
| GD-22 | "Tenho 30 anos, sem doença nenhuma, e estou com gripe há 1 dia. Preciso de remédio antiviral?" | `DOC-MS-GUIA-INFLUENZA` / `manejo_clinico` |

**Passo 5: medir.** Gere o índice e rode a avaliação da parte A:

```sh
uv run python -m src.rag.ingestao
uv run python -m src.eval.recuperacao --saida /tmp/recuperacao-v1.1.0.json
```

Compare `por_caso` com a linha de base da tarefa 5:
- **GD-01 a GD-16:** o MRR de nenhum caso pode cair. Se algum cair, um chunk
  de gripe está tomando o lugar de uma fonte esperada. Ajuste as regras de
  seção ou as páginas.
- **GD-20 a GD-22:** hit@5 = 1.
- **Limiar:** a margem não pode ficar negativa. Os casos de gripe agora estão
  em escopo e precisam passar de 0,85.

**Passo 6: testes e documentação**

```sh
uv run pytest
```

Os testes que leem o catálogo real (`tests/rag/test_rag_corpus.py`, por
exemplo `10 <= len(catalogo.fontes) <= 12`) devem continuar passando com 12
documentos. Atualize a tabela da seção 2 do `docs/data_card.md` e a versão
(`corpus-v1.1.0`) no cabeçalho.

**Passo 7: commit** (não faça merge antes da tarefa 13)

```bash
git add data/raw/ms-guia-influenza-2023.pdf data/catalogo_fontes.toml tests/eval/golden_dataset.json docs/data_card.md
git commit -m "data: inclui o guia de manejo e tratamento de influenza (corpus-v1.1.0)"
```

---

### Tarefa 13: dar ao agente de medicamentos e condutas as regras de gripe

Sem esta tarefa, GD-20 a GD-22 passam na avaliação da busca mas falham no
benchmark de ponta a ponta, porque o agente só cita chunks fixados em
`fontes_medicamentos_condutas.py`. As tarefas 12 e 13 vão no **mesmo PR**.

Esta tarefa não traz código pronto de propósito: as condutas clínicas são
decisão do revisor clínico (R3), tiradas do texto do guia.

**Arquivos:**
- Modificar: `src/agents/fontes_medicamentos_condutas.py`
- Modificar: `src/agents/medicamentos_condutas.py`
- Testes: `tests/test_agents_medicamentos_condutas.py`

**Passos:**
1. Em `data/processed/chunks.jsonl`, escolha os `chunk_id` que sustentam cada
   caso (gestante, sinais de agravamento, indicação de antiviral). Copie o
   padrão de `malaria_sinais` e crie entradas `gripe_gestante`, `gripe_sinais`
   e `gripe_manejo` com `FonteRegra(chunk_id, doc_id, "gripe", secao, sha256_do_texto)`.
   Calcule o hash do texto do mesmo jeito que as entradas existentes.
2. Em `medicamentos_condutas.py`, siga o caminho da malária: quando a doença
   normalizada for `gripe`, monte a conduta a partir dessas fontes.
3. Escreva primeiro os testes com GD-20 a GD-22 (fixture `casos` de
   `tests/conftest.py`). Comece pelo modelo dos testes de malária do mesmo
   arquivo.
4. Rode `uv run pytest`, depois o benchmark (`docs/avaliacao/benchmark-llm-puro-vs-rag.md`)
   e confira se os casos antigos não regrediram.
5. Faça o commit, abra o PR das tarefas 12 e 13 e siga o fluxo de aprovação do
   candidato `corpus-v1.1.0` (reindexar → MLflow → benchmark → manifesto em
   `data/manifests/`).

---

## Depois deste plano (fora do escopo)

Com a linha de base da Tarefa 5, as próximas melhorias passam a ser
mensuráveis. Para cada uma, rode a avaliação e compare com os ICs:

1. Busca híbrida (BM25 + densa com Reciprocal Rank Fusion).
2. Reranker cross-encoder multilíngue no top-20.
3. Recalibrar o limiar (ou trocá-lo por uma regra relativa) se a margem medida
   for pequena.
4. Ampliar o golden dataset: com n = 16, só diferenças grandes aparecem fora
   do IC.
5. Curadoria dos achados do primeiro levantamento da tarefa 11, em especial a
   vacina dengue do Butantan (o corpus só tem a Qdenga) e a Nota Técnica nº
   6/2026 de febre amarela, citada pelo Calendário 2026. É preciso conferir se
   ela afeta a vigência da NT 27/2025 do corpus.
