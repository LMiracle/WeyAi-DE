#!/bin/bash
# All writable targets and accounts are private to the enclosing SSH-release test namespace.
set -Eeuo pipefail
[[ $(stat -f -c %T /tmp/im) = tmpfs && $(ip -o link | wc -l) = 1 && $(hostname) = A-test-linux ]]
M=/tmp/im; pg=/usr/lib/postgresql/16/bin
mkdir -p "$M"/{pg,s,lib,home,test};chmod 755 "$M" "$M/test" "$M/lib";chmod 700 "$M"/{pg,s,home};chown postgres:postgres "$M"/{pg,s};chown nobody:nogroup "$M/home"
# Upstream dependency materializer reads only the frozen local cache; public code must be readable by the fixture IM user.
umask 022
python3 -IB qa/spikes/t03-im-bridge/materialize.py "$M/test" "$M/lib"
install -m755 /root/.nvm/versions/node/v24.14.1/bin/node "$M/node"
install -m644 "$M/host.fixture" "$M/test/host.ts"
aspg=(setpriv --reuid=postgres --regid=postgres --clear-groups)
PW=$(openssl rand -hex 32);(umask 077;printf '%s\n' "$PW" > "$M/pgpass");chown postgres:postgres "$M/pgpass"
cd "$M"; HOME="$M/pg" "${aspg[@]}" "$pg/initdb" -D "$M/pg" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$M/pgpass" --encoding=UTF8 --no-locale </dev/null
HOME="$M/pg" "${aspg[@]}" "$pg/pg_ctl" -w -t 15 -D "$M/pg" -l "$M/pg/log" -o "-k '$M/s' -h 127.0.0.1 -p 35432" start </dev/null
HOME="$M/pg" "${aspg[@]}" "$pg/createdb" -w -h "$M/s" -p 35432 t03_test </dev/null
export LD_LIBRARY_PATH="$M/lib/usr/lib/x86_64-linux-gnu"
cd "$M/home";setpriv --reuid=nobody --regid=nogroup --clear-groups "$M/lib/usr/bin/redis-server" --bind 127.0.0.1 --port 36379 --daemonize yes --dir "$M/home" --save '' --appendonly no --logfile "$M/home/redis.log" </dev/null
[[ $("$M/lib/usr/bin/redis-cli" -p 36379 ping) = PONG ]]
export DATABASE_URL="postgresql://postgres:${PW}@127.0.0.1:35432/t03_test" REDIS_URL=redis://127.0.0.1:36379 AGENT_RUNTIME_SECRET="$(openssl rand -hex 40)" OPENAI_API_KEY=NONCREDENTIAL-LOOPBACK OPENAI_BASE_URL=http://127.0.0.1:9/v1 DOTENV_CONFIG_PATH=/dev/null AWS_EC2_METADATA_DISABLED=true NODE_ENV=test HOME="$M/home" TMPDIR="$M/home"
cd "$M/test";exec setpriv --reuid=nobody --regid=nogroup --clear-groups "$M/node" --import tsx host.ts "$1"
