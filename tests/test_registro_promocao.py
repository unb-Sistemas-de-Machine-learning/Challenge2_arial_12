import copy
import json

import pytest

from src.registro.pacote import configuracao_atual
from src.registro.promocao import (
    ALIAS_PRODUCAO,
    NOME_MODELO,
    RESULTADOS_PADRAO,
    SISTEMA,
    STAGE_PRODUCAO,
    ErroPromocao,
    main,
    promover,
    verificar,
)

HASH_ALTERNATIVO = "0" * 64


@pytest.fixture(autouse=True)
def ambiente_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    for variavel in (
        "EVIDENCIA_LLM_MODELO",
        "EVIDENCIA_LLM_BASE_URL",
        "EVIDENCIA_LLM_MODO_JSON",
        "EVIDENCIA_RAG_THRESHOLD",
        "GROQ_API_KEY",
        "EVIDENCIA_LLM_API_KEY",
    ):
        monkeypatch.delenv(variavel, raising=False)


@pytest.fixture
def relatorio() -> dict:
    return json.loads(RESULTADOS_PADRAO.read_text(encoding="utf-8"))


@pytest.fixture
def uri(tmp_path, monkeypatch: pytest.MonkeyPatch) -> str:
    uri = f"sqlite:///{tmp_path / 'mlflow' / 'mlflow.db'}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    return uri


def _rodada_alternativa(relatorio: dict) -> tuple[dict, dict]:
    """Outra rodada aprovada, com outro índice: simula uma versão nova."""
    outra = copy.deepcopy(relatorio)
    outra["gerado_em"] = "2026-12-05T10:00:00Z"
    outra["parametros_sistemas"][SISTEMA]["hash_indice"] = HASH_ALTERNATIVO
    return outra, {**configuracao_atual(), "hash_indice": HASH_ALTERNATIVO}


def test_promove_a_rodada_oficial_com_linhagem_ate_o_benchmark(relatorio, uri) -> None:
    import mlflow
    from mlflow import MlflowClient

    # O servidor ainda não tem a rodada da #18: a promoção a importa.
    producao = promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)

    cliente = MlflowClient(uri)
    versao = cliente.get_model_version(NOME_MODELO, producao.versao)
    assert producao.nova
    assert versao.current_stage == STAGE_PRODUCAO
    alias = cliente.get_model_version_by_alias(NOME_MODELO, ALIAS_PRODUCAO)
    assert str(alias.version) == producao.versao

    # Linhagem: a versão nasce no run multiagentes_rag da rodada oficial.
    run = cliente.get_run(versao.run_id)
    assert run.data.tags["sistema"] == SISTEMA
    assert run.data.tags["gerado_em"] == relatorio["gerado_em"]
    assert run.data.metrics["acerto_casos_criticos"] == 1.0
    assert run.data.params["hash_indice"] == versao.tags["hash_indice"]
    pai = cliente.get_run(run.data.tags["mlflow.parentRunId"])
    assert versao.tags["benchmark_rodada"] == pai.info.run_name
    assert pai.info.run_name == "benchmark-golden-v3.0.0-20261204-064305"
    assert versao.tags["metrica_meta_atingida"] == "1.0"
    for chave in ("versao_prompt", "versao_pipeline", "top_k", "hash_prompts"):
        assert versao.tags[chave] == str(configuracao_atual()[chave])

    modelo = mlflow.pyfunc.load_model(f"models:/{NOME_MODELO}@{ALIAS_PRODUCAO}")
    assert modelo.predict([])[0]["hash_indice"] == versao.tags["hash_indice"]


def test_promover_de_novo_nao_duplica_a_versao(relatorio, uri) -> None:
    from mlflow import MlflowClient

    primeira = promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)
    segunda = promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)

    assert not segunda.nova
    assert segunda.versao == primeira.versao
    assert segunda.run_id == primeira.run_id
    cliente = MlflowClient(uri)
    assert len(cliente.search_model_versions(f"name = '{NOME_MODELO}'")) == 1
    benchmark = cliente.get_experiment_by_name("evidencia-saude-benchmark")
    assert len(cliente.search_runs([benchmark.experiment_id])) == 3


def test_nova_versao_arquiva_a_anterior_e_a_antiga_pode_voltar(relatorio, uri) -> None:
    from mlflow import MlflowClient

    cliente = MlflowClient(uri)
    v1 = promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)
    outra, configuracao = _rodada_alternativa(relatorio)
    v2 = promover(
        outra, RESULTADOS_PADRAO.parent, configuracao=configuracao, tracking_uri=uri
    )

    assert v2.versao != v1.versao and v2.run_id != v1.run_id
    assert cliente.get_model_version(NOME_MODELO, v1.versao).current_stage == (
        "Archived"
    )
    assert str(
        cliente.get_model_version_by_alias(NOME_MODELO, "production").version
    ) == (v2.versao)

    # Rollback: promover o pacote antigo reativa a mesma versão.
    de_volta = promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)
    assert de_volta.versao == v1.versao and not de_volta.nova
    assert cliente.get_model_version(NOME_MODELO, v2.versao).current_stage == (
        "Archived"
    )


def test_recusa_rodada_sem_100_por_cento_nos_casos_criticos(relatorio, uri) -> None:
    relatorio["resumos"][SISTEMA]["acerto_casos_criticos"] = 0.889

    with pytest.raises(ErroPromocao, match="não atingiu 100%"):
        promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)


def test_recusa_configuracao_diferente_da_avaliada(relatorio, uri) -> None:
    configuracao = {**configuracao_atual(), "top_k": 8, "versao_prompt": "v9"}

    with pytest.raises(ErroPromocao, match="top_k") as erro:
        promover(
            relatorio,
            RESULTADOS_PADRAO.parent,
            configuracao=configuracao,
            tracking_uri=uri,
        )
    assert "versao_prompt" in str(erro.value)


def test_verificar_compara_producao_com_codigo_e_api(relatorio, uri) -> None:
    promover(relatorio, RESULTADOS_PADRAO.parent, tracking_uri=uri)
    configuracao = configuracao_atual()
    saude = {"status": "ok", "versoes": dict(configuracao)}

    versao, problemas = verificar(saude_api=saude, tracking_uri=uri)
    assert versao.current_stage == STAGE_PRODUCAO
    assert problemas == []

    saude["versoes"]["hash_indice"] = HASH_ALTERNATIVO
    alterada = {**configuracao, "hash_prompts": "outro"}
    _, problemas = verificar(configuracao=alterada, saude_api=saude, tracking_uri=uri)
    assert problemas == ["código: hash_prompts", "API: hash_indice"]


def test_verificar_sem_versao_em_producao_falha(uri) -> None:
    with pytest.raises(ErroPromocao, match="Nenhuma versão"):
        verificar(tracking_uri=uri)


def test_cli_promove_e_verifica(uri, capsys) -> None:
    assert main(["verificar"]) == 1
    assert main(["promover"]) == 0
    assert main(["verificar"]) == 0
    saida = capsys.readouterr().out
    assert "(nova versão) em Production" in saida
    assert "Produção confere com a versão registrada." in saida
