#!/usr/bin/env bash
# Reversible candidate overlay for the exact beta.2 QA layout. Source from cold.sh or upgrade.sh only.
[[ $release == 36ba6179a8c1e6ef3e5575e08093e70fd81935486d34820b3b3518bc64dffb2e ]] || { echo 'UNSUPPORTED_BASE' >&2;exit 10; }
server23=sha256:ddbede84d9688301624584151f7a095e847a04a111b0c6180df5caaf623fff0b
worker23=sha256:c4f8893fb976f1db5e2b82658190b253e22ac17d0a8b9edd28fefafa2360cc28
pin23(){
 case "$1" in
  server) printf '%s' "$server23";;
  worker|worker1|worker2) printf '%s' "$worker23";;
  member|im) awk -F '"' -v k="$1" '$2==k {print $4}' images.json;;
  *) return 1;;
 esac
}
