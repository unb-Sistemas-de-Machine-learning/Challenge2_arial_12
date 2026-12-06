"""Interface unificada de consulta do EvidencIA Saúde (issue #12).

Executar na raiz do repositório:

    uv run streamlit run src/ui/app.py

Sem a variável ``EVIDENCIA_API_URL``, a interface roda em modo demonstração.
O painel de resposta (issue #17) mostra o selo de risco, as recomendações em
tópicos, a evidência oficial e o aviso médico, conforme a Seção 5 do contrato.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# O `streamlit run` coloca apenas a pasta deste arquivo no sys.path.
RAIZ_REPOSITORIO = Path(__file__).resolve().parents[2]
if str(RAIZ_REPOSITORIO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPOSITORIO))

import streamlit as st

from src.ui.cliente import (
    DISCLAIMER_PADRAO,
    ErroConsulta,
    consultar,
    enviar_feedback,
    url_api,
)
from src.ui.contrato import (
    ALERGIAS,
    ANO_DOSE_MAX,
    ANO_DOSE_MIN,
    COMORBIDADES,
    DOENCAS_SUSPEITAS,
    IDADE_MAX,
    RELATO_MAX,
    SEMANAS_GESTACAO_MAX,
    SEMANAS_GESTACAO_MIN,
    TEXTO_CURTO_MAX,
    VACINAS,
    FormularioConsulta,
    VacinaTomada,
    montar_payload,
    validar,
)
from src.ui.exemplos import EXEMPLOS, exemplo, previsualizacao_ativa

# Selo de cada classificação: (nome exibido, cor da etiqueta, ícone).
# Cada selo tem cor, ícone e nome, para não depender só da cor. Vermelho é
# alerta: a contraindicação e o alerta grave, que se distinguem pelo ícone e
# pelo nome. Por isso a cor principal do tema não é vermelha
# (.streamlit/config.toml).
SELOS = {
    "INDICADA": ("Indicada", "green", ":material/check_circle:"),
    "CONTRAINDICADA": ("Contraindicada", "red", ":material/block:"),
    "ALERTA_RISCO_GRAVE": ("Alerta de risco grave", "red", ":material/emergency:"),
    "ORIENTACAO_GERAL": ("Orientação geral", "blue", ":material/info:"),
    "EVIDENCIA_INSUFICIENTE": ("Evidência insuficiente", "gray", ":material/help:"),
}
# Valor fora do contrato: mostra o próprio valor em cinza, sem quebrar a tela.
COR_SELO_DESCONHECIDO = "gray"
ICONE_SELO_DESCONHECIDO = ":material/help:"

# Status de cada item (vacina ou remédio): (nome exibido, cor, ícone).
# Tudo o que pede atenção tem cor de alerta, e o tom diz o tamanho: vermelho
# para o contraindicado e laranja para o "avaliar com médico".
_ICONE_ATENCAO = ":material/warning:"
STATUS_DOS_ITENS = {
    "INDICADA": ("Indicada", "green", ":material/check_circle:"),
    "INDICADO": ("Indicado", "green", ":material/check_circle:"),
    "CONTRAINDICADA": ("Contraindicada", "red", ":material/block:"),
    "CONTRAINDICADO": ("Contraindicado", "red", ":material/block:"),
    "AVALIAR_COM_MEDICO": ("Avaliar com médico", "orange", _ICONE_ATENCAO),
}

# Nomes legíveis dos metadados da evidência (Seção 4 do contrato). Um valor
# fora destas listas aparece como veio.
ORGAOS = {"ANVISA": "Anvisa", "MINISTERIO_DA_SAUDE": "Ministério da Saúde"}
CATEGORIAS = {
    "bula_medicamento": "Bula de medicamento",
    "bula_vacina": "Bula de vacina",
    "calendario_vacinal": "Calendário vacinal",
    "protocolo_clinico": "Protocolo clínico",
    "nota_tecnica": "Nota técnica",
}
SECOES = {
    "indicacoes": "Indicações",
    "contraindicacoes": "Contraindicações",
    "advertencias_e_precaucoes": "Advertências e precauções",
    "gravidez_e_lactacao": "Gravidez e lactação",
    "interacoes_medicamentosas": "Interações medicamentosas",
    "esquema_vacinal": "Esquema vacinal",
    "manejo_clinico": "Manejo clínico",
    "sinais_de_alarme": "Sinais de alarme",
    "condutas_gerais": "Condutas gerais",
}
# Símbolos que o Markdown do Streamlit leria como formatação.
SIMBOLOS_MARKDOWN = set("\\`*_{}[]<>()#+-.!|~:$")


def secao_perfil() -> dict:
    st.subheader("Seu perfil")
    idade = st.number_input(
        "Idade (anos)", min_value=0, max_value=IDADE_MAX, value=30, step=1
    )
    gestante = st.toggle("Estou gestante", key="gestante")

    semanas = None
    if gestante:
        semanas = st.number_input(
            "Semana de gestação (opcional)",
            min_value=SEMANAS_GESTACAO_MIN,
            max_value=SEMANAS_GESTACAO_MAX,
            value=None,
            step=1,
            placeholder="Ex.: 20",
        )
    lactante = st.toggle("Estou amamentando", key="lactante")

    comorbidades = st.multiselect(
        "Condições de saúde (opcional)",
        options=list(COMORBIDADES),
        format_func=COMORBIDADES.get,
        placeholder="Selecione, se houver",
    )
    alergias = st.multiselect(
        "Alergias conhecidas (opcional)",
        options=list(ALERGIAS),
        format_func=ALERGIAS.get,
        placeholder="Selecione, se houver",
    )
    return {
        "idade_anos": int(idade),
        "gestante": gestante,
        "semanas_gestacao": int(semanas) if semanas is not None else None,
        "lactante": lactante,
        "comorbidades": comorbidades,
        "alergias_conhecidas": alergias,
    }


def secao_vacinas() -> list[VacinaTomada]:
    st.subheader("Vacinas que você já tomou")
    st.caption("Marque as que constam no seu cartão. Se não souber, deixe em branco.")
    tomadas: list[VacinaTomada] = []
    for chave, rotulo in VACINAS.items():
        marcada = st.checkbox(rotulo, key=f"vacina_{chave}")
        if not marcada:
            continue
        col_doses, col_ano = st.columns(2)
        doses = col_doses.number_input(
            "Doses",
            min_value=1,
            max_value=10,
            value=1,
            step=1,
            key=f"doses_{chave}",
        )
        ano = col_ano.number_input(
            "Última dose (ano)",
            min_value=ANO_DOSE_MIN,
            max_value=ANO_DOSE_MAX,
            value=None,
            step=1,
            placeholder="Ex.: 2014",
            key=f"ano_{chave}",
        )
        tomadas.append(
            VacinaTomada(
                vacina=chave,
                doses_tomadas=int(doses),
                ano_ultima_dose=int(ano) if ano is not None else None,
            )
        )
    return tomadas


def secao_consulta() -> dict:
    st.subheader("Sua dúvida")
    relato = st.text_area(
        "Descreva seus sintomas ou sua dúvida",
        max_chars=RELATO_MAX,
        placeholder=(
            "Ex.: Estou com febre alta e dor no corpo desde ontem, suspeito de "
            "dengue. Posso tomar ibuprofeno?"
        ),
        key="relato",
    )
    col_doenca, col_med, col_vac = st.columns(3)
    doenca = col_doenca.selectbox(
        "Doença suspeita (opcional)",
        options=[None, *DOENCAS_SUSPEITAS],
        format_func=lambda chave: (
            "Nenhuma / não sei" if chave is None else DOENCAS_SUSPEITAS[chave]
        ),
    )
    medicamento = col_med.text_input(
        "Remédio que pretende tomar (opcional)",
        max_chars=TEXTO_CURTO_MAX,
        placeholder="Ex.: Ibuprofeno",
    )
    vacina = col_vac.text_input(
        "Vacina sobre a qual tem dúvida (opcional)",
        max_chars=TEXTO_CURTO_MAX,
        placeholder="Ex.: dTpa",
    )
    return {
        "relato_textual": relato,
        "suspeita_doenca": doenca,
        "medicamento_consultado": medicamento,
        "vacina_consultada": vacina,
    }


def exibir_selo(classificacao: str, resumo: str) -> None:
    """Caixa com a etiqueta colorida do selo e o resumo da decisão."""
    nome, cor, icone = SELOS.get(
        classificacao,
        (classificacao, COR_SELO_DESCONHECIDO, ICONE_SELO_DESCONHECIDO),
    )
    with st.container(border=True):
        st.badge(_escapar(nome), icon=icone, color=cor)
        if resumo:
            st.markdown(_escapar(resumo))


def _texto(valor: object) -> str:
    """O texto do campo, ou vazio se ele faltar ou vier com outro tipo."""
    return valor.strip() if isinstance(valor, str) else ""


def _textos(valor: object) -> list[str]:
    """Os textos da lista, ignorando o campo se ele não for uma lista."""
    if not isinstance(valor, list):
        return []
    return [texto for texto in map(_texto, valor) if texto]


# Símbolos que formatam no meio de um texto curto. Ponto, hífen e parênteses
# ficam de fora para o texto não encher de barras; o marcador de lista no
# começo da linha é tratado à parte.
SIMBOLOS_EM_TEXTO = set("\\`*_{}[]<>#|~$")
_MARCADOR_DE_LISTA = re.compile(r"^(\s*)([-+]|\d+[.)])", re.MULTILINE)


def _escapar(texto: str) -> str:
    """O texto vindo da API, para aparecer como está, sem virar formatação.

    Sem isso, ``**`` vira negrito, ``$x$`` vira fórmula, ``#`` vira título e
    ``[texto](url)`` vira link clicável.
    """
    escapado = "".join(f"\\{c}" if c in SIMBOLOS_EM_TEXTO else c for c in texto)
    return _MARCADOR_DE_LISTA.sub(r"\1\\\2", escapado)


def _com_fonte(item: dict, fontes: set[str]) -> bool:
    """Se o item cita ao menos uma fonte, e todas estão entre as mostradas.

    Contrato, Seção 5.1: todo item cita ao menos uma evidência existente. A API
    já barra o item sem fonte; a tela esconde de novo, como segunda proteção.
    """
    ids = _textos(item.get("evidencia_ids"))
    return bool(ids) and set(ids) <= fontes


def _itens_avaliados(valor: object, campo_nome: str, fontes: set[str]) -> list[dict]:
    """Os itens avaliados (vacinas ou remédios) que têm algo para mostrar.

    Ignora o campo se ele não for lista e os itens que não são objeto, que vêm
    sem nome, status e justificativa, ou que não têm fonte na tela.
    """
    return [
        item
        for item in (valor if isinstance(valor, list) else [])
        if isinstance(item, dict)
        and any(_texto(item.get(c)) for c in (campo_nome, "status", "justificativa"))
        and _com_fonte(item, fontes)
    ]


def _orientacoes(valor: object, fontes: set[str]) -> list[tuple[str, list[str]]]:
    """(texto, códigos das fontes) de cada conduta ou sinal de alarme.

    Cada item vem como ``{texto, evidencia_ids}`` (contrato, Seção 5.1). O que
    vier fora desse molde, como texto solto, ou sem fonte na tela, é ignorado.
    """
    orientacoes = []
    for item in valor if isinstance(valor, list) else []:
        if (
            isinstance(item, dict)
            and (texto := _texto(item.get("texto")))
            and _com_fonte(item, fontes)
        ):
            orientacoes.append((texto, _textos(item.get("evidencia_ids"))))
    return orientacoes


def _topicos_com_fonte(orientacoes: list[tuple[str, list[str]]]) -> str:
    """Um tópico por orientação, com os códigos das fontes no fim."""
    return "\n".join(
        f"- {_escapar(texto)} ({_escapar(', '.join(ids))})"
        for texto, ids in orientacoes
    )


def exibir_status(status: str) -> None:
    """Etiqueta do status de um item: verde, laranja (atenção) ou vermelho."""
    if status in STATUS_DOS_ITENS:
        nome, cor, icone = STATUS_DOS_ITENS[status]
    else:
        nome, cor, icone = status, COR_SELO_DESCONHECIDO, ICONE_SELO_DESCONHECIDO
    st.badge(_escapar(nome), icon=icone, color=cor)


def exibir_fontes(evidencia_ids: list[str]) -> None:
    if evidencia_ids:
        rotulo = "Fonte" if len(evidencia_ids) == 1 else "Fontes"
        st.caption(f"{rotulo}: {_escapar(', '.join(evidencia_ids))}")


def exibir_item_avaliado(item: dict, campo_nome: str) -> None:
    """Uma vacina ou um remédio: status, nome, justificativa e fontes."""
    status = _texto(item.get("status"))
    if status:
        exibir_status(status)
    nome = _texto(item.get(campo_nome))
    if nome:
        st.markdown(f"**{_escapar(nome)}**")
    justificativa = _texto(item.get("justificativa"))
    if justificativa:
        st.markdown(_escapar(justificativa))
    exibir_fontes(_textos(item.get("evidencia_ids")))


def exibir_vacinas(detalhamento: object, fontes: set[str]) -> None:
    """Bloco "Vacinas": as em dia e as pendentes, cada uma com seu status."""
    if not isinstance(detalhamento, dict):
        return
    em_dia = _textos(detalhamento.get("vacinas_em_dia"))
    pendentes = _itens_avaliados(
        detalhamento.get("vacinas_pendentes"), "vacina", fontes
    )
    if not em_dia and not pendentes:
        return

    with st.container(border=True):
        st.markdown("#### Vacinas")
        if em_dia:
            st.markdown(f"**Em dia:** {_escapar(', '.join(em_dia))}")
        if pendentes:
            st.markdown("**Pendentes**")
        for vacina in pendentes:
            exibir_item_avaliado(vacina, "vacina")


def _titulo_clinico(medicamentos: list[dict]) -> str:
    # Sem remédio avaliado (rota de condutas), o título fala só das condutas.
    if not medicamentos:
        return "#### Condutas"
    if len(medicamentos) == 1:
        return "#### Remédio e condutas"
    return "#### Remédios e condutas"


def exibir_clinico(detalhamento: object, fontes: set[str]) -> None:
    """Bloco dos remédios e das condutas, cada item com a própria fonte."""
    if not isinstance(detalhamento, dict):
        return
    medicamentos = _itens_avaliados(
        detalhamento.get("medicamentos_avaliados"), "medicamento", fontes
    )
    contexto = _texto(detalhamento.get("doenca_ou_condicao_contexto"))
    condutas = _orientacoes(detalhamento.get("condutas_seguras"), fontes)
    sinais = _orientacoes(detalhamento.get("sinais_de_alarme"), fontes)
    # O contexto sozinho não é recomendação e não abre o bloco.
    if not any((medicamentos, condutas, sinais)):
        return

    with st.container(border=True):
        st.markdown(_titulo_clinico(medicamentos))
        for medicamento in medicamentos:
            exibir_item_avaliado(medicamento, "medicamento")
        if contexto:
            st.markdown(f"**Contexto:** {_escapar(contexto)}")
        if condutas:
            st.markdown("**O que fazer**")
            st.markdown(_topicos_com_fonte(condutas))
        if sinais:
            st.markdown("**Sinais de alarme**")
            st.markdown(_topicos_com_fonte(sinais))


def _citacao_literal(trecho: str) -> str:
    """O trecho como citação (``> ``), com a formatação escapada.

    Assim o texto sai igual ao documento, sem negrito, cor ou fórmula
    acidentais.
    """
    escapado = "".join(f"\\{c}" if c in SIMBOLOS_MARKDOWN else c for c in trecho)
    return "\n".join(f"> {linha}" for linha in escapado.splitlines())


def _evidencias_mostradas(evidencias: object) -> list[dict]:
    """As evidências que aparecem na tela: objeto com trecho literal."""
    return [
        evidencia
        for evidencia in (evidencias if isinstance(evidencias, list) else [])
        if isinstance(evidencia, dict) and _texto(evidencia.get("trecho_literal"))
    ]


def exibir_evidencias(evidencias: list[dict]) -> None:
    """Parte "Evidência oficial": um bloco que abre e fecha por evidência."""
    if not evidencias:
        return

    with st.container(border=True):
        st.markdown("#### Evidência oficial")
        for evidencia in evidencias:
            orgao = _texto(evidencia.get("orgao_emissor"))
            categoria = _texto(evidencia.get("categoria"))
            secao = _texto(evidencia.get("secao"))
            titulo = [
                _texto(evidencia.get("evidencia_id")),
                ORGAOS.get(orgao, orgao),
                _texto(evidencia.get("titulo_documento")),
            ]
            with st.expander(_escapar(" · ".join(parte for parte in titulo if parte))):
                st.markdown(_citacao_literal(_texto(evidencia["trecho_literal"])))
                origem = [
                    CATEGORIAS.get(categoria, categoria),
                    f"seção {SECOES.get(secao, secao)}" if secao else "",
                ]
                if any(origem):
                    st.caption(_escapar(" · ".join(p for p in origem if p)))


def exibir_resposta(resposta: dict, payload: dict | None = None) -> None:
    st.divider()
    st.subheader("Resultado")
    classificacao = str(resposta.get("classificacao_risco") or "EVIDENCIA_INSUFICIENTE")
    exibir_selo(classificacao, _texto(resposta.get("resumo_decisao")))

    # Sem evidência, sem recomendação (Seção 5.2, regra 1): mesmo que a resposta
    # traga detalhamento por engano, o painel não o mostra.
    if classificacao != "EVIDENCIA_INSUFICIENTE":
        # Só aparece o item cuja fonte também aparece (Seção 5.1).
        evidencias = _evidencias_mostradas(resposta.get("evidencias_oficiais"))
        fontes = {_texto(e.get("evidencia_id")) for e in evidencias} - {""}
        exibir_vacinas(resposta.get("detalhamento_vacinal"), fontes)
        exibir_clinico(resposta.get("detalhamento_clinico_medicamentoso"), fontes)
        exibir_evidencias(evidencias)

    # Aviso médico junto ao resultado, em todos os selos (governança, seção 3.3).
    # O da API tem prioridade; sem ele, vale o texto oficial. Amarelo porque
    # nenhum selo usa essa cor.
    aviso = _texto(resposta.get("disclaimer_medico")) or DISCLAIMER_PADRAO
    st.warning(_escapar(aviso), icon=":material/medical_information:")

    if resposta.get("modo_demonstracao") and payload is not None:
        with st.expander("Dados que serão enviados aos agentes (modo demonstração)"):
            st.json(payload)
    elif payload is not None and url_api() is not None:
        exibir_feedback(_texto(resposta.get("request_id")))


def exibir_feedback(request_id: str) -> None:
    if not request_id:
        return
    if st.session_state.get("feedback_enviado") == request_id:
        st.success("Obrigado pela avaliação!")
        return
    st.write("Esta resposta foi útil?")
    esquerda, direita = st.columns(2)
    avaliacao = None
    if esquerda.button("Útil", key=f"util_{request_id}"):
        avaliacao = "UTIL"
    if direita.button("Inútil", key=f"inutil_{request_id}"):
        avaliacao = "INUTIL"
    if avaliacao:
        try:
            enviar_feedback(request_id, avaliacao)
        except ErroConsulta as erro:
            st.error(str(erro))
        else:
            st.session_state["feedback_enviado"] = request_id
            st.rerun()


def secao_previsualizacao() -> None:
    """Mostra as respostas de exemplo no painel (só com a variável ligada)."""
    st.divider()
    st.header("Pré-visualização do painel")
    st.warning(
        "**Pré-visualização:** respostas de exemplo com texto fictício, sem "
        "valor clínico. Servem só para ver o visual do painel.",
        icon="⚠️",
    )
    classificacao = st.selectbox(
        "Selo do exemplo",
        options=list(EXEMPLOS),
        format_func=lambda chave: SELOS[chave][0],
        key="previsualizacao_selo",
    )
    exibir_resposta(exemplo(classificacao))


def main() -> None:
    st.set_page_config(page_title="EvidencIA Saúde", page_icon="🩺", layout="wide")
    st.title("EvidencIA Saúde")
    st.write(
        "Tire dúvidas sobre vacinas, sintomas e medicamentos com base em "
        "documentos oficiais da Anvisa e do Ministério da Saúde. "
        "Não é preciso criar conta, e nenhum dado pessoal é armazenado."
    )
    if url_api() is None:
        st.info(
            "Modo demonstração: a API ainda não está conectada. "
            "Defina a variável EVIDENCIA_API_URL para usar a API real.",
            icon="ℹ️",
        )

    # Perfil e vacinas ficam na barra lateral: são preenchidos uma vez e
    # continuam ali enquanto a pessoa faz várias perguntas.
    with st.sidebar:
        perfil = secao_perfil()
        st.divider()
        vacinas = secao_vacinas()

    consulta = secao_consulta()

    if st.button("Consultar", type="primary", use_container_width=True):
        form = FormularioConsulta(**perfil, **consulta, historico_vacinal=vacinas)
        erros = validar(form)
        if erros:
            st.session_state.pop("resultado", None)
            for erro in erros:
                st.error(erro)
        else:
            payload = montar_payload(form)
            with st.spinner("Consultando os agentes de saúde..."):
                try:
                    resposta = consultar(payload)
                except ErroConsulta as exc:
                    st.session_state.pop("resultado", None)
                    st.error(str(exc))
                else:
                    st.session_state["resultado"] = (resposta, payload)

    if "resultado" in st.session_state:
        exibir_resposta(*st.session_state["resultado"])

    if previsualizacao_ativa():
        secao_previsualizacao()

    st.caption(DISCLAIMER_PADRAO)


main()
