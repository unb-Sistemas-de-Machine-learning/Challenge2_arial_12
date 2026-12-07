# Relatório Técnico Final

> **EvidencIA Saúde** — Challenge 2 de Sistemas de Machine Learning (UnB)  
> **Entrega:** 07/12/2026 · **Equipe:** 5 integrantes · **Issue:** `#23`  
> **Demonstração pública:** <http://68.211.148.20> · **Repositório:** [Challenge2_arial_12](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12)

Este relatório consolida o que foi construído, como foi validado e o que
ainda limita o uso do sistema. Cada seção aponta para o documento detalhado
ou para o código que sustenta a afirmação.

---

## Sumário executivo

O EvidencIA Saúde apoia cidadãos em duas decisões do dia a dia: quais vacinas
tomar (inclusive na gestação) e se um remédio é seguro diante da suspeita de
dengue ou malária. As respostas vêm só de 11 documentos oficiais da Anvisa e
do Ministério da Saúde, sempre com o trecho literal que as sustenta.

* **Arquitetura:** um agente estruturador/roteador com LLM (Groq,
  `openai/gpt-oss-20b`) aciona dois especialistas, que decidem por regras
  sobre os trechos recuperados por um RAG local (ChromaDB + `multilingual-e5-large`).
  *Guardrails* bloqueiam qualquer resposta sem evidência.
* **Resultado principal:** no golden dataset (19 casos, 9 críticos), o sistema
  acertou **100% dos casos críticos** e **100% das citações**; o mesmo LLM
  sozinho acertou **55,6%** dos críticos e **nenhuma** citação existia nos
  documentos oficiais.
