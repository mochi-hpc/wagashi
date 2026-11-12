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
#                  (read via getenv() by the .jx9 config, which gives each rank
#                   its own database path $WAGASHI_DB_DIR/rank-<rank>)
#
# Run inside the spack environment: spack env activate wagashi-env
set -euo pipefail

N="${N:-4}"
PROTOCOL="${PROTOCOL:-ofi+tcp}"
CONFIG="${CONFIG:-config/wagashi-map.json}"
WAGASHI_DB_DIR="${WAGASHI_DB_DIR:-/tmp/wagashi-db}"
export WAGASHI_DB_DIR

mkdir -p "$WAGASHI_DB_DIR"

# A .jx9 config is a Jx9 script interpreted per-rank by Bedrock (-j): it reads
# $MPI_COMM_WORLD.rank and WAGASHI_DB_DIR to build a unique database path. A
# .json config is used verbatim.
jx9=()
case "$CONFIG" in
    *.jx9) jx9=(-j) ;;
esac

mpirun -np "$N" bedrock "$PROTOCOL" "${jx9[@]}" -c "$CONFIG"
