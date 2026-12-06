# EvidencIA Saúde

O EvidencIA Saúde é um assistente de apoio à decisão em saúde baseado em
evidências oficiais. Consulte a [documentação do projeto](docs/README.md) para
conhecer o escopo e a arquitetura.

## Estrutura do repositório

| Diretório | Finalidade |
| --- | --- |
| `data/` | Dados usados pela ingestão e artefatos locais do RAG |
| `src/rag/` | Ingestão, indexação e recuperação de documentos |
| `src/agents/` | Agentes especialistas e orquestração |
| `src/api/` | API REST |
| `src/ui/` | Interface com o usuário |
| `tests/` | Testes automatizados |

## Configuração local

Instale o [uv](https://docs.astral.sh/uv/getting-started/installation/) e execute
na raiz do repositório. O uv usa o Python 3.12 indicado em `.python-version`
e instala as dependências de desenvolvimento a partir do `uv.lock`.

```sh
uv python install
uv sync --locked
```

Crie o arquivo `.env` na raiz do repositório e coloque nele o conteúdo de
`.env.example`.

## Interface de consulta

A interface em Streamlit fica em `src/ui/app.py`. Para abri-la, execute na raiz
do repositório:

```sh
uv run streamlit run src/ui/app.py
```

Sem a variável `EVIDENCIA_API_URL`, a interface roda em **modo demonstração**:
ela valida o formulário e mostra o JSON que seria enviado à API, mas não gera
orientações. Quando a API estiver em execução, informe o endereço dela antes de
abrir a interface:

```powershell
$env:EVIDENCIA_API_URL = "http://localhost:8000"   # PowerShell
```

```sh
export EVIDENCIA_API_URL=http://localhost:8000     # Linux/macOS
```

O **painel de resposta** mostra, nesta ordem:

1. o **selo de risco**, com cor e ícone próprios (Indicada, Contraindicada,
   Alerta de risco grave, Orientação geral ou Evidência insuficiente), e o resumo;
2. as **recomendações em tópicos**: vacinas em dia e pendentes, remédios
   avaliados, condutas e sinais de alarme, cada item com o código da sua fonte
   (EV-xx);
3. a **evidência oficial**: um bloco expansível por fonte, com órgão emissor,
   documento e o trecho literal recuperado;
4. o **aviso médico** em destaque, em todos os selos.

Com *Evidência insuficiente*, o painel não mostra recomendações nem evidências.

Para ver o visual do painel de resposta sem a API, ligue a **pré-visualização**.
Ela acrescenta, no fim da tela, um seletor com uma resposta de exemplo para cada
selo de risco. Os textos são fictícios e não têm valor clínico.

```powershell
$env:EVIDENCIA_PREVISUALIZACAO = "1"   # PowerShell
```

```sh
export EVIDENCIA_PREVISUALIZACAO=1     # Linux/macOS
```

## API REST

A API (`src/api/app.py`) recebe a consulta da interface e passa pelo
estruturador, pelos agentes e pelos guardrails. Ela precisa da base vetorial
(seção abaixo) e da chave do LLM no `.env`. Para subi-la:

```sh
uv run --env-file .env uvicorn src.api.app:app --port 8000
```

| Método | Rota | Para quê |
| --- | --- | --- |
| `POST` | `/api/v1/consultar` | Responde a consulta (Seção 5 do contrato) |
| `POST` | `/api/v1/feedback` | Registra a avaliação Útil/Inútil (Seção 6) |
| `GET` | `/metrics` | Expõe as métricas agregadas para o Prometheus |
| `GET` | `/health` | `ok`, ou `degraded` (503) sem a base vetorial |

Os erros seguem o envelope da Seção 7.2 do contrato. A documentação interativa
fica em `http://localhost:8000/docs`. Com a API no ar, aponte a interface para
ela com `EVIDENCIA_API_URL=http://localhost:8000`.

## Docker

O [guia de deploy automático](docs/operacao/deploy-automatico.md) explica como
configurar GitHub Actions para testar e publicar mudanças da `main` na VM Azure.

Com o Docker instalado, um comando sobe a API e a interface já ligadas. A
imagem gera a base vetorial e baixa o modelo de embeddings durante o build, a
partir dos PDFs de `data/raw/`; o primeiro build demora alguns minutos.

```sh
cp .env.example .env   # e coloque a chave em GROQ_API_KEY
docker compose up --build
```

A interface abre em `http://localhost` e a API em `http://localhost:8000`
(`/docs` e `/health`). Se alguma dessas portas já estiver em uso, escolha
outras: `UI_PORT=8080 API_PORT=8001 docker compose up --build`. A chave fica
só no `.env`, que não entra na imagem.

O roteiro e os resultados do teste com Groq real estão em
[Validação da API e do Docker](docs/operacao/validacao-api-docker.md),
com o histórico da validação anterior à integração do painel. O painel do
PR #36 já está integrado nesta branch; a VM precisa de um novo deploy para
recebê-lo. A instalação na VM está descrita em [Operação na VM Azure](docs/operacao/deploy-azure.md).

## Base vetorial e recuperação semântica (RAG)

O pipeline em lote (`src/rag/ingestao.py`) lê os 11 PDFs oficiais de `data/raw/`,
valida o sha256 e os metadados do contrato e grava a base vetorial local em
`data/vectorstore/` (ChromaDB + embeddings `fastembed`):

```sh
uv run python -m src.rag.ingestao
```

Com o índice gerado, o motor de recuperação semântica (`src/rag/recuperacao.py`)
consulta a coleção com filtros opcionais (`vacina`, `medicamento`,
`protocolo_doenca`, além de `categoria`, `secao`, `publico_alvo`, `orgao_emissor`
e `entidade`) e sinaliza `evidencia_insuficiente` abaixo do limiar de relevância:

```sh
uv run python -m src.rag.recuperacao "Posso tomar ibuprofeno com suspeita de dengue?" --tipo medicamento --tipo protocolo_doenca
uv run python -m src.rag.recuperacao "Gestante de 20 semanas pode tomar febre amarela?" --tipo vacina --publico gestante --json
```

Detalhes do corpus em [Data Card do Corpus Oficial](docs/data_card.md).

## Agente Estruturador e Roteador

O agente de entrada (`src/agents/estruturador_roteador.py`) usa um LLM
compatível com a API da OpenAI; o padrão é o plano gratuito do Groq. Coloque a
chave em `GROQ_API_KEY` no `.env` e avalie o roteamento no golden dataset:

```sh
uv run --env-file .env python -m src.eval.roteamento
```

Detalhes em [Prompts e Schemas dos Agentes](docs/agentes/prompts-e-schemas.md).

## Benchmark LLM puro × Multiagentes + RAG (MLflow)

O benchmark (`src/eval/benchmark.py`) roda os casos do golden dataset em duas
arquiteturas com o mesmo LLM, o LLM sozinho e o sistema multiagentes com RAG e
guardrails, e registra parâmetros, métricas e artefatos no MLflow Tracking.
Ele precisa da chave do LLM no `.env` e da base vetorial gerada pela ingestão:

```sh
uv run --env-file .env python -m src.eval.benchmark --pausa 10
```

Sem `MLFLOW_TRACKING_URI`, os runs ficam em `mlruns/mlflow.db`. Para abrir a
interface do MLflow em `http://localhost:5000`:

```sh
uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db
```

A tabela e o gráfico comparativos ficam em `resultados/benchmark/`. Para
atualizar os da documentação, use `--saida docs/avaliacao/benchmark`. Uma rodada
completa gasta boa parte da cota diária de tokens do Groq. Se a cota acabar no
meio, `--retomar <resultados.json>` executa só os casos que faltaram, e
`--aguardar-cota <horas>` espera a cota liberar. Detalhes em
[Benchmark LLM Puro × Multiagentes + RAG](docs/avaliacao/benchmark-llm-puro-vs-rag.md).

Os registros da issue #18 ficam só no MLflow local. Para levar a rodada oficial
a outro servidor MLflow (issues #20, #21 e #37), sem chamar o LLM:

```sh
MLFLOW_TRACKING_URI=http://<servidor>:5000 uv run python -m src.eval.benchmark \
  --registrar-resultados docs/avaliacao/benchmark/resultados.json
```

Veja [MLflow: Registro Local e Passagem para a Nuvem](docs/arquitetura/mlflow-local-e-nuvem.md).

## Model Registry (MLflow)

A versão em produção (prompts dos 3 agentes, configuração do LLM e dos
embeddings, `top_k`, limiar e manifesto com o `hash_indice`) fica registrada no
MLflow Model Registry como `evidencia-saude-multiagentes-rag`, no stage
`Production`, ligada ao *run* do benchmark que a validou. A promoção recusa
rodadas abaixo da meta e configurações diferentes da avaliada:

```sh
docker compose --profile mlflow up -d mlflow   # opcional: servidor persistente
export MLFLOW_TRACKING_URI=http://localhost:5000
uv run python -m src.registro.promocao promover
uv run python -m src.registro.promocao verificar --api http://localhost:8000
```

Detalhes em [MLflow Model Registry: Versão em Produção](docs/operacao/model-registry.md).

## Feedback, monitoramento e reindexação

O Docker Compose inclui o painel de operação do Grafana em
`http://127.0.0.1:3000`. Depois de revisar e catalogar novos PDFs oficiais,
gere um índice candidato com `uv run python -m src.rag.reindexar`.
Veja [o guia de operação](docs/operacao/feedback-monitoramento-reindexacao.md)
para configurar o acesso local, consultar os alertas e registrar o candidato.

## Verificações locais

O GitHub Actions roda as mesmas verificações em cada pull request.

```sh
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync pytest
```

Ao alterar dependências, inclua no mesmo pull request as mudanças em
`pyproject.toml` e no `uv.lock`.

## Contribuidores

<center>
  
  <table style="width: 100%;">
  <tr>
    <td align="center"><a href="https://github.com/andre-maia51"><img style="border-radius: 50%;" src="https://github.com/andre-maia51.png" width="100px;" alt="Imagem de André Maia"/><br /><sub><b>André Maia</b></sub></a></td>
    <td align="center"><a href="https://github.com/Brenofrds"><img style="border-radius: 50%;" src="https://github.com/Brenofrds.png" width="100px;" alt="Imagem de Bruno Ricardo de Menezes"/><br /><sub><b>Breno Soares Fernandes</b></sub></a></td>
    <td align="center"><a href="https://github.com/EhOBruno"><img style="border-radius: 50%;" src="https://github.com/EhOBruno.png" width="100px;" alt="Imagem de Bruno Ricardo de Menezes"/><br /><sub><b>Bruno Ricardo de Menezes</b></sub></a></td>
    <td align="center"><a href="https://github.com/CADU110"><img style="border-radius: 50%;" src="https://github.com/CADU110.png" width="100px;" alt="Imagem de Carlos Eduardo Mota"/><br /><sub><b>Carlos Eduardo Mota</b></sub></a></td>
    <td align="center"><a href="https://github.com/PhFariaa"><img style="border-radius: 50%;" src="https://github.com/PhFariaa.png" width="100px;" alt="Imagem de Pedro Henrique Faria"/><br /><sub><b>Pedro Henrique Faria</b></sub></a></td>
  </tr>
  </table> 

</center>
