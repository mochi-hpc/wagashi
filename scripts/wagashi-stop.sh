#!/usr/bin/env bash
#
# Shut down a running Wagashi deployment. The daemons started by
# wagashi-start.sh form one Flock group and write wagashi.flock.json; this
# script reads that group file and tells every daemon in it to shut down, for
# example:
#
#     scripts/wagashi-stop.sh
#     scripts/wagashi-stop.sh --flock-file /path/to/wagashi.flock.json
#
# Run inside the spack environment (bedrock-shutdown on PATH). Unlike the
# launcher this is a single client call, so it is not run under mpirun.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: wagashi-stop.sh [options]

Options:
  --protocol <proto>     Mercury protocol/address                (default: inferred from the flock file)
  --flock-file <file>    Flock group file listing the daemons    (default: ./wagashi.flock.json)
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

while [ $# -gt 0 ]; do
    case "$1" in
        --protocol)   protocol="$2"; shift 2 ;;
        --flock-file) flock_file="$2"; shift 2 ;;
        -h|--help)    usage; exit 0 ;;
        *)            echo "wagashi-stop: unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ ! -f "$flock_file" ]; then
    echo "wagashi-stop: flock file not found: $flock_file" >&2
    exit 2
fi

# With no --protocol, use the protocol of the addresses in the flock file.
if [ -z "$protocol" ]; then
    protocol="$(infer_protocol "$flock_file")"
    if [ -z "$protocol" ]; then
        echo "wagashi-stop: could not infer protocol from $flock_file; pass --protocol" >&2
        exit 2
    fi
fi

exec bedrock-shutdown "$protocol" -f "$flock_file"
