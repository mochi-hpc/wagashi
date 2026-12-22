#!/usr/bin/env bash
#
# End-to-end test of Wagashi. It drives the real scripts and client against two
# Bedrock deployments to prove that:
#
#   1. put / get / delete / membership / routing work (kv_io.py basic), and
#   2. a snapshot survives a full restart: write keys, snapshot to a "persistent"
#      directory, shut the deployment down, start a fresh one on new ports,
#      restore into it, and read every key back (kv_io.py write / verify).
#
# The second deployment binds new ports, so a passing verify also shows that
# routing keys by the stable Flock rank (not by address) keeps the key-to-
# database mapping lined up across the restart.
#
# Run inside the spack environment, from anywhere:
#
#     spack env activate wagashi-env
#     tests/roundtrip.sh
#
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
export PYTHONPATH="$repo:${PYTHONPATH:-}"

# ofi+tcp works on a single CI node. The stop/snapshot/restore scripts infer the
# protocol from the flock file, so it is passed to the launcher only.
proto="ofi+tcp"
np=4             # daemon processes (Flock members)
ndb=2            # Yokan databases per process -> np*ndb databases in all
nkeys=50         # keys written before the snapshot and checked after restore

start="$repo/scripts/wagashi-start.sh"
stop="$repo/scripts/wagashi-stop.sh"
snapshot="$repo/scripts/wagashi-snapshot.sh"
restore="$repo/scripts/wagashi-restore.sh"

work="$(mktemp -d "${TMPDIR:-/tmp}/wagashi-roundtrip.XXXXXX")"
p1="$work/deploy1"; l1="$work/local1"   # first deployment and its node-local dir
p2="$work/deploy2"; l2="$work/local2"   # second deployment and its node-local dir
backup="$work/backup"                   # stands in for the persistent file system
mkdir -p "$p1" "$p2" "$backup"
flock1="$p1/wagashi.flock.json"
flock2="$p2/wagashi.flock.json"

mpi1=""; mpi2=""
cleanup() {
    # Best effort: tell any surviving daemons to stop, then kill the launchers.
    [ -f "$flock1" ] && "$stop" --flock-file "$flock1" >/dev/null 2>&1 || true
    [ -f "$flock2" ] && "$stop" --flock-file "$flock2" >/dev/null 2>&1 || true
    [ -n "$mpi1" ] && kill "$mpi1" >/dev/null 2>&1 || true
    [ -n "$mpi2" ] && kill "$mpi2" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

# Wait until the flock file lists all $np members, or fail after ~60 s.
wait_for_group() {
    local file="$1" i
    for i in $(seq 1 120); do
        if [ -f "$file" ] && [ "$(grep -o '"address"' "$file" | wc -l)" -eq "$np" ]; then
            return 0
        fi
        sleep 0.5
    done
    echo "roundtrip: group file $file did not reach $np members" >&2
    [ -f "$file" ] && cat "$file" >&2
    return 1
}

echo "== phase 1: start first deployment (np=$np, ndb=$ndb) =="
( cd "$p1" && exec mpirun -np "$np" "$start" \
    --protocol "$proto" --db-type leveldb --base-path "$l1" \
    --num-databases "$ndb" ) &
mpi1=$!
wait_for_group "$flock1"

echo "== phase 1: basic operations =="
python "$here/kv_io.py" basic "$flock1" "$proto"

echo "== phase 1: write $nkeys keys, then snapshot =="
python "$here/kv_io.py" write "$flock1" "$proto" "$nkeys"
"$snapshot" --backup-dir "$backup" --flock-file "$flock1"

echo "== phase 1: shut down =="
"$stop" --flock-file "$flock1"
# A remote shutdown kills the daemons, so mpirun exits non-zero; that is the
# expected end of a deployment here, not a failure, so do not let it abort.
wait "$mpi1" || true; mpi1=""

shards="$(find "$backup" -maxdepth 1 -type d -name 'shard-*' | wc -l)"
echo "roundtrip: snapshot holds $shards shards (expected $((np * ndb)))"
[ "$shards" -eq "$((np * ndb))" ] || { echo "roundtrip: wrong shard count" >&2; exit 1; }

echo "== phase 2: start fresh deployment on new ports =="
( cd "$p2" && exec mpirun -np "$np" "$start" \
    --protocol "$proto" --db-type leveldb --base-path "$l2" \
    --num-databases "$ndb" ) &
mpi2=$!
wait_for_group "$flock2"

echo "== phase 2: restore from the snapshot =="
"$restore" --backup-dir "$backup" --local-dir "$l2" --flock-file "$flock2"

echo "== phase 2: verify every key survived the restart =="
python "$here/kv_io.py" verify "$flock2" "$proto" "$nkeys"

echo "== phase 2: shut down =="
"$stop" --flock-file "$flock2"
wait "$mpi2" || true; mpi2=""

echo "roundtrip: PASS"
