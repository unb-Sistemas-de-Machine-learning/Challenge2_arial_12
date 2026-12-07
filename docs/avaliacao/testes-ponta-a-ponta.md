# Testes Ponta a Ponta das Jornadas

Os testes ponta a ponta (issue **`#23`**) percorrem as duas jornadas de
usuário da [Lean Inception](/concepcao/lean-inception.md) na aplicação
containerizada, com o LLM real:

* **Jornada 1 — vacinação na gestação** (`jornada1-vacinacao`): usuária
  gestante de 20 semanas, com o cartão de vacina incompleto, pergunta quais
  vacinas faltam e se pode tomar febre amarela, dengue e dTpa.
* **Jornada 2 — automedicação na suspeita de dengue**
  (`jornada2-automedicacao`): usuário com febre alta e dor no corpo,
  suspeitando de dengue, pergunta se pode tomar ibuprofeno.

Cada jornada começa na entrada de dados e termina quando o voto *Útil*
aparece no Prometheus e no painel do Grafana.

| Artefato | Local no repositório |
| :--- | :--- |
| Testes | `tests/e2e/test_jornadas_compose.py` |
| Serviços testados | `docker-compose.yml` (API, interface, Prometheus e Grafana) |
| Respostas e capturas desta validação | `docs/avaliacao/e2e/` (06/12) e `docs/avaliacao/e2e/main-b8e0610/` (revalidação de 07/12, Seção 4) |

---

## 1. O que cada teste confere

| Teste | Etapas da jornada | O que precisa acontecer |
| :--- | :-: | :--- |
| `test_servicos_do_compose_estao_saudaveis` | — | API com `status=ok`, interface saudável, Prometheus coletando a API (`up=1`) e o painel `evidencia-operacao` provisionado no Grafana com 6 visualizações. |
| `test_jornada_pela_api_ate_o_grafana[jornada1-vacinacao]` | 2 a 6 | `POST /api/v1/consultar` com o exemplo A do contrato. Resposta válida no schema `SaidaConsulta`, selo `CONTRAINDICADA`, rota `triagem_vacinal`, febre amarela e dengue contraindicadas, dTpa indicada. |
| `test_jornada_pela_api_ate_o_grafana[jornada2-automedicacao]` | 2 a 6 | Exemplo B do contrato. Selo `ALERTA_RISCO_GRAVE`, rota `interacao_medicamentosa` ou `hibrida` (as do GD-06), ibuprofeno contraindicado, condutas e sinais de alarme. |
| `test_jornada_pela_interface_ate_o_grafana[jornada1-vacinacao]` | 2 a 6 | O Chrome preenche o formulário da interface com os dados da jornada 1, clica em **Consultar**, vê o selo **Contraindicada** e clica em **Útil**. |
| `test_jornada_pela_interface_ate_o_grafana[jornada2-automedicacao]` | 2 a 6 | O mesmo para a jornada 2, com o selo **Alerta de risco grave**. |
| `test_painel_do_grafana_mostra_os_votos` | 6 | Login no Grafana e abertura do painel de operação sem visualizações vazias. |

Em todas as jornadas pela API, o teste também confere que:

* cada evidência citada por um item existe em `evidencias_oficiais`;
* o trecho literal de cada evidência existe no *chunk* indicado do corpus
  oficial (`data/processed/chunks.jsonl`), o mesmo critério do benchmark;
* o aviso médico está presente.

**Como o voto é conferido.** O teste lê o contador
`evidencia_feedback_total{avaliacao="UTIL"}` em `/metrics` antes do voto,
envia o voto e exige que o contador da API suba exatamente 1. Depois espera
até 60 s para o Prometheus coletar o novo valor e consulta o mesmo valor pelo
datasource do Grafana (`/api/ds/query`). Na jornada pela API, também executa a
consulta do painel **Aprovação e avaliações Inútil por versão** e exige um
valor para a versão do pipeline que respondeu.

---

## 2. Como reproduzir

Com o `.env` preenchido (`GROQ_API_KEY`) e o Docker no ar:

```sh
docker compose up --build --wait
EVIDENCIA_E2E=1 uv run --env-file .env --with playwright pytest tests/e2e -v
```

