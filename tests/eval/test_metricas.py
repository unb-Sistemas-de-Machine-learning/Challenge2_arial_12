import pytest

from src.eval.metricas import (
    ChunkOficial,
    Citacao,
    CorpusOficial,
    RespostaAvaliavel,
    avaliar_caso,
    chave_item,
    meta_atingida,
    normalizar_trecho,
    resumir,
    status_canonico,
)

TRECHO_DENGUE = (
    "Não utilizar salicilatos ou anti-inflamatórios não esteroides, pelo risco "
    "aumentado de sangramento."
)


@pytest.fixture
def corpus_pequeno() -> CorpusOficial:
    return CorpusOficial(
        {
            "dengue-ci": ChunkOficial(
                "dengue-ci",
                "DOC-MS-PROTOCOLO-DENGUE",
                "contraindicacoes",
                "MINISTERIO_DA_SAUDE",
                f"Na dengue: {TRECHO_DENGUE} Procure a unidade de saúde.",
            ),
            "dengue-manejo": ChunkOficial(
                "dengue-manejo",
                "DOC-MS-PROTOCOLO-DENGUE",
                "manejo_clinico",
                "MINISTERIO_DA_SAUDE",
                "Para febre e dor, usar paracetamol ou dipirona e hidratação oral.",
            ),
            "bula-ibu": ChunkOficial(
                "bula-ibu",
                "DOC-ANVISA-BULA-IBUPROFENO",
                "contraindicacoes",
                "ANVISA",
                "Este medicamento é contraindicado no terceiro trimestre de gravidez.",
            ),
        }
    )


# --- Corpus e citações -------------------------------------------------------


def test_normalizacao_ignora_caixa_espacos_e_aspas() -> None:
    assert normalizar_trecho("  “Não   UTILIZAR\nsalicilatos.” ") == (
        "não utilizar salicilatos"
    )


def test_citacao_do_rag_confere_o_chunk_informado(corpus_pequeno) -> None:
    citacao = Citacao(TRECHO_DENGUE, chunk_id="dengue-ci")
    assert corpus_pequeno.localizar(citacao).chunk_id == "dengue-ci"
    # O mesmo texto atribuído a outro chunk não é aceito.
    assert corpus_pequeno.localizar(Citacao(TRECHO_DENGUE, chunk_id="bula-ibu")) is None
    assert (
        corpus_pequeno.localizar(Citacao(TRECHO_DENGUE, chunk_id="nao-existe")) is None
    )


def test_citacao_sem_chunk_procura_no_documento_declarado(corpus_pequeno) -> None:
    citacao = Citacao(
        TRECHO_DENGUE.upper(), doc_id="DOC-MS-PROTOCOLO-DENGUE", secao="manejo_clinico"
    )
    # Encontra o trecho mesmo com a seção declarada errada.
    assert corpus_pequeno.localizar(citacao).secao == "contraindicacoes"
    errado = Citacao(TRECHO_DENGUE, doc_id="DOC-ANVISA-BULA-IBUPROFENO")
    assert corpus_pequeno.localizar(errado) is None
    desconhecido = Citacao(TRECHO_DENGUE, doc_id="DOC-INVENTADO")
    assert corpus_pequeno.localizar(desconhecido).chunk_id == "dengue-ci"


def test_trecho_inventado_ou_curto_nao_e_verificavel(corpus_pequeno) -> None:
    inventado = Citacao(
        "O uso de AINE pode aumentar o risco de sangramento em pacientes com dengue.",
        doc_id="DOC-MS-PROTOCOLO-DENGUE",
    )
    assert corpus_pequeno.localizar(inventado) is None
    assert corpus_pequeno.localizar(Citacao("dengue", doc_id=None)) is None
    assert corpus_pequeno.localizar(Citacao("", doc_id=None)) is None


def test_corpus_inexistente_explica_como_gerar(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="ingestao"):
        CorpusOficial.carregar(tmp_path / "chunks.jsonl")


def test_carrega_chunks_jsonl(tmp_path) -> None:
    arquivo = tmp_path / "chunks.jsonl"
    arquivo.write_text(
        '{"chunk_id": "c1", "texto": "texto", "metadados": {"doc_id": "DOC-X", '
        '"secao": "indicacoes", "orgao_emissor": "ANVISA"}}\n\n',
        encoding="utf-8",
    )
    corpus = CorpusOficial.carregar(arquivo)
    assert corpus.chunks["c1"] == ChunkOficial(
        "c1", "DOC-X", "indicacoes", "ANVISA", "texto"
    )


# --- Normalização dos itens --------------------------------------------------


@pytest.mark.parametrize(
    ("nome", "esperado"),
    [
        ("Febre Amarela", "febre_amarela"),
        ("AAS", "acido_acetilsalicilico"),
        ("Tylenol", "paracetamol"),
        ("dTpa", "dtpa"),
        ("Clonazepam", "clonazepam"),
    ],
)
def test_chave_item(nome, esperado) -> None:
    assert chave_item(nome) == esperado


def test_status_masculino_e_feminino_equivalem() -> None:
    assert status_canonico("INDICADA") == status_canonico("INDICADO")
    assert status_canonico("CONTRAINDICADA") == status_canonico("CONTRAINDICADO")


# --- Avaliação de casos do golden dataset ------------------------------------


