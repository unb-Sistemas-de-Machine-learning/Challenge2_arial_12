import json
import os
from datetime import date
from pathlib import Path

import pytest

from src.agents.fontes_imunizacao import FONTES
from src.agents.imunizacao import avaliar_imunizacao
from src.agents.normalizacao import normalizar_vacina, separar_itens
from src.agents.schemas import ContratoRoteado
from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.chunking import montar_chunks
from src.rag.ingestao import processar_fonte
from src.rag.recuperacao import (
    ErroIndiceIndisponivel,
    FiltrosBusca,
    Recuperador,
    ResultadoBusca,
    TrechoRecuperado,
)

HOJE = date(2026, 11, 30)
GOLDEN = json.loads(
    Path(__file__)
    .with_name("eval")
    .joinpath("golden_dataset.json")
    .read_text(encoding="utf-8")
)
CASOS_VACINAIS = [
    caso
    for caso in GOLDEN["casos"]
    if caso["id"] in {"GD-01", "GD-02", "GD-03", "GD-04", "GD-05"}
]


@pytest.fixture(scope="module")
def trechos_oficiais() -> list[TrechoRecuperado]:
    catalogo = carregar_catalogo(config.CAMINHO_CATALOGO)
    ids = {fonte.chunk_id for fontes in FONTES.values() for fonte in fontes}
    docs = {fonte.doc_id for fontes in FONTES.values() for fonte in fontes}
    trechos = []
    for doc in sorted(docs):
        fonte = catalogo.fonte(doc)
        blocos, registro = processar_fonte(fonte, config.DIR_RAW)
        for chunk in montar_chunks(fonte, blocos, catalogo.versao_corpus, registro):
            if chunk.chunk_id in ids:
                meta = chunk.metadados
                trechos.append(
                    TrechoRecuperado(
                        texto_literal=chunk.texto,
                        fonte_oficial=meta.titulo_documento,
                        orgao_emissor=meta.orgao_emissor,
                        categoria=meta.categoria,
                        score=0.95,
                        chunk_id=chunk.chunk_id,
                        doc_id=doc,
                        secao=meta.secao,
                        publico_alvo=meta.publico_alvo,
                        entidade_principal=meta.entidade_principal,
                    )
                )
    assert {t.chunk_id for t in trechos} == ids
    return trechos


class RecuperadorTeste:
    def __init__(self, trechos: list[TrechoRecuperado]) -> None:
        self.trechos = trechos
        self.buscas: list[FiltrosBusca] = []

    def buscar(self, query: str, *, filtros: FiltrosBusca) -> ResultadoBusca:
        self.buscas.append(filtros)
        assert filtros.tipos == ["vacina"]
        resultados = [
            t
            for t in self.trechos
            if t.doc_id in filtros.doc_ids
            and t.entidade_principal in filtros.entidades
            and t.secao in filtros.secoes
            and not set(t.publico_alvo).isdisjoint(filtros.publico_alvo)
        ]
        return ResultadoBusca(
            query=query,
            resultados=resultados,
            evidencia_insuficiente=not resultados,
            threshold=0.85,
            k=5,
        )


def _contrato(entrada: dict, rota: str = "triagem_vacinal") -> ContratoRoteado:
    agentes = ["agente_triagem_vacinal"]
    if rota == "hibrida":
        agentes.append("agente_medicamentos_condutas")
    return ContratoRoteado.model_validate(
        {
            "request_id": "teste",
            "entrada": entrada,
            "roteamento": {
                "request_id": "teste",
                "rota_definida": rota,
                "agentes_alvo": agentes,
                "entidades_normalizadas": {
                    "vacinas": [
                        normalizar_vacina(nome)
                        for nome in separar_itens(
                            entrada["consulta"].get("vacina_consultada")
                        )
                    ]
                },
                "filtros_rag_recomendados": {},
                "dentro_do_escopo_mvp": True,
                "entrada_suficiente": True,
            },
            "execucao": {
                "modelo_llm": "teste",
                "versao_prompt": "v1",
                "latencia_ms": 0,
                "tentativas_llm": 0,
                "fallback_seguranca": False,
            },
        }
    )


def _entrada(vacina, *, gestante=True, semanas=28, idade=32, historico=None):
    return {
        "perfil_usuario": {
            "faixa_etaria": "adulto",
            "idade_anos": idade,
            "gestante": gestante,
            "semanas_gestacao": semanas if gestante else None,
        },
        "historico_vacinal": historico or [],
        "consulta": {
            "relato_textual": "Preciso atualizar minha vacinação?",
            "vacina_consultada": vacina,
        },
    }


def _status(saida):
    return {
        item.vacina: item.status
        for item in saida.achados_estruturados.vacinas_pendentes
    }


def _validar_gabarito(saida, caso: dict) -> None:
    gabarito = caso["gabarito"]
    assert saida.classificacao_parcial == gabarito["classificacao_risco_esperada"]
    for esperado in gabarito["status_por_item"]:
        assert _status(saida)[esperado["item"]] == esperado["status"]
    if caso["id"] == "GD-02":
        justificativa = saida.achados_estruturados.vacinas_pendentes[0].justificativa
        assert "circulação confirmada" in justificativa
        assert "risco-benefício" in justificativa