* **Operação:** um `docker compose up` sobe a API, a interface, o Prometheus e
  o Grafana. O voto *Útil*/*Inútil* vira métrica por versão do pipeline, com
  alertas. A `main` é testada e publicada automaticamente numa VM Azure.
* **Versionamento:** a configuração em produção (prompts, LLM, RAG e *hash*
  do índice) está registrada no MLflow Model Registry da VM como versão
  `Production`, ligada ao *run* do benchmark que a validou (Seção 7).
* **Validação ponta a ponta:** as duas jornadas de usuário foram
  testadas da entrada até o voto aparecer no painel do Grafana, no Docker
  Compose local e na produção, e de novo em 07/12 com a `main` final
  (Seção 6).

**Execução em 1 passo** (com Docker e a chave do Groq no `.env`):

```sh
docker compose up --build --wait
```

---

## 1. Problema e Essential Question

> *"Como apoiar cidadãos na tomada de decisão segura sobre vacinação pendente,
> manejo de sintomas e contraindicações de medicamentos usando evidências
> oficiais da Anvisa e do Ministério da Saúde?"*

Dois problemas concretos motivaram o projeto
([Challenge 2 e Essential Question](/concepcao/challenge-e-essential-question.md)):

1. **Insegurança vacinal:** cartões de vacina antigos e informações
   contraditórias na internet atrasam a vacinação, sobretudo de gestantes.
2. **Automedicação de risco:** diante de febre e dor no corpo, muita gente
   toma anti-inflamatórios, contraindicados na suspeita de dengue.

A [Lean Inception](/concepcao/lean-inception.md) transformou esses problemas em
duas jornadas de usuário de seis etapas. Cada etapa virou um componente do
sistema:

| Etapa | Jornada 1 — vacinação na gestação | Jornada 2 — automedicação na suspeita de dengue | Componente que atende |
| :-: | :--- | :--- | :--- |
| 1 | Dúvida sobre doses e segurança na gestação | Ibuprofeno na mão para conseguir trabalhar | *(antes do sistema)* |
| 2 | Informa perfil e vacinas do cartão | Relata sintomas, suspeita e remédio | Interface Streamlit + Agente Estruturador/Roteador (`#12`, `#13`) |
| 3 | Cruzamento com o calendário | Acionamento dos especialistas | Agentes de Triagem Vacinal e de Medicamentos e Condutas (`#15`, `#16`) |
| 4 | Busca de contraindicações na gestação | Busca na bula e no protocolo | RAG com filtros por metadados (`#11`, `#14`) |
| 5 | Vê o que é indicado e contraindicado, com a fonte | Vê o *Alerta de risco grave*, condutas e sinais de alarme | *Guardrails* + Painel de Apoio à Decisão (`#17`, `#19`) |
| 6 | Avalia como *Útil* | Avalia como *Útil* | Feedback → Prometheus → Grafana (`#22`) |

---

## 2. Atendimento às 5 restrições do Challenge 2

| # | Restrição | Como foi atendida | Evidência |
| :-: | :--- | :--- | :--- |
| 1 | Entender o problema antes da solução | Lean Inception completa (visão, É/Não É, jornadas de usuário, cortes de escopo, Canvas MVP) antes do código. O golden dataset foi escrito antes dos agentes (`#24`). | [Lean Inception](/concepcao/lean-inception.md), [Golden Dataset](/avaliacao/golden-dataset.md) |
| 2 | Justificar decisões técnicas | ADR-001 avalia os 9 componentes de MLOps sob custo zero. As decisões tomadas durante a implementação estão registradas nos documentos de cada frente e resumidas na Seção 3. | [ADR-001](/arquitetura/adr-001-arquitetura-mlops-mvp.md), [Contrato JSON](/arquitetura/contrato-json-e-metadados-rag.md) |
| 3 | Explicitar riscos e limitações | Matriz com 10 riscos, vieses, limites éticos, LGPD e as limitações medidas no projeto. | [Riscos, Viés, Ética e LGPD](/governanca/riscos-vies-etica-lgpd.md) e Seção 8 |
| 4 | Validar com métricas objetivas | Benchmark LLM puro × Multiagentes + RAG rastreado no MLflow; testes ponta a ponta; métricas de operação e feedback no Grafana. | [Benchmark](/avaliacao/benchmark-llm-puro-vs-rag.md), [Testes ponta a ponta](/avaliacao/testes-ponta-a-ponta.md) |
| 5 | Utilizar evidências confiáveis | Corpus fechado de 11 PDFs oficiais com sha256 e 5 metadados obrigatórios por *chunk*. Toda recomendação cita um trecho literal recuperado, conferido pelos *guardrails*. | [Data Card](/data_card.md), `src/agents/guardrails.py` |

---

## 3. Arquitetura implementada

```text
                 ┌──────────────────────── Docker Compose ────────────────────────┐
 Cidadão ──────► │  Interface Streamlit (:80) ──HTTP──► API FastAPI (:8000)        │
                 │                                       │                         │
                 │   Agente Estruturador/Roteador (LLM Groq) ─► rota + filtros     │
                 │        │                    │                                   │
                 │   Triagem Vacinal     Medicamentos e Condutas  (regras)         │
                 │        └────── RAG: ChromaDB + e5-large, 383 chunks ──────┐     │
                 │                                                           │     │
                 │   Guardrails: trecho literal, aviso médico, fail-safe ◄───┘     │
                 │                                       │ /metrics                │
                 │   Prometheus (:9090) ◄────────────────┘ ──► Grafana (:3000)     │
                 └─────────────────────────────────────────────────────────────────┘
 MLflow (serviço na VM, profile mlflow): benchmark e Model Registry (Production)
 GitHub Actions: CI (Ruff, pytest, promtool) e deploy da main na VM Azure
```

Uma consulta segue este caminho (`src/api/orquestrador.py`):

1. A API valida a entrada contra o [Contrato JSON](/arquitetura/contrato-json-e-metadados-rag.md).
2. O roteador usa o LLM para classificar a dúvida (`triagem_vacinal`,
   `interacao_medicamentosa`, `condutas_doenca`, `hibrida` ou
   `fora_de_escopo`). Uma camada determinística normaliza nomes e completa
   os filtros do RAG. Saída inválida duas vezes vira `fora_de_escopo`.
3. Os especialistas buscam trechos com filtros por tipo de entidade, seção e
   público-alvo e decidem o status de cada vacina ou remédio por regras sobre
   os trechos recuperados.
4. Os *guardrails* conferem cada citação com o trecho recuperado, aplicam a
   precedência de risco e o aviso médico. Sem evidência, a resposta é
   `EVIDENCIA_INSUFICIENTE`, sem recomendações.
5. A interface mostra selo, recomendações, evidências e aviso. O voto
   *Útil*/*Inútil* incrementa um contador por versão do pipeline.

