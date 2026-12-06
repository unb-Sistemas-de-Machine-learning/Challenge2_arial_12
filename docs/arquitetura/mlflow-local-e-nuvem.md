# MLflow: Registro Local da #18 e Passagem para a Nuvem

Esta página diz onde estão os registros do benchmark da issue **`#18`** no MLflow e como levá-los a outro servidor. O Model Registry da `#20` está em [MLflow Model Registry: Versão em Produção](/operacao/model-registry.md). Ela serve às issues que dependem desses registros: **`#20`** (Model Registry), **`#21`** (Docker Compose) e **`#37`** (deploy público).

> **Resumo:** a `#18` registra **apenas no MLflow local**, num SQLite na máquina de quem roda o benchmark. Não há servidor MLflow compartilhado nem na nuvem. A rodada oficial completa está versionada no Git em `docs/avaliacao/benchmark/resultados.json`, e qualquer pessoa da equipe a registra em outro MLflow com um comando, sem chamar o LLM.

---

## 1. Decisão: a #18 usa só o MLflow local

O [ADR-001](/arquitetura/adr-001-arquitetura-mlops-mvp.md) (Seção 3.3) adota o MLflow *self-hosted*, com *backend* SQLite e artefatos locais. A `#18` segue essa decisão: o benchmark grava no SQLite `mlruns/mlflow.db`, com os artefatos em `mlruns/artifacts/`. A pasta `mlruns/` está no `.gitignore`, então esses registros existem só na máquina onde o benchmark rodou.

| O que | Onde fica | Está no Git? |
| :--- | :--- | :---: |
| *Runs*, parâmetros e métricas | `mlruns/mlflow.db` | Não |
| Artefatos dos *runs* (tabela, gráfico, respostas, prompts) | `mlruns/artifacts/` | Não |
| Rodada oficial completa: parâmetros, métricas e resposta de cada caso | `docs/avaliacao/benchmark/resultados.json` | **Sim** |
| Tabela, gráfico e tabela por caso | `docs/avaliacao/benchmark/` | **Sim** |
| Manifesto do índice vetorial avaliado (com `hash_indice`) | `data/manifests/corpus-v1.0.0.json` | **Sim** |

A `#18` entrega o código, a rodada oficial e os resultados versionados. Ficam fora dela:

* o MLflow no Docker Compose (`#21`);
* o Model Registry (`#20`);
* a publicação numa URL pública (`#37`).

---

## 2. Perguntas e respostas

### 2.1. Onde está o servidor do MLflow?

Não há servidor MLflow rodando o tempo todo. Os registros da `#18` estão no SQLite `mlruns/mlflow.db` da máquina que rodou o benchmark. Para abrir a interface em `http://localhost:5000`:

```sh
uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db
```

O servidor compartilhado previsto na arquitetura é o container do MLflow no `docker-compose.yml` da `#21`. Até ele existir, cada pessoa que precisar dos registros sobe um MLflow e registra a rodada nele (Seção 3).

### 2.2. Com que nome os *runs* da #18 foram registrados?

Experimento: **`evidencia-saude-benchmark`**. Cada rodada tem um *run* pai e um *run* filho por sistema.

| *Run* | ID no MLflow local | O que é |
| :--- | :--- | :--- |
| **`benchmark-golden-v3.0.0-20261204-064305`** (pai) | `fddf1374f82441988e12536d518a9c19` | **Rodada oficial** (04/12/2026, 03:43 em Brasília; o nome usa o horário UTC) |
| ↳ `multiagentes_rag` | `40541c845c2140d2ad1654ba5a5bcf71` | Sistema Multiagentes + RAG |
| ↳ `llm_puro` | `fe70f2c3edfb47aa8f1eaded9f850c70` | Baseline LLM puro |
| `benchmark-golden-v3.0.0-20261204-005029` (pai e 2 filhos) | `00eaf2415c584ef69bbec390a4832587` | Sessão interrompida pela cota diária do Groq, marcada com `execucao=interrompida_cota_diaria`. **Não usar.** |

