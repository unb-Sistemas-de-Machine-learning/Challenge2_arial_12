"""Testes unitários e de integração do motor de recuperação semântica (issue #14)."""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from pathlib import Path

import chromadb
import pytest
from chromadb.config import Settings
from pydantic import ValidationError

from src.agents.schemas import (
    EntidadesNormalizadas,
    FiltrosRag,
    SaidaEstruturadorRoteador,
)
from src.rag.catalogo import Catalogo, sha256_arquivo
from src.rag.config import NOME_COLECAO
from src.rag.indexacao import (
    ConfigModelo,
    EmbedderDeterministico,
    gravar_indice,
)
from src.rag.ingestao import Caminhos, executar
from src.rag.metadados import Chunk, MetadadosChunk
from src.rag.recuperacao import (
    ErroIndiceIndisponivel,
    ErroModeloIncompativel,
    FiltrosBusca,
    Recuperador,
    ResultadoBusca,
    TrechoRecuperado,
    buscar,
    main,
    normalizar_filtros,
)
from tests.rag.test_rag_pipeline import BULA, PROTOCOLO, criar_pdf, fonte


class EmbedderTopicos:
    """Embedder determinístico em 4 eixos semânticos para testar scores exatos.

    Eixos: [0] vacina/gestação, [1] ibuprofeno/bula, [2] dengue/protocolo,
    [3] malária/protocolo. Consultas fora de tópico caem no eixo [4] (ortogonal,
    similaridade cosseno = 0,0 com todos os chunks indexados).
    """

    nome = "teste/topicos-5d"
    config = ConfigModelo("passage: ", "query: ")

    def _vetor(self, texto: str) -> list[float]:
        baixo = texto.lower()
        eixos = [
            1.0
            if any(p in baixo for p in ("vacina", "dtpa", "febre amarela", "gestant"))
            else 0.0,
            1.0
            if any(p in baixo for p in ("ibuprofeno", "bula", "anti-inflam"))
            else 0.0,
            1.0 if any(p in baixo for p in ("dengue", "alarme", "hidrata")) else 0.0,
            1.0
            if any(p in baixo for p in ("malária", "malaria", "plasmodium"))
            else 0.0,
            0.0,
        ]
        if sum(eixos) == 0.0:
            eixos[4] = 1.0
        norma = math.sqrt(sum(v * v for v in eixos))
        return [v / norma for v in eixos]

    def passagens(self, textos: Sequence[str]) -> list[list[float]]:
        return [self._vetor(t) for t in textos]

    def consulta(self, texto: str) -> list[float]:
        return self._vetor(texto)


def _chunk(
    chunk_id: str,
    texto: str,
    *,
    orgao: str,
    titulo: str,
    categoria: str,
    secao: str,
    publico: list[str],
    doc_id: str,
    entidade: str,
    pagina: int = 1,
) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        texto=texto,
        metadados=MetadadosChunk(
            orgao_emissor=orgao,  # type: ignore[arg-type]
            titulo_documento=titulo,
            categoria=categoria,  # type: ignore[arg-type]
            secao=secao,  # type: ignore[arg-type]
            publico_alvo=publico,  # type: ignore[arg-type]
            doc_id=doc_id,
            entidade_principal=entidade,
            versao_ingestao="corpus-v1.0.0",
            data_publicacao="2026-10",
            pagina_origem=pagina,
            url_referencia="https://www.gov.br/saude/",
        ),
    )


