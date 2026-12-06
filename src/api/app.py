"""API REST do EvidencIA Saúde (issue #21).

Rotas e erros da Seção 7 do contrato
(``docs/arquitetura/contrato-json-e-metadados-rag.md``):

* ``POST /api/v1/consultar``: estruturador → agentes → guardrails (Seção 5).
* ``POST /api/v1/feedback``: avaliação *Útil*/*Inútil* (Seção 6).
* ``GET /health``: ``ok`` ou ``degraded`` (base vetorial indisponível). Com
  ``ok``, ``versoes`` traz prompts, pipeline, RAG e ``hash_indice`` em
  execução, para conferir com o Model Registry (issue #20).

Para subir: ``uv run uvicorn src.api.app:app``. ``GET /metrics`` é raspado
pelo Prometheus.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from time import perf_counter
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import UUID4, BaseModel, ConfigDict, Field

from src.agents.guardrails import VERSAO_PIPELINE
from src.agents.llm import ClienteLLM, ErroLLM
from src.agents.prompts import VERSAO_PROMPTS
from src.agents.schemas import EntradaConsulta
from src.api.monitoramento import Avaliacao, FeedbackTemporario, MetricasAPI
from src.api.orquestrador import consultar
from src.rag.recuperacao import K_PADRAO, ErroRecuperacao, Recuperador

logger = logging.getLogger(__name__)

MENSAGEM_PAYLOAD_INVALIDO = "Os dados da consulta não seguem o contrato da API."
MENSAGEM_INDISPONIVEL = (
    "O serviço está temporariamente indisponível. Tente novamente em instantes."
)
MENSAGEM_ERRO_INTERNO = (
    "Não foi possível concluir a consulta. Nenhuma orientação foi gerada."
)


class Feedback(BaseModel):
    """Avaliação da resposta (Seção 6.1). Não coleta dado pessoal."""

    model_config = ConfigDict(extra="forbid")

    request_id: UUID4
    avaliacao: Avaliacao
    motivo_opcional: (
        Literal[
            "clara_e_confiavel",
            "faltou_detalhe",
            "nao_entendi",
            "fonte_incompleta",
            "outro",
        ]
        | None
    ) = None
    comentario_livre: str | None = Field(default=None, max_length=500)
    timestamp_feedback: datetime | None = None


def _erro(
    status: int,
    codigo: str,
    mensagem: str,
    *,
    request_id: str | None = None,
    detalhes: list[dict[str, str]] | None = None,
) -> JSONResponse:
    """Resposta no envelope padronizado de erros (Seção 7.2)."""
    return JSONResponse(
        status_code=status,
        content={
            "erro": {
                "codigo": codigo,
                "mensagem": mensagem,
                "request_id": request_id,
                "detalhes": detalhes or [],
            }
        },
    )


def _campo(local: tuple[Any, ...]) -> str:
    # ("body", "perfil_usuario", "semanas_gestacao") -> "perfil_usuario.semanas_gestacao"
    partes = [str(p) for p in local if p != "body"]
    return ".".join(partes) or "corpo"


def criar_app(
    recuperador: Any | None = None, cliente_llm: ClienteLLM | None = None
) -> FastAPI:
    """Monta a API. Sem ``recuperador``, abre a base vetorial real na subida."""
    estado: dict[str, Any] = {"recuperador": recuperador}

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI):
        if estado["recuperador"] is None:
            # Abrir o ChromaDB e o modelo de embeddings demora: uma vez só.
            try:
                estado["recuperador"] = Recuperador()
            except ErroRecuperacao as erro:
                logger.error("base_vetorial_indisponivel: %s", erro)
        yield

    app = FastAPI(
        title="EvidencIA Saúde",
        version="0.1.0",
        lifespan=ciclo_de_vida,
    )
    metricas = MetricasAPI(lambda: estado["recuperador"] is not None, VERSAO_PIPELINE)
    votos = FeedbackTemporario(metricas.feedback)

    @app.middleware("http")
    async def medir_http(request: Request, call_next):
        inicio = perf_counter()
        status = 500
        try:
            resposta = await call_next(request)
            status = resposta.status_code
            return resposta
        finally:
            rota = getattr(request.scope.get("route"), "path", None)
            if rota != "/metrics":
                metricas.duracao.labels(rota or "desconhecida", str(status)).observe(
                    perf_counter() - inicio
                )

    @app.get("/metrics", include_in_schema=False)
    def rota_metricas() -> Response:
        return Response(
            generate_latest(metricas.registry),
            headers={"Content-Type": CONTENT_TYPE_LATEST},
        )

    @app.exception_handler(RequestValidationError)
    async def payload_invalido(
        request: Request, erro: RequestValidationError
    ) -> JSONResponse:
        corpo = erro.body if isinstance(erro.body, dict) else {}
        request_id = corpo.get("request_id")
        detalhes = [
            {"campo": _campo(tuple(item.get("loc", ()))), "motivo": item.get("msg", "")}
            for item in erro.errors()
        ]
        return _erro(
            422,
            "PAYLOAD_INVALIDO",
            MENSAGEM_PAYLOAD_INVALIDO,
            request_id=str(request_id) if request_id else None,
            detalhes=detalhes,
        )

    @app.post("/api/v1/consultar")
    def rota_consultar(entrada: EntradaConsulta) -> JSONResponse:
        request_id = str(entrada.request_id) if entrada.request_id else None
        if estado["recuperador"] is None:
            return _erro(
                503,
                "SERVICO_INDISPONIVEL",
                MENSAGEM_INDISPONIVEL,
                request_id=request_id,
            )
        try:
            resposta = consultar(
                entrada, recuperador=estado["recuperador"], cliente_llm=cliente_llm
            )
        except (ErroLLM, ErroRecuperacao) as erro:
            logger.error("servico_indisponivel: %s", erro)
            return _erro(
                503,
                "SERVICO_INDISPONIVEL",
                MENSAGEM_INDISPONIVEL,
                request_id=request_id,
            )
        except Exception:
            # Nunca devolve recomendação parcial não validada (Seção 7.2).
            logger.exception("erro_interno_pipeline")
            return _erro(
                500,
                "ERRO_INTERNO_PIPELINE",
                MENSAGEM_ERRO_INTERNO,
                request_id=request_id,
            )
        votos.registrar_consulta(
            resposta.request_id, resposta.metadados_execucao.versao_pipeline
        )
        resultado = "respondida"
        if resposta.rota_acionada == "fora_de_escopo":
            resultado = "fora_de_escopo"
        elif resposta.classificacao_risco == "EVIDENCIA_INSUFICIENTE":
            resultado = "abstencao"
        metricas.consultas.labels(resposta.rota_acionada, resultado).inc()
        return JSONResponse(content=resposta.model_dump(mode="json"))

    @app.post("/api/v1/feedback", status_code=201)
    def rota_feedback(feedback: Feedback) -> JSONResponse:
        status = votos.votar(feedback.request_id, feedback.avaliacao)
        request_id = str(feedback.request_id)
        if status == 404:
            return _erro(
                404,
                "FEEDBACK_EXPIRADO",
                "Esta resposta não está mais disponível para avaliação.",
                request_id=request_id,
            )
        if status == 409:
            return _erro(
                409,
                "FEEDBACK_JA_REGISTRADO",
                "Esta resposta já recebeu uma avaliação.",
                request_id=request_id,
            )
        return JSONResponse(
            status_code=201,
            content={"status": "registrado", "request_id": request_id},
        )

    @app.get("/health")
    def rota_health() -> JSONResponse:
        if estado["recuperador"] is None:
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "base_vetorial": "indisponivel"},
            )
        return JSONResponse(
            content={
                "status": "ok",
                "base_vetorial": "ok",
                "versoes": _versoes(estado["recuperador"]),
            }
        )

    return app


def _versoes(recuperador: Any) -> dict[str, Any]:
    """O que está em execução, nos nomes do Model Registry (issue #20)."""
    return {
        "versao_prompt": VERSAO_PROMPTS,
        "versao_pipeline": VERSAO_PIPELINE,
        "top_k": K_PADRAO,
        "limiar_similaridade": getattr(recuperador, "threshold_padrao", None),
        "modelo_embedding": getattr(recuperador, "modelo_embedding", None),
        "versao_indice_rag": getattr(recuperador, "versao_indice", None),
        "hash_indice": getattr(recuperador, "hash_indice", None),
    }


app = criar_app()
