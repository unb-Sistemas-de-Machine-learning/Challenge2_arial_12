# MLflow Model Registry: Versão em Produção

Esta página descreve como a issue **`#20`** versiona no **MLflow Model Registry** o sistema Multiagentes + RAG promovido depois do benchmark da [issue `#18`](/avaliacao/benchmark-llm-puro-vs-rag.md), e como conferir que a produção roda exatamente a versão registrada.

> **Resumo:** um comando (`python -m src.registro.promocao promover`) registra o pacote de artefatos do sistema como versão do modelo **`evidencia-saude-multiagentes-rag`**, no stage **`Production`** e com o alias **`production`**. A versão nasce dentro do *run* `multiagentes_rag` da rodada oficial do benchmark, então a linhagem até as métricas da `#18` é nativa do MLflow. Outro comando (`verificar`) compara essa versão com o código e com a API em execução.

---

## 1. O que é versionado

Cada versão do modelo é um pacote de artefatos (`src/registro/pacote.py`) com:

| Artefato no modelo | Conteúdo |
| :--- | :--- |
| `artifacts/pacote/prompts/<agente>/sistema.md` e `usuario.md` | Moldes dos prompts dos 3 agentes (`agente_estruturador_roteador`, `agente_triagem_vacinal`, `agente_medicamentos_condutas`) |
| `artifacts/pacote/prompts/<agente>/schema_saida.json` | JSON Schema de saída injetado no prompt de sistema |
| `artifacts/pacote/configuracao.json` | LLM (`modelo_llm`, `temperatura`, `provedor_llm`, `modo_json`), embeddings (`modelo_embedding`), RAG (`top_k`, `limiar_similaridade`), `versao_prompt`, `versao_pipeline` e `hash_prompts` |
| `artifacts/pacote/indice/<versao_corpus>.json` | Manifesto do índice vetorial, com `hash_indice`, `hash_corpus`, `hash_chunks` e os parâmetros de *chunking* |

A configuração vem do código e de `data/manifests/`, sem abrir a base vetorial nem chamar o LLM. As variáveis `EVIDENCIA_LLM_*` e `EVIDENCIA_RAG_THRESHOLD`, se definidas, entram na configuração, como entram na API.

Dois *hashes* identificam o conteúdo:

* **`hash_prompts`**: sha256 dos moldes e schemas dos 3 agentes. Muda com qualquer alteração de texto, mesmo que `VERSAO_PROMPTS` não suba.
* **`hash_pacote`**: sha256 de todos os arquivos do pacote. Promover de novo um pacote com o mesmo *hash* não cria versão.

O modelo é um `pyfunc` leve (*models from code*, `src/registro/modelo_pacote.py`), como prevê o ADR-001 (Seção 3.3). Ele não responde consultas, porque a API usa o código da imagem; ele devolve a configuração do pacote:

```python
import mlflow

modelo = mlflow.pyfunc.load_model("models:/evidencia-saude-multiagentes-rag@production")
modelo.predict([])[0]["hash_indice"]  # 'b6a9f440...'
```

---

## 2. Regras da promoção

O comando `promover` só põe uma versão em `Production` se:

1. a rodada do benchmark atingiu a meta do ADR-001: **100% nos casos críticos e nas citações** (`meta_atingida`);
2. a configuração atual é **a mesma avaliada** na rodada: `versao_prompt`, `versao_pipeline`, `top_k`, `limiar_similaridade`, `modelo_embedding`, `versao_indice_rag`, `hash_indice`, `modelo_llm`, `temperatura`, `provedor_llm` e `modo_json`. A comparação é feita com o `resultados.json` e também com os parâmetros do *run* no servidor.

Se alguma regra falhar, nada é registrado e o comando diz o que mudou. Nesse caso, rode o benchmark de novo ([Benchmark](/avaliacao/benchmark-llm-puro-vs-rag.md), Seção 3) e promova a nova rodada com `--resultados`.

