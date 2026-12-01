import json
import re
import tomllib
from pathlib import Path
from typing import get_args

import pytest

from src.agents.schemas import (
    SEVERIDADE,
    ClassificacaoRisco,
    EvidenciaRecuperada,
    RotaAcionada,
    VacinaAvaliada,
    maior_severidade,
)
from src.ui.contrato import ALERGIAS, DOENCAS_SUSPEITAS, VACINAS
from src.ui.exemplos import EXEMPLOS, exemplo

RAIZ = Path(__file__).resolve().parents[1]

# Campos obrigatórios da resposta (Seção 5.1 do contrato).
CAMPOS_OBRIGATORIOS = {
    "request_id",
    "timestamp_resposta",
    "rota_acionada",
    "agentes_executados",
    "classificacao_risco",
    "resumo_decisao",
    "detalhamento_vacinal",
    "detalhamento_clinico_medicamentoso",
    "evidencias_oficiais",
    "disclaimer_medico",
    "metadados_execucao",
}

# Status de cada item convertido em classificação (Seção 5.2, regra 2).
CLASSIFICACAO_DO_STATUS = {
    "INDICADA": "INDICADA",
    "INDICADO": "INDICADA",
    "AVALIAR_COM_MEDICO": "ORIENTACAO_GERAL",
    "CONTRAINDICADA": "CONTRAINDICADA",
    "CONTRAINDICADO": "CONTRAINDICADA",
}

ROTAS_COM_VACINAL = {"triagem_vacinal", "hibrida"}
ROTAS_COM_CLINICO = {"interacao_medicamentosa", "condutas_doenca", "hibrida"}

# Termos extras que não estão nos vocabulários da tela nem do catálogo.
TERMOS_CLINICOS_EXTRAS = {"ibuprofeno", "dtpa", "covid", "aas", "gestante", "gravidez"}

PARAMETROS = pytest.mark.parametrize("classificacao", list(EXEMPLOS))


def _termos_clinicos() -> set[str]:
    """Nomes reais de vacinas, remédios e doenças do MVP."""
    termos = set(TERMOS_CLINICOS_EXTRAS)
    for chave in (*VACINAS, *ALERGIAS, *DOENCAS_SUSPEITAS):
        termos.add(chave.replace("_", " "))

    catalogo = tomllib.loads(
        (RAIZ / "data" / "catalogo_fontes.toml").read_text(encoding="utf-8")
    )
    for fonte in catalogo["fontes"]:
        termos.add(fonte["entidade_principal"].replace("_", " "))
        for regra in fonte.get("regras_entidade", []):
            termos.add(regra["entidade"].replace("_", " "))
    termos.discard("calendario vacinal")  # nome de categoria, não de vacina
    return termos


def _itens(resposta: dict) -> list[tuple[str, list[str]]]:
    """(status, evidencia_ids) de cada item avaliado na resposta."""
    itens = []
    vacinal = resposta["detalhamento_vacinal"] or {}
    for vacina in vacinal.get("vacinas_pendentes", []):
        itens.append((vacina["status"], vacina["evidencia_ids"]))
    clinico = resposta["detalhamento_clinico_medicamentoso"] or {}
    if clinico.get("status_uso"):
        itens.append((clinico["status_uso"], clinico.get("evidencia_ids", [])))
    return itens


def test_ha_um_exemplo_por_selo_do_contrato() -> None:
    assert set(EXEMPLOS) == set(get_args(ClassificacaoRisco))
    for classificacao, resposta in EXEMPLOS.items():
        assert resposta["classificacao_risco"] == classificacao


@PARAMETROS
def test_exemplo_tem_os_campos_e_valores_do_contrato(classificacao: str) -> None:
    resposta = EXEMPLOS[classificacao]

    assert CAMPOS_OBRIGATORIOS <= resposta.keys()
    assert resposta["rota_acionada"] in get_args(RotaAcionada)
    assert resposta["disclaimer_medico"].strip()
    if resposta["detalhamento_vacinal"] is not None:
        assert resposta["rota_acionada"] in ROTAS_COM_VACINAL
    if resposta["detalhamento_clinico_medicamentoso"] is not None:
        assert resposta["rota_acionada"] in ROTAS_COM_CLINICO


@PARAMETROS
def test_evidencias_e_vacinas_passam_nos_moldes_dos_schemas(classificacao: str) -> None:
    resposta = EXEMPLOS[classificacao]

    for evidencia in resposta["evidencias_oficiais"]:
        EvidenciaRecuperada.model_validate(evidencia)
    vacinal = resposta["detalhamento_vacinal"] or {}
    for vacina in vacinal.get("vacinas_pendentes", []):
        VacinaAvaliada.model_validate(vacina)


@PARAMETROS
def test_toda_evidencia_citada_existe(classificacao: str) -> None:
    resposta = EXEMPLOS[classificacao]
    existentes = {e["evidencia_id"] for e in resposta["evidencias_oficiais"]}
    citadas = {ev for _, ids in _itens(resposta) for ev in ids}

    assert citadas <= existentes


@PARAMETROS
def test_selo_e_pelo_menos_tao_grave_quanto_o_pior_item(classificacao: str) -> None:
    resposta = EXEMPLOS[classificacao]
    pior = maior_severidade(CLASSIFICACAO_DO_STATUS[s] for s, _ in _itens(resposta))

    if pior != "EVIDENCIA_INSUFICIENTE":
        selo = resposta["classificacao_risco"]
        assert SEVERIDADE.get(selo, -1) >= SEVERIDADE[pior]


def test_evidencia_insuficiente_nao_tem_fonte_nem_recomendacao() -> None:
    resposta = EXEMPLOS["EVIDENCIA_INSUFICIENTE"]

    assert resposta["rota_acionada"] == "evidencia_insuficiente"
    assert resposta["evidencias_oficiais"] == []
    assert resposta["detalhamento_vacinal"] is None
    assert resposta["detalhamento_clinico_medicamentoso"] is None


@pytest.mark.parametrize(
    "classificacao", [c for c in EXEMPLOS if c != "EVIDENCIA_INSUFICIENTE"]
)
def test_recomendacao_sempre_tem_ao_menos_uma_evidencia(classificacao: str) -> None:
    assert EXEMPLOS[classificacao]["evidencias_oficiais"]


@PARAMETROS
def test_exemplo_nao_cita_vacina_remedio_ou_doenca_real(classificacao: str) -> None:
    resposta = EXEMPLOS[classificacao]
    # Só os textos que aparecem para a pessoa; os códigos do contrato
    # (rota, categoria, seção) ficam de fora.
    textos = json.dumps(
        {
            "resumo": resposta["resumo_decisao"],
            "vacinal": resposta["detalhamento_vacinal"],
            "clinico": resposta["detalhamento_clinico_medicamentoso"],
            "evidencias": [
                (e["titulo_documento"], e["trecho_literal"])
                for e in resposta["evidencias_oficiais"]
            ],
        },
        ensure_ascii=False,
    ).lower()

    encontrados = {
        termo
        for termo in _termos_clinicos()
        if re.search(rf"\b{re.escape(termo)}\b", textos)
    }
    assert not encontrados


def test_exemplo_devolve_copia() -> None:
    copia = exemplo("INDICADA")
    copia["classificacao_risco"] = "ALTERADO"

    assert EXEMPLOS["INDICADA"]["classificacao_risco"] == "INDICADA"
