# Runs ONLY in the fresh WSL mount/pid/net namespace created by run-t02.py.
set -eu
PROJECT=$(pwd); E=$PROJECT/qa/evidence/m0-im; C=$PROJECT/de-im/.t02-cache; M=$C/ns-mount
[ -f "$E/source-receipt.json" ] && [ "$(cat /proc/sys/kernel/hostname | wc -l)" = 1 ]; test "$$" = 1
ip link set lo up; test "$(ip -o link show | wc -l)" = 1; test -z "$(ip route show)"; printf 'CHECK isolated_network=lo_only default_route=none\n'
mount -t tmpfs -o size=1152m,nodev,nosuid tmpfs "$M"; chmod 755 "$M"; mkdir "$M/lib" "$M/test" "$M/pg" "$M/unix" "$M/home"; chown postgres "$M/pg" "$M/unix"; chmod 700 "$M/pg" "$M/unix"; chown nobody "$M/home"; chmod 700 "$M/home"
cp /root/.nvm/versions/node/v24.14.1/bin/node "$M/node"; cp -R "$C/runtime/." "$M/test/"; cp de-im/t02-host.ts de-im/t02-http.mjs de-im/t02-device.mjs "$M/test/";
python3 de-im/materialize.py "$M/test" "$M/lib"; "$M/node" --version; P=/usr/lib/postgresql/16/bin; "$P/postgres" --version
export LD_LIBRARY_PATH="$M/lib/usr/lib/x86_64-linux-gnu"; R=$M/lib/usr/bin; "$R/redis-server" --version
# Trusted Unix socket is in a private directory; TCP requires an ephemeral SCRAM secret even inside the private namespace.
PW=$(openssl rand -hex 36); printf '%s\n' "$PW" >"$M/pg-pass"; chown postgres "$M/pg-pass"; chmod 600 "$M/pg-pass"
runuser -u postgres -- "$P/initdb" -D "$M/pg" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$M/pg-pass" --encoding=UTF8 --no-locale >/dev/null
# No other process can enter via these TCP ports: only lo exists in this namespace. Socket is private.
runuser -u postgres -- "$P/pg_ctl" -w -D "$M/pg" -l "$M/pg/pg.log" -o "-k '$M/unix' -h 127.0.0.1 -p 35432" start >/dev/null
runuser -u postgres -- "$P/createdb" -h "$M/unix" -p 35432 t02_test
cd "$M/home"; runuser -u nobody -- "$R/redis-server" --bind 127.0.0.1 --port 36379 --daemonize yes --pidfile "$M/home/redis.pid" --dir "$M/home" --save '' --appendonly no --logfile "$M/home/redis.log"; test "$("$R/redis-cli" -p 36379 ping)" = PONG
# Fixed upstream checks only presence. This random nonce is not a provider credential; no model endpoint is started.
export OPENAI_API_KEY=$(openssl rand -hex 32) OPENAI_BASE_URL=http://127.0.0.1:9/v1
export DATABASE_URL="postgresql://postgres:$PW@127.0.0.1:35432/t02_test" REDIS_URL=redis://127.0.0.1:36379 AGENT_RUNTIME_SECRET=$(openssl rand -hex 40) NODE_ENV=test; export HOME="$M/home" TMPDIR="$M/home"; cd "$M/test"; date -u +%FT%TZ
set +e
runuser -u nobody -- "$M/node" --import tsx --test --test-name-pattern='runtime: /context enforces tenant and conversation membership' server/src/__integration__/runtime-server.test.ts >"$M/upstream.log" 2>&1; u=$?
printf 'CHECK upstream_exit=%d\n' "$u"; python3 "$PROJECT/de-im/safe-output.py" "$M/upstream.log"
# The upstream test leaves fixture rows. Recreate ONLY our own dedicated DB, inside the same process/network namespace.
runuser -u postgres -- "$P/dropdb" -h "$M/unix" -p 35432 t02_test && runuser -u postgres -- "$P/createdb" -h "$M/unix" -p 35432 t02_test || exit 7
runuser -u nobody -- "$M/node" --import tsx t02-host.ts >"$M/custom.log" 2>&1; h=$?; printf 'CHECK http_exit=%d\n' "$h"; python3 "$PROJECT/de-im/safe-output.py" "$M/custom.log"
runuser -u postgres -- "$P/psql" -X -v ON_ERROR_STOP=1 -h "$M/unix" -p 35432 -d t02_test -tA -f "$PROJECT/de-im/readback.sql" >"$M/read.log" 2>&1; d=$?; printf 'CHECK sql_exit=%d\n' "$d"; python3 "$PROJECT/de-im/safe-output.py" "$M/read.log"
runuser -u postgres -- "$P/pg_ctl" -w -D "$M/pg" stop >/dev/null; "$R/redis-cli" -p 36379 shutdown nosave; test "$u" = 0 && test "$h" = 0 && test "$d" = 0