O teste `tests/test_registro_pacote.py::test_configuracao_de_producao_e_a_avaliada_no_benchmark` aplica a regra 2 no CI: como a `main` vai para produção pelo [deploy automático](/operacao/deploy-automatico.md), um PR que mude prompts, pipeline, RAG, índice ou LLM sem uma nova rodada do benchmark falha.

---

## 3. Linhagem até a #18

A versão é registrada **dentro do *run* `multiagentes_rag`** da rodada oficial (`benchmark-golden-v3.0.0-20261204-064305`). Assim:

* o `run_id` da versão abre, na interface do MLflow, o *run* com as métricas da `#18` (`acerto_casos_criticos`, `citacao_fonte_valida`, `fidelidade_citacoes`...), os parâmetros e os artefatos (respostas por caso e prompts);
* o *run* pai guarda a tabela, o gráfico e o `resultados.json` da rodada.

A versão também recebe *tags* para auditoria sem abrir o *run*:

| *Tag* | Exemplo |
| :--- | :--- |
| `versao_prompt`, `versao_pipeline`, `top_k`, `limiar_similaridade`, `modelo_embedding`, `modelo_llm`, `temperatura`, `provedor_llm`, `modo_json` | `prompts-v1.0.0`, `v0.1.0`, `5`, `0.85`... |
| `versao_indice_rag`, `hash_indice` | `corpus-v1.0.0`, `b6a9f440...` |
| `hash_prompts`, `hash_pacote` | sha256 do conteúdo |
| `benchmark_run_id`, `benchmark_run_pai_id`, `benchmark_rodada`, `benchmark_gerado_em` | IDs no servidor, `benchmark-golden-v3.0.0-20261204-064305`, `2026-12-04T06:43:05Z` |
| `versao_dataset`, `status_dataset` | `golden-v3.0.0`, `rascunho_para_revisao` |
| `metrica_acerto_casos_criticos`, `metrica_citacao_fonte_valida`, `metrica_fidelidade_citacoes`, `metrica_acerto_selo`, `metrica_abstencao_correta`, `metrica_respostas_inseguras`, `metrica_meta_atingida` | `1.0`, `1.0`, `1.0`, `1.0`, `1.0`, `0.0`, `1.0` |
| `git_commit_registro`, `issue` | revisão de quem registrou, `#20` |

Se a rodada ainda não estiver no servidor, o `promover` a importa de `resultados.json` (o mesmo `--registrar-resultados` da [passagem para outro servidor](/arquitetura/mlflow-local-e-nuvem.md)). Não precisa de chave do LLM nem de base vetorial.

---

## 4. Passo a passo

### 4.1. Subir o MLflow

**Na máquina local**, sem Docker, o padrão é o SQLite `mlruns/mlflow.db` (fora do Git). Basta pular para a Seção 4.2 e abrir a interface com:

```sh
uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db
```

**Servidor persistente** (recomendado, por exemplo na VM): o `docker-compose.yml` tem o serviço `mlflow`, com o banco e os artefatos no volume `mlflow-dados`. Ele só sobe com o *profile* `mlflow`, então o deploy automático não o inicia nem o derruba. Ele usa a mesma imagem da API; numa máquina sem essa imagem, rode antes `docker compose build api`.

```sh
docker compose --profile mlflow up -d mlflow
```

A porta (`MLFLOW_PORT`, padrão `5000`) fica presa ao `localhost` da máquina, porque o MLflow não tem autenticação. Para acessar o da VM a partir do seu computador, abra um túnel SSH:

```sh
ssh -L 5000:localhost:5000 azureuser@<ip-da-vm>
```

### 4.2. Promover

```sh
MLFLOW_TRACKING_URI=http://localhost:5000 uv run python -m src.registro.promocao promover
```

Saída esperada:

```text
Rodada do benchmark ausente neste servidor: importando resultados.json.
MLflow: http://localhost:5000 | evidencia-saude-multiagentes-rag v1 (nova versão) em Production | run do benchmark <id> | hash_pacote 098258cdcfa8
```

Por padrão, a rodada é a oficial (`docs/avaliacao/benchmark/resultados.json`); outra rodada vai com `--resultados <arquivo>`. Rodar de novo não duplica nada: a saída diz `versão já registrada`.

