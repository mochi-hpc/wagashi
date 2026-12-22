"""Client-side steps of the Wagashi test, driven by tests/roundtrip.sh.

The store runs on Mochi's Argobots event loop and is not compatible with Python
threads, so each step is one short-lived client process. The script connects to
a running deployment through its Flock group file and runs one sub-command:

    basic  <flock> <protocol>        put/get/delete/membership/routing checks
    write  <flock> <protocol> <n>    write n keys with known values
    verify <flock> <protocol> <n>    read the n keys back and check the values

The write and verify steps run on two different deployments, around a
snapshot/restore, so verify proves the data survived the round-trip. Every step
exits non-zero on the first failed check.
"""

import sys

from mochi.wagashi import KeyValueStore


# A key "key-<i>" holds the value below. The value mixes types so the check also
# covers the pickle round-trip, not just equality of small integers.
def _value_for(i):
    return {"i": i, "squared": i * i, "label": f"item-{i}"}


def basic(group_file, protocol):
    with KeyValueStore(group_file, protocol=protocol) as store:
        n = store.num_databases
        print(f"basic: store spreads keys over {n} databases")

        store["alpha"] = {"x": 1, "y": [2, 3]}
        store["beta"] = "a string value"
        store["gamma"] = 42
        assert store["alpha"] == {"x": 1, "y": [2, 3]}
        assert store["beta"] == "a string value"
        assert store["gamma"] == 42

        assert "alpha" in store
        del store["alpha"]
        assert "alpha" not in store
        try:
            _ = store["alpha"]
        except KeyError:
            pass
        else:
            raise AssertionError("expected KeyError after delete")

        # Every database must receive at least one key, otherwise the test is not
        # really exercising the routing.
        counts = [0] * n
        for i in range(200):
            key = f"route-{i}"
            store[key] = i
            counts[store._hash_fn(key) % n] += 1
        print(f"basic: routing of 200 keys across databases: {counts}")
        assert all(c > 0 for c in counts), f"some database got no key: {counts}"
    print("basic: ok")


def write(group_file, protocol, n):
    with KeyValueStore(group_file, protocol=protocol) as store:
        for i in range(n):
            store[f"key-{i}"] = _value_for(i)
    print(f"write: wrote {n} keys")


def verify(group_file, protocol, n):
    with KeyValueStore(group_file, protocol=protocol) as store:
        for i in range(n):
            got = store[f"key-{i}"]
            want = _value_for(i)
            assert got == want, f"key-{i}: got {got!r}, want {want!r}"
    print(f"verify: all {n} keys match")


def main(argv):
    command = argv[1]
    if command == "basic":
        basic(argv[2], argv[3])
    elif command == "write":
        write(argv[2], argv[3], int(argv[4]))
    elif command == "verify":
        verify(argv[2], argv[3], int(argv[4]))
    else:
        raise SystemExit(f"unknown command: {command}")


if __name__ == "__main__":
    main(sys.argv)
