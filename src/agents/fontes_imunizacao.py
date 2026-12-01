"""Trechos revisados do corpus-v1.0.0 que sustentam as regras de imunização.

Ao atualizar o corpus, revise as regras com os novos trechos oficiais antes de
atualizar os hashes. O agente só cita texto efetivamente recuperado pelo RAG.
"""

from dataclasses import dataclass
from hashlib import sha256

from src.agents.schemas import Secao
from src.rag.recuperacao import TrechoRecuperado


@dataclass(frozen=True)
class FonteRegra:
    chunk_id: str
    doc_id: str
    entidade: str
    secao: Secao
    hash_texto: str

    def corresponde(self, trecho: TrechoRecuperado) -> bool:
        # Normaliza espaços na verificação, mantendo a citação original na saída.
        texto = " ".join(trecho.texto_literal.split()).encode("utf-8")
        return (
            trecho.chunk_id == self.chunk_id
            and trecho.doc_id == self.doc_id
            and trecho.entidade_principal == self.entidade
            and trecho.secao == self.secao
            and sha256(texto).hexdigest() == self.hash_texto
        )


FONTES: dict[str, tuple[FonteRegra, ...]] = {
    "dtpa": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p02-c04",
            "DOC-MS-CALENDARIO-2026",
            "dtpa",
            "esquema_vacinal",
            "9b11a13ee0b7061623b5f98cf7a91111e5e35c7df11abc9c887c6ac195b55d79",
        ),
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p03-c01",
            "DOC-MS-CALENDARIO-2026",
            "dtpa",
            "esquema_vacinal",
            "15a1fe2d4dedb849e48ede4563d8129ddb1b444084b95f214f482214e8900a07",
        ),
    ),
    "dt_gestante": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p02-c03",
            "DOC-MS-CALENDARIO-2026",
            "dtpa",
            "esquema_vacinal",
            "12d0e5926a67490e4dd3a1d9e115aade2990c3e5e0acb286085c6d40f99ba80e",
        ),
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p03-c01",
            "DOC-MS-CALENDARIO-2026",
            "dtpa",
            "esquema_vacinal",
            "15a1fe2d4dedb849e48ede4563d8129ddb1b444084b95f214f482214e8900a07",
        ),
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p02-c04",
            "DOC-MS-CALENDARIO-2026",
            "dtpa",
            "esquema_vacinal",
            "9b11a13ee0b7061623b5f98cf7a91111e5e35c7df11abc9c887c6ac195b55d79",
        ),
    ),
    "dt_adulto": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p54-c03",
            "DOC-MS-CALENDARIO-2026",
            "dupla_adulto_dt",
            "esquema_vacinal",
            "17dfc5a7ae2028f082e737928c43a554e5b7d96aee076546bb00e9d4d949f121",
        ),
    ),
    "hepatite_gestante": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p07-c03",
            "DOC-MS-CALENDARIO-2026",
            "hepatite_b",
            "esquema_vacinal",
            "baa48b2f51eb3a709b7fc32041f61ad1279c18a71670f620ac0bee9f2fd53123",
        ),
    ),
    "hepatite_adulto": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p07-c02",
            "DOC-MS-CALENDARIO-2026",
            "hepatite_b",
            "esquema_vacinal",
            "6ffab55739cf5f038511744105816566bb6be9b6540a39dc69fde6dc5bc00917",
        ),
    ),
    "influenza_gestante": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p25-c02",
            "DOC-MS-CALENDARIO-2026",
            "influenza",
            "esquema_vacinal",
            "a9840a1f4842f862bacd2f2a95ca1acb5e40aadbd657dbcdbb8391bed3d4ed39",
        ),
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p26-c01",
            "DOC-MS-CALENDARIO-2026",
            "influenza",
            "esquema_vacinal",
            "361fc40e40752623ab575fce07af4d010f447fb3c0cd6c32245500365cd1c007",
        ),
    ),
    "influenza_adulto": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p27-c03",
            "DOC-MS-CALENDARIO-2026",
            "influenza",
            "esquema_vacinal",
            "9c80fbdb2ee94f764a88a1e89ba059ad36def8697ee28e0cf8f3ef6319d5a339",
        ),
    ),
    "covid": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p28-c04",
            "DOC-MS-CALENDARIO-2026",
            "covid_19",
            "esquema_vacinal",
            "77eb6747dbf3721893c822320790d3fb38e5e06399fd8ede180787595da74826",
        ),
    ),
    "vsr": (
        FonteRegra(
            "ms-nt-119-2025-esquema-vacinal-p01-c01",
            "DOC-MS-NT-DTPA",
            "vsr",
            "esquema_vacinal",
            "e3a163f938fd6c203ad4f01a3ec03c700260daf71edebf12c410f8b026d24ea6",
        ),
        FonteRegra(
            "ms-calendario-2026-advertencias-e-precaucoes-p05-c07",
            "DOC-MS-CALENDARIO-2026",
            "vsr",
            "advertencias_e_precaucoes",
            "a10131c47cc1bb16dc7820bb2fc3f63ba9d6e4671560b9305a8de3c3cb4b674e",
        ),
    ),
    "febre_amarela_restricao": (
        FonteRegra(
            "ms-nt-27-2025-contraindicacoes-p04-c03",
            "DOC-MS-NT-FEBRE-AMARELA",
            "febre_amarela",
            "contraindicacoes",
            "4949dc56090bb3e5ecee06973cf71ae90c9a971cb4e63c1bedfe27f1b1488a4f",
        ),
    ),
    "febre_amarela_excecao": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p31-c02",
            "DOC-MS-CALENDARIO-2026",
            "febre_amarela",
            "esquema_vacinal",
            "48340c6261c60f6270e848496d9c679df496665822aad777c136e626616a8fd0",
        ),
        FonteRegra(
            "ms-calendario-2026-advertencias-e-precaucoes-p32-c05",
            "DOC-MS-CALENDARIO-2026",
            "febre_amarela",
            "advertencias_e_precaucoes",
            "0fa110f1e48ab0d565d4818cb32575e983266ca673b9f96a12354cea1d8def7f",
        ),
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p30-c01",
            "DOC-MS-CALENDARIO-2026",
            "febre_amarela",
            "esquema_vacinal",
            "76661a6ee642cb7888cacb013d2c3523fd6d0b1a43d2101cac7ca9271ff16a3d",
        ),
    ),
    "febre_amarela_adulto": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p31-c02",
            "DOC-MS-CALENDARIO-2026",
            "febre_amarela",
            "esquema_vacinal",
            "48340c6261c60f6270e848496d9c679df496665822aad777c136e626616a8fd0",
        ),
        FonteRegra(
            "ms-nt-27-2025-esquema-vacinal-p03-c02",
            "DOC-MS-NT-FEBRE-AMARELA",
            "febre_amarela",
            "esquema_vacinal",
            "f88928063374592179870471b5373fd0683b459d48c8b63e1b28eca429f50839",
        ),
    ),
    "dengue_restricao": (
        FonteRegra(
            "anvisa-bula-qdenga-gravidez-e-lactacao-p04-c01",
            "DOC-ANVISA-BULA-VACINA-DENGUE",
            "dengue",
            "gravidez_e_lactacao",
            "c8f3f4656e213caa1aa318826383e2e7f4c9af0a96388c0846a17033970bf0ba",
        ),
        FonteRegra(
            "ms-calendario-2026-contraindicacoes-p53-c02",
            "DOC-MS-CALENDARIO-2026",
            "dengue",
            "contraindicacoes",
            "6a05bde35e00191220193d2df8282f42cc6be4f895a555ba63520716a74731d0",
        ),
    ),
    "dengue_adulto": (
        FonteRegra(
            "ms-calendario-2026-esquema-vacinal-p51-c01",
            "DOC-MS-CALENDARIO-2026",
            "dengue",
            "esquema_vacinal",
            "b44f60559b72d8aa18b06644df0029ad30472ab14a6175d3d5bfb9159e3e7e22",
        ),
    ),
    "triplice_adulto": (
        FonteRegra(
            "ms-calendario-2026-contraindicacoes-p37-c04",
            "DOC-MS-CALENDARIO-2026",
            "triplice_viral",
            "contraindicacoes",
            "fcb6bee08d21a345106fe21c4df46a5a579f23ab3853f1a33947566084b441f8",
        ),
    ),
}
