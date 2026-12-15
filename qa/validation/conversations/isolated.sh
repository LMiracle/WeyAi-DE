# A-04, based on weekly-dm/im/isolated.sh; no production endpoints or shared mount.
set -Eeuo pipefail
exec 3>&1 1>/dev/null 2>/dev/null
stage=namespace
trap 'printf "@failed_%s\n" "$stage" >&3' ERR
[[ $$ = 1 && $1 =~ ^[0-9a-f]{16}$ ]]
project=$PWD; src=$project/qa/validation/conversations; prior=$project/qa/spikes/t03-im-bridge; M=$src/ns-$1
[[ -d $M && ! -L $M ]]; ip link set lo up
[[ $(ip -o link show | wc -l) = 1 && -z $(ip -4 route show) && -z $(ip -6 route show default) ]]
mount -t tmpfs -o size=1152m,nosuid,nodev tmpfs "$M"; [[ $(stat -f -c %T "$M") = tmpfs ]]; chmod 755 "$M"
printf '@isolated\n' >&3
stage=cache; mkdir "$M"/{test,lib,home,pg,socket,admin}; chmod 700 "$M"/{home,pg,socket,admin}; chown nobody:nogroup "$M/home"; chown postgres:postgres "$M/pg" "$M/socket"
export HOME="$M/admin" TMPDIR="$M/admin" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0
python3 -I -B "$prior/materialize.py" "$M/test" "$M/lib" < /dev/null >&3
cp /root/.nvm/versions/node/v24.14.1/bin/node "$M/node"; [[ $("$M/node" --version) = v24.14.1 ]]
mkdir -p "$M/test/server/uploads"; chown nobody:nogroup "$M/test/server/uploads"; cp "$project/de-client/conversation/"{reply-context,current-authority}.mjs "$src"/{host.ts,human.mjs,device.mjs} "$M/test/"; cp "$prior/http.mjs" "$M/test/"
export LD_LIBRARY_PATH="$M/lib/usr/lib/x86_64-linux-gnu"; R=$M/lib/usr/bin; P=/usr/lib/postgresql/16/bin
aspg=(setpriv --reuid=postgres --regid=postgres --clear-groups); asapp=(setpriv --reuid=nobody --regid=nogroup --clear-groups)
stage=postgres; PW=$(openssl rand -hex 32); (umask 077; printf '%s\n' "$PW" >"$M/pg-pass"); chown postgres:postgres "$M/pg-pass"
(cd "$M"; HOME="$M/pg" TMPDIR="$M/pg" "${aspg[@]}" "$P/initdb" -D "$M/pg" --auth-local=trust --auth-host=scram-sha-256 --pwfile="$M/pg-pass" --encoding=UTF8 --no-locale </dev/null)
HOME="$M/pg" "${aspg[@]}" "$P/pg_ctl" -w -t 12 -D "$M/pg" -l "$M/pg/pg.log" -o "-k '$M/socket' -h 127.0.0.1 -p 35432" start </dev/null
HOME="$M/pg" "${aspg[@]}" "$P/createdb" -w -h "$M/socket" -p 35432 t03_test </dev/null
stage=redis; cd "$M/home"; HOME="$M/home" "${asapp[@]}" "$R/redis-server" --bind 127.0.0.1 --port 36379 --daemonize yes --pidfile "$M/home/redis.pid" --dir "$M/home" --save '' --appendonly no --logfile "$M/home/redis.log" </dev/null; [[ $("$R/redis-cli" -p 36379 ping) = PONG ]]
# Required at pinned config import; explicitly not a model credential. All inherited
# provider configuration was discarded before unshare. No model server is started.
export OPENAI_API_KEY=NONCREDENTIAL-T03-LOCAL-ONLY OPENAI_BASE_URL=http://127.0.0.1:9/v1 DOTENV_CONFIG_PATH=/dev/null AWS_EC2_METADATA_DISABLED=true
export DATABASE_URL="postgresql://postgres:""${PW}""@127.0.0.1:35432/t03_test" REDIS_URL=redis://127.0.0.1:36379 AGENT_RUNTIME_SECRET="$(openssl rand -hex 40)" NODE_ENV=test
export HOME="$M/home" TMPDIR="$M/home"; stage=mount; cd "$M/test"
stage=observe; rc=0; python3 -I -B "$src/observer.py" "$M" "$1" "$project" "${asapp[@]}" "$M/node" --import tsx host.ts "$1" "$2" >&3 || rc=$?
unset DATABASE_URL AGENT_RUNTIME_SECRET OPENAI_API_KEY PW

[[ $rc = 0 ]]; cd "$project"
stage=teardown; HOME="$M/pg" "${aspg[@]}" "$P/pg_ctl" -w -t 8 -D "$M/pg" stop </dev/null; "$R/redis-cli" -p 36379 shutdown nosave </dev/null