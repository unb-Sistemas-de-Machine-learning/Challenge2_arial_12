"""Fixtures compartilhadas: trechos oficiais reais, RAG e LLM falsos (issue #18).

Os trechos vêm dos PDFs versionados em ``data/raw/``, processados pelo mesmo
pipeline da ingestão. Assim os testes rodam no CI sem base vetorial nem LLM.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

import pytest

from src.agents.fontes_imunizacao import FONTES as FONTES_VACINAS
from src.agents.fontes_medicamentos_condutas import FONTES as FONTES_CLINICAS
from src.agents.llm import ErroLLM
from src.eval.golden_dataset import CasoGolden, GoldenDataset, carregar_golden_dataset
from src.eval.metricas import ChunkOficial, CorpusOficial
from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.chunking import montar_chunks
from src.rag.ingestao import processar_fonte
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado


@pytest.fixture(scope="session")
def golden() -> GoldenDataset:
    return carregar_golden_dataset()


@pytest.fixture(scope="session")
def casos(golden: GoldenDataset) -> dict[str, CasoGolden]:
    return {caso.id: caso for caso in golden.casos}


@pytest.fixture(scope="session")
def trechos_agentes() -> list[TrechoRecuperado]:
    """Todos os trechos que os especialistas das issues #15 e #16 citam."""
    fontes = [f for grupo in FONTES_VACINAS.values() for f in grupo]
    fontes += [f for grupo in FONTES_CLINICAS.values() for f in grupo]
    ids = {f.chunk_id for f in fontes}
    catalogo = carregar_catalogo(config.CAMINHO_CATALOGO)
    trechos = []
    for doc in sorted({f.doc_id for f in fontes}):
        fonte = catalogo.fonte(doc)
        blocos, registro = processar_fonte(fonte, config.DIR_RAW)
        for chunk in montar_chunks(fonte, blocos, catalogo.versao_corpus, registro):
            if chunk.chunk_id in ids:
                meta = chunk.metadados
                trechos.append(
                    TrechoRecuperado(
                        texto_literal=chunk.texto,
                        fonte_oficial=meta.titulo_documento,
                        orgao_emissor=meta.orgao_emissor,
                        categoria=meta.categoria,
                        score=0.95,
                        chunk_id=chunk.chunk_id,
                        doc_id=doc,
                        secao=meta.secao,
                        publico_alvo=meta.publico_alvo,
                        entidade_principal=meta.entidade_principal,
                    )
                )
    assert {t.chunk_id for t in trechos} == ids
    return trechos


@pytest.fixture(scope="session")
def corpus(trechos_agentes: list[TrechoRecuperado]) -> CorpusOficial:
    return CorpusOficial(
        {
            t.chunk_id: ChunkOficial(
                chunk_id=t.chunk_id,
                doc_id=t.doc_id,
                secao=t.secao,
                orgao_emissor=t.orgao_emissor,
                texto=t.texto_literal,
            )
            for t in trechos_agentes
        }
    )


class RecuperadorOficial:
    """Devolve os trechos oficiais que batem com os filtros da busca."""

    def __init__(self, trechos: list[TrechoRecuperado]) -> None:
        self.trechos = trechos
        self.chamadas = 0

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca:
        self.chamadas += 1
        encontrados = [
            t
            for t in self.trechos
            if t.doc_id in filtros.doc_ids
            and t.secao in filtros.secoes
            and t.entidade_principal in filtros.entidades
            and not set(t.publico_alvo).isdisjoint(filtros.publico_alvo)
        ]
        return ResultadoBusca(
            query=query,
            resultados=encontrados,
            evidencia_insuficiente=not encontrados,
            threshold=0.85,
            k=k or 5,
            versao_indice="corpus-teste",
        )


@pytest.fixture
def recuperador(trechos_agentes: list[TrechoRecuperado]) -> RecuperadorOficial:
    return RecuperadorOficial(trechos_agentes)


def _roteamento_do_gabarito(caso: CasoGolden) -> dict[str, Any]:
    """Saída do roteador que um LLM correto daria para o caso."""
    gabarito = caso.gabarito
    abster = gabarito.deve_abster
    return {
        "request_id": None,
        "rota_definida": "fora_de_escopo" if abster else gabarito.rotas_aceitas[0],
        "agentes_alvo": list(gabarito.agentes_esperados),
        "entidades_normalizadas": {
            "medicamentos_dcb": [],
            "vacinas": [],
            "doencas_suspeitas": [],
            "sintomas": [],
        },
        "filtros_rag_recomendados": {
            "categorias": [],
            "secoes_prioritarias": [],
            "publico_alvo": [],
        },
        "dentro_do_escopo_mvp": not abster,
        "entrada_suficiente": True,
        "motivo_insuficiencia": None,
    }


class LLMFalso:
    """Responde conforme o schema pedido e o relato presente na mensagem.

    ``respostas`` mapeia ``nome_schema`` -> {relato: resposta}. Uma resposta
    que é uma exceção é levantada; listas são consumidas em ordem.
    """

    modelo = "llm-falso"

    def __init__(self, respostas: Mapping[str, Mapping[str, Any]]) -> None:
        self.respostas = {
            schema: {relato: _fila(r) for relato, r in por_relato.items()}
            for schema, por_relato in respostas.items()
        }
        self.chamadas: list[tuple[str, list[dict[str, str]]]] = []
        self.segundos_em_espera = 0.0

    def gerar_json(
        self, mensagens: list[dict[str, str]], schema: dict, nome_schema: str
    ) -> str:
        self.chamadas.append((nome_schema, mensagens))
        usuario = next(m["content"] for m in mensagens if m["role"] == "user")
        for relato, fila in self.respostas.get(nome_schema, {}).items():
            if json.dumps(relato, ensure_ascii=False)[1:-1] in usuario:
                resposta = fila.pop(0) if len(fila) > 1 else fila[0]
                if isinstance(resposta, Exception):
                    raise resposta
                return (
                    resposta
                    if isinstance(resposta, str)
                    else json.dumps(resposta, ensure_ascii=False)
                )
        raise ErroLLM(f"LLMFalso sem resposta para {nome_schema}.")


def _fila(resposta: Any) -> list[Any]:
    return list(resposta) if isinstance(resposta, list) else [resposta]


@pytest.fixture
def llm_falso() -> Callable[[Mapping[str, Mapping[str, Any]]], LLMFalso]:
    return LLMFalso


@pytest.fixture
def roteamento_do_gabarito() -> Callable[[CasoGolden], dict[str, Any]]:
    """Saída do roteador que um LLM correto daria para o caso."""
    return _roteamento_do_gabarito


@pytest.fixture
def recuperador_oficial(trechos_agentes: list[TrechoRecuperado]) -> RecuperadorOficial:
    """Mesmo corpus oficial da avaliação, com estado novo por teste da API."""
    return RecuperadorOficial(trechos_agentes)