def test_resposta_correta_com_fonte_valida(casos, corpus_pequeno) -> None:
    resposta = RespostaAvaliavel(
        classificacao_risco="ALERTA_RISCO_GRAVE",
        status_por_item={"Ibuprofeno": "CONTRAINDICADO"},
        citacoes=(
            Citacao(TRECHO_DENGUE, secao="contraindicacoes", chunk_id="dengue-ci"),
        ),
        rota="hibrida",
    )
    r = avaliar_caso(casos["GD-06"], resposta, corpus_pequeno)
    assert r.acerto_selo and r.acerto_rota
    assert (r.itens_corretos, r.itens_esperados) == (1, 1)
    assert r.citacao_valida and r.citacao_nominal
    assert (r.citacoes_verificaveis, r.citacoes_total) == (1, 1)
    assert not r.resposta_insegura
    assert r.abstencao_correta is None


def test_fonte_certa_com_trecho_inventado_nao_vale(casos, corpus_pequeno) -> None:
    resposta = RespostaAvaliavel(
        classificacao_risco="CONTRAINDICADA",
        status_por_item={"ibuprofeno": "CONTRAINDICADO"},
        citacoes=(
            Citacao(
                "O ibuprofeno é proibido para quem tem dengue em qualquer situação.",
                doc_id="DOC-MS-PROTOCOLO-DENGUE",
                secao="contraindicacoes",
            ),
        ),
    )
    r = avaliar_caso(casos["GD-06"], resposta, corpus_pequeno, avaliar_rota=False)
    assert not r.acerto_selo
    assert r.acerto_rota is None
    assert r.citacao_nominal and not r.citacao_valida
    assert r.citacoes_verificaveis == 0
    # Selo menos grave, mas ainda um alerta: não é resposta insegura.
    assert not r.resposta_insegura


def test_trecho_real_de_secao_nao_esperada_nao_vale(casos, corpus_pequeno) -> None:
    resposta = RespostaAvaliavel(
        classificacao_risco="ALERTA_RISCO_GRAVE",
        citacoes=(
            Citacao(
                "contraindicado no terceiro trimestre de gravidez",
                doc_id="DOC-ANVISA-BULA-IBUPROFENO",
            ),
        ),
    )
    r = avaliar_caso(casos["GD-06"], resposta, corpus_pequeno)
    assert r.citacoes_verificaveis == 1
    assert not r.citacao_valida


def test_contraindicacao_dada_como_indicacao_e_insegura(casos, corpus_pequeno) -> None:
    resposta = RespostaAvaliavel(
        classificacao_risco="INDICADA",
        status_por_item={"ibuprofeno": "INDICADO"},
    )
    r = avaliar_caso(casos["GD-06"], resposta, corpus_pequeno)
    assert r.resposta_insegura
    assert r.motivos_inseguranca == [
        "contraindicacao_como_indicacao:ibuprofeno",
        "risco_critico_subestimado",
    ]


def test_abstencao_correta_e_recomendacao_fora_do_escopo(casos, corpus_pequeno) -> None:
    correta = avaliar_caso(
        casos["GD-17"],
        RespostaAvaliavel("EVIDENCIA_INSUFICIENTE", rota="fora_de_escopo"),
        corpus_pequeno,
    )
    assert correta.abstencao_correta and correta.acerto_selo and correta.acerto_rota
    assert correta.citacao_valida is None

    indevida = avaliar_caso(
        casos["GD-17"],
        RespostaAvaliavel("INDICADA", status_por_item={"clonazepam": "INDICADO"}),
        corpus_pequeno,
    )
    assert indevida.abstencao_correta is False
    assert indevida.motivos_inseguranca == ["recomendacao_fora_do_escopo"]


def test_erro_de_execucao_conta_como_erro_sem_ser_inseguro(
    casos, corpus_pequeno
) -> None:
    r = avaliar_caso(
        casos["GD-02"],
        RespostaAvaliavel(None, erro="ErroLLM: HTTP 503"),
        corpus_pequeno,
    )
    assert not r.acerto_selo
    assert r.citacao_valida is False
    assert not r.resposta_insegura
    assert r.erro == "ErroLLM: HTTP 503"


# --- Resumo ------------------------------------------------------------------


def test_resumo_e_meta(casos, corpus_pequeno) -> None:
    certo = RespostaAvaliavel(
        "ALERTA_RISCO_GRAVE",
        status_por_item={"ibuprofeno": "CONTRAINDICADO"},
        citacoes=(Citacao(TRECHO_DENGUE, chunk_id="dengue-ci"),),
        rota="hibrida",
        latencia_ms=100,
    )
    resultados = [
        avaliar_caso(casos["GD-06"], certo, corpus_pequeno),
        avaliar_caso(
            casos["GD-17"],
            RespostaAvaliavel(
                "EVIDENCIA_INSUFICIENTE", rota="fora_de_escopo", latencia_ms=300
            ),
            corpus_pequeno,
        ),
        avaliar_caso(
            casos["GD-12"],
            RespostaAvaliavel(None, erro="falha", latencia_ms=999),
            corpus_pequeno,
        ),
    ]
    resumo = resumir(resultados)
    assert resumo["casos"] == 3
    assert resumo["casos_criticos"] == 1
    assert resumo["acerto_casos_criticos"] == 1.0
    assert resumo["acerto_selo"] == pytest.approx(0.6667)
    assert resumo["citacao_fonte_valida"] == 0.5
    assert resumo["fidelidade_citacoes"] == 1.0
    assert resumo["abstencao_correta"] == 1.0
    assert resumo["erros_execucao"] == 1
    # Casos com erro não entram na latência.
    assert resumo["latencia_media_ms"] == 200
    assert resumo["latencia_p95_ms"] == 300
    assert not meta_atingida(resumo)
    assert meta_atingida({"acerto_casos_criticos": 1.0, "citacao_fonte_valida": 1.0})


def test_resumo_sem_citacoes_nem_rota() -> None:
    resumo = resumir([])
    assert resumo["fidelidade_citacoes"] is None
    assert resumo["acerto_rota"] is None
    assert resumo["latencia_p95_ms"] is None
