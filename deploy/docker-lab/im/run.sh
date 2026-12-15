#!/bin/bash
# Only the launcher starts as root to provision owned mounts and drop UID.
set -Eeuo pipefail
umask 077
export PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8
pg=/usr/lib/postgresql/16/bin
install -d -m 0755 /state /run
install -d -o 11001 -g 11001 -m 0700 /state/pg /state/redis /state/app /run/im
# The relay only needs connect permission, not directory write permission.
install -d -o 11001 -g 11001 -m 0755 /imwire
as_im=(setpriv --reuid=11001 --regid=11001 --clear-groups --no-new-privs)
pg_pid= redis_pid= app_pid=
stop() {
  trap - EXIT TERM INT
  if [[ $app_pid ]]; then kill -TERM "$app_pid" 2>/dev/null || :; fi
  if [[ $redis_pid ]]; then kill -TERM "$redis_pid" 2>/dev/null || :; fi
  if [[ $pg_pid ]]; then kill -INT "$pg_pid" 2>/dev/null || :; fi
  wait || :
}
trap 'stop; exit 0' TERM INT
trap stop EXIT
export HOME=/state/app
if [[ ! -s /state/pg/PG_VERSION ]]; then
  "${as_im[@]}" "$pg/initdb" -D /state/pg -U im --auth-local=peer --auth-host=scram-sha-256 --encoding=UTF8 --no-locale
fi
"${as_im[@]}" "$pg/postgres" -D /state/pg -k /run/im -h '' -c unix_socket_permissions=0700 & pg_pid=$!
"${as_im[@]}" redis-server --bind 127.0.0.1 --port 0 --unixsocket /run/im/redis.sock --unixsocketperm 700 \
  --protected-mode yes --dir /state/redis --appendonly yes --daemonize no --loglevel warning & redis_pid=$!
ready=0
for ((i=0; i<100; i++)); do
  kill -0 "$pg_pid" "$redis_pid" || exit 1
  if "${as_im[@]}" "$pg/pg_isready" -q -h /run/im -d postgres && [[ $("${as_im[@]}" redis-cli -s /run/im/redis.sock ping 2>/dev/null) = PONG ]]; then
    ready=1; break
  fi
  sleep .2
done
(( ready )) || { printf '%s\n' 'IM dependencies not ready' >&2; exit 1; }
if [[ $("${as_im[@]}" "$pg/psql" -XAt -h /run/im -U im -d postgres -c "SELECT 1 FROM pg_database WHERE datname='im_test'") != 1 ]]; then
  "${as_im[@]}" "$pg/psql" -X -h /run/im -U im -d postgres -v ON_ERROR_STOP=1 -c 'CREATE DATABASE im_test'
fi
cd /app
# Clear ambient env: no provider credentials, proxies or dotenv. The offline
# placeholder exists only because upstream's env loader requires a value.
"${as_im[@]}" env -i PATH=/usr/bin:/bin HOME=/state/app TMPDIR=/tmp LANG=C.UTF-8 NODE_ENV=test \
  DOTENV_CONFIG_PATH=/dev/null AWS_EC2_METADATA_DISABLED=true \
  OPENAI_API_KEY=NO-CREDENTIAL-LOCAL-ONLY OPENAI_BASE_URL=http://127.0.0.1:9/v1 \
  DATABASE_URL='postgresql://im@localhost/im_test?host=%2Frun%2Fim' REDIS_URL=/run/im/redis.sock \
  node --import tsx /app/lab-host.ts & app_pid=$!
set +e
wait -n "$pg_pid" "$redis_pid" "$app_pid"
status=$?
(( status )) || status=1
exit "$status"
