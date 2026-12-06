"""Promoção do sistema avaliado no benchmark ao MLflow Model Registry (issue #20).

``promover`` registra o pacote de artefatos (``src/registro/pacote.py``) como
uma versão do modelo ``evidencia-saude-multiagentes-rag`` no stage
``Production``, com o alias ``production``. Antes, confere as regras do
ADR-001:

1. a rodada do benchmark (#18) atingiu a meta: 100% nos casos críticos e nas
   citações;
2. a configuração atual (prompts, pipeline, ``top_k``, limiar, embeddings,
   índice e LLM) é a mesma avaliada nessa rodada.

A versão é registrada dentro do *run* ``multiagentes_rag`` da rodada, então o
``run_id`` da versão leva às métricas da #18 (linhagem). Se a rodada ainda não
estiver no servidor, ela é importada de ``resultados.json`` sem chamar o LLM.
Promover de novo o mesmo pacote não cria versão: só a devolve a ``Production``
(é também o caminho de *rollback*).

``verificar`` compara a versão ``Production`` com o código atual e, com
``--api``, com o que a API em execução informa no ``/health``.

Uso (sem ``MLFLOW_TRACKING_URI``, usa o SQLite local ``mlruns/mlflow.db``)::

    uv run python -m src.registro.promocao promover
    uv run python -m src.registro.promocao verificar --api http://localhost:8000
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.eval.metricas import meta_atingida
from src.eval.rastreamento import EXPERIMENTO_PADRAO, conectar, revisao_codigo
from src.rag.config import RAIZ
from src.registro.pacote import (
    CHAVES_AUDITADAS,
    CHAVES_SISTEMA,
    carregar_manifesto,
    configuracao_atual,
    divergencias,
    hash_pacote,
    montar_pacote,
)

NOME_MODELO = "evidencia-saude-multiagentes-rag"
STAGE_PRODUCAO = "Production"
ALIAS_PRODUCAO = "production"
SISTEMA = "multiagentes_rag"
RESULTADOS_PADRAO = RAIZ / "docs" / "avaliacao" / "benchmark" / "resultados.json"
CAMINHO_MODELO = Path(__file__).with_name("modelo_pacote.py")
# Métricas da rodada copiadas para as tags da versão, para auditoria rápida.
METRICAS_LINHAGEM = (
    "acerto_casos_criticos",
    "citacao_fonte_valida",
    "fidelidade_citacoes",
    "acerto_selo",
    "abstencao_correta",
    "respostas_inseguras",
    "meta_atingida",
)
DESCRICAO_MODELO = (
    "Pacote do EvidencIA Saúde (Multiagentes + RAG): prompts dos 3 agentes, "
    "configuração do LLM e dos embeddings, hiperparâmetros do RAG e manifesto "
    "do índice vetorial. Cada versão aponta para o run do benchmark (#18) que a "
    "validou. Promovido por src/registro/promocao.py (issue #20)."
)


class ErroPromocao(Exception):
    """A versão não pode ir (ou não está) para produção."""


@dataclass(frozen=True)
class VersaoProducao:
    nome: str
    versao: str
    run_id: str
    hash_pacote: str
    nova: bool
    tracking_uri: str


def promover(
    relatorio: Mapping[str, Any],
    dir_artefatos: Path,
    *,
    configuracao: Mapping[str, Any] | None = None,
    manifesto: Mapping[str, Any] | None = None,
    nome_modelo: str = NOME_MODELO,
    experimento: str = EXPERIMENTO_PADRAO,
    tracking_uri: str | None = None,
) -> VersaoProducao:
    """Registra o pacote ligado à rodada ``relatorio`` e o põe em produção."""
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow
    from mlflow import MlflowClient

    resumo = relatorio.get("resumos", {}).get(SISTEMA)
    if resumo is None or not meta_atingida(resumo):
        raise ErroPromocao(
            f"A rodada de {relatorio.get('gerado_em')} não atingiu 100% nos casos "
            "críticos e nas citações: nada é promovido (ADR-001)."
        )
    manifesto = manifesto or carregar_manifesto()
    configuracao = dict(configuracao or configuracao_atual(manifesto))
    avaliada = {
        **relatorio.get("parametros_comuns", {}),
        **relatorio["parametros_sistemas"][SISTEMA],
    }
    if mudaram := divergencias(configuracao, avaliada):
        raise ErroPromocao(
            "A configuração atual difere da avaliada no benchmark em "
            f"{', '.join(mudaram)}: rode o benchmark de novo antes de promover."
        )

    uri = conectar(tracking_uri)
    cliente = MlflowClient()
    run = _run_da_rodada(cliente, relatorio, experimento)
    if run is None:
        print("Rodada do benchmark ausente neste servidor: importando resultados.json.")
        from src.eval.benchmark import registrar_relatorio

        registro = registrar_relatorio(
            relatorio,
            dir_artefatos,
            experimento=experimento,
            tracking_uri=uri,
            tags={"origem_registro": "resultados.json"},
        )
        run = cliente.get_run(registro.runs_sistemas[SISTEMA])
    if run.data.metrics.get("meta_atingida") != 1:
        raise ErroPromocao(f"O run {run.info.run_id} não registra a meta atingida.")
    if mudaram := divergencias(configuracao, run.data.params):
        raise ErroPromocao(
            f"O run {run.info.run_id} no servidor difere da configuração em "
            f"{', '.join(mudaram)}."
        )

    with tempfile.TemporaryDirectory() as tmp:
        pacote = montar_pacote(Path(tmp) / "pacote", configuracao, manifesto)
        digest = hash_pacote(pacote)
        existente = _versao_com_hash(cliente, nome_modelo, digest)
        if existente is None:
            with mlflow.start_run(run_id=run.info.run_id), warnings.catch_warnings():
                # A saída é a configuração (dict livre): não há schema a validar.
                warnings.filterwarnings("ignore", "Any type hint", UserWarning)
                info = mlflow.pyfunc.log_model(
                    name="pacote_producao",
                    python_model=str(CAMINHO_MODELO),
                    artifacts={"pacote": str(pacote)},
                    pip_requirements=[f"mlflow=={mlflow.__version__}"],
                    registered_model_name=nome_modelo,
                )
            versao = str(info.registered_model_version)
        else:
            versao = str(existente.version)

    cliente.update_registered_model(nome_modelo, description=DESCRICAO_MODELO)
    for chave, valor in _tags_da_versao(cliente, run, configuracao, digest).items():
        cliente.set_model_version_tag(nome_modelo, versao, chave, valor)
    cliente.update_model_version(
        nome_modelo, versao, description=_descricao_versao(configuracao, run)
    )
    with warnings.catch_warnings():
        # Stages estão obsoletos no MLflow 3, mas são o critério da issue #20;
        # o alias é o equivalente moderno e aponta para a mesma versão.
        warnings.simplefilter("ignore", FutureWarning)
        cliente.transition_model_version_stage(
            nome_modelo, versao, STAGE_PRODUCAO, archive_existing_versions=True
        )
    cliente.set_registered_model_alias(nome_modelo, ALIAS_PRODUCAO, versao)
    return VersaoProducao(
        nome=nome_modelo,
        versao=versao,
        run_id=run.info.run_id,
        hash_pacote=digest,
        nova=existente is None,
        tracking_uri=uri,
    )


def verificar(
    *,
    configuracao: Mapping[str, Any] | None = None,
    saude_api: Mapping[str, Any] | None = None,
    nome_modelo: str = NOME_MODELO,
    tracking_uri: str | None = None,
) -> tuple[Any, list[str]]:
    """Versão ``Production`` e as divergências com o código e com a API."""
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    from mlflow import MlflowClient
    from mlflow.exceptions import MlflowException

    conectar(tracking_uri)
    cliente = MlflowClient()
    try:
        versao = cliente.get_model_version_by_alias(nome_modelo, ALIAS_PRODUCAO)
    except MlflowException as erro:
        raise ErroPromocao(
            f"Nenhuma versão de {nome_modelo} com o alias {ALIAS_PRODUCAO}."
        ) from erro
    problemas: list[str] = []
    if versao.current_stage != STAGE_PRODUCAO:
        problemas.append(f"stage {versao.current_stage} (esperado {STAGE_PRODUCAO})")
    configuracao = configuracao or configuracao_atual()
    chaves = (*CHAVES_AUDITADAS, "hash_prompts")
    problemas += [
        f"código: {chave}" for chave in divergencias(configuracao, versao.tags, chaves)
    ]
    if saude_api is not None:
        em_execucao = saude_api.get("versoes") or {}
        problemas += [
            f"API: {chave}"
            for chave in divergencias(versao.tags, em_execucao, CHAVES_SISTEMA)
        ]
    return versao, problemas


def _run_da_rodada(
    cliente: Any, relatorio: Mapping[str, Any], experimento: str
) -> Any | None:
    """Run ``multiagentes_rag`` da rodada no servidor (o primeiro registrado)."""
    existente = cliente.get_experiment_by_name(experimento)
    if existente is None:
        return None
    runs = cliente.search_runs(
        [existente.experiment_id],
        f"tags.gerado_em = '{relatorio['gerado_em']}' and tags.sistema = '{SISTEMA}'",
        order_by=["attributes.start_time ASC"],
        max_results=1,
    )
    return runs[0] if runs else None


def _versao_com_hash(cliente: Any, nome_modelo: str, digest: str) -> Any | None:
    versoes = cliente.search_model_versions(
        f"name = '{nome_modelo}' and tags.hash_pacote = '{digest}'"
    )
    return min(versoes, key=lambda v: int(v.version)) if versoes else None


def _tags_da_versao(
    cliente: Any, run: Any, configuracao: Mapping[str, Any], digest: str
) -> dict[str, str]:
    tags_run = run.data.tags
    pai_id = tags_run.get("mlflow.parentRunId", "")
    rodada = cliente.get_run(pai_id).info.run_name if pai_id else ""
    return {
        **{chave: str(valor) for chave, valor in configuracao.items()},
        "hash_pacote": digest,
        "issue": "#20",
        "benchmark_run_id": run.info.run_id,
        "benchmark_run_pai_id": pai_id,
        "benchmark_rodada": rodada,
        "benchmark_gerado_em": tags_run.get("gerado_em", ""),
        "versao_dataset": run.data.params.get("versao_dataset", ""),
        "status_dataset": run.data.params.get("status_dataset", ""),
        **{
            f"metrica_{nome}": str(run.data.metrics[nome])
            for nome in METRICAS_LINHAGEM
            if nome in run.data.metrics
        },
        "git_commit_registro": revisao_codigo(),
    }


def _descricao_versao(configuracao: Mapping[str, Any], run: Any) -> str:
    metricas = run.data.metrics
    return (
        f"{configuracao['versao_prompt']} · pipeline {configuracao['versao_pipeline']}"
        f" · índice {configuracao['versao_indice_rag']} "
        f"({str(configuracao['hash_indice'])[:12]}) · {configuracao['modelo_llm']}. "
        f"Benchmark {run.data.tags.get('gerado_em', '?')} "
        f"(run {run.info.run_id}): casos críticos "
        f"{metricas.get('acerto_casos_criticos', 0):.0%}, citações válidas "
        f"{metricas.get('citacao_fonte_valida', 0):.0%}."
    )


def _saude_da_api(url: str) -> dict[str, Any]:
    import requests

    resposta = requests.get(f"{url.rstrip('/')}/health", timeout=10)
    resposta.raise_for_status()
    return resposta.json()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--nome-modelo", default=NOME_MODELO)
    comandos = parser.add_subparsers(dest="comando", required=True)
    p_promover = comandos.add_parser(
        "promover", help="Registra o pacote avaliado e o põe em Production."
    )
    p_promover.add_argument(
        "--resultados",
        type=Path,
        default=RESULTADOS_PADRAO,
        help="resultados.json da rodada do benchmark que valida a versão.",
    )
    p_promover.add_argument("--experimento", default=EXPERIMENTO_PADRAO)
    p_verificar = comandos.add_parser(
        "verificar", help="Confere a versão Production com o código e a API."
    )
    p_verificar.add_argument(
        "--api", help="URL da API em execução (ex.: http://IP:8000)."
    )
    args = parser.parse_args(argv)

    try:
        if args.comando == "promover":
            relatorio = json.loads(args.resultados.read_text(encoding="utf-8"))
            producao = promover(
                relatorio,
                args.resultados.parent,
                nome_modelo=args.nome_modelo,
                experimento=args.experimento,
            )
            estado = "nova versão" if producao.nova else "versão já registrada"
            print(
                f"MLflow: {producao.tracking_uri} | {producao.nome} v{producao.versao} "
                f"({estado}) em {STAGE_PRODUCAO} | run do benchmark {producao.run_id} "
                f"| hash_pacote {producao.hash_pacote[:12]}"
            )
            return 0
        saude = _saude_da_api(args.api) if args.api else None
        versao, problemas = verificar(saude_api=saude, nome_modelo=args.nome_modelo)
    except ErroPromocao as erro:
        print(f"ERRO: {erro}", file=sys.stderr)
        return 1
    print(
        f"{versao.name} v{versao.version} ({versao.current_stage}) | "
        f"benchmark {versao.tags.get('benchmark_rodada', '?')} | "
        f"hash_indice {versao.tags.get('hash_indice', '?')[:12]}"
    )
    if problemas:
        print("Divergências: " + "; ".join(problemas), file=sys.stderr)
        return 1
    print("Produção confere com a versão registrada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