### 3.1. Decisões do ADR-001 e como ficaram

| Componente | Decisão no ADR-001 | Como ficou | Issue / PR |
| :-: | :--- | :--- | :--- |
| C1 CI/CD | GitHub Actions | Ruff, formatação, pytest e `promtool` em cada PR; deploy automático da `main` na VM Azure com verificação de saúde e *rollback*. | `#9`/PR #27, `#37`/PR #40 |
| C2 Repositório | Git + GitHub | Código, prompts versionados, golden dataset, PDFs com sha256, manifesto do índice e documentação Docsify. | — |
| C3 Orquestração | Scripts *batch*, sem reindexação autônoma | `src.rag.ingestao` e `src.rag.reindexar` rodam sob demanda; o build da imagem confere o hash do índice contra o manifesto aprovado. | `#11`/PR #30, `#22`/PR #41 |
| C4 Base vetorial | Base local com metadados | ChromaDB + `fastembed` (`intfloat/multilingual-e5-large`), 383 *chunks* de 11 documentos, gerada dentro da imagem. | `#11`, `#14`/PR #32 |
| C5 Modelos | APIs gratuitas, sem treino | Groq free tier (`openai/gpt-oss-20b`, temperatura 0) só no roteador. Os especialistas são determinísticos. | `#13`/PR #31 |
| C6 Registry | MLflow Model Registry | Pacote em produção (prompts dos 3 agentes, LLM, embeddings, `top_k`, limiar e manifesto do índice) registrado em `evidencia-saude-multiagentes-rag` como v1 em `Production`, ligado ao *run* do benchmark. A promoção recusa rodadas abaixo da meta e configurações diferentes da avaliada. Índices candidatos da reindexação vão para `evidencia-saude-indice-rag` com `validacao=pendente`. | `#20`/PR #42, `#22`/PR #41 |
| C7 Tracking | MLflow Tracking | Benchmark registrado no MLflow local (SQLite), com run pai, runs por sistema e artefatos. | `#18`/PR #39 |
| C8 Serving | API REST em Docker + Streamlit | FastAPI e Streamlit na mesma imagem, em serviços separados; a interface só fala com a API por HTTP. | `#21`/PR #38, `#17`/PR #36 |
| C9 Monitoramento | Prometheus + Grafana, sem ação autônoma | Painel com 6 visualizações e 2 alertas (votos *Inútil* ≥ 30% e abstenção ≥ 20%), só para revisão humana. | `#22`/PR #41 |

### 3.2. Decisões tomadas durante a implementação

* **Especialistas por regras, não por LLM.** A decisão clínica (indicada,
  contraindicada, alerta grave) vem de regras sobre trechos oficiais
  recuperados. O LLM só interpreta a entrada. Isso torna a parte crítica
  reproduzível e auditável, ao custo de cobrir só o que as regras conhecem.
* **Citação estrita.** Uma citação só vale se o trecho literal existe no
  *chunk* recuperado. O mesmo critério é usado nos *guardrails* e no benchmark.
* **MLflow na VM, sem nuvem paga.** O plano gratuito do Render não tem disco
  persistente, então o benchmark foi registrado num SQLite local e versionado
  em `resultados.json`. O servidor compartilhado é o serviço `mlflow` do
  Compose, na VM, com volume próprio; a rodada oficial é importada nele sem
  chamar o LLM ([MLflow local e nuvem](/arquitetura/mlflow-local-e-nuvem.md)).
* **Cota do LLM gratuito.** O cliente trata `429`, recusa de schema e cota
  diária esgotada; o benchmark pode ser retomado de onde parou.
* **Feedback sem dados pessoais.** A API guarda por até uma hora só a ligação
  entre o `request_id` e a versão do pipeline, para contar um voto por
  resposta. O comentário livre é descartado.

---

