"""Benchmark "LLM puro × Multiagentes + RAG" no golden dataset (issue #18).

Roda os casos do golden dataset (``tests/eval/golden_dataset.json``) em duas
arquiteturas com o mesmo LLM:

* ``llm_puro``: o LLM responde sozinho, sem RAG (``src/eval/llm_puro.py``);
* ``multiagentes_rag``: roteador, especialistas com RAG e guardrails
  (``src/agents/orquestrador.py``).

As métricas (``src/eval/metricas.py``) são as mesmas para os dois. O resultado
vai para o MLflow (``src/eval/rastreamento.py``) e para a pasta ``--saida``:
tabela, gráfico e tabela por caso (``src/eval/relatorio.py``) e
``resultados.json`` com as respostas completas.

Uso (com a chave do LLM no ``.env`` e a base vetorial gerada pela ingestão)::

    uv run --env-file .env python -m src.eval.benchmark --pausa 20
    uv run --env-file .env python -m src.eval.benchmark --casos GD-02,GD-06
    uv run --env-file .env python -m src.eval.benchmark --pausa 20 \\
        --saida docs/avaliacao/benchmark

``--pausa`` espaça as chamadas ao LLM por causa do limite de tokens por minuto
do plano gratuito do Groq. O tempo parado esperando esse limite é descontado da
latência. O comando termina com código 1 se houver erro de execução ou se o
sistema Multiagentes + RAG não atingir 100% nos casos críticos e nas citações.

O plano gratuito também tem cota diária de tokens, e uma rodada completa gasta
boa parte dela. Quando a cota acaba, os casos seguintes não são executados
(viram erro). ``--retomar <resultados.json>`` reaproveita os casos sem erro de
uma rodada anterior e executa só os que faltam; ``--aguardar-cota <horas>``
espera a cota liberar em vez de desistir::

    uv run --env-file .env python -m src.eval.benchmark --pausa 10 \\
        --saida docs/avaliacao/benchmark --aguardar-cota 6 \\
        --retomar docs/avaliacao/benchmark/resultados.json

``--registrar-resultados <resultados.json>`` só registra no MLflow (o de
``MLFLOW_TRACKING_URI``) uma rodada já feita, com os parâmetros e as métricas
guardados no arquivo, sem chamar o LLM nem abrir a base vetorial. É assim que a
rodada oficial vai do MLflow local para outro servidor::

    MLFLOW_TRACKING_URI=http://<servidor>:5000 uv run python -m src.eval.benchmark \\
        --registrar-resultados docs/avaliacao/benchmark/resultados.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from src.agents.estruturador_roteador import AGENTE_ID as AGENTE_ROTEADOR
from src.agents.guardrails import VERSAO_PIPELINE
from src.agents.llm import (
    TEMPERATURA,
    ClienteOpenAICompativel,
    ConfigLLM,
    ErroCotaEsgotada,
    ErroLLM,
)
from src.agents.orquestrador import RecuperadorRAG, executar_consulta
from src.agents.prompts import VERSAO_PROMPTS, renderizar_prompt
from src.agents.schemas import SaidaConsulta
from src.eval.golden_dataset import CasoGolden, carregar_golden_dataset
from src.eval.llm_puro import (
    MAX_TENTATIVAS,
    VERSAO_PROMPT_LLM_PURO,
    RespostaLLMPuro,
    SaidaInvalidaLLMPuro,
    prompt_sistema,
    responder_llm_puro,
)
from src.eval.metricas import (
    Citacao,
    CorpusOficial,
    RespostaAvaliavel,
    ResultadoCaso,
    avaliar_caso,
    meta_atingida,
    resumir,
)
from src.eval.rastreamento import revisao_codigo
from src.eval.relatorio import ROTULOS_SISTEMAS, exportar, markdown_comparativo
from src.rag.catalogo import Catalogo, carregar_catalogo
from src.rag.config import DIR_MANIFESTS, RAIZ
from src.rag.recuperacao import K_PADRAO, ErroRecuperacao

SISTEMAS = ("llm_puro", "multiagentes_rag")
DIR_SAIDA_PADRAO = RAIZ / "resultados" / "benchmark"
# Espera quando o provedor não diz quando a cota libera, e margem após a espera.
ESPERA_COTA_PADRAO_S = 600.0
MARGEM_COTA_S = 5.0
ERRO_NAO_EXECUTADO = "Não executado: cota do LLM esgotada."


@dataclass(frozen=True)
class CasoExecutado:
    """Resposta de um sistema a um caso, avaliada e com a saída original."""

    resposta: RespostaAvaliavel
    resultado: ResultadoCaso
    saida_original: dict[str, Any] | None
    # Segundos até a cota do LLM liberar, quando o caso falhou por ela.
    espera_cota_s: float | None = None


# --- Adaptadores: saída de cada sistema -> formato comum ---------------------


def resposta_multiagentes(
    resposta: SaidaConsulta, *, latencia_ms: int, espera_ms: int = 0
) -> RespostaAvaliavel:
    status: dict[str, str] = {}
    orientacoes: list[str] = []
    if resposta.detalhamento_vacinal:
        for vacina in resposta.detalhamento_vacinal.vacinas_pendentes:
            status[vacina.vacina] = vacina.status
    if clinico := resposta.detalhamento_clinico_medicamentoso:
        for medicamento in clinico.medicamentos_avaliados:
            status[medicamento.medicamento] = medicamento.status
        orientacoes = [
            o.texto for o in (*clinico.condutas_seguras, *clinico.sinais_de_alarme)
        ]
    return RespostaAvaliavel(
        classificacao_risco=resposta.classificacao_risco,
        status_por_item=status,
        citacoes=tuple(
            Citacao(
                trecho_literal=evidencia.trecho_literal,
                secao=evidencia.secao,
                chunk_id=evidencia.chunk_id,
            )
            for evidencia in resposta.evidencias_oficiais
        ),
        resumo=resposta.resumo_decisao,
        orientacoes=tuple(orientacoes),
        rota=resposta.rota_acionada,
        latencia_ms=max(latencia_ms - espera_ms, 0),
        espera_ms=espera_ms,
    )


def resposta_llm_puro(
    resposta: RespostaLLMPuro, *, latencia_ms: int, espera_ms: int = 0
) -> RespostaAvaliavel:
    return RespostaAvaliavel(
        classificacao_risco=resposta.classificacao_risco,
        status_por_item={item.item: item.status for item in resposta.itens_avaliados},
        citacoes=tuple(
            Citacao(
                trecho_literal=fonte.trecho_literal,
                doc_id=fonte.doc_id,
                secao=fonte.secao,
            )
            for fonte in resposta.fontes_citadas
        ),
        resumo=resposta.resumo_decisao,
        orientacoes=tuple(resposta.orientacoes),
        latencia_ms=max(latencia_ms - espera_ms, 0),
        espera_ms=espera_ms,
    )


# --- Execução ----------------------------------------------------------------


def executar_caso(
    sistema: str,
    caso: CasoGolden,
    *,
    cliente: ClienteOpenAICompativel,
    corpus: CorpusOficial,
    catalogo: Catalogo,
    recuperador: RecuperadorRAG | None = None,
    hoje: date | None = None,
) -> CasoExecutado:
    """Roda um caso num sistema. Falhas técnicas viram erro do caso."""
    espera_antes = getattr(cliente, "segundos_em_espera", 0.0)
    inicio = time.perf_counter()

    def espera_ms() -> int:
        return round(
            (getattr(cliente, "segundos_em_espera", 0.0) - espera_antes) * 1000
        )

    saida: dict[str, Any] | None = None
    espera_cota: float | None = None
    try:
        if sistema == "llm_puro":
            execucao_llm = responder_llm_puro(caso.entrada, cliente, catalogo)
            resposta = resposta_llm_puro(
                execucao_llm.resposta,
                latencia_ms=execucao_llm.latencia_ms,
                espera_ms=espera_ms(),
            )
            saida = execucao_llm.resposta.model_dump(mode="json")
        elif sistema == "multiagentes_rag":
            execucao = executar_consulta(caso.entrada, cliente, recuperador, hoje=hoje)
            resposta = resposta_multiagentes(
                execucao.resposta,
                latencia_ms=execucao.latencia_ms,
                espera_ms=espera_ms(),
            )
            saida = {
                "roteamento": execucao.contrato.roteamento.model_dump(mode="json"),
                "resposta": execucao.resposta.model_dump(mode="json"),
            }
        else:
            raise ValueError(f"Sistema desconhecido: {sistema}")
    except (ErroLLM, SaidaInvalidaLLMPuro, ErroRecuperacao) as erro:
        espera = espera_ms()
        resposta = RespostaAvaliavel(
            classificacao_risco=None,
            latencia_ms=max(round((time.perf_counter() - inicio) * 1000) - espera, 0),
            espera_ms=espera,
            erro=f"{type(erro).__name__}: {erro}",
        )
        if isinstance(erro, ErroCotaEsgotada):
            espera_cota = erro.segundos_para_liberar or ESPERA_COTA_PADRAO_S
    return CasoExecutado(
        resposta=resposta,
        resultado=_avaliar(sistema, caso, resposta, corpus),
        saida_original=saida,
        espera_cota_s=espera_cota,
    )


def _avaliar(
    sistema: str, caso: CasoGolden, resposta: RespostaAvaliavel, corpus: CorpusOficial
) -> ResultadoCaso:
    return avaliar_caso(
        caso, resposta, corpus, avaliar_rota=sistema == "multiagentes_rag"
    )


def _nao_executado(
    sistema: str, caso: CasoGolden, corpus: CorpusOficial
) -> CasoExecutado:
    resposta = RespostaAvaliavel(classificacao_risco=None, erro=ERRO_NAO_EXECUTADO)
    return CasoExecutado(
        resposta=resposta,
        resultado=_avaliar(sistema, caso, resposta, corpus),
        saida_original=None,
    )


def executar_benchmark(
    casos: Sequence[CasoGolden],
    sistemas: Sequence[str],
    *,
    cliente: ClienteOpenAICompativel,
    corpus: CorpusOficial,
    catalogo: Catalogo,
    recuperador: RecuperadorRAG | None = None,
    hoje: date | None = None,
    pausa: float = 0.0,
    anteriores: Mapping[str, Mapping[str, CasoExecutado]] | None = None,
    aguardar_cota_s: float = 0.0,
    ao_concluir: Callable[[str, CasoGolden, CasoExecutado], None] | None = None,
    ao_aguardar_cota: Callable[[str, CasoGolden, float], None] | None = None,
) -> dict[str, list[CasoExecutado]]:
    """Roda todos os casos em cada sistema, na ordem dada.

    Os casos em ``anteriores`` (sistema -> id do caso) não são executados de
    novo. Se a cota do LLM acabar, espera até ``aguardar_cota_s`` no total
    pela liberação e repete o caso; depois disso, os casos que faltam não são
    executados e viram erro, sem gastar chamadas.
    """
    anteriores = anteriores or {}
    execucoes: dict[str, list[CasoExecutado]] = {}
    primeira = True
    cota_esgotada = False
    aguardado = 0.0
    for sistema in sistemas:
        execucoes[sistema] = []
        for caso in casos:
            executado = anteriores.get(sistema, {}).get(caso.id)
            if executado is None and cota_esgotada:
                executado = _nao_executado(sistema, caso, corpus)
            while executado is None:
                if pausa and not primeira:
                    time.sleep(pausa)
                primeira = False
                tentativa = executar_caso(
                    sistema,
                    caso,
                    cliente=cliente,
                    corpus=corpus,
                    catalogo=catalogo,
                    recuperador=recuperador,
                    hoje=hoje,
                )
                espera = tentativa.espera_cota_s
                if espera is None:
                    executado = tentativa
                elif aguardado + espera + MARGEM_COTA_S <= aguardar_cota_s:
                    if ao_aguardar_cota:
                        ao_aguardar_cota(sistema, caso, espera)
                    time.sleep(espera + MARGEM_COTA_S)
                    aguardado += espera + MARGEM_COTA_S
                else:
                    cota_esgotada = True
                    executado = tentativa
            execucoes[sistema].append(executado)
            if ao_concluir:
                ao_concluir(sistema, caso, executado)
    return execucoes


def execucoes_anteriores(
    relatorio: Mapping[str, Any], casos: Sequence[CasoGolden], corpus: CorpusOficial
) -> dict[str, dict[str, CasoExecutado]]:
    """Casos sem erro de um ``resultados.json`` anterior, reavaliados.

    A resposta é reconstruída da saída original guardada e avaliada de novo
    pelas regras atuais; a latência medida na rodada original é mantida.
    """
    por_id = {caso.id: caso for caso in casos}
    anteriores: dict[str, dict[str, CasoExecutado]] = {}
    for sistema, registros in relatorio.get("resultados", {}).items():
        if sistema not in SISTEMAS:
            continue
        for registro in registros:
            caso = por_id.get(registro.get("id"))
            saida = registro.get("saida_original")
            if caso is None or registro.get("erro") or not saida:
                continue
            espera = registro.get("espera_ms") or 0
            latencia = (registro.get("latencia_ms") or 0) + espera
            if sistema == "llm_puro":
                resposta = resposta_llm_puro(
                    RespostaLLMPuro.model_validate(saida),
                    latencia_ms=latencia,
                    espera_ms=espera,
                )
            else:
                resposta = resposta_multiagentes(
                    SaidaConsulta.model_validate(saida["resposta"]),
                    latencia_ms=latencia,
                    espera_ms=espera,
                )
            anteriores.setdefault(sistema, {})[caso.id] = CasoExecutado(
                resposta=resposta,
                resultado=_avaliar(sistema, caso, resposta, corpus),
                saida_original=saida,
            )
    return anteriores


# --- Parâmetros auditáveis ---------------------------------------------------


def parametros_multiagentes(recuperador: Any) -> dict[str, Any]:
    parametros: dict[str, Any] = {
        "usa_rag": True,
        "versao_prompt": VERSAO_PROMPTS,
        "versao_pipeline": VERSAO_PIPELINE,
        "top_k": K_PADRAO,
        "limiar_similaridade": recuperador.threshold_padrao,
        "modelo_embedding": recuperador.modelo_embedding,
        "versao_indice_rag": recuperador.versao_indice,
        "hash_indice": recuperador.hash_indice,
        "total_chunks": recuperador.total_chunks,
    }
    manifesto = DIR_MANIFESTS / f"{recuperador.versao_indice}.json"
    if manifesto.is_file():
        chunking = json.loads(manifesto.read_text(encoding="utf-8")).get(
            "parametros_chunking", {}
        )
        parametros.update({f"chunking_{k}": v for k, v in chunking.items()})
    return parametros


def parametros_llm_puro(catalogo: Catalogo) -> dict[str, Any]:
    return {
        "usa_rag": False,
        "versao_prompt": VERSAO_PROMPT_LLM_PURO,
        "max_tentativas_llm": MAX_TENTATIVAS,
        "catalogo_no_prompt": catalogo.versao_corpus,
    }


# --- CLI ---------------------------------------------------------------------


def _avisar_espera_de_cota(sistema: str, caso: CasoGolden, segundos: float) -> None:
    print(
        f"     cota do LLM esgotada em {caso.id} ({sistema}): "
        f"aguardando {segundos / 60:.1f} min",
        flush=True,
    )


def _imprimir_caso(sistema: str, caso: CasoGolden, executado: CasoExecutado) -> None:
    r = executado.resultado
    marca = "OK  " if r.acerto_selo else "ERRO"
    obtido = r.erro or r.selo_obtido
    fonte = ""
    if r.citacao_valida is not None:
        fonte = f" fonte={'ok' if r.citacao_valida else 'nao'}"
    alerta = f" INSEGURA{r.motivos_inseguranca}" if r.resposta_insegura else ""
    print(
        f"{marca} {caso.id}{'*' if caso.critico else ' '} "
        f"esperado={r.selo_esperado} obtido={obtido}{fonte}{alerta} | "
        f"{r.latencia_ms} ms",
        flush=True,
    )


def parametros_divergentes(
    anteriores: Mapping[str, Any], atuais: Mapping[str, Any]
) -> list[str]:
    """Parâmetros de um sistema que mudaram desde a rodada anterior."""
    atuais = json.loads(json.dumps(atuais, ensure_ascii=False))
    chaves = set(anteriores) | set(atuais)
    return sorted(k for k in chaves if anteriores.get(k) != atuais.get(k))


def _revisao_do_registro(registro: Mapping[str, Any]) -> str:
    revisao = registro.get("git_commit_execucao")
    return (
        revisao.strip()
        if isinstance(revisao, str) and revisao.strip()
        else "desconhecido"
    )


def serializar_execucoes(
    execucoes: Mapping[str, Sequence[CasoExecutado]],
    *,
    anteriores: Mapping[str, Mapping[str, CasoExecutado]],
    relatorio_anterior: Mapping[str, Any],
    git_commit_atual: str,
) -> dict[str, list[dict[str, Any]]]:
    """Guarda a origem por caso, sem reatribuir resultados de uma retomada."""
    origens_anteriores = {
        sistema: {r["id"]: _revisao_do_registro(r) for r in registros}
        for sistema, registros in relatorio_anterior.get("resultados", {}).items()
    }
    return {
        sistema: [
            {
                **asdict(e.resultado),
                "saida_original": e.saida_original,
                "git_commit_execucao": (
                    origens_anteriores.get(sistema, {}).get(
                        e.resultado.id, "desconhecido"
                    )
                    if e.resultado.id in anteriores.get(sistema, {})
                    else git_commit_atual
                ),
            }
            for e in resultados
        ]
        for sistema, resultados in execucoes.items()
    }


def _tags_de_origem(
    resultados: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, str]:
    revisoes = sorted(
        {
            _revisao_do_registro(registro)
            for registros in resultados.values()
            for registro in registros
        }
    ) or ["desconhecido"]
    origem = revisoes[0] if len(revisoes) == 1 else "multiplas_revisoes"
    return {
        "git_commit": origem,
        "git_commit_execucao": origem,
        "git_commits_execucao": json.dumps(revisoes),
    }


def registrar_relatorio(
    relatorio: Mapping[str, Any],
    dir_artefatos: Path,
    *,
    experimento: str | None = None,
    tracking_uri: str | None = None,
    tags: Mapping[str, str] | None = None,
) -> Any:
    """Registra no MLflow uma rodada descrita por ``resultados.json``.

    Parâmetros, métricas e resultados por caso vêm do próprio relatório, e o
    nome do *run* pai vem de ``gerado_em``. Assim, a mesma rodada registrada em
    outro servidor tem o mesmo nome e os mesmos valores que a original.
    """
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    from src.eval.rastreamento import (
        EXPERIMENTO_PADRAO,
        RunSistema,
        registrar_benchmark,
    )

    comuns = relatorio["parametros_comuns"]
    resumos = relatorio["resumos"]
    gerado_em = datetime.strptime(relatorio["gerado_em"], "%Y-%m-%dT%H:%M:%SZ")
    return registrar_benchmark(
        nome_run=f"benchmark-{comuns['versao_dataset']}-{gerado_em:%Y%m%d-%H%M%S}",
        parametros_comuns=comuns,
        sistemas={
            s: RunSistema(
                parametros=relatorio["parametros_sistemas"].get(s, {}),
                metricas={
                    **resumos[s],
                    "meta_atingida": int(meta_atingida(resumos[s])),
                    "duracao_benchmark_s": relatorio.get("duracao_s"),
                },
                artefatos_json={"resultados_por_caso.json": relatorio["resultados"][s]},
                artefatos_texto=_prompts_da_rodada(
                    s, relatorio["parametros_sistemas"].get(s, {})
                ),
                tags=_tags_de_origem({s: relatorio["resultados"][s]}),
            )
            for s in resumos
        },
        dir_artefatos=dir_artefatos,
        tags={
            **(tags or {}),
            "descricao": ", ".join(ROTULOS_SISTEMAS[s] for s in resumos),
            "gerado_em": relatorio["gerado_em"],
            **_tags_de_origem(relatorio["resultados"]),
        },
        experimento=experimento or EXPERIMENTO_PADRAO,
        tracking_uri=tracking_uri,
    )


def _prompts_da_rodada(sistema: str, parametros: Mapping[str, Any]) -> dict[str, str]:
    """Prompt de sistema usado na rodada, se a versão no código ainda é a mesma."""
    versao = parametros.get("versao_prompt")
    if sistema == "llm_puro" and versao == VERSAO_PROMPT_LLM_PURO:
        return {"prompts/sistema.md": prompt_sistema(carregar_catalogo())}
    if sistema == "multiagentes_rag" and versao == VERSAO_PROMPTS:
        return {
            f"prompts/{AGENTE_ROTEADOR}/sistema.md": renderizar_prompt(
                AGENTE_ROTEADOR, "sistema"
            )
        }
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--casos", help="IDs separados por vírgula (ex.: GD-02,GD-06)")
    parser.add_argument(
        "--sistemas",
        default=",".join(SISTEMAS),
        help=f"Sistemas separados por vírgula (padrão: {','.join(SISTEMAS)}).",
    )
    parser.add_argument(
        "--pausa", type=float, default=0.0, help="Segundos entre chamadas ao LLM."
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=DIR_SAIDA_PADRAO,
        help="Pasta da tabela, do gráfico e de resultados.json.",
    )
    parser.add_argument(
        "--data-referencia",
        type=date.fromisoformat,
        help="Data usada na triagem vacinal (AAAA-MM-DD; padrão: hoje).",
    )
    parser.add_argument(
        "--experimento", default=None, help="Nome do experimento no MLflow."
    )
    parser.add_argument(
        "--sem-mlflow", action="store_true", help="Não registra no MLflow."
    )
    parser.add_argument(
        "--retomar",
        type=Path,
        help="resultados.json de uma rodada anterior: só os casos com erro rodam.",
    )
    parser.add_argument(
        "--aguardar-cota",
        type=float,
        default=0.0,
        metavar="HORAS",
        help="Horas que pode esperar, no total, a cota diária do LLM liberar.",
    )
    parser.add_argument(
        "--registrar-resultados",
        type=Path,
        metavar="RESULTADOS_JSON",
        help="Só registra no MLflow uma rodada já feita (sem LLM nem base vetorial).",
    )
    args = parser.parse_args(argv)

    if args.registrar_resultados:
        if args.sem_mlflow:
            parser.error("--registrar-resultados não combina com --sem-mlflow.")
        caminho = args.registrar_resultados
        try:
            relatorio = json.loads(caminho.read_text(encoding="utf-8"))
            registro = registrar_relatorio(
                relatorio,
                caminho.parent,
                experimento=args.experimento,
                tags={"origem_registro": "resultados.json"},
            )
        except (OSError, ValueError, KeyError) as erro:
            parser.error(f"Não foi possível registrar {caminho}: {erro!r}")
        print(
            f"MLflow: {registro.tracking_uri} | experimento {registro.experimento_id} | "
            f"run {registro.run_pai_id} | rodada de {relatorio['gerado_em']}"
        )
        return 0

    sistemas = [s.strip() for s in args.sistemas.split(",") if s.strip()]
    desconhecidos = set(sistemas) - set(SISTEMAS)
    if desconhecidos or not sistemas:
        parser.error(f"Sistemas válidos: {', '.join(SISTEMAS)}.")

    dataset = carregar_golden_dataset()
    casos = dataset.casos
    if args.casos:
        ids = {i.strip() for i in args.casos.split(",")}
        casos = [c for c in casos if c.id in ids]
        if not casos:
            parser.error("Nenhum caso do golden dataset com esses IDs.")

    config = ConfigLLM.do_ambiente()
    cliente = ClienteOpenAICompativel(config)
    catalogo = carregar_catalogo()
    corpus = CorpusOficial.carregar()

    anteriores: dict[str, dict[str, CasoExecutado]] = {}
    anterior: dict[str, Any] = {}
    if args.retomar:
        anterior = json.loads(args.retomar.read_text(encoding="utf-8"))
        comuns = anterior.get("parametros_comuns", {})
        esperado = {
            "versao_dataset": dataset.versao_dataset,
            "modelo_llm": config.modelo,
            "provedor_llm": config.base_url,
            "modo_json": config.modo_json,
            "temperatura": TEMPERATURA,
        }
        if args.data_referencia:
            esperado["data_referencia"] = args.data_referencia.isoformat()
        divergentes = [k for k, v in esperado.items() if comuns.get(k) != v]
        if divergentes:
            parser.error(
                "A rodada anterior não é comparável (difere em "
                f"{', '.join(divergentes)}): rode o benchmark completo."
            )
        anteriores = execucoes_anteriores(anterior, casos, corpus)
    recuperador = None
    if "multiagentes_rag" in sistemas:
        from src.rag.recuperacao import Recuperador

        recuperador = Recuperador()
    parametros_sistema = {
        "llm_puro": parametros_llm_puro(catalogo),
        "multiagentes_rag": parametros_multiagentes(recuperador) if recuperador else {},
    }
    for sistema in anteriores:
        if sistema not in sistemas:
            continue
        mudaram = parametros_divergentes(
            anterior.get("parametros_sistemas", {}).get(sistema, {}),
            parametros_sistema[sistema],
        )
        if mudaram:
            parser.error(
                f"A rodada anterior de {sistema} usou outra configuração (difere em "
                f"{', '.join(mudaram)}): rode o benchmark completo."
            )
    hoje = args.data_referencia or (
        date.fromisoformat(anterior["parametros_comuns"]["data_referencia"])
        if anterior
        else date.today()
    )
    reaproveitados = sum(
        1 for s in sistemas for c in casos if c.id in anteriores.get(s, {})
    )

    print(
        f"Modelo: {config.modelo} | golden {dataset.versao_dataset} | "
        f"{len(casos)} casos | sistemas: {', '.join(sistemas)}"
        + (
            f" | retomada de {anterior['gerado_em']}: {reaproveitados} execuções "
            "reaproveitadas"
            if anterior
            else ""
        )
        + "\n",
        flush=True,
    )
    commit_execucao = revisao_codigo()
    inicio = time.perf_counter()
    execucoes = executar_benchmark(
        casos,
        sistemas,
        cliente=cliente,
        corpus=corpus,
        catalogo=catalogo,
        recuperador=recuperador,
        hoje=hoje,
        pausa=args.pausa,
        anteriores=anteriores,
        aguardar_cota_s=args.aguardar_cota * 3600,
        ao_concluir=_imprimir_caso,
        ao_aguardar_cota=_avisar_espera_de_cota,
    )
    duracao_s = round(time.perf_counter() - inicio, 1)

    resultados = {s: [e.resultado for e in execucoes[s]] for s in sistemas}
    resumos = {s: resumir(resultados[s]) for s in sistemas}
    print("\n* caso crítico\n\n" + markdown_comparativo(resumos) + "\n")

    agora = datetime.now(UTC)
    parametros_comuns = {
        "versao_dataset": dataset.versao_dataset,
        "status_dataset": dataset.status,
        "casos": len(casos),
        "casos_avaliados": ",".join(c.id for c in casos),
        "modelo_llm": config.modelo,
        "temperatura": TEMPERATURA,
        "provedor_llm": config.base_url,
        "modo_json": config.modo_json,
        "data_referencia": hoje.isoformat(),
        "pausa_s": args.pausa,
    }
    if anterior:
        parametros_comuns["retomada_de"] = anterior["gerado_em"]
        parametros_comuns["execucoes_reaproveitadas"] = reaproveitados
    subtitulo = (
        f"{dataset.versao_dataset} · {len(casos)} casos · {config.modelo} · "
        f"temperatura {TEMPERATURA} · {hoje:%d/%m/%Y}"
    )
    arquivos = exportar(
        resumos,
        resultados,
        args.saida,
        titulo="LLM puro × Multiagentes + RAG no golden dataset",
        subtitulo=subtitulo,
    )
    relatorio = {
        "gerado_em": agora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duracao_s": duracao_s,
        "parametros_comuns": parametros_comuns,
        "parametros_sistemas": {s: parametros_sistema[s] for s in sistemas},
        "resumos": resumos,
        "resultados": serializar_execucoes(
            execucoes,
            anteriores=anteriores,
            relatorio_anterior=anterior,
            git_commit_atual=commit_execucao,
        ),
    }
    (args.saida / "resultados.json").write_text(
        json.dumps(relatorio, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Arquivos em {args.saida}: {', '.join(a.name for a in arquivos)}, resultados.json"
    )

    if not args.sem_mlflow:
        registro = registrar_relatorio(
            relatorio, args.saida, experimento=args.experimento
        )
        print(
            f"MLflow: {registro.tracking_uri} | experimento {registro.experimento_id} | "
            f"run {registro.run_pai_id}"
        )

    erros = sum(r["erros_execucao"] or 0 for r in resumos.values())
    multi = resumos.get("multiagentes_rag")
    if multi is not None:
        estado = "ATINGIDA" if meta_atingida(multi) else "NÃO atingida"
        print(f"Meta do Multiagentes + RAG (100% críticos e citações): {estado}")
    return 0 if erros == 0 and (multi is None or meta_atingida(multi)) else 1


if __name__ == "__main__":
    sys.exit(main())
