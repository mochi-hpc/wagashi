"""Client-side interface for the Wagashi distributed key/value store."""

import pickle

import pymargo
import pymargo.core
from mochi.bedrock.client import Client as BedrockClient
from mochi.yokan.client import Client as YokanClient
from mochi.yokan.exception import Exception as YokanException, YOKAN_ERR_KEY_NOT_FOUND

from .discovery import discover_databases
from .hashing import stable_hash


class KeyValueStore:
    """A distributed key/value store spread over a set of Yokan databases.

    The store discovers the Yokan databases from a Flock group file and routes
    each string key to one database with ``hash_fn(key) % number_of_databases``.
    Values are Python objects, serialized with ``serializer`` (``pickle`` by
    default). Only single-object put/get/erase are supported.
    """

    def __init__(self, group_file, serializer=pickle, protocol="ofi+tcp",
                 hash_fn=stable_hash):
        self._serializer = serializer
        self._hash_fn = hash_fn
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
        database.put(key=key.encode("utf-8"),
                     value=self._serializer.dumps(value))

    def __getitem__(self, key: str):
        database = self._database_for(key)
        encoded = key.encode("utf-8")
        try:
            # Depending on the backend a missing key is reported either by a
            # None length or by a KEY_NOT_FOUND exception.
            size = database.length(key=encoded)
            if size is None:
                raise KeyError(key)
            buffer = bytearray(size)
            written = database.get(key=encoded, value=buffer)
        except YokanException as error:
            if error.code == YOKAN_ERR_KEY_NOT_FOUND:
                raise KeyError(key) from None
            raise
        return self._serializer.loads(bytes(buffer[:written]))

    def __delitem__(self, key: str):
        database = self._database_for(key)
        encoded = key.encode("utf-8")
        if not database.exists(key=encoded):
            raise KeyError(key)
        database.erase(key=encoded)

    def __contains__(self, key: str) -> bool:
        return self._database_for(key).exists(key=key.encode("utf-8"))

    def close(self):
        """Finalize the owned Margo engine, closing all connections."""
        if self._owns_engine:
            self._engine.finalize()
            self._owns_engine = False

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()
