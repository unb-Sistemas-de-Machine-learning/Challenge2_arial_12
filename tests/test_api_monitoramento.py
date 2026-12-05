from uuid import uuid4

from src.api.monitoramento import FeedbackTemporario, MetricasAPI


def test_feedback_expira_e_respeita_o_limite_da_fila():
    metricas = MetricasAPI(lambda: True, "v1")
    tempo = [0.0]
    votos = FeedbackTemporario(
        metricas.feedback, ttl=60, limite=1, agora=lambda: tempo[0]
    )
    antigo, recente = uuid4(), uuid4()
    votos.registrar_consulta(antigo, "v1")
    votos.registrar_consulta(recente, "v2")
    assert votos.votar(antigo, "UTIL") == 404
    assert votos.votar(recente, "UTIL") == 201
    assert (
        metricas.registry.get_sample_value(
            "evidencia_feedback_total", {"avaliacao": "UTIL", "versao_pipeline": "v2"}
        )
        == 1
    )
    tempo[0] = 60
    assert votos.votar(recente, "UTIL") == 404