Os IDs mudam quando a rodada é registrada em outro servidor. Já o nome do *run* pai e o horário em `gerado_em` (`2026-12-04T06:43:05Z`) continuam os mesmos e identificam a rodada em qualquer servidor.

**Configuração avaliada** (parâmetros do *run* `multiagentes_rag`). São os valores que a `#20` vai versionar:

| Parâmetro | Valor |
| :--- | :--- |
| `versao_prompt` | `prompts-v1.0.0` |
| `versao_pipeline` | `v0.1.0` |
| `modelo_llm` / `temperatura` | `openai/gpt-oss-20b` / `0` |
| `top_k` / `limiar_similaridade` | `5` / `0.85` |
| `modelo_embedding` | `intfloat/multilingual-e5-large` |
| `versao_indice_rag` | `corpus-v1.0.0` |
| `hash_indice` | `b6a9f440ca14b1ac7a0eed88c1cc74a6f9a31fb614e5df476eb3bf3991af1271` |
| `versao_dataset` | `golden-v3.0.0` |

**Métricas obtidas** (as "notas" da `#18`):

| Métrica no MLflow | Multiagentes + RAG | LLM puro |
| :--- | :---: | :---: |
| `acerto_casos_criticos` | 1,0 | 0,556 |
| `citacao_fonte_valida` | 1,0 | 0,0 |
| `fidelidade_citacoes` | 1,0 | 0,0 |
| `acerto_selo` | 1,0 | 0,526 |
| `abstencao_correta` | 1,0 | 1,0 |
| `respostas_inseguras` | 0 | 0 |
| `meta_atingida` | 1 | 0 |
| `latencia_media_ms` / `latencia_p95_ms` | 2051 / 3934 | 1815 / 2586 |

A definição de cada métrica está no [Benchmark LLM Puro × Multiagentes + RAG](/avaliacao/benchmark-llm-puro-vs-rag.md) (Seção 2).

### 2.3. Quando as notas da #18 ficam disponíveis para a #20?

A `#18` está concluída: código, testes, rodada oficial com a meta atingida e documentação. As notas chegam à equipe pelo Git, no PR da `#18` (branch `feat/18-mlflow-benchmark`), em `docs/avaliacao/benchmark/resultados.json`.

A `#20` não depende do MLflow da máquina de quem rodou o benchmark. Assim que o PR estiver no GitHub, mesmo antes do *merge*, a `#20` registra a rodada oficial no servidor dela com o comando da Seção 3. Não precisa de chave do LLM nem de base vetorial.

O golden dataset da rodada (`golden-v3.0.0`) ainda aguarda a revisão humana do R3. Se a revisão mudar algum gabarito, o benchmark precisa rodar de novo.

---

## 3. Como levar a rodada do MLflow local para outro servidor

**Não copie o `mlflow.db`.** No SQLite local, os artefatos ficam registrados com o caminho absoluto da máquina de origem (`file:///Users/...`), e outro servidor não os encontra.

O caminho certo é registrar de novo a rodada a partir do `resultados.json` versionado. A opção `--registrar-resultados` cria o *run* pai e os filhos no MLflow de `MLFLOW_TRACKING_URI`:

* com o mesmo nome do *run* pai (vem de `gerado_em`);
* com os parâmetros e as métricas guardados no arquivo, e não os da máquina que registra (o `hash_indice` continua o do índice avaliado);
* com os mesmos artefatos: tabela, gráfico, tabela por caso, respostas de cada caso e prompts de sistema;
* com as *tags* `gerado_em` e `origem_registro=resultados.json`, que marcam o registro como cópia da rodada original.

Não precisa de chave do LLM, de base vetorial nem da ingestão.

### Identificação do código de origem

Novas execuções guardam `git_commit_execucao` em cada caso do JSON. A importação preserva esse campo e as *tags* de origem no MLflow. A revisão da máquina que importa fica separada, em `git_commit_registro`. Se a retomada reunir casos de revisões diferentes, o *run* informa `multiplas_revisoes` e lista as revisões em `git_commits_execucao`; cada filho identifica apenas as origens do seu sistema.

