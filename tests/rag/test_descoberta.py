"""Testes da descoberta de publicações novas (sem rede)."""

from __future__ import annotations

from datetime import date

import pytest

from src.rag import descoberta
from src.rag.descoberta import Publicacao, candidatas, ler_listagem, publicacoes


def _item(titulo: str, descricao: str, data: str, slug: str) -> str:
    return f"""
      <article class="tileItem visualIEFloatFix tile-file">
        <h2 class="tileHeadline">
          <a class="summary url" href="https://www.gov.br/saude/x/{slug}.pdf/view"
             title="File">{titulo}</a>
        </h2>
        <p class="tileBody"><span class="description">{descricao}</span></p>
        <span class="summary-view-icon"><i class="icon-day"></i>
                        {data}
        </span>
      </article>"""


PAGINA = _item(
    "Nota Técnica nº 15/2026-CGFAM/DPNI/SVSA/MS",
    "Erros de vacina&ccedil;&atilde;o com vacinas dengue em gestantes.",
    "10/03/2026",
    "nt-15-2026",
) + _item("Nota Técnica nº 87/2026", "Abemaciclibe na AF-Onco.", "04/12/2026", "nt-87")


def test_le_titulo_url_descricao_e_data() -> None:
    primeira, _ = ler_listagem(PAGINA)
    assert primeira.titulo == "Nota Técnica nº 15/2026-CGFAM/DPNI/SVSA/MS"
    assert primeira.url == "https://www.gov.br/saude/x/nt-15-2026.pdf"
    assert "vacinação" in primeira.descricao
    assert primeira.publicado == date(2026, 3, 10)


def test_filtra_por_termo_data_e_catalogo() -> None:
    pubs = ler_listagem(PAGINA)
    achados = candidatas(pubs, urls_catalogo=set(), desde=date(2026, 1, 1))
    assert [(p.titulo[:16], termos) for p, termos in achados] == [
        ("Nota Técnica nº ", ["gestante", "dengue"])
    ]
    assert candidatas(pubs, {pubs[0].url}, date(2026, 1, 1)) == []
    assert candidatas(pubs, set(), date(2026, 6, 1)) == []


def _pagina(inicio: int, tamanho: int, proxima: bool) -> str:
    itens = "".join(
        _item(f"Guia {i}", "dengue", "01/12/2026", f"g{i}")
        for i in range(inicio, inicio + tamanho)
    )
    navegacao = f'<a href="?b_start:int={inicio + tamanho}">Próximo</a>'
    return itens + (navegacao if proxima else "")


@pytest.mark.parametrize("tamanho", [15, 30])
def test_segue_a_proxima_pagina_ate_a_ultima(tamanho: int) -> None:
    pedidas: list[str] = []

    def ler(url: str) -> str:
        pedidas.append(url)
        inicio = int(url.split("b_start:int=")[1]) if "b_start" in url else 0
        return _pagina(inicio, tamanho, proxima=inicio < 2 * tamanho)

    pubs = list(publicacoes(ler, anos=[2026]))
    assert len(pedidas) == 3 * len(descoberta.LISTAGENS)
    assert any(url.endswith(f"?b_start:int={2 * tamanho}") for url in pedidas)
    assert len(pubs) == 3 * tamanho * len(descoberta.LISTAGENS)
    assert all(isinstance(p, Publicacao) for p in pubs)


def test_mesma_nota_em_duas_listagens_aparece_uma_vez() -> None:
    pdf = _item("Nota Técnica nº 15/2026", "dengue", "05/03/2026", "nt-15")
    pni = pdf.replace("x/nt-15.pdf/view", "pni/nt-15")
    achados = candidatas(ler_listagem(pdf + pni), set(), date(2026, 1, 1))
    assert len(achados) == 1
    no_catalogo = {"https://www.gov.br/saude/x/nt-15.pdf"}
    assert candidatas(ler_listagem(pdf + pni), no_catalogo, date(2026, 1, 1)) == []


def test_cli_ignora_o_que_ja_esta_no_catalogo(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(descoberta, "ler_http", lambda _: PAGINA)
    saida = tmp_path / "descoberta.md"

    assert descoberta.main(["--dias", "3650", "--saida", str(saida)]) == 0

    assert "encontradas=1" in capsys.readouterr().out
    relatorio = saida.read_text(encoding="utf-8")
    assert "[Nota Técnica nº 15/2026-CGFAM/DPNI/SVSA/MS]" in relatorio
    assert "Abemaciclibe" not in relatorio
