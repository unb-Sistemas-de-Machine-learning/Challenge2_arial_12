# Feedback, monitoramento e reindexação

Depois de uma consulta real, use **Útil** ou **Inútil** no final do card. A API
conta o primeiro voto e o associa à versão do pipeline que respondeu. A
associação temporária fica na memória da API por até uma hora e comporta até
10 mil respostas. Um reinício encerra essa janela. Para votar depois disso,
faça uma nova consulta. A API mantém o contrato dos campos opcionais de
feedback e descarta seus valores. As métricas contêm só contagens agregadas.

## Acessar o painel

Rode `docker compose up --build --wait` com o `.env` da aplicação. O Prometheus
coleta a API a cada 15 segundos. Abra o Grafana em
`http://127.0.0.1:3000/d/evidencia-operacao` e o Prometheus em
`http://127.0.0.1:9090`. O usuário inicial do Grafana é `admin`. Defina
`GRAFANA_ADMIN_PASSWORD` antes do primeiro start para escolher a senha. Em uma
instalação já iniciada, use a interface do Grafana para mudar a senha guardada
no volume. O padrão local é `admin`.

Na VM Azure, mantenha as portas administrativas no loopback. Abra um túnel
para a VM e então acesse os mesmos endereços no seu navegador:

```sh
ssh -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 azureuser@IP_DA_VM
```

O painel mostra a saúde da API, a latência HTTP média, o volume por rota, as
avaliações por versão e a taxa de abstinência. A abstinência considera apenas
respostas `200` no escopo. O estado da API combina a coleta do Prometheus com
a disponibilidade do índice. Os volumes mantêm o histórico nas trocas de
container. O Prometheus retém até sete dias ou 512 MB, conforme o primeiro
limite atingido.

Os alertas visuais usam uma janela de 30 minutos e exigem 10 eventos no
denominador e 5 minutos de condição contínua. Os limiares são 30% de avaliações
*Inútil* e 20% de abstinência no escopo. Use o alerta para investigar a recuperação
e os resultados antes de decidir se uma atualização documental é necessária.

## Detecção automática de fontes

O workflow `Monitor de fontes oficiais` (`.github/workflows/coleta-fontes.yml`)
roda toda segunda-feira às 06h de Brasília e também pode ser disparado à mão
em *Actions*. Ele não altera o índice nem o serving. Tem dois jobs:

* **Coleta** (`src/rag/coleta.py`): baixa os PDFs do Ministério da Saúde pela
  `url_referencia` do catálogo e compara o SHA-256. As bulas da Anvisa ficam
  como `manual`, porque o Bulário não permite download automatizado confiável.
  Se algum PDF mudou, o job troca o arquivo em `data/raw/`, atualiza `sha256` e
  `data_coleta` no catálogo, roda o *quality gate* da ingestão e abre (ou
  atualiza) um PR em rascunho no ramo `coleta/fontes-oficiais`, com o
  checklist de revisão. O job fica vermelho se alguma fonte não pôde ser
  conferida, por exemplo quando o gov.br devolve `403`.
* **Descoberta** (`src/rag/descoberta.py`): lê as listagens de notas técnicas e
  de guias do gov.br, filtra título e descrição por termos das jornadas e abre
  uma issue de curadoria com o que foi publicado nos últimos 8 dias e não está
  no catálogo. Documento novo só entra no corpus com páginas, regras de seção
  e casos no golden dataset.

Os dois comandos também rodam localmente, sem alterar nada por padrão:

```sh
uv run python -m src.rag.coleta --saida /tmp/coleta
uv run python -m src.rag.descoberta --dias 365
```

Para o workflow abrir o PR, um administrador precisa marcar *Settings →
Actions → General → Allow GitHub Actions to create and approve pull requests*.
Um PR aberto pelo `GITHUB_TOKEN` não dispara o `ci.yml`; o CI roda no
primeiro push da equipe no ramo.

## Gerar e registrar um índice candidato

1. Revise os PDFs oficiais, coloque-os em `data/raw/` e atualize
   `data/catalogo_fontes.toml`, incluindo origem, SHA-256 e a versão do corpus.
2. Execute `uv sync --locked` e depois:

   ```sh
   uv run --env-file .env python -m src.rag.reindexar
   ```

   Sem um arquivo `.env`, execute o mesmo comando sem `--env-file .env`.
   Se `MLFLOW_TRACKING_URI` estiver definida, o comando registra nesse servidor.
   O padrão usa o SQLite local em `mlruns/mlflow.db`.

3. Confira o resultado no experimento `evidencia-saude-reindexacao` e no Model
   Registry em `evidencia-saude-indice-rag`. O comando registra o manifesto, a
   configuração, o catálogo e o snapshot do índice. A versão sai com validação
   pendente, e o pacote local fica em `data/candidatos/<hash_indice>/`. Rodar de
   novo para o mesmo hash reaproveita a versão. Uma falha de registro preserva
   o pacote local para nova tentativa. O *run* do candidato também traz as
   métricas da [avaliação da recuperação](/avaliacao/recuperacao.md)
   (`hit_at_k`, `recall_at_k`, `mrr` e `margem_limiar`). Compare-as com as do
   índice em produção antes de aprovar.
4. Encaminhe o candidato para benchmark e aprovação conforme a #20. Após a
   aprovação, versione o manifesto correspondente em `data/manifests/`. O build
   compara a versão e o hash do índice gerado com esse manifesto antes de
   produzir a imagem que o deploy envia à VM.

A ação de deploy transporta também as imagens de monitoramento. Antes de
registrar a revisão como ativa, verifica a saúde do Grafana e a coleta efetiva
da API. Se essa verificação falhar, tenta restaurar a configuração e os
containers anteriores, preservando os volumes.
