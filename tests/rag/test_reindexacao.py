import json

import pytest
from mlflow.exceptions import MlflowException
from mlflow.tracking import MlflowClient

from src.rag import config, ingestao, reindexar
from src.rag.catalogo import ErroIntegridade

_HASH = "a" * 64
_MANIFESTO = {
    "hash_indice": _HASH,
    "parcial": False,
    "versao_corpus": "corpus-v1.0.0",
    "git": {"commit": "b" * 40},
    "modelo_embedding": {"nome": "intfloat/multilingual-e5-large"},
    "parametros_chunking": {},
}
_RESUMO = {
    "metricas": {"hit@5": {"media": 0.9, "ic95": [0.8, 1.0]}},
    "limiar": {"margem": 0.004},
}


@pytest.fixture
def candidato(tmp_path, monkeypatch):
    def gerar(_, saida):
        diretorio = saida / "vectorstore"
        diretorio.mkdir()
        (diretorio / "manifest.json").write_text(
            json.dumps(_MANIFESTO), encoding="utf-8"
        )
        (diretorio / "indice.db").write_bytes(b"snapshot de teste")

    def avaliar(_, saida):
        saida.write_text(json.dumps(_RESUMO), encoding="utf-8")

    monkeypatch.setattr(reindexar, "_gerar_indice", gerar)
    monkeypatch.setattr(reindexar, "_avaliar_recuperacao", avaliar)
    return tmp_path / "candidatos", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}"


def test_registra_metricas_de_recuperacao_no_run_do_candidato(candidato):
    destino, uri = candidato
    registro = reindexar.reindexar(config.CAMINHO_CATALOGO, destino, uri)
    run = MlflowClient(tracking_uri=uri).get_run(registro["run_id"])
    assert run.data.metrics["hit_at_5"] == 0.9
    assert run.data.metrics["margem_limiar"] == 0.004
    assert (destino / _HASH / "recuperacao.json").is_file()


def test_registra_candidato_e_reutiliza_versao_no_mlflow(candidato):
    destino, uri = candidato
    primeiro = reindexar.reindexar(config.CAMINHO_CATALOGO, destino, uri)
    assert reindexar.reindexar(config.CAMINHO_CATALOGO, destino, uri) == primeiro
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    versao = client.get_model_version(
        reindexar.MODELO_REGISTRADO, primeiro["versao_mlflow"]
    )
    assert versao.tags["validacao"] == "pendente"
    assert versao.tags["hash_indice"] == _HASH
    assert versao.run_id == primeiro["run_id"]
    assert versao.current_stage == "None"
    assert client.get_run(versao.run_id).info.status == "FINISHED"
    artefatos = {a.path for a in client.list_artifacts(versao.run_id, "candidato")}
    assert "candidato/vectorstore" in artefatos
    assert "candidato/manifest.json" in artefatos


def test_falha_no_mlflow_preserva_candidato_e_indice_ativo(
    candidato, monkeypatch, tmp_path
):
    destino, uri = candidato
    ativo = tmp_path / "ativo"
    ativo.mkdir()
    original = ativo / "manifest.json"
    original.write_text("índice ativo", encoding="utf-8")
    monkeypatch.setattr(config, "DIR_VECTORSTORE", ativo)

    def indisponivel(*args, **kwargs):
        raise MlflowException("indisponível")

    monkeypatch.setattr(reindexar, "_registrar", indisponivel)
    with pytest.raises(MlflowException, match="indisponível"):
        reindexar.reindexar(config.CAMINHO_CATALOGO, destino, uri)
    assert (destino / _HASH / "manifest.json").is_file()
    assert original.read_text(encoding="utf-8") == "índice ativo"


def test_pdf_divergente_bloqueia_antes_de_reindexar(candidato, tmp_path):
    destino, uri = candidato
    catalogo = tmp_path / "catalogo.toml"
    texto = config.CAMINHO_CATALOGO.read_text(encoding="utf-8")
    inicio = texto.index('sha256 = "') + len('sha256 = "')
    catalogo.write_text(texto[:inicio] + _HASH + texto[inicio + 64 :], encoding="utf-8")
    with pytest.raises(ErroIntegridade, match="sha256 diferente"):
        reindexar.reindexar(catalogo, destino, uri)
    assert not destino.exists()


@pytest.mark.parametrize(("hash_gerado", "codigo"), [(_HASH, 0), ("c" * 64, 1)])
def test_build_valida_hash_sem_sobrescrever_manifesto(
    hash_gerado, codigo, tmp_path, monkeypatch
):
    aprovado = tmp_path / "corpus-v1.0.0.json"
    aprovado.write_text(json.dumps(_MANIFESTO), encoding="utf-8")
    monkeypatch.setattr(config, "DIR_MANIFESTS", tmp_path)
    monkeypatch.setattr(ingestao, "EmbedderFastEmbed", lambda _: object())

    def executar(_, caminhos, *args, **kwargs):
        assert caminhos.manifests is None
        return ingestao.Resultado(
            chunks=[],
            auditoria={},
            manifesto={**_MANIFESTO, "hash_indice": hash_gerado},
        )

    monkeypatch.setattr(ingestao, "executar", executar)
    assert ingestao.main(["--verificar-aprovacao"]) == codigo
    assert json.loads(aprovado.read_text(encoding="utf-8")) == _MANIFESTO
