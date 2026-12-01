"""Critérios 1 e 2 da triagem clínica. A saída interna alimenta o critério 3."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from src.agents.fontes_medicamentos_condutas import FONTES
from src.agents.normalizacao import chave, normalizar_medicamento
from src.agents.schemas import (
    ClassificacaoRisco,
    ContratoRoteado,
    PublicoAlvo,
    StatusUso,
)
from src.rag.recuperacao import FiltrosBusca, ResultadoBusca, TrechoRecuperado

_MEDICAMENTOS = {
    "ibuprofeno": "ibuprofeno",
    "acido_acetilsalicilico": "aas",
    "dipirona": "dipirona",
    "paracetamol": "paracetamol",
}
_CONSULTAS = {
    "aines": "Suspeita de dengue: não utilizar salicilatos nem anti-inflamatórios não esteroides",
    "aines_gravidade": "Dengue grave: risco de hemorragia do aparelho digestivo com AAS e anti-inflamatórios não esteroides",
    "dengue_analgesicos": "Manejo inicial de dor e febre na dengue: paracetamol ou dipirona conforme avaliação médica",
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
