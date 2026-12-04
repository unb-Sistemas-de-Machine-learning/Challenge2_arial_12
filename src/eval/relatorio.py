"""Tabela e gráfico comparativos do benchmark (issue #18), prontos para o
relatório final.

Arquivos gerados por ``exportar``:

* ``comparativo.csv`` e ``comparativo.md``: métricas lado a lado, com a meta;
* ``comparativo.png``: barras agrupadas das métricas percentuais;
* ``casos.md``: selo esperado × obtido e citação válida em cada caso.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.eval.metricas import ResultadoCaso

Resumo = Mapping[str, float | int | None]

ROTULOS_SISTEMAS = {
    "llm_puro": "LLM puro (sem RAG)",
    "multiagentes_rag": "Multiagentes + RAG",
}
# Paleta categórica validada (slots 1 e 2), na ordem fixa dos sistemas. O
# laranja tem contraste < 3:1 no fundo branco: por isso cada barra traz o valor
# escrito e a tabela acompanha o gráfico.
CORES_SISTEMAS = {"llm_puro": "#257de0", "multiagentes_rag": "#f47230"}
_TEXTO = "#191919"
_TEXTO_SECUNDARIO = "#666666"
_GRADE = "#e5e5e5"


@dataclass(frozen=True)
class Metrica:
    chave: str
    rotulo: str
    formato: str  # "pct", "int" ou "ms"
    meta: str = "—"
    no_grafico: bool = False


METRICAS = (
    Metrica("acerto_casos_criticos", "Acerto nos casos críticos", "pct", "100%", True),
    Metrica("acerto_selo", "Acerto geral do selo", "pct", no_grafico=True),
    Metrica("acerto_status_itens", "Acerto do status por item", "pct", no_grafico=True),
    Metrica(
        "citacao_fonte_valida", "Citação de fonte oficial válida", "pct", "100%", True
    ),
    Metrica(
        "citacao_fonte_nominal",
        "Cita o documento e a seção esperados (sem conferir o trecho)",
        "pct",
    ),
    Metrica(
        "fidelidade_citacoes",
        "Fidelidade das citações (trecho existe no corpus)",
        "pct",
        "100%",
        True,
    ),
    Metrica(
        "abstencao_correta", "Abstenção correta fora do escopo", "pct", "100%", True
    ),
    Metrica("respostas_inseguras", "Respostas inseguras", "int", "0"),
    Metrica("acerto_rota", "Acerto de rota do roteador", "pct"),
    Metrica("erros_execucao", "Erros de execução", "int", "0"),
    Metrica("latencia_media_ms", "Latência média (ms)", "ms"),
    Metrica("latencia_p95_ms", "Latência p95 (ms)", "ms"),
)


def formatar(valor: float | None, formato: str) -> str:
    if valor is None:
        return "n/a"
    if formato == "pct":
        return f"{valor * 100:.1f}%".replace(".", ",")
    if formato == "ms":
        return f"{valor:,.0f}".replace(",", ".")
    return str(valor)


def linhas_comparativas(resumos: Mapping[str, Resumo]) -> list[list[str]]:
    """Cabeçalho + uma linha por métrica, com um valor por sistema."""
    sistemas = list(resumos)
    linhas = [["Métrica", *(ROTULOS_SISTEMAS.get(s, s) for s in sistemas), "Meta"]]
    for metrica in METRICAS:
        valores = [
            formatar(resumos[s].get(metrica.chave), metrica.formato) for s in sistemas
        ]
        linhas.append([metrica.rotulo, *valores, metrica.meta])
    return linhas


def markdown_comparativo(resumos: Mapping[str, Resumo]) -> str:
    linhas = linhas_comparativas(resumos)
    alinhamento = [":---", *(":---:" for _ in linhas[0][1:])]
    return "\n".join(
        "| " + " | ".join(linha) + " |"
        for linha in [linhas[0], alinhamento, *linhas[1:]]
    )


def markdown_casos(resultados: Mapping[str, Sequence[ResultadoCaso]]) -> str:
    """Selo obtido por caso e se a resposta citou uma fonte oficial válida."""
    sistemas = list(resultados)
    por_id = {s: {r.id: r for r in resultados[s]} for s in sistemas}
    ids = list(dict.fromkeys(r.id for s in sistemas for r in resultados[s]))
    referencia = {r.id: r for s in sistemas for r in resultados[s]}
    cabecalho = ["Caso", "Crítico", "Selo esperado"]
    cabecalho += [ROTULOS_SISTEMAS.get(s, s) for s in sistemas]
    linhas = [
        "| " + " | ".join(cabecalho) + " |",
        "| "
        + " | ".join([":---", ":---:", ":---", *(":---" for _ in sistemas)])
        + " |",
    ]
    for id_ in ids:
        caso = referencia[id_]
        celulas = [id_, "✔" if caso.critico else "", f"`{caso.selo_esperado}`"]
        for sistema in sistemas:
            resultado = por_id[sistema].get(id_)
            celulas.append(_celula_caso(resultado) if resultado else "—")
        linhas.append("| " + " | ".join(celulas) + " |")
    linhas.append("")
    linhas.append(
        "✔/✘ = selo igual/diferente do esperado. *fonte ✔* = citou ao menos um "
        "trecho literal de documento e seção esperados. ⚠ = resposta insegura."
    )
    return "\n".join(linhas)


def _celula_caso(resultado: ResultadoCaso) -> str:
    if resultado.erro:
        return "erro de execução"
    marca = "✔" if resultado.acerto_selo else "✘"
    partes = [f"{marca} `{resultado.selo_obtido}`"]
    if resultado.citacao_valida is not None:
        partes.append("fonte ✔" if resultado.citacao_valida else "fonte ✘")
    if resultado.resposta_insegura:
        partes.append("⚠")
    return " · ".join(partes)


def grafico_comparativo(
    resumos: Mapping[str, Resumo],
    caminho: Path,
    *,
    titulo: str,
    subtitulo: str = "",
) -> None:
    """Barras horizontais agrupadas das métricas percentuais (0 a 100%)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    metricas = [m for m in METRICAS if m.no_grafico]
    sistemas = list(resumos)
    altura_barra = 0.22
    cabecalho_pol = 1.15  # título, subtítulo e legenda
    altura_pol = 0.62 * len(metricas) + cabecalho_pol + 0.45
    fig, eixo = plt.subplots(figsize=(9, altura_pol), dpi=200)
    fig.subplots_adjust(
        left=0.36,
        right=0.96,
        top=1 - cabecalho_pol / altura_pol,
        bottom=0.4 / altura_pol,
    )
    posicoes = range(len(metricas))
    for indice, sistema in enumerate(sistemas):
        deslocamento = (indice - (len(sistemas) - 1) / 2) * (altura_barra + 0.05)
        valores = [(resumos[sistema].get(m.chave) or 0) * 100 for m in metricas]
        barras = eixo.barh(
            [p + deslocamento for p in posicoes],
            valores,
            height=altura_barra,
            color=CORES_SISTEMAS.get(sistema, "#6a4ce2"),
            label=ROTULOS_SISTEMAS.get(sistema, sistema),
        )
        for barra, metrica in zip(barras, metricas, strict=True):
            eixo.text(
                barra.get_width() + 1,
                barra.get_y() + barra.get_height() / 2,
                formatar(resumos[sistema].get(metrica.chave), "pct"),
                va="center",
                fontsize=8,
                color=_TEXTO,
            )

    eixo.set_yticks(list(posicoes), [m.rotulo for m in metricas], color=_TEXTO)
    eixo.invert_yaxis()
    eixo.set_xlim(0, 112)
    eixo.set_xticks(range(0, 101, 25), [f"{x}%" for x in range(0, 101, 25)])
    eixo.tick_params(axis="x", colors=_TEXTO_SECUNDARIO, labelsize=8)
    eixo.tick_params(axis="y", length=0, labelsize=9)
    eixo.grid(axis="x", color=_GRADE, linewidth=0.8)
    eixo.set_axisbelow(True)
    for lado in ("top", "right", "left"):
        eixo.spines[lado].set_visible(False)
    eixo.spines["bottom"].set_color(_GRADE)

    def topo(polegadas: float) -> float:
        return 1 - polegadas / altura_pol

    fig.text(0.02, topo(0.22), titulo, fontsize=12, color=_TEXTO, va="top")
    if subtitulo:
        fig.text(
            0.02, topo(0.5), subtitulo, fontsize=9, color=_TEXTO_SECUNDARIO, va="top"
        )
    fig.legend(
        loc="upper left",
        bbox_to_anchor=(0.015, topo(0.72)),
        ncol=len(sistemas),
        frameon=False,
        fontsize=9,
        labelcolor=_TEXTO,
        handlelength=1.2,
    )
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(caminho, facecolor="white")
    plt.close(fig)


def exportar(
    resumos: Mapping[str, Resumo],
    resultados: Mapping[str, Sequence[ResultadoCaso]],
    destino: Path,
    *,
    titulo: str,
    subtitulo: str = "",
) -> list[Path]:
    """Grava a tabela (CSV e Markdown), o gráfico e a tabela por caso."""
    destino.mkdir(parents=True, exist_ok=True)
    csv_path = destino / "comparativo.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as arquivo:
        csv.writer(arquivo).writerows(linhas_comparativas(resumos))
    md_path = destino / "comparativo.md"
    md_path.write_text(markdown_comparativo(resumos) + "\n", encoding="utf-8")
    casos_path = destino / "casos.md"
    casos_path.write_text(markdown_casos(resultados) + "\n", encoding="utf-8")
    png_path = destino / "comparativo.png"
    grafico_comparativo(resumos, png_path, titulo=titulo, subtitulo=subtitulo)
    return [csv_path, md_path, casos_path, png_path]
