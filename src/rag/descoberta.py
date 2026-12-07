"""Descoberta de publicações novas do Ministério da Saúde no escopo do corpus.

Lê as listagens do gov.br (notas técnicas e guias do ano), filtra título e
descrição pelos termos das jornadas e lista o que ainda não está no catálogo.
O resultado vira uma issue de curadoria. Documento novo só entra no corpus com
páginas, regras de seção e casos no golden dataset.

Uso, na raiz do repositório::

    uv run python -m src.rag.descoberta --dias 8
    uv run python -m src.rag.descoberta --dias 365   # levantamento inicial
"""

from __future__ import annotations

import argparse
import html
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from src.rag import config
from src.rag.catalogo import carregar_catalogo
from src.rag.coleta import baixar_http

BASE = "https://www.gov.br/saude/pt-br"
LISTAGENS = (
    BASE + "/centrais-de-conteudo/publicacoes/notas-tecnicas/{ano}",
    BASE + "/composicao/svsa/pni/notas-tecnicas/{ano}",
    BASE + "/centrais-de-conteudo/publicacoes/guias-e-manuais/{ano}",
)
MAX_PAGINAS = 20
# Sem acento e em minúsculas, como sai de ``normalizar``.
TERMOS = (
    "gestante",
    "gestacao",
    "gravidez",
    "gravida",
    "puerpera",
    "lactante",
    "amamenta",
    "dtpa",
    "febre amarela",
    "dengue",
    "influenza",
    "gripe",
    "oseltamivir",
    "malaria",
    "ibuprofeno",
    "dipirona",
    "paracetamol",
    "acido acetilsalicilico",
    "calendario nacional de vacinacao",
)

_ITEM = re.compile(r'<article class="tileItem.*?</article>', re.DOTALL)
_LINK = re.compile(r'class="summary url"\s+href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
_DESCRICAO = re.compile(r'<span class="description">(.*?)</span>', re.DOTALL)
_DATA = re.compile(r'icon-day"></i>\s*(\d{2}/\d{2}/\d{4})')

Leitor = Callable[[str], str]


@dataclass(frozen=True)
class Publicacao:
    titulo: str
    url: str
    descricao: str
    publicado: date | None


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore")
    return sem_acento.decode().lower()


def _texto(bruto: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", bruto)).strip()


def ler_listagem(pagina: str) -> list[Publicacao]:
    """Itens de uma página de listagem do Plone (título, link, descrição, data)."""
    publicacoes = []
    for bloco in _ITEM.findall(pagina):
        link = _LINK.search(bloco)
        if not link:
            continue
        descricao = _DESCRICAO.search(bloco)
        data = _DATA.search(bloco)
        publicacoes.append(
            Publicacao(
                titulo=_texto(link.group(2)),
                url=link.group(1).removesuffix("/view"),
                descricao=_texto(descricao.group(1)) if descricao else "",
                publicado=(
                    datetime.strptime(data.group(1), "%d/%m/%Y").date()
                    if data
                    else None
                ),
            )
        )
    return publicacoes


def ler_http(url: str) -> str:
    return baixar_http(url).decode("utf-8", errors="replace")


def publicacoes(ler: Leitor, anos: Iterable[int]) -> Iterable[Publicacao]:
    """Todas as páginas de cada listagem, seguindo o link da próxima página.

    O tamanho da página muda por listagem (15 nos guias, 30 nas notas), então
    a paginação segue o ``b_start`` que o próprio HTML oferece.
    """
    for ano in anos:
        for modelo in LISTAGENS:
            base = modelo.format(ano=ano)
            inicio = 0
            for _ in range(MAX_PAGINAS):
                url = base if inicio == 0 else f"{base}?b_start:int={inicio}"
                pagina = ler(url)
                itens = ler_listagem(pagina)
                yield from itens
                inicio += len(itens)
                if not itens or f"b_start:int={inicio}" not in pagina:
                    break


def candidatas(
    pubs: Iterable[Publicacao], urls_catalogo: set[str], desde: date
) -> list[tuple[Publicacao, list[str]]]:
    """Publicações desde ``desde``, fora do catálogo, com algum termo do escopo.

    A mesma nota aparece na listagem geral (PDF) e na do PNI (página); a
    primeira ocorrência do título vale.
    """
    vistas: set[str] = set()
    achados = []
    for pub in pubs:
        titulo = normalizar(pub.titulo)
        if titulo in vistas:
            continue
        vistas.add(titulo)
        if pub.url in urls_catalogo:
            continue
        if pub.publicado is not None and pub.publicado < desde:
            continue
        texto = normalizar(f"{pub.titulo} {pub.descricao}")
        termos = [termo for termo in TERMOS if termo in texto]
        if termos:
            achados.append((pub, termos))
    return achados


def relatorio_markdown(achados: Sequence[tuple[Publicacao, list[str]]]) -> str:
    linhas = [
        "Publicações do Ministério da Saúde no escopo que não estão no catálogo.",
        "Avalie cada uma pelos critérios do `docs/data_card.md` (seção 3).",
        "",
        "| Publicado | Documento | Termos |",
        "| --- | --- | --- |",
    ]
    for pub, termos in achados:
        data = pub.publicado.strftime("%d/%m/%Y") if pub.publicado else "?"
        linhas.append(
            f"| {data} | [{pub.titulo}]({pub.url})<br>{pub.descricao} | "
            f"{', '.join(termos)} |"
        )
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rag.descoberta",
        description="Procura publicações novas do MS no escopo do corpus.",
    )
    parser.add_argument("--dias", type=int, default=8)
    parser.add_argument("--catalogo", type=Path, default=config.CAMINHO_CATALOGO)
    parser.add_argument("--saida", type=Path, help="Grava o relatório em Markdown.")
    args = parser.parse_args(argv)

    hoje = date.today()
    desde = hoje - timedelta(days=args.dias)
    # Na virada do ano, as listagens do ano anterior também entram.
    anos = range(desde.year, hoje.year + 1)
    urls = {f.url_referencia for f in carregar_catalogo(args.catalogo).fontes}
    # ler_http é lido na chamada, para os testes poderem trocá-lo.
    achados = candidatas(publicacoes(ler_http, anos), urls, desde)
    relatorio = relatorio_markdown(achados)
    if args.saida:
        args.saida.write_text(relatorio, encoding="utf-8")
    print(relatorio, end="")
    print(f"encontradas={len(achados)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
