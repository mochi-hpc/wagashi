"""Example use of the Wagashi distributed key/value store.

Launch a service first, for example:

    spack env activate wagashi-env
    mpirun -np 4 scripts/wagashi-start.sh &   # writes wagashi.flock.json

Then run this example against the group file:

    python examples/example.py wagashi.flock.json ofi+tcp
"""

import sys

from mochi.wagashi import KeyValueStore


def main(group_file, protocol):
    with KeyValueStore(group_file, protocol=protocol) as store:
        print(f"Store spreads keys over {store.num_databases} Yokan databases")

        # Put / get a few Python objects.
        store["alpha"] = {"x": 1, "y": [2, 3]}
        store["beta"] = "a string value"
        store["gamma"] = 42

        assert store["alpha"] == {"x": 1, "y": [2, 3]}
        assert store["beta"] == "a string value"
        assert store["gamma"] == 42
        print("put/get round-trip: ok")

        # Membership and deletion.
        assert "alpha" in store
        del store["alpha"]
        assert "alpha" not in store
        try:
            _ = store["alpha"]
        except KeyError:
            print("delete + KeyError on missing key: ok")
        else:
            raise AssertionError("expected KeyError after delete")

        # Show that keys spread across more than one database.
        counts = [0] * store.num_databases
        for i in range(200):
            key = f"key-{i}"
            store[key] = i
            counts[store._hash_fn(key) % store.num_databases] += 1
        print(f"routing of 200 keys across databases: {counts}")


if __name__ == "__main__":
    group_file = sys.argv[1] if len(sys.argv) > 1 else "wagashi.flock.json"
    protocol = sys.argv[2] if len(sys.argv) > 2 else "ofi+tcp"
    main(group_file, protocol)
