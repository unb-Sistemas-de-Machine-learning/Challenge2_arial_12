"""Regressões de retomada, origem dos resultados e portabilidade do MLflow."""

import json
from types import SimpleNamespace

import pytest

from src.agents.llm import TEMPERATURA, ConfigLLM
from src.eval import benchmark, rastreamento


@pytest.mark.parametrize(
    ("campo", "valor_anterior"),
    [
        ("provedor_llm", "https://outro-provedor.example/v1"),
        ("modo_json", "json_object"),
        ("temperatura", 0.5),
        ("modelo_llm", "outro-modelo"),
        ("versao_dataset", "golden-antigo"),
        ("data_referencia", "2026-12-02"),
    ],
)
def test_retomada_rejeita_configuracao_diferente(
    campo, valor_anterior, golden, corpus, tmp_path, monkeypatch, capsys
):
    config = ConfigLLM(api_key="chave-ficticia")
    monkeypatch.setattr(benchmark.ConfigLLM, "do_ambiente", lambda: config)
    monkeypatch.setattr(benchmark.CorpusOficial, "carregar", lambda: corpus)
    monkeypatch.setattr(
        benchmark,
        "executar_benchmark",
        lambda *a, **kw: pytest.fail("Não deve executar nem reaproveitar casos"),
    )
    comuns = {
        "versao_dataset": golden.versao_dataset,
        "modelo_llm": config.modelo,
        "provedor_llm": config.base_url,
        "modo_json": config.modo_json,
        "temperatura": TEMPERATURA,
        "data_referencia": "2026-12-03",
    }
    comuns[campo] = valor_anterior
    caminho = tmp_path / "anterior.json"
    caminho.write_text(json.dumps({"parametros_comuns": comuns}))
    with pytest.raises(SystemExit) as erro:
        benchmark.main(
            [
                "--sistemas",
                "llm_puro",
                "--retomar",
                str(caminho),
                "--data-referencia",
                "2026-12-03",
                "--sem-mlflow",
            ]
        )
    assert erro.value.code == 2
    assert campo in capsys.readouterr().err


def test_sqlite_relativo_guarda_artefatos_na_pasta_configurada(tmp_path, monkeypatch):
    from mlflow.tracking import MlflowClient

    monkeypatch.chdir(tmp_path)
    registro = rastreamento.registrar_benchmark(
        nome_run="caminho-relativo",
        parametros_comuns={},
        sistemas={},
        tracking_uri="sqlite:///dados-experimento/banco.db",
        experimento="experimento-relativo",
    )
    cliente = MlflowClient(registro.tracking_uri)
    experimento = cliente.get_experiment(registro.experimento_id)
    assert (tmp_path / "dados-experimento/banco.db").is_file()
    assert (
        experimento.artifact_location
        == (tmp_path / "dados-experimento/artifacts").as_uri()
    )


@pytest.mark.parametrize("origem", ["commit-usado-pelo-pedro", None])
def test_importacao_preserva_origem_ou_assume_desconhecida(
    origem, tmp_path, monkeypatch
):
    from mlflow.tracking import MlflowClient

    monkeypatch.setattr(rastreamento, "revisao_codigo", lambda: "commit-do-importador")
    registro = {"id": "GD-17"}
    if origem is not None:
        registro["git_commit_execucao"] = origem
    relatorio = {
        "gerado_em": "2026-12-04T06:43:05Z",
        "parametros_comuns": {"versao_dataset": "golden-teste"},
        "parametros_sistemas": {"llm_puro": {}},
        "resumos": {"llm_puro": {"casos": 1}},
        "resultados": {"llm_puro": [registro]},
    }
    artefatos = tmp_path / "entrada"
    artefatos.mkdir()
    resultado = benchmark.registrar_relatorio(
        relatorio,
        artefatos,
        tracking_uri=f"sqlite:///{tmp_path / 'registro.db'}",
    )
    cliente = MlflowClient(resultado.tracking_uri)
    for run_id in [resultado.run_pai_id, *resultado.runs_sistemas.values()]:
        tags = cliente.get_run(run_id).data.tags
        assert tags["git_commit"] == (origem or "desconhecido")
        assert tags["git_commit_execucao"] == (origem or "desconhecido")
        assert tags["git_commit_registro"] == "commit-do-importador"


@pytest.mark.parametrize("origem_antiga", ["commit-anterior", None])
def test_retomada_preserva_origem_por_caso(origem_antiga):
    from pathlib import Path

    oficial = json.loads(
        (
            Path(__file__).parents[2] / "docs/avaliacao/benchmark/resultados.json"
        ).read_text(encoding="utf-8")
    )
    registros = oficial["resultados"]["llm_puro"][:2]
    execucoes = {
        "llm_puro": [
            SimpleNamespace(
                resultado=benchmark.ResultadoCaso(
                    **{k: v for k, v in registro.items() if k != "saida_original"}
                ),
                saida_original=registro["saida_original"],
            )
            for registro in registros
        ]
    }
    anterior = dict(registros[0])
    if origem_antiga is not None:
        anterior["git_commit_execucao"] = origem_antiga
    serializados = benchmark.serializar_execucoes(
        execucoes,
        anteriores={"llm_puro": {anterior["id"]: execucoes["llm_puro"][0]}},
        relatorio_anterior={"resultados": {"llm_puro": [anterior]}},
        git_commit_atual="commit-da-execucao-nova",
    )
    primeiro, segundo = serializados["llm_puro"]
    assert primeiro["git_commit_execucao"] == (origem_antiga or "desconhecido")
    assert segundo["git_commit_execucao"] == "commit-da-execucao-nova"
    # Os valores da medição anterior não mudam na retomada.
    for chave, valor in registros[0].items():
        assert primeiro[chave] == valor


