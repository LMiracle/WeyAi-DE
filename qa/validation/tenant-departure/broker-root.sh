#!/bin/bash
# Broker-only root. Parent A02 PID 1 still owns the cgroup and private mounts.
set -Eeuo pipefail
root=$1; shift
[[ $# = 2 && $(id -u) = 0 && $(stat -f -c %T "$root") = tmpfs ]]
[[ $(ip -o link show | wc -l) = 1 && ! -e /mnt/c && ! -e /mnt/d ]]
mount --make-rprivate /
# Self-bind the existing state root. Do not mount over or create any host path.
mount --bind "$root" "$root"
mount -t overlay -o "ro,lowerdir=$root/usr-fixture:/usr" overlay "$root/usr"
mount --bind /proc "$root/proc"
mount -o remount,bind,ro,nosuid,nodev,noexec "$root/proc"
mount --bind /dev "$root/dev"
mount -o remount,bind,ro,nosuid "$root/dev"
cd "$root"
pivot_root . .oldroot
cd /
umount -l /.oldroot
if [[ ${QA_STRICT_LAUNCH:-0} == 1 ]]; then
  exec /usr/bin/python3 -IB /usr/lib/weyai-de/tenant-service/tenant_activation.py "$@"
fi
exec /usr/bin/python3 -IB /qa-broker.py "$@"
