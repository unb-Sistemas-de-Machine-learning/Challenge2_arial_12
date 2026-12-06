"""Motor de recuperação semântica sobre a base vetorial local (issue #14).

Consulta a coleção ``evidencia_corpus`` gravada pela issue #11 em
``data/vectorstore/``, aplica filtros opcionais de metadados (atalhos
``vacina``, ``medicamento`` e ``protocolo_doenca`` ou filtros granulares de
``FiltrosRag``), converte a distância cosseno em ``score`` de similaridade no
intervalo ``[0, 1]`` e sinaliza ``evidencia_insuficiente = True`` quando nenhum
trecho atinge o limiar mínimo de relevância (*threshold*).

Uso pela linha de comando::

    uv run python -m src.rag.recuperacao "Posso tomar ibuprofeno com dengue?" \\
        --tipo medicamento --tipo protocolo_doenca
    uv run python -m src.rag.recuperacao "Gestante pode tomar febre amarela?" \\
        --tipo vacina --publico gestante --json
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.agents.schemas import (
    Categoria,
    EvidenciaRecuperada,
    FiltrosRag,
    OrgaoEmissor,
    PublicoAlvo,
    SaidaEstruturadorRoteador,
    Secao,
    TextoNaoVazio,
)
from src.rag.config import DIR_VECTORSTORE, DISTANCIA, NOME_COLECAO
from src.rag.indexacao import MODELO_PADRAO, Embedder, EmbedderFastEmbed
from src.rag.metadados import de_chroma

K_PADRAO = 5
# Calibrado empiricamente no corpus-v1.0.0 com o golden dataset (golden-v2.0.0):
# no intfloat/multilingual-e5-large, os 16 casos em escopo ficam em [0,8536; 0,9037],
# enquanto consultas fora do corpus (clonazepam, injeção de prompt, temas gerais)
# ficam abaixo de 0,85. Pode ser ajustado por parâmetro ou EVIDENCIA_RAG_THRESHOLD.
LIMIAR_PADRAO = 0.85
LIMIAR_POR_MODELO: dict[str, float] = {
    "intfloat/multilingual-e5-large": 0.85,
    "sentence-transformers/paraphrase-multilingual-mpnet-base-v2": 0.55,
}

TipoFiltro = Literal["vacina", "medicamento", "protocolo_doenca"]

CATEGORIAS_POR_TIPO: dict[TipoFiltro, tuple[Categoria, ...]] = {
    "vacina": ("calendario_vacinal", "nota_tecnica", "bula_vacina"),
    "medicamento": ("bula_medicamento",),
    "protocolo_doenca": ("protocolo_clinico",),
}

logger = logging.getLogger(__name__)


class ErroRecuperacao(Exception):
    """Erro base do motor de recuperação semântica."""


class ErroIndiceIndisponivel(ErroRecuperacao):
    """Base vetorial ausente, coleção inexistente ou falha ao abrir ChromaDB."""


class ErroModeloIncompativel(ErroRecuperacao):
    """Embedder informado difere do modelo registrado na coleção."""


class _Modelo(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _sem_duplicatas(itens: Sequence[Any]) -> list[Any]:
    return list(dict.fromkeys(itens))


def _como_lista(valor: Any) -> list[Any]:
    if valor is None:
        return []
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, Sequence):
        return list(valor)
    return [valor]


class FiltrosBusca(_Modelo):
    """Filtros opcionais de metadados para restringir a busca semântica."""

    tipos: list[TipoFiltro] = Field(
        default_factory=list,
        description="Atalhos de domínio: vacina, medicamento ou protocolo_doenca.",
    )
    categorias: list[Categoria] = Field(default_factory=list)
    secoes: list[Secao] = Field(default_factory=list)
    publico_alvo: list[PublicoAlvo] = Field(default_factory=list)
    orgao_emissor: list[OrgaoEmissor] = Field(default_factory=list)
    entidades: list[TextoNaoVazio] = Field(default_factory=list)
    doc_ids: list[TextoNaoVazio] = Field(default_factory=list)

    @field_validator(
        "tipos",
        "categorias",
        "secoes",
        "publico_alvo",
        "orgao_emissor",
        "entidades",
        "doc_ids",
    )
    @classmethod
    def _deduplicar(cls, valor: list[Any]) -> list[Any]:
        return _sem_duplicatas(valor)

    @classmethod
    def de_filtros_rag(
        cls,
        filtros: FiltrosRag,
        *,
        incluir_secoes: bool = True,
        incluir_publico: bool = True,
    ) -> FiltrosBusca:
        """Constrói ``FiltrosBusca`` a partir dos filtros produzidos pela issue #13."""
        return cls(
            categorias=list(filtros.categorias),
            secoes=list(filtros.secoes_prioritarias) if incluir_secoes else [],
            publico_alvo=list(filtros.publico_alvo) if incluir_publico else [],
        )

    @classmethod
    def de_roteamento(
        cls,
        roteamento: SaidaEstruturadorRoteador,
        *,
        incluir_secoes: bool = True,
        incluir_publico: bool = True,
    ) -> FiltrosBusca:
        """Constrói ``FiltrosBusca`` a partir de ``SaidaEstruturadorRoteador``."""
        return cls.de_filtros_rag(
            roteamento.filtros_rag_recomendados,
            incluir_secoes=incluir_secoes,
            incluir_publico=incluir_publico,
        )

    def categorias_efetivas(self) -> list[Categoria] | None:
        """Resolve ``tipos`` e ``categorias`` na lista final de categorias.

        Retorna ``None`` quando não há filtro de categoria e ``[]`` quando
        ``tipos`` e ``categorias`` não têm interseção (busca impossível).
        """
        dos_tipos: list[Categoria] = []
        for tipo in self.tipos:
            dos_tipos.extend(CATEGORIAS_POR_TIPO[tipo])
        dos_tipos = _sem_duplicatas(dos_tipos)

        if dos_tipos and self.categorias:
            permitidas = set(dos_tipos)
            return [c for c in self.categorias if c in permitidas]
        if dos_tipos:
            return dos_tipos
        if self.categorias:
            return list(self.categorias)
        return None

    def para_where_chroma(self) -> tuple[dict[str, Any] | None, bool]:
        """Converte os filtros na cláusula ``where`` do ChromaDB.

        Devolve ``(where, possivel)``. Quando ``possivel`` é ``False``, a
        combinação de filtros é vazia e a busca pode encerrar sem consultar o
        índice.
        """
        categorias = self.categorias_efetivas()
        if categorias is not None and not categorias:
            return None, False

        clausulas: list[dict[str, Any]] = []
        if categorias:
            clausulas.append(_clausula_in("categoria", categorias))
        if self.secoes:
            clausulas.append(_clausula_in("secao", self.secoes))
        if self.orgao_emissor:
            clausulas.append(_clausula_in("orgao_emissor", self.orgao_emissor))
        if self.entidades:
            clausulas.append(_clausula_in("entidade_principal", self.entidades))
        if self.doc_ids:
            clausulas.append(_clausula_in("doc_id", self.doc_ids))
        if self.publico_alvo:
            clausulas.append(_clausula_contem("publico_alvo", self.publico_alvo))

        if not clausulas:
            return None, True
        if len(clausulas) == 1:
            return clausulas[0], True
        return {"$and": clausulas}, True

    def resumo(self) -> dict[str, Any]:
        """Versão compacta (sem listas vazias) para log e resposta."""
        dados = self.model_dump()
        categorias = self.categorias_efetivas()
        resumo = {chave: valor for chave, valor in dados.items() if valor}
        if categorias is not None:
            resumo["categorias_efetivas"] = categorias
        return resumo