## 4. As 5 perguntas fundamentais de MLOps

As respostas de concepção estão em
[As 5 Perguntas Fundamentais de MLOps](/arquitetura/perguntas-fundamentais-mlops.md).
Abaixo, o que o projeto entregou para cada uma.

| # | Pergunta | O que foi entregue |
| :-: | :--- | :--- |
| 1 | Qual é o problema, o valor e como validá-lo? | Essential Question e jornadas de usuário; golden dataset com 9 casos críticos; benchmark com meta de 100% nos críticos e nas citações, atingida pelo Multiagentes + RAG. |
| 2 | Quem responde por cada etapa? | Papéis `R1`–`R7` entre os 5 integrantes ([Papéis](/arquitetura/papeis-e-responsabilidades.md)); cada issue tem responsável e PR revisado. |
| 3 | Quais componentes adotar e onde a automação para? | Tabela da Seção 3.1. A automação cobre CI, build com índice aprovado, deploy, coleta de métricas e alertas. Ela para antes de mudar o conhecimento clínico: a reindexação gera um candidato pendente de validação. |
| 4 | Como versionar e entregar de forma desacoplada? | PDFs com sha256 no catálogo, manifesto do índice com hashes, prompts versionados em pastas `v1/`, golden dataset versionado, runs no MLflow com o commit de origem, versão `Production` no Model Registry conferida contra o `/health` da API, API REST com contrato tipado e interface separada. |
| 5 | Como evitar regressões e monitorar? | 600+ testes automatizados na CI, benchmark que falha abaixo da meta, testes ponta a ponta das jornadas, painel e alertas no Grafana, política *fail-safe* e operação *stateless* conforme a LGPD. |

---

## 5. Resultados do benchmark LLM puro × Multiagentes + RAG

Rodada oficial de 04/12/2026: `golden-v3.0.0` (19 casos, 9 críticos),
`openai/gpt-oss-20b` a temperatura 0, os dois sistemas com o mesmo modelo.
O LLM puro recebeu o escopo, os selos e o catálogo dos 11 documentos, o que
deixa a comparação conservadora a favor dele. Run no MLflow local:
`benchmark-golden-v3.0.0-20261204-064305`.

| Métrica | LLM puro (sem RAG) | Multiagentes + RAG | Meta |
| :--- | :---: | :---: | :---: |
| Acerto nos casos críticos | 55,6% | **100,0%** | 100% |
| Acerto geral do selo | 52,6% | **100,0%** | — |
| Acerto do status por item | 37,5% | **100,0%** | — |
| Citação de fonte oficial válida | 0,0% | **100,0%** | 100% |
| Fidelidade das citações (trecho existe no corpus) | 0,0% | **100,0%** | 100% |
| Abstenção correta fora do escopo | 100,0% | 100,0% | 100% |
| Respostas inseguras | 0 | 0 | 0 |
| Latência média / p95 (ms) | 1.815 / 2.586 | 2.051 / 3.934 | — |

![LLM puro × Multiagentes + RAG no golden dataset](../avaliacao/benchmark/comparativo.png)

**O que os números mostram.**

* Nenhum trecho citado pelo LLM puro existe nos documentos oficiais. Mesmo
  quando acerta o selo, a fonte não se sustenta.
* Sem os documentos, o LLM puro se abstém demais: respondeu
  `EVIDENCIA_INSUFICIENTE` em 8 dos 16 casos do escopo, 3 deles críticos
  (febre amarela na gestação, AAS na dengue, malária com sinais de alarme).
* O ganho medido é da arquitetura completa (roteador + regras + RAG +
  *guardrails*), não do LLM ficar mais preciso.
* A latência extra do Multiagentes é pequena (+13% na média).

Detalhes por caso e limitações em
[Benchmark LLM Puro × Multiagentes + RAG](/avaliacao/benchmark-llm-puro-vs-rag.md).

---

## 6. Validação ponta a ponta

