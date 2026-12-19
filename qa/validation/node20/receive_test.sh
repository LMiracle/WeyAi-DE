#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../../.."
linux=$PWD/deploy/enterprise20/linux
work=$(mktemp -d "${TMPDIR:-/dev/shm}/node-receive.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
root=$work/root
base=$root/.weyai-node-inbox
mkdir -p "$root/etc" "$base"
cd "$work"
cp /bin/true agent
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=test.invalid -keyout key -out ca.pem 2>/dev/null
printf '{"tenantId":"fixture","nodeId":"%032d","token":"%043d"}\n' 1 2 >invite
server=https://test.invalid:8443
agent=$(sha256sum agent | cut -d' ' -f1)
ca=$(openssl x509 -in ca.pem -outform DER | sha256sum | cut -d' ' -f1)
policy=$root/etc/weyai-node-install.json
pin() { printf '{"inboxUser":"%s","agentSha256":"%s","caSha256":"%s","server":"%s"}\n' "$(id -un)" "$1" "$2" "$3" >"$policy"; }
digest=$(python3 -IB "$linux/bundle.py" --agent agent --ca ca.pem --server "$server" --enroll invite --out "$work/pkg")
pkg=$base/$digest
mv pkg "$pkg"
receive() { printf '%b' "$1" | python3 -IB "$linux/receive.py" --root "$root" >out 2>err; }
reject() {
  if receive "$1"; then echo 'unexpected success'; exit 1; fi
  [[ ! -s out && $(<err) == "$2" ]] || { cat err; exit 1; }
}
apply() {
  receive "$digest\n" || { cat err; exit 1; }
  [[ ! -s err && $(<out) == "{\"stage\":\"installed\",\"manifest\":\"$digest\"}" ]]
}
wire="${digest}\\n"
reject "$wire" INSTALL_POLICY_INVALID
pin "$agent" "$ca" "$server"
reject "$digest" INSTALL_REQUEST_INVALID
reject "$wire$wire" INSTALL_REQUEST_INVALID
reject "${digest^^}\n" INSTALL_REQUEST_INVALID
pin "$ca" "$ca" "$server"; reject "$wire" INSTALL_PIN_MISMATCH
pin "$agent" "$agent" "$server"; reject "$wire" INSTALL_PIN_MISMATCH
pin "$agent" "$ca" https://other.invalid; reject "$wire" INSTALL_PIN_MISMATCH
pin "$agent" "$ca" "$server"
cat ca.pem ca.pem >double.pem
double=$(python3 -IB "$linux/bundle.py" --agent agent --ca double.pem --server "$server" --enroll invite --out "$work/double")
mv double "$base/$double"
reject "$double\n" INSTALL_PIN_MISMATCH
chmod 644 "$policy"; reject "$wire" INSTALL_POLICY_INVALID; chmod 600 "$policy"
for path in "$policy" "$base" "$pkg" "$pkg/enroll.json" "$pkg/de-node"; do
  mv "$path" save; ln -s "$work/save" "$path"
  if [[ $path == "$policy" ]]; then reject "$wire" INSTALL_POLICY_INVALID; else reject "$wire" INSTALL_PAYLOAD_INVALID; fi
  unlink "$path"; mv save "$path"
done
ln "$pkg/de-node" link; reject "$wire" INSTALL_PAYLOAD_INVALID; unlink link
cp "$pkg/de-node" save; printf x >>"$pkg/de-node"; reject "$wire" INSTALL_PAYLOAD_INVALID; mv save "$pkg/de-node"
ln -s "$work" "$root/usr"; reject "$wire" INSTALL_FAILED; unlink "$root/usr"
[[ ! -e $root/var && ! -e $root/etc/de-node ]]
apply
bin=$root/usr/local/bin/de-node
state=$root/var/lib/de-node
cmp agent "$bin"; cmp invite "$state/enroll.json"; cmp ca.pem "$root/etc/de-node/ca.pem"
inode=$(stat -c %i "$bin")
apply
[[ $(stat -c %i "$bin") == "$inode" ]]
mv "$state/enroll.json" "$state/identity.json"
apply
cmp invite "$state/identity.json"; [[ ! -e $state/enroll.json ]]
printf 'PASS isolated receiver, policy pins, strict request, symlinks, integrity, retry, identity preservation\n'
