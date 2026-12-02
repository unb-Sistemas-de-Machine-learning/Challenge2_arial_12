"""Agente de medicamentos e condutas em doenças (issue #16).

``avaliar_medicamentos_condutas`` decide (critérios 1 e 2) e devolve o resultado
interno, com os trechos que sustentam cada orientação.
``responder_medicamentos_condutas`` monta a saída do agente no schema do contrato
(critério 3): cada medicamento, conduta e sinal de alarme cita os próprios
trechos oficiais (EV-xx).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from src.agents.citacoes import RegistroDeEvidencias
from src.agents.fontes_medicamentos_condutas import FONTES
from src.agents.normalizacao import (
    chave,
    normalizar_doenca,
    normalizar_medicamento,
    unir,
)
from src.agents.schemas import (
    AchadosMedicamentosCondutas,
    ClassificacaoRisco,
    ContratoRoteado,
    MedicamentoAvaliado,
    OrientacaoCitada,
    PublicoAlvo,
    SaidaMedicamentosCondutas,
    StatusUso,
    maior_severidade,
)
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado

_AGENTE = "agente_medicamentos_condutas"
_MEDICAMENTOS = {
    "ibuprofeno": "ibuprofeno",
    "acido_acetilsalicilico": "aas",
    "dipirona": "dipirona",
    "paracetamol": "paracetamol",
}
_CONSULTAS = {
    "aines": "Suspeita de dengue: não utilizar salicilatos nem anti-inflamatórios não esteroides",
    "aines_gravidade": "Dengue grave: risco de hemorragia do aparelho digestivo com AAS e anti-inflamatórios não esteroides",
    "dengue_cuidados": "Conduta inicial na dengue: repouso, hidratação oral, retorno e urgência se surgirem sinais de alarme",
    "dengue_avaliacao": "Acolhimento e avaliação pela unidade de saúde do paciente com suspeita de dengue",
    "dengue_sinais": "Quadro de sinais de alarme da dengue: dor abdominal intensa contínua, vômitos persistentes e sangramento",
    "dengue_analgesicos": "Manejo inicial de dor e febre na dengue: paracetamol ou dipirona conforme avaliação médica",
    "malaria_diagnostico": "Suspeita de malária: não adiar exame da gota espessa para evitar diagnóstico tardio",
    "malaria_sinais": "Sinais de malária grave que exigem ação imediata: icterícia, redução de urina, vômitos persistentes, sangramento",
    "malaria_sinais_extra": "Malária grave: falta de ar, convulsão, desorientação e extremidades azuladas",
    "ibuprofeno_restricao": "Ibuprofeno contraindicado na suspeita de dengue por risco de sangramentos e no terceiro trimestre de gravidez",
    "ibuprofeno_alergia": "Ibuprofeno contraindicado em caso de hipersensibilidade ao ibuprofeno ou a outros anti-inflamatórios não esteroides",
    "ibuprofeno_indicacao": "Ibuprofeno indicado para o alívio de dores musculoesqueléticas inflamatórias",
    "ibuprofeno_gravidez": "Ibuprofeno na gravidez: evitar no período tardio pelo risco cardiovascular fetal",
    "aas_restricao": "Ácido acetilsalicílico contraindicado em caso de suspeita de dengue pelo risco de sangramentos e no último trimestre da gravidez",
    "aas_alergia": "Ácido acetilsalicílico: não tome em caso de alergia a salicilatos ou ao medicamento",
    "dipirona_alergia": "Dipirona contraindicada em caso de alergia ou intolerância à dipirona",
    "dipirona_indicacao": "Dipirona indicada como analgésico para dor e antitérmico para febre",
    "paracetamol_alergia": "Tylenol: não usar se possuir alergia ao paracetamol",
    "paracetamol_indicacao": "Paracetamol indicado para redução da febre e alívio temporário de dores",
}

# Expressões do próprio relato, conservadoras quanto à intensidade e à duração.
_SINAIS = {
    "dengue_sinais": (
        (
            "Dor abdominal intensa e contínua",
            r"dor (?:(?:abdominal|na barriga) (?:intensa|forte)|forte na barriga) (?:e continua|que nao passa)",
        ),
        (
            "Vômitos persistentes",
            r"vomitos persistentes|vomitei varias vezes|vomitando sem parar",
        ),
        (
            "Sangramento de mucosa",
            r"sangramento de mucosa|(?:nariz|gengiva) (?:esta |estao )?sangrando|sangramento (?:no nariz|na gengiva)",
        ),
        (
            "Desmaio ou sensação de desmaio ao se levantar",
            r"desmaiei|quase desmaiei|desmaio|lipotimia",
        ),
        ("Letargia ou irritabilidade", r"letargia|irritabilidade"),
    ),
    "malaria_sinais": (
        (
            "Pele ou olhos amarelados",
            r"ictericia|(?:pele|olhos)(?: e (?:meus |minha )?(?:pele|olhos))? (?:ficaram |estao |ficou |esta )?amarelad[oa]s?",
        ),
        (
            "Urina muito reduzida",
            r"urinando muito pouco|reducao (?:da|do volume de) urina",
        ),
        (
            "Vômitos persistentes que impedem tomar a medicação",
            r"vomitando tudo|vomitos persistentes.{0,30}(?:impedem|nao consigo)",
        ),
        ("Sangramento", r"sangramento|sangrando"),
        ("Dor abdominal intensa", r"dor (?:abdominal|na barriga) (?:intensa|forte)"),
    ),
    "malaria_sinais_extra": (
        (
            "Falta de ar fora da crise de febre",
            r"falta de ar (?:mesmo )?(?:sem febre|fora da crise)",
        ),
        (
            "Convulsão ou desorientação",
            r"convulsao|convulsoes|desorientacao|desorientad[oa]",
        ),
        ("Extremidades azuladas", r"extremidades azuladas|cianose"),
    ),
}
_CONDICIONAL = re.compile(
    r"\b(?:sem|nao|nego|nega|nem|nunca|se|caso|como reconhecer|quais|posso ter|sera que|pode dar|pode causar)\b"
)
_AFIRMACAO = re.compile(
    r"\b(?:estou|tenho|tive|senti|vomitei|desmaiei|comecei|ficou|ficaram|sangrando)\b"
)


class RecuperadorMedicamentos(Protocol):
    def buscar(
        self, query: str, *, filtros: FiltrosBusca, k: int | None = None
    ) -> ResultadoBusca: ...


@dataclass(frozen=True)
class AchadoClinico:
    texto: str
    chunk_ids: tuple[str, ...]


@dataclass(frozen=True)
class AvaliacaoMedicamento:
    medicamento: str
    status: StatusUso
    classificacao: ClassificacaoRisco
    achado: AchadoClinico


@dataclass(frozen=True)
class ResultadoMedicamentosCondutas:
    """Resultado interno. O critério 3 atribui IDs e valida as citações finais."""

    classificacao_parcial: ClassificacaoRisco
    resumo_agente: str
    medicamentos: tuple[AvaliacaoMedicamento, ...] = ()
    condutas_seguras: tuple[AchadoClinico, ...] = ()
    sinais_de_alarme: tuple[AchadoClinico, ...] = ()
    doencas_avaliadas: tuple[str, ...] = ()
    trechos_recuperados: tuple[TrechoRecuperado, ...] = ()


@dataclass
class _BuscaClinica:
    recuperador: RecuperadorMedicamentos
    publico: list[PublicoAlvo]
    trechos: dict[str, TrechoRecuperado] = field(default_factory=dict)
    cache: dict[str, tuple[str, ...]] = field(default_factory=dict)

    def __call__(self, regra: str) -> tuple[str, ...]:
        if regra in self.cache:
            return self.cache[regra]
        ids = []
        for fonte in FONTES[regra]:
            protocolo = fonte.doc_id.startswith("DOC-MS-")
            orgao = "MINISTERIO_DA_SAUDE" if protocolo else "ANVISA"
            categoria = "protocolo_clinico" if protocolo else "bula_medicamento"
            resultado = self.recuperador.buscar(
                _CONSULTAS[regra],
                # A mesma seção do protocolo contém condutas hospitalares mais
                # bem ranqueadas. Examine mais candidatos sem baixar o limiar.
                k=8 if regra == "dengue_cuidados" else None,
                filtros=FiltrosBusca(
                    tipos=["protocolo_doenca" if protocolo else "medicamento"],
                    entidades=[fonte.entidade],
                    secoes=[fonte.secao],
                    doc_ids=[fonte.doc_id],
                    publico_alvo=self.publico,
                    orgao_emissor=[orgao],
                ),
            )
            for trecho in resultado.resultados:
                if (
                    trecho.score >= resultado.threshold
                    and trecho.orgao_emissor == orgao
                    and trecho.categoria == categoria
                    and not set(self.publico).isdisjoint(trecho.publico_alvo)
                    and fonte.corresponde(trecho)
                ):
                    self.trechos.setdefault(trecho.chunk_id, trecho)
                    ids.append(trecho.chunk_id)
                    break
        self.cache[regra] = tuple(ids)
        return self.cache[regra]


def _sinal_relato(relato: str, padrao: str) -> bool:
    partes = re.split(
        r"([.!?;]+|\b(?:mas|porém|contudo)\b|,(?=\s*(?:agora\s+)?"
        r"(?:estou|tenho|tive|senti|vomitei|desmaiei)\b))",
        relato.lower(),
    )
    for indice in range(0, len(partes), 2):
        frase = partes[indice]
        pontuacao = partes[indice + 1] if indice + 1 < len(partes) else ""
        normalizada = chave(frase).replace("_", " ")
        for ocorrencia in re.finditer(rf"\b(?:{padrao})\b", normalizada):
            # “Que não passa” qualifica a persistência do sintoma anterior.
            antes = re.sub(r"\bque nao passa\b", "", normalizada[: ocorrencia.start()])
            if _CONDICIONAL.search(antes):
                continue
            if "?" not in pontuacao or _AFIRMACAO.search(
                normalizada[: ocorrencia.end()]
            ):
                return True
    return False


def _condutas_doenca(
    doenca: str, relato: str, buscar: Callable[[str], tuple[str, ...]]
) -> tuple[list[AchadoClinico], list[AchadoClinico], list[AchadoClinico]]:
    condutas, sinais, urgencias = [], [], []
    regras = (
        ("dengue_sinais",)
        if doenca == "dengue"
        else ("malaria_sinais", "malaria_sinais_extra")
    )
    presentes = []
    for regra in regras:
        ids = buscar(regra)
        if ids:
            for texto, padrao in _SINAIS[regra]:
                sinais.append(AchadoClinico(texto, ids))
                if _sinal_relato(relato, padrao):
                    presentes.extend(ids)
    if presentes:
        ids_urgencia = buscar(
            "dengue_cuidados" if doenca == "dengue" else "malaria_sinais"
        )
        if ids_urgencia:
            urgencias.append(
                AchadoClinico(
                    "Procure imediatamente um serviço de urgência.",
                    tuple(unir(presentes, ids_urgencia)),
                )
            )
            if doenca == "dengue":
                condutas.append(AchadoClinico("Evite se automedicar.", ids_urgencia))
        return condutas, sinais, urgencias
    if doenca == "dengue":
        if ids := buscar("dengue_avaliacao"):
            condutas.append(
                AchadoClinico("Procure uma unidade de saúde para avaliação.", ids)
            )
        if ids := buscar("dengue_cuidados"):
            condutas.extend(
                (
                    AchadoClinico(
                        "Siga a orientação do serviço de saúde sobre hidratação oral e repouso.",
                        ids,
                    ),
                    AchadoClinico(
                        "Evite se automedicar e procure urgência se houver sangramento ou outro sinal de alarme.",
                        ids,
                    ),
                )
            )
        if ids := buscar("aines"):
            condutas.append(
                AchadoClinico(
                    "Evite anti-inflamatórios não esteroides e salicilatos na suspeita de dengue.",
                    ids,
                )
            )
    elif ids := buscar("malaria_diagnostico"):
        condutas.append(
            AchadoClinico(
                "Procure uma unidade de saúde o quanto antes para avaliação e exame de malária.",
                ids,
            )
        )
    return condutas, sinais, urgencias


def _avaliar_medicamento(
    medicamento: str,
    doencas: list[str],
    contrato: ContratoRoteado,
    buscar: _BuscaClinica,
) -> AvaliacaoMedicamento | None:
    if medicamento not in _MEDICAMENTOS:
        return None
    regra = _MEDICAMENTOS[medicamento]
    perfil = contrato.entrada.perfil_usuario
    relato = contrato.entrada.consulta.relato_textual

    if regra in {"ibuprofeno", "aas"} and "dengue" in doencas:
        protocolo = buscar("aines")
        bula = buscar(f"{regra}_restricao")
        gravidade = buscar("aines_gravidade") if protocolo and not bula else ()
        if protocolo or bula:
            grave = bool(bula or gravidade)
            return AvaliacaoMedicamento(
                medicamento,
                "CONTRAINDICADO",
                "ALERTA_RISCO_GRAVE" if grave else "CONTRAINDICADA",
                AchadoClinico(
                    "O medicamento é contraindicado na suspeita de dengue."
                    + (" Há risco de sangramento." if grave else ""),
                    protocolo + bula + gravidade,
                ),
            )

    alergias = set(map(normalizar_medicamento, perfil.alergias_conhecidas))
    alergia_classe = regra == "ibuprofeno" and (
        "aines" in alergias or "acido_acetilsalicilico" in alergias
    )
    if medicamento in alergias or alergia_classe:
        if ids := buscar(f"{regra}_alergia"):
            return AvaliacaoMedicamento(
                medicamento,
                "CONTRAINDICADO",
                "CONTRAINDICADA",
                AchadoClinico(
                    "O medicamento é contraindicado pela alergia informada.", ids
                ),
            )
        return None

    if (
        perfil.gestante
        and regra in {"ibuprofeno", "aas"}
        and perfil.semanas_gestacao is not None
        and perfil.semanas_gestacao >= 28
        and (ids := buscar(f"{regra}_restricao"))
    ):
        cautela = buscar("ibuprofeno_gravidez") if regra == "ibuprofeno" else ()
        return AvaliacaoMedicamento(
            medicamento,
            "CONTRAINDICADO",
            "CONTRAINDICADA",
            AchadoClinico(
                "O medicamento é contraindicado no terceiro trimestre da gestação.",
                ids + cautela,
            ),
        )

    if (
        perfil.faixa_etaria != "adulto"
        or perfil.gestante
        or perfil.lactante
        or perfil.comorbidades
        or perfil.alergias_conhecidas
    ):
        return None

    if doencas == ["dengue"] and regra in {"dipirona", "paracetamol"}:
        protocolo = buscar("dengue_analgesicos")
        bula = buscar(f"{regra}_indicacao")
        if protocolo and bula:
            return AvaliacaoMedicamento(
                medicamento,
                "INDICADO",
                "INDICADA",
                AchadoClinico(
                    "O protocolo prevê este medicamento para alívio de sintomas sob orientação profissional.",
                    protocolo + bula,
                ),
            )
    if (
        not doencas
        and regra == "ibuprofeno"
        and _sinal_relato(relato, r"dor muscular|dores musculares")
        and (ids := buscar("ibuprofeno_indicacao"))
    ):
        return AvaliacaoMedicamento(
            medicamento,
            "INDICADO",
            "INDICADA",
            AchadoClinico(
                "A bula descreve indicação para dor musculoesquelética. Confirme o uso com um profissional.",
                ids,
            ),
        )
    return None


def avaliar_medicamentos_condutas(
    contrato: ContratoRoteado, recuperador: RecuperadorMedicamentos
) -> ResultadoMedicamentosCondutas:
    """Avalia riscos e condutas sustentados pelo RAG, sem montar o envelope final."""
    insuficiente = ResultadoMedicamentosCondutas(
        "EVIDENCIA_INSUFICIENTE",
        "A base oficial não trouxe informação suficiente. Procure orientação de um profissional de saúde.",
    )
    rota = contrato.roteamento
    if _AGENTE not in rota.agentes_alvo:
        return insuficiente

    entidades = rota.entidades_normalizadas
    doencas = unir(map(normalizar_doenca, entidades.doencas_suspeitas))
    cobertas = tuple(d for d in doencas if d in {"dengue", "malaria"})
    medicamentos = unir(map(normalizar_medicamento, entidades.medicamentos_dcb))
    publico: list[PublicoAlvo] = ["geral", "adulto"]
    perfil = contrato.entrada.perfil_usuario
    if perfil.gestante:
        publico.append("gestante")
    if "dengue" in cobertas:
        publico.append("pacientes_com_dengue")
    if "malaria" in cobertas:
        publico.append("pacientes_com_malaria")
    buscar = _BuscaClinica(recuperador, publico)
    avaliacoes = tuple(
        avaliacao
        for medicamento in medicamentos
        if (avaliacao := _avaliar_medicamento(medicamento, doencas, contrato, buscar))
        is not None
    )

    condutas, sinais, urgencias = [], [], []
    relato = contrato.entrada.consulta.relato_textual
    for doenca in cobertas:
        iniciais, sinais_doenca, urgencias_doenca = _condutas_doenca(
            doenca, relato, buscar
        )
        condutas.extend(iniciais)
        sinais.extend(sinais_doenca)
        urgencias.extend(urgencias_doenca)
    if urgencias:
        # Una os suportes sem duplicar a primeira orientação na resposta.
        ids = tuple(unir(*(achado.chunk_ids for achado in urgencias)))
        condutas = [
            AchadoClinico(urgencias[0].texto, ids),
            *(achado for achado in condutas if achado.texto == "Evite se automedicar."),
        ]
        avaliacoes = tuple(a for a in avaliacoes if a.status != "INDICADO")
    if not (avaliacoes or condutas or sinais):
        return insuficiente

    classificacoes = [avaliacao.classificacao for avaliacao in avaliacoes]
    if urgencias:
        classificacoes.append("ALERTA_RISCO_GRAVE")
    ids_usados = {
        id_
        for a in [*(m.achado for m in avaliacoes), *condutas, *sinais]
        for id_ in a.chunk_ids
    }
    faltantes = [
        m for m in medicamentos if not any(a.medicamento == m for a in avaliacoes)
    ]
    resumo = "Confira os achados sustentados pelos documentos oficiais recuperados."
    if faltantes:
        resumo += " Evidência insuficiente para avaliar: " + ", ".join(faltantes) + "."
    return ResultadoMedicamentosCondutas(
        classificacao_parcial=maior_severidade(classificacoes or ["ORIENTACAO_GERAL"]),
        resumo_agente=resumo,
        medicamentos=avaliacoes,
        condutas_seguras=tuple(condutas),
        sinais_de_alarme=tuple(sinais),
        doencas_avaliadas=cobertas,
        trechos_recuperados=tuple(
            t for k, t in buscar.trechos.items() if k in ids_usados
        ),
    )


def responder_medicamentos_condutas(
    contrato: ContratoRoteado, recuperador: RecuperadorMedicamentos
) -> SaidaMedicamentosCondutas:
    """Saída do agente no schema, com cada orientação ligada aos seus trechos."""
    resultado = avaliar_medicamentos_condutas(contrato, recuperador)
    trechos = {trecho.chunk_id: trecho for trecho in resultado.trechos_recuperados}
    registro = RegistroDeEvidencias()

    def citar(achado: AchadoClinico) -> list[str]:
        # Um chunk citado fora de trechos_recuperados é defeito do agente:
        # o KeyError impede que a orientação saia sem o trecho.
        return registro.citar_todos(trechos[id_] for id_ in achado.chunk_ids)

    def orientacoes(achados: tuple[AchadoClinico, ...]) -> list[OrientacaoCitada]:
        return [
            OrientacaoCitada(texto=a.texto, evidencia_ids=citar(a)) for a in achados
        ]

    medicamentos = [
        MedicamentoAvaliado(
            medicamento=avaliacao.medicamento,
            status=avaliacao.status,
            justificativa=avaliacao.achado.texto,
            evidencia_ids=citar(avaliacao.achado),
        )
        for avaliacao in resultado.medicamentos
    ]
    achados = AchadosMedicamentosCondutas(
        medicamentos_avaliados=medicamentos,
        doenca_ou_condicao_contexto=", ".join(resultado.doencas_avaliadas) or None,
        condutas_seguras=orientacoes(resultado.condutas_seguras),
        sinais_de_alarme=orientacoes(resultado.sinais_de_alarme),
        resumo_agente=resultado.resumo_agente,
    )
    return SaidaMedicamentosCondutas(
        classificacao_parcial=resultado.classificacao_parcial,
        achados_estruturados=achados,
        evidencias_recuperadas=registro.evidencias,
    )
