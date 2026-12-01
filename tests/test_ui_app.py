import tomllib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

RAIZ = Path(__file__).resolve().parents[1]
APP = str(RAIZ / "src" / "ui" / "app.py")

# Nome e cor esperados da etiqueta de cada selo (issue #17).
SELOS_DOS_EXEMPLOS = {
    "INDICADA": ("Indicada", "green"),
    "CONTRAINDICADA": ("Contraindicada", "orange"),
    "ALERTA_RISCO_GRAVE": ("Alerta de risco grave", "red"),
    "ORIENTACAO_GERAL": ("Orientação geral", "blue"),
    "EVIDENCIA_INSUFICIENTE": ("Evidência insuficiente", "gray"),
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


def _etiquetas(app: AppTest) -> list[str]:
    """Etiquetas (st.badge) da tela, no formato ``:cor-badge[:icone: Nome]``."""
    return [m.value for m in app.markdown if "-badge[" in m.value]


def _tem_selo(app: AppTest, nome: str, cor: str) -> bool:
    return any(
        e.startswith(f":{cor}-badge[") and e.endswith(f" {nome}]")
        for e in _etiquetas(app)
    )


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
    nome, cor = SELOS_DOS_EXEMPLOS[classificacao]
    assert _tem_selo(app, nome, cor)
    assert _avisos_da_previsualizacao(app)


def test_orientacao_geral_e_evidencia_insuficiente_tem_cores_diferentes(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    cores = set()
    for classificacao in ("ORIENTACAO_GERAL", "EVIDENCIA_INSUFICIENTE"):
        app.selectbox(key="previsualizacao_selo").set_value(classificacao).run()
        nome, _ = SELOS_DOS_EXEMPLOS[classificacao]
        (etiqueta,) = [e for e in _etiquetas(app) if e.endswith(f" {nome}]")]
        cores.add(etiqueta.split("-badge[")[0])

    assert len(cores) == 2


def test_consulta_em_modo_demonstracao_mostra_selo_cinza(app: AppTest) -> None:
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert _tem_selo(app, "Evidência insuficiente", "gray")


def test_selo_fora_do_contrato_aparece_em_cinza_sem_quebrar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "src.ui.cliente.consultar",
        lambda payload: {
            "classificacao_risco": "VALOR_NOVO",
            "resumo_decisao": "Resumo fictício de teste.",
        },
    )
    app = _abrir(monkeypatch, previsualizacao=None)
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert not app.exception
    assert _tem_selo(app, "VALOR_NOVO", "gray")


def test_cor_principal_do_tema_nao_repete_cor_de_selo() -> None:
    config = tomllib.loads(
        (RAIZ / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    )
    # Uma seção por modo: `[theme] primaryColor` sozinho some com o modo escuro.
    assert "primaryColor" not in config["theme"]
    for modo in ("light", "dark"):
        cor_principal = config["theme"][modo]["primaryColor"].upper()
        # Cor padrão do Streamlit (vermelho), que confundiria com o alerta grave.
        assert cor_principal != "#FF4B4B"
        assert cor_principal == "#0F766E"


def test_consulta_continua_funcionando_com_previsualizacao_ligada(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert not app.exception
    resposta, _ = app.session_state["resultado"]
    assert resposta["classificacao_risco"] == "EVIDENCIA_INSUFICIENTE"