FiltrosEntrada = (
    FiltrosBusca | FiltrosRag | TipoFiltro | Sequence[TipoFiltro] | Mapping[str, Any]
)

_ATALHOS_DICIONARIO: dict[str, str] = {
    "tipo": "tipos",
    "categoria": "categorias",
    "secao": "secoes",
    "secoes_prioritarias": "secoes",
    "entidade": "entidades",
    "entidade_principal": "entidades",
    "doc_id": "doc_ids",
}
_CAMPOS_LISTA = frozenset(
    {
        "tipos",
        "categorias",
        "secoes",
        "publico_alvo",
        "orgao_emissor",
        "entidades",
        "doc_ids",
    }
)


def normalizar_filtros(filtros: FiltrosEntrada | None) -> FiltrosBusca:
    """Aceita atalhos de domínio, ``FiltrosRag``, dicionários ou ``FiltrosBusca``."""
    if filtros is None:
        return FiltrosBusca()
    if isinstance(filtros, FiltrosBusca):
        return filtros
    if isinstance(filtros, FiltrosRag):
        return FiltrosBusca.de_filtros_rag(filtros)
    if isinstance(filtros, str):
        return FiltrosBusca.model_validate({"tipos": [filtros]})
    if isinstance(filtros, Mapping):
        normalizado: dict[str, Any] = {}
        for chave, valor in filtros.items():
            destino = _ATALHOS_DICIONARIO.get(chave, chave)
            if destino in normalizado:
                raise ValueError(
                    f"Filtro duplicado para '{destino}' (chave '{chave}')."
                )
            normalizado[destino] = (
                _como_lista(valor) if destino in _CAMPOS_LISTA else valor
            )
        return FiltrosBusca.model_validate(normalizado)
    if isinstance(filtros, Sequence):
        return FiltrosBusca.model_validate({"tipos": list(filtros)})
    raise TypeError(f"Tipo de filtro não suportado: {type(filtros).__name__}.")