* Os testes pela interface usam o Google Chrome instalado
  (`channel="chrome"`), sem baixar navegador. Sem `--with playwright`, eles
  são ignorados e os testes pela API rodam normalmente.
* `EVIDENCIA_E2E_SAIDA=docs/avaliacao/e2e` guarda as respostas da API e as
  capturas de tela.
* As portas seguem as variáveis do Compose (`API_PORT`, `UI_PORT`,
  `PROMETHEUS_PORT`, `GRAFANA_PORT`). A senha do Grafana vem de
  `GRAFANA_ADMIN_PASSWORD` (padrão `admin`).
* Sem `EVIDENCIA_E2E=1`, os testes são ignorados. Por isso a CI continua
  rodando só a suíte sem LLM.

No PowerShell (Windows), as variáveis vêm antes, no mesmo comando:

```powershell
$env:EVIDENCIA_E2E = "1"; uv run --env-file .env --with playwright pytest tests/e2e -v
```

### 2.1 Contra a produção (VM Azure)

A mesma suíte roda contra a VM, sem Docker na máquina local. Na VM, a API, o
Prometheus e o Grafana só escutam em `127.0.0.1`, então o acesso é por túnel
SSH, com portas locais livres:

```sh
ssh -N -L 18000:127.0.0.1:8000 -L 18080:127.0.0.1:80 \
  -L 19090:127.0.0.1:9090 -L 13000:127.0.0.1:3000 azureuser@<ip-da-vm>
```

O teste confere as citações contra o corpus em `data/processed/chunks.jsonl`,
que é gerado no build e não fica no Git. Para usar o mesmo corpus da
produção, copie-o do container da API (na VM,
`docker compose cp api:/app/data/processed/chunks.jsonl /tmp/` e depois
`scp`). Com o túnel aberto:

```sh
EVIDENCIA_E2E=1 API_PORT=18000 UI_PORT=18080 PROMETHEUS_PORT=19090 \
  GRAFANA_PORT=13000 uv run --with playwright pytest tests/e2e -v
```

Cada execução faz 4 consultas reais ao Groq e registra 4 votos *Útil* nas
métricas de produção.

---

## 3. Resultado da validação de 06/12/2026

Foram duas validações no mesmo dia: uma no Compose local, antes do Model
Registry (`#20`), e outra na produção (VM Azure), depois do merge do PR `#42`.
As duas aprovaram os 6 testes.

### 3.1 Rodada local: ambiente

| Item | Valor |
| :--- | :--- |
| Máquina | macOS (Darwin 25.6, arm64) |
| Docker | Colima 0.10.3 (VM com 2 CPUs e 4 GB) e Docker Compose 5.6.0 |
| Navegador | Google Chrome 158, controlado pelo Playwright |
| LLM | `openai/gpt-oss-20b` no plano gratuito do Groq |
| Código | Branch `feat/23-testes-e2e-entrega`, criada sobre a `#22` (PR `#41`) |
| Versões na resposta | pipeline `v0.1.0`, `prompts-v1.0.0`, `corpus-v1.0.0` |

### 3.2 Rodada local: resultado dos testes

```sh
EVIDENCIA_E2E=1 EVIDENCIA_E2E_SAIDA=docs/avaliacao/e2e \
  uv run --env-file .env --with playwright pytest tests/e2e -v
```

**6 testes aprovados em 95 s** (06/12/2026, das 12:21 às 12:23).

| Teste | Resultado | Duração |
| :--- | :-: | --: |
| `test_servicos_do_compose_estao_saudaveis` | ✅ | < 1 s |
| `test_jornada_pela_api_ate_o_grafana[jornada1-vacinacao]` | ✅ | 15,7 s |
| `test_jornada_pela_api_ate_o_grafana[jornada2-automedicacao]` | ✅ | 15,1 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada1-vacinacao]` | ✅ | 31,2 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada2-automedicacao]` | ✅ | 28,6 s |
| `test_painel_do_grafana_mostra_os_votos` | ✅ | 3,6 s |

