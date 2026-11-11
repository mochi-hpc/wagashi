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

## Launch a service

```sh
# in the activated environment, from the repo root
N=4 PROTOCOL=ofi+tcp CONFIG=config/wagashi-map.json ./scripts/launch.sh
```

This starts `N` daemons that form one MPI-bootstrapped Flock group and writes
`wagashi.flock.json`. Two configurations are provided:

- `config/wagashi-map.json` — in-memory `map` backend (no persistence).
- `config/wagashi-leveldb.json` — persistent `leveldb` backend. The launch script gives
  each daemon its own directory under `WAGASHI_DB_DIR` (default `/tmp/wagashi-db`) by
  replacing the `@WAGASHI_PATH@` placeholder with `$WAGASHI_DB_DIR/rank-<rank>`.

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

`KeyValueStore(group_file, serializer=pickle, protocol="ofi+tcp", hash_fn=stable_hash)`:

- `serializer` — any object with `dumps`/`loads` (`pickle` by default).
- `hash_fn` — a deterministic hash of the string key (CRC32 by default; do not use
  Python's randomized `hash`).

Only single-object `__getitem__`, `__setitem__`, and `__delitem__` are supported, plus
`in` (`__contains__`). There is no iteration and no multi-get/set.

## Layout

```
spack.yaml                 Spack environment (dependencies)
pyproject.toml             the `mochi.wagashi` Python package
mochi/wagashi/             joins the shared `mochi` namespace (mochi.yokan, mochi.flock, ...)
  client.py                KeyValueStore
  discovery.py             group file -> list of Yokan database locations
  hashing.py               stable_hash
config/
  wagashi-map.json         Bedrock config, in-memory backend
  wagashi-leveldb.json     Bedrock config, persistent backend
scripts/launch.sh          mpirun wrapper
examples/example.py        put / get / delete round-trip
```
