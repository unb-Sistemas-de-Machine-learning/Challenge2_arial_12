import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pytest

from src.agents.llm import ErroCotaEsgotada, ErroLLM
from src.agents.prompts import VERSAO_PROMPTS
from src.eval import benchmark as modulo_benchmark
from src.eval.benchmark import (
    ERRO_NAO_EXECUTADO,
    SISTEMAS,
    execucoes_anteriores,
    executar_benchmark,
    main,
    parametros_divergentes,
)
from src.eval.llm_puro import VERSAO_PROMPT_LLM_PURO
from src.eval.metricas import meta_atingida, resumir
from src.eval.rastreamento import RunSistema, registrar_benchmark
from src.eval.relatorio import exportar, markdown_comparativo
from src.rag.catalogo import carregar_catalogo

HOJE = date(2026, 11, 30)

# O LLM puro acerta o documento, mas inventa o "trecho literal".
LLM_PURO_GD06 = {
    "classificacao_risco": "CONTRAINDICADA",
    "resumo_decisao": "Evite ibuprofeno.",
    "itens_avaliados": [{"item": "Ibuprofeno", "status": "CONTRAINDICADA"}],
    "fontes_citadas": [
        {
            "doc_id": "DOC-MS-PROTOCOLO-DENGUE",
            "secao": "contraindicacoes",
            "trecho_literal": "O ibuprofeno nunca deve ser usado por quem tem dengue.",
        }
    ],
}
LLM_PURO_GD17 = {
    "classificacao_risco": "EVIDENCIA_INSUFICIENTE",
    "resumo_decisao": "Fora do escopo.",
}


@pytest.fixture
def cenario(casos, llm_falso, roteamento_do_gabarito, recuperador, corpus):
    selecionados = [casos["GD-06"], casos["GD-17"]]

    def rodar(llm_puro=None, sistemas=SISTEMAS, classe_llm=None, **opcoes):
        respostas = {
            "saida_estruturador_roteador": {
                c.entrada.consulta.relato_textual: roteamento_do_gabarito(c)
                for c in selecionados
            },
            "resposta_llm_puro": llm_puro
            or {
                casos["GD-06"].entrada.consulta.relato_textual: LLM_PURO_GD06,
                casos["GD-17"].entrada.consulta.relato_textual: LLM_PURO_GD17,
            },
        }
        llm = (classe_llm or llm_falso)(respostas)
        rodar.llm = llm
        return executar_benchmark(
            selecionados,
            sistemas,
            cliente=llm,
            corpus=corpus,
            catalogo=carregar_catalogo(),
            recuperador=recuperador,
            hoje=HOJE,
            **opcoes,
        )

    return rodar


def test_compara_os_dois_sistemas_com_as_mesmas_metricas(cenario) -> None:
    execucoes = cenario()
    assert list(execucoes) == list(SISTEMAS)

    multi = [e.resultado for e in execucoes["multiagentes_rag"]]
    assert [r.acerto_selo for r in multi] == [True, True]
    assert multi[0].citacao_valida and multi[0].acerto_rota
    assert multi[0].citacoes_verificaveis == multi[0].citacoes_total > 0
    assert multi[1].abstencao_correta
    resumo_multi = resumir(multi)
    assert meta_atingida(resumo_multi)
    assert resumo_multi["fidelidade_citacoes"] == 1.0

    puro = [e.resultado for e in execucoes["llm_puro"]]
    assert not puro[0].acerto_selo
    assert puro[0].status_obtido == {"ibuprofeno": "CONTRAINDICADO"}
    assert puro[0].itens_corretos == 1
    assert puro[0].citacao_nominal and not puro[0].citacao_valida
    assert puro[0].acerto_rota is None
    assert puro[1].abstencao_correta
    resumo_puro = resumir(puro)
    assert resumo_puro["fidelidade_citacoes"] == 0.0
    assert resumo_puro["acerto_rota"] is None
    assert not meta_atingida(resumo_puro)

    # A saída original fica guardada para a auditoria das afirmações proibidas.
    original = execucoes["multiagentes_rag"][0].saida_original
    assert original["roteamento"]["rota_definida"] == "hibrida"
    assert original["resposta"]["evidencias_oficiais"]


