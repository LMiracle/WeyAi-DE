#!/usr/bin/env bash
# Isolated offline rehearsal only. No image pulls or destructive teardown.
set -euo pipefail
umask 077
# Run from the verified beta.2 directory; use current replacement overlays.
[[ -f ./SHA256SUMS && -f ./compose.yaml ]] || exit 2
project=${DE_PROJECT:-debeta2local}
[[ $project =~ ^debeta2[a-z0-9]{2,24}$ ]] || exit 2
export DE_WRAP_VOLUME=${project}_wrap COMPOSE_DISABLE_ENV_FILE=1
state=${HOME:?}/.local/state/weyai-de/$project
check(){
  [[ $(uname -m) == x86_64 && $(docker info -f '{{.OSType}}') == linux ]] || exit 3
  docker compose version >/dev/null
  sha256sum --quiet -c SHA256SUMS
  echo 'verified payload checksums'
}
compose(){
 local opts=(-f compose.yaml) k
 for k in worker1 worker2;do
  if compgen -G "$state/$k.*.pending" >/dev/null;then echo 'PENDING_REPLACEMENT' >&2;return 7;fi
  if [[ -f $state/$k.yaml ]];then
   [[ ! -L $state/$k.yaml && $(stat -c %u:%a "$state/$k.yaml") == "$(id -u):600" ]] || return 7
   opts+=(-f "$state/$k.yaml")
  fi
 done
 docker compose --env-file /dev/null -p "$project" "${opts[@]}" "$@"
}
image(){ awk -F '"' -v role="$1" '$2==role {print $4}' images.json; }
verify_images(){
  for role in server member im worker;do
    pin=$(image "$role");[[ $pin =~ ^sha256:[a-f0-9]{64}$ ]]
    [[ $(docker image inspect -f '{{.Id}} {{.Os}}/{{.Architecture}}' "$pin") == "$pin linux/amd64" ]]
  done
}
case ${1:-} in
 check) check;exit;;
 load) check;for role in server member im worker;do docker image load -i "images/$role.tar";done;verify_images;exit;;
 init)
  check;verify_images
  [[ ! -e $state && ! -L $state ]] || { echo 'existing state; refusing reinitialization' >&2;exit 4; }
  volumes=$(docker volume ls -q);containers=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
  [[ -z $containers ]] && ! grep -q "^${project}_" <<<"$volumes" || { echo 'existing deployment; restore keys' >&2;exit 4; }
  server=${DE_SERVER_PORT:-19771};member=${DE_MEMBER_PORT:-19772}
  for port in "$server" "$member";do [[ $port =~ ^[1-9][0-9]{3,4}$ ]] && ((port>=1024 && port<=65535)) || exit 5;done
  [[ $server != "$member" ]] || exit 5
  mkdir -p "$(dirname "$state")";mkdir -m 700 "$state"
  for field in DE_BOOTSTRAP_TOKEN DE_INTERNAL_TOKEN DE_IM_SIGNING_KEY;do
    value=$(openssl rand -hex 32);printf '%s=%s\n' "$field" "$value" >>"$state/credentials"
  done
  printf 'DE_SERVER_PORT=%s\nDE_MEMBER_PORT=%s\n' "$server" "$member" >>"$state/credentials"
  docker volume create --label "de.owner=$project" "$DE_WRAP_VOLUME" >/dev/null
  docker run --rm --pull never --network none --user 0 -v "$DE_WRAP_VOLUME:/secrets" --entrypoint python3 "$(image server)" -IB -c 'import os,secrets;os.umask(0o077);f=open("/secrets/de_slot_wrap","xb");f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno());os.fchown(f.fileno(),10001,10001);f.close()'
  echo "initialized $project; retain $state and $DE_WRAP_VOLUME";exit;;
 up|status|stop|admin) ;;
 *) echo 'usage: bash stack.sh check|load|init|up|status|admin|stop';exit 2;;
esac
[[ -f $state/credentials && ! -L $state/credentials && $(stat -c %u:%a "$state/credentials") == "$(id -u):600" ]] || exit 6
unset DE_SERVER_PORT DE_MEMBER_PORT DE_BOOTSTRAP_TOKEN DE_INTERNAL_TOKEN DE_IM_SIGNING_KEY DE_MODEL_URL DE_LOCAL_MODELS
while IFS='=' read -r key value;do
 case "$key" in
  DE_BOOTSTRAP_TOKEN|DE_INTERNAL_TOKEN|DE_IM_SIGNING_KEY) [[ $value =~ ^[0-9a-f]{64}$ ]] || exit 6;;
  DE_SERVER_PORT|DE_MEMBER_PORT) [[ $value =~ ^[1-9][0-9]{3,4}$ ]] || exit 6;;
  *) exit 6;;
 esac
 export "$key=$value"
done <"$state/credentials"
[[ $(docker volume inspect -f '{{index .Labels "de.owner"}}' "$DE_WRAP_VOLUME") == "$project" ]] || exit 6
case "$1" in
 up)
  check;verify_images
  docker run --rm --pull never --network none -v "$DE_WRAP_VOLUME:/secrets:ro" --entrypoint python3 "$(image server)" -IB -c 'import os;assert os.stat("/secrets/de_slot_wrap").st_size==32'
  compose up --pull never -d --wait --wait-timeout 150
  for role in im member server worker1 worker2;do
    key=$role;[[ $role != worker* ]] || key=worker
    [[ $(docker inspect -f '{{.Image}} {{.State.Health.Status}}' "$(compose ps -q "$role")") == "$(image "$key") healthy" ]]
  done
  echo "admin http://127.0.0.1:$DE_SERVER_PORT/ member http://127.0.0.1:$DE_MEMBER_PORT/";;
 admin)
  if [[ -t 0 ]];then read -r -s -p 'New administrator password: ' password;echo;printf '%s\n' "$password" | compose exec -T server python3 -IB /enterprise/login16.py
  else compose exec -T server python3 -IB /enterprise/login16.py;fi;;
 status) compose ps;;
 stop) compose stop;;
esac