class TrechoRecuperado(_Modelo):
    """Trecho oficial recuperado da base vetorial com score de similaridade."""

    texto_literal: TextoNaoVazio
    fonte_oficial: TextoNaoVazio
    orgao_emissor: OrgaoEmissor
    categoria: Categoria
    score: float = Field(ge=0.0, le=1.0)
    # Rastreabilidade do chunk para os agentes especialistas (#15 e #16).
    chunk_id: TextoNaoVazio
    doc_id: TextoNaoVazio
    secao: Secao
    publico_alvo: list[PublicoAlvo] = Field(min_length=1)
    entidade_principal: TextoNaoVazio
    data_publicacao: str | None = None
    pagina_origem: int | None = Field(default=None, ge=1)
    url_referencia: str | None = None
    titulo_secao: str | None = None

    def para_evidencia(self, evidencia_id: str) -> EvidenciaRecuperada:
        """Converte o trecho no formato ``EvidenciaRecuperada`` dos agentes."""
        return EvidenciaRecuperada(
            evidencia_id=evidencia_id,
            chunk_id=self.chunk_id,
            orgao_emissor=self.orgao_emissor,
            titulo_documento=self.fonte_oficial,
            categoria=self.categoria,
            secao=self.secao,
            publico_alvo=list(self.publico_alvo),
            trecho_literal=self.texto_literal,
            score_similaridade=self.score,
        )


class ResultadoBusca(_Modelo):
    """Resultado estruturado da busca semântica, com sinalização de abstinência."""

    query: TextoNaoVazio
    resultados: list[TrechoRecuperado] = Field(default_factory=list)
    evidencia_insuficiente: bool
    threshold: float = Field(ge=0.0, le=1.0)
    k: int = Field(ge=1)
    melhor_score: float | None = Field(default=None, ge=0.0, le=1.0)
    total_candidatos: int = Field(default=0, ge=0)
    filtros_aplicados: dict[str, Any] = Field(default_factory=dict)
    versao_indice: str | None = None
    hash_indice: str | None = None
    latencia_ms: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _coerencia_evidencia(self) -> ResultadoBusca:
        esperado = len(self.resultados) == 0
        if self.evidencia_insuficiente != esperado:
            raise ValueError(
                "evidencia_insuficiente deve ser true se, e somente se, "
                "resultados estiver vazio."
            )
        return self

    def para_evidencias(self) -> list[EvidenciaRecuperada]:
        """Converte todos os resultados em ``EvidenciaRecuperada`` (EV-01...)."""
        return [
            trecho.para_evidencia(f"EV-{indice:02d}")
            for indice, trecho in enumerate(self.resultados, start=1)
        ]


def _clausula_in(campo: str, valores: Sequence[str]) -> dict[str, Any]:
    if len(valores) == 1:
        return {campo: valores[0]}
    return {campo: {"$in": list(valores)}}


def _clausula_contem(campo: str, valores: Sequence[str]) -> dict[str, Any]:
    if len(valores) == 1:
        return {campo: {"$contains": valores[0]}}
    return {"$or": [{campo: {"$contains": valor}} for valor in valores]}


def _distancia_para_score(distancia: float, espaco: str = DISTANCIA) -> float:
    """Converte a distância devolvida pelo ChromaDB em similaridade ``[0, 1]``."""
    valor = float(distancia)
    if espaco in ("cosine", "ip"):
        similaridade = 1.0 - valor
    elif espaco == "l2":
        similaridade = 1.0 / (1.0 + max(0.0, valor))
    else:
        raise ErroRecuperacao(f"Espaço de distância não suportado: {espaco}.")
    return round(max(0.0, min(1.0, similaridade)), 6)


