#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../../.."
installer=$PWD/deploy/enterprise20/linux/install.py
work=$(mktemp -d /tmp/de-node-test.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
root=$work/root
mkdir "$root" "$work/bundle"
cp deploy/enterprise20/de-node.service "$work/bundle/"
cp "${NODE_TEST_BINARY:-/bin/true}" "$work/bundle/de-node"
cd "$work/bundle"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=test.invalid \
  -keyout ../key -out ca.pem 2>/dev/null
printf 'DE_NODE_SERVER=https://test.invalid:8443\n' >server.env
printf '{"tenantId":"fixture","nodeId":"node","token":"never-log-this"}\n' >enroll.json
seal() {
  sha256sum de-node de-node.service ca.pem server.env "$@" >SHA256SUMS
  digest=$(sha256sum SHA256SUMS); digest=${digest%% *}
}
apply() { python3 -IB "$installer" --root "$root" --bundle "$PWD" --manifest-sha256 "$digest" "$@"; }
reject() {
  if apply "$@" >../log 2>&1; then echo 'unexpected acceptance'; exit 1; fi
  ! grep -q never-log-this ../log || exit 1
}
seal; reject
seal enroll.json
printf 'bad entry\n' >>SHA256SUMS
digest=$(sha256sum SHA256SUMS); digest=${digest%% *}; reject
seal enroll.json
apply --dry-run
[[ -z $(ls -A "$root") ]]
digest=${digest:1}; reject
seal enroll.json
printf x >>SHA256SUMS; reject
seal enroll.json
for file in de-node ca.pem de-node.service enroll.json server.env; do
  cp "$file" ../save; printf x >>"$file"; reject; mv ../save "$file"
done
chmod 644 enroll.json; reject; chmod 600 enroll.json
cp server.env ../save; printf 'DE_NODE_SERVER=http://bad\n' >server.env
seal enroll.json; reject; mv ../save server.env
seal enroll.json
ln -s "$work" "$root/etc"; reject; unlink "$root/etc"
[[ -z $(ls -A "$root") ]]
apply
bin=$root/usr/local/bin/de-node
state=$root/var/lib/de-node
unit=$root/etc/systemd/system/de-node.service
cmp de-node "$bin"; cmp de-node.service "$unit"; cmp enroll.json "$state/enroll.json"
grep -qx User=de-node "$unit"; grep -qx Group=de-node "$unit"
if grep -q -- '-policy' "$unit"; then exit 1; fi
[[ $(stat -c %a "$bin" "$state" "$state/enroll.json" | paste -sd:) == 755:700:600 ]]
inode=$(stat -c %i "$bin")
apply
[[ $(stat -c %i "$bin") == "$inode" ]]
printf 'customer-state' >"$state/identity.json"
rm "$state/enroll.json"
apply
[[ ! -e $state/enroll.json ]]
rm enroll.json
cp de-node ../old
printf 'upgrade' >>de-node
seal
# Inject failure at the service boundary; never invoke host systemctl.
python3 -IB - "$installer" "$root" "$digest" <<'PY'
import importlib.util, pathlib, sys
spec = importlib.util.spec_from_file_location('installer', sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
binary = pathlib.Path(sys.argv[2]) / 'usr/local/bin/de-node'
seen = []
def activate(*args):
    seen.append(binary.read_bytes())
    if len(seen) == 1:
        raise RuntimeError('injected')
calls = []
m.ctl = lambda *args: calls.append(args)
m.time.sleep = lambda _: None
m.activate(True, True)
assert calls == [('daemon-reload',), ('enable', m.UNIT), ('restart', m.UNIT), ('is-active', '--quiet', m.UNIT)]
m.activate = activate
try:
    m.main(['--root', sys.argv[2], '--bundle', '.', '--manifest-sha256', sys.argv[3]])
except RuntimeError as e:
    assert str(e) == 'injected'
assert seen == [pathlib.Path('de-node').read_bytes(), pathlib.Path('../old').read_bytes()]
PY
cmp ../old "$bin"
cp server.env ../save; printf 'DE_NODE_SERVER=https://other.invalid\n' >server.env
seal; reject; mv ../save server.env; seal
apply
cmp de-node "$bin"
[[ $(<"$state/identity.json") == customer-state && ! -e $state/enroll.json ]]
printf 'PASS offline preflight, integrity, permissions, idempotence, no replay, rollback and upgrade\n'
