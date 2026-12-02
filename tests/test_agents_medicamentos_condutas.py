import json
import os
import uuid
from hashlib import sha256
from pathlib import Path

import pytest

from src.agents.fontes_medicamentos_condutas import FONTES
from src.agents.guardrails import MENSAGEM_ABSTINENCIA, aplicar_guardrails
from src.agents.medicamentos_condutas import (
    avaliar_medicamentos_condutas,
    responder_medicamentos_condutas,
)
from src.agents.normalizacao import normalizar_medicamento
from src.agents.schemas import ContratoRoteado
from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.chunking import montar_chunks
from src.rag.ingestao import processar_fonte
from src.rag.recuperacao import (
    FiltrosBusca,
    Recuperador,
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
_ALVO = "agente_medicamentos_condutas"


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


def _contrato(
    caso_id: str, *, relato: str | None = None, request_id: str = "teste"
) -> ContratoRoteado:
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
            "request_id": request_id,
            "entrada": {**caso["entrada"], "consulta": consulta},
            "roteamento": {
                "request_id": request_id,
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


def _comparar_caso(caso_id, recuperador):
    saida = avaliar_medicamentos_condutas(_contrato(caso_id), recuperador)
    gabarito = _CASOS[caso_id]["gabarito"]
    assert saida.classificacao_parcial == gabarito["classificacao_risco_esperada"]
    assert {a.medicamento: a.status for a in saida.medicamentos} == {
        item["item"]: item["status"] for item in gabarito["status_por_item"]
    }
    for achado in [
        *(a.achado for a in saida.medicamentos),
        *saida.condutas_seguras,
        *saida.sinais_de_alarme,
    ]:
        assert achado.chunk_ids
        assert set(achado.chunk_ids) <= {t.chunk_id for t in saida.trechos_recuperados}
    return saida


@pytest.mark.parametrize("caso_id", [f"GD-{n:02}" for n in range(6, 18)])
def test_golden_medicamentos_e_condutas(caso_id, trechos_oficiais) -> None:
    recuperador = RecuperadorTeste(trechos_oficiais)
    saida = _comparar_caso(caso_id, recuperador)
    if caso_id in {"GD-06", "GD-07"}:
        assert {tuple(f.tipos) for f in recuperador.filtros} == {
            ("medicamento",),
            ("protocolo_doenca",),
        }
        assert "risco de sangramento" in saida.medicamentos[0].achado.texto
    if caso_id in {"GD-14", "GD-16"}:
        assert "imediatamente" in saida.condutas_seguras[0].texto
        assert saida.sinais_de_alarme
    if caso_id == "GD-13":
        assert any("hidratação oral" in item.texto for item in saida.condutas_seguras)
        assert saida.sinais_de_alarme
    if caso_id == "GD-15":
        assert any("exame de malária" in item.texto for item in saida.condutas_seguras)
    if caso_id == "GD-17":
        assert not recuperador.filtros


@pytest.mark.parametrize(
    "relato",
    [
        "Estou com febre, sem vômitos persistentes e sangramento. O que faço?",
        "Quais são os sinais de alarme? Vômitos persistentes são preocupantes?",
        "Será que vômitos persistentes podem ser um sinal de alarme?",
        "Não tive vômitos persistentes, nem minha gengiva está sangrando.",
    ],
)
def test_negacoes_e_perguntas_nao_disparam_alerta(relato, trechos_oficiais) -> None:
    saida = avaliar_medicamentos_condutas(
        _contrato("GD-13", relato=relato), RecuperadorTeste(trechos_oficiais)
    )
    assert saida.classificacao_parcial == "ORIENTACAO_GERAL"
    assert saida.sinais_de_alarme


def test_evidencia_parcial_mantem_cuidados_sem_liberar_medicamento(
    trechos_oficiais,
) -> None:
    trechos = [t for t in trechos_oficiais if t.categoria == "protocolo_clinico"]
    recuperador = RecuperadorTeste(trechos)
    saida = avaliar_medicamentos_condutas(_contrato("GD-08"), recuperador)
    assert saida.classificacao_parcial == "ORIENTACAO_GERAL"
    assert not saida.medicamentos
    assert saida.condutas_seguras


def test_alarme_presente_tem_precedencia_sobre_indicacao(trechos_oficiais) -> None:
    contrato = _contrato(
        "GD-08",
        relato="Estou sem febre, agora estou com vômitos persistentes. Posso tomar dipirona?",
    )
    saida = avaliar_medicamentos_condutas(contrato, RecuperadorTeste(trechos_oficiais))
    assert saida.classificacao_parcial == "ALERTA_RISCO_GRAVE"
    assert "imediatamente" in saida.condutas_seguras[0].texto
    assert not saida.medicamentos


def test_protocolo_sozinho_sustenta_alerta_se_tambem_sustenta_gravidade(
    trechos_oficiais,
) -> None:
    trechos = [t for t in trechos_oficiais if t.categoria == "protocolo_clinico"]
    saida = avaliar_medicamentos_condutas(_contrato("GD-06"), RecuperadorTeste(trechos))
    assert saida.classificacao_parcial == "ALERTA_RISCO_GRAVE"
    sem_risco = [
        t for t in trechos if not t.chunk_id.endswith("sinais-de-alarme-p18-c01")
    ]
    saida = avaliar_medicamentos_condutas(
        _contrato("GD-06"), RecuperadorTeste(sem_risco)
    )
    assert saida.classificacao_parcial == "CONTRAINDICADA"


def test_sem_evidencia_nao_emite_achados() -> None:
    saida = avaliar_medicamentos_condutas(_contrato("GD-06"), RecuperadorTeste([]))
    assert saida.classificacao_parcial == "EVIDENCIA_INSUFICIENTE"
    assert not (saida.medicamentos or saida.condutas_seguras or saida.sinais_de_alarme)


def test_cenarios_com_indice_real() -> None:
    diretorio = os.getenv("EVIDENCIA_MEDICAMENTOS_INDICE_TESTE")
    if not diretorio:
        pytest.skip(
            "Configure EVIDENCIA_MEDICAMENTOS_INDICE_TESTE para testar o índice real."
        )
    recuperador = Recuperador(dir_vectorstore=Path(diretorio))
    for n in range(6, 17):
        _comparar_caso(f"GD-{n:02}", recuperador)


# --- Critério 3: saída no schema, cada orientação ligada ao seu trecho -------

_CASOS_GOLDEN = [f"GD-{n:02}" for n in range(6, 18)]
_HASH_POR_CHUNK = {f.chunk_id: f.hash_texto for g in FONTES.values() for f in g}


class RecuperadorQueGuarda(RecuperadorTeste):
    """Guarda as buscas feitas, para entregá-las aos guardrails."""

    def __init__(self, trechos: list[TrechoRecuperado]) -> None:
        super().__init__(trechos)
        self.buscas: list[ResultadoBusca] = []

    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca:
        resultado = super().buscar(query, filtros=filtros, k=k)
        self.buscas.append(resultado)
        return resultado


def _itens(achados) -> list:
    return [
        *achados.medicamentos_avaliados,
        *achados.condutas_seguras,
        *achados.sinais_de_alarme,
    ]


@pytest.mark.parametrize("caso_id", _CASOS_GOLDEN)
def test_saida_liga_cada_orientacao_a_uma_evidencia(caso_id, trechos_oficiais):
    saida = responder_medicamentos_condutas(
        _contrato(caso_id), RecuperadorTeste(trechos_oficiais)
    )
    gabarito = _CASOS[caso_id]["gabarito"]
    assert saida.classificacao_parcial == gabarito["classificacao_risco_esperada"]
    achados = saida.achados_estruturados
    assert {m.medicamento: m.status for m in achados.medicamentos_avaliados} == {
        item["item"]: item["status"] for item in gabarito["status_por_item"]
    }
    ids = {e.evidencia_id for e in saida.evidencias_recuperadas}
    for item in _itens(achados):
        assert item.evidencia_ids
        assert set(item.evidencia_ids) <= ids
    # Nenhuma evidência sobra sem orientação que a cite.
    assert {ev for item in _itens(achados) for ev in item.evidencia_ids} == ids


@pytest.mark.parametrize("caso_id", _CASOS_GOLDEN)
def test_evidencia_e_o_trecho_literal_conferido(caso_id, trechos_oficiais):
    saida = responder_medicamentos_condutas(
        _contrato(caso_id), RecuperadorTeste(trechos_oficiais)
    )
    for evidencia in saida.evidencias_recuperadas:
        texto = " ".join(evidencia.trecho_literal.split()).encode("utf-8")
        assert sha256(texto).hexdigest() == _HASH_POR_CHUNK[evidencia.chunk_id]


@pytest.mark.parametrize("caso_id", _CASOS_GOLDEN)
def test_saida_passa_pelos_guardrails(caso_id, trechos_oficiais):
    contrato = _contrato(caso_id, request_id=str(uuid.uuid4()))
    recuperador = RecuperadorQueGuarda(trechos_oficiais)
    saida = responder_medicamentos_condutas(contrato, recuperador)
    resposta = aplicar_guardrails(contrato, recuperador.buscas, [saida])

    if saida.classificacao_parcial == "EVIDENCIA_INSUFICIENTE":
        assert resposta.resumo_decisao == MENSAGEM_ABSTINENCIA
        return
    assert resposta.resumo_decisao != MENSAGEM_ABSTINENCIA
    assert resposta.classificacao_risco == saida.classificacao_parcial
    clinico = resposta.detalhamento_clinico_medicamentoso
    por_id = {e.evidencia_id: e for e in resposta.evidencias_oficiais}
    locais = {e.evidencia_id: e for e in saida.evidencias_recuperadas}
    for final, local in zip(
        _itens(clinico), _itens(saida.achados_estruturados), strict=True
    ):
        # Renumerado ou não, cada item aponta para os mesmos trechos.
        assert final.evidencia_ids
        assert [por_id[i].chunk_id for i in final.evidencia_ids] == [
            locais[i].chunk_id for i in local.evidencia_ids
        ]


def test_saida_sem_evidencia_fica_vazia() -> None:
    saida = responder_medicamentos_condutas(_contrato("GD-06"), RecuperadorTeste([]))
    assert saida.classificacao_parcial == "EVIDENCIA_INSUFICIENTE"
    assert not saida.achados_estruturados.tem_orientacao()
    assert saida.evidencias_recuperadas == []
    # Sem nenhum trecho, o agente do Bruno não registra a doença avaliada.
    assert saida.achados_estruturados.doenca_ou_condicao_contexto is None


def test_mesmo_trecho_recebe_o_mesmo_codigo(trechos_oficiais) -> None:
    saida = responder_medicamentos_condutas(
        _contrato("GD-13"), RecuperadorTeste(trechos_oficiais)
    )
    sinais = saida.achados_estruturados.sinais_de_alarme
    # Os sinais da mesma regra saem do mesmo trecho do protocolo.
    assert len(sinais) > 1
    assert len({tuple(s.evidencia_ids) for s in sinais}) == 1
    ids = [e.evidencia_id for e in saida.evidencias_recuperadas]
    assert len(ids) == len(set(ids))
