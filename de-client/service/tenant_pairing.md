# Target-side employee pairing (Linux / WSL)

`tenant_pairing.py` is a foreground, per-seat root broker. It does not install profiles, start activation, run a worker, create accounts, or change host configuration. Setup is an explicit out-of-band operator action. Do not start it from a writable checkout, mount, or seat home.

## Operator setup

1. Provision a dedicated non-root Linux account for this seat, with a private home and no privilege escalation. Use the same account for the existing profile receiver. The account, its UID mapping, and the host/namespace are trusted operator enrollments, not ticket inputs. Do not reuse the account for other seats.
2. Prepare a dedicated **loopback-only network namespace** containing trusted native Cumora IM and, for later activation, the trusted model peer on a distinct port. The broker rejects the init namespace and namespaces with any interface except `lo`. Both peers must be bound to numeric `127.0.0.1`; the target host must prevent untrusted listeners from taking those ports. Prepare and enable the opt-in downstream Cumora targeted pairing route and its database migration before attempting pairing. Stock Cumora without the route is not a pairing backend. Establish the same mount view of `/run/weyai-de/pair` for broker and receiver. During pairing, exclude other management writers for this employee/device and membership; local locks coordinate the pairing and activation/retirement brokers, not arbitrary native UI/API writers.
3. In the target Linux OS, using a release-verified source directory under operator control, run once as root. Do not overwrite prior installations or create/modify these paths on shared systems just to run the test:

   ```sh
   install -d -o root -g root -m 0755 /usr/lib/weyai-de/tenant-service
   install -d -o root -g root -m 0755 /run/weyai-de/pair /run/weyai-de/activate
   install -d -o root -g root -m 0700 /etc/weyai-de/tenant-runtime
   cd /path/to/release-verified/de-client/service
   for file in tenant_pairing.py tenant_pairing_im.py tenant_activation.py; do
       dest="/usr/lib/weyai-de/tenant-service/$file"
       [ ! -L "$dest" ] || exit 1
       if [ -e "$dest" ]; then
           cmp -s "$file" "$dest" || exit 1
       else
           install -o root -g root -m 0644 "$file" "$dest" || exit
       fi
   done
   ```

   The installed runtime needs Linux, Python 3 and `cryptography` available to `/usr/bin/python3 -I`. No directory in the trusted paths may be a symlink or writable by group/other; the persistent state directory must be on local durable Linux storage supporting `flock`, hard links, and file/directory `fsync`. Keep `/run` directories available after boot. Do not replace lock inodes while brokers run.
4. Set `tenant` and `employee` to the exact enrolled IDs and derive the filename key:

   ```sh
   tenant=tenant-A
   employee=employee-A
   key=$(/usr/bin/python3 -IB -c 'import hashlib,json,sys; print(hashlib.sha256(json.dumps(sys.argv[1:],ensure_ascii=False,separators=(",",":")).encode()).hexdigest())' "$tenant" "$employee")
   base=/etc/weyai-de/tenant-runtime
   ```

   Install **new** root-owned mode `0600` files, one link each, from your protected operator provisioning inputs. These examples assume they already exist in a root-private operator directory. Do not put bearer values in shell arguments, environment variables, commands, Git, or output. The guard is for a quiesced one-time setup; stage no replacement of existing enrollment.

   ```sh
   umask 077
   for leaf in pair-approval im-manage im-member; do
       dest="$base/$key.$leaf"
       if [ -e "$dest" ] || [ -L "$dest" ]; then exit 1; fi
   done
   for leaf in pair-approval im-manage im-member; do
       install -o root -g root -m 0600 "/root/seat-provision/$leaf" "$base/$key.$leaf" || exit
   done
   ```

   `pair-approval` is JSON with **exactly** these fields. Replace all example values with the independently reviewed enrollment. The `public` key must be the same trusted signing public key used for target authorization and activation; use the signed-onboarding digest, not a package or archive hash.

   ```json
   {
     "target": {"tenant":"tenant-A","workspace":"company-A","employee":"employee-A","host":"host-A","instance":"instance-A"},
     "revision": 1,
     "digest": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
     "owner": "responsible-member-A",
     "public": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
     "im_base": "http://127.0.0.1:18490",
     "model_base": "http://127.0.0.1:18491/v1",
     "user": "de_seat_a"
   }
   ```

   `im-manage` holds the dedicated single-workspace, non-platform human admin/owner session; `im-member` holds the **actual responsible human's** distinct single-workspace ordinary `member` session. Each file contains just a native 43-character base64url session, optionally newline-terminated. The broker checks both through `/api/auth/me`. The management session never creates the room; the member session never asks the native API to pair. These are not daemon/employee credentials and neither will be passed to activation. Prepare no existing `<key>.json` or `.device`: pairing is initial provisioning only. Do not clear retired markers or move an old registration aside to regain eligibility.
