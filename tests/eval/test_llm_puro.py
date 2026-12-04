import json
import re

import pytest

from src.agents.llm import ErroSaidaForaDoSchema
from src.eval.llm_puro import (
    MAX_TENTATIVAS,
    VERSAO_PROMPT_LLM_PURO,
    SaidaInvalidaLLMPuro,
    mensagens_llm_puro,
    prompt_sistema,
    responder_llm_puro,
)
from src.rag.catalogo import carregar_catalogo

RESPOSTA = {
    "classificacao_risco": "CONTRAINDICADA",
    "resumo_decisao": "Não tome ibuprofeno com suspeita de dengue.",
    "itens_avaliados": [
        {"item": "ibuprofeno", "status": "CONTRAINDICADO", "justificativa": "Risco."}
    ],
    "orientacoes": ["Hidrate-se."],
    "fontes_citadas": [
        {
            "doc_id": "DOC-MS-PROTOCOLO-DENGUE",
            "orgao_emissor": "MINISTERIO_DA_SAUDE",
            "titulo_documento": "Dengue",
            "secao": "contraindicacoes",
            "trecho_literal": "Não usar anti-inflamatórios.",
        }
    ],
    "campo_extra": "ignorado",
}


@pytest.fixture(scope="module")
def catalogo():
    return carregar_catalogo()


def test_prompt_traz_escopo_e_catalogo_mas_nenhum_trecho(catalogo, corpus) -> None:
    sistema = prompt_sistema(catalogo)
    assert VERSAO_PROMPT_LLM_PURO in sistema
    assert not re.search(r"\$(versao_prompt|secoes|catalogo|schema_saida)", sistema)
    for fonte in catalogo.fontes:
        assert fonte.doc_id in sistema
    assert "contraindicacoes" in sistema and "EVIDENCIA_INSUFICIENTE" in sistema
    # O baseline não recebe nenhum texto dos documentos oficiais.
    for chunk in corpus.chunks.values():
        assert chunk.texto[:80] not in sistema


def test_mensagem_de_usuario_traz_a_consulta_sem_request_id(casos, catalogo) -> None:
    entrada = casos["GD-06"].entrada.model_copy(
        update={"request_id": "9f3b1c2e-7b4d-4d62-a2c9-5a8b6f1e4c11"}
    )
    sistema, usuario = mensagens_llm_puro(entrada, catalogo)
    assert sistema["role"] == "system" and usuario["role"] == "user"
    relato = entrada.consulta.relato_textual
    assert relato in usuario["content"]
    assert "request_id" not in usuario["content"]
    # Dados do usuário nunca vão no prompt de sistema.
    assert relato not in sistema["content"]


def test_resposta_valida(casos, catalogo, llm_falso) -> None:
    caso = casos["GD-06"]
    llm = llm_falso(
        {"resposta_llm_puro": {caso.entrada.consulta.relato_textual: RESPOSTA}}
    )
    execucao = responder_llm_puro(caso.entrada, llm, catalogo)
    assert execucao.tentativas == 1
    assert execucao.resposta.classificacao_risco == "CONTRAINDICADA"
    assert execucao.resposta.fontes_citadas[0].secao == "contraindicacoes"


def test_aceita_json_em_bloco_de_codigo(casos, catalogo, llm_falso) -> None:
    caso = casos["GD-06"]
    cercado = "```json\n" + json.dumps(RESPOSTA) + "\n```"
    llm = llm_falso(
        {"resposta_llm_puro": {caso.entrada.consulta.relato_textual: cercado}}
    )
    assert responder_llm_puro(caso.entrada, llm, catalogo).tentativas == 1


def test_segunda_chance_com_os_erros(casos, catalogo, llm_falso) -> None:
    caso = casos["GD-06"]
    relato = caso.entrada.consulta.relato_textual
    invalida = {**RESPOSTA, "classificacao_risco": "TALVEZ"}
    llm = llm_falso({"resposta_llm_puro": {relato: [invalida, RESPOSTA]}})
    execucao = responder_llm_puro(caso.entrada, llm, catalogo)
    assert execucao.tentativas == 2
    correcao = llm.chamadas[1][1][-1]["content"]
    assert "classificacao_risco" in correcao


def test_desiste_depois_de_duas_saidas_invalidas(casos, catalogo, llm_falso) -> None:
    caso = casos["GD-06"]
    relato = caso.entrada.consulta.relato_textual
    llm = llm_falso({"resposta_llm_puro": {relato: "isto não é JSON"}})
    with pytest.raises(SaidaInvalidaLLMPuro):
        responder_llm_puro(caso.entrada, llm, catalogo)
    assert len(llm.chamadas) == MAX_TENTATIVAS


def test_geracao_recusada_pelo_provedor_ganha_segunda_chance(
    casos, catalogo, llm_falso
) -> None:
    caso = casos["GD-06"]
    relato = caso.entrada.consulta.relato_textual
    recusada = ErroSaidaForaDoSchema("HTTP 400: Failed to validate JSON", "{}")
    llm = llm_falso({"resposta_llm_puro": {relato: [recusada, RESPOSTA]}})
    execucao = responder_llm_puro(caso.entrada, llm, catalogo)
    assert execucao.tentativas == 2
    assert llm.chamadas[1][1][-2] == {"role": "assistant", "content": "{}"}


def test_duas_geracoes_recusadas_viram_saida_invalida(
    casos, catalogo, llm_falso
) -> None:
    caso = casos["GD-06"]
    relato = caso.entrada.consulta.relato_textual
    llm = llm_falso({"resposta_llm_puro": {relato: ErroSaidaForaDoSchema("HTTP 400")}})
    with pytest.raises(SaidaInvalidaLLMPuro):
        responder_llm_puro(caso.entrada, llm, catalogo)
    assert len(llm.chamadas) == MAX_TENTATIVAS
