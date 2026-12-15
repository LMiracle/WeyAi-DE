# Private integration fixture; cwd is the project. Only its own temporary mount is written.
set -Eeuo pipefail
exec 3>&1 1>/dev/null 2>/dev/null
stage=namespace; trap 'printf "ERR %s\n" "$stage" >&3' ERR
[[ $$ = 1 && $1 =~ ^[0-9a-f]{16}$ ]]; project=$PWD; src=$project/qa/validation/group-review; M=$src/ns-$1; [[ -d $M && ! -L $M ]]
ip link set lo up; [[ $(ip -o link show | wc -l) = 1 && -z $(ip -4 route show) && -z $(ip -6 route show default) ]]
mount -t tmpfs -o size=1152m,nosuid,nodev tmpfs "$M"; chmod 755 "$M"; mkdir "$M"/{test,lib,home,pg,socket,admin}; chown nobody:nogroup "$M/home"; chown postgres:postgres "$M/pg" "$M/socket"; chmod 700 "$M"/{home,pg,socket,admin}
export HOME="$M/admin" TMPDIR="$M/admin" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0
stage=cache; python3 -I -B "$project/qa/spikes/t03-im-bridge/materialize.py" "$M/test" "$M/lib" </dev/null >&3
cp /root/.nvm/versions/node/v24.14.1/bin/node "$M/node"; [[ $("$M/node" --version) = v24.14.1 ]]
[[ $2 = candidate ]]; cp "$src/host.ts" "$project/qa/spikes/t03-im-bridge/http.mjs" "$M/test/"
if [[ $2 = candidate ]]; then
  stage=downstream
  python3 -I -B "$src/materialize.py" "$M/test"
  (cd "$M/test"; git apply --check "$project/de-im/patches/employee-conditional-send.patch"; git apply "$project/de-im/patches/employee-conditional-send.patch")
  cp "$project/de-im/migrations/group-clock.sql" "$M/test/group-clock.sql"
  cp "$project/de-client/group/conditional-reply.mjs" "$M/test/conditional-reply.mjs"
fi
mkdir -p "$M/test/server/uploads"; chown nobody:nogroup "$M/test/server/uploads"
export LD_LIBRARY_PATH="$M/lib/usr/lib/x86_64-linux-gnu"; R=$M/lib/usr/bin; P=/usr/lib/postgresql/16/bin
aspg=(setpriv --reuid=postgres --regid=postgres --clear-groups); asapp=(setpriv --reuid=nobody --regid=nogroup --clear-groups)
stage=postgres; PW=$(openssl rand -hex 32); (umask 077; printf '%s\n' "$PW" >"$M/pg-pass"); chown postgres:postgres "$M/pg-pass"
(cd "$M"; HOME="$M/pg" TMPDIR="$M/pg" "${aspg[@]}" "$P/initdb" -D "$M/pg" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$M/pg-pass" --encoding=UTF8 --no-locale </dev/null)
HOME="$M/pg" "${aspg[@]}" "$P/pg_ctl" -w -D "$M/pg" -l "$M/pg/pg.log" -o "-k '$M/socket' -h 127.0.0.1 -p 39431" start </dev/null
HOME="$M/pg" "${aspg[@]}" "$P/createdb" -h "$M/socket" -p 39431 group_test </dev/null
stage=redis; cd "$M/home"; HOME="$M/home" "${asapp[@]}" "$R/redis-server" --bind 127.0.0.1 --port 39432 --daemonize yes --pidfile "$M/home/redis.pid" --dir "$M/home" --save '' --appendonly no --logfile "$M/home/redis.log" </dev/null; [[ $("$R/redis-cli" -p 39432 ping) = PONG ]]
export OPENAI_API_KEY=NONCREDENTIAL-LOCAL-GROUP OPENAI_BASE_URL=http://127.0.0.1:9/v1 DOTENV_CONFIG_PATH=/dev/null AWS_EC2_METADATA_DISABLED=true
export DATABASE_URL="postgresql://postgres:${PW}@127.0.0.1:39431/group_test" REDIS_URL=redis://127.0.0.1:39432 AGENT_RUNTIME_SECRET="$(openssl rand -hex 40)" NODE_ENV=test
export HOME="$M/home" TMPDIR="$M/home"; stage=business; cd "$M/test"; "${asapp[@]}" "$M/node" --import tsx host.ts "$2"
stage=teardown; HOME="$M/pg" "${aspg[@]}" "$P/pg_ctl" -w -D "$M/pg" stop </dev/null; "$R/redis-cli" -p 39432 shutdown nosave </dev/null; printf 'TEARDOWN_OK\n' >&3
