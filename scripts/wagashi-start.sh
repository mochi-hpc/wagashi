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

Disk-backed --db-type values (leveldb, rocksdb, lmdb, berkeleydb, gdbm, tkrzw,
unqlite, log) require --base-path.
EOF
}

# Yokan backends that store data on disk and therefore need a path.
DISK_BACKENDS=" berkeleydb gdbm leveldb lmdb log rocksdb tkrzw unqlite "

protocol="ofi+tcp"
config=""
db_type=""
base_path=""
num_databases=""
rpc_streams=""

while [ $# -gt 0 ]; do
    case "$1" in
        --protocol)      protocol="$2"; shift 2 ;;
        --config)        config="$2"; shift 2 ;;
        --db-type)       db_type="$2"; shift 2 ;;
        --base-path)     base_path="$2"; shift 2 ;;
        --num-databases) num_databases="$2"; shift 2 ;;
        --rpc-streams)   rpc_streams="$2"; shift 2 ;;
        -h|--help)       usage; exit 0 ;;
        *)               echo "wagashi-start: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

# A disk-backed database needs a path; fail early with a clear message rather
# than letting Bedrock abort later with "Invalid configuration".
case "$DISK_BACKENDS" in
    *" $db_type "*)
        if [ -z "$base_path" ]; then
            echo "wagashi-start: --db-type '$db_type' requires --base-path <dir>" >&2
            exit 2
        fi ;;
esac

# Default to the Jx9 config shipped alongside this script.
if [ -z "$config" ]; then
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    config="$here/../config/wagashi.jx9"
fi

# Assemble the Jx9 context from the options that were set.
ctx=()
if [ -n "$db_type" ];       then ctx+=("db_type=\"$db_type\""); fi
if [ -n "$base_path" ];     then ctx+=("base_path=\"$base_path\""); mkdir -p "$base_path"; fi
if [ -n "$num_databases" ]; then ctx+=("num_databases=$num_databases"); fi
if [ -n "$rpc_streams" ];   then ctx+=("rpc_streams=$rpc_streams"); fi

args=("$protocol" -j)
if [ "${#ctx[@]}" -gt 0 ]; then
    old_ifs="$IFS"; IFS=','; args+=(--jx9-context "${ctx[*]}"); IFS="$old_ifs"
fi
args+=(-c "$config")

exec bedrock "${args[@]}"
