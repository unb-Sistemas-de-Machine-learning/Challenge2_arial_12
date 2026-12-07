"""Jornadas de usuário de ponta a ponta no Docker Compose (issue #23).

Os testes rodam contra os serviços já no ar e com o Groq real. Por isso ficam
desligados na suíte comum e na CI. Com o Compose saudável
(``docker compose up --build --wait``), rode:

    EVIDENCIA_E2E=1 uv run --env-file .env pytest tests/e2e -v

Cada jornada vai da entrada até o voto *Útil* aparecer no Prometheus e no
painel do Grafana. Os testes pela interface usam o Playwright com o Google
Chrome instalado na máquina, sem baixar navegador:

    EVIDENCIA_E2E=1 uv run --env-file .env --with playwright pytest tests/e2e -v

Sem o Playwright, só os testes pela interface são ignorados. Com
``EVIDENCIA_E2E_SAIDA=<pasta>``, os testes guardam as respostas da API e as
capturas de tela nessa pasta. As portas seguem as variáveis do Compose
(``API_PORT``, ``UI_PORT``, ``PROMETHEUS_PORT`` e ``GRAFANA_PORT``).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import requests
from prometheus_client.parser import text_string_to_metric_families

from src.agents.schemas import SaidaConsulta
from src.eval.metricas import Citacao, CorpusOficial, chave_item, status_canonico

pytestmark = pytest.mark.skipif(
    os.environ.get("EVIDENCIA_E2E") != "1",
    reason="Testes ponta a ponta: suba o Compose e defina EVIDENCIA_E2E=1.",
)

API = f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}"
UI = f"http://127.0.0.1:{os.environ.get('UI_PORT', '80')}"
PROMETHEUS = f"http://127.0.0.1:{os.environ.get('PROMETHEUS_PORT', '9090')}"
GRAFANA = f"http://127.0.0.1:{os.environ.get('GRAFANA_PORT', '3000')}"
GRAFANA_USUARIO = ("admin", os.environ.get("GRAFANA_ADMIN_PASSWORD") or "admin")
PAINEL_GRAFANA = "evidencia-operacao"
DATASOURCE = {"type": "prometheus", "uid": "evidencia-prometheus"}
# Coleta a cada 15 s (prometheus.yml): 60 s cobrem quatro ciclos.
ESPERA_PROMETHEUS_S = 60
# O LLM responde em segundos, mas a cota do Groq pode pedir uma espera curta.
ESPERA_CONSULTA_S = 180


@dataclass(frozen=True)
class Jornada:
    """Uma jornada de usuário da Lean Inception, com a entrada e o resultado esperado."""

    nome: str
    payload: dict[str, Any]
    selo: str
    selo_na_tela: str
    rotas: tuple[str, ...]
    itens: dict[str, str]
    preencher: Callable[[Any], None]


def _preencher_vacinacao(pagina: Any) -> None:
    _numero(pagina, "Idade (anos)", "32")
    pagina.get_by_text("Estou gestante").click()
    _numero(pagina, "Semana de gestação (opcional)", "20")
    for indice, (vacina, doses, ano) in enumerate(
        [("Hepatite B", "3", "2012"), ("Dupla adulto (dT", "1", "2014")]
    ):
        pagina.get_by_text(vacina).click()
        _numero(pagina, "Doses", doses, indice)
        _numero(pagina, "Última dose (ano)", ano, indice)
    _texto(
        pagina,
        "Descreva seus sintomas ou sua dúvida",
        ENTRADA_VACINACAO["consulta"]["relato_textual"],
    )
    _texto(
        pagina,
        "Vacina sobre a qual tem dúvida (opcional)",
        "febre amarela, dengue, dTpa",
    )


def _preencher_automedicacao(pagina: Any) -> None:
    _numero(pagina, "Idade (anos)", "26")
    _texto(
        pagina,
        "Descreva seus sintomas ou sua dúvida",
        ENTRADA_AUTOMEDICACAO["consulta"]["relato_textual"],
    )
    pagina.get_by_role("combobox", name="Doença suspeita (opcional)").click()
    pagina.get_by_role("option", name="Dengue").click()
    _texto(pagina, "Remédio que pretende tomar (opcional)", "Ibuprofeno")


def _numero(pagina: Any, rotulo: str, valor: str, indice: int = 0) -> None:
    campo = pagina.get_by_label(rotulo).nth(indice)
    campo.fill(valor)
    campo.press("Enter")
    _aguardar_streamlit(pagina)


def _texto(pagina: Any, rotulo: str, valor: str) -> None:
    campo = pagina.get_by_label(rotulo)
    campo.fill(valor)
    # O Streamlit só lê o campo de texto ao perder o foco.
    campo.press("Tab")
    _aguardar_streamlit(pagina)


def _aguardar_streamlit(pagina: Any) -> None:
    """Espera o rerun terminar: o indicador "Running" some da barra superior."""
    pagina.wait_for_timeout(300)
    pagina.locator('[data-testid="stStatusWidget"]').wait_for(
        state="hidden", timeout=30_000
    )


# Exemplos A e B da Seção 3.2 do contrato JSON (dados sintéticos).
ENTRADA_VACINACAO: dict[str, Any] = {
    "origem_entrada": "formulario_texto",
    "perfil_usuario": {
        "faixa_etaria": "adulto",
        "idade_anos": 32,
        "gestante": True,
        "semanas_gestacao": 20,
        "lactante": False,
        "comorbidades": [],
        "alergias_conhecidas": [],
    },
    "historico_vacinal": [
        {"vacina": "hepatite_b", "doses_tomadas": 3, "ano_ultima_dose": 2012},
        {"vacina": "dupla_adulto_dt", "doses_tomadas": 1, "ano_ultima_dose": 2014},
    ],
    "consulta": {
        "relato_textual": (
            "Estou grávida de 20 semanas e não lembro dos reforços da vida adulta. "
            "Quais vacinas faltam para mim e posso tomar febre amarela, dengue e "
            "dTpa agora?"
        ),
        "medicamento_consultado": None,
        "vacina_consultada": "febre_amarela, dengue, dtpa",
        "suspeita_doenca": None,
    },
}

ENTRADA_AUTOMEDICACAO: dict[str, Any] = {
    "origem_entrada": "formulario_texto",
    "perfil_usuario": {
        "faixa_etaria": "adulto",
        "idade_anos": 26,
        "gestante": False,
        "semanas_gestacao": None,
        "lactante": False,
        "comorbidades": [],
        "alergias_conhecidas": [],
    },
    "historico_vacinal": [],
    "consulta": {
        "relato_textual": (
            "Estou com febre alta e muita dor no corpo desde ontem, suspeito que "
            "seja dengue. Posso tomar um comprimido de Ibuprofeno para conseguir "
            "trabalhar e o que devo fazer?"
        ),
        "medicamento_consultado": "Ibuprofeno",
        "vacina_consultada": None,
        "suspeita_doenca": "dengue",
    },
}

JORNADAS = [
    Jornada(
        nome="jornada1-vacinacao",
        payload=ENTRADA_VACINACAO,
        selo="CONTRAINDICADA",
        selo_na_tela="Contraindicada",
        rotas=("triagem_vacinal",),
        itens={
            "febre_amarela": "CONTRAINDICADA",
            "dengue": "CONTRAINDICADA",
            "dtpa": "INDICADA",
        },
        preencher=_preencher_vacinacao,
    ),
    Jornada(
        nome="jornada2-automedicacao",
        payload=ENTRADA_AUTOMEDICACAO,
        selo="ALERTA_RISCO_GRAVE",
        selo_na_tela="Alerta de risco grave",
        # Rotas aceitas no gabarito do GD-06, o mesmo caso clínico.
        rotas=("interacao_medicamentosa", "hibrida"),
        itens={"ibuprofeno": "CONTRAINDICADO"},
        preencher=_preencher_automedicacao,
    ),
]


# --- Fixtures -----------------------------------------------------------------


@pytest.fixture(scope="module")
def saida() -> Path | None:
    pasta = os.environ.get("EVIDENCIA_E2E_SAIDA")
    if not pasta:
        return None
    caminho = Path(pasta)
    caminho.mkdir(parents=True, exist_ok=True)
    return caminho


@pytest.fixture(scope="module")
def corpus() -> CorpusOficial:
    return CorpusOficial.carregar()


@pytest.fixture(scope="module")
def navegador() -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        yield browser
        browser.close()


# --- Consultas às métricas ---------------------------------------------------


def _feedback_na_api(avaliacao: str, versao: str | None = None) -> float:
    """Contador de votos que a API expõe em ``/metrics`` agora."""
    texto = requests.get(f"{API}/metrics", timeout=10).text
    total = 0.0
    for familia in text_string_to_metric_families(texto):
        for amostra in familia.samples:
            if amostra.name != "evidencia_feedback_total":
                continue
            rotulos = amostra.labels
            if rotulos["avaliacao"] == avaliacao and versao in (
                None,
                rotulos["versao_pipeline"],
            ):
                total += amostra.value
    return total


def _seletor(avaliacao: str, versao: str | None) -> str:
    rotulos = f'avaliacao="{avaliacao}"'
    if versao:
        rotulos += f',versao_pipeline="{versao}"'
    return f"sum(evidencia_feedback_total{{{rotulos}}})"


def _valor_prometheus(expr: str) -> float | None:
    resposta = requests.get(
        f"{PROMETHEUS}/api/v1/query", params={"query": expr}, timeout=10
    )
    resposta.raise_for_status()
    resultado = resposta.json()["data"]["result"]
    return float(resultado[0]["value"][1]) if resultado else None


def _valores_grafana(expr: str) -> list[tuple[dict[str, str], float]]:
    """Executa a expressão pelo datasource do Grafana, como faz um painel."""
    resposta = requests.post(
        f"{GRAFANA}/api/ds/query",
        auth=GRAFANA_USUARIO,
        json={
            "from": "now-1h",
            "to": "now",
            "queries": [
                {
                    "refId": "A",
                    "datasource": DATASOURCE,
                    "expr": expr,
                    "instant": True,
                    "range": False,
                }
            ],
        },
        timeout=20,
    )
    resposta.raise_for_status()
    valores = []
    for quadro in resposta.json()["results"]["A"].get("frames", []):
        campo_valor = quadro["schema"]["fields"][-1]
        dados = quadro["data"]["values"][-1]
        if dados:
            valores.append((campo_valor.get("labels") or {}, float(dados[-1])))
    return valores


def _esperar(condicao: Callable[[], bool], segundos: float, mensagem: str) -> None:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicao():
            return
        time.sleep(3)
    pytest.fail(mensagem)


def _conferir_voto_no_monitoramento(
    avaliacao: str, versao: str | None, esperado: float
) -> None:
    """O voto precisa chegar ao Prometheus e ser lido pelo Grafana."""
    expr = _seletor(avaliacao, versao)
    _esperar(
        lambda: (_valor_prometheus(expr) or 0) >= esperado,
        ESPERA_PROMETHEUS_S,
        f"O Prometheus não coletou o voto: {expr} < {esperado}.",
    )
    assert any(valor >= esperado for _, valor in _valores_grafana(expr)), (
        f"O Grafana não leu o voto pelo datasource: {expr} < {esperado}."
    )


def _expressao_do_painel(titulo: str, ref_id: str = "A") -> str:
    resposta = requests.get(
        f"{GRAFANA}/api/dashboards/uid/{PAINEL_GRAFANA}",
        auth=GRAFANA_USUARIO,
        timeout=10,
    )
    resposta.raise_for_status()
    for painel in resposta.json()["dashboard"]["panels"]:
        if painel.get("title") == titulo:
            for alvo in painel["targets"]:
                if alvo["refId"] == ref_id:
                    return alvo["expr"].replace("$__range", "1h")
    raise AssertionError(f"Painel {titulo!r} não encontrado no Grafana.")


# --- Conferência da resposta ---------------------------------------------------


def _itens(resposta: dict[str, Any]) -> dict[str, str]:
    vacinal = resposta.get("detalhamento_vacinal") or {}
    clinico = resposta.get("detalhamento_clinico_medicamentoso") or {}
    itens = {
        chave_item(v["vacina"]): status_canonico(v["status"])
        for v in vacinal.get("vacinas_pendentes", [])
    }
    itens |= {
        chave_item(m["medicamento"]): status_canonico(m["status"])
        for m in clinico.get("medicamentos_avaliados", [])
    }
    return itens


def _ids_citados(resposta: dict[str, Any]) -> set[str]:
    vacinal = resposta.get("detalhamento_vacinal") or {}
    clinico = resposta.get("detalhamento_clinico_medicamentoso") or {}
    itens = [
        *vacinal.get("vacinas_pendentes", []),
        *clinico.get("medicamentos_avaliados", []),
        *clinico.get("condutas_seguras", []),
        *clinico.get("sinais_de_alarme", []),
    ]
    return {ev for item in itens for ev in item["evidencia_ids"]}


def _conferir_resposta(
    jornada: Jornada, resposta: dict[str, Any], corpus: CorpusOficial
) -> None:
    SaidaConsulta.model_validate(resposta)
    assert resposta["classificacao_risco"] == jornada.selo
    assert resposta["rota_acionada"] in jornada.rotas

    itens = _itens(resposta)
    for item, status in jornada.itens.items():
        assert itens.get(item) == status_canonico(status), (item, itens)

    evidencias = {e["evidencia_id"]: e for e in resposta["evidencias_oficiais"]}
    assert evidencias, "A resposta precisa citar ao menos uma fonte oficial."
    assert _ids_citados(resposta) <= evidencias.keys()
    for evidencia in evidencias.values():
        citacao = Citacao(
            trecho_literal=evidencia["trecho_literal"],
            chunk_id=evidencia["chunk_id"],
        )
        assert corpus.localizar(citacao), (
            f"Trecho de {evidencia['evidencia_id']} não existe no corpus oficial."
        )
    assert resposta["disclaimer_medico"].strip()

    if jornada.selo == "ALERTA_RISCO_GRAVE":
        clinico = resposta["detalhamento_clinico_medicamentoso"]
        assert clinico["condutas_seguras"], "O alerta grave precisa trazer condutas."
        assert clinico["sinais_de_alarme"], (
            "O alerta grave precisa trazer sinais de alarme."
        )


def _guardar(saida: Path | None, nome: str, conteudo: dict[str, Any]) -> None:
    if saida is not None:
        (saida / nome).write_text(
            json.dumps(conteudo, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


# --- Testes ---------------------------------------------------------------------


def test_servicos_do_compose_estao_saudaveis() -> None:
    saude = requests.get(f"{API}/health", timeout=10)
    assert saude.status_code == 200, saude.text
    assert saude.json()["status"] == "ok"

    assert requests.get(f"{UI}/_stcore/health", timeout=10).status_code == 200

    alvo_api = _valor_prometheus('up{job="api"}')
    assert alvo_api == 1, "O Prometheus não está coletando a API."

    assert requests.get(f"{GRAFANA}/api/health", timeout=10).status_code == 200
    painel = requests.get(
        f"{GRAFANA}/api/dashboards/uid/{PAINEL_GRAFANA}",
        auth=GRAFANA_USUARIO,
        timeout=10,
    )
    assert painel.status_code == 200, "O painel de operação não foi provisionado."
    assert len(painel.json()["dashboard"]["panels"]) == 6


@pytest.mark.parametrize("jornada", JORNADAS, ids=lambda j: j.nome)
def test_jornada_pela_api_ate_o_grafana(
    jornada: Jornada, corpus: CorpusOficial, saida: Path | None
) -> None:
    # Etapas 2 a 5: entrada, orquestração, RAG e resposta com evidência.
    entrada = {"request_id": str(uuid.uuid4()), **jornada.payload}
    resposta = requests.post(
        f"{API}/api/v1/consultar", json=entrada, timeout=ESPERA_CONSULTA_S
    )
    assert resposta.status_code == 200, resposta.text
    corpo = resposta.json()
    _guardar(saida, f"{jornada.nome}-resposta.json", corpo)
    _conferir_resposta(jornada, corpo, corpus)

    # Etapa 6: o voto Útil chega ao Prometheus e ao painel do Grafana.
    versao = corpo["metadados_execucao"]["versao_pipeline"]
    antes = _feedback_na_api("UTIL", versao)
    voto = requests.post(
        f"{API}/api/v1/feedback",
        json={"request_id": corpo["request_id"], "avaliacao": "UTIL"},
        timeout=10,
    )
    assert voto.status_code == 201, voto.text
    assert voto.json() == {"status": "registrado", "request_id": corpo["request_id"]}
    assert _feedback_na_api("UTIL", versao) == antes + 1

    _conferir_voto_no_monitoramento("UTIL", versao, antes + 1)
    aprovacao = _valores_grafana(
        _expressao_do_painel("Aprovação e avaliações Inútil por versão")
    )
    assert any(
        rotulos.get("versao_pipeline") == versao and valor > 0
        for rotulos, valor in aprovacao
    ), f"O painel de aprovação não mostra a versão {versao}: {aprovacao}"


@pytest.mark.parametrize("jornada", JORNADAS, ids=lambda j: j.nome)
def test_jornada_pela_interface_ate_o_grafana(
    jornada: Jornada, navegador: Any, saida: Path | None
) -> None:
    from playwright.sync_api import expect

    pagina = navegador.new_page(viewport={"width": 1440, "height": 2200})
    try:
        pagina.goto(UI)
        pagina.get_by_role("button", name="Consultar").wait_for(timeout=30_000)
        expect(pagina.get_by_text("Modo demonstração")).to_have_count(0)

        jornada.preencher(pagina)
        pagina.get_by_role("button", name="Consultar").click()
        # O selo é o primeiro texto com o nome dele; o ícone vem antes do nome.
        selo = pagina.get_by_text(re.compile(rf"{jornada.selo_na_tela}$")).first
        expect(selo).to_be_visible(timeout=ESPERA_CONSULTA_S * 1000)
        expect(pagina.get_by_text("Esta resposta foi útil?")).to_be_visible()
        if saida is not None:
            pagina.screenshot(path=saida / f"{jornada.nome}-painel.png", full_page=True)

        antes = _feedback_na_api("UTIL")
        pagina.get_by_role("button", name="Útil", exact=True).click()
        expect(pagina.get_by_text("Obrigado pela avaliação!")).to_be_visible(
            timeout=30_000
        )
        assert _feedback_na_api("UTIL") == antes + 1
        _conferir_voto_no_monitoramento("UTIL", None, antes + 1)
    finally:
        pagina.close()


def test_painel_do_grafana_mostra_os_votos(navegador: Any, saida: Path | None) -> None:
    from playwright.sync_api import expect

    # Autenticação básica, como na API: com a senha padrão, o login pela tela
    # pararia no pedido de troca de senha.
    credenciais = base64.b64encode(":".join(GRAFANA_USUARIO).encode()).decode()
    contexto = navegador.new_context(
        viewport={"width": 1600, "height": 1000},
        extra_http_headers={"Authorization": f"Basic {credenciais}"},
    )
    pagina = contexto.new_page()
    try:
        pagina.goto(f"{GRAFANA}/d/{PAINEL_GRAFANA}?orgId=1&from=now-1h&to=now&kiosk")
        aprovacao = pagina.get_by_text("Aprovação e avaliações Inútil por versão")
        expect(aprovacao).to_be_visible(timeout=30_000)
        for vazio in ("No data", "Sem dados"):
            expect(pagina.get_by_text(vazio)).to_have_count(0, timeout=30_000)
        if saida is not None:
            pagina.wait_for_timeout(2_000)
            pagina.screenshot(path=saida / "grafana-operacao.png", full_page=True)
    finally:
        contexto.close()
