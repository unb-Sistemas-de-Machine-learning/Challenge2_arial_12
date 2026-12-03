"""Guardrails de saída: última barreira antes da resposta da API (issue #19).

Garante a regra inegociável do produto: **nenhuma orientação sem fonte oficial
recuperada pelo RAG**. ``aplicar_guardrails`` recebe o contrato roteado, as
buscas do RAG e as saídas dos especialistas e, sem chamar o LLM:

1. bloqueia consultas fora do escopo ou com entrada insuficiente;
2. bloqueia quando nenhum trecho recuperado atinge o limiar mínimo de
   similaridade (``evidencia_insuficiente``);
3. bloqueia saídas de especialistas inválidas, não roteados ou sem recomendação;
4. confere cada evidência citada com o trecho recuperado (mesmo ``chunk_id`` e
   ``trecho_literal`` idêntico) e usa os metadados do RAG, não os do LLM;
5. consolida as saídas (maior severidade, evidências renumeradas sem repetir
   ``chunk_id``) e injeta o *disclaimer* fixo;
6. valida o payload final em ``SaidaConsulta`` (Seção 5 do contrato).

Qualquer bloqueio devolve a resposta *fail-safe* (``resposta_abstinencia``),
com ``MENSAGEM_ABSTINENCIA`` fixa. Cada execução gera uma linha de log com o
motivo do bloqueio, sem o relato nem dados pessoais.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from src.agents.citacoes import RegistroDeEvidencias
from src.agents.schemas import (
    AgenteId,
    ContratoRoteado,
    DetalhamentoClinico,
    DetalhamentoVacinal,
    EvidenciaRecuperada,
    MedicamentoAvaliado,
    MetadadosExecucao,
    OrientacaoCitada,
    RotaAcionada,
    SaidaConsulta,
    SaidaMedicamentosCondutas,
    SaidaTriagemVacinal,
    VacinaAvaliada,
    maior_severidade,
)

if TYPE_CHECKING:
    from src.rag.recuperacao import ResultadoBusca, TrechoRecuperado

AGENTE_ESTRUTURADOR = "agente_estruturador_roteador"
VERSAO_PIPELINE = "v0.1.0"

# Texto oficial do aviso médico: docs/governanca/riscos-vies-etica-lgpd.md,
# seção 3.3. Um teste confere que os dois continuam iguais.
DISCLAIMER_PADRAO = (
    "Aviso importante: o EvidencIA Saúde é um sistema de apoio informativo "
    "baseado em documentos oficiais da Anvisa e do Ministério da Saúde. Ele não "
    "realiza diagnóstico médico, não prescreve medicamentos ou vacinas e não "
    "substitui avaliação por médico, farmacêutico ou unidade básica de saúde "
    "(UBS). Em caso de sintomas graves, sinais de alarme ou emergência, procure "
    "imediatamente uma UPA, pronto-socorro ou ligue para o SAMU (192)."
)

MENSAGEM_ABSTINENCIA = (
    "Não foram encontradas evidências oficiais suficientes na base atual do "
    "EvidencIA Saúde (Anvisa e Ministério da Saúde) para responder com segurança "
    "à sua consulta. Para evitar orientações imprecisas, o sistema não emite "
    "recomendações sem respaldo documental oficial. Procure orientação de um "
    "médico, farmacêutico ou unidade de saúde."
)

MotivoBloqueio = Literal[
    "fora_de_escopo",
    "entrada_insuficiente",
    "evidencia_insuficiente_rag",
    "score_abaixo_limiar",
    "saida_especialista_invalida",
    "agente_nao_roteado",
    "sem_recomendacao_especialista",
    "evidencia_nao_recuperada",
    "trecho_divergente",
    "saida_invalida",
]

# Bloqueios decididos pelo roteamento: a rota fora_de_escopo é mantida.
_MOTIVOS_FORA_DE_ESCOPO = frozenset({"fora_de_escopo", "entrada_insuficiente"})

SaidaEspecialista = SaidaTriagemVacinal | SaidaMedicamentosCondutas
_SCHEMA_POR_ESPECIALISTA: dict[str, type[SaidaEspecialista]] = {
    "agente_triagem_vacinal": SaidaTriagemVacinal,
    "agente_medicamentos_condutas": SaidaMedicamentosCondutas,
}

logger = logging.getLogger(__name__)


class BloqueioGuardrail(Exception):
    """A resposta não pode ser entregue; o motivo vai para o log."""

    def __init__(self, motivo: MotivoBloqueio) -> None:
        super().__init__(motivo)
        self.motivo: MotivoBloqueio = motivo


def aplicar_guardrails(
    contrato: ContratoRoteado,
    buscas: Sequence[ResultadoBusca],
    saidas: Sequence[SaidaEspecialista | Mapping[str, Any]],
    *,
    limiar: float | None = None,
    latencia_ms: int = 0,
) -> SaidaConsulta:
    """Consolida as saídas dos especialistas ou devolve a resposta fail-safe.

    ``limiar`` sobrepõe o ``threshold`` de cada busca; sem ele vale o limiar
    usado na própria recuperação. Nunca levanta exceção por causa do conteúdo
    gerado pelo LLM: todo problema vira abstinência.
    """
    executados = _agentes_executados(saidas)
    metadados = _metadados(contrato, buscas, latencia_ms)
    motivo: MotivoBloqueio | None = None
    try:
        resposta = _consolidar(contrato, buscas, saidas, executados, metadados, limiar)
    except BloqueioGuardrail as bloqueio:
        motivo = bloqueio.motivo
        resposta = resposta_abstinencia(
            contrato.request_id,
            rota="fora_de_escopo"
            if motivo in _MOTIVOS_FORA_DE_ESCOPO
            else "evidencia_insuficiente",
            agentes_executados=executados,
            metadados=metadados,
        )
    _registrar(resposta, motivo)
    return resposta


def resposta_abstinencia(
    request_id: str,
    *,
    rota: RotaAcionada = "evidencia_insuficiente",
    agentes_executados: Sequence[AgenteId] = (AGENTE_ESTRUTURADOR,),
    metadados: MetadadosExecucao | None = None,
) -> SaidaConsulta:
    """Resposta fail-safe da Seção 5.3 (Saída C): sem recomendação nem evidência."""
    return SaidaConsulta(
        request_id=request_id,
        timestamp_resposta=_agora(),
        rota_acionada=rota,
        agentes_executados=list(agentes_executados),
        classificacao_risco="EVIDENCIA_INSUFICIENTE",
        resumo_decisao=MENSAGEM_ABSTINENCIA,
        disclaimer_medico=DISCLAIMER_PADRAO,
        metadados_execucao=metadados
        or MetadadosExecucao(versao_pipeline=VERSAO_PIPELINE, latencia_ms=0),
    )


# --- Consolidação ------------------------------------------------------------


def _consolidar(
    contrato: ContratoRoteado,
    buscas: Sequence[ResultadoBusca],
    saidas: Sequence[SaidaEspecialista | Mapping[str, Any]],
    executados: list[AgenteId],
    metadados: MetadadosExecucao,
    limiar: float | None,
) -> SaidaConsulta:
    roteamento = contrato.roteamento
    if not roteamento.entrada_suficiente:
        raise BloqueioGuardrail("entrada_insuficiente")
    if roteamento.rota_definida == "fora_de_escopo":
        raise BloqueioGuardrail("fora_de_escopo")

    trechos = _trechos_acima_do_limiar(buscas, limiar)
    if not trechos:
        if all(busca.evidencia_insuficiente for busca in buscas):
            raise BloqueioGuardrail("evidencia_insuficiente_rag")
        raise BloqueioGuardrail("score_abaixo_limiar")

    validas = [_validar_especialista(saida) for saida in saidas]
    alvos = set(roteamento.agentes_alvo)
    if any(saida.agente_origem not in alvos for saida in validas):
        raise BloqueioGuardrail("agente_nao_roteado")
    com_recomendacao = [
        s for s in validas if s.classificacao_parcial != "EVIDENCIA_INSUFICIENTE"
    ]
    if not com_recomendacao:
        raise BloqueioGuardrail("sem_recomendacao_especialista")

    try:
        return _montar_resposta(
            contrato, com_recomendacao, trechos, executados, metadados
        )
    except ValidationError as erro:
        raise BloqueioGuardrail("saida_invalida") from erro


def _montar_resposta(
    contrato: ContratoRoteado,
    saidas: Sequence[SaidaEspecialista],
    trechos: Mapping[str, TrechoRecuperado],
    executados: list[AgenteId],
    metadados: MetadadosExecucao,
) -> SaidaConsulta:
    citacoes = _Citacoes(trechos)
    vacinal: DetalhamentoVacinal | None = None
    clinico: DetalhamentoClinico | None = None
    for saida in saidas:
        renomear = citacoes.renomeador(saida)
        achados = saida.achados_estruturados
        if isinstance(saida, SaidaTriagemVacinal):
            vacinal = DetalhamentoVacinal(
                vacinas_em_dia=achados.vacinas_em_dia,
                vacinas_pendentes=_renumerar(achados.vacinas_pendentes, renomear),
            )
        else:
            clinico = DetalhamentoClinico(
                doenca_ou_condicao_contexto=achados.doenca_ou_condicao_contexto,
                medicamentos_avaliados=_renumerar(
                    achados.medicamentos_avaliados, renomear
                ),
                condutas_seguras=_renumerar(achados.condutas_seguras, renomear),
                sinais_de_alarme=_renumerar(achados.sinais_de_alarme, renomear),
            )

    return SaidaConsulta(
        request_id=contrato.request_id,
        timestamp_resposta=_agora(),
        rota_acionada=contrato.roteamento.rota_definida,
        agentes_executados=executados,
        classificacao_risco=maior_severidade(s.classificacao_parcial for s in saidas),
        resumo_decisao=" ".join(s.achados_estruturados.resumo_agente for s in saidas),
        detalhamento_vacinal=vacinal,
        detalhamento_clinico_medicamentoso=clinico,
        evidencias_oficiais=citacoes.evidencias,
        disclaimer_medico=DISCLAIMER_PADRAO,
        metadados_execucao=metadados,
    )


def _renumerar[Item: (VacinaAvaliada, MedicamentoAvaliado, OrientacaoCitada)](
    itens: Sequence[Item], renomear: Callable[[Sequence[str]], list[str]]
) -> list[Item]:
    """Troca os ``evidencia_ids`` locais de cada item pelos IDs da resposta."""
    return [
        item.model_copy(update={"evidencia_ids": renomear(item.evidencia_ids)})
        for item in itens
    ]


def _trechos_acima_do_limiar(
    buscas: Sequence[ResultadoBusca], limiar: float | None
) -> dict[str, TrechoRecuperado]:
    """Trechos recuperados com score no limiar mínimo, indexados por ``chunk_id``."""
    trechos: dict[str, TrechoRecuperado] = {}
    for busca in buscas:
        minimo = busca.threshold if limiar is None else limiar
        for trecho in busca.resultados:
            if trecho.score >= minimo:
                atual = trechos.get(trecho.chunk_id)
                if atual is None or trecho.score > atual.score:
                    trechos[trecho.chunk_id] = trecho
    return trechos


def _validar_especialista(
    saida: SaidaEspecialista | Mapping[str, Any],
) -> SaidaEspecialista:
    if isinstance(saida, SaidaTriagemVacinal | SaidaMedicamentosCondutas):
        return saida
    if not isinstance(saida, Mapping):
        raise BloqueioGuardrail("saida_especialista_invalida")
    schema = _SCHEMA_POR_ESPECIALISTA.get(str(saida.get("agente_origem")))
    if schema is None:
        raise BloqueioGuardrail("saida_especialista_invalida")
    try:
        return schema.model_validate(saida)
    except ValidationError as erro:
        raise BloqueioGuardrail("saida_especialista_invalida") from erro


class _Citacoes:
    """Confere as evidências citadas com o RAG e as renumera sem repetir chunk."""

    def __init__(self, trechos: Mapping[str, TrechoRecuperado]) -> None:
        self._trechos = trechos
        self._registro = RegistroDeEvidencias()

    @property
    def evidencias(self) -> list[EvidenciaRecuperada]:
        return self._registro.evidencias

    def renomeador(self, saida: SaidaEspecialista):
        """Traduz os ``evidencia_id`` locais do agente para os IDs da resposta."""
        locais = {e.evidencia_id: e for e in saida.evidencias_recuperadas}

        def renomear(ids: Sequence[str]) -> list[str]:
            return list(dict.fromkeys(self._citar(locais[i]) for i in ids))

        return renomear

    def _citar(self, evidencia: EvidenciaRecuperada) -> str:
        trecho = self._trechos.get(evidencia.chunk_id)
        if trecho is None:
            raise BloqueioGuardrail("evidencia_nao_recuperada")
        if _sem_espacos_extras(evidencia.trecho_literal) != _sem_espacos_extras(
            trecho.texto_literal
        ):
            raise BloqueioGuardrail("trecho_divergente")
        return self._registro.citar(trecho)


def _sem_espacos_extras(texto: str) -> str:
    return " ".join(texto.split())


def _agentes_executados(
    saidas: Sequence[SaidaEspecialista | Mapping[str, Any]],
) -> list[AgenteId]:
    executados: list[AgenteId] = [AGENTE_ESTRUTURADOR]
    for saida in saidas:
        origem = (
            saida.get("agente_origem")
            if isinstance(saida, Mapping)
            else getattr(saida, "agente_origem", None)
        )
        if origem in _SCHEMA_POR_ESPECIALISTA and origem not in executados:
            executados.append(origem)
    return executados


def _metadados(
    contrato: ContratoRoteado, buscas: Sequence[ResultadoBusca], latencia_ms: int
) -> MetadadosExecucao:
    return MetadadosExecucao(
        versao_pipeline=VERSAO_PIPELINE,
        versao_prompt=contrato.execucao.versao_prompt,
        versao_indice_rag=next(
            (busca.versao_indice for busca in buscas if busca.versao_indice), None
        ),
        modelo_llm=contrato.execucao.modelo_llm,
        latencia_ms=max(latencia_ms, 0),
    )


def _agora() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- Log de execução ---------------------------------------------------------


def _registrar(resposta: SaidaConsulta, motivo: MotivoBloqueio | None) -> None:
    registro = {
        "evento": "guardrails_bloqueio" if motivo else "guardrails_aprovado",
        "componente": "guardrails",
        "request_id": str(resposta.request_id),
        "rota_acionada": resposta.rota_acionada,
        "classificacao_risco": resposta.classificacao_risco,
        "motivo_bloqueio": motivo,
        "agentes_executados": resposta.agentes_executados,
        "qtd_evidencias": len(resposta.evidencias_oficiais),
    }
    logger.log(
        logging.WARNING if motivo else logging.INFO,
        json.dumps(registro, ensure_ascii=False),
        extra={"registro_execucao": registro},
    )