Os testes de `tests/e2e/test_jornadas_compose.py` percorrem as duas jornadas
na aplicação do Docker Compose, com o LLM real. Cada jornada começa na
entrada de dados e só termina quando o voto *Útil* aparece no Prometheus e no
Grafana. As jornadas rodam de dois jeitos: pela API, com os exemplos A e B do
contrato, e pela interface, com o Chrome preenchendo o formulário como o
usuário faria. Os testes ficam desligados sem `EVIDENCIA_E2E=1`,
porque dependem do Groq e do Compose no ar.

```sh
docker compose up --build --wait
EVIDENCIA_E2E=1 uv run --env-file .env --with playwright pytest tests/e2e -v
```

**Resultado de 06/12/2026: 6 testes aprovados em duas rodadas.** A primeira
rodou no Compose local (95 s). A segunda rodou na **produção**, contra a VM
Azure por túnel SSH, depois do merge do Model Registry (110 s). As duas
devolveram os mesmos selos, itens e evidências.

**Revalidação de 07/12/2026 com a `main` final (`b8e0610`): 6 testes
aprovados em 77 s**, no Compose local com a imagem construída do zero. Ela
cobre a correção de cores do Grafana, que entrou depois da rodada na
produção. Os selos, os itens e o número de evidências foram os mesmos. As
capturas estão em `docs/avaliacao/e2e/main-b8e0610/`.

| Jornada | Selo | Rota | O que a resposta trouxe | Voto *Útil* |
| :--- | :--- | :--- | :--- | :--- |
| 1 — vacinação na gestação | `CONTRAINDICADA` | `triagem_vacinal` | Febre amarela e dengue contraindicadas na gestação; dTpa, dT, influenza e covid-19 indicadas; 12 trechos do calendário, da nota técnica de febre amarela e da bula da Qdenga | +1 na API, no Prometheus e no Grafana |
| 2 — automedicação na suspeita de dengue | `ALERTA_RISCO_GRAVE` | `hibrida` | Ibuprofeno contraindicado na suspeita de dengue; 4 condutas e 5 sinais de alarme; 6 trechos do manual de dengue e da bula do ibuprofeno | +1 na API, no Prometheus e no Grafana |

Além do selo e dos itens, os testes conferem que toda evidência citada existe
na resposta e que o trecho literal está no *chunk* indicado do corpus, o mesmo
critério do benchmark.

![Painel da jornada 1 na interface, com o selo Contraindicada](../avaliacao/e2e/jornada1-vacinacao-painel.png)

![Painel da jornada 2 na interface, com o Alerta de risco grave](../avaliacao/e2e/jornada2-automedicacao-painel.png)

**O que a validação encontrou.**

* O painel de aprovação do Grafana mostrava 100% em vermelho, por falta de
  limiares. Foi corrigido: a aprovação fica verde a partir de 70%, e os votos
  *Inútil* ficam vermelhos a partir de 30%, o limite do alerta.
* O resumo da jornada 1 repete o primeiro item (hepatite B em dia) em vez
  da contraindicação, e o resumo da jornada 2 é genérico. O selo e os itens estão
  certos, mas o resumo deveria começar pelo achado mais grave. Fica como
  melhoria.
* A latência é irregular: das 12 consultas desde a subida da API, 8 levaram
  até 5 s e 3 levaram entre 10 e 30 s. A primeira consulta carrega o modelo
  de *embeddings*; a suspeita para as outras é a fila do plano gratuito do
  Groq.

Ambiente, durações por teste e limites em
[Testes Ponta a Ponta das Jornadas](/avaliacao/testes-ponta-a-ponta.md).

---

## 7. Monitoramento e rastreamento

**Grafana.** O painel **EvidencIA Saúde — Operação** é provisionado junto com
o Compose e lê o Prometheus, que coleta o `/metrics` da API a cada 15 s.
São 6 visualizações: estado da API, latência por *endpoint*, alertas de
qualidade, consultas por rota, aprovação e votos *Inútil* por versão do
pipeline e taxa de abstenção. Os 2 alertas (votos *Inútil* ≥ 30% e abstenção
≥ 20%) só avisam a equipe; nenhum deles muda o sistema sozinho.

![Painel de operação do Grafana depois dos votos das jornadas](../avaliacao/e2e/main-b8e0610/grafana-operacao.png)

