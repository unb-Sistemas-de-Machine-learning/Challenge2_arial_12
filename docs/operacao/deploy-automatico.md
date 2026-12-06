# Deploy automático na VM Azure

Após esta configuração entrar na `main` e os secrets serem cadastrados, cada
push na `main` executa o workflow **Deploy Azure**. O fluxo é:

1. Executar o mesmo CI dos PRs (Ruff, formatação e pytest).
2. Construir no runner do GitHub uma imagem com o SHA do commit, já com a base
   vetorial e o modelo de embeddings. O build verifica o hash aprovado e não
   usa a chave do Groq.
3. Enviar a imagem da aplicação, as imagens de monitoramento e o código
   versionado para a VM por SSH.
4. Atualizar os containers, aguardar os serviços saudáveis e verificar a
   primeira coleta da API pelo Prometheus.
5. Registrar o commit em `/home/azureuser/evidencia-saude/REVISION`.

Se a atualização dos containers falhar, o script tenta restaurar a imagem e o
Compose anteriores, incluindo a configuração de monitoramento, e deixa o
workflow com erro, mesmo se o rollback funcionar.
A construção e o envio acontecem antes de interromper a versão antiga. A troca
dos containers pode causar uma breve indisponibilidade; este fluxo não é blue/green.

## 1. Dependência e preparação da VM

O PR de API/Docker (#38) precisa entrar na `main` antes deste PR. A VM já deve
ter a instalação manual descrita em [Operação na VM Azure](deploy-azure.md):

- IP `68.211.148.20`, usuário SSH `azureuser`, pasta
  `/home/azureuser/evidencia-saude` e projeto Compose `evidencia-saude`.
- Docker e Compose com suporte a `up --wait --wait-timeout`.
- Usuário SSH autorizado a executar `sudo -n docker ...` sem senha.
- `.env` existente na pasta da aplicação, com `GROQ_API_KEY`, `UI_PORT=80` e
  `API_PORT=127.0.0.1:8000`. Ele permanece na VM e não é enviado ao GitHub.
- Porta SSH acessível pelos runners do GitHub e espaço para a imagem nova,
  a anterior e o arquivo temporário de transferência.

O host e o usuário estão no `env` do workflow. Se mudarem, atualize também o
caminho remoto da etapa de envio e o padrão de `scripts/deploy-vm.sh`.

## 2. Cadastrar dois secrets no GitHub

Abra **Settings → Secrets and variables → Actions → New repository secret**:

<https://github.com/unb-Sistemas-de-Machine-learning/Challenge2_arial_12/settings/secrets/actions>

| Nome | Conteúdo |
| --- | --- |
| `AZURE_SSH_PRIVATE_KEY` | Chave privada SSH, em várias linhas, já autorizada para `azureuser` na VM. O workflow usa acesso sem senha interativa. |
| `AZURE_SSH_KNOWN_HOSTS` | Entrada do `known_hosts` para `68.211.148.20`, cuja identidade já foi conferida no acesso manual. |

Não coloque a chave no repositório ou na conversa. Pelo terminal autenticado
com `gh`, substitua o caminho abaixo pelo arquivo correto:

```sh
gh secret set AZURE_SSH_PRIVATE_KEY \
  --repo unb-Sistemas-de-Machine-learning/Challenge2_arial_12 \
  < /caminho/da/chave.pem
```

Para reaproveitar a entrada pública já confiável do seu computador:

```sh
ssh-keygen -F 68.211.148.20 -f ~/.ssh/known_hosts > /tmp/evidencia-known-hosts
test -s /tmp/evidencia-known-hosts
gh secret set AZURE_SSH_KNOWN_HOSTS \
  --repo unb-Sistemas-de-Machine-learning/Challenge2_arial_12 \
  < /tmp/evidencia-known-hosts
rm /tmp/evidencia-known-hosts
```

Se a busca não encontrar o host, confira a identidade da VM no acesso manual
antes de cadastrar a entrada. Não desative `StrictHostKeyChecking`.

## 3. Ativar e acompanhar

Depois de configurar os secrets e mesclar este PR, acompanhe **Actions →
Deploy Azure**. A primeira execução constrói a imagem inteira e transfere
alguns GB; não é uma atualização instantânea. Esta versão do workflow não
configura cache persistente entre runners.

Também é possível repetir o deploy pela opção **Run workflow**, selecionando
`main`. Outra branch não executa o job de deploy. Construções da `main` são
serializadas para não interromper uma instalação em andamento.

No fim, abra <http://68.211.148.20> e confira `REVISION` na VM para identificar
o commit instalado. O workflow verifica saúde, sem executar consultas que
consumam tokens do Groq. A primeira execução completa na VM precisa ser
acompanhada para validar acesso, espaço em disco e construção no runner.

## 4. Falhas e manutenção

- **CI ou build falhou:** a aplicação antiga continua executando.
- **SSH falhou:** conferir secrets, identidade do servidor e conectividade.
- **Imagem não carregou:** os containers antigos ainda não foram alterados.
- **Saúde da nova versão falhou:** o script tenta recriar os containers com
  o Compose e a imagem anteriores. `REVISION` só muda após sucesso.
- **Rollback falhou:** o job avisa explicitamente; inspecione a VM pelo guia
  de operação. Não marca uma atualização defeituosa como concluída.
- **Só a verificação pública falhou:** a instalação interna pode estar
  saudável. Essa etapa não faz rollback; verificar porta 80 e rede da VM.

O pacote fica em `releases/<SHA>/`; a imagem compactada é removida depois da
instalação ou de uma falha com rollback. As imagens Docker versionadas são
mantidas para recuperação. Acompanhe `sudo docker system df` e remova versões
antigas conforme necessário, preservando a atual e a anterior. Não execute
limpeza indiscriminada durante um deploy.

O script tem testes locais de sucesso, falhas de carga/saúde/rollback,
concorrência e validação de revisão. Eles usam Docker simulado e não
substituem a primeira execução completa do workflow:

```sh
uv run --no-sync pytest -q tests/test_deploy_vm.py
```

Referências: [workflows reutilizáveis do GitHub](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows)
e [espera por saúde no Docker Compose](https://docs.docker.com/reference/cli/docker/compose/up/).