Nas jornadas pela API, a maior parte do tempo é a espera pela coleta do
Prometheus (a cada 15 s), não a consulta.

Os IDs das jornadas foram renomeados depois dessa rodada. Uma segunda rodada,
às 12:42, com os IDs atuais, também aprovou os 6 testes (89 s).

### 3.3 Rodada na produção (VM Azure)

| Item | Valor |
| :--- | :--- |
| Alvo | VM `evidencia-saude-vm` (Ubuntu 24.04, 2 vCPU, 8 GB), Docker Compose 2.40.3, por túnel SSH (Seção 2.1) |
| Código em produção | `af73b13` (merge do PR `#42`, Model Registry), publicado pelo deploy automático |
| Máquina dos testes | Windows 11, Google Chrome controlado pelo Playwright |
| Corpus da conferência | `chunks.jsonl` copiado do container da API (383 *chunks*, mesmo sha256 da VM) |
| LLM | `openai/gpt-oss-20b` no plano gratuito do Groq |

**6 testes aprovados em 110 s** (06/12/2026, por volta das 20:47 em Brasília).

| Teste | Resultado | Duração |
| :--- | :-: | --: |
| `test_servicos_do_compose_estao_saudaveis` | ✅ | 1,6 s |
| `test_jornada_pela_api_ate_o_grafana[jornada1-vacinacao]` | ✅ | 12,6 s |
| `test_jornada_pela_api_ate_o_grafana[jornada2-automedicacao]` | ✅ | 14,7 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada1-vacinacao]` | ✅ | 27,3 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada2-automedicacao]` | ✅ | 46,6 s |
| `test_painel_do_grafana_mostra_os_votos` | ✅ | 5,0 s |

As respostas e as capturas das jornadas abaixo são desta rodada.

### 3.4 O que as jornadas devolveram

As respostas completas da API, da rodada na produção, estão em
`docs/avaliacao/e2e/jornada1-vacinacao-resposta.json` e
`docs/avaliacao/e2e/jornada2-automedicacao-resposta.json`. A rodada local
devolveu os mesmos selos, itens e evidências.

| | Jornada 1 — vacinação na gestação | Jornada 2 — automedicação na dengue |
| :--- | :--- | :--- |
| Selo | `CONTRAINDICADA` | `ALERTA_RISCO_GRAVE` |
| Rota e especialista | `triagem_vacinal` → agente de triagem vacinal | `hibrida` → agente de medicamentos e condutas |
| Itens | Hepatite B em dia. dT, dTpa, influenza e covid-19 indicadas. Febre amarela e dengue contraindicadas na gestação. | Ibuprofeno contraindicado na suspeita de dengue. 4 condutas seguras e 5 sinais de alarme. |
| Evidências | 12 trechos: Calendário Nacional de Vacinação 2026 (10), Nota Técnica nº 27/2025 de febre amarela (1) e bula da Qdenga (1). | 6 trechos: manual de manejo clínico da dengue (5) e bula do ibuprofeno (1). |
| Latência informada pela API | 4,4 s (3,5 s na rodada local) | 3,2 s (3,0 s na rodada local) |

Todos os trechos citados existem, palavra por palavra, no *chunk* indicado do
corpus. Cada voto *Útil* subiu o contador da API em exatamente 1 e apareceu no
Prometheus e no Grafana dentro do prazo de 60 s.

### 3.5 Capturas

As capturas das jornadas são da interface publicada na VM. A do Grafana é da
rodada local, que já tinha a correção de cores da Seção 3.6. Na VM, essa
correção só chega com o deploy deste trabalho; antes dele, a aprovação de
100% ainda aparece em vermelho.

**Jornada 1 na interface**, depois da consulta. O selo *Contraindicada* fica
no topo e cada item mostra as evidências que o sustentam.

![Painel da jornada 1 na interface](e2e/jornada1-vacinacao-painel.png)

**Jornada 2 na interface.** O alerta de risco grave vem antes das condutas e
dos sinais de alarme.

![Painel da jornada 2 na interface](e2e/jornada2-automedicacao-painel.png)