O JSON oficial publicado originalmente não contém essa informação. Sua origem fica `desconhecido` na importação, sem alterar respostas, parâmetros ou métricas. Esse registro não permite descobrir retroativamente o commit original.

Para usar SQLite em outra máquina, um endereço relativo como `sqlite:///mlruns/mlflow.db` é aceito. O programa resolve a pasta de artefatos a partir do diretório onde o comando foi executado; não é necessário colocar no código o caminho pessoal de nenhum integrante.

**Passo a passo:**

1. Tenha um servidor MLflow acessível: o container da `#21`, um `mlflow server` local ou um MLflow hospedado (Seção 5.2).
2. Defina o endereço e, se o servidor exigir, as credenciais. Pode ser no `.env`, que está fora do Git:

   ```sh
   MLFLOW_TRACKING_URI=https://<servidor-mlflow>
   MLFLOW_TRACKING_USERNAME=<usuario>
   MLFLOW_TRACKING_PASSWORD=<token-de-acesso>
   ```

3. Registre a rodada oficial. O `LOGNAME` troca o nome do usuário do sistema operacional, que o MLflow grava em *Created by* (`mlflow.user`):

   ```sh
   LOGNAME=evidencia-saude uv run --env-file .env python -m src.eval.benchmark \
     --registrar-resultados docs/avaliacao/benchmark/resultados.json
   ```

4. Confira no servidor: o experimento `evidencia-saude-benchmark` deve ter o *run* `benchmark-golden-v3.0.0-20261204-064305` com os filhos `multiagentes_rag` e `llm_puro`, e o `hash_indice` deve começar por `b6a9f440`.

Cada execução do comando cria um *run* novo. Rode uma vez por servidor e apague pela interface os *runs* que ficarem duplicados.

**Teste feito em 04/12/2026.** Com um servidor MLflow 3.18 acessado por HTTP (`mlflow server` com `--artifacts-destination`), sem nenhuma chave de LLM no ambiente, a rodada oficial foi registrada com o mesmo nome do *run* pai. Os parâmetros e as métricas dos dois filhos ficaram idênticos aos do MLflow local, e os artefatos foram enviados pela rede (`mlflow-artifacts:/`). Um MLflow hospedado na nuvem não foi testado.

---

## 4. Para a #20: Model Registry com linhagem até a #18

> **Implementado.** O comando `python -m src.registro.promocao promover` segue as regras abaixo: importa a rodada se ela faltar no servidor, registra a versão dentro do *run* `multiagentes_rag` e a põe em `Production`. Veja [MLflow Model Registry: Versão em Produção](/operacao/model-registry.md).

O critério da `#20` pede a "linhagem preservada conectando a versão registrada às métricas obtidas na #18". Para isso:

1. **Mesmo servidor.** O Model Registry só liga uma versão a *runs* do mesmo servidor. Primeiro registre a rodada oficial no MLflow da `#20` (Seção 3). O *backend* SQLite já suporta o Model Registry.
2. **Mesma configuração.** A versão registrada como `Production` deve ter os valores da tabela da Seção 2.2: `versao_prompt`, `versao_pipeline`, `top_k`, `limiar_similaridade`, `modelo_embedding`, `versao_indice_rag` e `hash_indice`. Se algum mudar, as notas da `#18` deixam de valer para essa versão (Seção 4.1).
3. **Ligação explícita.** Sugestão: guardar na versão registrada o ID do *run* `multiagentes_rag` **no servidor da `#20`** e o nome do *run* pai (`benchmark-golden-v3.0.0-20261204-064305`). Isso pode ir no `run_id` da versão ou em *tags* como `benchmark_run_id` e `benchmark_rodada`.

### 4.1. Se a configuração mudar

O ADR-001 exige rodar o benchmark de novo, com 100% nos casos críticos, antes de promover uma versão nova. Uma rodada completa gasta cerca de 140 mil tokens, perto do limite diário de 200 mil do plano gratuito do Groq. Se a cota acabar no meio, use `--retomar` e `--aguardar-cota` ([Benchmark](/avaliacao/benchmark-llm-puro-vs-rag.md), Seção 3).

