#!/bin/bash
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
cd /var/lib/weyai-bootstrap44/payload
exec 9>../lock;flock -n 9 || exit 44
sha256sum -c --quiet ../prepared
sha256sum -c --quiet SHA256SUMS
root=/data/weyai-de
[ ! -L /data ] && [ ! -e "$root" ] && [ ! -L "$root" ] || exit 44
mkdir -p /data;mkdir -m700 "$root";mkdir -m700 "$root"/{state,bin,control,edge}
install -m755 de-node "$root/bin/de-node-rc4"
install -m644 control.crt "$root/control/ca";install -m644 edge.crt "$root/edge/ca"
install -m644 relay.py "$root/relay.py";install -m600 .env compose.yaml pin-server pin-worker "$root/"
cd "$root"
cat >state/invite
python3 -IB - <<'PY'
import base64,secrets,json,pathlib
from pathlib import Path
invite=json.loads(Path('state/invite').read_bytes());assert set(invite)=={'tenantId','nodeId','token'}
policy=dict(network='derc41live_managed',socket='/var/run/docker.sock',slotWrapPath='/node-keys/de_slot_wrap',imageId=Path('pin-worker').read_text().strip(),nanoCPUs=1000000000,memory=1073741824,pidsLimit=256,env=dict(DE_INTERNAL_TOKEN=secrets.token_hex(32),DE_IM_URL='https://edge:8443',DE_IM_CA_B64=base64.b64encode(Path('edge/ca').read_bytes()).decode(),DE_LOCAL_MODELS='qwen2.5:1.5b',DE_MODEL_URL='http://host.docker.internal:11434',DE_WEYTOKEN_URL='https://api.weytoken.com/v1'))
Path('state/policy').write_text(json.dumps(policy));Path('node-id').write_text(invite['nodeId'])
PY
[ -z "$(docker volume ls -q --filter name=^derc41live_nodewrap$)" ] || exit 44
docker volume create --label de.owner=derc41live derc41live_nodewrap >/dev/null
docker run --rm --pull never --network none --user 0 -v derc41live_nodewrap:/keys --entrypoint python3 "$(cat pin-server)" -IB -c 'import os,secrets;os.umask(0o077);f=open("/keys/de_slot_wrap","xb");f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno());os.fchown(f.fileno(),10001,10001);f.close()'
docker compose up --pull never -d --wait --wait-timeout 60 relay
docker run --rm -i --pull never --network derc41live_managed -v "$root/edge/ca:/ca:ro" --entrypoint python3 "$(cat pin-worker)" -IB - <<'PY'
import ssl,http.client as h
for host,port,path in [('edge',8443,'/runtime-renew'),('api.weytoken.com',443,'/v1/models'),('kb.weytoken.com',443,'/agent/v1/me')]:
 c=h.HTTPSConnection(host,port,context=ssl.create_default_context(cafile='/ca' if port==8443 else None),timeout=12);c.request('POST' if port==8443 else 'GET',path);assert c.getresponse().status==401
PY
docker compose up --pull never -d --no-deps node
