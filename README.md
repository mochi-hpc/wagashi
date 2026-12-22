# Wagashi

Wagashi is a distributed key/value store built from the Mochi ecosystem. It is, in
essence, a sharded Yokan: a set of [Bedrock](https://mochi.readthedocs.io) daemons, each
hosting one local [Yokan](https://mochi.readthedocs.io) database, grouped together by
[Flock](https://mochi.readthedocs.io). A Python client spreads keys over the databases by
hashing. (*Wagashi* is the family of Japanese sweets that includes *yokan*.)

## How it works

```
   mpirun -np N bedrock <protocol> -c <config.json>
   ┌───────────────┐   ┌───────────────┐       ┌───────────────┐
   │ bedrock rank0 │   │ bedrock rank1 │  ...  │ bedrock rankN │
   │  yokan db     │   │  yokan db     │       │  yokan db     │
   │  flock (mpi)  │◄─►│  flock (mpi)  │◄─────►│  flock (mpi)  │
   └───────────────┘   └───────────────┘       └───────────────┘
            │ writes wagashi.flock.json  (group file)
            ▼
   KeyValueStore  ──reads the group file, discovers the Yokan databases via the
                    Bedrock client, routes key -> stable_hash(key) % N
```

- **Bedrock** launches the daemons from a JSON configuration; the whole service is just
  a deployment of daemons, no custom server code.
- **Yokan** provides the local key/value database on each daemon (one database per
  daemon).
- **Flock** forms a static group, bootstrapped by MPI, and writes a group file that the
  client reads.
- The **client** discovers the databases with the Bedrock client
  (`make_service_group_handle_from_flock`), selects the Yokan providers, orders them by
  their stable Flock rank, and sends each key to `stable_hash(key) % number_of_databases`.
  The rank order is the same on every job, so a key maps to the same database across a
  restart. Snapshot and restore rely on this.

## Install

Dependencies are built with Spack (see `spack.yaml`):

```sh
source ~/spack/share/spack/setup-env.sh
spack env create wagashi-env ./spack.yaml
spack -e wagashi-env concretize -f
spack -e wagashi-env install
spack env activate wagashi-env
```

Wagashi itself is a pure-Python package in the shared `mochi` namespace; its runtime
bindings come from the activated environment above. Put the repository root on the Python
path so `mochi.wagashi` is importable alongside `mochi.yokan`, `mochi.flock`, etc.:

```sh
# from the repository root, in the activated environment
export PYTHONPATH="$PWD:$PYTHONPATH"
```

Add that line to your shell profile (or a module file) to make it permanent. If the
environment provides `pip`, an editable install works as well and avoids touching
`PYTHONPATH`:

```sh
python -m pip install --no-deps -e .   # --no-deps: bindings come from spack, not PyPI
```

Verify it is importable:

```sh
python -c "from mochi.wagashi import KeyValueStore; print('ok')"
```

## Launch a service

Launch one `scripts/wagashi-start.sh` per process with your machine's MPI launcher
(substitute `mpirun` with `srun`, `mpiexec`, `aprun`, ... as appropriate):

```sh
# in the activated environment, from the repo root
mpirun -np 4 scripts/wagashi-start.sh
```

This starts 4 daemons that form one MPI-bootstrapped Flock group and write
`wagashi.flock.json` in the working directory. With no options it is a plain in-memory
`map` service. `wagashi-start.sh` accepts:

| option                | meaning                                     | default              |
|-----------------------|---------------------------------------------|----------------------|
| `--protocol <p>`      | Mercury protocol / address                  | `ofi+tcp`            |
| `--db-type <t>`       | Yokan backend (`map`, `leveldb`, ...)       | `map`                |
| `--base-path <d>`     | root path for persistent backends           | none                 |
| `--num-databases <n>` | Yokan databases per process                 | `1`                  |
| `--rpc-streams <n>`   | execution streams for RPC handling          | `0`                  |
| `--config <f>`        | Bedrock Jx9 config                          | `config/wagashi.jx9` |

Examples:

```sh
# persistent leveldb; each database lives at <base-path>/rank-<rank>-db-<i>
mpirun -np 4 scripts/wagashi-start.sh --db-type leveldb --base-path /tmp/wagashi-db

# two databases per process (8 shards over 4 daemons) and 2 RPC handler streams
mpirun -np 4 scripts/wagashi-start.sh --num-databases 2 --rpc-streams 2
```

`--rpc-streams 0` (the default) means RPCs are handled by the main progress ES; raise it so
blocking operations (e.g. the `BLOCKING` policy) do not stall RPC handling. `--base-path`
is only needed for backends that store data on disk; each daemon derives a unique path from
its MPI rank and provider index. Disk-backed `--db-type` values (`leveldb`, `rocksdb`,
`lmdb`, `berkeleydb`, `gdbm`, `tkrzw`, `unqlite`, `log`) require `--base-path`;
`wagashi-start.sh` exits with an error if one is omitted.

`wagashi-start.sh` simply translates its options into a Bedrock invocation
(`bedrock <protocol> -j --jx9-context "<params>" -c config/wagashi.jx9`) and `exec`s it, so
each rank becomes a daemon. You can run that command yourself, or point `--config` at your
own Jx9 file.

Cross-check what the group exposes with:

```sh
bedrock-query ofi+tcp -f wagashi.flock.json
```

## Shut down the service

Shut the whole deployment down with `scripts/wagashi-stop.sh`. It reads the group file and
tells every daemon in it to stop. Unlike the launcher it is a single client call, so it is
not run under MPI:

```sh
# in the activated environment, from the repo root
scripts/wagashi-stop.sh
```

| option             | meaning                              | default                |
|--------------------|--------------------------------------|------------------------|
| `--protocol <p>`   | Mercury protocol / address           | inferred               |
| `--flock-file <f>` | Flock group file listing the daemons | `wagashi.flock.json`   |

It `exec`s `bedrock-shutdown <protocol> -f <flock-file>`; you can run that command yourself.
The client can also shut the deployment down programmatically; see
[`shutdown()`](#use-the-client) below.

## Snapshot and restore

Each daemon keeps its databases on node-local storage, for example a local SSD or `/tmp`.
That storage is lost when the job ends. To keep the data, copy it to a persistent file
system (for example the machine's parallel file system) before you stop the deployment.
Restore it into node-local storage at the start of the next job.

Snapshot the running deployment with `scripts/wagashi-snapshot.sh`. It tells every daemon
to copy its databases to the backup directory. Each database goes into its own
sub-directory, named `shard-<rank>-<provider_id>`:

```sh
# in the activated environment, from the repo root
scripts/wagashi-snapshot.sh --backup-dir /pfs/run42
```

| option             | meaning                                      | default               |
|--------------------|----------------------------------------------|-----------------------|
| `--backup-dir <d>` | destination directory (required)             | —                     |
| `--protocol <p>`   | Mercury protocol / address                   | inferred              |
| `--flock-file <f>` | Flock group file listing the daemons         | `wagashi.flock.json`  |
| `--remove-source`  | destroy each database after its copy         | off                   |

To restore, first start a new, empty deployment that has the same number of databases as
the snapshot. Then run `scripts/wagashi-restore.sh`. It tells every daemon to copy its
databases from the backup directory to node-local storage under `--local-dir` and attach
them:

```sh
mpirun -np 4 scripts/wagashi-start.sh --db-type leveldb --base-path /tmp/wagashi-db
scripts/wagashi-restore.sh --backup-dir /pfs/run42 --local-dir /tmp/wagashi-db
```

| option             | meaning                                           | default               |
|--------------------|---------------------------------------------------|-----------------------|
| `--backup-dir <d>` | snapshot directory (required)                     | —                     |
| `--local-dir <d>`  | node-local root for the restored files (required) | —                     |
| `--protocol <p>`   | Mercury protocol / address                        | inferred              |
| `--flock-file <f>` | Flock group file listing the daemons              | `wagashi.flock.json`  |

The `shard-<rank>-<provider_id>` names use the Flock rank, which is the same on every job.
So each database keeps its place in the key-to-database mapping across a restart, and every
key finds its data again. The scripts `exec` `bedrock-snapshot` and `bedrock-restore`; you
can run those commands yourself. The client can also snapshot and restore programmatically;
see [`snapshot()` and `restore()`](#use-the-client) below.

## Use the client

```python
from mochi.wagashi import KeyValueStore

with KeyValueStore("wagashi.flock.json", protocol="ofi+tcp") as store:
    store["alpha"] = {"x": 1}      # any picklable object
    value = store["alpha"]         # -> {"x": 1}
    del store["alpha"]             # KeyError if the key is absent
```

`KeyValueStore(group_file, serializer=pickle, protocol="ofi+tcp",
hash_fn=stable_hash, policy=Policy.DEFAULT, buffer_size=None)`:

- `serializer` — any object with `dumps`/`loads` (`pickle` by default).
- `hash_fn` — a deterministic hash of the string key (CRC32 by default; do not use
  Python's randomized `hash`).
- `policy` — access behaviour (see below).
- `buffer_size` — optional optimistic hint. When set, `get` reads straight into a buffer
  of that size instead of first issuing an RPC to query the value length, and only falls
  back to length + get if the value is larger than the hint.

Only single-object `__getitem__`, `__setitem__`, and `__delitem__` are supported, plus
`in` (`__contains__`). There is no iteration and no multi-get/set.

`close()` finalizes the client's own engine (also done by the `with` block on exit) and
leaves the daemons running. `shutdown()` instead stops the remote deployment: it sends a
shutdown request to every daemon process backing the store and then closes the client.
This is the programmatic equivalent of `scripts/wagashi-stop.sh`:

```python
store = KeyValueStore("wagashi.flock.json", protocol="ofi+tcp")
# ... use the store ...
store.shutdown()                   # stops the daemons; the store is unusable afterwards
```

`snapshot()` and `restore()` are the programmatic equivalents of the snapshot and restore
scripts. `snapshot()` copies every database to a backup directory on a persistent file
system; by default the store stays usable afterwards (pass `remove_source=True` to destroy
each database after its copy). `restore()` runs on a new, empty deployment and copies the
databases back into node-local storage. It checks that the deployment has the same number
of databases as the snapshot, and raises an error if not:

```python
# end of a job: keep the data, then stop the service
store = KeyValueStore("wagashi.flock.json")
store.snapshot("/pfs/run42")              # one sub-directory per database
store.shutdown()

# start of the next job, against a fresh, empty deployment
store = KeyValueStore("wagashi.flock.json")
store.restore("/pfs/run42", "/tmp/wagashi-db")
value = store["alpha"]                    # the data is back
```

### Policies

`Policy` is an `IntFlag`; combine flags with `|`. Each flag maps to a Yokan mode applied
internally on get or put (except `NO_ERASE`, which is enforced by the client).

| `Policy` flag  | Effect                                                   | Yokan mode        |
|----------------|----------------------------------------------------------|-------------------|
| `DEFAULT`      | plain store (default)                                    | —                 |
| `BLOCKING`     | `get` waits for a missing key to appear; `put` wakes waiters | `WAIT` / `NOTIFY` |
| `CONSUME`      | `get` erases the pair after reading it                   | `CONSUME` on get  |
| `NO_OVERWRITE` | `__setitem__` raises `KeyExistsError` if the key exists  | `NEW_ONLY` on put |
| `NO_ERASE`     | `__delitem__` raises `ErasureNotAllowedError`            | client-side       |

`CONSUME | NO_ERASE` is rejected (contradictory). Example:

```python
from mochi.wagashi import KeyValueStore, Policy

with KeyValueStore(group_file, policy=Policy.NO_OVERWRITE | Policy.BLOCKING,
                   buffer_size=4096) as store:
    store["job:1"] = payload        # KeyExistsError if "job:1" already exists
    result = store["result:1"]      # blocks until another client writes it
```

`BLOCKING` relies on Yokan's `WAIT`/`NOTIFY`: a reader blocks server-side until a writer
puts the key under the same policy. The backend must support `WAIT` (the `map` backend
does).

## Layout

```
spack.yaml                 Spack environment (dependencies)
pyproject.toml             the `mochi.wagashi` Python package
mochi/wagashi/             joins the shared `mochi` namespace (mochi.yokan, mochi.flock, ...)
  client.py                KeyValueStore
  discovery.py             group file -> list of Yokan database locations
  hashing.py               stable_hash
  policy.py                Policy flags and their mapping to Yokan modes
  exceptions.py            KeyExistsError, ErasureNotAllowedError
config/
  wagashi.jx9              generic Bedrock config (Jx9): db type, path, #providers, #RPC streams
scripts/wagashi-start.sh     per-process daemon launcher (run under mpirun/srun/...)
scripts/wagashi-stop.sh      shuts the deployment down via bedrock-shutdown
scripts/wagashi-snapshot.sh  copies the databases to a persistent FS via bedrock-snapshot
scripts/wagashi-restore.sh   restores the databases into node-local storage via bedrock-restore
examples/example.py          put / get / delete round-trip
tests/spack.yaml             Mochi runtime for the GitHub Actions test environment
tests/roundtrip.sh           end-to-end test: deploy, snapshot, restart, restore, verify
tests/kv_io.py               client steps of the test (basic / write / verify)
.github/workflows/test.yml   runs tests/roundtrip.sh on every push and PR to main
```