@pytest.fixture
def indice_topicos(tmp_path: Path) -> tuple[Path, EmbedderTopicos]:
    """Base vetorial persistida cobrindo vacinas, bulas e protocolos."""
    embedder = EmbedderTopicos()
    chunks = [
        _chunk(
            "ms-calendario-dtpa-p02-c01",
            "A vacina dTpa é indicada para todas as gestantes a partir da 20ª semana.",
            orgao="MINISTERIO_DA_SAUDE",
            titulo="Instrução Normativa do Calendário Nacional de Vacinação 2026",
            categoria="calendario_vacinal",
            secao="esquema_vacinal",
            publico=["adulto", "gestante"],
            doc_id="DOC-MS-CALENDARIO-2026",
            entidade="dtpa",
            pagina=2,
        ),
        _chunk(
            "ms-nt-febre-amarela-p03-c01",
            "A vacina febre amarela é contraindicada durante a gestação como regra geral.",
            orgao="MINISTERIO_DA_SAUDE",
            titulo="Nota Técnica Conjunta nº 27/2025 (febre amarela)",
            categoria="nota_tecnica",
            secao="contraindicacoes",
            publico=["geral", "gestante"],
            doc_id="DOC-MS-NT-FEBRE-AMARELA",
            entidade="febre_amarela",
            pagina=3,
        ),
        _chunk(
            "anvisa-bula-qdenga-p04-c01",
            "Esta vacina da dengue atenuada é contraindicada para mulheres gestantes.",
            orgao="ANVISA",
            titulo="Bula do paciente - Qdenga (vacina dengue atenuada)",
            categoria="bula_vacina",
            secao="gravidez_e_lactacao",
            publico=["geral", "gestante"],
            doc_id="DOC-ANVISA-BULA-VACINA-DENGUE",
            entidade="dengue",
            pagina=4,
        ),
        _chunk(
            "anvisa-bula-ibuprofeno-p03-c01",
            "Ibuprofeno é um anti-inflamatório contraindicado em caso de suspeita de dengue.",
            orgao="ANVISA",
            titulo="Bula do paciente - Ibuprofeno 600 mg",
            categoria="bula_medicamento",
            secao="contraindicacoes",
            publico=["geral", "pacientes_com_dengue"],
            doc_id="DOC-ANVISA-BULA-IBUPROFENO",
            entidade="ibuprofeno",
            pagina=3,
        ),
        _chunk(
            "ms-protocolo-dengue-p31-c01",
            "No manejo da dengue, orientar hidratação oral vigorosa e monitorar sinais de alarme.",
            orgao="MINISTERIO_DA_SAUDE",
            titulo="Dengue: diagnóstico e manejo clínico (6ª edição)",
            categoria="protocolo_clinico",
            secao="manejo_clinico",
            publico=["geral", "pacientes_com_dengue"],
            doc_id="DOC-MS-PROTOCOLO-DENGUE",
            entidade="dengue",
            pagina=31,
        ),
        _chunk(
            "ms-guia-malaria-p22-c01",
            "Em suspeita de malária por Plasmodium, iniciar tratamento oficial após confirmação.",
            orgao="MINISTERIO_DA_SAUDE",
            titulo="Guia de tratamento da malária no Brasil (3ª edição)",
            categoria="protocolo_clinico",
            secao="manejo_clinico",
            publico=["geral", "pacientes_com_malaria"],
            doc_id="DOC-MS-GUIA-MALARIA",
            entidade="malaria",
            pagina=22,
        ),
    ]
    embeddings = embedder.passagens([c.texto for c in chunks])
    dir_vs = tmp_path / "vectorstore"
    gravar_indice(
        chunks,
        embeddings,
        dir_vs,
        metadados_colecao={
            "versao_corpus": "corpus-v1.0.0",
            "hash_indice": "abc123hash",
            "modelo_embedding": embedder.nome,
            "prefixo_consulta": embedder.config.prefixo_consulta,
            "parcial": False,
        },
    )
    return dir_vs, embedder


# --- Critério 1: retorno estruturado com campos obrigatórios -----------------


