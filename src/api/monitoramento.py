"""Métricas agregadas e correlação temporária de votos, sem payloads clínicos."""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import monotonic
from typing import Literal, get_args
from uuid import UUID

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

from src.agents.schemas import RotaAcionada

Avaliacao = Literal["UTIL", "INUTIL"]


class MetricasAPI:
    def __init__(self, saudavel: Callable[[], bool], versao_pipeline: str) -> None:
        self.registry = CollectorRegistry()
        self.duracao = Histogram(
            "evidencia_http_duracao_segundos",
            "Latência HTTP em segundos.",
            ("endpoint", "status"),
            registry=self.registry,
            buckets=(0.005, 0.025, 0.1, 0.5, 1, 2.5, 5, 10, 30, 90),
        )
        self.consultas = Counter(
            "evidencia_consultas_total",
            "Consultas concluídas, por rota e resultado.",
            ("rota", "resultado"),
            registry=self.registry,
        )
        self.feedback = Counter(
            "evidencia_feedback_total",
            "Primeiro voto recebido por resposta.",
            ("avaliacao", "versao_pipeline"),
            registry=self.registry,
        )
        for rota in get_args(RotaAcionada):
            resultado = {
                "evidencia_insuficiente": "abstencao",
                "fora_de_escopo": "fora_de_escopo",
            }.get(rota, "respondida")
            self.consultas.labels(rota, resultado)
        for voto in ("UTIL", "INUTIL"):
            self.feedback.labels(voto, versao_pipeline)
        saude = Gauge(
            "evidencia_api_saudavel",
            "1 quando a API está pronta para atender; 0 quando degradada.",
            registry=self.registry,
        )
        saude.set_function(saudavel)


@dataclass
class _Consulta:
    versao: str
    expira_em: float
    voto: Avaliacao | None = None


class FeedbackTemporario:
    """Uma avaliação por UUID no processo de serving, enquanto estiver na janela."""

    def __init__(
        self,
        contador: Counter,
        *,
        ttl: float = 3600,
        limite: int = 10_000,
        agora: Callable[[], float] = monotonic,
    ) -> None:
        self._contador = contador
        self._ttl = ttl
        self._limite = limite
        self._agora = agora
        self._consultas: OrderedDict[UUID, _Consulta] = OrderedDict()
        self._lock = Lock()

    def _expirar(self, agora: float) -> None:
        while self._consultas:
            primeira = next(iter(self._consultas.values()))
            if primeira.expira_em > agora:
                break
            self._consultas.popitem(last=False)

    def registrar_consulta(self, request_id: UUID, versao: str) -> None:
        with self._lock:
            agora = self._agora()
            self._expirar(agora)
            if request_id in self._consultas:
                return
            if len(self._consultas) >= self._limite:
                self._consultas.popitem(last=False)
            self._consultas[request_id] = _Consulta(versao, agora + self._ttl)
            for voto in ("UTIL", "INUTIL"):
                self._contador.labels(voto, versao)

    def votar(self, request_id: UUID, avaliacao: Avaliacao) -> int:
        with self._lock:
            self._expirar(self._agora())
            consulta = self._consultas.get(request_id)
            if consulta is None:
                return 404
            if consulta.voto is not None:
                return 201 if consulta.voto == avaliacao else 409
            self._contador.labels(avaliacao, consulta.versao).inc()
            consulta.voto = avaliacao
            return 201
