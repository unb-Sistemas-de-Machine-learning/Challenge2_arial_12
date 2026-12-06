#!/usr/bin/env bash
# Recebe uma imagem já construída; não chama o LLM nem altera o .env da VM.
set -Eeuo pipefail

revision=${1:?Informe a revisão Git}
release=${2:?Informe a pasta do pacote}
[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || { echo 'Revisão inválida.' >&2; exit 2; }
app_dir=${EVIDENCIA_APP_DIR:-/home/azureuser/evidencia-saude}
test -f "$app_dir/.env"
test -f "$app_dir/docker-compose.yml"
test -f "$release/image.tar.gz"
test -f "$release/source.tar.gz"

# Protege também contra uma atualização manual concorrente.
exec 9>"$app_dir/.deploy.lock"
flock --nonblock 9 || { echo 'Outro deploy está em execução.' >&2; exit 1; }

docker_vm() { sudo -n docker "$@"; }
compose() {
  docker_vm compose --project-name evidencia-saude \
    --project-directory "$app_dir" --env-file "$app_dir/.env" \
    -f "$app_dir/docker-compose.yml" "$@"
}

mkdir -p "$release/source"
tar -xzf "$release/source.tar.gz" -C "$release/source"
test -f "$release/source/docker-compose.yml"
test -f "$release/source/infra/monitoramento/prometheus/prometheus.yml"
test -f "$release/source/infra/monitoramento/grafana/dashboards/operacao.json"
cp "$app_dir/docker-compose.yml" "$release/compose-anterior.yml"
monitoramento="$app_dir/infra/monitoramento"
troca=$(mktemp -d "$release/monitoramento.XXXXXX")
cp -a "$release/source/infra/monitoramento" "$troca/preparado"
container=$(compose ps -q api)
previous_image=''
if [[ -n "$container" ]]; then
  previous_image=$(docker_vm inspect --format '{{.Image}}' "$container")
fi

# Se o carregamento falhar, os containers atuais ainda não foram alterados.
gzip -dc "$release/image.tar.gz" | docker_vm load
image="evidencia-saude:$revision"
docker_vm image inspect "$image" >/dev/null

rollback() {
  trap - ERR
  set +e
  echo 'Deploy falhou; restaurando a versão anterior.' >&2
  cp "$release/compose-anterior.yml" "$app_dir/docker-compose.yml"
  if [[ ! -d "$troca/preparado" && -d "$monitoramento" ]]; then
    mv "$monitoramento" "$troca/falhou"
  fi
  if [[ -d "$troca/anterior" ]]; then
    mv "$troca/anterior" "$monitoramento"
  fi
  if [[ -n "$previous_image" ]]; then
    if docker_vm tag "$previous_image" evidencia-saude:latest && \
       compose up -d --no-build --pull never --force-recreate --remove-orphans --wait --wait-timeout 240; then
      echo 'Versão anterior restaurada.' >&2
    else
      echo 'ERRO: rollback falhou; verificar a VM manualmente.' >&2
    fi
  else
    compose stop
    echo 'Sem versão anterior em execução para restaurar.' >&2
  fi
  rm -f "$release/image.tar.gz"
  exit 1
}
trap rollback ERR

cp "$release/source/docker-compose.yml" "$app_dir/docker-compose.yml"
mkdir -p "$(dirname "$monitoramento")"
if [[ -d "$monitoramento" ]]; then
  mv "$monitoramento" "$troca/anterior"
fi
mv "$troca/preparado" "$monitoramento"
docker_vm tag "$image" evidencia-saude:latest
compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 240
compose exec -T api python -m src.api.verificar_monitoramento

# Só registra a revisão depois de os serviços ficarem saudáveis e coletando.
tar -xzf "$release/source.tar.gz" -C "$app_dir"
printf '%s\n' "$revision" > "$app_dir/REVISION.next"
mv "$app_dir/REVISION.next" "$app_dir/REVISION"
trap - ERR
rm -f "$release/image.tar.gz"
echo "Deploy concluído: $revision"
