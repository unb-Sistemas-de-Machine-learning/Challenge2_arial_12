"""Triagem vacinal determinística com as evidências do corpus oficial."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from src.agents.fontes_imunizacao import FONTES, FonteRegra
from src.agents.normalizacao import VACINAS_MVP, chave, normalizar_vacina
from src.agents.schemas import (
    AchadosTriagemVacinal,
    ClassificacaoRisco,
    ContratoRoteado,
    EvidenciaRecuperada,
    PerfilUsuario,
    PublicoAlvo,
    SaidaTriagemVacinal,
    Secao,
    StatusVacina,
    VacinaAvaliada,
    VacinaTomada,
    maior_severidade,
)
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado

_AGENTE = "agente_triagem_vacinal"
_ROTINA = (
    "hepatite_b",
    "dupla_adulto_dt",
    "dtpa",
    "influenza",
    "covid_19",
    "vsr",
    "triplice_viral",
    "febre_amarela",
    "dengue",
)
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


def _recomendacao_gestacional(
    vacina: str, perfil: PerfilUsuario, registro: VacinaTomada | None, hoje: date
) -> _Decisao:
    janela = {"dtpa": 20, "vsr": 28}.get(vacina)
    semanas = perfil.semanas_gestacao
    if janela is not None:
        if semanas is None:
            return _Decisao(
                f"Confirme a semana gestacional. O calendário prevê a dose a partir "
                f"da {janela}ª semana, em cada gestação.",
                "AVALIAR_COM_MEDICO",
            )
        if semanas < janela:
            return _Decisao(f"A janela da vacina começa na {janela}ª semana.")

    ultima = registro.ano_ultima_dose if registro is not None else None
    if registro is not None and registro.doses_tomadas > 0:
        inicio = hoje - timedelta(weeks=semanas or 42, days=6)
        primeira_data = inicio + timedelta(weeks=janela or 0)
        if vacina == "covid_19":
            # Com o ano apenas, só é seguro descartar dose recente se até
            # o último dia daquele ano estiver a mais de seis meses.
            ano_limite = (hoje - timedelta(days=184)).year
            if ultima is None or ultima >= min(primeira_data.year, ano_limite):
                return _Decisao(
                    "Confira se houve dose nesta gestação e se já passaram seis "
                    "meses desde a última dose.",
                    "AVALIAR_COM_MEDICO",
                )
        elif ultima is None or ultima >= primeira_data.year:
            return _Decisao(
                "O ano informado não confirma se a dose foi tomada na janela "
                "desta gestação. Confira no cartão.",
                "AVALIAR_COM_MEDICO",
            )

    if vacina == "covid_19":
        return _Decisao(
            "O calendário indica uma dose a cada gestação, se ainda não foi "
            "tomada e respeitado o intervalo de seis meses da última dose.",
            "INDICADA",
        )
    return _Decisao(
        f"O calendário indica uma dose a partir da {janela}ª semana em cada "
        "gestação. Confira se a dose desta gestação já foi registrada.",
        "INDICADA",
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


def _avaliar_gestante(
    vacina: str,
    perfil: PerfilUsuario,
    historico: dict[str, VacinaTomada | None],
    buscar: Callable[[str], list[TrechoRecuperado]],
    hoje: date,
) -> _Avaliacao | None:
    registro = historico.get(vacina)
    if vacina in {"dtpa", "vsr", "covid_19"}:
        regra = "covid" if vacina == "covid_19" else vacina
        return _Avaliacao(
            _recomendacao_gestacional(vacina, perfil, registro, hoje), buscar(regra)
        )
    if vacina == "hepatite_b":
        return _Avaliacao(_esquema_basico(registro, 3), buscar("hepatite_gestante"))
    if vacina == "influenza":
        trechos = buscar("influenza_gestante")
        # Um trecho estabelece o público, o outro sustenta a atualização da temporada.
        return _Avaliacao(
            _influenza(registro, hoje.year), trechos if len(trechos) == 2 else []
        )
    if vacina == "dupla_adulto_dt":
        dtpa = historico.get("dtpa")
        total = (registro.doses_tomadas if registro else 0) + (
            dtpa.doses_tomadas if dtpa else 0
        )
        if total >= 3:
            decisao = _Decisao(
                "O esquema básico de tétano e difteria está completo. A dose "
                "de dTpa da gestação é avaliada separadamente.",
                em_dia=True,
            )
        elif total == 2:
            decisao = _Decisao(
                "A equipe de pré-natal deve conferir as datas e se a dTpa desta "
                "gestação completa o esquema.",
                "AVALIAR_COM_MEDICO",
            )
        else:
            decisao = _Decisao(
                "Confira o cartão com o pré-natal. Se o esquema estiver "
                "incompleto, a equipe verifica como completá-lo com dT e dTpa.",
                "INDICADA",
            )
        return _Avaliacao(decisao, buscar("dt_gestante"))
    if vacina == "dengue":
        return _Avaliacao(
            _Decisao(
                "A vacina da dengue está contraindicada durante a gestação.",
                "CONTRAINDICADA",
            ),
            buscar("dengue_restricao"),
        )
    if vacina == "febre_amarela":
        restricao = buscar("febre_amarela_restricao")
        excecao = buscar("febre_amarela_excecao")
        texto = "A vacina de febre amarela está contraindicada como regra geral na gestação."
        if excecao:
            texto += (
                " Em área com circulação confirmada do vírus, se não for possível "
                "adiar, a equipe de saúde deve avaliar o risco-benefício."
            )
        return _Avaliacao(
            _Decisao(texto, "CONTRAINDICADA"), restricao + excecao if restricao else []
        )
    # O índice atual não contém um trecho conclusivo sobre tríplice viral na
    # gestação. A ausência de contraindicação recuperada não autoriza indicação.
    return None


def _proteger_indicacao(
    vacina: str, perfil: PerfilUsuario, decisao: _Decisao
) -> _Decisao:
    if decisao.status == "INDICADA" and (
        "imunossuprimido" in map(chave, perfil.comorbidades)
        or normalizar_vacina(vacina)
        in map(normalizar_vacina, perfil.alergias_conhecidas)
        or (perfil.lactante and vacina == "febre_amarela")
    ):
        return _Decisao(
            "O calendário geral não resolve a condição informada. Confirme "
            "com a equipe de vacinação.",
            "AVALIAR_COM_MEDICO",
        )
    return decisao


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


def avaliar_imunizacao(
    contrato: ContratoRoteado,
    recuperador: RecuperadorVacinal,
    *,
    hoje: date | None = None,
) -> SaidaTriagemVacinal:
    """Avalia o cartão ou as vacinas consultadas usando somente o RAG vacinal."""
    entrada = contrato.entrada
    perfil = entrada.perfil_usuario
    rota = contrato.roteamento
    if (
        _AGENTE not in rota.agentes_alvo
        or rota.rota_definida not in {"triagem_vacinal", "hibrida"}
        or (perfil.faixa_etaria != "adulto" and not perfil.gestante)
    ):
        return SaidaTriagemVacinal(
            classificacao_parcial="EVIDENCIA_INSUFICIENTE",
            achados_estruturados=AchadosTriagemVacinal(
                resumo_agente="A consulta está fora do recorte vacinal adulto/gestante."
            ),
        )

    hoje = hoje or date.today()
    publico: list[PublicoAlvo] = ["geral", "adulto"]
    if perfil.gestante:
        publico.append("gestante")
    if perfil.lactante:
        publico.append("lactante")

    def buscar(regra: str) -> list[TrechoRecuperado]:
        return _buscar_trechos(recuperador, regra, publico)

    citadas = list(
        dict.fromkeys(map(normalizar_vacina, rota.entidades_normalizadas.vacinas))
    )
    relato = chave(entrada.consulta.relato_textual)
    revisao = not citadas or any(
        termo in relato
        for termo in ("quais_vacinas", "vacinas_pendentes", "atualizar_meu_cartao")
    )
    candidatas = list(dict.fromkeys([*(_ROTINA if revisao else ()), *citadas]))
    if perfil.gestante and "dtpa" in candidatas and "dupla_adulto_dt" not in candidatas:
        candidatas.append("dupla_adulto_dt")

    historico = _historico_por_vacina(entrada.historico_vacinal)
    avaliar = _avaliar_gestante if perfil.gestante else _avaliar_adulto
    itens = []
    em_dia = []
    notas = []
    sem_cobertura = []
    por_chunk: dict[str, EvidenciaRecuperada] = {}
    classificacoes: list[ClassificacaoRisco] = []
    for vacina in candidatas:
        consultada = vacina in citadas
        if not consultada and vacina in (
            {"febre_amarela", "dengue", "triplice_viral"}
            if perfil.gestante
            else {"dengue"}
        ):
            continue
        resultado = (
            avaliar(vacina, perfil, historico, buscar, hoje)
            if vacina in VACINAS_MVP
            else None
        )
        if resultado is None or not resultado.trechos:
            if consultada or resultado is not None:
                sem_cobertura.append(vacina)
            continue
        decisao = resultado.decisao
        if not consultada and not decisao.em_dia and decisao.status is None:
            continue
        if vacina == "dupla_adulto_dt" and not (consultada or revisao):
            if decisao.em_dia:
                continue
            # O esquema de dT é complementar quando a pergunta foi só sobre dTpa.
            # Uma incerteza sobre dT não muda o selo da resposta específica.
            decisao = _Decisao(decisao.texto)
        decisao = _proteger_indicacao(vacina, perfil, decisao)
        ids = _registrar_evidencias(resultado.trechos, por_chunk)
        if decisao.em_dia:
            em_dia.append(vacina)
        if decisao.status:
            itens.append(
                VacinaAvaliada(
                    vacina=vacina,
                    status=decisao.status,
                    justificativa=decisao.texto,
                    evidencia_ids=ids,
                )
            )
            classificacoes.append(
                "ORIENTACAO_GERAL"
                if decisao.status == "AVALIAR_COM_MEDICO"
                else decisao.status
            )
        elif consultada or decisao.em_dia or vacina == "dupla_adulto_dt":
            notas.append(f"{vacina}: {decisao.texto} [{', '.join(ids)}]")

    if sem_cobertura:
        notas.append(f"Evidência insuficiente para: {', '.join(sem_cobertura)}.")
    if not por_chunk:
        notas.append("Leve o cartão à unidade de saúde para avaliação.")
    selo = maior_severidade(
        classificacoes or (["ORIENTACAO_GERAL"] if por_chunk else [])
    )
    return SaidaTriagemVacinal(
        classificacao_parcial=selo,
        achados_estruturados=AchadosTriagemVacinal(
            vacinas_em_dia=em_dia,
            vacinas_pendentes=itens,
            resumo_agente=" ".join(notas)
            or "Confira os achados e as evidências do calendário.",
        ),
        evidencias_recuperadas=list(por_chunk.values()),
    )
