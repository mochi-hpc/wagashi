#!/usr/bin/env bash
#
# Start ONE Wagashi Bedrock daemon. Run one instance per process under your MPI
# launcher of choice, for example:
#
#     mpirun -np 4 scripts/wagashi-start.sh --db-type leveldb --base-path /tmp/wagashi-db
#     srun  -n 4   scripts/wagashi-start.sh --num-databases 2
#
# The daemons form one MPI-bootstrapped Flock group and write wagashi.flock.json
# in the working directory. Run inside the spack environment (bedrock on PATH).
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: [mpirun -np N] wagashi-start.sh [options]

Options (all optional; unset ones use the Jx9 config defaults):
  --protocol <proto>     Mercury protocol/address                (default: ofi+tcp)
  --config <file>        Bedrock Jx9 config                      (default: <repo>/config/wagashi.jx9)
  --db-type <type>       Yokan backend, e.g. map, leveldb        (default: map)
  --base-path <dir>      root path for persistent backends       (default: none)
  --num-databases <n>    Yokan databases per process             (default: 1)
  --rpc-streams <n>      execution streams for RPC handling       (default: 0)
  -h, --help             show this help
EOF
}

protocol="ofi+tcp"
config=""
ctx=()   # Jx9 context assignments (name=value, value is JSON)

while [ $# -gt 0 ]; do
    case "$1" in
        --protocol)      protocol="$2"; shift 2 ;;
        --config)        config="$2"; shift 2 ;;
        --db-type)       ctx+=("db_type=\"$2\""); shift 2 ;;
        --base-path)     ctx+=("base_path=\"$2\""); mkdir -p "$2"; shift 2 ;;
        --num-databases) ctx+=("num_databases=$2"); shift 2 ;;
        --rpc-streams)   ctx+=("rpc_streams=$2"); shift 2 ;;
        -h|--help)       usage; exit 0 ;;
        *)               echo "wagashi-start: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

# Default to the Jx9 config shipped alongside this script.
if [ -z "$config" ]; then
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    config="$here/../config/wagashi.jx9"
fi

args=("$protocol" -j)
if [ "${#ctx[@]}" -gt 0 ]; then
    old_ifs="$IFS"; IFS=','; args+=(--jx9-context "${ctx[*]}"); IFS="$old_ifs"
fi
args+=(-c "$config")

exec bedrock "${args[@]}"
