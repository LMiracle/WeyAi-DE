#!/usr/bin/env bash
# Isolated offline rehearsal only. No image pulls or destructive teardown.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
project=${DE_PROJECT:-derc451local}
[[ $project =~ ^derc4[a-z0-9]{2,24}$ ]] || exit 2
export DE_WRAP_VOLUME=${project}_wrap COMPOSE_DISABLE_ENV_FILE=1
state=${HOME:?}/.local/state/weyai-de/$project
check(){
  [[ $(uname -m) == x86_64 && $(docker info -f '{{.OSType}}') == linux ]] || exit 3
  docker compose version >/dev/null
  sha256sum --quiet -c SHA256SUMS
  echo 'verified payload checksums'
}
unset COMPOSE_PROFILES COMPOSE_FILE DE_SLOTS
opts=(-f compose.yaml)
compose(){ docker compose --env-file /dev/null -p "$project" "${opts[@]}" "$@"; }
setup_node(){
  mkdir -m 700 "$state/control" "$state/edge"
  for role in control edge; do
    dns=edge;[[ $role != control ]] || dns=server
    openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=$dns" -addext "subjectAltName=DNS:$dns,IP:127.0.0.1" -keyout "$state/$role/key" -out "$state/$role/ca" 2>/dev/null
  done
  openssl rand 32 >"$state/control/task-key"
  mkdir -m 755 "$state/control/recipients"
  # Private directories mounted read-only for the service UID only.
  docker run --rm --pull never --network none --user 0 -v "$state/control:/control" -v "$state/edge:/edge" --entrypoint python3 "$(image server)" -IB -c 'import os
for folder in ("/control","/edge"):
 for name in os.listdir(folder):os.chown(folder+"/"+name,10001,10001)
 os.chmod(folder,0o711);os.chmod(folder+"/ca",0o644)'
  docker volume create --label "de.owner=$project" "${project}_nodewrap" >/dev/null
  docker run --rm --pull never --network none --user 0 -v "${project}_nodewrap:/keys" --entrypoint python3 "$(image server)" -IB -c 'import os,secrets;os.umask(0o077);f=open("/keys/de_slot_wrap","xb");f.write(secrets.token_bytes(32));f.close();os.chown("/keys/de_slot_wrap",10001,10001);os.chmod("/keys/de_slot_wrap",0o600)'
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
  mode=${2:-fixed};[[ $mode =~ ^(fixed|dynamic|mixed)$ ]] || exit 2
  check;verify_images
  [[ ! -e $state && ! -L $state ]] || { echo 'existing state; refusing reinitialization' >&2;exit 4; }
  volumes=$(docker volume ls -q);containers=$(docker ps -aq --filter "label=com.docker.compose.project=$project")
  [[ -z $containers ]] && ! grep -q "^${project}_" <<<"$volumes" || { echo 'existing deployment; restore keys' >&2;exit 4; }
  server=${DE_SERVER_PORT:-19771};member=${DE_MEMBER_PORT:-19772}
  for port in "$server" "$member";do [[ $port =~ ^[1-9][0-9]{3,4}$ ]] && ((port>=1024 && port<=65535)) || exit 5;done
  [[ $server != "$member" ]] || exit 5
  if [[ $mode != fixed ]];then
    # umask 077 after unzip prevents the non-root control service reading its immutable store.
    [[ -d store && ! -L store && ! -L store/index.json ]] || exit 6
    mapfile -t archives < <(awk '$2 ~ /^store\/[a-f0-9]+\.tar\.gz$/ {print $2}' SHA256SUMS)
    [[ ${#archives[@]} == 1 && ! -L ${archives[0]} ]] || exit 6
    chmod 755 store;chmod 644 store/index.json "${archives[0]}"
    docker run --rm --network none --pull never -v "$PWD/store:/store:ro" --entrypoint python3 "$(image server)" -IB -c '
import sys,json,hashlib,pathlib
root=pathlib.Path("/store");record=json.loads((root/"index.json").read_bytes())[sys.argv[1]]
p=root/(record["sha256"]+".tar.gz");h=hashlib.sha256()
with p.open("rb") as f:
 for block in iter(lambda:f.read(1048576),b""):h.update(block)
if p.stat().st_size!=record["size"] or h.hexdigest()!=record["sha256"]:raise SystemExit(6)
print("PASS service UID release store digest")' "$(image candidate)"
  fi
  mkdir -p "$(dirname "$state")";mkdir -m 700 "$state"
  for field in DE_BOOTSTRAP_TOKEN DE_INTERNAL_TOKEN DE_IM_SIGNING_KEY;do
    value=$(openssl rand -hex 32);printf '%s=%s\n' "$field" "$value" >>"$state/credentials"
  done
  printf 'DE_SERVER_PORT=%s\nDE_MEMBER_PORT=%s\n' "$server" "$member" >>"$state/credentials"
  docker volume create --label "de.owner=$project" "$DE_WRAP_VOLUME" >/dev/null
  docker run --rm --pull never --network none --user 0 -v "$DE_WRAP_VOLUME:/secrets" --entrypoint python3 "$(image server)" -IB -c 'import os,secrets;os.umask(0o077);f=open("/secrets/de_slot_wrap","xb");f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno());os.fchown(f.fileno(),10001,10001);f.close()'
  if [[ $mode != fixed ]];then setup_node;fi
  printf '%s\n' "$mode" >"$state/mode"
  echo "initialized $project; retain $state and $DE_WRAP_VOLUME";exit;;
 up|status|stop|admin|enroll) ;;
 *) echo 'usage: bash stack.sh check|load|init [fixed|dynamic|mixed]|up|status|admin|enroll|stop';exit 2;;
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
mode=$(cat "$state/mode");[[ $mode =~ ^(fixed|dynamic|mixed)$ ]]||exit 6
roles=(im server member);scheme=http
if [[ $mode != dynamic ]];then
  opts+=(--profile fixed);roles+=(worker1 worker2);export DE_SLOTS=http://worker1:8080,http://worker2:8080
fi
if [[ $mode != fixed ]];then
  check;scheme=https;opts+=(-f managed.yaml)
  export DE_NODE_HOME=$state DE_NODE_BIN=$PWD/bin DE_NODE_NETWORK=${project}_managed DE_NODE_WRAP_VOLUME=${project}_nodewrap
  [[ $(docker volume inspect -f '{{index .Labels "de.owner"}}' "$DE_NODE_WRAP_VOLUME") == "$project" ]] || exit 6
  export DE_NODE_WRAP_DIR=/node-keys
fi
if [[ -f $state/node-id ]];then
  id=$(cat "$state/node-id");[[ $mode != fixed && $id =~ ^[a-f0-9]{32}$ ]] || exit 6
  if [[ $1 != up ]];then opts+=(--profile managed);fi
fi
exec 9>"$state/operation.lock";flock -n 9 || { echo 'Deployment operation busy' >&2;exit 7; }
# Only containers owned by this registered node, with the original volume and network.
worker_ok(){
  local c=$1 sig
  [[ $c =~ ^[a-f0-9]{64}$ ]] || return 1
  sig=$(docker inspect -f '{{.Image}} {{index .Config.Labels "de.managed"}} {{index .Config.Labels "de.node"}} {{.HostConfig.NetworkMode}} {{.HostConfig.RestartPolicy.Name}} {{range .Mounts}}{{if eq .Destination "/run/secrets"}}{{.Name}}:{{.RW}}{{end}}{{end}}' "$c") || return 1
  local pin=${sig%% *}
  [[ $pin == "$(image worker)" || $pin == "$(image candidate)" ]] || return 1
  [[ $sig == "$pin de-node $id $DE_NODE_NETWORK unless-stopped $DE_NODE_WRAP_VOLUME:false" ]] || return 1
  local name vol
  name=$(docker inspect -f '{{.Name}}' "$c");vol=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$c")
  [[ $name =~ ^/de-client-[0-9a-f]{40}(-v-[0-9a-f]{32})?$ && $vol == "${name#/}-data" && $(docker volume inspect -f '{{index .Labels "de.node"}}' "$vol") == "$id" ]]
}
resume_workers(){
  [[ -f $state/restart.ids ]] || return 0
  local c i
  while read -r c;do
    [[ -n $c ]] || continue
    worker_ok "$c" || { echo 'Worker identity drift; refusing start' >&2;return 7; }
    case $(docker inspect -f '{{.State.Status}}' "$c") in
      exited) docker start "$c" >/dev/null;;
      running) ;;
      *) return 7;;
    esac
    for ((i=0;i<60;i++));do
      [[ $(docker inspect -f '{{.State.Health.Status}}' "$c") != healthy ]] || break
      sleep 1
    done
    ((i<60)) || return 7
  done <"$state/restart.ids"
  mv -f "$state/restart.ids" "$state/last-start.ids"
}
stop_workers(){
  local c live
  compose stop node
  live=$(docker ps -q --no-trunc --filter "label=de.node=$id")
  for c in $live;do worker_ok "$c" || { echo 'Unverified managed container; stop aborted' >&2;return 7; };done
  # Journal before the first stop; an interrupted stop must not forget earlier workers.
  { if [[ -f $state/restart.ids ]];then cat "$state/restart.ids";fi;printf '%s\n' "$live"; } | sort -u >"$state/restart.next"
  mv -f "$state/restart.next" "$state/restart.ids"
  for c in $live;do docker stop -t 60 "$c" >/dev/null;done
  live=$(docker ps -q --filter "label=de.node=$id");[[ -z $live ]] || return 7
}
case "$1" in
 up)
  check;verify_images
  docker run --rm --pull never --network none -v "$DE_WRAP_VOLUME:/secrets:ro" --entrypoint python3 "$(image server)" -IB -c 'import os;assert os.stat("/secrets/de_slot_wrap").st_size==32'
  if [[ $mode != fixed ]];then chmod 755 bin/{runtime-edge,de-node-rc51};fi
  compose up --pull never -d --wait --wait-timeout 150
  for role in "${roles[@]}";do
    key=$role;[[ $role != worker* ]] || key=worker
    [[ $(docker inspect -f '{{.Image}} {{.State.Health.Status}}' "$(compose ps -q "$role")") == "$(image "$key") healthy" ]]
  done
  if [[ -f $state/node-id ]];then
    resume_workers
    opts+=(--profile managed)
    compose up --pull never --no-deps -d node
    [[ $(docker inspect -f '{{.State.Running}}' "$(compose ps -q node)") == true ]]
  fi
  echo "mode=$mode admin $scheme://127.0.0.1:$DE_SERVER_PORT/ member http://127.0.0.1:$DE_MEMBER_PORT/";;
 admin)
  if [[ -t 0 ]];then read -r -s -p 'New administrator password: ' password;echo;printf '%s\n' "$password" | compose exec -T server python3 -IB /enterprise/login16.py
  else compose exec -T server python3 -IB /enterprise/login16.py;fi;;
 enroll)
  [[ $mode != fixed && ! -e $state/node-id && ! -L $state/node-id ]] || exit 6
  opts+=(--profile managed)
  compose up --pull never --no-deps --no-start node
  vol=${project}_node-state
  [[ $(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' "$vol") == "$project" ]] || exit 6
  node=$(docker run --rm --pull never -i --network none --user 0 -v "$vol:/state" -v "$state/edge/ca:/ca:ro" --entrypoint python3 "$(image server)" -IB -c 'import sys,json,os,re,base64,secrets
invite=json.loads(sys.stdin.buffer.read(4097));assert set(invite)=={"tenantId","nodeId","token"}
assert all(re.fullmatch("[0-9a-f]{32}",invite[k]) for k in ("tenantId","nodeId")) and re.fullmatch("[A-Za-z0-9_-]{43}",invite["token"])
assert not os.listdir("/state");os.umask(0o077);os.chmod("/state",0o700)
policy=dict(network=sys.argv[1],imageId=sys.argv[2],socket="/var/run/docker.sock",slotWrapPath=sys.argv[3]+"/de_slot_wrap",env=dict(DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_IM_URL="https://edge:8443",DE_IM_CA_B64=base64.b64encode(open("/ca","rb").read()).decode(),DE_MODEL_URL="http://host.docker.internal:11434",DE_LOCAL_MODELS="qwen2.5:1.5b"),nanoCPUs=1000000000,memory=1073741824,pidsLimit=256)
for k,v in [("policy",policy),("invite",invite)]:
 with open("/state/"+k,"x") as f:json.dump(v,f)
print(invite["nodeId"])' "$DE_NODE_NETWORK" "$(image worker)" "$DE_NODE_WRAP_DIR")
  [[ $node =~ ^[0-9a-f]{32}$ ]];printf '%s\n' "$node" >"$state/node-id"
  # Derive only the public recipient inside the private volume. No secret reaches the server.
  public=$(printf '{}' | docker run --rm -i --pull never --network none -v "$DE_NODE_WRAP_VOLUME:/run/secrets:ro" --entrypoint node "$(image server)" /enterprise/grant16.mjs public)
  [[ $public =~ ^[0-9a-f]{64}$ ]] || exit 6
  (set -C; printf '%s' "$public" >"$state/control/recipients/$node.pub")
  chmod 644 "$state/control/recipients/$node.pub"
  compose start node
  echo 'Node started; confirm online status in DE-Server';;
 status)
  compose ps
  if [[ -f $state/node-id ]];then docker ps -a --filter "label=de.node=$id" --format '{{.Names}} {{.Status}}';fi;;
 stop)
  if [[ -f $state/node-id ]];then stop_workers;fi
  compose stop;;
esac