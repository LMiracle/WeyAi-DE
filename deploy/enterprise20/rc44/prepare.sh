#!/bin/bash
# Fixed receiver. SSH stdin is an approved archive, never a command.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
[ "$(uname -sm)" = 'Linux x86_64' ] && [ -f /etc/os-release ] && command -v python3 >/dev/null || exit 41
. /etc/os-release
[ "$ID" = ubuntu ] && [ "$VERSION_ID" = 24.04 ] || exit 41
root=/data/weyai-de
[ ! -L /data ] && [ ! -e "$root" ] && [ ! -L "$root" ] && [ ! -e /usr/local/bin/de-node ] || exit 44
install -d -m 700 /var/lib/weyai-bootstrap44
cd /var/lib/weyai-bootstrap44
exec 9>lock;flock -n 9 || exit 44
[ ! -f prepared ] || exit 44
mkdir -p payload;cd payload
tar --no-same-owner -xf -
sha256sum -c --quiet SHA256SUMS
control=$(python3 -IB -c 'import ipaddress,json;print(ipaddress.IPv4Address(json.load(open("release.json"))["control"]))')
python3 -IB - "$control" <<'PY' || exit 43
import http.client as h,ssl,sys
for port,cert,path,code in [(9443,'control.crt','/node/register',400),(8443,'edge.crt','/runtime-renew',401)]:
 c=h.HTTPSConnection(sys.argv[1],port,context=ssl.create_default_context(cafile=cert),timeout=8)
 c.request('POST',path,b'{}',{'Content-Type':'application/json'});r=c.getresponse()
 if r.status!=code:raise SystemExit(1)
PY
packages=()
if ! command -v docker >/dev/null;then packages+=(docker.io);fi
if ! docker compose version >/dev/null 2>&1;then packages+=(docker-compose-v2);fi
if [ ${#packages[@]} -gt 0 ];then
 apt-get update -qq || exit 42
 apt-get -s --no-remove --no-upgrade --no-install-recommends install "${packages[@]}" | grep '^0 upgraded, .* 0 to remove' >/dev/null || exit 42
 apt-get install --no-upgrade --no-remove --no-install-recommends -y "${packages[@]}" || exit 42
 if [[ " ${packages[*]} " = *' docker.io '* ]];then systemctl enable --now docker;fi
fi
docker info >/dev/null && docker compose version >/dev/null || exit 42
[ -z "$(docker ps -aq --filter label=de.node)" ] && [ -z "$(docker ps -aq --filter label=com.docker.compose.project=weyai-de)" ] || exit 44
[ -z "$(docker network ls -q --filter name=^derc41live_managed$)" ] && [ -z "$(docker volume ls -q --filter name=^derc41live_nodewrap$)" ] || exit 44
for role in server worker;do
 pin=$(python3 -IB -c 'import sys,json,re;p=json.load(open("release.json"))[sys.argv[1]];assert re.fullmatch("sha256:[a-f0-9]{64}",p);print(p)' "$role")
 if ! docker image inspect "$pin" >/dev/null 2>&1;then docker image load -qi "$role.tar.gz";fi
 [ "$(docker image inspect -f '{{.Id}} {{.Os}}/{{.Architecture}}' "$pin")" = "$pin linux/amd64" ] || exit 41
 printf '%s' "$pin" >"pin-$role"
done
python3 -IB - "$control" <<'PY'
import socket,ipaddress,sys,json,platform,os,re
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.connect((sys.argv[1],9443))
values=dict(CONTROL_IP=sys.argv[1],DE_HOST_IP=s.getsockname()[0],DE_HOST_NAME=socket.gethostname(),DE_HOST_OS='Ubuntu-24.04')
for k,domain in [('API_IP','api.weytoken.com'),('KB_IP','kb.weytoken.com')]:
 addr=ipaddress.ip_address(socket.gethostbyname(domain));assert addr.is_global;values[k]=str(addr)
with open('.env','w') as f:
 for k,v in values.items():
  assert re.fullmatch('[a-zA-Z0-9_.-]{1,128}',v);print(k+'='+v,file=f)
PY
docker compose -p weyai-de config -q
sha256sum release.json >../prepared
