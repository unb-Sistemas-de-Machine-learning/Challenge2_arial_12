import json

import pytest

from src.registro.pacote import (
    AGENTES,
    CHAVES_AUDITADAS,
    carregar_manifesto,
    configuracao_atual,
    divergencias,
    hash_pacote,
    hash_prompts,
    montar_pacote,
)
from src.registro.promocao import RESULTADOS_PADRAO, SISTEMA


@pytest.fixture(autouse=True)
def ambiente_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    for variavel in (
        "EVIDENCIA_LLM_MODELO",
        "EVIDENCIA_LLM_BASE_URL",
        "EVIDENCIA_LLM_MODO_JSON",
        "EVIDENCIA_RAG_THRESHOLD",
    ):
        monkeypatch.delenv(variavel, raising=False)


def test_configuracao_de_producao_e_a_avaliada_no_benchmark() -> None:
    # A main vai para produção: se esta configuração mudar, o benchmark (#18)
    # precisa rodar de novo antes da promoção (ADR-001).
    relatorio = json.loads(RESULTADOS_PADRAO.read_text(encoding="utf-8"))
    avaliada = {
        **relatorio["parametros_comuns"],
        **relatorio["parametros_sistemas"][SISTEMA],
    }

    assert divergencias(configuracao_atual(), avaliada) == []


def test_configuracao_le_o_hash_do_manifesto_e_nao_exige_chave(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("EVIDENCIA_LLM_API_KEY", raising=False)
    monkeypatch.setenv("EVIDENCIA_RAG_THRESHOLD", "0.9")

    configuracao = configuracao_atual()

    assert configuracao["hash_indice"] == carregar_manifesto()["hash_indice"]
    assert configuracao["limiar_similaridade"] == 0.9
    assert set(CHAVES_AUDITADAS) <= set(configuracao)


def test_divergencias_compara_como_texto_do_mlflow() -> None:
    configuracao = {"top_k": 5, "limiar_similaridade": 0.85, "versao_prompt": "v1"}
    no_mlflow = {"top_k": "5", "limiar_similaridade": "0.85", "versao_prompt": "v2"}

    assert divergencias(configuracao, no_mlflow, configuracao) == ["versao_prompt"]


def test_pacote_tem_prompts_dos_3_agentes_manifesto_e_configuracao(tmp_path) -> None:
    manifesto = carregar_manifesto()
    configuracao = configuracao_atual(manifesto)

    pacote = montar_pacote(tmp_path / "pacote", configuracao, manifesto)

    assert len(AGENTES) == 3
    for agente in AGENTES:
        for arquivo in ("sistema.md", "usuario.md", "schema_saida.json"):
            assert (pacote / "prompts" / agente / arquivo).is_file()
    indice = pacote / "indice" / f"{manifesto['versao_corpus']}.json"
    assert json.loads(indice.read_text(encoding="utf-8")) == manifesto
    gravada = json.loads((pacote / "configuracao.json").read_text(encoding="utf-8"))
    assert gravada == configuracao
    assert gravada["hash_prompts"] == hash_prompts()


def test_hash_do_pacote_e_estavel_e_muda_com_a_configuracao(tmp_path) -> None:
    manifesto = carregar_manifesto()
    configuracao = configuracao_atual(manifesto)

    a = hash_pacote(montar_pacote(tmp_path / "a", configuracao, manifesto))
    b = hash_pacote(montar_pacote(tmp_path / "b", configuracao, manifesto))
    c = hash_pacote(
        montar_pacote(tmp_path / "c", {**configuracao, "top_k": 8}, manifesto)
    )

    assert a == b
    assert a != c
