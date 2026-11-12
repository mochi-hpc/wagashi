#!/usr/bin/env bash
#
# Launch a Wagashi service: N Bedrock daemons that form one MPI-bootstrapped
# Flock static group. Each daemon hosts one or more Yokan databases and a Flock
# provider. The group leader writes the group file that clients read.
#
# Environment variables:
#   N              number of daemons / processes             (default: 4)
#   PROTOCOL       Mercury protocol / address                (default: ofi+tcp)
#   CONFIG         Bedrock configuration file                (default: config/wagashi.jx9)
#
# Jx9 parameters (passed to the generic config; unset ones use its defaults):
#   DB_TYPE        database backend, e.g. map, leveldb       (default: map)
#   BASE_PATH      root path for persistent backends         (default: none)
#   NUM_PROVIDERS  Yokan providers (databases) per process   (default: 1)
#   RPC_STREAMS    execution streams for RPC handling        (default: 0)
#
# Run inside the spack environment: spack env activate wagashi-env
set -euo pipefail

N="${N:-4}"
PROTOCOL="${PROTOCOL:-ofi+tcp}"
CONFIG="${CONFIG:-config/wagashi.jx9}"

# Build the Jx9 context from the optional parameters that are set. String values
# are quoted so they parse as JSON; numbers are passed as-is.
ctx=()
if [ -n "${DB_TYPE:-}" ];       then ctx+=("db_type=\"$DB_TYPE\""); fi
if [ -n "${BASE_PATH:-}" ];     then ctx+=("base_path=\"$BASE_PATH\""); mkdir -p "$BASE_PATH"; fi
if [ -n "${NUM_PROVIDERS:-}" ]; then ctx+=("num_providers=$NUM_PROVIDERS"); fi
if [ -n "${RPC_STREAMS:-}" ];   then ctx+=("rpc_streams=$RPC_STREAMS"); fi

args=("$PROTOCOL")
case "$CONFIG" in
    *.jx9) args+=("-j") ;;   # interpret the config as a Jx9 script
esac
if [ "${#ctx[@]}" -gt 0 ]; then
    old_ifs="$IFS"; IFS=','; args+=("--jx9-context" "${ctx[*]}"); IFS="$old_ifs"
fi
args+=("-c" "$CONFIG")

mpirun -np "$N" bedrock "${args[@]}"
