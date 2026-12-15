#!/bin/sh
# Invoke only as PID 1 inside a fresh WSL net/UTS/mount/PID namespace.
set -eu
[ "$$" = 1 ] && [ "$(id -u)" = 0 ] && [ "$(ip -o link | wc -l)" = 1 ] && ip link show lo >/dev/null || exit 2
mount --make-rprivate /
for p in /tmp /opt /run /var/lib; do mount -t tmpfs -o size=1024m,nosuid,nodev tmpfs "$p"; done
# Secure the namespace-only mount roots before provisioning the forced entry.
chmod 0755 /opt /var/lib /run
chmod 1777 /tmp
ip link set lo up
hostname A-test-linux
umask 077
# Append one synthetic account to a namespace-only passwd view; never touch host account DB/keys/config.
cp /etc/passwd /tmp/passwd
! getent passwd deinstall >/dev/null && ! getent passwd 61121 >/dev/null || exit 2
printf 'deinstall:*:61121:65534:fixture:/var/lib/weyai-de:/bin/sh\n' >> /tmp/passwd
! getent passwd decontrol >/dev/null && ! getent passwd 61122 >/dev/null || exit 2
printf 'decontrol:*:61122:65534:fixture:/tmp/control:/bin/sh\n' >> /tmp/passwd
chmod 644 /tmp/passwd
mount --bind /tmp/passwd /etc/passwd
mount -o remount,bind,ro /etc/passwd
install -d -m755 /run/sshd /opt/weyai-de /opt/weyai-de/trusted /var/lib/weyai-de
install -d -m700 -o61121 -g65534 /var/lib/weyai-de/seat
case "${1-}" in
  '') driver=qa/validation/ssh-release/isolated.py ;;
  resident) driver=qa/validation/resident/scenario.py ;;
  *) exit 2 ;;
esac
exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp /usr/bin/python3 -IB "$driver"