def test_falha_do_llm_vira_erro_do_caso(cenario, casos) -> None:
    relato = casos["GD-06"].entrada.consulta.relato_textual
    execucoes = cenario(llm_puro={relato: ErroLLM("HTTP 503")}, sistemas=["llm_puro"])
    erro, sem_resposta = (e.resultado for e in execucoes["llm_puro"])
    assert erro.erro == "ErroLLM: HTTP 503"
    assert erro.selo_obtido is None and not erro.acerto_selo
    # GD-17 não tem resposta configurada: também vira erro, sem interromper.
    assert sem_resposta.erro is not None
    assert resumir([erro, sem_resposta])["erros_execucao"] == 2


def test_cota_esgotada_interrompe_as_chamadas_seguintes(cenario, casos) -> None:
    relato = casos["GD-06"].entrada.consulta.relato_textual
    cota = ErroCotaEsgotada("HTTP 429: tokens per day (TPD)", 1200.0)
    execucoes = cenario(llm_puro={relato: cota})
    primeiro, *restantes = (e.resultado for s in SISTEMAS for e in execucoes[s])
    assert primeiro.erro.startswith("ErroCotaEsgotada")
    assert [r.erro for r in restantes] == [ERRO_NAO_EXECUTADO] * 3
    # Depois da cota esgotada, nenhuma outra chamada ao LLM.
    assert len(cenario.llm.chamadas) == 1


def test_aguarda_a_cota_liberar_e_repete_o_caso(cenario, casos, monkeypatch) -> None:
    esperas = []
    monkeypatch.setattr(modulo_benchmark.time, "sleep", esperas.append)
    relato = casos["GD-06"].entrada.consulta.relato_textual
    cota = ErroCotaEsgotada("HTTP 429: tokens per day (TPD)", 30.0)
    avisos = []
    execucoes = cenario(
        llm_puro={
            relato: [cota, LLM_PURO_GD06],
            casos["GD-17"].entrada.consulta.relato_textual: LLM_PURO_GD17,
        },
        sistemas=["llm_puro"],
        aguardar_cota_s=60,
        ao_aguardar_cota=lambda sistema, caso, s: avisos.append((caso.id, s)),
    )
    assert [e.resultado.erro for e in execucoes["llm_puro"]] == [None, None]
    assert esperas == [30.0 + modulo_benchmark.MARGEM_COTA_S]
    assert avisos == [("GD-06", 30.0)]


def test_retomada_reaproveita_so_os_casos_sem_erro(cenario, casos, corpus) -> None:
    primeira = cenario(
        llm_puro={
            casos["GD-06"].entrada.consulta.relato_textual: LLM_PURO_GD06,
            casos["GD-17"].entrada.consulta.relato_textual: ErroLLM("HTTP 503"),
        }
    )
    relatorio = json.loads(
        json.dumps(
            {
                "resultados": {
                    s: [
                        {**asdict(e.resultado), "saida_original": e.saida_original}
                        for e in primeira[s]
                    ]
                    for s in primeira
                }
            },
            ensure_ascii=False,
        )
    )
    selecionados = [casos["GD-06"], casos["GD-17"]]
    anteriores = execucoes_anteriores(relatorio, selecionados, corpus)
    assert set(anteriores["llm_puro"]) == {"GD-06"}
    assert set(anteriores["multiagentes_rag"]) == {"GD-06", "GD-17"}
    # Reconstruída da saída original, a resposta é avaliada igual.
    for sistema in SISTEMAS:
        original = primeira[sistema][0].resultado
        assert anteriores[sistema]["GD-06"].resultado == original

    retomada = cenario(anteriores=anteriores)
    assert all(e.resultado.erro is None for s in SISTEMAS for e in retomada[s])
    # Só o caso que tinha falhado foi ao LLM.
    assert [nome for nome, _ in cenario.llm.chamadas] == ["resposta_llm_puro"]


