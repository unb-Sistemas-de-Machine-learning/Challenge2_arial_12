"""Reindexação sob demanda, com registro de candidato e sem alterar o serving."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from src.agents.guardrails import VERSAO_PIPELINE
from src.agents.prompts import VERSAO_PROMPTS
from src.eval.rastreamento import uri_padrao
from src.eval.recuperacao import metricas_planas
from src.rag import config
from src.rag.catalogo import ErroIntegridade, carregar_catalogo, verificar_integridade
from src.rag.manifesto import NOME_ARQUIVO
from src.rag.recuperacao import K_PADRAO, LIMIAR_PADRAO, LIMIAR_POR_MODELO

MODELO_REGISTRADO = "evidencia-saude-indice-rag"
EXPERIMENTO = "evidencia-saude-reindexacao"


def _gerar_indice(catalogo: Path, saida: Path) -> None:
    # O subprocesso fecha os arquivos do Chroma antes de copiar o candidato.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "src.rag.ingestao",
            "--catalogo",
            str(catalogo),
            "--saida",
            str(saida),
        ],
        check=True,
    )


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


def _registrar(
    candidato: Path,
    manifesto: dict[str, Any],
    tracking_uri: str,
    metricas: dict[str, float],
) -> dict[str, str]:
    if tracking_uri.startswith("sqlite:///"):
        Path(tracking_uri.removeprefix("sqlite:///")).parent.mkdir(
            parents=True, exist_ok=True
        )
    client = MlflowClient(tracking_uri=tracking_uri, registry_uri=tracking_uri)
    hash_indice = manifesto["hash_indice"]
    for versao in client.search_model_versions(f"name = '{MODELO_REGISTRADO}'"):
        if (
            versao.tags.get("hash_indice") == hash_indice
            and versao.status == "READY"
            and versao.run_id
        ):
            return {"run_id": versao.run_id, "versao_mlflow": str(versao.version)}
    experimento = client.get_experiment_by_name(EXPERIMENTO)
    experimento_id = (
        experimento.experiment_id
        if experimento
        else client.create_experiment(EXPERIMENTO)
    )
    try:
        client.create_registered_model(MODELO_REGISTRADO)
    except MlflowException as erro:
        if erro.error_code != "RESOURCE_ALREADY_EXISTS":
            raise
    tags = {
        "hash_indice": hash_indice,
        "versao_corpus": manifesto["versao_corpus"],
        "validacao": "pendente",
    }
    run = client.create_run(
        experimento_id, run_name=f"indice-{hash_indice[:12]}", tags=tags
    )
    run_id = run.info.run_id
    try:
        for nome, valor in metricas.items():
            client.log_metric(run_id, nome, valor)
        client.log_artifacts(run_id, str(candidato), "candidato")
        versao = client.create_model_version(
            MODELO_REGISTRADO,
            source=f"runs:/{run_id}/candidato",
            run_id=run_id,
            tags=tags,
            description="Snapshot do índice RAG candidato; requer revisão e benchmark.",
        )
    except Exception:
        client.set_terminated(run_id, "FAILED")
        raise
    client.set_terminated(run_id, "FINISHED")
    return {"run_id": run_id, "versao_mlflow": str(versao.version)}


def reindexar(catalogo: Path, destino: Path, tracking_uri: str) -> dict[str, str]:
    verificar_integridade(carregar_catalogo(catalogo), config.DIR_RAW)
    destino.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destino, prefix="construindo-") as diretorio:
        trabalho = Path(diretorio)
        _gerar_indice(catalogo, trabalho)
        indice = trabalho / "vectorstore"
        arquivo = indice / NOME_ARQUIVO
        manifesto = json.loads(arquivo.read_text(encoding="utf-8"))
        hash_indice = manifesto["hash_indice"]
        if (
            manifesto["parcial"]
            or len(hash_indice) != 64
            or any(char not in "0123456789abcdef" for char in hash_indice)
        ):
            raise ValueError(
                "O candidato precisa ser um índice completo com hash válido."
            )
        candidato = destino / hash_indice
        if not candidato.exists():
            pacote = trabalho / "pacote"
            pacote.mkdir()
            _avaliar_recuperacao(indice, pacote / "recuperacao.json")
            indice.rename(pacote / "vectorstore")
            shutil.copyfile(
                pacote / "vectorstore" / NOME_ARQUIVO, pacote / NOME_ARQUIVO
            )
            shutil.copyfile(catalogo, pacote / "catalogo_fontes.toml")
            (pacote / "configuracao.json").write_text(
                json.dumps(
                    {
                        "versao_pipeline": VERSAO_PIPELINE,
                        "versao_prompt": VERSAO_PROMPTS,
                        "revisao_git": (manifesto.get("git") or {}).get("commit"),
                        "modelo_embedding": manifesto["modelo_embedding"],
                        "parametros_chunking": manifesto["parametros_chunking"],
                        "top_k": K_PADRAO,
                        "limiar_similaridade_padrao": LIMIAR_POR_MODELO.get(
                            manifesto["modelo_embedding"]["nome"], LIMIAR_PADRAO
                        ),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            try:
                pacote.rename(candidato)
            except OSError:
                # Outra execução já gravou atomicamente este mesmo pacote.
                if not (candidato / NOME_ARQUIVO).is_file():
                    raise
        avaliacao = candidato / "recuperacao.json"
        metricas = (
            metricas_planas(json.loads(avaliacao.read_text(encoding="utf-8")))
            if avaliacao.is_file()
            else {}
        )
        registro = _registrar(candidato, manifesto, tracking_uri, metricas)
    return {"hash_indice": hash_indice, "diretorio": str(candidato), **registro}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogo", type=Path, default=config.CAMINHO_CATALOGO)
    args = parser.parse_args()
    try:
        resultado = reindexar(
            args.catalogo.resolve(),
            config.DIR_DADOS / "candidatos",
            os.environ.get("MLFLOW_TRACKING_URI") or uri_padrao(),
        )
    except (
        ErroIntegridade,
        OSError,
        MlflowException,
        ValueError,
        KeyError,
        subprocess.CalledProcessError,
    ) as erro:
        print(f"Falha ao preparar ou registrar o candidato: {erro}", file=sys.stderr)
        return 1
    print(json.dumps(resultado, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