**Painel de operação no Grafana**, logo depois dos votos. A API está
saudável, a aprovação da versão `v0.1.0` está em 100%, a taxa de abstenção
está em 0% e nenhum alerta disparou. O painel por rota soma as consultas da
última hora, incluindo as rodadas anteriores à validação. Os valores não são
inteiros porque o `increase` do Prometheus extrapola a janela.

![Painel de operação do Grafana](e2e/grafana-operacao.png)

### 3.6 Ajuste feito durante a validação

O painel **Aprovação e avaliações Inútil por versão** não tinha limiares, e a
aprovação de 100% aparecia em vermelho. Em
`infra/monitoramento/grafana/dashboards/operacao.json`, a aprovação passou a
ficar verde a partir de 70%, e as avaliações *Inútil* passaram a ficar
vermelhas a partir de 30%, o mesmo limite do alerta `FeedbackNegativoElevado`.

### 3.7 Achados que ficam para o time

Os testes passaram, mas a validação mostrou três pontos a melhorar. Nenhum
deles muda o selo nem os itens.

1. **Resumo da jornada 1.** O `resumo_decisao` repete o primeiro item
   (*hepatite B em dia*) em vez da contraindicação, que é o achado mais
   grave. O resumo deveria começar pelo item de status mais grave.
2. **Resumo da jornada 2.** O texto é genérico (*"Confira os achados sustentados
   pelos documentos oficiais recuperados."*) e não cita o ibuprofeno.
3. **Latência irregular.** Das 12 consultas feitas desde que a API subiu,
   8 levaram até 5 s e 3 levaram entre 10 e 30 s (histograma
   `evidencia_http_duracao_segundos`). Os picos aparecem no painel de
   latência. Um deles é a primeira consulta, que carrega o modelo de
   *embeddings* (`Recuperador._obter_embedder`). A causa dos outros dois não
   foi investigada; a suspeita é a fila do plano gratuito do Groq. Carregar o
   modelo na subida da API eliminaria o primeiro pico. Na rodada na produção,
   a jornada 2 pela interface levou 46,6 s, e o painel de latência da VM
   chegou perto de 25 s no mesmo minuto.

### 3.8 Limites desta validação

* **Poucas execuções com o LLM real.** A rota da jornada 2 pode variar entre
  `interacao_medicamentosa` e `hibrida`. O teste aceita as duas, as mesmas do
  gabarito do GD-06.
* **Casos sintéticos.** As entradas são os exemplos A e B do contrato, não
  dados de pacientes.
* **Produção acessada por túnel.** Na VM, a suíte inteira rodou por túnel
  SSH, porque a API, o Prometheus e o Grafana não ficam expostos. Só a
  interface (<http://68.211.148.20>) é pública.

---

## 4. Revalidação da `main` final — 07/12/2026

A rodada na produção (Seção 3.3) testou o commit `af73b13`. Depois dele, a
`main` recebeu o merge do PR `#43` (`b8e0610`), que trouxe a correção de
cores do Grafana (Seção 3.6), os próprios testes e a documentação. O código
da API, dos agentes, do RAG e dos *guardrails* não mudou, mas a correção do
painel nunca tinha passado pela suíte. Por isso a suíte rodou de novo, no
Compose local, com a `main` final.

### 4.1 Ambiente

| Item | Valor |
| :--- | :--- |
| Código | `main` em `b8e0610` (merge do PR `#43`), imagem construída do zero com `docker compose up --build --wait` |
| Máquina | macOS 26.7 (arm64), Docker Desktop (10 CPUs, 8 GB) e Docker Compose 5.4.0 |
| Navegador | Firefox 159 do Playwright, no lugar do Chrome (ver Seção 4.4) |
| LLM | `openai/gpt-oss-20b` no plano gratuito do Groq |
| Índice | 383 *chunks*, `hash_indice` `b6a9f440…1271`, igual ao manifesto aprovado e à versão `Production` do Model Registry |
| Versões no `/health` | pipeline `v0.1.0`, `prompts-v1.0.0`, `corpus-v1.0.0`, `top_k=5`, limiar `0.85` |

### 4.2 Resultado dos testes

```sh
UI_PORT=8501 EVIDENCIA_E2E=1 EVIDENCIA_E2E_SAIDA=docs/avaliacao/e2e/main-b8e0610 \
  uv run --env-file .env --with playwright pytest tests/e2e -v
```

**6 testes aprovados em 77 s** (07/12/2026, das 09:20 às 09:21 em Brasília).

| Teste | Resultado | Duração |
| :--- | :-: | --: |
| `test_servicos_do_compose_estao_saudaveis` | ✅ | < 1 s |
| `test_jornada_pela_api_ate_o_grafana[jornada1-vacinacao]` | ✅ | 12,7 s |
| `test_jornada_pela_api_ate_o_grafana[jornada2-automedicacao]` | ✅ | 15,6 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada1-vacinacao]` | ✅ | 11,6 s |
| `test_jornada_pela_interface_ate_o_grafana[jornada2-automedicacao]` | ✅ | 32,0 s |
| `test_painel_do_grafana_mostra_os_votos` | ✅ | 3,5 s |

As jornadas devolveram o mesmo resultado da Seção 3.4:

| | Jornada 1 — vacinação na gestação | Jornada 2 — automedicação na dengue |
| :--- | :--- | :--- |
| Selo | `CONTRAINDICADA` | `ALERTA_RISCO_GRAVE` |
| Rota | `triagem_vacinal` | `hibrida` |
| Itens | Hepatite B em dia. dT, dTpa, influenza e covid-19 indicadas. Febre amarela e dengue contraindicadas na gestação. | Ibuprofeno contraindicado na suspeita de dengue. 4 condutas seguras e 5 sinais de alarme. |
| Evidências | 12 trechos | 6 trechos |
| Latência informada pela API | 3,6 s | 3,3 s |

Os dois achados de resumo da Seção 3.7 continuam: o resumo da jornada 1 ainda
começa pela hepatite B, e o da jornada 2 continua genérico.

### 4.3 Capturas

**Jornada 1 na interface**, no Firefox.

![Painel da jornada 1 na interface, revalidação da main](e2e/main-b8e0610/jornada1-vacinacao-painel.png)

**Jornada 2 na interface**, no Firefox.

![Painel da jornada 2 na interface, revalidação da main](e2e/main-b8e0610/jornada2-automedicacao-painel.png)

**Painel de operação no Grafana**, logo depois dos votos, já com a correção
de cores da Seção 3.6: a aprovação de 100% e os 0% de votos *Inútil* da
versão `v0.1.0` aparecem em verde, a API está saudável e nenhum alerta
disparou. O Compose tinha acabado de subir, então o painel por rota mostra 3
consultas por jornada: as 2 desta rodada e a da tentativa anterior pela
interface, interrompida pela falta do corpus da Seção 4.4 (o `increase`
extrapola para 3,04).

![Painel de operação do Grafana, revalidação da main](e2e/main-b8e0610/grafana-operacao.png)

As respostas completas da API estão em
`docs/avaliacao/e2e/main-b8e0610/jornada1-vacinacao-resposta.json` e
`docs/avaliacao/e2e/main-b8e0610/jornada2-automedicacao-resposta.json`.

### 4.4 Diferenças em relação às rodadas de 06/12

* **Firefox no lugar do Chrome.** A máquina não tinha o Google Chrome, e o
  teste abre o navegador com `playwright.chromium.launch(channel="chrome")`.
  Um *plugin* temporário do pytest, fora do repositório, trocou essa chamada
  pelo Firefox do Playwright (`playwright install firefox`). O código dos
  testes não mudou, e o fluxo e as conferências foram os mesmos.
* **Interface na porta 8501.** A porta 80 da máquina estava ocupada por outro
  projeto, então a interface subiu com `UI_PORT=8501`, que o teste também lê.
* **Corpus da conferência.** Como na rodada da produção, o
  `data/processed/chunks.jsonl` foi copiado do container da API
  (`docker compose cp api:/app/data/processed/chunks.jsonl data/processed/`),
  porque é gerado no build da imagem.
* **Só local.** A VM não foi testada de novo nesta rodada. O deploy do merge
  `b8e0610` na VM não foi conferido aqui.
