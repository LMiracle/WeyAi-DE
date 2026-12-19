#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
export DE_QA_NET=denodeqa-$(openssl rand -hex 8)
export DE_QA_IMAGE=$(docker image inspect weyai-de16-worker:transfer23 --format '{{.Id}}')
export DE_QA_WRAP=$(mktemp -p /tmp "$DE_QA_NET.XXXXXXXX")
umask 077
openssl rand 32 > "$DE_QA_WRAP"
docker network create --internal "$DE_QA_NET" >/dev/null
cleanup(){
  local c v node
  for node in "$DE_QA_NET" "$DE_QA_NET-target";do
  for c in $(docker ps -aq --filter "label=de.node=$node" --filter label=de.tenant=isolated);do docker rm -fv "$c" >/dev/null;done
  for v in $(docker volume ls -q --filter "label=de.node=$node" --filter label=de.tenant=isolated);do docker volume rm "$v" >/dev/null;done
  done
  docker network rm "$DE_QA_NET" >/dev/null
  rm -f -- "$DE_QA_WRAP"
}
trap cleanup EXIT
./dist/node20/trans.test -test.v -test.run '^TestLocalMigration$'