def test_importacao_indica_multiplas_revisoes_sem_escolher_a_atual(
    tmp_path, monkeypatch
):
    from mlflow.tracking import MlflowClient

    monkeypatch.setattr(rastreamento, "revisao_codigo", lambda: "commit-do-importador")
    relatorio = {
        "gerado_em": "2026-12-04T06:43:05Z",
        "parametros_comuns": {"versao_dataset": "golden-teste"},
        "parametros_sistemas": {"llm_puro": {}},
        "resumos": {"llm_puro": {"casos": 2}},
        "resultados": {
            "llm_puro": [
                {"id": "GD-17", "git_commit_execucao": "commit-antigo"},
                {"id": "GD-18", "git_commit_execucao": "commit-novo"},
            ]
        },
    }
    artefatos = tmp_path / "entrada"
    artefatos.mkdir()
    registro = benchmark.registrar_relatorio(
        relatorio,
        artefatos,
        tracking_uri=f"sqlite:///{tmp_path / 'registro.db'}",
    )
    tags = MlflowClient(registro.tracking_uri).get_run(registro.run_pai_id).data.tags
    assert tags["git_commit_execucao"] == "multiplas_revisoes"
    assert json.loads(tags["git_commits_execucao"]) == ["commit-antigo", "commit-novo"]


def test_retomada_compativel_nao_chama_llm_e_mantem_origem_desconhecida(
    corpus, tmp_path, monkeypatch
):
    from pathlib import Path

    caminho = Path(__file__).parents[2] / "docs/avaliacao/benchmark/resultados.json"
    conteudo_original = caminho.read_bytes()
    config = ConfigLLM(api_key="chave-ficticia")
    monkeypatch.setattr(benchmark.ConfigLLM, "do_ambiente", lambda: config)
    monkeypatch.setattr(benchmark.CorpusOficial, "carregar", lambda: corpus)
    monkeypatch.setattr(
        benchmark, "revisao_codigo", lambda: "commit-atual-nao-executou"
    )
    monkeypatch.setattr(
        benchmark.ClienteOpenAICompativel,
        "gerar_json",
        lambda *a, **kw: pytest.fail("Retomada completa não deve chamar o LLM"),
    )
    assert (
        benchmark.main(
            [
                "--sistemas",
                "llm_puro",
                "--retomar",
                str(caminho),
                "--sem-mlflow",
                "--saida",
                str(tmp_path / "saida"),
                "--pausa",
                "123",
            ]
        )
        == 0
    )
    resultado = json.loads((tmp_path / "saida/resultados.json").read_text())
    assert resultado["parametros_comuns"]["execucoes_reaproveitadas"] == 19
    assert resultado["parametros_comuns"]["data_referencia"] == "2026-12-03"
    assert {r["git_commit_execucao"] for r in resultado["resultados"]["llm_puro"]} == {
        "desconhecido"
    }
    assert caminho.read_bytes() == conteudo_original


def test_importacao_preserva_a_origem_de_cada_sistema(tmp_path, monkeypatch):
    from mlflow.tracking import MlflowClient

    monkeypatch.setattr(rastreamento, "revisao_codigo", lambda: "commit-do-importador")
    sistemas = {"llm_puro": "commit-baseline", "multiagentes_rag": "commit-rag"}
    relatorio = {
        "gerado_em": "2026-12-04T06:43:05Z",
        "parametros_comuns": {"versao_dataset": "golden-teste"},
        "parametros_sistemas": {s: {} for s in sistemas},
        "resumos": {s: {"casos": 1} for s in sistemas},
        "resultados": {
            s: [{"id": "GD-17", "git_commit_execucao": origem}]
            for s, origem in sistemas.items()
        },
    }
    artefatos = tmp_path / "entrada"
    artefatos.mkdir()
    registro = benchmark.registrar_relatorio(
        relatorio,
        artefatos,
        tracking_uri=f"sqlite:///{tmp_path / 'registro.db'}",
    )
    cliente = MlflowClient(registro.tracking_uri)
    assert cliente.get_run(registro.run_pai_id).data.tags["git_commit_execucao"] == (
        "multiplas_revisoes"
    )
    for sistema, origem in sistemas.items():
        tags = cliente.get_run(registro.runs_sistemas[sistema]).data.tags
        assert tags["git_commit_execucao"] == origem
        assert tags["git_commit_registro"] == "commit-do-importador"