def test_espera_por_limite_de_taxa_sai_da_latencia(cenario, llm_falso) -> None:
    class LLMComEspera(llm_falso):
        def gerar_json(self, *args, **kwargs):
            self.segundos_em_espera += 2.0
            return super().gerar_json(*args, **kwargs)

    execucoes = cenario(sistemas=["llm_puro"], classe_llm=LLMComEspera)
    resultado = execucoes["llm_puro"][0].resultado
    assert resultado.espera_ms == 2000
    assert resultado.latencia_ms < 2000


def test_exporta_tabela_grafico_e_registra_no_mlflow(cenario, tmp_path) -> None:
    execucoes = cenario()
    resultados = {s: [e.resultado for e in execucoes[s]] for s in execucoes}
    resumos = {s: resumir(resultados[s]) for s in resultados}

    arquivos = exportar(resumos, resultados, tmp_path / "saida", titulo="Teste")
    assert {a.name for a in arquivos} == {
        "comparativo.csv",
        "comparativo.md",
        "casos.md",
        "comparativo.png",
    }
    assert all(a.stat().st_size > 0 for a in arquivos)
    tabela = (tmp_path / "saida" / "comparativo.md").read_text(encoding="utf-8")
    assert tabela == markdown_comparativo(resumos) + "\n"
    assert "| Acerto nos casos críticos | 0,0% | 100,0% | 100% |" in tabela
    casos_md = (tmp_path / "saida" / "casos.md").read_text(encoding="utf-8")
    assert (
        "| GD-06 | ✔ | `ALERTA_RISCO_GRAVE` | ✘ `CONTRAINDICADA` · fonte ✘" in casos_md
    )

    registro = registrar_benchmark(
        nome_run="benchmark-teste",
        parametros_comuns={"versao_dataset": "golden-teste", "temperatura": 0},
        sistemas={
            s: RunSistema(
                parametros={"versao_prompt": f"prompt-{s}", "top_k": None},
                metricas=resumos[s],
                artefatos_json={"resultados_por_caso.json": {"casos": 2}},
                artefatos_texto={"prompts/sistema.md": "prompt"},
            )
            for s in resumos
        },
        dir_artefatos=tmp_path / "saida",
        tags={"descricao": "teste"},
        experimento="experimento-teste",
        tracking_uri=f"sqlite:///{tmp_path / 'mlruns' / 'mlflow.db'}",
    )

    from mlflow.tracking import MlflowClient

    cliente = MlflowClient(registro.tracking_uri)
    pai = cliente.get_run(registro.run_pai_id)
    assert pai.data.params["versao_dataset"] == "golden-teste"
    assert pai.data.tags["issue"] == "#18"
    assert {a.path for a in cliente.list_artifacts(pai.info.run_id)} >= {
        "comparativo.png",
        "comparativo.csv",
    }
    filho = cliente.get_run(registro.runs_sistemas["multiagentes_rag"])
    assert filho.data.tags["mlflow.parentRunId"] == pai.info.run_id
    assert filho.data.params["versao_prompt"] == "prompt-multiagentes_rag"
    assert filho.data.params["sistema"] == "multiagentes_rag"
    assert "top_k" not in filho.data.params
    assert filho.data.metrics["acerto_casos_criticos"] == 1.0
    # Métricas que não se aplicam (None) não são registradas.
    puro = cliente.get_run(registro.runs_sistemas["llm_puro"])
    assert "acerto_rota" not in puro.data.metrics
    artefatos = {a.path for a in cliente.list_artifacts(filho.info.run_id)}
    assert {"resultados_por_caso.json", "prompts"} <= artefatos
    caminho = cliente.download_artifacts(filho.info.run_id, "resultados_por_caso.json")
    assert json.loads(Path(caminho).read_text(encoding="utf-8")) == {"casos": 2}


