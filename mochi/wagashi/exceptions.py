"""Exceptions raised by a KeyValueStore when a policy forbids an operation."""


class WagashiError(Exception):
    """Base class for Wagashi policy violations."""


class KeyExistsError(WagashiError):
    """Raised by ``__setitem__`` under Policy.NO_OVERWRITE when the key exists."""


class ErasureNotAllowedError(WagashiError):
    """Raised by ``__delitem__`` under Policy.NO_ERASE."""
