"""Testes do monitor de fontes oficiais (sem rede)."""

from __future__ import annotations

import json
import shutil
import tomllib
from datetime import date

import pytest
import requests

from src.rag import coleta, config
from src.rag.catalogo import Catalogo, carregar_catalogo
from src.rag.coleta import atualizar_catalogo, verificar_fonte

CATALOGO = carregar_catalogo()
CALENDARIO = CATALOGO.fonte("DOC-MS-CALENDARIO-2026")
BULA = CATALOGO.fonte("DOC-ANVISA-BULA-IBUPROFENO")


def test_pdf_igual_ao_catalogo_fica_inalterado(tmp_path) -> None:
    original = (config.DIR_RAW / CALENDARIO.arquivo).read_bytes()
    situacao = verificar_fonte(CALENDARIO, lambda _: original, tmp_path)
    assert situacao.estado == "inalterada"
    assert not any(tmp_path.iterdir())


def test_pdf_diferente_e_guardado_para_revisao(tmp_path) -> None:
    situacao = verificar_fonte(CALENDARIO, lambda _: b"%PDF-1.7 nova edicao", tmp_path)
    assert situacao.estado == "alterada"
    assert situacao.sha256_obtido != CALENDARIO.sha256
    assert (tmp_path / CALENDARIO.arquivo).read_bytes() == b"%PDF-1.7 nova edicao"


def test_resposta_que_nao_e_pdf_vira_erro(tmp_path) -> None:
    situacao = verificar_fonte(
        CALENDARIO, lambda _: b"<html>manutencao</html>", tmp_path
    )
    assert situacao.estado == "erro"
    assert "PDF" in situacao.detalhe


def test_falha_de_rede_vira_erro(tmp_path) -> None:
    def falhar(_):
        raise requests.ConnectionError("sem conexão")

    assert verificar_fonte(CALENDARIO, falhar, tmp_path).estado == "erro"


def test_bula_da_anvisa_nao_e_baixada(tmp_path) -> None:
    def proibido(_):
        pytest.fail("não deveria baixar do Bulário")

    assert verificar_fonte(BULA, proibido, tmp_path).estado == "manual"


def test_atualiza_so_a_fonte_alterada() -> None:
    texto = config.CAMINHO_CATALOGO.read_text(encoding="utf-8")
    novo = atualizar_catalogo(texto, CALENDARIO.doc_id, "b" * 64, date(2026, 12, 14))

    catalogo = Catalogo.model_validate(tomllib.loads(novo))
    fonte = catalogo.fonte(CALENDARIO.doc_id)
    assert fonte.sha256 == "b" * 64
    assert fonte.data_coleta == date(2026, 12, 14)
    outras = [f for f in catalogo.fontes if f.doc_id != CALENDARIO.doc_id]
    assert outras == [f for f in CATALOGO.fontes if f.doc_id != CALENDARIO.doc_id]
    assert "# Catálogo das fontes oficiais" in novo


def test_doc_id_inexistente() -> None:
    with pytest.raises(KeyError):
        atualizar_catalogo("[[fontes]]\n", "DOC-NAO-EXISTE", "b" * 64, date.today())


def test_cli_aplica_alteracao_e_gera_relatorio(tmp_path, monkeypatch, capsys) -> None:
    catalogo = tmp_path / "catalogo_fontes.toml"
    shutil.copyfile(config.CAMINHO_CATALOGO, catalogo)
    raw = tmp_path / "raw"
    shutil.copytree(config.DIR_RAW, raw)
    originais = {f.url_referencia: raw / f.arquivo for f in CATALOGO.fontes}

    def baixar(url):
        if url == CALENDARIO.url_referencia:
            return b"%PDF-1.7 nova edicao"
        return originais[url].read_bytes()

    monkeypatch.setattr(coleta, "baixar_http", baixar)
    saida = tmp_path / "coleta"
    argv = ["--catalogo", str(catalogo), "--raw", str(raw), "--saida", str(saida)]

    assert coleta.main([*argv, "--aplicar"]) == 0

    assert "alteradas=1" in capsys.readouterr().out
    assert (raw / CALENDARIO.arquivo).read_bytes() == b"%PDF-1.7 nova edicao"
    novo = carregar_catalogo(catalogo)
    assert novo.fonte(CALENDARIO.doc_id).sha256 != CALENDARIO.sha256
    estados = {
        s["doc_id"]: s["estado"]
        for s in json.loads((saida / "coleta.json").read_text(encoding="utf-8"))
    }
    assert estados[CALENDARIO.doc_id] == "alterada"
    assert estados[BULA.doc_id] == "manual"
    relatorio = (saida / "coleta.md").read_text(encoding="utf-8")
    assert "| `DOC-MS-CALENDARIO-2026` | alterada |" in relatorio


def test_cli_sem_aplicar_nao_mexe_no_catalogo(tmp_path, monkeypatch) -> None:
    catalogo = tmp_path / "catalogo_fontes.toml"
    shutil.copyfile(config.CAMINHO_CATALOGO, catalogo)
    monkeypatch.setattr(coleta, "baixar_http", lambda _: b"%PDF-1.7 nova edicao")
    argv = ["--catalogo", str(catalogo), "--raw", str(tmp_path / "raw")]

    assert coleta.main([*argv, "--saida", str(tmp_path / "coleta")]) == 0

    assert catalogo.read_bytes() == config.CAMINHO_CATALOGO.read_bytes()