def _limiar_do_ambiente() -> float | None:
    bruto = os.environ.get("EVIDENCIA_RAG_THRESHOLD", "").strip()
    if not bruto:
        return None
    try:
        valor = float(bruto)
    except ValueError as erro:
        raise ValueError(
            f"EVIDENCIA_RAG_THRESHOLD inválido: {bruto!r} (esperado número entre 0 e 1)."
        ) from erro
    if not 0.0 <= valor <= 1.0:
        raise ValueError("EVIDENCIA_RAG_THRESHOLD deve estar entre 0 e 1.")
    return valor


def limiar_padrao(modelo_embedding: str) -> float:
    """Limiar em uso sem parâmetro explícito: ambiente, senão o do modelo."""
    do_ambiente = _limiar_do_ambiente()
    if do_ambiente is not None:
        return do_ambiente
    return LIMIAR_POR_MODELO.get(modelo_embedding, LIMIAR_PADRAO)


def _abrir_colecao(dir_vectorstore: Path, nome_colecao: str) -> Any:
    if not dir_vectorstore.is_dir():
        raise ErroIndiceIndisponivel(
            f"Base vetorial não encontrada em {dir_vectorstore}. "
            "Execute `uv run python -m src.rag.ingestao` para gerar o índice."
        )
    import chromadb
    from chromadb.config import Settings

    try:
        cliente = chromadb.PersistentClient(
            path=str(dir_vectorstore), settings=Settings(anonymized_telemetry=False)
        )
        return cliente.get_collection(nome_colecao)
    except Exception as erro:
        raise ErroIndiceIndisponivel(
            f"Coleção '{nome_colecao}' indisponível em {dir_vectorstore}: {erro}"
        ) from erro


