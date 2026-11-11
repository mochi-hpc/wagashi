#!/usr/bin/env bash
#
# Launch a Wagashi service: N Bedrock daemons that form one MPI-bootstrapped
# Flock static group. Each daemon hosts one Yokan database and a Flock provider.
# The group leader writes the group file that clients read.
#
# Environment variables:
#   N              number of daemons / databases          (default: 4)
#   PROTOCOL       Mercury protocol / address             (default: ofi+tcp)
#   CONFIG         Bedrock configuration file             (default: config/wagashi-map.json)
#   WAGASHI_DB_DIR root dir for persistent databases       (default: /tmp/wagashi-db)
#                  (the @WAGASHI_PATH@ placeholder in a config becomes
#                   $WAGASHI_DB_DIR/rank-<rank>, giving each daemon its own path)
#
# Run inside the spack environment: spack env activate wagashi-env
set -euo pipefail

N="${N:-4}"
PROTOCOL="${PROTOCOL:-ofi+tcp}"
CONFIG="${CONFIG:-config/wagashi-map.json}"
WAGASHI_DB_DIR="${WAGASHI_DB_DIR:-/tmp/wagashi-db}"
export PROTOCOL CONFIG WAGASHI_DB_DIR

mkdir -p "$WAGASHI_DB_DIR"

# Each rank renders its own copy of the config, substituting a unique database
# path, then execs the Bedrock daemon. MPICH exposes the rank as $PMI_RANK.
mpirun -np "$N" bash -c '
  rank="${PMI_RANK:-0}"
  cfg="$(mktemp)"
  sed "s|@WAGASHI_PATH@|${WAGASHI_DB_DIR}/rank-${rank}|g" "$CONFIG" > "$cfg"
  exec bedrock "$PROTOCOL" -c "$cfg"
'
