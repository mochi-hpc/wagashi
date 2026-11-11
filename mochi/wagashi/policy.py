"""Access policies for a KeyValueStore.

A policy is a combination of flags that change how get/put/erase behave. Most
flags map to Yokan operation modes applied internally on get or put; ``NO_ERASE``
is enforced on the client side.
"""

from enum import IntFlag, auto

from mochi.yokan.mode import (
    YOKAN_MODE_DEFAULT,
    YOKAN_MODE_WAIT,
    YOKAN_MODE_NOTIFY,
    YOKAN_MODE_CONSUME,
    YOKAN_MODE_NEW_ONLY,
)


class Policy(IntFlag):
    """Behaviour of a KeyValueStore. Flags can be combined with ``|``."""

    #: Behave as a plain store (the default).
    DEFAULT = 0
    #: ``get`` waits for a missing key to appear instead of raising KeyError;
    #: ``put`` notifies waiters so blocked readers wake up.
    BLOCKING = auto()
    #: ``get`` also erases the key/value pair after reading it.
    CONSUME = auto()
    #: ``put`` fails (KeyExistsError) if the key is already present.
    NO_OVERWRITE = auto()
    #: Erasure is forbidden: ``del`` raises, and CONSUME is not allowed.
    NO_ERASE = auto()


def validate(policy: Policy) -> None:
    """Raise ValueError for contradictory policy combinations."""
    if (policy & Policy.NO_ERASE) and (policy & Policy.CONSUME):
        raise ValueError(
            "Policy.NO_ERASE and Policy.CONSUME are contradictory: "
            "CONSUME erases a value when it is read")


def get_mode(policy: Policy) -> int:
    """Yokan mode for get operations under this policy."""
    mode = YOKAN_MODE_DEFAULT
    if policy & Policy.BLOCKING:
        mode |= YOKAN_MODE_WAIT
    if policy & Policy.CONSUME:
        mode |= YOKAN_MODE_CONSUME
    return mode


def put_mode(policy: Policy) -> int:
    """Yokan mode for put operations under this policy."""
    mode = YOKAN_MODE_DEFAULT
    if policy & Policy.BLOCKING:
        mode |= YOKAN_MODE_NOTIFY
    if policy & Policy.NO_OVERWRITE:
        mode |= YOKAN_MODE_NEW_ONLY
    return mode