5. Inside that already-prepared namespace, run the following trusted root command (for example from a private `ip netns exec` shell). There is no systemd, auto-start or public network listener:

   ```sh
   /usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_pairing.py "$tenant" "$employee"
   ```

## Wire and outcomes

- The seat receiver connects to `/run/weyai-de/pair/<key>.sock` (`0600`, owned by the seat UID). The receiver verifies `SO_PEERCRED` UID 0 and the protected socket path before sending; the broker independently verifies the exact seat UID. A reply is trusted only on that root-authenticated connection, not as a portable signed receipt.
- Send one newline-terminated UTF-8 JSON object `{ "ticket": {…}, "signature": "…" }`, then half-close the write side. Requests are at most 4096 bytes. The exact ticket fields are `format` (`de-pair/1` or `de-pair-status/1`), `target`, `revision`, `digest`, `owner`, `request_id` (32 lowercase hex), `expires` (integer UTC Unix seconds, in the next 90 seconds). Ed25519 signs the ticket as UTF-8 JSON with sorted keys, compact separators, and no ASCII escaping; wire signature is 128 lowercase hex. Both operations need a fresh, independently signed ticket for the same local approval and, for status, the original request ID. Unknown status never initiates pairing.
- Before accepting an IM write, the broker durably claims one request for the approved seat. It only pairs with `POST /api/de/employees/:id/pair`, supplying the approved owner/host/instance and the request ID. It requires the exact native `201` response and validates the device's exclusive native assignment using the new device credential (`/api/computers/me/agents?providerProfiles=1`) and member-scoped participant roster. It obtains or reuses the direct room via the responsible member's `POST /api/conversations/direct`, then verifies the exact two members on the member's native conversation readback. It does not use legacy/generic device pairing or temporary pairing codes. Redirects, transport retries, and token fallbacks are disabled.
- The broker publishes root-only `<key>.device` (single device token) then `<key>.json` (existing activation registration shape), without overwriting any leaf. The final journal is published last and contains no plaintext credentials. Successful reply is exactly `format: de-paired/1` plus `target`, `revision`, `digest`, `owner`, `request_id`, `computer`, `room`. Keep the root-private token on the target; do not put it in the profile, receipt, control plane or CLI output. See [tenant-runtime.md](tenant-runtime.md) for separate activation/working seat prerequisites. Pairing is not an online/ready signal.
- After a lost success reply, submit `de-pair-status/1` with the **same request ID**, not a new pair request. Status reads and verifies the terminal journal and both local artifacts; it performs **no IM calls and no writes**, and does not prove current live IM state. A same-request pair replay can return the same completed receipt without IM calls. If just the durable attempt remains, or data drift/retirement is detected, the broker refuses. Never clear the attempt/receipt, credential, registration, or tombstone to retry. Pair, room, and filesystem effects are not one transaction: a crash or invalid response after a write can leave an incomplete outcome. Preserve evidence and use operator-authorized read-only investigation rather than reissuing native writes. Do not start the activation broker on a visibly partial pairing; use the terminal receipt as the handoff signal.

## Local verification without real accounts

From the repository root on Linux with root available, `iproute2` and `cryptography` installed:

```sh
sudo unshare -n sh -c 'ip link set lo up && python3 -B qa/validation/targeted-pair-seat/test_pairing.py -v'
```

Tests use disposable Linux paths (default `/run/user`, or set `WEYAI_PAIR_TEST_PARENT` to a root-controlled, traversable Linux directory), the existing `nobody` fixture UID, real Ed25519 signing/verification, an actual Unix socket/root peer, a real broker process with kill/restart, and a bounded HTTP fixture on an ephemeral loopback port. No product paths, configuration, or real accounts are touched. They check native operation shapes and carriers against a simulated peer, not actual Cumora transactions. End-to-end native pairing, room creation/reuse and database effects against the patched Cumora build, plus installed receiver/operator composition, activation and device heartbeat remain separate integration checks.
