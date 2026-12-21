#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
export DE_QA_NET=denodeqa-$(openssl rand -hex 8)
export DE_QA_IMAGE=$(docker image inspect weyai-de16-worker:recover26 --format '{{.Id}}')
export DE_QA_TARGET=$(docker image inspect weyai-de16-worker:kb27 --format '{{.Id}}')
export DE_QA_WRAP=$(mktemp -p /tmp "$DE_QA_NET.XXXXXXXX")
umask 077
openssl rand 32 > "$DE_QA_WRAP"
docker network create --internal "$DE_QA_NET" >/dev/null
cleanup(){
  local c v
  for c in $(docker ps -aq --filter "label=de.node=$DE_QA_NET" --filter label=de.tenant=isolated);do docker rm -fv "$c" >/dev/null;done
  for v in $(docker volume ls -q --filter "label=de.node=$DE_QA_NET" --filter label=de.tenant=isolated);do docker volume rm "$v" >/dev/null;done
  docker network rm "$DE_QA_NET" >/dev/null
  rm -f -- "$DE_QA_WRAP"
}
trap cleanup EXIT
./dist/node20/rc4volume.test -test.v -test.run '^TestReplacementStage$'