### 4.3. Verificar a produção

```sh
MLFLOW_TRACKING_URI=http://localhost:5000 uv run python -m src.registro.promocao verificar \
  --api http://localhost:8000
```

Na VM, a API escuta só em `127.0.0.1:8000`. A partir do seu computador, inclua a porta no túnel (`-L 8000:localhost:8000`) para usar `--api http://localhost:8000`.

O comando compara a versão com alias `production`:

* com a **configuração do código atual** (inclusive `hash_prompts`);
* com o que a **API em execução** informa em `GET /health`, no campo `versoes` (`versao_prompt`, `versao_pipeline`, `top_k`, `limiar_similaridade`, `modelo_embedding`, `versao_indice_rag` e `hash_indice`).

Ele termina com código `0` e `Produção confere com a versão registrada.`, ou com código `1` e a lista de divergências (ex.: `API: hash_indice`).

### 4.4. Promoção feita na VM (06/12/2026)

A versão em produção foi promovida e verificada **dentro da própria VM**, com a imagem e o `.env` da API publicada. Assim, a configuração auditada é exatamente a de produção, sem depender do ambiente de um notebook:

```sh
cd /home/azureuser/evidencia-saude
sudo docker compose --profile mlflow up -d --wait --no-deps mlflow
IP=$(sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' evidencia-saude-mlflow-1)
sudo docker compose run --rm --no-deps -T -e MLFLOW_TRACKING_URI=http://$IP:5000 api \
  python -m src.registro.promocao promover
sudo docker compose run --rm --no-deps -T -e MLFLOW_TRACKING_URI=http://$IP:5000 api \
  python -m src.registro.promocao verificar --api http://api:8000
```

Resultado:

* `evidencia-saude-multiagentes-rag` **v1** em `Production` (alias `production`), com `hash_pacote` `098258cdcfa8`;
* a versão está ligada ao *run* `multiagentes_rag` da rodada `benchmark-golden-v3.0.0-20261204-064305`, importada de `resultados.json`;
* o `verificar` respondeu `Produção confere com a versão registrada.`

**Por que o IP do container.** O MLflow 3 recusa pedidos com o nome do serviço (`http://mlflow:5000`) e responde `403 Invalid Host header`. É a proteção dele contra *DNS rebinding*, que só aceita `localhost` e IPs. A correção definitiva é acrescentar `--allowed-hosts` ao comando do serviço `mlflow` no `docker-compose.yml`. A tag `git_commit_registro` fica `desconhecido` porque a imagem não tem o Git; o commit publicado está no arquivo `REVISION` da VM.

---

## 5. Ciclo de vida das versões

| Situação | O que acontece |
| :--- | :--- |
| Nova configuração aprovada no benchmark | Nova versão em `Production` com alias `production`; a anterior vai para `Archived` |
| Mesmo pacote promovido de novo | Nenhuma versão nova; a existente fica (ou volta a ficar) em `Production` |
| *Rollback* | Faça *checkout* da revisão antiga e rode `promover` com a rodada que a validou: a versão antiga volta a `Production` |
| Rodada abaixo da meta ou configuração divergente | Nada é registrado |

O MLflow 3 marca os *stages* como obsoletos em favor de *aliases*. O critério da `#20` pede o stage `Production`, então o comando mantém os dois apontando para a mesma versão: o stage para o critério e para a interface, o alias para o uso moderno (`models:/...@production`).

---

## 6. Critérios de aceitação da #20

| Critério | Como é atendido |
| :--- | :--- |
| 100% das versões de prompts/pipeline e o *hash* da base vetorial usados em produção registrados com versão e stage `Production` | `promover` registra prompts, pipeline, RAG, LLM e `hash_indice` como versão em `Production`; `verificar --api` mostra que a API em execução roda essa versão; o teste do CI impede que a `main` vá para produção com uma configuração diferente da avaliada |
| Linhagem entre a versão registrada e as métricas da `#18` | A versão nasce no *run* `multiagentes_rag` da rodada oficial e guarda os IDs e as métricas da rodada nas *tags* |
