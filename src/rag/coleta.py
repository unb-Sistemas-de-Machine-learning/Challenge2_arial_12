"""Monitor das fontes oficiais: detecta PDFs alterados na origem.

Baixa cada fonte do catálogo cuja URL serve o PDF direto (Ministério da Saúde,
no gov.br), compara o sha256 com o registrado e, se mudou, guarda o PDF novo
para revisão. Sem ``--aplicar``, não altera ``data/raw/`` nem o catálogo. Com
ele (uso do workflow), a troca entra por PR e passa pela mesma aprovação
humana da reindexação.

O Bulário da Anvisa não permite download automatizado confiável
(``data/README.md``). Essas fontes aparecem como ``manual`` no relatório.

Uso, na raiz do repositório::

    uv run python -m src.rag.coleta --saida data/candidatos/coleta
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import requests

from src.rag import config
from src.rag.catalogo import Fonte, carregar_catalogo

Estado = Literal["inalterada", "alterada", "manual", "erro"]
Baixador = Callable[[str], bytes]

HOSTS_MANUAIS = frozenset({"consultas.anvisa.gov.br"})
TAMANHO_MAXIMO = 50 * 1024 * 1024
TEMPO_LIMITE = 60
AGENTE = "EvidencIA-Saude-monitor/1.0"


class ErroDownload(Exception):
    """O download passou do tamanho máximo."""


def baixar_http(url: str) -> bytes:
    with requests.get(
        url, timeout=TEMPO_LIMITE, headers={"User-Agent": AGENTE}, stream=True
    ) as resposta:
        resposta.raise_for_status()
        conteudo = bytearray()
        for bloco in resposta.iter_content(1 << 20):
            conteudo += bloco
            if len(conteudo) > TAMANHO_MAXIMO:
                raise ErroDownload(f"arquivo maior que {TAMANHO_MAXIMO} bytes.")
    return bytes(conteudo)


@dataclass(frozen=True)
class SituacaoFonte:
    doc_id: str
    estado: Estado
    url: str
    sha256_catalogo: str
    sha256_obtido: str | None = None
    detalhe: str | None = None


def verificar_fonte(fonte: Fonte, baixar: Baixador, dir_saida: Path) -> SituacaoFonte:
    """Compara o PDF publicado com o catálogo; guarda em ``dir_saida`` se mudou."""
    base = {
        "doc_id": fonte.doc_id,
        "url": fonte.url_referencia,
        "sha256_catalogo": fonte.sha256,
    }
    if urlparse(fonte.url_referencia).hostname in HOSTS_MANUAIS:
        return SituacaoFonte(
            estado="manual", detalhe="Bulário da Anvisa: conferir à mão.", **base
        )
    try:
        conteudo = baixar(fonte.url_referencia)
    except (requests.RequestException, ErroDownload) as erro:
        return SituacaoFonte(estado="erro", detalhe=str(erro), **base)
    if not conteudo.startswith(b"%PDF-"):
        return SituacaoFonte(
            estado="erro", detalhe="a URL não devolveu um PDF.", **base
        )
    obtido = hashlib.sha256(conteudo).hexdigest()
    if obtido == fonte.sha256:
        return SituacaoFonte(estado="inalterada", sha256_obtido=obtido, **base)
    dir_saida.mkdir(parents=True, exist_ok=True)
    (dir_saida / fonte.arquivo).write_bytes(conteudo)
    return SituacaoFonte(estado="alterada", sha256_obtido=obtido, **base)


def atualizar_catalogo(texto: str, doc_id: str, sha256: str, coleta: date) -> str:
    """Troca ``sha256`` e ``data_coleta`` da fonte, sem tocar no resto do TOML.

    O ``tomllib`` só lê TOML; reescrever o arquivo apagaria os comentários de
    curadoria. A vigência (``data_verificacao_vigencia``) fica como está: quem
    a confere é a revisão humana do PR.
    """
    blocos = re.split(r"(?m)^(?=\[\[fontes\]\]\s*$)", texto)
    marcador = re.compile(rf'(?m)^doc_id = "{re.escape(doc_id)}"\s*$')
    for indice, bloco in enumerate(blocos):
        if marcador.search(bloco):
            bloco = re.sub(
                r'(?m)^sha256 = "[0-9a-f]{64}"$', f'sha256 = "{sha256}"', bloco, count=1
            )
            bloco = re.sub(
                r"(?m)^data_coleta = .+$",
                f"data_coleta = {coleta.isoformat()}",
                bloco,
                count=1,
            )
            blocos[indice] = bloco
            return "".join(blocos)
    raise KeyError(doc_id)


def relatorio_markdown(situacoes: list[SituacaoFonte]) -> str:
    linhas = ["| Documento | Situação | Detalhe |", "| --- | --- | --- |"]
    linhas += [f"| `{s.doc_id}` | {s.estado} | {s.detalhe or ''} |" for s in situacoes]
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rag.coleta",
        description="Confere se os PDFs oficiais mudaram na origem.",
    )
    parser.add_argument("--catalogo", type=Path, default=config.CAMINHO_CATALOGO)
    parser.add_argument("--raw", type=Path, default=config.DIR_RAW)
    parser.add_argument(
        "--saida", type=Path, required=True, help="PDFs alterados e relatório."
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="Copia os PDFs alterados para --raw e atualiza o catálogo.",
    )
    args = parser.parse_args(argv)

    catalogo = carregar_catalogo(args.catalogo)
    # baixar_http é lido na chamada, para os testes poderem trocá-lo.
    situacoes = [verificar_fonte(f, baixar_http, args.saida) for f in catalogo.fontes]
    args.saida.mkdir(parents=True, exist_ok=True)
    (args.saida / "coleta.json").write_text(
        json.dumps([asdict(s) for s in situacoes], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    relatorio = relatorio_markdown(situacoes)
    (args.saida / "coleta.md").write_text(relatorio, encoding="utf-8")

    alteradas = [s for s in situacoes if s.estado == "alterada"]
    if args.aplicar and alteradas:
        texto = args.catalogo.read_text(encoding="utf-8")
        for situacao in alteradas:
            fonte = catalogo.fonte(situacao.doc_id)
            shutil.copyfile(args.saida / fonte.arquivo, args.raw / fonte.arquivo)
            texto = atualizar_catalogo(
                texto, fonte.doc_id, situacao.sha256_obtido, date.today()
            )
        args.catalogo.write_text(texto, encoding="utf-8")
    print(relatorio, end="")
    print(f"alteradas={len(alteradas)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
