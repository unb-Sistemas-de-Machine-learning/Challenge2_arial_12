import tomllib
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src.agents.schemas import _CLASSIFICACAO_DO_STATUS
from src.api.app import criar_app
from src.ui.cliente import DISCLAIMER_PADRAO
from tests.test_agents_estruturador_roteador import LLMFalso
from tests.test_api_orquestrador import ROTA_MEDICAMENTOS

RAIZ = Path(__file__).resolve().parents[1]
APP = str(RAIZ / "src" / "ui" / "app.py")

# Nome e cor esperados da etiqueta de cada selo (issue #17).
SELOS_DOS_EXEMPLOS = {
    "INDICADA": ("Indicada", "green"),
    "CONTRAINDICADA": ("Contraindicada", "red"),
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
    assert all(botao.label not in {"Útil", "Inútil"} for botao in app.button)
    assert payload["historico_vacinal"] == [
        {"vacina": "dtpa", "doses_tomadas": 1, "ano_ultima_dose": None}
    ]


def test_voto_da_tela_chega_a_metrica_da_versao(
    app: AppTest, recuperador_oficial, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVIDENCIA_API_URL", "http://api:8000")
    with TestClient(criar_app(recuperador_oficial, LLMFalso(ROTA_MEDICAMENTOS))) as api:
        falhou = False

        def post(url, *, json, timeout):
            nonlocal falhou
            rota = url.removeprefix("http://api:8000")
            if rota.endswith("/feedback") and not falhou:
                falhou = True
                raise requests.Timeout()
            teste = api.post(rota, json=json)
            resposta = requests.Response()
            resposta.status_code = teste.status_code
            resposta._content = teste.content
            return resposta

        monkeypatch.setattr(requests, "post", post)
        app.text_area(key="relato").input(
            "Posso tomar ibuprofeno com suspeita de dengue?"
        )
        app.button[0].click().run()
        resposta, _ = app.session_state["resultado"]
        chave = f"inutil_{resposta['request_id']}"
        app.button(key=chave).click().run()
        assert any("Tente novamente" in erro.value for erro in app.error)
        assert "resultado" in app.session_state
        app.button(key=chave).click().run()
        assert any("Obrigado" in aviso.value for aviso in app.success)
        assert all(botao.label not in {"Útil", "Inútil"} for botao in app.button)
        versao = resposta["metadados_execucao"]["versao_pipeline"]
        assert (
            f'evidencia_feedback_total{{avaliacao="INUTIL",versao_pipeline="{versao}"}} 1.0'
            in api.get("/metrics").text
        )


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
    # O "_" aparece como veio (escapado), sem virar itálico.
    assert _tem_selo(app, "VALOR\\_NOVO", "gray")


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


# --- Recomendações em tópicos (subtask 4) ---

ICONES = {
    "Indicada": ":material/check_circle:",
    "Indicado": ":material/check_circle:",
    "Contraindicada": ":material/block:",
    "Contraindicado": ":material/block:",
    "Avaliar com médico": ":material/warning:",
    "Alerta de risco grave": ":material/emergency:",
    "Orientação geral": ":material/info:",
}


def _etiqueta(nome: str, cor: str) -> str:
    return f":{cor}-badge[{ICONES.get(nome, ':material/help:')} {nome}]"


# Etiquetas de cada exemplo, em ordem: o selo e depois o status de cada item.
ETIQUETAS_DOS_EXEMPLOS = {
    "INDICADA": [_etiqueta("Indicada", "green"), _etiqueta("Indicada", "green")],
    "CONTRAINDICADA": [
        _etiqueta("Contraindicada", "red"),
        _etiqueta("Indicada", "green"),
        _etiqueta("Contraindicada", "red"),
    ],
    "ALERTA_RISCO_GRAVE": [
        _etiqueta("Alerta de risco grave", "red"),
        _etiqueta("Avaliar com médico", "orange"),
        _etiqueta("Contraindicado", "red"),
        _etiqueta("Indicado", "green"),
    ],
    "ORIENTACAO_GERAL": [_etiqueta("Orientação geral", "blue")],
    "EVIDENCIA_INSUFICIENTE": [_etiqueta("Evidência insuficiente", "gray")],
}

# Títulos dos blocos que cada exemplo mostra.
BLOCOS_DOS_EXEMPLOS = {
    "INDICADA": ["#### Vacinas"],
    "CONTRAINDICADA": ["#### Vacinas"],
    "ALERTA_RISCO_GRAVE": ["#### Vacinas", "#### Remédios e condutas"],
    "ORIENTACAO_GERAL": ["#### Condutas"],
    "EVIDENCIA_INSUFICIENTE": [],
}

TITULOS_DOS_BLOCOS = (
    "#### Vacinas",
    "#### Remédio e condutas",
    "#### Remédios e condutas",
    "#### Condutas",
)


def _markdowns(app: AppTest) -> list[str]:
    return [m.value for m in app.markdown]


def _blocos(app: AppTest) -> list[str]:
    return [m for m in _markdowns(app) if m in TITULOS_DOS_BLOCOS]


def _consultar_com(monkeypatch: pytest.MonkeyPatch, resposta: dict) -> AppTest:
    """Faz uma consulta em que a API falsa devolve a resposta dada."""
    monkeypatch.setattr("src.ui.cliente.consultar", lambda payload: resposta)
    app = _abrir(monkeypatch, previsualizacao=None)
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()
    assert not app.exception
    return app


@pytest.mark.parametrize("classificacao", list(SELOS_DOS_EXEMPLOS))
def test_exemplo_mostra_os_blocos_e_o_status_de_cada_item(
    app_previsualizacao: AppTest, classificacao: str
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value(classificacao).run()

    assert not app.exception
    assert _etiquetas(app) == ETIQUETAS_DOS_EXEMPLOS[classificacao]
    assert _blocos(app) == BLOCOS_DOS_EXEMPLOS[classificacao]


def test_alerta_grave_mostra_vacina_remedio_condutas_e_fontes(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value("ALERTA_RISCO_GRAVE").run()
    textos = _markdowns(app)

    assert "**Vacina fictícia C**" in textos
    assert "**Medicamento fictício B**" in textos
    assert "**Medicamento fictício D**" in textos
    assert "**Contexto:** Condição fictícia de teste" in textos
    assert any("Justificativa fictícia de teste da vacina C." in t for t in textos)
    fontes = [c.value for c in app.caption if c.value.startswith("Fonte")]
    # Uma linha de fonte por item avaliado: a vacina e os dois remédios.
    assert fontes == ["Fonte: EV-01", "Fonte: EV-02", "Fonte: EV-03"]


def test_sinais_de_alarme_ficam_sob_titulo_proprio(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value("ALERTA_RISCO_GRAVE").run()
    textos = _markdowns(app)

    condutas = textos[textos.index("**O que fazer**") + 1]
    sinais = textos[textos.index("**Sinais de alarme**") + 1]
    # Cada tópico termina com a fonte que o sustenta.
    assert condutas == (
        "- Texto fictício de teste da conduta 1. (EV-02)\n"
        "- Texto fictício de teste da conduta 2. (EV-03)"
    )
    assert sinais == (
        "- Texto fictício de teste do sinal 1. (EV-02)\n"
        "- Texto fictício de teste do sinal 2. (EV-02)"
    )


def test_orientacao_geral_mostra_condutas_sem_sinais_de_alarme(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value("ORIENTACAO_GERAL").run()
    textos = _markdowns(app)

    assert "**O que fazer**" in textos
    assert "**Sinais de alarme**" not in textos


# Cor de cada status de item: alerta em vermelho, atenção em laranja.
COR_DO_STATUS = {
    "INDICADA": "green",
    "INDICADO": "green",
    "AVALIAR_COM_MEDICO": "orange",
    "CONTRAINDICADA": "red",
    "CONTRAINDICADO": "red",
}


def test_todo_status_do_contrato_tem_cor() -> None:
    assert set(COR_DO_STATUS) == set(_CLASSIFICACAO_DO_STATUS)


@pytest.mark.parametrize("status", list(_CLASSIFICACAO_DO_STATUS))
def test_cor_do_status_de_cada_item(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "detalhamento_vacinal": {
                "vacinas_pendentes": [
                    {
                        "vacina": "Vacina fictícia A",
                        "status": status,
                        "evidencia_ids": ["EV-01"],
                    }
                ]
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )

    item = _etiquetas(app)[1]
    assert item.startswith(f":{COR_DO_STATUS[status]}-badge[")


def test_status_fora_do_contrato_aparece_em_cinza(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "detalhamento_clinico_medicamentoso": {
                "medicamentos_avaliados": [
                    {
                        "medicamento": "Medicamento fictício A",
                        "status": "VALOR_NOVO",
                        "evidencia_ids": ["EV-01"],
                    }
                ],
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )

    assert _etiquetas(app)[1] == _etiqueta("VALOR\\_NOVO", "gray")


def test_evidencia_insuficiente_nunca_mostra_recomendacao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Guardrail: mesmo que a resposta traga detalhamento por engano.
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "EVIDENCIA_INSUFICIENTE",
            "detalhamento_vacinal": {"vacinas_em_dia": ["Vacina fictícia Z"]},
            "detalhamento_clinico_medicamentoso": {
                "condutas_seguras": [
                    {
                        "texto": "Texto fictício de teste da conduta 1.",
                        "evidencia_ids": ["EV-01"],
                    }
                ]
            },
        },
    )

    assert _blocos(app) == []


# Uma resposta para cada linha da tabela "tela que não quebra" (diagrama 4.6).
RESPOSTAS_INCOMPLETAS = {
    "detalhamentos_nulos": {
        "detalhamento_vacinal": None,
        "detalhamento_clinico_medicamentoso": None,
    },
    "detalhamentos_ausentes": {},
    "listas_vazias": {
        "detalhamento_vacinal": {"vacinas_em_dia": [], "vacinas_pendentes": []},
        "detalhamento_clinico_medicamentoso": {
            "medicamentos_avaliados": [],
            "condutas_seguras": [],
            "sinais_de_alarme": [],
        },
    },
    "item_com_campo_faltando": {
        "detalhamento_vacinal": {"vacinas_pendentes": [{}, {"vacina": None}]},
        "detalhamento_clinico_medicamentoso": {
            "medicamentos_avaliados": [{}, {"medicamento": None}],
            "condutas_seguras": [{}, {"texto": None, "evidencia_ids": ["EV-01"]}],
        },
    },
    "tipo_errado_no_detalhamento": {
        "detalhamento_vacinal": "texto",
        "detalhamento_clinico_medicamentoso": ["lista"],
    },
    "tipo_errado_nos_campos": {
        "detalhamento_vacinal": {
            "vacinas_em_dia": "texto",
            "vacinas_pendentes": ["texto", 3],
        },
        "detalhamento_clinico_medicamentoso": {
            "medicamentos_avaliados": "texto",
            "condutas_seguras": "texto",
            "sinais_de_alarme": {"chave": "valor"},
        },
    },
}


@pytest.mark.parametrize("caso", list(RESPOSTAS_INCOMPLETAS))
def test_resposta_incompleta_nao_quebra_nem_mostra_bloco_vazio(
    monkeypatch: pytest.MonkeyPatch, caso: str
) -> None:
    resposta = {"classificacao_risco": "ORIENTACAO_GERAL"}
    resposta.update(RESPOSTAS_INCOMPLETAS[caso])
    app = _consultar_com(monkeypatch, resposta)

    assert _tem_selo(app, "Orientação geral", "blue")
    assert _blocos(app) == []
    assert _etiquetas(app) == [_etiqueta("Orientação geral", "blue")]


def test_remedio_sem_nada_e_orientacao_fora_do_molde_sao_ignorados(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "detalhamento_clinico_medicamentoso": {
                "medicamentos_avaliados": [{"status": None}, "texto"],
                "condutas_seguras": [
                    {
                        "texto": "Texto fictício de teste da conduta 1.",
                        "evidencia_ids": ["EV-01"],
                    },
                    "Texto fictício solto, fora do molde.",
                    3,
                ],
                "sinais_de_alarme": "texto",
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )

    assert _blocos(app) == ["#### Condutas"]
    assert "- Texto fictício de teste da conduta 1. (EV-01)" in _markdowns(app)
    assert "**Sinais de alarme**" not in _markdowns(app)
    assert len(_etiquetas(app)) == 1


def test_um_remedio_usa_o_titulo_no_singular(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "CONTRAINDICADA",
            "detalhamento_clinico_medicamentoso": {
                "medicamentos_avaliados": [
                    {
                        "medicamento": "Medicamento fictício A",
                        "status": "CONTRAINDICADO",
                        "justificativa": "Justificativa fictícia de teste.",
                        "evidencia_ids": ["EV-01"],
                    }
                ],
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )

    assert _blocos(app) == ["#### Remédio e condutas"]
    assert "**Medicamento fictício A**" in _markdowns(app)
    assert [c.value for c in app.caption if c.value.startswith("Fonte")] == [
        "Fonte: EV-01"
    ]


def test_formato_antigo_do_bloco_clinico_nao_e_lido(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Antes da #16: remédio único, condutas em texto e fontes do bloco inteiro.
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "detalhamento_clinico_medicamentoso": {
                "medicamento_avaliado": "Medicamento fictício A",
                "status_uso": "INDICADO",
                "condutas_seguras": ["Texto fictício de teste da conduta 1."],
                "sinais_de_alarme": ["Texto fictício de teste do sinal 1."],
                "evidencia_ids": ["EV-01"],
            },
        },
    )

    assert _blocos(app) == []
    assert "**Medicamento fictício A**" not in _markdowns(app)


# --- Evidência oficial (subtask 5) ---

EV1 = "EV-01 · Ministério da Saúde · Documento fictício de teste 1"
EV2 = "EV-02 · Anvisa · Documento fictício de teste 2"
EV3 = "EV-03 · Anvisa · Documento fictício de teste 3"
EVIDENCIAS_DOS_EXEMPLOS = {
    "INDICADA": [EV1],
    "CONTRAINDICADA": [EV1, EV2],
    "ALERTA_RISCO_GRAVE": [EV1, EV2, EV3],
    "ORIENTACAO_GERAL": [EV1],
    "EVIDENCIA_INSUFICIENTE": [],
}


def _blocos_de_evidencia(app: AppTest) -> list:
    return [e for e in app.expander if e.label.startswith("EV-")]


def _evidencia_ficticia(**campos: object) -> dict:
    evidencia = {
        "evidencia_id": "EV-01",
        "orgao_emissor": "ANVISA",
        "titulo_documento": "Documento fictício de teste 1",
        "categoria": "bula_vacina",
        "secao": "indicacoes",
        "trecho_literal": "Trecho fictício de teste.",
    }
    evidencia.update(campos)
    return evidencia


@pytest.mark.parametrize("classificacao", list(SELOS_DOS_EXEMPLOS))
def test_exemplo_mostra_um_bloco_por_evidencia(
    app_previsualizacao: AppTest, classificacao: str
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value(classificacao).run()

    titulos = [e.label for e in _blocos_de_evidencia(app)]
    assert titulos == EVIDENCIAS_DOS_EXEMPLOS[classificacao]
    tem_parte = "#### Evidência oficial" in _markdowns(app)
    assert tem_parte == bool(EVIDENCIAS_DOS_EXEMPLOS[classificacao])


def test_bloco_de_evidencia_mostra_trecho_tipo_e_secao(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value("ALERTA_RISCO_GRAVE").run()
    bloco = _blocos_de_evidencia(app)[1]

    assert [m.value for m in bloco.markdown] == [
        "> Trecho fictício de teste da evidência EV\\-02, sem conteúdo clínico\\."
    ]
    assert [c.value for c in bloco.caption] == [
        "Bula de medicamento · seção Contraindicações"
    ]


def test_trecho_sai_literal_sem_virar_formatacao(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trecho = "Texto *fictício*: $x$ e _y_.\nSegunda linha fictícia."
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "evidencias_oficiais": [_evidencia_ficticia(trecho_literal=trecho)],
        },
    )

    (bloco,) = _blocos_de_evidencia(app)
    assert bloco.markdown[0].value == (
        "> Texto \\*fictício\\*\\: \\$x\\$ e \\_y\\_\\.\n> Segunda linha fictícia\\."
    )


def test_metadado_fora_do_contrato_aparece_como_veio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "evidencias_oficiais": [
                _evidencia_ficticia(
                    orgao_emissor="ORGAO_NOVO", categoria="nova", secao=None
                )
            ],
        },
    )

    (bloco,) = _blocos_de_evidencia(app)
    assert bloco.label == "EV-01 · ORGAO\\_NOVO · Documento fictício de teste 1"
    assert [c.value for c in bloco.caption] == ["nova"]


@pytest.mark.parametrize(
    "evidencias",
    [
        None,
        [],
        "texto",
        {"evidencia_id": "EV-01"},
        [_evidencia_ficticia(trecho_literal=None), "texto", 3],
        [_evidencia_ficticia(trecho_literal="   ")],
    ],
    ids=["nula", "vazia", "texto", "objeto", "sem_trecho", "trecho_em_branco"],
)
def test_evidencia_incompleta_nao_aparece_nem_quebra(
    monkeypatch: pytest.MonkeyPatch, evidencias: object
) -> None:
    app = _consultar_com(
        monkeypatch,
        {"classificacao_risco": "ORIENTACAO_GERAL", "evidencias_oficiais": evidencias},
    )

    assert _blocos_de_evidencia(app) == []
    assert "#### Evidência oficial" not in _markdowns(app)


def test_evidencia_insuficiente_nao_mostra_evidencia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "EVIDENCIA_INSUFICIENTE",
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )

    assert _blocos_de_evidencia(app) == []


# --- Aviso médico (subtask 6) ---

AVISO_DA_API = "Aviso fictício de teste vindo da API."


def _avisos_medicos(app: AppTest) -> list[str]:
    """Caixas de aviso médico (st.warning) junto ao resultado."""
    return [
        aviso.value
        for aviso in app.warning
        if aviso.icon == ":material/medical_information:"
    ]


@pytest.mark.parametrize("classificacao", list(SELOS_DOS_EXEMPLOS))
def test_todo_exemplo_mostra_o_aviso_oficial_em_destaque(
    app_previsualizacao: AppTest, classificacao: str
) -> None:
    app = app_previsualizacao
    app.selectbox(key="previsualizacao_selo").set_value(classificacao).run()

    assert _avisos_medicos(app) == [DISCLAIMER_PADRAO]


def test_consulta_em_modo_demonstracao_mostra_o_aviso(app: AppTest) -> None:
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert _avisos_medicos(app) == [DISCLAIMER_PADRAO]


def test_aviso_da_api_tem_prioridade(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _consultar_com(
        monkeypatch,
        {"classificacao_risco": "ORIENTACAO_GERAL", "disclaimer_medico": AVISO_DA_API},
    )

    assert _avisos_medicos(app) == [AVISO_DA_API]


@pytest.mark.parametrize(
    "resposta",
    [
        {},
        {"disclaimer_medico": None},
        {"disclaimer_medico": ""},
        {"disclaimer_medico": "   "},
        {"disclaimer_medico": ["lista"]},
    ],
    ids=["ausente", "nulo", "vazio", "em_branco", "tipo_errado"],
)
def test_sem_aviso_da_api_mostra_o_oficial(
    monkeypatch: pytest.MonkeyPatch, resposta: dict
) -> None:
    app = _consultar_com(
        monkeypatch, {"classificacao_risco": "EVIDENCIA_INSUFICIENTE", **resposta}
    )

    assert _avisos_medicos(app) == [DISCLAIMER_PADRAO]


def test_rodape_mostra_o_aviso_antes_da_consulta(app: AppTest) -> None:
    assert "resultado" not in app.session_state
    assert not _avisos_medicos(app)
    assert DISCLAIMER_PADRAO in [c.value for c in app.caption]


def test_consulta_continua_funcionando_com_previsualizacao_ligada(
    app_previsualizacao: AppTest,
) -> None:
    app = app_previsualizacao
    app.text_area(key="relato").input("Tenho uma dúvida sobre vacinas.")
    app.button[0].click().run()

    assert not app.exception
    resposta, _ = app.session_state["resultado"]
    assert resposta["classificacao_risco"] == "EVIDENCIA_INSUFICIENTE"


def test_checklist_envia_covid_e_vsr_no_historico(app: AppTest) -> None:
    app.text_area(key="relato").input("Quais vacinas estão pendentes na gestação?")
    app.toggle(key="gestante").set_value(True).run()
    app.checkbox(key="vacina_covid_19").check()
    app.checkbox(key="vacina_vsr").check().run()
    app.button[0].click().run()

    assert not app.exception
    assert not app.error
    _, payload = app.session_state["resultado"]
    assert [item["vacina"] for item in payload["historico_vacinal"]] == [
        "covid_19",
        "vsr",
    ]


# --- Correções do teste manual (subtask 12) ---


def _orientacao_ficticia(texto: str, *ids: str) -> dict:
    return {"texto": texto, "evidencia_ids": list(ids)}


def _resposta_de_condutas(*condutas: dict, evidencias: list | None = None) -> dict:
    return {
        "classificacao_risco": "ORIENTACAO_GERAL",
        "detalhamento_clinico_medicamentoso": {"condutas_seguras": list(condutas)},
        "evidencias_oficiais": (
            [_evidencia_ficticia()] if evidencias is None else evidencias
        ),
    }


@pytest.mark.parametrize(
    "ids",
    [(), ("EV-99",), ("EV-01", "EV-99")],
    ids=["sem_codigo", "codigo_inexistente", "um_bom_e_um_inexistente"],
)
def test_conduta_sem_fonte_na_tela_fica_escondida(
    monkeypatch: pytest.MonkeyPatch, ids: tuple[str, ...]
) -> None:
    app = _consultar_com(
        monkeypatch,
        _resposta_de_condutas(
            _orientacao_ficticia("Conduta fictícia com fonte.", "EV-01"),
            _orientacao_ficticia("Conduta fictícia sem fonte.", *ids),
        ),
    )

    assert "- Conduta fictícia com fonte. (EV-01)" in _markdowns(app)
    assert not any("sem fonte" in t for t in _markdowns(app))


def test_fonte_sem_trecho_nao_conta_como_fonte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A evidência sem trecho não aparece; o item que só cita ela também não.
    app = _consultar_com(
        monkeypatch,
        _resposta_de_condutas(
            _orientacao_ficticia("Conduta fictícia.", "EV-01"),
            evidencias=[_evidencia_ficticia(trecho_literal="")],
        ),
    )

    assert _blocos(app) == []


def test_remedio_e_vacina_sem_fonte_ficam_escondidos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "ORIENTACAO_GERAL",
            "rota_acionada": "hibrida",
            "detalhamento_vacinal": {
                "vacinas_em_dia": ["Vacina fictícia Z"],
                "vacinas_pendentes": [
                    {"vacina": "Vacina fictícia A", "status": "INDICADA"}
                ],
            },
            "detalhamento_clinico_medicamentoso": {
                "medicamentos_avaliados": [
                    {
                        "medicamento": "Medicamento fictício A",
                        "status": "INDICADO",
                        "evidencia_ids": ["EV-99"],
                    }
                ],
                "doenca_ou_condicao_contexto": "Condição fictícia de teste",
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
        },
    )
    textos = _markdowns(app)

    # Vacinas em dia não têm fonte no contrato e continuam aparecendo.
    assert _blocos(app) == ["#### Vacinas"]
    assert "**Em dia:** Vacina fictícia Z" in textos
    assert "**Vacina fictícia A**" not in textos
    # Sem item com fonte, o contexto sozinho não abre o bloco clínico.
    assert "**Medicamento fictício A**" not in textos


def test_texto_da_api_nao_vira_formatacao(monkeypatch: pytest.MonkeyPatch) -> None:
    app = _consultar_com(
        monkeypatch,
        _resposta_de_condutas(
            _orientacao_ficticia("Texto com **negrito** e $x$.", "EV-01"),
            _orientacao_ficticia("# Texto que parece título", "EV-01"),
            _orientacao_ficticia("Texto com [link](http://exemplo.invalid).", "EV-01"),
            _orientacao_ficticia("- Texto que parece lista", "EV-01"),
        ),
    )

    (topicos,) = [t for t in _markdowns(app) if t.startswith("- ")]
    assert topicos.splitlines() == [
        r"- Texto com \*\*negrito\*\* e \$x\$. (EV-01)",
        r"- \# Texto que parece título (EV-01)",
        r"- Texto com \[link\](http://exemplo.invalid). (EV-01)",
        r"- \- Texto que parece lista (EV-01)",
    ]


def test_resumo_nome_justificativa_e_aviso_da_api_sao_escapados(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _consultar_com(
        monkeypatch,
        {
            "classificacao_risco": "INDICADA",
            "resumo_decisao": "Resumo com _itálico_.",
            "detalhamento_vacinal": {
                "vacinas_pendentes": [
                    {
                        "vacina": "Vacina *fictícia*",
                        "status": "INDICADA",
                        "justificativa": "Justificativa com <b>tag</b>.",
                        "evidencia_ids": ["EV-01"],
                    }
                ]
            },
            "evidencias_oficiais": [_evidencia_ficticia()],
            "disclaimer_medico": "Aviso fictício com ~~risco~~.",
        },
    )
    textos = _markdowns(app)

    assert r"Resumo com \_itálico\_." in textos
    assert r"**Vacina \*fictícia\***" in textos
    assert r"Justificativa com \<b\>tag\</b\>." in textos
    assert app.warning[0].value == r"Aviso fictício com \~\~risco\~\~."


def test_texto_comum_sai_igual(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ponto, hífen no meio, parênteses e acentos não ganham barra.
    texto = "Conduta fictícia (teste) com hífen-no-meio, 1. e ação."
    app = _consultar_com(
        monkeypatch, _resposta_de_condutas(_orientacao_ficticia(texto, "EV-01"))
    )

    assert f"- {texto} (EV-01)" in _markdowns(app)
