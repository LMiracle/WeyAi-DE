#!/usr/bin/env bash
# Starts the approved beta.3 candidate on a cold-restored isolated copy, never in place.
set -euo pipefail
umask 077
project=${DE_PROJECT:?specify restored project}
[[ $project =~ ^debeta2[a-z0-9]{2,24}$ ]] || exit 2
sha256sum --quiet -c SHA256SUMS
release=$(sha256sum SHA256SUMS | cut -d' ' -f1)
source "$(dirname "$0")/compat.sh"
export DE_WRAP_VOLUME=${project}_wrap COMPOSE_DISABLE_ENV_FILE=1
state=$HOME/.local/state/weyai-de/$project
[[ -f $state/credentials && ! -L $state/credentials && $(stat -c %u:%a "$state/credentials") == "$(id -u):600" ]] || exit 3
marker=$(docker volume inspect -f '{{index .Labels "de.restore"}}' "$DE_WRAP_VOLUME")
[[ $marker =~ ^[a-f0-9]{32}$ ]] || exit 4
for role in server worker1 worker2 im wrap;do
 [[ $(docker volume inspect -f '{{index .Labels "de.restore"}}' "${project}_$role") == "$marker" ]] || exit 4
 active=$(docker ps -q --filter volume="${project}_$role");[[ -z $active ]] || exit 4
done
for role in server worker member im;do
 pin=$(pin23 "$role");[[ $(docker image inspect -f '{{.Id}}' "$pin") == "$pin" ]] || exit 5
done
unset DE_MODEL_URL DE_LOCAL_MODELS DE_BOOTSTRAP_TOKEN DE_INTERNAL_TOKEN DE_IM_SIGNING_KEY DE_SERVER_PORT DE_MEMBER_PORT
while IFS='=' read -r key value;do
 case "$key" in
  DE_BOOTSTRAP_TOKEN|DE_INTERNAL_TOKEN|DE_IM_SIGNING_KEY) [[ $value =~ ^[0-9a-f]{64}$ ]] || exit 6;;
  DE_SERVER_PORT|DE_MEMBER_PORT) [[ $value =~ ^[1-9][0-9]{3,4}$ ]] || exit 6;;
  *) exit 6;;
 esac
 export "$key=$value"
done <"$state/credentials"
: "${DE_SERVER_PORT:?}" "${DE_MEMBER_PORT:?}"
compose(){
 printf 'services:\n  server: {image: "%s"}\n  worker1: {image: "%s"}\n  worker2: {image: "%s"}\n' "$server23" "$worker23" "$worker23" | docker compose --env-file /dev/null -p "$project" -f compose.yaml -f - "$@"
}
compose up --pull never -d --wait --wait-timeout 150
for role in server worker1 worker2 im member;do
 [[ $(docker inspect -f '{{.Image}} {{.State.Health.Status}}' "$(compose ps -q "$role")") == "$(pin23 "$role") healthy" ]] || exit 7
done
echo 'PASS candidate image IDs and health'
