#!/usr/bin/env bash
#
# Snapshot a running Wagashi deployment to a persistent file system. Each daemon
# holds its Yokan databases on node-local storage, which is lost at the end of a
# job. This script tells every daemon to copy its databases to <backup-dir>, with
# one sub-directory per database named shard-<rank>-<provider_id>. Restore them
# later with wagashi-restore.sh, for example:
#
#     scripts/wagashi-snapshot.sh --backup-dir /pfs/run42
#
# Run inside the spack environment (bedrock-snapshot on PATH). Like the stop
# script this is a single client call, so it is not run under mpirun.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: wagashi-snapshot.sh --backup-dir <dir> [options]

Options:
  --backup-dir <dir>     Destination directory on a persistent file system  (required)
  --protocol <proto>     Mercury protocol/address                           (default: inferred from the flock file)
  --flock-file <file>    Flock group file listing the daemons               (default: ./wagashi.flock.json)
  --remove-source        Destroy each database after its copy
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
extra=()

while [ $# -gt 0 ]; do
    case "$1" in
        --backup-dir)    backup_dir="$2"; shift 2 ;;
        --protocol)      protocol="$2"; shift 2 ;;
        --flock-file)    flock_file="$2"; shift 2 ;;
        --remove-source) extra+=(--remove-source); shift ;;
        -h|--help)       usage; exit 0 ;;
        *)               echo "wagashi-snapshot: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ -z "$backup_dir" ]; then
    echo "wagashi-snapshot: --backup-dir is required" >&2
    usage >&2
    exit 2
fi
if [ ! -f "$flock_file" ]; then
    echo "wagashi-snapshot: flock file not found: $flock_file" >&2
    exit 2
fi

# With no --protocol, use the protocol of the addresses in the flock file.
if [ -z "$protocol" ]; then
    protocol="$(infer_protocol "$flock_file")"
    if [ -z "$protocol" ]; then
        echo "wagashi-snapshot: could not infer protocol from $flock_file; pass --protocol" >&2
        exit 2
    fi
fi

exec bedrock-snapshot "$protocol" -f "$flock_file" --type yokan \
    --dest "$backup_dir/shard-{rank}-{provider_id}" "${extra[@]}"
