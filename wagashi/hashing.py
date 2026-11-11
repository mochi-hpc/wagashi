"""Key hashing for Wagashi.

The hash maps a string key to a database index. It must be deterministic and
independent of the process, so it does not use Python's built-in ``hash``, which
is randomized for strings.
"""

import zlib


def stable_hash(key: str) -> int:
    """Return a deterministic, process-independent hash of a string key."""
    return zlib.crc32(key.encode("utf-8"))
