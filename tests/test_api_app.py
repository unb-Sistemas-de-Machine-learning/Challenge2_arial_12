import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from src.agents.guardrails import resposta_abstinencia
from src.agents.prompts import VERSAO_PROMPTS
from src.agents.schemas import SaidaConsulta
from src.api import app as modulo_app
from src.api.app import criar_app
from src.rag.recuperacao import ErroIndiceIndisponivel
from src.ui import cliente
from tests.test_agents_estruturador_roteador import LLMFalso, LLMQueFalha
from tests.test_api_orquestrador import ROTA_MEDICAMENTOS

_GOLDEN = json.loads(
    (Path(__file__).parent / "eval" / "golden_dataset.json").read_text("utf-8")
)
ENTRADA_PEDRO = next(c for c in _GOLDEN["casos"] if c["id"] == "GD-06")["entrada"]

FEEDBACK = {
    "request_id": "2c8a4f90-1e33-4a9b-8f12-0d7c3e9a5b44",
    "avaliacao": "UTIL",
    "motivo_opcional": "clara_e_confiavel",
    "comentario_livre": "Texto fictício de teste.",
    "timestamp_feedback": "2026-11-19T20:36:15Z",
}


def _cliente(recuperador_oficial, llm) -> TestClient:
    return TestClient(criar_app(recuperador=recuperador_oficial, cliente_llm=llm))


def test_consulta_devolve_a_resposta_do_contrato(recuperador_oficial) -> None:
    with _cliente(recuperador_oficial, LLMFalso(ROTA_MEDICAMENTOS)) as api:
        resposta = api.post("/api/v1/consultar", json=ENTRADA_PEDRO)

    assert resposta.status_code == 200
    corpo = resposta.json()
    SaidaConsulta.model_validate(corpo)
    assert corpo["classificacao_risco"] == "ALERTA_RISCO_GRAVE"


def test_payload_invalido_usa_o_envelope_de_erro(recuperador_oficial) -> None:
    entrada = {
        **ENTRADA_PEDRO,
        "request_id": "9f3b1c2e-7b4d-4d62-a2c9-5a8b6f1e4c11",
        "perfil_usuario": {**ENTRADA_PEDRO["perfil_usuario"], "semanas_gestacao": 20},
    }
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        resposta = api.post("/api/v1/consultar", json=entrada)

    assert resposta.status_code == 422
    erro = resposta.json()["erro"]
    assert erro["codigo"] == "PAYLOAD_INVALIDO"
    assert erro["request_id"] == "9f3b1c2e-7b4d-4d62-a2c9-5a8b6f1e4c11"
    assert erro["mensagem"]
    assert any(d["campo"].startswith("perfil_usuario") for d in erro["detalhes"])


def test_llm_fora_do_ar_responde_503(recuperador_oficial) -> None:
    with _cliente(recuperador_oficial, LLMQueFalha()) as api:
        resposta = api.post("/api/v1/consultar", json=ENTRADA_PEDRO)

    assert resposta.status_code == 503
    assert resposta.json()["erro"]["codigo"] == "SERVICO_INDISPONIVEL"


