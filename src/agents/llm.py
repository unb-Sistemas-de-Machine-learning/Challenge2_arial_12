"""Cliente de LLM compatível com a API de Chat Completions da OpenAI.

O MVP usa o plano gratuito do **Groq** (ADR-001, custo zero), mas o cliente
serve a qualquer provedor com ``POST /chat/completions`` no padrão OpenAI
(Ollama, Gemini, OpenRouter...): basta trocar as variáveis de ambiente.

Variáveis de ambiente:

* ``EVIDENCIA_LLM_API_KEY`` (ou ``GROQ_API_KEY``): chave do provedor;
* ``EVIDENCIA_LLM_BASE_URL``: URL base (padrão: API do Groq);
* ``EVIDENCIA_LLM_MODELO``: modelo (padrão: ``openai/gpt-oss-20b``);
* ``EVIDENCIA_LLM_MODO_JSON``: ``json_schema`` (padrão, *Structured Output*) ou
  ``json_object`` para modelos sem suporte a schema.

A temperatura é 0: o roteamento precisa ser o mais reprodutível possível.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import requests

BASE_URL_PADRAO = "https://api.groq.com/openai/v1"
MODELO_PADRAO = "openai/gpt-oss-20b"
TIMEOUT_SEGUNDOS = 60
TEMPERATURA = 0
# O plano gratuito do Groq limita tokens por minuto (TPM): uma consulta pode
# precisar esperar até ~1 min pela janela seguinte.
MAX_ESPERAS_LIMITE = 6
ESPERA_MAXIMA_SEGUNDOS = 60.0
# A janela por minuto nunca pede muito mais que 60 s. Uma espera maior vem da
# cota diária (tokens ou requisições por dia): não adianta esperar na consulta.
ESPERA_DE_COTA_SEGUNDOS = 90.0
_TENTE_DE_NOVO_EM = re.compile(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", re.IGNORECASE)

ModoJson = Literal["json_schema", "json_object"]
Mensagem = dict[str, str]


class ErroLLM(Exception):
    """Provedor de LLM indisponível ou sem resposta utilizável.

    A API REST traduz este erro para ``503 SERVICO_INDISPONIVEL`` (Seção 6 do
    contrato). A mensagem nunca traz o conteúdo da consulta.
    """


class ErroSaidaForaDoSchema(ErroLLM):
    """O provedor recusou a geração do modelo por não seguir o JSON Schema.

    No modo ``json_schema``, o Groq valida a saída e responde HTTP 400
    (``json_validate_failed``) em vez de devolvê-la. O provedor está no ar: é a
    saída do modelo que veio inválida, e quem chama pode pedir de novo, como
    faria com um JSON inválido. ``geracao`` traz o texto recusado, quando o
    provedor o devolve.
    """

    def __init__(self, mensagem: str, geracao: str | None = None) -> None:
        super().__init__(mensagem)
        self.geracao = geracao


class ErroCotaEsgotada(ErroLLM):
    """Limite de taxa que uma espera curta não resolve.

    O plano gratuito do Groq também limita tokens e requisições por dia. Quando
    o provedor pede mais de ``ESPERA_DE_COTA_SEGUNDOS`` de espera (ou as esperas
    curtas se esgotam), o erro sobe na hora em vez de prender a consulta.
    ``segundos_para_liberar`` é a espera sugerida pelo provedor, se houver.
    """

    def __init__(
        self, mensagem: str, segundos_para_liberar: float | None = None
    ) -> None:
        super().__init__(mensagem)
        self.segundos_para_liberar = segundos_para_liberar


class ClienteLLM(Protocol):
    """Interface mínima que os agentes usam para falar com um LLM."""

    @property
    def modelo(self) -> str: ...

    def gerar_json(
        self, mensagens: list[Mensagem], schema: dict[str, Any], nome_schema: str
    ) -> str:
        """Devolve o texto da resposta, que deve ser um objeto JSON."""
        ...


@dataclass(frozen=True)
class ConfigLLM:
    api_key: str
    base_url: str = BASE_URL_PADRAO
    modelo: str = MODELO_PADRAO
    modo_json: ModoJson = "json_schema"
    timeout_segundos: float = TIMEOUT_SEGUNDOS

    @classmethod
    def do_ambiente(cls, *, exigir_chave: bool = True) -> ConfigLLM:
        """Lê a configuração; ``exigir_chave=False`` serve para só registrá-la."""
        chave = (
            os.environ.get("EVIDENCIA_LLM_API_KEY") or os.environ.get("GROQ_API_KEY")
        ) or ""
        if exigir_chave and not chave.strip():
            raise ErroLLM(
                "Defina EVIDENCIA_LLM_API_KEY (ou GROQ_API_KEY) para usar o LLM."
            )
        modo = os.environ.get("EVIDENCIA_LLM_MODO_JSON", "json_schema").strip()
        if modo not in ("json_schema", "json_object"):
            raise ErroLLM(
                "EVIDENCIA_LLM_MODO_JSON deve ser json_schema ou json_object."
            )
        return cls(
            api_key=chave.strip(),
            base_url=(
                os.environ.get("EVIDENCIA_LLM_BASE_URL", "").strip().rstrip("/")
                or BASE_URL_PADRAO
            ),
            modelo=os.environ.get("EVIDENCIA_LLM_MODELO", "").strip() or MODELO_PADRAO,
            modo_json=modo,  # type: ignore[arg-type]
        )


class ClienteOpenAICompativel:
    """Cliente HTTP para ``/chat/completions`` com saída em JSON."""

    def __init__(
        self, config: ConfigLLM, sessao: requests.Session | None = None
    ) -> None:
        self._config = config
        self._sessao = sessao or requests.Session()
        # Tempo parado à espera do limite de taxa, para descontar da latência.
        self.segundos_em_espera = 0.0

    @classmethod
    def do_ambiente(cls) -> ClienteOpenAICompativel:
        return cls(ConfigLLM.do_ambiente())

    @property
    def modelo(self) -> str:
        return self._config.modelo

    def _formato_resposta(
        self, schema: dict[str, Any], nome_schema: str
    ) -> dict[str, Any]:
        if self._config.modo_json == "json_object":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {"name": nome_schema, "schema": schema, "strict": False},
        }

    def gerar_json(
        self, mensagens: list[Mensagem], schema: dict[str, Any], nome_schema: str
    ) -> str:
        corpo = {
            "model": self._config.modelo,
            "messages": mensagens,
            "temperature": TEMPERATURA,
            "response_format": self._formato_resposta(schema, nome_schema),
        }
        url = f"{self._config.base_url}/chat/completions"
        cabecalhos = {"Authorization": f"Bearer {self._config.api_key}"}

        for tentativa in range(MAX_ESPERAS_LIMITE + 1):
            try:
                resposta = self._sessao.post(
                    url,
                    json=corpo,
                    headers=cabecalhos,
                    timeout=self._config.timeout_segundos,
                )
            except requests.RequestException as erro:
                raise ErroLLM(
                    f"Falha de conexão com o LLM: {type(erro).__name__}."
                ) from erro

            if resposta.status_code == 429:
                sugerida = _espera_sugerida(resposta)
                curta = sugerida is None or sugerida <= ESPERA_DE_COTA_SEGUNDOS
                if curta and tentativa < MAX_ESPERAS_LIMITE:
                    # Limite por minuto do plano gratuito: espera e tenta de novo.
                    espera = _segundos_de_espera(sugerida, tentativa)
                    self.segundos_em_espera += espera
                    time.sleep(espera)
                    continue
                raise ErroCotaEsgotada(
                    f"O LLM respondeu HTTP 429: {_mensagem_de_erro(resposta)}",
                    sugerida,
                )
            if resposta.status_code >= 400:
                mensagem = (
                    f"O LLM respondeu HTTP {resposta.status_code}: "
                    f"{_mensagem_de_erro(resposta)}"
                )
                erro = _corpo_de_erro(resposta)
                if erro.get("code") == "json_validate_failed":
                    geracao = erro.get("failed_generation")
                    raise ErroSaidaForaDoSchema(
                        mensagem, geracao if isinstance(geracao, str) else None
                    )
                raise ErroLLM(mensagem)
            try:
                conteudo = resposta.json()["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as erro:
                raise ErroLLM("Resposta do LLM fora do formato esperado.") from erro
            if not isinstance(conteudo, str) or not conteudo.strip():
                raise ErroLLM("O LLM devolveu uma resposta vazia.")
            return conteudo

        raise ErroCotaEsgotada("Limite de requisições do LLM excedido.")


def _espera_sugerida(resposta: requests.Response) -> float | None:
    """Espera pedida pelo provedor (mensagem do Groq ou ``retry-after``)."""
    sugestao = _TENTE_DE_NOVO_EM.search(_mensagem_de_erro(resposta))
    if sugestao:
        minutos, valor, unidade = sugestao.groups()
        valor = float(valor) / (1000 if unidade.lower() == "ms" else 1)
        return valor + 60 * int(minutos or 0) + 0.5  # margem para a janela virar
    try:
        return float(resposta.headers.get("retry-after", ""))
    except ValueError:
        return None


def _segundos_de_espera(sugerida: float | None, tentativa: int) -> float:
    valor = sugerida if sugerida is not None else 2.0 * (2**tentativa)
    return min(max(valor, 0.5), ESPERA_MAXIMA_SEGUNDOS)


_ORGANIZACAO = re.compile(r"\borg_[A-Za-z0-9]+")


def _mensagem_de_erro(resposta: requests.Response) -> str:
    """Mensagem do provedor, curta e sem o identificador da conta (vai a logs)."""
    try:
        erro = resposta.json().get("error", {})
        mensagem = erro.get("message") if isinstance(erro, dict) else str(erro)
    except ValueError:
        mensagem = resposta.text
    return _ORGANIZACAO.sub("org_***", mensagem or "sem detalhes")[:300]


def _corpo_de_erro(resposta: requests.Response) -> dict[str, Any]:
    """Objeto ``error`` do corpo da resposta, ou ``{}``."""
    try:
        corpo = resposta.json()
    except ValueError:
        return {}
    erro = corpo.get("error") if isinstance(corpo, dict) else None
    return erro if isinstance(erro, dict) else {}
