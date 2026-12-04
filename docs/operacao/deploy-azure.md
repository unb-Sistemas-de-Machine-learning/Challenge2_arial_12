# Operação na VM Azure

VM `evidencia-saude-vm`, Ubuntu 24.04, 2 vCPU e 8 GB de RAM,
região Chile Central. Interface em `http://68.211.148.20`.

Para atualizar automaticamente após mudanças na `main`, configure os secrets
e o workflow conforme [Deploy automático](deploy-automatico.md). As instruções
abaixo continuam sendo a referência para instalação e recuperação manual.

## Instalação e configuração

O projeto fica em `/home/azureuser/evidencia-saude`. Docker e Compose são
instalados pelos pacotes `docker.io` e `docker-compose-v2` do Ubuntu.
A configuração secreta fica no `.env` dessa pasta, com permissão `600`.
Não coloque chaves em commits, comandos compartilhados ou imagens.

Além de `GROQ_API_KEY`, a instalação usa:

```dotenv
UI_PORT=80
API_PORT=127.0.0.1:8000
```

A tela acessa a API pelo endereço interno `http://api:8000`. A porta da API
fica em loopback; apenas a tela é publicada na porta 80. A instalação atual
usa HTTP, sem domínio/TLS, para a demonstração acadêmica com casos sintéticos.

## Subir e verificar

A primeira instalação recebeu a imagem `evidencia-saude` já construída e
validada localmente, via `docker save | gzip | ssh ... sudo docker load`,
para evitar repetir a ingestão dos PDFs na VM. O código-fonte foi enviado com
`git archive`; o `.env` foi transferido separadamente por SSH.

Na VM:

```sh
cd ~/evidencia-saude
sudo docker compose up -d --no-build
sudo docker compose ps
curl --fail http://127.0.0.1:8000/health
curl --fail http://127.0.0.1/_stcore/health
```

A API deve ficar `healthy` e responder com `status=ok` e `base_vetorial=ok`.
O Streamlit deve responder `ok`. Os containers têm `restart: unless-stopped`.

Para acessar o Swagger sem abrir a porta 8000 publicamente, crie um túnel no
computador com a chave SSH da VM:

```sh
ssh -i /caminho/da/chave.pem -L 8001:127.0.0.1:8000 azureuser@68.211.148.20
```

Depois abra `http://localhost:8001/docs`. As jornadas sintéticas usadas na
validação estão no [roteiro da API e do Docker](validacao-api-docker.md).
A apresentação detalhada das evidências depende do painel do PR #36.

## Atualizar, inspecionar e parar

Para atualizar, envie o código da revisão desejada e uma nova imagem pelo
mesmo procedimento, preservando o `.env`. Registre a revisão instalada em
`REVISION` e confira o identificador da imagem com `sudo docker image inspect
evidencia-saude`. Alternativamente, com o código atualizado, execute
`sudo docker compose build` na VM; esse caminho repete a ingestão e demora.

```sh
cd ~/evidencia-saude
sudo docker compose up -d --no-build
sudo docker compose logs --tail=100 api ui
sudo docker compose down
```

`docker compose down` para a aplicação. Para interromper o consumo de computação
da VM, use a opção **Parar (desalocar)** no Azure quando a demonstração terminar;
parar só os containers mantém a VM alocada. Disco e IP podem continuar gerando
custo conforme os recursos contratados.

## Validação da instalação — 04/12/2026

- Mesma imagem da validação local: `sha256:137a4c50ed19c2485590155e328dfd4891520f6cf9635ba9d14c9752506c9138`.
  Ela ocupa aproximadamente 6,36 GB em disco; o conteúdo compactado é de 2,01 GB.
- Interface pública: HTTP 200; `/_stcore/health` respondeu `ok`.
- API: `status=ok`, `base_vetorial=ok`; container `healthy`, usuário `app`,
  sem arquivo `.env` dentro da imagem.
- API real da VM: Mariana retornou 200, `CONTRAINDICADA`, 17 evidências;
  Pedro retornou 200, `ALERTA_RISCO_GRAVE`, 6 evidências. Ambas as respostas
  passaram no schema `SaidaConsulta`; feedback retornou 201 em ambos os casos.
- Chrome/Playwright pela URL pública confirmou os dois selos, sem modo
  demonstração e sem exceção Streamlit (aproximadamente 50 s e 29 s após o
  clique em Consultar, nestas chamadas).

A quantidade de evidências e o roteamento podem variar entre chamadas do LLM.
Os exemplos acima verificam os selos e o contrato nas consultas executadas,
sem demonstrar estabilidade estatística ou substituir o benchmark da #18.
