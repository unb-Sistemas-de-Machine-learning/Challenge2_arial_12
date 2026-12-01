import json
from pathlib import Path

import pytest

from src.agents.fontes_medicamentos_condutas import FONTES
from src.agents.medicamentos_condutas import (
    _avaliar_medicamento,
    _BuscaClinica,
)
from src.agents.normalizacao import normalizar_medicamento
from src.agents.schemas import ContratoRoteado
from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.chunking import montar_chunks
from src.rag.ingestao import processar_fonte
from src.rag.recuperacao import (
    FiltrosBusca,
    ResultadoBusca,
    TrechoRecuperado,
)

_GOLDEN = json.loads(
    Path(__file__)
    .with_name("eval")
    .joinpath("golden_dataset.json")
    .read_text(encoding="utf-8")
)
_CASOS = {caso["id"]: caso for caso in _GOLDEN["casos"]}


@pytest.fixture(scope="module")
def trechos_oficiais() -> list[TrechoRecuperado]:
    catalogo = carregar_catalogo(config.CAMINHO_CATALOGO)
    fontes = {f.chunk_id: f for grupo in FONTES.values() for f in grupo}
    trechos = []
    for doc in sorted({f.doc_id for f in fontes.values()}):
        fonte = catalogo.fonte(doc)
        blocos, registro = processar_fonte(fonte, config.DIR_RAW)
        for chunk in montar_chunks(fonte, blocos, catalogo.versao_corpus, registro):
            if chunk.chunk_id in fontes:
                meta = chunk.metadados
                trecho = TrechoRecuperado(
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
                assert fontes[trecho.chunk_id].corresponde(trecho)
                trechos.append(trecho)
    assert {t.chunk_id for t in trechos} == set(fontes)
    return trechos


class RecuperadorTeste:
    def __init__(self, trechos: list[TrechoRecuperado]) -> None:
        self.trechos = trechos
        self.filtros: list[FiltrosBusca] = []

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca:
        self.filtros.append(filtros)
        encontrados = [
            trecho
            for trecho in self.trechos
            if trecho.doc_id in filtros.doc_ids
            and trecho.secao in filtros.secoes
            and trecho.entidade_principal in filtros.entidades
        ]
        return ResultadoBusca(
            query=query,
            resultados=encontrados,
            evidencia_insuficiente=not encontrados,
            threshold=0.85,
            k=k or 5,
        )


def _contrato(caso_id: str, *, relato: str | None = None) -> ContratoRoteado:
    caso = _CASOS[caso_id]
    consulta = dict(caso["entrada"]["consulta"])
    if relato is not None:
        consulta["relato_textual"] = relato
    medicamento = consulta.get("medicamento_consultado")
    doenca = consulta.get("suspeita_doenca")
    rota = caso["gabarito"]["rotas_aceitas"][0]
    agentes = caso["gabarito"]["agentes_esperados"]
    return ContratoRoteado.model_validate(
        {
            "request_id": "teste",
            "entrada": {**caso["entrada"], "consulta": consulta},
            "roteamento": {
                "request_id": "teste",
                "rota_definida": rota,
                "agentes_alvo": agentes,
                "entidades_normalizadas": {
                    "medicamentos_dcb": [normalizar_medicamento(medicamento)]
                    if medicamento
                    else [],
                    "doencas_suspeitas": [doenca] if doenca else [],
                },
                "filtros_rag_recomendados": {},
                "dentro_do_escopo_mvp": rota != "fora_de_escopo",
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


@pytest.mark.parametrize(
    ("caso_id", "medicamento"),
    [("GD-06", "ibuprofeno"), ("GD-07", "acido_acetilsalicilico")],
)
def test_contraindicacao_critica_de_medicamento(caso_id, medicamento, trechos_oficiais):
    recuperador = RecuperadorTeste(trechos_oficiais)
    buscar = _BuscaClinica(recuperador, ["geral", "adulto", "pacientes_com_dengue"])
    avaliacao = _avaliar_medicamento(
        medicamento, ["dengue"], _contrato(caso_id), buscar
    )
    assert avaliacao is not None
    assert avaliacao.status == "CONTRAINDICADO"
    assert avaliacao.classificacao == "ALERTA_RISCO_GRAVE"
    assert {tuple(f.tipos) for f in recuperador.filtros} == {
        ("medicamento",),
        ("protocolo_doenca",),
    }