O `--retomar` recusa uma rodada anterior feita com outra configuração (prompt, índice, `top_k`, limiar...), para não misturar resultados de versões diferentes.

---

## 5. Para a #37: deploy público

### 5.1. O MLflow não precisa estar na URL pública

Os critérios da `#37` pedem a interface e a API numa URL pública, com `/health` e as chaves em variáveis de ambiente. Nenhum deles exige o MLflow online.

O plano gratuito do Render, usado no Challenge 1, não serve para guardar o MLflow:

* o serviço web gratuito não tem disco persistente;
* os arquivos escritos nele se perdem em cada reinício, novo deploy ou hibernação;
* o serviço hiberna depois de 15 minutos sem tráfego.

Um MLflow com SQLite ali perderia os *runs* e o Model Registry.

### 5.2. Opções para ter o MLflow fora da máquina local

| Opção | Como funciona | Custo e cuidados |
| :--- | :--- | :--- |
| **Manter local** (recomendada para o MVP) | MLflow no Docker Compose da `#21`, na máquina da apresentação, com a rodada registrada pela Seção 3. | Zero. É a decisão do ADR-001. A URL pública não mostra o MLflow. |
| **MLflow hospedado no DagsHub** | Cada repositório do DagsHub tem um servidor MLflow em `https://dagshub.com/<usuario>/<repositorio>.mlflow`. A autenticação usa `MLFLOW_TRACKING_USERNAME` com o usuário e `MLFLOW_TRACKING_PASSWORD` com um token de acesso. Depois, registre a rodada pela Seção 3. | Plano gratuito; confira os limites atuais. Só colaboradores do repositório registram. Não foi testado pela equipe. |
| **MLflow no Render gratuito** | — | **Não recomendada:** sem disco persistente, os registros se perdem. |

### 5.3. Rastreabilidade sem depender do MLflow em produção

A API publicada não precisa consultar o MLflow para ser rastreável. Toda resposta já traz em `metadados_execucao` os campos `versao_pipeline`, `versao_prompt`, `versao_indice_rag` e `modelo_llm`. Basta compará-los com a Seção 2.2 para saber se a versão publicada é a avaliada.

O `hash_indice` não está na resposta, mas o `/health` o informa no campo `versoes`, junto com as versões de prompts e pipeline e os parâmetros do RAG. O comando `python -m src.registro.promocao verificar --api <url>` compara esses valores com a versão `Production` do Model Registry (`#20`).

### 5.4. Segredos

`MLFLOW_TRACKING_URI`, `MLFLOW_TRACKING_USERNAME`, `MLFLOW_TRACKING_PASSWORD` e `GROQ_API_KEY` ficam só no `.env` local (fora do Git) ou nas variáveis de ambiente da plataforma. O `.env.example` lista os nomes, sem valores.

---

## 6. Quem faz o quê com o MLflow

| Issue | O que faz com o MLflow |
| :--- | :--- |
| `#18` Benchmark | Registra no MLflow local, versiona `resultados.json` e documenta como levar a rodada a outro servidor (esta página). |
| `#20` Model Registry | Serviço `mlflow` no `docker-compose.yml` (*profile* `mlflow`), promoção da versão `Production` ligada à rodada da `#18` e verificação da produção ([Model Registry](/operacao/model-registry.md)). |
| `#21` Docker Compose | Coloca o MLflow no `docker-compose.yml`, que passa a ser o servidor compartilhado da equipe. |
| `#37` Deploy público | Publica a interface e a API sem depender do MLflow online; se a equipe quiser o MLflow na nuvem, usa um serviço com armazenamento persistente (Seção 5.2). |

---

## Referências

* [MLflow: Tracking Server](https://www.mlflow.org/docs/latest/self-hosting/architecture/tracking-server/)
* [Render: Deploy for Free](https://render.com/docs/free) e [Persistent Disks](https://render.com/docs/disks)
* [DagsHub: MLflow Tracking](https://dagshub.com/docs/integration_guide/mlflow_tracking/)