@pytest.mark.parametrize("caso", CASOS_VACINAIS, ids=lambda c: c["id"])
def test_cenarios_golden(caso, trechos_oficiais) -> None:
    recuperador = RecuperadorTeste(trechos_oficiais)
    saida = avaliar_imunizacao(_contrato(caso["entrada"]), recuperador, hoje=HOJE)
    _validar_gabarito(saida, caso)
    originais = {t.chunk_id: t.texto_literal for t in trechos_oficiais}
    evidencias = {e.evidencia_id: e for e in saida.evidencias_recuperadas}
    assert len({e.chunk_id for e in evidencias.values()}) == len(evidencias)
    for item in saida.achados_estruturados.vacinas_pendentes:
        for id_ in item.evidencia_ids:
            evidencia = evidencias[id_]
            assert evidencia.trecho_literal == originais[evidencia.chunk_id]


@pytest.mark.parametrize(
    ("vacina", "semanas", "status"),
    [
        ("vsr", 27, None),
        ("vsr", 28, "INDICADA"),
        ("dtpa", 19, None),
        ("dtpa", 20, "INDICADA"),
        ("dtpa", None, "AVALIAR_COM_MEDICO"),
    ],
)
def test_janelas_gestacionais(vacina, semanas, status, trechos_oficiais) -> None:
    saida = avaliar_imunizacao(
        _contrato(_entrada(vacina, semanas=semanas)),
        RecuperadorTeste(trechos_oficiais),
        hoje=HOJE,
    )
    assert _status(saida).get(vacina) == status
    if status is None:
        assert saida.classificacao_parcial == "ORIENTACAO_GERAL"
        assert saida.evidencias_recuperadas


@pytest.mark.parametrize("vacina", ["covid_19", "dtpa", "vsr"])
def test_dose_no_mesmo_ano_nao_comprova_aplicacao_nesta_gestacao(
    vacina, trechos_oficiais
) -> None:
    historico = [{"vacina": vacina, "doses_tomadas": 1, "ano_ultima_dose": 2026}]
    saida = avaliar_imunizacao(
        _contrato(_entrada(vacina, historico=historico), "hibrida"),
        RecuperadorTeste(trechos_oficiais),
        hoje=HOJE,
    )
    assert _status(saida)[vacina] == "AVALIAR_COM_MEDICO"
    assert vacina not in saida.achados_estruturados.vacinas_em_dia


@pytest.mark.parametrize(
    ("doses", "ano", "em_dia", "status"),
    [
        (2, 2019, False, "INDICADA"),
        (3, 2019, True, None),
        (3, 2026, True, None),
        (3, 2016, False, "AVALIAR_COM_MEDICO"),
        (3, 2015, False, "INDICADA"),
    ],
)
def test_esquema_dt_adulto(doses, ano, em_dia, status, trechos_oficiais) -> None:
    vacina = "dupla_adulto_dt"
    historico = [{"vacina": vacina, "doses_tomadas": doses, "ano_ultima_dose": ano}]
    saida = avaliar_imunizacao(
        _contrato(_entrada(vacina, gestante=False, historico=historico)),
        RecuperadorTeste(trechos_oficiais),
        hoje=HOJE,
    )
    assert (vacina in saida.achados_estruturados.vacinas_em_dia) == em_dia
    assert _status(saida).get(vacina) == status


def test_evidencia_alterada_nao_autoriza_classificacao(trechos_oficiais) -> None:
    trechos = [
        t.model_copy(
            update={"texto_literal": "Texto divergente que não autoriza recomendação."}
        )
        if t.entidade_principal == "dengue"
        else t
        for t in trechos_oficiais
    ]
    saida = avaliar_imunizacao(
        _contrato(_entrada("dengue, dtpa")),
        RecuperadorTeste(trechos),
        hoje=HOJE,
    )
    assert _status(saida) == {"dtpa": "INDICADA"}
    assert (
        "Evidência insuficiente para: dengue"
        in saida.achados_estruturados.resumo_agente
    )


def test_sem_evidencia_nao_recomenda() -> None:
    saida = avaliar_imunizacao(
        _contrato(_entrada("vsr")), RecuperadorTeste([]), hoje=HOJE
    )
    assert saida.classificacao_parcial == "EVIDENCIA_INSUFICIENTE"
    assert not saida.achados_estruturados.vacinas_pendentes


def test_fora_do_recorte_nao_busca() -> None:
    entrada = _entrada("vsr", gestante=False, idade=14)
    entrada["perfil_usuario"]["faixa_etaria"] = "adolescente"
    recuperador = RecuperadorTeste([])
    saida = avaliar_imunizacao(_contrato(entrada), recuperador, hoje=HOJE)
    assert saida.classificacao_parcial == "EVIDENCIA_INSUFICIENTE"
    assert not recuperador.buscas


def test_indice_indisponivel_e_falha_tecnica(monkeypatch) -> None:
    def buscar(*args, **kwargs):
        raise ErroIndiceIndisponivel("Índice ausente.")

    recuperador = RecuperadorTeste([])
    monkeypatch.setattr(recuperador, "buscar", buscar)
    with pytest.raises(ErroIndiceIndisponivel):
        avaliar_imunizacao(_contrato(_entrada("vsr")), recuperador, hoje=HOJE)


def test_cenarios_com_indice_real() -> None:
    diretorio = os.getenv("EVIDENCIA_IMUNIZACAO_INDICE_TESTE")
    if not diretorio:
        pytest.skip(
            "Configure EVIDENCIA_IMUNIZACAO_INDICE_TESTE para testar o índice real."
        )
    recuperador = Recuperador(dir_vectorstore=Path(diretorio))
    for caso in CASOS_VACINAIS:
        saida = avaliar_imunizacao(_contrato(caso["entrada"]), recuperador, hoje=HOJE)
        _validar_gabarito(saida, caso)
    for vacina in ("covid_19", "vsr"):
        saida = avaliar_imunizacao(_contrato(_entrada(vacina)), recuperador, hoje=HOJE)
        assert _status(saida)[vacina] == "INDICADA"