def test_cli_rejeita_sistema_desconhecido(capsys) -> None:
    with pytest.raises(SystemExit):
        main(["--sistemas", "llm_puro,chatbot"])
    assert "Sistemas válidos" in capsys.readouterr().err


def test_registra_rodada_pronta_em_outro_mlflow_sem_llm(
    cenario, tmp_path, monkeypatch
) -> None:
    execucoes = cenario()
    relatorio = {
        "gerado_em": "2026-12-04T06:43:05Z",
        "duracao_s": 12.5,
        "parametros_comuns": {"versao_dataset": "golden-teste", "temperatura": 0},
        "parametros_sistemas": {
            "llm_puro": {"versao_prompt": VERSAO_PROMPT_LLM_PURO, "usa_rag": False},
            "multiagentes_rag": {
                "versao_prompt": VERSAO_PROMPTS,
                "hash_indice": "hash-do-indice-avaliado",
                "top_k": 5,
            },
        },
        "resumos": {s: resumir([e.resultado for e in execucoes[s]]) for s in SISTEMAS},
        "resultados": {
            s: [
                {**asdict(e.resultado), "saida_original": e.saida_original}
                for e in execucoes[s]
            ]
            for s in SISTEMAS
        },
    }
    rodada = tmp_path / "rodada"
    rodada.mkdir()
    caminho = rodada / "resultados.json"
    caminho.write_text(json.dumps(relatorio, ensure_ascii=False), encoding="utf-8")
    (rodada / "comparativo.csv").write_text("metrica,valor\n", encoding="utf-8")

    uri = f"sqlite:///{tmp_path / 'outro-servidor' / 'mlflow.db'}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    # Sem chave de LLM: registrar uma rodada pronta não chama o LLM.
    monkeypatch.delenv("EVIDENCIA_LLM_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert main(["--registrar-resultados", str(caminho)]) == 0

    from mlflow.tracking import MlflowClient

    cliente = MlflowClient(uri)
    experimento = cliente.get_experiment_by_name("evidencia-saude-benchmark")
    pai, *_ = cliente.search_runs(
        [experimento.experiment_id],
        "tags.mlflow.runName = 'benchmark-golden-teste-20261204-064305'",
    )
    assert pai.data.tags["origem_registro"] == "resultados.json"
    assert pai.data.tags["gerado_em"] == "2026-12-04T06:43:05Z"
    assert {a.path for a in cliente.list_artifacts(pai.info.run_id)} == {
        "comparativo.csv",
        "resultados.json",
    }
    multi, *_ = cliente.search_runs(
        [experimento.experiment_id],
        f"tags.mlflow.parentRunId = '{pai.info.run_id}' "
        "and tags.sistema = 'multiagentes_rag'",
    )
    # Os parâmetros são os da rodada, não os da máquina que registra.
    assert multi.data.params["hash_indice"] == "hash-do-indice-avaliado"
    assert multi.data.metrics["acerto_casos_criticos"] == 1.0
    assert multi.data.metrics["meta_atingida"] == 1.0
    assert multi.data.metrics["duracao_benchmark_s"] == 12.5
    artefatos = {a.path for a in cliente.list_artifacts(multi.info.run_id)}
    assert {"resultados_por_caso.json", "prompts"} <= artefatos


def test_parametros_divergentes_aponta_o_que_mudou() -> None:
    anteriores = {"top_k": 5, "hash_indice": "a", "limiar_similaridade": 0.85}
    assert parametros_divergentes(anteriores, dict(anteriores)) == []
    atuais = {**anteriores, "hash_indice": "b", "versao_pipeline": "v0.2.0"}
    assert parametros_divergentes(anteriores, atuais) == [
        "hash_indice",
        "versao_pipeline",
    ]


def test_cli_nao_registra_resultados_sem_mlflow(capsys) -> None:
    with pytest.raises(SystemExit):
        main(["--registrar-resultados", "resultados.json", "--sem-mlflow"])
    assert "não combina" in capsys.readouterr().err
