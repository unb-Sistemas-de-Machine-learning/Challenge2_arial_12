"""Triagem vacinal determinística com as evidências do corpus oficial."""

from __future__ import annotations

from typing import Protocol

from src.agents.fontes_imunizacao import FONTES, FonteRegra
from src.agents.schemas import EvidenciaRecuperada, PublicoAlvo, Secao
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado


_CONSULTAS = {
    "dtpa": "Gestante: uma dose de dTpa a partir da 20ª semana em cada gravidez",
    "dt_gestante": "Gestante: esquema incompleto de difteria e tétano, dT e dTpa",
    "dt_adulto": "Atualização do cartão adulto: três doses de dT e reforço a cada dez anos",
    "hepatite_gestante": "Hepatite B na gestante: completar o esquema de três doses",
    "hepatite_adulto": "Hepatite B monovalente a partir dos sete anos: esquema básico de três doses",
    "influenza_gestante": "Gestantes no calendário de vacinação contra influenza por temporada",
    "influenza_adulto": "Estratégia anual da vacina influenza para pessoas com doenças crônicas",
    "covid": "Vacina covid-19 na gestante a cada gestação e intervalo mínimo de seis meses",
    "vsr": "Vacina vírus sincicial respiratório: dose única na gestante a partir da 28ª semana",
    "febre_amarela_restricao": "Contraindicações da vacina febre amarela: gestantes",
    "febre_amarela_excecao": "Gestante: vacina febre amarela só em área com circulação confirmada, se não puder adiar e após avaliação do risco-benefício",
    "febre_amarela_adulto": "Febre amarela: dose única de cinco a 59 anos, considerando idade da primeira dose e dose fracionada",
    "dengue_restricao": "Contraindicação em gestantes: não usar vacina de dengue durante a gravidez",
    "dengue_adulto": "Calendário de vacinação dengue: faixa etária de 10 a 14 anos",
    "triplice_adulto": "Tríplice viral: atualização para adultos de até 29 anos e de 30 a 59 anos",
}


class RecuperadorVacinal(Protocol):
    def buscar(self, query: str, *, filtros: FiltrosBusca) -> ResultadoBusca: ...


def _buscar_trechos(
    recuperador: RecuperadorVacinal, regra: str, publico: list[PublicoAlvo]
) -> list[TrechoRecuperado]:
    grupos: dict[tuple[str, str, Secao], list[FonteRegra]] = {}
    for fonte in FONTES[regra]:
        grupos.setdefault((fonte.doc_id, fonte.entidade, fonte.secao), []).append(fonte)

    trechos = {}
    for (documento, entidade, secao), fontes in grupos.items():
        resultado = recuperador.buscar(
            _CONSULTAS[regra],
            filtros=FiltrosBusca(
                tipos=["vacina"],
                entidades=[entidade],
                secoes=[secao],
                doc_ids=[documento],
                publico_alvo=publico,
                orgao_emissor=["ANVISA", "MINISTERIO_DA_SAUDE"],
            ),
        )
        for trecho in resultado.resultados:
            if (
                trecho.score >= resultado.threshold
                and trecho.categoria
                in {"calendario_vacinal", "nota_tecnica", "bula_vacina"}
                and not set(trecho.publico_alvo).isdisjoint(publico)
                and any(fonte.corresponde(trecho) for fonte in fontes)
            ):
                trechos[trecho.chunk_id] = trecho
    return [trechos[f.chunk_id] for f in FONTES[regra] if f.chunk_id in trechos]


def _registrar_evidencias(
    trechos: list[TrechoRecuperado], por_chunk: dict[str, EvidenciaRecuperada]
) -> list[str]:
    ids = []
    for trecho in trechos:
        if trecho.chunk_id not in por_chunk:
            por_chunk[trecho.chunk_id] = trecho.para_evidencia(
                f"EV-{len(por_chunk) + 1:02d}"
            )
        ids.append(por_chunk[trecho.chunk_id].evidencia_id)
    return ids
