#!/usr/bin/env bash
#
# Restore a Wagashi deployment from a snapshot made by wagashi-snapshot.sh. Start
# a new, empty deployment first, with the same number of databases as the
# snapshot. This script tells every daemon to copy its databases from
# <backup-dir> to node-local storage under <local-dir> and attach them, for
# example:
#
#     mpirun -np 4 scripts/wagashi-start.sh --db-type leveldb --base-path /tmp/wagashi-db
#     scripts/wagashi-restore.sh --backup-dir /pfs/run42 --local-dir /tmp/wagashi-db
#
# Run inside the spack environment (bedrock-restore on PATH). Like the stop
# script this is a single client call, so it is not run under mpirun.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: wagashi-restore.sh --backup-dir <dir> --local-dir <dir> [options]

Options:
  --backup-dir <dir>     Snapshot directory on a persistent file system   (required)
  --local-dir <dir>      Node-local root for the restored databases        (required)
  --protocol <proto>     Mercury protocol/address                          (default: inferred from the flock file)
  --flock-file <file>    Flock group file listing the daemons              (default: ./wagashi.flock.json)
  -h, --help             show this help
EOF
}

# Print the Mercury protocol (the text before "://") of the first member address
# in the given flock file. Prints nothing if no address is found.
infer_protocol() {
    local addr
    addr=$(sed -nE '/"address"/{s/.*"address"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/p;q}' "$1")
    printf '%s' "${addr%%://*}"
}

protocol=""
flock_file="wagashi.flock.json"
backup_dir=""
local_dir=""

while [ $# -gt 0 ]; do
    case "$1" in
        --backup-dir) backup_dir="$2"; shift 2 ;;
        --local-dir)  local_dir="$2"; shift 2 ;;
        --protocol)   protocol="$2"; shift 2 ;;
        --flock-file) flock_file="$2"; shift 2 ;;
        -h|--help)    usage; exit 0 ;;
        *)            echo "wagashi-restore: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ -z "$backup_dir" ] || [ -z "$local_dir" ]; then
    echo "wagashi-restore: --backup-dir and --local-dir are required" >&2
    usage >&2
    exit 2
fi
if [ ! -f "$flock_file" ]; then
    echo "wagashi-restore: flock file not found: $flock_file" >&2
    exit 2
fi

# With no --protocol, use the protocol of the addresses in the flock file.
if [ -z "$protocol" ]; then
    protocol="$(infer_protocol "$flock_file")"
    if [ -z "$protocol" ]; then
        echo "wagashi-restore: could not infer protocol from $flock_file; pass --protocol" >&2
        exit 2
    fi
fi

# new_root is where each daemon copies its restored files. The {rank} and
# {provider_id} tokens are expanded per database inside the config too.
config="{\"new_root\": \"$local_dir/shard-{rank}-{provider_id}\"}"

exec bedrock-restore "$protocol" -f "$flock_file" --type yokan \
    --src "$backup_dir/shard-{rank}-{provider_id}" --config "$config"
