"""Pacote de artefatos do sistema Multiagentes + RAG (issue #20).

É o que vai para o MLflow Model Registry a cada promoção:

* ``prompts/<agente>/``: moldes ``sistema.md`` e ``usuario.md`` dos 3 agentes e
  o ``schema_saida.json`` injetado no prompt de sistema;
* ``indice/<versao_corpus>.json``: manifesto do índice vetorial, com o
  ``hash_indice``;
* ``configuracao.json``: modelo do LLM e de embeddings, hiperparâmetros do RAG
  (``top_k``, limiar) e versões de prompts e pipeline.

A configuração sai do código e do manifesto versionados, sem abrir a base
vetorial nem chamar o LLM. As chaves auditadas têm os mesmos nomes dos
parâmetros do *run* ``multiagentes_rag`` do benchmark (#18), o que permite
conferir se a versão promovida é a que foi avaliada.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, get_args

from src.agents.guardrails import VERSAO_PIPELINE
from src.agents.llm import TEMPERATURA, ConfigLLM
from src.agents.prompts import (
    VERSAO_PADRAO,
    VERSAO_PROMPTS,
    carregar_prompt,
    schema_saida_json,
)
from src.agents.schemas import AgenteId
from src.rag.catalogo import carregar_catalogo
from src.rag.config import DIR_MANIFESTS
from src.rag.recuperacao import K_PADRAO, limiar_padrao

AGENTES: tuple[str, ...] = get_args(AgenteId)
PARTES_PROMPT = ("sistema", "usuario")

# Parâmetros do run multiagentes_rag (#18) que identificam a versão avaliada.
CHAVES_SISTEMA = (
    "versao_prompt",
    "versao_pipeline",
    "top_k",
    "limiar_similaridade",
    "modelo_embedding",
    "versao_indice_rag",
    "hash_indice",
)
# Parâmetros comuns da rodada: o mesmo LLM serve aos dois sistemas.
CHAVES_LLM = ("modelo_llm", "temperatura", "provedor_llm", "modo_json")
CHAVES_AUDITADAS = CHAVES_SISTEMA + CHAVES_LLM


def carregar_manifesto(
    versao_indice: str | None = None, dir_manifests: Path = DIR_MANIFESTS
) -> dict[str, Any]:
    """Manifesto do índice; sem versão, o do corpus do catálogo atual."""
    versao = versao_indice or carregar_catalogo().versao_corpus
    caminho = dir_manifests / f"{versao}.json"
    if not caminho.is_file():
        raise FileNotFoundError(f"Manifesto do índice não encontrado: {caminho}")
    return json.loads(caminho.read_text(encoding="utf-8"))


def hash_prompts(versao: str = VERSAO_PADRAO) -> str:
    """sha256 dos moldes e dos schemas de saída dos 3 agentes.

    Muda com qualquer alteração de texto, mesmo sem subir ``VERSAO_PROMPTS``.
    """
    digest = hashlib.sha256()
    for agente in sorted(AGENTES):
        for parte in PARTES_PROMPT:
            digest.update(f"{agente}/{parte}.md\0".encode())
            digest.update(carregar_prompt(agente, parte, versao).template.encode())
        digest.update(f"{agente}/schema_saida.json\0".encode())
        digest.update(schema_saida_json(agente).encode())
    return digest.hexdigest()


def configuracao_atual(manifesto: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Configuração que a API usa com o código, o manifesto e o ambiente atuais."""
    manifesto = manifesto or carregar_manifesto()
    llm = ConfigLLM.do_ambiente(exigir_chave=False)
    modelo_embedding = manifesto["modelo_embedding"]["nome"]
    return {
        "versao_prompt": VERSAO_PROMPTS,
        "versao_pipeline": VERSAO_PIPELINE,
        "top_k": K_PADRAO,
        "limiar_similaridade": limiar_padrao(modelo_embedding),
        "modelo_embedding": modelo_embedding,
        "versao_indice_rag": manifesto["versao_corpus"],
        "hash_indice": manifesto["hash_indice"],
        "modelo_llm": llm.modelo,
        "temperatura": TEMPERATURA,
        "provedor_llm": llm.base_url,
        "modo_json": llm.modo_json,
        "hash_prompts": hash_prompts(),
    }


def divergencias(
    configuracao: Mapping[str, Any],
    parametros: Mapping[str, Any],
    chaves: Iterable[str] = CHAVES_AUDITADAS,
) -> list[str]:
    """Chaves com valor diferente; compara como texto, como o MLflow guarda."""
    return [
        chave
        for chave in chaves
        if _texto(configuracao.get(chave)) != _texto(parametros.get(chave))
    ]


def _texto(valor: Any) -> str | None:
    return None if valor is None else str(valor)


def montar_pacote(
    destino: Path,
    configuracao: Mapping[str, Any],
    manifesto: Mapping[str, Any],
    versao_prompts: str = VERSAO_PADRAO,
) -> Path:
    """Grava o pacote em ``destino`` (que não pode existir) e o devolve."""
    destino.mkdir(parents=True)
    for agente in AGENTES:
        pasta = destino / "prompts" / agente
        pasta.mkdir(parents=True)
        for parte in PARTES_PROMPT:
            molde = carregar_prompt(agente, parte, versao_prompts).template
            (pasta / f"{parte}.md").write_text(molde, encoding="utf-8")
        (pasta / "schema_saida.json").write_text(
            schema_saida_json(agente) + "\n", encoding="utf-8"
        )
    indice = destino / "indice"
    indice.mkdir()
    _gravar_json(indice / f"{manifesto['versao_corpus']}.json", manifesto)
    _gravar_json(destino / "configuracao.json", configuracao)
    return destino


def hash_pacote(pasta: Path) -> str:
    """sha256 do conteúdo do pacote (caminhos relativos e bytes)."""
    digest = hashlib.sha256()
    for arquivo in sorted(p for p in pasta.rglob("*") if p.is_file()):
        digest.update(f"{arquivo.relative_to(pasta).as_posix()}\0".encode())
        digest.update(arquivo.read_bytes())
    return digest.hexdigest()


def _gravar_json(caminho: Path, conteudo: Mapping[str, Any]) -> None:
    caminho.write_text(
        json.dumps(conteudo, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
