#!/usr/bin/env bash
set -euo pipefail
export MSYS_NO_PATHCONV=1
cid=$(docker run --pull never -d --network none --tmpfs /state:rw,size=512m --tmpfs /run:rw -e DE_INTERNAL_TOKEN=test-internal -e DE_IM_SIGNING_KEY=test-0123456789abcdef0123456789abcdef weyai-de16-im:large20)
trap 'docker rm -fv "$cid" >/dev/null' EXIT
docker exec "$cid" node -e '(async()=>{for(let i=0;i<120;i++){if(await fetch("http://127.0.0.1:8080/health").then(r=>r.ok,()=>false))return;await new Promise(r=>setTimeout(r,500))}process.exit(1)})()'
root=$(git rev-parse --show-toplevel)
docker run --rm --network container:"$cid" --tmpfs /tmp:rw,noexec,nosuid,nodev,size=256m,mode=1777 -v "$root/dist/office20:/app/dist/office20:ro" -v "$root/qa/validation/v16:/app/qa/validation/v16:ro" --entrypoint python3 weyai-de16-worker:large20 -B /app/qa/validation/v16/office_wire20.py
