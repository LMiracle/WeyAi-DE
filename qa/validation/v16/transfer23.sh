#!/usr/bin/env bash
set -euo pipefail
export MSYS_NO_PATHCONV=1
image=${1:-weyai-de16-im:transfer23}
cid=$(docker run --pull never -d --network none --tmpfs /state:rw,size=512m --tmpfs /run:rw -e DE_TRANSFER_KEY=test-transfer-0123456789abcdef0123456789abcdef -e DE_INTERNAL_TOKEN=test-internal -e DE_IM_SIGNING_KEY=test-0123456789abcdef0123456789abcdef "$image")
trap 'docker rm -fv "$cid" >/dev/null' EXIT
docker exec "$cid" node -e '(async()=>{for(let i=0;i<120;i++){if(await fetch("http://127.0.0.1:8080/health").then(r=>r.ok,()=>false))return;await new Promise(r=>setTimeout(r,500))}process.exit(1)})()' || { docker logs "$cid"; exit 1; }
docker exec -i "$cid" node --input-type=module < "$(dirname "$0")/transfer23.mjs"