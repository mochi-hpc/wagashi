"""Wagashi: a distributed Yokan key/value store over Mochi Bedrock and Flock."""

from .client import KeyValueStore
from .discovery import DatabaseLocation, discover_databases
from .exceptions import WagashiError, KeyExistsError, ErasureNotAllowedError
from .hashing import stable_hash
from .policy import Policy

__all__ = [
    "KeyValueStore",
    "Policy",
    "DatabaseLocation",
    "discover_databases",
    "stable_hash",
    "WagashiError",
    "KeyExistsError",
    "ErasureNotAllowedError",
]
