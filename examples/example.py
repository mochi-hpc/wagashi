"""Example use of the Wagashi distributed key/value store.

Launch a service first, for example:

    spack env activate wagashi-env
    mpirun -np 4 scripts/wagashi-start.sh &   # writes wagashi.flock.json

Then run this example against the group file:

    python examples/example.py wagashi.flock.json ofi+tcp
"""

import sys


def main():
    args = parse_args()
    do_client(args.group_file, args.protocol)


def parse_args():
    import argparse

    description = "Run the Wagashi example"
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Be more verbose")
    parser.add_argument("group_file", nargs='?',
                        default="wagashi.flock.json")
    parser.add_argument("protocol",   nargs='?',
                        default="ofi+tcp")
    args = parser.parse_args()
    return args


def do_client(group_file, protocol):
    from mochi.wagashi import KeyValueStore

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
    main()
