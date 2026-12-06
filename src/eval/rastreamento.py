"""Registro do benchmark no MLflow Tracking (issue #18, componente C7 do ADR-001).

Cada execução do benchmark vira um *run* pai com um *run* filho por sistema:

* **pai** (``benchmark-<dataset>-<data>``): parâmetros comuns, tabela e gráfico
  comparativos e a tabela por caso;
* **filhos** (``llm_puro`` e ``multiagentes_rag``): parâmetros do sistema
  (modelo, temperatura, versão dos prompts, ``top_k``, limiar, índice...),
  métricas do golden dataset e os resultados de cada caso.

Sem ``MLFLOW_TRACKING_URI``, grava num servidor local em SQLite
(``mlruns/mlflow.db``), aberto com ``uv run mlflow ui --backend-store-uri
sqlite:///mlruns/mlflow.db``. Com a variável apontando para um servidor
MLflow (ex.: o container da issue #21), registra nele. Para levar a rodada
oficial a outro servidor, veja ``--registrar-resultados`` em
``src/eval/benchmark.py`` e ``docs/arquitetura/mlflow-local-e-nuvem.md``.

O golden dataset é sintético (personas fictícias), então as respostas podem
ir para o MLflow sem violar a política de dados pessoais (LGPD).
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.rag.config import RAIZ

EXPERIMENTO_PADRAO = "evidencia-saude-benchmark"
DIR_MLRUNS = RAIZ / "mlruns"


@dataclass(frozen=True)
class RunSistema:
    """O que vai para o *run* filho de um sistema."""

    parametros: Mapping[str, Any]
    metricas: Mapping[str, float | int | None]
    artefatos_json: Mapping[str, Any] = field(default_factory=dict)
    artefatos_texto: Mapping[str, str] = field(default_factory=dict)
    tags: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RegistroMLflow:
    tracking_uri: str
    experimento_id: str
    run_pai_id: str
    runs_sistemas: dict[str, str]


def uri_padrao() -> str:
    return f"sqlite:///{DIR_MLRUNS / 'mlflow.db'}"


def conectar(tracking_uri: str | None = None) -> str:
    """Aponta o MLflow para o servidor dado, o de ``MLFLOW_TRACKING_URI`` ou o local."""
    import mlflow

    uri = tracking_uri or os.environ.get("MLFLOW_TRACKING_URI") or uri_padrao()
    if uri.startswith("sqlite:///"):
        Path(uri.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(uri)
    return uri


def registrar_benchmark(
    *,
    nome_run: str,
    parametros_comuns: Mapping[str, Any],
    sistemas: Mapping[str, RunSistema],
    dir_artefatos: Path | None = None,
    tags: Mapping[str, str] | None = None,
    experimento: str = EXPERIMENTO_PADRAO,
    tracking_uri: str | None = None,
) -> RegistroMLflow:
    """Cria o *run* pai e um filho por sistema; devolve os IDs."""
    import mlflow

    uri = conectar(tracking_uri)
    experimento_id = _experimento(mlflow, experimento, uri)
    commit_registro = revisao_codigo()
    todas_tags = {
        "issue": "#18",
        "git_commit": commit_registro,
        **(tags or {}),
        "git_commit_registro": commit_registro,
    }

    filhos: dict[str, str] = {}
    with mlflow.start_run(
        experiment_id=experimento_id, run_name=nome_run, tags=todas_tags
    ) as pai:
        mlflow.log_params(_parametros(parametros_comuns))
        if dir_artefatos is not None:
            mlflow.log_artifacts(str(dir_artefatos))
        for nome, run in sistemas.items():
            with mlflow.start_run(
                experiment_id=experimento_id,
                run_name=nome,
                nested=True,
                tags={**todas_tags, **run.tags, "sistema": nome},
            ) as filho:
                mlflow.log_params(
                    _parametros(
                        {**parametros_comuns, **run.parametros, "sistema": nome}
                    )
                )
                mlflow.log_metrics(
                    {k: float(v) for k, v in run.metricas.items() if v is not None}
                )
                for caminho, conteudo in run.artefatos_json.items():
                    mlflow.log_dict(conteudo, caminho)
                for caminho, texto in run.artefatos_texto.items():
                    mlflow.log_text(texto, caminho)
                filhos[nome] = filho.info.run_id
    return RegistroMLflow(
        tracking_uri=uri,
        experimento_id=experimento_id,
        run_pai_id=pai.info.run_id,
        runs_sistemas=filhos,
    )


def _experimento(mlflow: Any, nome: str, uri: str) -> str:
    existente = mlflow.get_experiment_by_name(nome)
    if existente is not None:
        return existente.experiment_id
    # No SQLite local, os artefatos ficam ao lado do banco, em mlruns/artifacts.
    local = uri.startswith("sqlite:///")
    artefatos = (
        (Path(uri.removeprefix("sqlite:///")).parent / "artifacts").resolve().as_uri()
        if local
        else None
    )
    return mlflow.create_experiment(nome, artifact_location=artefatos)


def _parametros(parametros: Mapping[str, Any]) -> dict[str, str]:
    """O MLflow guarda parâmetros como texto de até 6000 caracteres."""
    return {k: str(v)[:6000] for k, v in parametros.items() if v is not None}


def revisao_codigo() -> str:
    """Revisão do checkout atual; não identifica uma rodada importada."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        sujo = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "desconhecido"
    return f"{commit}-alterado" if sujo else commit
