from src.agents.citacoes import RegistroDeEvidencias
from src.rag.recuperacao import TrechoRecuperado


def trecho(chunk_id: str) -> TrechoRecuperado:
    return TrechoRecuperado(
        texto_literal=f"Trecho fictício de teste do pedaço {chunk_id}, sem conteúdo clínico.",
        fonte_oficial="Documento fictício de teste",
        orgao_emissor="MINISTERIO_DA_SAUDE",
        categoria="protocolo_clinico",
        score=0.9,
        chunk_id=chunk_id,
        doc_id="DOC-TESTE",
        secao="manejo_clinico",
        publico_alvo=["geral"],
        entidade_principal="teste",
    )


def test_comeca_sem_evidencias() -> None:
    assert RegistroDeEvidencias().evidencias == []


def test_numera_na_ordem_da_primeira_citacao() -> None:
    registro = RegistroDeEvidencias()
    assert registro.citar(trecho("b")) == "EV-01"
    assert registro.citar(trecho("a")) == "EV-02"


def test_mesmo_pedaco_reaproveita_o_codigo() -> None:
    registro = RegistroDeEvidencias()
    assert registro.citar_todos([trecho("a"), trecho("b"), trecho("a")]) == [
        "EV-01",
        "EV-02",
        "EV-01",
    ]
    assert registro.citar(trecho("b")) == "EV-02"


def test_evidencias_saem_na_ordem_e_sem_repeticao() -> None:
    registro = RegistroDeEvidencias()
    registro.citar_todos([trecho("b"), trecho("a"), trecho("b")])
    evidencias = registro.evidencias
    assert [(e.evidencia_id, e.chunk_id) for e in evidencias] == [
        ("EV-01", "b"),
        ("EV-02", "a"),
    ]
    assert evidencias[0].trecho_literal == trecho("b").texto_literal
