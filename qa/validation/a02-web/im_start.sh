#!/bin/bash
# Invoked only by im_web.py after the private tmpfs/network admission checks.
set -Eeuo pipefail
umask 077
case "$(< /proc/sys/kernel/core_pattern)" in
    \|*) ulimit -c 1 ;; # kernel piped crash handlers ignore a limit of 0
    *) ulimit -c 0 ;;
esac

case "$1" in
server)
    shift
    m=$A02_IM_ROOT
    stage=resident_setup
    cleanup() {
        trap - EXIT TERM INT ERR
        set +e
        if [[ -n ${node_pid:-} ]]; then
            kill "$node_pid" 2>/dev/null
            wait "$node_pid" 2>/dev/null
        fi
        if [[ -n ${redis_pid:-} ]]; then
            kill "$redis_pid" 2>/dev/null
            wait "$redis_pid" 2>/dev/null
        fi
        if [[ -f $m/pg/postmaster.pid ]]; then
            HOME="$m/pg" setpriv --reuid=postgres --regid=postgres --clear-groups \
                /usr/lib/postgresql/16/bin/pg_ctl -w -t 8 -D "$m/pg" -m immediate stop </dev/null
        fi
    }
    # The supervising shell remains the direct parent of Node and Redis.
    trap cleanup EXIT
    trap 'exit 143' TERM INT
    trap 'printf "START_FAILED:%s\n" "$stage" >&"$1"' ERR
    source "$m/resident.sh"
    ;;
browser)
    # This branch is already in a nested private mount and PID namespace.
    # Expose only public runtime dependencies and this one worker to Chrome.
    root=$2
    here=${BASH_SOURCE[0]%/*}
    umask 022
    # The final UID must traverse the chroot root, not its host-side parent.
    chmod 0755 "$root"
    mount --bind "$root" "$root"
    mkdir -p "$root"/{usr,proc,etc,dev,tmp,opt/google/chrome}
    for path in bin sbin lib lib64; do
        [[ $(readlink -f "/$path") = /usr/"$path" ]]
        ln -s "usr/$path" "$root/$path"
    done
    mount --bind /usr "$root/usr"
    mount -o remount,bind,ro,nosuid,nodev "$root/usr"
    mount --bind /opt/google/chrome "$root/opt/google/chrome"
    mount -o remount,bind,ro,nosuid,nodev "$root/opt/google/chrome"
    # This procfs sees only the nested PID namespace. Chromium must be able
    # to write the UID/GID mapping of its own new sandbox user namespace.
    mount -t proc -o nosuid,nodev,noexec proc "$root/proc"
    if [[ -d /etc/fonts ]]; then
        mkdir "$root/etc/fonts"
        mount --bind /etc/fonts "$root/etc/fonts"
        mount -o remount,bind,ro,nosuid,nodev,noexec "$root/etc/fonts"
    fi
    for path in null random urandom zero; do
        touch "$root/dev/$path"
        mount --bind "/dev/$path" "$root/dev/$path"
    done
    printf 'a02-browser:x:61132:61132:QA:/tmp:/bin/false\n' > "$root/etc/passwd"
    printf 'a02-browser:x:61132:\n' > "$root/etc/group"
    printf '127.0.0.1 localhost\n' > "$root/etc/hosts"
    printf 'hosts: files\npasswd: files\ngroup: files\n' > "$root/etc/nsswitch.conf"
    chmod 0700 "$root/tmp"
    chown 61132:61132 "$root/tmp"
    install -m644 "$here/im_ui_test.py" "$root/im_ui_test.py"
    # A plain chroot cannot create Linux user namespaces. Pivot the private
    # mount namespace instead, then discard the entire host view before Chrome.
    mkdir "$root/.oldroot"
    cd "$root"
    pivot_root . .oldroot
    cd /
    umount -l /.oldroot
    rmdir /.oldroot
    exec /usr/bin/setpriv --reuid=61132 --regid=61132 --clear-groups \
        --no-new-privs --bounding-set=-all --inh-caps=-all --ambient-caps=-all \
        /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 HOME=/tmp TMPDIR=/tmp \
        XDG_RUNTIME_DIR=/tmp XDG_CONFIG_HOME=/tmp XDG_CACHE_HOME=/tmp \
        /usr/bin/python3 -IB /im_ui_test.py --worker
    ;;
*) exit 2 ;;
esac
