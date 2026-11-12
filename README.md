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
  (`make_service_group_handle_from_flock`), reads each process configuration to find its
  Yokan provider, and sends each key to `stable_hash(key) % number_of_databases`.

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

```sh
# in the activated environment, from the repo root
N=4 ./scripts/launch.sh
```

This starts `N` daemons that form one MPI-bootstrapped Flock group and writes
`wagashi.flock.json`. With no parameters it is a plain in-memory `map` service.

All daemons share one generic Jx9 configuration, `config/wagashi.jx9`, whose parameters
are set through environment variables understood by `scripts/launch.sh`:

| variable        | meaning                                      | default   |
|-----------------|----------------------------------------------|-----------|
| `N`             | number of daemons (processes)                | `4`       |
| `PROTOCOL`      | Mercury protocol / address                   | `ofi+tcp` |
| `DB_TYPE`       | Yokan backend (`map`, `leveldb`, ...)        | `map`     |
| `BASE_PATH`     | root path for persistent backends            | none      |
| `NUM_PROVIDERS` | Yokan databases per process                  | `1`       |
| `RPC_STREAMS`   | execution streams dedicated to RPC handling  | `0`       |

Examples:

```sh
# persistent leveldb; each database lives at BASE_PATH/rank-<rank>-db-<i>
N=4 DB_TYPE=leveldb BASE_PATH=/tmp/wagashi-db ./scripts/launch.sh

# two databases per process (8 shards over 4 daemons) and 2 RPC handler streams
N=4 NUM_PROVIDERS=2 RPC_STREAMS=2 ./scripts/launch.sh
```

`RPC_STREAMS=0` (the default) means RPCs are handled by the main progress ES; raise it so
blocking operations (e.g. the `BLOCKING` policy) do not stall RPC handling. `BASE_PATH` is
only needed for backends that store data on disk; each daemon derives a unique path from
its MPI rank and provider index.

Under the hood `launch.sh` runs `bedrock <protocol> -j --jx9-context "<params>" -c
config/wagashi.jx9`, so you can invoke Bedrock directly with your own `--jx9-context`.

Cross-check what the group exposes with:

```sh
bedrock-query ofi+tcp -f wagashi.flock.json
```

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
scripts/launch.sh          mpirun wrapper
examples/example.py        put / get / delete round-trip
```