class Recuperador:
    """Cliente de consulta semântica à base vetorial local (ChromaDB)."""

    def __init__(
        self,
        dir_vectorstore: Path = DIR_VECTORSTORE,
        *,
        nome_colecao: str = NOME_COLECAO,
        embedder: Embedder | None = None,
        threshold_padrao: float | None = None,
        k_padrao: int = K_PADRAO,
        verificar_modelo: bool = True,
    ) -> None:
        if k_padrao < 1:
            raise ValueError("k_padrao deve ser maior ou igual a 1.")
        if threshold_padrao is not None and not 0.0 <= threshold_padrao <= 1.0:
            raise ValueError("threshold_padrao deve estar entre 0 e 1.")

        self._dir_vectorstore = Path(dir_vectorstore)
        self._nome_colecao = nome_colecao
        self._colecao = _abrir_colecao(self._dir_vectorstore, nome_colecao)
        self._meta_colecao: dict[str, Any] = dict(self._colecao.metadata or {})
        self._espaco = str(self._meta_colecao.get("hnsw:space", DISTANCIA))
        self._modelo_embedding = str(
            self._meta_colecao.get("modelo_embedding", MODELO_PADRAO)
        )

        if embedder is not None and verificar_modelo:
            registrado = self._meta_colecao.get("modelo_embedding")
            if registrado and embedder.nome != registrado:
                raise ErroModeloIncompativel(
                    f"Embedder '{embedder.nome}' difere do modelo usado na indexação "
                    f"('{registrado}')."
                )

        self._embedder = embedder
        self._k_padrao = k_padrao
        self._threshold_padrao = threshold_padrao

    @property
    def modelo_embedding(self) -> str:
        return self._modelo_embedding

    @property
    def versao_indice(self) -> str | None:
        valor = self._meta_colecao.get("versao_corpus")
        return str(valor) if valor is not None else None

    @property
    def hash_indice(self) -> str | None:
        valor = self._meta_colecao.get("hash_indice")
        return str(valor) if valor is not None else None

    @property
    def total_chunks(self) -> int:
        return int(self._colecao.count())

    @property
    def threshold_padrao(self) -> float:
        if self._threshold_padrao is not None:
            return self._threshold_padrao
        return limiar_padrao(self._modelo_embedding)

    def _obter_embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = EmbedderFastEmbed(self._modelo_embedding)
        return self._embedder

    def buscar(
        self,
        query: str,
        *,
        filtros: FiltrosEntrada | None = None,
        k: int | None = None,
        threshold: float | None = None,
    ) -> ResultadoBusca:
        """Recupera até ``k`` trechos relevantes com score ``>= threshold``."""
        inicio = time.perf_counter()
        consulta_limpa = query.strip() if isinstance(query, str) else ""
        if not consulta_limpa:
            raise ValueError("query não pode ser vazia.")

        limite_k = self._k_padrao if k is None else k
        if not isinstance(limite_k, int) or isinstance(limite_k, bool) or limite_k < 1:
            raise ValueError("k deve ser um inteiro maior ou igual a 1.")

        limiar = self.threshold_padrao if threshold is None else float(threshold)
        if not 0.0 <= limiar <= 1.0:
            raise ValueError("threshold deve estar entre 0 e 1.")

        filtros_norm = normalizar_filtros(filtros)
        where, possivel = filtros_norm.para_where_chroma()
        total_na_colecao = self.total_chunks

        if not possivel or total_na_colecao == 0:
            resultado = ResultadoBusca(
                query=consulta_limpa,
                resultados=[],
                evidencia_insuficiente=True,
                threshold=limiar,
                k=limite_k,
                melhor_score=None,
                total_candidatos=0,
                filtros_aplicados=filtros_norm.resumo(),
                versao_indice=self.versao_indice,
                hash_indice=self.hash_indice,
                latencia_ms=_ms_desde(inicio),
            )
            _registrar_busca(resultado)
            return resultado

        vetor = self._obter_embedder().consulta(consulta_limpa)
        argumentos: dict[str, Any] = {
            "query_embeddings": [vetor],
            "n_results": min(limite_k, total_na_colecao),
            "include": ["documents", "metadatas", "distances"],
        }
        if where is not None:
            argumentos["where"] = where

        bruto = self._colecao.query(**argumentos)
        ids = (bruto.get("ids") or [[]])[0]
        documentos = (bruto.get("documents") or [[]])[0]
        metadados_lista = (bruto.get("metadatas") or [[]])[0]
        distancias = (bruto.get("distances") or [[]])[0]

        candidatos: list[TrechoRecuperado] = []
        melhor_score: float | None = None
        for chunk_id, texto, meta_bruto, distancia in zip(
            ids, documentos, metadados_lista, distancias, strict=True
        ):
            score = _distancia_para_score(distancia, self._espaco)
            if melhor_score is None or score > melhor_score:
                melhor_score = score
            if score < limiar:
                continue
            meta = de_chroma(meta_bruto)
            candidatos.append(
                TrechoRecuperado(
                    texto_literal=texto,
                    fonte_oficial=meta.titulo_documento,
                    orgao_emissor=meta.orgao_emissor,
                    categoria=meta.categoria,
                    score=score,
                    chunk_id=chunk_id,
                    doc_id=meta.doc_id,
                    secao=meta.secao,
                    publico_alvo=list(meta.publico_alvo),
                    entidade_principal=meta.entidade_principal,
                    data_publicacao=meta.data_publicacao,
                    pagina_origem=meta.pagina_origem,
                    url_referencia=meta.url_referencia,
                    titulo_secao=meta.titulo_secao,
                )
            )

        candidatos.sort(key=lambda item: (-item.score, item.chunk_id))
        resultado = ResultadoBusca(
            query=consulta_limpa,
            resultados=candidatos[:limite_k],
            evidencia_insuficiente=len(candidatos) == 0,
            threshold=limiar,
            k=limite_k,
            melhor_score=melhor_score,
            total_candidatos=len(ids),
            filtros_aplicados=filtros_norm.resumo(),
            versao_indice=self.versao_indice,
            hash_indice=self.hash_indice,
            latencia_ms=_ms_desde(inicio),
        )
        _registrar_busca(resultado)
        return resultado


def buscar(
    query: str,
    *,
    filtros: FiltrosEntrada | None = None,
    k: int = K_PADRAO,
    threshold: float | None = None,
    dir_vectorstore: Path = DIR_VECTORSTORE,
    nome_colecao: str = NOME_COLECAO,
    embedder: Embedder | None = None,
    verificar_modelo: bool = True,
) -> ResultadoBusca:
    """Função de conveniência para consulta única à base vetorial.

    Para várias consultas seguidas (API REST, agentes ou benchmark), reutilize
    uma instância de :class:`Recuperador` para evitar recarregar o modelo de
    embeddings a cada chamada.
    """
    recuperador = Recuperador(
        dir_vectorstore=dir_vectorstore,
        nome_colecao=nome_colecao,
        embedder=embedder,
        threshold_padrao=threshold,
        k_padrao=k,
        verificar_modelo=verificar_modelo,
    )
    return recuperador.buscar(query, filtros=filtros, k=k, threshold=threshold)


def _ms_desde(inicio: float) -> int:
    return round((time.perf_counter() - inicio) * 1000)


