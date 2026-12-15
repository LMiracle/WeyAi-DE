#!/bin/sh
# From repository root in WSL: unshare --net --uts --pid --fork --mount --mount-proc sh qa/validation/installed-dm-engine/run-isolated.sh
# Refuse to change network/hostname/mounts unless this is an isolated PID 1.
set -eu
[ "$$" -eq 1 ] && [ "$(id -u)" -eq 0 ] || exit 2
[ "$(ip -o link show | wc -l)" -eq 1 ] || exit 2
ip link show dev lo >/dev/null || exit 2
mount --make-rprivate /
mount -t tmpfs -o mode=1777,size=480m,nosuid,nodev tmpfs /tmp
ip link set dev lo up
hostname A-test-linux
umask 077
qa=qa/evidence/verify13-bundle-20261208T145408Z-2b6a14
printf '%s  %s\n' 46667ef70cb0380ed8fa4354629bfc822de5bb2773ea21a40959909bfbe9fa3b "$qa/artifact/candidate.zip" | sha256sum --check --status
mkdir /tmp/seat /tmp/dm-home
chown 65534:65534 /tmp/seat /tmp/dm-home
as_worker() { /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs --bounding-set=-all /usr/bin/env -i PATH=/usr/bin:/bin HOME=/tmp/dm-home TMPDIR=/tmp "$@"; }
as_worker /usr/bin/python3 -IB de-client/distribution/install.py install "$qa/artifact/candidate.zip" "$qa/registration/local-test-root.der" "$qa/registration/seat.json" /tmp/seat
as_worker /usr/bin/python3 -IB de-client/distribution/install.py verify "$qa/registration/local-test-root.der" "$qa/registration/seat.json" /tmp/seat
as_worker DM_ENGINE_TEST_ACTIVE=/tmp/seat/active DM_ENGINE_TEST_HOME=/tmp/dm-home /usr/bin/python3 -IB qa/validation/installed-dm-engine/test_engine.py
