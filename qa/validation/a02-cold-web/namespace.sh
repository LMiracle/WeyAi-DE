#!/bin/bash
# Private PID 1 only. All writable credentials, browser data and services die with this namespace.
set -Eeuo pipefail
trap 'printf "a02-namespace line=%s exit=%s\n" "$LINENO" "$?" >&2' ERR
[[ $$ = 1 && $(id -u) = 0 && $# = 1 && $1 =~ ^weyai-qa-[a-f0-9]{16}$ ]]
[[ $(ip -o link show | wc -l) = 1 && -d qa/validation/a02-web && -f de-client/service/resident.py ]]
[[ $(</proc/self/cgroup) = "0::/system.slice/$1.scope" ]]
mount --make-rprivate /
# Linux piped coredumps treat RLIMIT_CORE=1 as the no-dump sentinel.
if [[ $(</proc/sys/kernel/core_pattern) = '|'* ]]; then ulimit -Hc 1; ulimit -Sc 1; else ulimit -c 0; fi
mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=1777 tmpfs /tmp
install -d -m755 /tmp/a02-project /tmp/chrome-base /tmp/a02-original-node
mount --bind "$PWD" /tmp/a02-project
mount -o remount,bind,ro,nosuid,nodev /tmp/a02-project
# Hide the only workspace credential file before unprivileged peers are launched.
if [[ -e /tmp/a02-project/.env.test.local ]]; then mount --bind /dev/null /tmp/a02-project/.env.test.local; fi
mount --bind /opt/google /tmp/chrome-base
mount --bind /root/.nvm/versions/node/v24.14.1/bin /tmp/a02-original-node
cd /tmp/a02-project
dpkg-query -s python3 systemd openssl util-linux > /tmp/a02-base-packages
for path in /run /opt /var/lib /home /root /mnt /dev/shm; do
  mount -t tmpfs -o noswap,size=1536m,nodev,nosuid,mode=0755 tmpfs "$path"
done
install -d -m755 /var/lib/dpkg
install -m644 /tmp/a02-base-packages /var/lib/dpkg/status
chmod 1777 /dev/shm; chmod 700 /root
install -d /opt/google /root/.nvm/versions/node/v24.14.1/bin
mount --bind /tmp/chrome-base /opt/google; mount -o remount,bind,ro /opt/google
mount --bind /tmp/a02-original-node /root/.nvm/versions/node/v24.14.1/bin; mount -o remount,bind,ro /root/.nvm/versions/node/v24.14.1/bin
umount /tmp/a02-original-node; umount /tmp/chrome-base
ip link set lo up; hostname A-test-linux
[[ -z $(ip -4 route) && -z $(ip -6 route show default) && ! -e /mnt/c && ! -e /mnt/d ]]
for u in deinstall decontrol 61121 61122 61124; do if getent passwd "$u" >/dev/null; then exit 9; fi; done
cp /etc/passwd /tmp/seat-passwd
printf '%s\n' 'deinstall:*:61121:65534:fixture:/var/lib/weyai-de:/bin/sh' 'decontrol:*:61122:65534:fixture:/tmp/control:/bin/sh' >> /tmp/seat-passwd
chmod 644 /tmp/seat-passwd; mount --bind /tmp/seat-passwd /etc/passwd; mount -o remount,bind,ro /etc/passwd
install -d -m755 /run/sshd /opt/weyai-de /opt/weyai-de/trusted /var/lib/weyai-de
install -d -m700 -o61121 -g65534 /var/lib/weyai-de/seat
umask 077
exec /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp TMPDIR=/tmp /usr/bin/python3 -IB qa/validation/a02-cold-web/scenario.py "$1"