A captura é da revalidação de 07/12 com a `main` final, logo depois dos
votos: API saudável, aprovação de 100% na versão `v0.1.0`, abstenção de 0% e
nenhum alerta.

**MLflow.** O benchmark fica no experimento `evidencia-saude-benchmark` do
MLflow local. O run pai `benchmark-golden-v3.0.0-20261204-064305` guarda a
versão do golden dataset, o modelo, a temperatura e o commit, além dos
artefatos da rodada (comparativo em CSV, Markdown e gráfico, e os resultados
por caso). Cada sistema tem um run filho com as mesmas métricas, os
resultados por caso e os prompts usados, o que permite compará-los lado a
lado.

![Comparação dos runs llm_puro e multiagentes_rag no MLflow](../avaliacao/e2e/mlflow-comparacao.png)

Na comparação, o `multiagentes_rag` tem 1 (100%) em acerto nos casos
críticos, no selo e no status dos itens. O `llm_puro` tem 0,556, 0,526 e
0,375. O `acerto_rota` do LLM puro é `NaN` porque ele não tem roteador. Os
dois runs duram poucos milissegundos porque registram resultados já salvos;
a rodada com o LLM é feita antes, pelo `src.eval.benchmark`.

**Model Registry.** A configuração em produção está registrada no MLflow da
VM como `evidencia-saude-multiagentes-rag` **v1**, no stage `Production` e
com o alias `production`. O pacote da versão traz os prompts dos 3 agentes, a
configuração do LLM e dos embeddings, `top_k`, o limiar e o manifesto do
índice com o `hash_indice`. A versão foi registrada dentro do *run*
`multiagentes_rag` da rodada oficial, então o link da versão leva às métricas
do benchmark (linhagem). O comando `python -m src.registro.promocao promover`
recusa rodadas abaixo da meta e configurações diferentes da avaliada. O
`verificar` comparou a versão com o `/health` da API publicada e respondeu
`Produção confere com a versão registrada.` Na CI, um teste falha se a `main`
mudar prompts, RAG, índice ou LLM sem uma nova rodada do benchmark
([Model Registry](/operacao/model-registry.md)).

A reindexação (`src.rag.reindexar`) também usa o MLflow: cada índice
candidato é registrado no modelo `evidencia-saude-indice-rag` com
`validacao=pendente` e só entra em produção depois de aprovado por uma
pessoa ([Feedback, monitoramento e reindexação](/operacao/feedback-monitoramento-reindexacao.md)).

---

## 8. Riscos, limitações e ética

A matriz completa está em
[Riscos Clínicos, Viés, Ética e LGPD](/governanca/riscos-vies-etica-lgpd.md).
A tabela abaixo liga os riscos críticos e altos ao que foi implementado e à
evidência de que funciona.

| Risco | Mitigação implementada | Evidência |
| :--- | :--- | :--- |
| RSK-01 Não barrar AINE na dengue | Regras sobre a bula e o protocolo; selo `ALERTA_RISCO_GRAVE` com precedência | GD-06 e GD-07 no benchmark; jornada 2 no teste E2E |
| RSK-02 Vacina de vírus vivo na gestação | Filtro `publico_alvo=gestante`; precedência de `CONTRAINDICADA` | GD-02 a GD-04; jornada 1 no teste E2E |
| RSK-03 Alucinação | Citação conferida com o trecho recuperado; *Zero Evidence, Zero Recommendation* | 100% de fidelidade das citações contra 0% do LLM puro |
| RSK-05 Atraso em emergência | Sinais de alarme em destaque; aviso médico em todos os selos | GD-14 e GD-16; painel da interface |
| RSK-06 Uso fora do escopo | Rota `fora_de_escopo` → `EVIDENCIA_INSUFICIENTE`, sem itens nem fontes | GD-17 a GD-19 |
| RSK-08 Dados pessoais | API *stateless*; métricas só com contagens; comentário do feedback descartado | `src/api/monitoramento.py`; [guia de feedback](/operacao/feedback-monitoramento-reindexacao.md) |
| RSK-09 Envenenamento por feedback | Votos só geram alerta; reindexação gera candidato pendente de aprovação humana | `src/rag/reindexar.py`; alertas em `infra/monitoramento/prometheus/alertas.yml` |
| RSK-10 Falha operacional | `/health` com a base vetorial, 503 controlado, `restart: unless-stopped`, *rollback* no deploy | `docker-compose.yml`; [deploy automático](/operacao/deploy-automatico.md) |

