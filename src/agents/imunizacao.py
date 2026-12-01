"""Triagem vacinal determinística com as evidências do corpus oficial."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from src.agents.fontes_imunizacao import FONTES, FonteRegra
from src.agents.normalizacao import chave, normalizar_vacina
from src.agents.schemas import (
    EvidenciaRecuperada,
    PerfilUsuario,
    PublicoAlvo,
    Secao,
    StatusVacina,
    VacinaTomada,
)
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado


_CRONICAS = {"hipertensao", "diabetes", "doenca_hepatica", "doenca_renal"}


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


@dataclass(frozen=True)
class _Decisao:
    texto: str
    status: StatusVacina | None = None
    em_dia: bool = False


@dataclass(frozen=True)
class _Avaliacao:
    decisao: _Decisao
    trechos: list[TrechoRecuperado]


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


def _historico_por_vacina(
    registros: list[VacinaTomada],
) -> dict[str, VacinaTomada | None]:
    historico: dict[str, VacinaTomada | None] = {}
    for registro in registros:
        vacina = normalizar_vacina(registro.vacina)
        if vacina not in historico:
            historico[vacina] = registro
        else:
            anterior = historico[vacina]
            if anterior is not None and (
                anterior.doses_tomadas != registro.doses_tomadas
                or anterior.ano_ultima_dose != registro.ano_ultima_dose
            ):
                historico[vacina] = None
    return historico


def _esquema_basico(registro: VacinaTomada | None, minimo: int) -> _Decisao:
    if registro is None:
        return _Decisao(
            "O calendário indica conferir o cartão e atualizar o esquema se não houver "
            "comprovação de conclusão.",
            "INDICADA",
        )
    if registro.doses_tomadas >= minimo:
        return _Decisao(
            "O número de doses informado atende ao esquema de rotina.", em_dia=True
        )
    return _Decisao(
        "O esquema informado está incompleto. Confirme na sala de vacinação "
        "as datas e o intervalo das doses.",
        "INDICADA",
    )


def _reforco_dt(ano_dose: int | None, ano_atual: int) -> _Decisao:
    if ano_dose is None or ano_dose > ano_atual or ano_atual - ano_dose == 10:
        return _Decisao(
            "Confira a data da última dose para verificar o reforço de rotina.",
            "AVALIAR_COM_MEDICO",
        )
    if ano_atual - ano_dose > 10:
        return _Decisao(
            "O reforço de rotina está pendente pelo ano informado.", "INDICADA"
        )
    return _Decisao(
        "O reforço de rotina ainda está em dia pelo ano informado. Exposição "
        "de risco pode exigir avaliação do intervalo.",
        em_dia=True,
    )


def _influenza(registro: VacinaTomada | None, ano_atual: int) -> _Decisao:
    if (
        registro
        and registro.doses_tomadas
        and (
            registro.ano_ultima_dose is None
            or registro.ano_ultima_dose >= ano_atual - 1
        )
    ):
        return _Decisao(
            "O ano não confirma a vacinação na temporada atual. Confira o cartão.",
            "AVALIAR_COM_MEDICO",
        )
    return _Decisao(
        "O calendário prevê atualização na temporada para o seu perfil, se ainda "
        "não houver dose registrada nesta temporada.",
        "INDICADA",
    )


def _avaliar_adulto(
    vacina: str,
    perfil: PerfilUsuario,
    historico: dict[str, VacinaTomada | None],
    buscar: Callable[[str], list[TrechoRecuperado]],
    hoje: date,
) -> _Avaliacao | None:
    registro = historico.get(vacina)
    if vacina == "hepatite_b":
        return _Avaliacao(_esquema_basico(registro, 3), buscar("hepatite_adulto"))
    if vacina == "dupla_adulto_dt":
        dtpa = historico.get("dtpa")
        if dtpa and dtpa.doses_tomadas:
            total = dtpa.doses_tomadas + (registro.doses_tomadas if registro else 0)
            anos = [
                r.ano_ultima_dose for r in (registro, dtpa) if r and r.doses_tomadas
            ]
            ano = max(a for a in anos if a is not None) if None not in anos else None
            registro = VacinaTomada(
                vacina=vacina, doses_tomadas=total, ano_ultima_dose=ano
            )
        if registro and registro.doses_tomadas >= 3:
            decisao = _reforco_dt(registro.ano_ultima_dose, hoje.year)
        else:
            decisao = _esquema_basico(registro, 3)
        return _Avaliacao(decisao, buscar("dt_adulto"))
    if vacina == "triplice_viral":
        idade = perfil.idade_anos
        if idade is None:
            decisao = _Decisao(
                "Confirme a idade para verificar o esquema.", "AVALIAR_COM_MEDICO"
            )
        elif 18 <= idade <= 59:
            decisao = _esquema_basico(registro, 2 if idade <= 29 else 1)
        else:
            return None
        return _Avaliacao(decisao, buscar("triplice_adulto"))
    if vacina == "febre_amarela":
        if registro and registro.doses_tomadas:
            decisao = _Decisao(
                "Confira no cartão a idade na aplicação e se a dose foi fracionada.",
                "AVALIAR_COM_MEDICO",
            )
        else:
            decisao = _Decisao(
                "O calendário prevê vacinação de rotina nessa faixa etária se não "
                "houver comprovação de esquema completo.",
                "INDICADA",
            )
        return _Avaliacao(decisao, buscar("febre_amarela_adulto"))
    if vacina == "dengue":
        return _Avaliacao(
            _Decisao(
                "O esquema de rotina recuperado não corresponde a esta faixa "
                "etária. Confirme a elegibilidade com a unidade de saúde.",
                "AVALIAR_COM_MEDICO",
            ),
            buscar("dengue_adulto"),
        )
    cronicas = not {chave(c) for c in perfil.comorbidades}.isdisjoint(_CRONICAS)
    if vacina == "influenza" and cronicas:
        return _Avaliacao(_influenza(registro, hoje.year), buscar("influenza_adulto"))
    if vacina == "covid_19" and cronicas:
        return _Avaliacao(
            _Decisao(
                "O calendário prevê esquema periódico para pessoas com comorbidade. "
                "Confira a indicação e a data da última dose na unidade de saúde.",
                "AVALIAR_COM_MEDICO",
            ),
            buscar("covid"),
        )
    return None
