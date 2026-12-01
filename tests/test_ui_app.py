from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "src" / "ui" / "app.py")


SELOS_DOS_EXEMPLOS = {
    "INDICADA": "Indicada",
    "CONTRAINDICADA": "Contraindicada",
    "ALERTA_RISCO_GRAVE": "Alerta de risco grave",
    "ORIENTACAO_GERAL": "Orientação geral",
    "EVIDENCIA_INSUFICIENTE": "Evidência insuficiente",
}


def _abrir(monkeypatch: pytest.MonkeyPatch, previsualizacao: str | None) -> AppTest:
    monkeypatch.delenv("EVIDENCIA_API_URL", raising=False)
    if previsualizacao is None:
        monkeypatch.delenv("EVIDENCIA_PREVISUALIZACAO", raising=False)
    else:
        monkeypatch.setenv("EVIDENCIA_PREVISUALIZACAO", previsualizacao)
    app = AppTest.from_file(APP, default_timeout=30)
    app.run()
    assert not app.exception
    return app


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    return _abrir(monkeypatch, previsualizacao=None)


@pytest.fixture
def app_previsualizacao(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    return _abrir(monkeypatch, previsualizacao="1")


def _avisos_da_previsualizacao(app: AppTest) -> list[str]:
    return [aviso.value for aviso in app.warning if "texto fictício" in aviso.value]


def _textos_dos_quadros(app: AppTest) -> list[str]:
    quadros = [*app.success, *app.warning, *app.error, *app.info]
    return [quadro.value for quadro in quadros]


def test_tela_abre_sem_login_em_modo_demonstracao(app: AppTest) -> None:
    assert app.title[0].value == "EvidencIA Saúde"
    assert any("Modo demonstração" in info.value for info in app.info)


def test_envio_vazio_mostra_erro(app: AppTest) -> None:
    app.button[0].click().run()

    assert any("Descreva sua dúvida" in erro.value for erro in app.error)
    assert "resultado" not in app.session_state


def test_consulta_valida_mostra_resultado(app: AppTest) -> None:
    app.text_area(key="relato").input("Estou com febre alta, posso tomar ibuprofeno?")
    app.checkbox(key="vacina_dtpa").check().run()
    app.button[0].click().run()

    assert not app.exception
    assert not app.error
    assert "resultado" in app.session_state
    resposta, payload = app.session_state["resultado"]
    assert resposta["classificacao_risco"] == "EVIDENCIA_INSUFICIENTE"
    assert payload["historico_vacinal"] == [
        {"vacina": "dtpa", "doses_tomadas": 1, "ano_ultima_dose": None}
    ]


def test_gestante_mostra_campo_de_semanas(app: AppTest) -> None:
    quantidade_antes = len(app.number_input)
    app.toggle(key="gestante").set_value(True).run()
    assert len(app.number_input) == quantidade_antes + 1


@pytest.mark.parametrize("valor", [None, "0", "sim", ""])
def test_previsualizacao_desligada_nao_aparece(
    monkeypatch: pytest.MonkeyPatch, valor: str | None
) -> None:
    app = _abrir(monkeypatch, previsualizacao=valor)

    assert not _avisos_da_previsualizacao(app)
    assert not [s for s in app.selectbox if s.key == "previsualizacao_selo"]


def test_previsualizacao_ligada_mostra_aviso_de_texto_ficticio(
    app_previsualizacao: AppTest,
) -> None:
    assert _avisos_da_previsualizacao(app_previsualizacao)


@pytest.mark.parametrize("classificacao", list(SELOS_DOS_EXEMPLOS))
def test_previsualizacao_mostra_cada_selo(
    app_previsualizacao: AppTest, classificacao: str
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value(classificacao).run()

    assert not app.exception
    rotulo = SELOS_DOS_EXEMPLOS[classificacao]
    assert any(f"**{rotulo}**" in texto for texto in _textos_dos_quadros(app))
    assert _avisos_da_previsualizacao(app)


def test_consulta_continua_funcionando_com_previsualizacao_ligada(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert not app.exception
    resposta, _ = app.session_state["resultado"]
    assert resposta["classificacao_risco"] == "EVIDENCIA_INSUFICIENTE"