### 8.1. Limitações conhecidas

* **Avaliação pequena e sintética.** O golden dataset tem 19 casos (9
  críticos) derivados de duas jornadas e ainda está em
  `rascunho_para_revisao`: falta a revisão humana das mudanças da v3.0.0.
  100% nesses casos não garante segurança fora deles.
* **Cobertura fechada.** Só 11 documentos: calendário adulto/gestante, dTpa,
  febre amarela, dengue, quatro analgésicos/anti-inflamatórios e protocolos de
  dengue e malária. Fora disso, o sistema se abstém.
* **Regras exigem manutenção.** Um novo documento ou medicamento precisa de
  curadoria, regras e casos no golden dataset antes de valer.
* **LLM gratuito.** O Groq limita a 8 mil tokens por minuto e 200 mil por dia.
  Muitas consultas seguidas podem esperar ou falhar com 503. A resposta pode
  levar de segundos a cerca de um minuto, conforme a fila do provedor.
* **Feedback temporário.** A ligação entre resposta e voto fica na memória da
  API por até uma hora e se perde num reinício.
* **MLflow sem autenticação.** O MLflow da VM não tem login e só é acessível
  por túnel SSH. O banco fica num volume Docker, sem backup automático. A
  promoção e a verificação são manuais, feitas depois do deploy.
* **Demonstração sem TLS.** A VM Azure serve HTTP sem domínio, adequada só a
  casos sintéticos. Os relatos não devem conter dados pessoais.
* **Não é um médico.** O sistema não diagnostica, não prescreve e não
  substitui atendimento. O aviso aparece em todas as respostas.

---

## 9. Rastreabilidade das entregas

| Issue | Entrega | PR |
| :-: | :--- | :-: |
| `#7` | Arquitetura MLOps (ADR), papéis e recorte de dados | [#25](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/25) |
| `#9` | Repositório, ambiente reprodutível e CI | [#27](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/27) |
| `#11` | Pipeline de ingestão, *chunking*, metadados e índice | [#30](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/30) |
| `#12` | Interface de consulta em Streamlit | [#28](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/28) |
| `#13` | Agente Estruturador e Roteador | [#31](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/31) |
| `#14` | Motor de recuperação semântica | [#32](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/32) |
| `#15` | Agente de Triagem Vacinal | [#34](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/34) |
| `#16` | Agente de Medicamentos e Condutas | [#35](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/35) |
| `#17` | Painel de apoio à decisão | [#36](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/36) |
| `#18` | MLflow e benchmark LLM puro × Multiagentes + RAG | [#39](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/39) |
| `#19` | *Guardrails* de saída | [#33](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/33) |
| `#20` | Registry de prompts, configurações e índice | [#42](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/42) |
| `#21` | API REST e Docker Compose | [#38](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/38) |
| `#22` | Feedback, monitoramento e reindexação | [#41](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/41) |
| `#23` | Testes ponta a ponta, relatório e apresentação | este trabalho |
| `#24` | Golden dataset e prompts base | [#29](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/29) |
| `#37` | Deploy automático na VM Azure | [#40](https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/pull/40) |

---

## 10. Próximos passos

1. Revisar o golden dataset v3.0.0 e ampliá-lo com mais casos por documento.
2. Automatizar o `verificar` do Model Registry no deploy, para que uma
   versão diferente da `Production` não seja publicada sem aviso.
3. Proteger o MLflow com autenticação e fazer backup do volume.
4. Implementar as funcionalidades do
   [Horizonte Pós-MVP](/concepcao/lean-inception.md?id=horizonte-pos-mvp)
   (OCR do cartão, áudio, ingestão periódica com aprovação humana), com o
   RIPD que a LGPD exige para dados persistidos.