def test_busca_retorna_estrutura_completa_e_ordenada(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "Posso tomar ibuprofeno com suspeita de dengue?",
        k=3,
        threshold=0.5,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )

    assert not resultado.evidencia_insuficiente
    assert resultado.versao_indice == "corpus-v1.0.0"
    assert resultado.hash_indice == "abc123hash"
    assert len(resultado.resultados) >= 2
    assert resultado.resultados[0].chunk_id == "anvisa-bula-ibuprofeno-p03-c01"
    assert resultado.resultados[0].score == pytest.approx(1.0)

    scores = [item.score for item in resultado.resultados]
    assert scores == sorted(scores, reverse=True)

    primeiro = resultado.resultados[0]
    assert (
        primeiro.texto_literal
        == "Ibuprofeno é um anti-inflamatório contraindicado em caso de suspeita de dengue."
    )
    assert primeiro.fonte_oficial == "Bula do paciente - Ibuprofeno 600 mg"
    assert primeiro.orgao_emissor == "ANVISA"
    assert primeiro.categoria == "bula_medicamento"
    assert 0.0 <= primeiro.score <= 1.0


def test_conversao_para_evidencias_dos_agentes(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "Vacina dTpa para gestante",
        filtros="vacina",
        k=2,
        threshold=0.5,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    evidencias = resultado.para_evidencias()
    assert len(evidencias) == len(resultado.resultados)
    assert evidencias[0].evidencia_id == "EV-01"
    assert evidencias[0].titulo_documento == resultado.resultados[0].fonte_oficial
    assert evidencias[0].trecho_literal == resultado.resultados[0].texto_literal
    assert evidencias[0].score_similaridade == resultado.resultados[0].score


# --- Critério 2: filtragem por metadados (vacina, medicamento, protocolo) ----


def test_filtro_vacina_restringe_a_documentos_vacinais(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "dengue gestante vacina ibuprofeno",
        filtros="vacina",
        k=10,
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert not resultado.evidencia_insuficiente
    categorias = {item.categoria for item in resultado.resultados}
    assert categorias == {"calendario_vacinal", "nota_tecnica", "bula_vacina"}
    assert "bula_medicamento" not in categorias
    assert "protocolo_clinico" not in categorias


def test_filtro_medicamento_restringe_a_bulas(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "ibuprofeno dengue",
        filtros="medicamento",
        k=10,
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert len(resultado.resultados) == 1
    assert resultado.resultados[0].categoria == "bula_medicamento"
    assert resultado.resultados[0].orgao_emissor == "ANVISA"


def test_filtro_protocolo_doenca_restringe_a_protocolos(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "dengue malária manejo",
        filtros="protocolo_doenca",
        k=10,
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert len(resultado.resultados) == 2
    assert {item.categoria for item in resultado.resultados} == {"protocolo_clinico"}


def test_filtro_combinado_medicamento_e_protocolo_exclui_vacinas(
    indice_topicos,
) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "dengue ibuprofeno vacina",
        filtros=["medicamento", "protocolo_doenca"],
        k=10,
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    categorias = {item.categoria for item in resultado.resultados}
    assert categorias == {"bula_medicamento", "protocolo_clinico"}


def test_filtro_com_filtros_rag_e_roteamento_da_issue_13(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    roteamento = SaidaEstruturadorRoteador(
        request_id="req-01",
        rota_definida="triagem_vacinal",
        agentes_alvo=["agente_triagem_vacinal"],
        entidades_normalizadas=EntidadesNormalizadas(vacinas=["febre_amarela"]),
        filtros_rag_recomendados=FiltrosRag(
            categorias=["calendario_vacinal", "nota_tecnica", "bula_vacina"],
            secoes_prioritarias=["contraindicacoes", "gravidez_e_lactacao"],
            publico_alvo=["gestante"],
        ),
        dentro_do_escopo_mvp=True,
        entrada_suficiente=True,
    )
    recuperador = Recuperador(dir_vs, embedder=embedder)

    resultado_roteamento = recuperador.buscar(
        "vacina febre amarela gestante",
        filtros=FiltrosBusca.de_roteamento(roteamento),
        threshold=0.5,
    )
    assert {r.secao for r in resultado_roteamento.resultados} <= {
        "contraindicacoes",
        "gravidez_e_lactacao",
    }
    assert all("gestante" in r.publico_alvo for r in resultado_roteamento.resultados)

    resultado_direto = recuperador.buscar(
        "vacina febre amarela gestante",
        filtros=roteamento.filtros_rag_recomendados,
        threshold=0.5,
    )
    assert [r.chunk_id for r in resultado_direto.resultados] == [
        r.chunk_id for r in resultado_roteamento.resultados
    ]


def test_filtro_por_dicionario_com_atalhos_orgao_e_entidade(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "vacina dengue gestante",
        filtros={
            "tipo": "vacina",
            "orgao_emissor": "ANVISA",
            "entidade": "dengue",
            "publico_alvo": "gestante",
        },
        threshold=0.5,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert [r.chunk_id for r in resultado.resultados] == ["anvisa-bula-qdenga-p04-c01"]


def test_filtro_com_intersecao_vazia_retorna_evidencia_insuficiente(
    indice_topicos,
) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "ibuprofeno",
        filtros=FiltrosBusca(tipos=["vacina"], categorias=["bula_medicamento"]),
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert resultado.evidencia_insuficiente is True
    assert resultado.resultados == []
    assert resultado.total_candidatos == 0
    assert resultado.melhor_score is None


def test_normalizar_filtros_rejeita_chaves_duplicadas_ou_invalidas() -> None:
    with pytest.raises(ValueError, match="Filtro duplicado"):
        normalizar_filtros({"tipo": "vacina", "tipos": ["medicamento"]})
    with pytest.raises(ValidationError):
        normalizar_filtros("tipo_inexistente")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        normalizar_filtros({"campo_invalido": "x"})


# --- Critério 3: threshold e flag explícita evidencia_insuficiente -----------


def test_sinaliza_evidencia_insuficiente_abaixo_do_threshold(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "Qual a dose de clonazepam para insônia?",
        k=5,
        threshold=0.5,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert resultado.evidencia_insuficiente is True
    assert resultado.resultados == []
    assert resultado.total_candidatos > 0
    assert resultado.melhor_score == pytest.approx(0.0)


def test_threshold_filtra_trechos_abaixo_do_limiar(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    recuperador = Recuperador(dir_vs, embedder=embedder)

    # Query só no eixo de dengue -> protocolo dengue tem score=1.0;
    # bula ibuprofeno e bula qdenga combinam 2 eixos -> score=1/sqrt(2) ≈ 0.7071.
    estrito = recuperador.buscar("hidratação sinais de alarme dengue", threshold=0.85)
    assert not estrito.evidencia_insuficiente
    assert [r.chunk_id for r in estrito.resultados] == ["ms-protocolo-dengue-p31-c01"]

    permissivo = recuperador.buscar(
        "hidratação sinais de alarme dengue", threshold=0.70
    )
    assert len(permissivo.resultados) == 3
    assert all(r.score >= 0.70 for r in permissivo.resultados)

    limitado = recuperador.buscar(
        "hidratação sinais de alarme dengue", k=2, threshold=0.70
    )
    assert len(limitado.resultados) == 2
    assert limitado.resultados[0].chunk_id == "ms-protocolo-dengue-p31-c01"


def test_filtro_multiplo_publico_alvo_usa_or_no_chroma(indice_topicos) -> None:
    dir_vs, embedder = indice_topicos
    resultado = buscar(
        "dengue malária manejo",
        filtros={
            "tipo": "protocolo_doenca",
            "publico_alvo": ["pacientes_com_dengue", "pacientes_com_malaria"],
        },
        k=5,
        threshold=0.1,
        dir_vectorstore=dir_vs,
        embedder=embedder,
    )
    assert {r.chunk_id for r in resultado.resultados} == {
        "ms-protocolo-dengue-p31-c01",
        "ms-guia-malaria-p22-c01",
    }


def test_colecao_vazia_retorna_evidencia_insuficiente(tmp_path: Path) -> None:
    dir_vs = tmp_path / "vs_vazio"
    cliente = chromadb.PersistentClient(
        path=str(dir_vs), settings=Settings(anonymized_telemetry=False)
    )
    cliente.create_collection(
        NOME_COLECAO,
        metadata={"hnsw:space": "cosine", "modelo_embedding": EmbedderTopicos.nome},
        embedding_function=None,
    )
    resultado = buscar(
        "ibuprofeno",
        dir_vectorstore=dir_vs,
        embedder=EmbedderTopicos(),
        threshold=0.5,
    )
    assert resultado.evidencia_insuficiente is True
    assert resultado.resultados == []
    assert resultado.total_candidatos == 0


def test_resultado_busca_exige_coerencia_da_flag_evidencia_insuficiente() -> None:
    with pytest.raises(ValidationError):
        ResultadoBusca(
            query="ibuprofeno",
            resultados=[],
            evidencia_insuficiente=False,
            threshold=0.75,
            k=5,
        )
    trecho = TrechoRecuperado(
        texto_literal="A vacina dTpa é indicada para gestantes a partir da 20ª semana.",
        fonte_oficial="Calendário Nacional 2026",
        orgao_emissor="MINISTERIO_DA_SAUDE",
        categoria="calendario_vacinal",
        score=0.9,
        chunk_id="ms-calendario-dtpa-p02-c01",
        doc_id="DOC-MS-CALENDARIO-2026",
        secao="esquema_vacinal",
        publico_alvo=["gestante"],
        entidade_principal="dtpa",
    )
    with pytest.raises(ValidationError):
        ResultadoBusca(
            query="dtpa",
            resultados=[trecho],
            evidencia_insuficiente=True,
            threshold=0.75,
            k=5,
        )


def test_threshold_via_variavel_de_ambiente(
    indice_topicos, monkeypatch: pytest.MonkeyPatch
) -> None:
    dir_vs, embedder = indice_topicos
    monkeypatch.setenv("EVIDENCIA_RAG_THRESHOLD", "0.95")
    recuperador = Recuperador(dir_vs, embedder=embedder)
    assert recuperador.threshold_padrao == pytest.approx(0.95)

    monkeypatch.setenv("EVIDENCIA_RAG_THRESHOLD", "1.5")
    with pytest.raises(ValueError, match="EVIDENCIA_RAG_THRESHOLD"):
        _ = recuperador.threshold_padrao


# --- Integração ponta a ponta com o pipeline da issue #11 --------------------


def test_integracao_com_pipeline_ingestao_issue_11(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    criar_pdf(raw / "bula.pdf", BULA)
    criar_pdf(raw / "protocolo.pdf", PROTOCOLO)
    catalogo = Catalogo.model_validate(
        {
            "versao_corpus": "corpus-v0.0.1",
            "fontes": [
                fonte(
                    "DOC-ANVISA-BULA-TESTE",
                    "anvisa-bula-teste",
                    "bula.pdf",
                    "bula_medicamento",
                    sha256_arquivo(raw / "bula.pdf"),
                ),
                fonte(
                    "DOC-MS-PROTOCOLO-TESTE",
                    "ms-protocolo-teste",
                    "protocolo.pdf",
                    "protocolo_clinico",
                    sha256_arquivo(raw / "protocolo.pdf"),
                    publico_alvo=["geral", "pacientes_com_dengue"],
                    secao_padrao="manejo_clinico",
                    regras_secao=[
                        {"padrao": "sinais de alarme", "secao": "sinais_de_alarme"},
                        {"padrao": "diagn[óo]stico diferencial", "secao": "descartar"},
                    ],
                ),
            ],
        }
    )
    caminhos = Caminhos(
        raw=raw,
        processed=tmp_path / "processed",
        vectorstore=tmp_path / "vectorstore",
        manifests=tmp_path / "manifests",
    )
    embedder = EmbedderDeterministico()
    ingestao = executar(catalogo, caminhos, embedder)

    recuperador = Recuperador(caminhos.vectorstore, embedder=embedder)
    assert recuperador.versao_indice == "corpus-v0.0.1"
    assert recuperador.hash_indice == ingestao.manifesto["hash_indice"]
    assert recuperador.total_chunks == len(ingestao.chunks)

    res_bula = recuperador.buscar(
        "contraindicado dengue", filtros="medicamento", k=5, threshold=0.0
    )
    assert not res_bula.evidencia_insuficiente
    assert all(r.categoria == "bula_medicamento" for r in res_bula.resultados)
    assert all(r.orgao_emissor == "ANVISA" for r in res_bula.resultados)

    res_vacina = recuperador.buscar("vacina", filtros="vacina", k=5, threshold=0.0)
    assert res_vacina.evidencia_insuficiente is True


# --- Validações de erro, LGPD e CLI ------------------------------------------


def test_erros_de_indice_modelo_e_parametros(indice_topicos, tmp_path: Path) -> None:
    dir_vs, embedder = indice_topicos

    with pytest.raises(ErroIndiceIndisponivel):
        Recuperador(tmp_path / "nao_existe", embedder=embedder)

    with pytest.raises(ErroIndiceIndisponivel):
        Recuperador(dir_vs, nome_colecao="colecao_inexistente", embedder=embedder)

    with pytest.raises(ErroModeloIncompativel):
        Recuperador(dir_vs, embedder=EmbedderDeterministico())

    recuperador = Recuperador(dir_vs, embedder=embedder)
    with pytest.raises(ValueError, match="query"):
        recuperador.buscar("   ")
    with pytest.raises(ValueError, match="k"):
        recuperador.buscar("dengue", k=0)
    with pytest.raises(ValueError, match="k"):
        recuperador.buscar("dengue", k=True)
    with pytest.raises(ValueError, match="threshold"):
        recuperador.buscar("dengue", threshold=1.2)


def test_log_estruturado_nao_expoe_texto_da_consulta_lgpd(
    indice_topicos, caplog: pytest.LogCaptureFixture
) -> None:
    dir_vs, embedder = indice_topicos
    texto_sensivel = "Maria Silva CPF 123.456.789-00 gestante quer tomar ibuprofeno"
    with caplog.at_level(logging.INFO, logger="src.rag.recuperacao"):
        buscar(
            texto_sensivel,
            filtros="medicamento",
            threshold=0.5,
            dir_vectorstore=dir_vs,
            embedder=embedder,
        )

    assert caplog.records
    registro = caplog.records[-1].registro_execucao  # type: ignore[attr-defined]
    assert registro["evento"] == "recuperacao_concluida"
    assert registro["evidencia_insuficiente"] is False
    assert "Maria Silva" not in caplog.text
    assert "123.456.789-00" not in caplog.text


def test_cli_retorna_json_valido_e_trata_indice_ausente(
    indice_topicos,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dir_vs, embedder = indice_topicos
    monkeypatch.setattr(
        "src.rag.recuperacao.EmbedderFastEmbed", lambda *_a, **_kw: embedder
    )

    codigo = main(
        [
            "Posso tomar ibuprofeno na dengue?",
            "--tipo",
            "medicamento",
            "--k",
            "2",
            "--threshold",
            "0.5",
            "--vectorstore",
            str(dir_vs),
            "--json",
        ]
    )
    assert codigo == 0
    saida = ResultadoBusca.model_validate_json(capsys.readouterr().out)
    assert not saida.evidencia_insuficiente
    assert saida.resultados[0].categoria == "bula_medicamento"

    codigo_texto = main(
        [
            "clonazepam",
            "--threshold",
            "0.5",
            "--vectorstore",
            str(dir_vs),
        ]
    )
    assert codigo_texto == 0
    assert "evidencia_insuficiente=True" in capsys.readouterr().out

    codigo_erro = main(["dengue", "--vectorstore", str(tmp_path / "sem_indice")])
    assert codigo_erro == 1
    assert "Falha na recuperação" in capsys.readouterr().err
