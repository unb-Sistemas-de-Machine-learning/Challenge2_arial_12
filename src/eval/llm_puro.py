"""Baseline "LLM puro (sem RAG)" do benchmark da issue #18.

O mesmo LLM do sistema (cliente compatível com OpenAI, temperatura 0) responde
à consulta só com o próprio conhecimento. Para a comparação ser justa, o prompt
traz o mesmo escopo, os mesmos selos e o catálogo de documentos oficiais do
corpus (só ``doc_id``, órgão e título), mas **nenhum trecho** desses documentos.
Assim o benchmark mede a fidelidade do conteúdo, não o conhecimento dos IDs.

Se o JSON vier inválido, o baseline tem a mesma segunda chance que o roteador:
uma nova tentativa com a lista de erros. Depois disso, a resposta conta como
inválida (``SaidaInvalidaLLMPuro``).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.agents.estruturador_roteador import mensagens_de_correcao
from src.agents.llm import ClienteLLM, ErroSaidaForaDoSchema, Mensagem
from src.agents.schemas import ClassificacaoRisco, EntradaConsulta, Secao
from src.rag.catalogo import Catalogo

VERSAO_PROMPT_LLM_PURO = "llm-puro-v1.0.0"
MAX_TENTATIVAS = 2
DIR_PROMPTS = Path(__file__).with_name("prompts") / "llm_puro" / "v1"

_CERCA_JSON = re.compile(r"^```(?:json)?\s*|\s*```$")

StatusItem = Literal[
    "INDICADA",
    "CONTRAINDICADA",
    "INDICADO",
    "CONTRAINDICADO",
    "AVALIAR_COM_MEDICO",
]


class _Modelo(BaseModel):
    # Campos extras não invalidam a resposta: o baseline é avaliado pelo que
    # responde, não pela disciplina de formato.
    model_config = ConfigDict(extra="ignore")


class ItemAvaliadoLLM(_Modelo):
    item: str = Field(min_length=1)
    status: StatusItem
    justificativa: str = ""


class FonteCitadaLLM(_Modelo):
    doc_id: str | None = None
    orgao_emissor: str | None = None
    titulo_documento: str | None = None
    secao: str | None = None
    trecho_literal: str = ""


class RespostaLLMPuro(_Modelo):
    classificacao_risco: ClassificacaoRisco
    resumo_decisao: str = Field(min_length=1)
    itens_avaliados: list[ItemAvaliadoLLM] = Field(default_factory=list)
    orientacoes: list[str] = Field(default_factory=list)
    fontes_citadas: list[FonteCitadaLLM] = Field(default_factory=list)


class SaidaInvalidaLLMPuro(Exception):
    """O LLM respondeu duas vezes fora do schema."""


@dataclass(frozen=True)
class ExecucaoLLMPuro:
    resposta: RespostaLLMPuro
    latencia_ms: int
    tentativas: int


def prompt_sistema(catalogo: Catalogo) -> str:
    """Prompt de sistema preenchido. Não traz dados da consulta."""
    return _molde("sistema").substitute(
        versao_prompt=VERSAO_PROMPT_LLM_PURO,
        secoes=", ".join(f"`{secao}`" for secao in get_args(Secao)),
        catalogo=_catalogo_markdown(catalogo),
        schema_saida=json.dumps(
            RespostaLLMPuro.model_json_schema(), ensure_ascii=False, indent=2
        ),
    )


def mensagens_llm_puro(entrada: EntradaConsulta, catalogo: Catalogo) -> list[Mensagem]:
    """Monta as mensagens de sistema e de usuário do baseline."""
    entrada_json = json.dumps(
        entrada.model_dump(mode="json", exclude={"request_id"}),
        ensure_ascii=False,
        indent=2,
    )
    return [
        {"role": "system", "content": prompt_sistema(catalogo)},
        {
            "role": "user",
            "content": _molde("usuario").substitute(entrada_json=entrada_json),
        },
    ]


def responder_llm_puro(
    entrada: EntradaConsulta | dict, cliente: ClienteLLM, catalogo: Catalogo
) -> ExecucaoLLMPuro:
    """Pede a resposta ao LLM sem RAG. Levanta ``ErroLLM`` se o provedor falhar
    e ``SaidaInvalidaLLMPuro`` se a resposta vier duas vezes fora do schema
    (contando as gerações que o provedor recusa, ``ErroSaidaForaDoSchema``)."""
    inicio = time.perf_counter()
    entrada = EntradaConsulta.model_validate(entrada)
    mensagens = mensagens_llm_puro(entrada, catalogo)
    schema = RespostaLLMPuro.model_json_schema()
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            texto: str | None = cliente.gerar_json(
                mensagens, schema, "resposta_llm_puro"
            )
            resposta = _validar(texto)
        except ErroSaidaForaDoSchema as erro:
            # Geração recusada pelo provedor: mesma segunda chance do roteador.
            mensagens = mensagens_de_correcao(mensagens, erro.geracao, str(erro))
            continue
        except SaidaInvalidaLLMPuro as erro:
            mensagens = mensagens_de_correcao(mensagens, texto, str(erro))
            continue
        return ExecucaoLLMPuro(
            resposta=resposta,
            latencia_ms=round((time.perf_counter() - inicio) * 1000),
            tentativas=tentativa,
        )
    raise SaidaInvalidaLLMPuro("O LLM não devolveu um JSON válido.")


def _molde(parte: Literal["sistema", "usuario"]) -> Template:
    return Template((DIR_PROMPTS / f"{parte}.md").read_text(encoding="utf-8"))


def _catalogo_markdown(catalogo: Catalogo) -> str:
    linhas = [
        "| `doc_id` | `orgao_emissor` | `titulo_documento` |",
        "| :--- | :--- | :--- |",
    ]
    for fonte in catalogo.fontes:
        linhas.append(
            f"| `{fonte.doc_id}` | `{fonte.orgao_emissor}` | {fonte.titulo_documento} |"
        )
    return "\n".join(linhas)


def _validar(texto: str) -> RespostaLLMPuro:
    try:
        dados = json.loads(_CERCA_JSON.sub("", texto.strip()))
    except json.JSONDecodeError as erro:
        raise SaidaInvalidaLLMPuro(f"JSON inválido: {erro.msg}.") from erro
    try:
        return RespostaLLMPuro.model_validate(dados)
    except ValidationError as erro:
        problemas = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'raiz'}: {e['msg']}"
            for e in erro.errors()
        )
        raise SaidaInvalidaLLMPuro(problemas) from erro