def _registrar_busca(resultado: ResultadoBusca) -> None:
    """Registra telemetria estruturada sem o texto da consulta (LGPD)."""
    registro = {
        "evento": "recuperacao_concluida",
        "k": resultado.k,
        "threshold": resultado.threshold,
        "total_candidatos": resultado.total_candidatos,
        "total_retornados": len(resultado.resultados),
        "evidencia_insuficiente": resultado.evidencia_insuficiente,
        "melhor_score": resultado.melhor_score,
        "filtros_aplicados": resultado.filtros_aplicados,
        "versao_indice": resultado.versao_indice,
        "hash_indice": resultado.hash_indice,
        "latencia_ms": resultado.latencia_ms,
    }
    logger.info(
        json.dumps(registro, ensure_ascii=False),
        extra={"registro_execucao": registro},
    )


def _formatar_saida(resultado: ResultadoBusca) -> str:
    linhas = [
        f"Consulta: {resultado.query}",
        (
            f"Índice: {resultado.versao_indice or 'desconhecido'} | "
            f"k={resultado.k} | threshold={resultado.threshold:.2f} | "
            f"melhor_score={resultado.melhor_score} | "
            f"evidencia_insuficiente={resultado.evidencia_insuficiente} | "
            f"{resultado.latencia_ms} ms"
        ),
    ]
    if resultado.filtros_aplicados:
        linhas.append(
            "Filtros: " + json.dumps(resultado.filtros_aplicados, ensure_ascii=False)
        )
    if resultado.evidencia_insuficiente:
        linhas.append(
            "\nNenhuma evidência oficial atingiu o limiar mínimo configurado."
        )
        return "\n".join(linhas)

    for indice, item in enumerate(resultado.resultados, start=1):
        linhas.append(
            f"\n[{indice}] score={item.score:.4f} | {item.orgao_emissor} | "
            f"{item.categoria} | {item.secao} | {item.fonte_oficial}"
        )
        linhas.append(f"    chunk_id={item.chunk_id} | publico={item.publico_alvo}")
        trecho = item.texto_literal.replace("\n", " ")
        linhas.append(f"    {trecho}")
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rag.recuperacao",
        description="Consulta semântica na base vetorial local do EvidencIA Saúde.",
    )
    parser.add_argument("query", help="Pergunta ou termos clínicos para busca.")
    parser.add_argument(
        "--tipo",
        action="append",
        choices=("vacina", "medicamento", "protocolo_doenca"),
        default=[],
        help="Filtro de domínio (pode repetir): vacina, medicamento ou protocolo_doenca.",
    )
    parser.add_argument(
        "--categoria",
        action="append",
        default=[],
        help="Filtro por categoria do contrato (pode repetir).",
    )
    parser.add_argument(
        "--secao",
        action="append",
        default=[],
        help="Filtro por seção clínica (pode repetir).",
    )
    parser.add_argument(
        "--publico",
        action="append",
        default=[],
        help="Filtro por público-alvo (pode repetir).",
    )
    parser.add_argument(
        "--orgao",
        action="append",
        choices=("ANVISA", "MINISTERIO_DA_SAUDE"),
        default=[],
        help="Filtro por órgão emissor (pode repetir).",
    )
    parser.add_argument(
        "--entidade",
        action="append",
        default=[],
        help="Filtro por entidade_principal (ex.: ibuprofeno, febre_amarela).",
    )
    parser.add_argument(
        "--k", type=int, default=K_PADRAO, help="Quantidade de trechos."
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Limiar mínimo de similaridade no intervalo [0, 1].",
    )
    parser.add_argument(
        "--vectorstore",
        type=Path,
        default=DIR_VECTORSTORE,
        help="Diretório do ChromaDB local.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="como_json",
        help="Imprime o resultado estruturado em JSON.",
    )
    args = parser.parse_args(argv)

    filtros = FiltrosBusca(
        tipos=args.tipo,
        categorias=args.categoria,
        secoes=args.secao,
        publico_alvo=args.publico,
        orgao_emissor=args.orgao,
        entidades=args.entidade,
    )
    try:
        resultado = buscar(
            args.query,
            filtros=filtros,
            k=args.k,
            threshold=args.threshold,
            dir_vectorstore=args.vectorstore,
        )
    except (ErroRecuperacao, ValueError) as erro:
        print(f"Falha na recuperação: {erro}", file=sys.stderr)
        return 1

    if args.como_json:
        print(resultado.model_dump_json(indent=2))
    else:
        print(_formatar_saida(resultado))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
