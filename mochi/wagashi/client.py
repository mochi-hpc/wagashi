"""Client-side interface for the Wagashi distributed key/value store."""

import pickle

import pymargo
import pymargo.core
from mochi.bedrock.client import Client as BedrockClient
from mochi.yokan.client import Client as YokanClient
from mochi.yokan.exception import (
    Exception as YokanException,
    YOKAN_ERR_KEY_NOT_FOUND,
    YOKAN_ERR_KEY_EXISTS,
    YOKAN_ERR_BUFFER_SIZE,
)
from mochi.yokan.mode import YOKAN_MODE_CONSUME

from . import policy as _policy
from .discovery import discover_databases
from .exceptions import KeyExistsError, ErasureNotAllowedError
from .hashing import stable_hash
from .policy import Policy


class KeyValueStore:
    """A distributed key/value store spread over a set of Yokan databases.

    The store discovers the Yokan databases from a Flock group file and routes
    each string key to one database with ``hash_fn(key) % number_of_databases``.
    Values are Python objects, serialized with ``serializer`` (``pickle`` by
    default). Only single-object put/get/erase are supported.

    ``policy`` (a :class:`Policy` flag combination) changes the behaviour of
    get/put/erase; see :mod:`mochi.wagashi.policy`.

    ``buffer_size`` is an optional optimistic hint: when set, ``get`` reads
    directly into a buffer of that size, avoiding a separate RPC to query the
    value length, and only falls back to length + get if the value turns out to
    be larger than the hint.

    .. note::

        This class is not compatible with Python threads. It runs on Mochi's
        Argobots-based cooperative event loop, and a blocking call made from a
        Python (OS) thread does not yield to the Argobots scheduler, so the
        engine stops making progress (e.g. a ``Policy.BLOCKING`` read never
        wakes up). Use separate processes for concurrency instead.
    """

    def __init__(self, group_file, serializer=pickle, protocol="ofi+tcp",
                 hash_fn=stable_hash, policy=Policy.DEFAULT, buffer_size=None):
        _policy.validate(policy)
        self._serializer = serializer
        self._hash_fn = hash_fn
        self._policy = policy
        self._get_mode = _policy.get_mode(policy)
        self._put_mode = _policy.put_mode(policy)
        self._allow_erase = not (policy & Policy.NO_ERASE)
        self._buffer_size = buffer_size
        self._engine = pymargo.core.Engine(protocol, pymargo.client)
        self._owns_engine = True

        bedrock_client = BedrockClient(self._engine)
        self._yokan_client = YokanClient(engine=self._engine)

        locations = discover_databases(bedrock_client, group_file)
        if not locations:
            raise RuntimeError(
                f"No Yokan databases discovered from group file {group_file!r}")

        # Keep the Address objects alive for as long as the database handles.
        self._addresses = [self._engine.lookup(location.address)
                           for location in locations]
        self._databases = [
            self._yokan_client.make_database_handle(
                address=address, provider_id=location.provider_id)
            for address, location in zip(self._addresses, locations)]

    @property
    def num_databases(self) -> int:
        """Number of Yokan databases the store spreads keys over."""
        return len(self._databases)

    def _database_for(self, key: str):
        return self._databases[self._hash_fn(key) % len(self._databases)]

    def __setitem__(self, key: str, value):
        database = self._database_for(key)
        try:
            database.put(key=key.encode("utf-8"),
                         value=self._serializer.dumps(value),
                         mode=self._put_mode)
        except YokanException as error:
            # Raised under Policy.NO_OVERWRITE (YOKAN_MODE_NEW_ONLY).
            if error.code == YOKAN_ERR_KEY_EXISTS:
                raise KeyExistsError(key) from None
            raise

    def __getitem__(self, key: str):
        database = self._database_for(key)
        encoded = key.encode("utf-8")
        mode = self._get_mode

        # Optimistic read: skip the length RPC and read straight into a buffer
        # of the hinted size. Not used under CONSUME, where a buffer-too-small
        # read could erase the value before the length + get fallback.
        if self._buffer_size is not None and not (mode & YOKAN_MODE_CONSUME):
            buffer = bytearray(self._buffer_size)
            try:
                written = database.get(key=encoded, value=buffer, mode=mode)
                return self._serializer.loads(bytes(buffer[:written]))
            except YokanException as error:
                if error.code == YOKAN_ERR_BUFFER_SIZE:
                    pass  # value larger than the hint: fall back to length + get
                elif error.code == YOKAN_ERR_KEY_NOT_FOUND:
                    raise KeyError(key) from None
                else:
                    raise

        try:
            # Depending on the backend a missing key is reported either by a
            # None length or by a KEY_NOT_FOUND exception. Under Policy.BLOCKING
            # (YOKAN_MODE_WAIT) length blocks until the key appears.
            size = database.length(key=encoded, mode=mode)
            if size is None:
                raise KeyError(key)
            buffer = bytearray(size)
            written = database.get(key=encoded, value=buffer, mode=mode)
        except YokanException as error:
            if error.code == YOKAN_ERR_KEY_NOT_FOUND:
                raise KeyError(key) from None
            raise
        return self._serializer.loads(bytes(buffer[:written]))

    def __delitem__(self, key: str):
        if not self._allow_erase:
            raise ErasureNotAllowedError(key)
        database = self._database_for(key)
        encoded = key.encode("utf-8")
        if not database.exists(key=encoded):
            raise KeyError(key)
        database.erase(key=encoded)

    def __contains__(self, key: str) -> bool:
        return self._database_for(key).exists(key=key.encode("utf-8"))

    def shutdown(self):
        """Shut down the remote Wagashi deployment, then close this client.

        Sends a shutdown request to every daemon process backing the store. The
        daemons must have been started with remote shutdown enabled, which the
        Bedrock daemons launched by ``wagashi-start.sh`` are. After this call
        the deployment is gone and the store is no longer usable.
        """
        # Several databases can live on one process (num_databases > 1), so
        # send one shutdown per distinct process address, not per database.
        seen = set()
        for address in self._addresses:
            key = str(address)
            if key in seen:
                continue
            seen.add(key)
            address.shutdown()
        self.close()

    def close(self):
        """Finalize the owned Margo engine, closing all connections."""
        if self._owns_engine:
            self._engine.finalize()
            self._owns_engine = False

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