def test_falha_inesperada_responde_500_sem_recomendacao(
    recuperador_oficial, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebra(*args, **kwargs):
        raise RuntimeError("falha fictícia")

    monkeypatch.setattr(modulo_app, "consultar", quebra)
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        resposta = api.post("/api/v1/consultar", json=ENTRADA_PEDRO)

    assert resposta.status_code == 500
    corpo = resposta.json()
    assert corpo["erro"]["codigo"] == "ERRO_INTERNO_PIPELINE"
    assert "classificacao_risco" not in corpo


def test_base_vetorial_indisponivel_degrada(monkeypatch: pytest.MonkeyPatch) -> None:
    def sem_base(*args, **kwargs):
        raise ErroIndiceIndisponivel("índice fictício ausente")

    monkeypatch.setattr(modulo_app, "Recuperador", sem_base)
    with TestClient(criar_app(cliente_llm=LLMFalso())) as api:
        saude = api.get("/health")
        consulta = api.post("/api/v1/consultar", json=ENTRADA_PEDRO)

    assert saude.status_code == 503
    assert saude.json()["status"] == "degraded"
    assert consulta.status_code == 503
    assert consulta.json()["erro"]["codigo"] == "SERVICO_INDISPONIVEL"


def test_health_ok_com_base_vetorial(recuperador_oficial) -> None:
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        resposta = api.get("/health")

    assert resposta.status_code == 200
    assert resposta.json()["status"] == "ok"


def test_health_informa_as_versoes_em_execucao(recuperador_oficial) -> None:
    recuperador_oficial.versao_indice = "corpus-v1.0.0"
    recuperador_oficial.hash_indice = "b6a9f440"
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        versoes = api.get("/health").json()["versoes"]

    # Mesmos nomes das tags da versão Production no Model Registry (#20).
    assert versoes["versao_prompt"] == VERSAO_PROMPTS
    assert versoes["top_k"] == 5
    assert versoes["versao_indice_rag"] == "corpus-v1.0.0"
    assert versoes["hash_indice"] == "b6a9f440"


def test_feedback_registrado(
    recuperador_oficial, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level("INFO"),
        _cliente(recuperador_oficial, LLMFalso(ROTA_MEDICAMENTOS)) as api,
    ):
        consulta = api.post(
            "/api/v1/consultar",
            json={**ENTRADA_PEDRO, "request_id": FEEDBACK["request_id"]},
        )
        assert consulta.status_code == 200
        versao = consulta.json()["metadados_execucao"]["versao_pipeline"]
        resposta = api.post("/api/v1/feedback", json=FEEDBACK)
        assert api.post("/api/v1/feedback", json=FEEDBACK).status_code == 201
        assert (
            api.post(
                "/api/v1/feedback", json={**FEEDBACK, "avaliacao": "INUTIL"}
            ).status_code
            == 409
        )
        metricas = api.get("/metrics").text

    assert resposta.status_code == 201
    assert resposta.json() == {
        "status": "registrado",
        "request_id": FEEDBACK["request_id"],
    }
    # O comentário livre pode ter dado pessoal e não vai para o log (LGPD).
    assert "Texto fictício de teste." not in caplog.text
    assert FEEDBACK["request_id"] not in metricas
    assert "Texto fictício de teste." not in metricas
    assert (
        f'evidencia_feedback_total{{avaliacao="UTIL",versao_pipeline="{versao}"}} 1.0'
        in metricas
    )


def test_feedback_para_resposta_desconhecida_nao_e_contado(recuperador_oficial) -> None:
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        resposta = api.post("/api/v1/feedback", json=FEEDBACK)
    assert resposta.status_code == 404
    assert resposta.json()["erro"]["codigo"] == "FEEDBACK_EXPIRADO"


def test_metricas_distinguem_abstencao_e_fora_de_escopo(
    recuperador_oficial, monkeypatch
) -> None:
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        for rota in ("evidencia_insuficiente", "fora_de_escopo"):
            resposta = resposta_abstinencia(FEEDBACK["request_id"], rota=rota)
            monkeypatch.setattr(
                modulo_app, "consultar", lambda *a, resposta=resposta, **k: resposta
            )
            assert api.post("/api/v1/consultar", json=ENTRADA_PEDRO).status_code == 200
        assert api.post("/api/v1/consultar", json={}).status_code == 422
        metricas = [
            s
            for f in text_string_to_metric_families(api.get("/metrics").text)
            for s in f.samples
        ]
    contagens = {
        s.labels["resultado"]: s.value
        for s in metricas
        if s.name == "evidencia_consultas_total" and s.value
    }
    assert contagens == {"abstencao": 1, "fora_de_escopo": 1}
    assert any(
        s.name == "evidencia_http_duracao_segundos_count"
        and s.labels == {"endpoint": "/api/v1/consultar", "status": "422"}
        and s.value == 1
        for s in metricas
    )


@pytest.mark.parametrize(
    "mudanca",
    [
        {"avaliacao": "TALVEZ"},
        {"motivo_opcional": "inventado"},
        {"comentario_livre": "x" * 501},
        {"request_id": ""},
    ],
)
def test_feedback_invalido_responde_422(recuperador_oficial, mudanca: dict) -> None:
    with _cliente(recuperador_oficial, LLMFalso()) as api:
        resposta = api.post("/api/v1/feedback", json={**FEEDBACK, **mudanca})

    assert resposta.status_code == 422
    assert resposta.json()["erro"]["codigo"] == "PAYLOAD_INVALIDO"


def test_a_tela_entende_o_erro_da_api(recuperador_oficial) -> None:
    with _cliente(recuperador_oficial, LLMQueFalha()) as api:
        resposta = api.post("/api/v1/consultar", json=ENTRADA_PEDRO)

    # A tela mostra a mensagem do envelope, e não um erro HTTP genérico.
    assert cliente._mensagem_de_erro(resposta) == modulo_app.MENSAGEM_INDISPONIVEL
