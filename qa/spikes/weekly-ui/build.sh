set -euo pipefail
[[ $$ == 1 ]]; m=$PWD/qa/spikes/weekly-ui/work/build-mount; mkdir -p "$m"; mount -t tmpfs -o size=1800m,nodev,nosuid tmpfs "$m"; [[ $(stat -f -c %T "$m") == tmpfs ]]; ip link set lo up; [[ $(ip -o link show | wc -l) = 1 && -z $(ip route show) ]]; python3 -I -B qa/spikes/weekly-ui/build.py
