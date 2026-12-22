"""Client-side interface for the Wagashi distributed key/value store."""

import glob
import os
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

# One snapshot sub-directory per database. The Bedrock snapshot/restore API
# expands the {rank} and {provider_id} tokens for each provider. The tokens are
# the stable identity of a shard, so the directory names agree across a restart.
_SHARD_TEMPLATE = "shard-{rank}-{provider_id}"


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

        # Keep the group handle: snapshot() and restore() select the Yokan
        # providers from it again.
        self._group = bedrock_client.make_service_group_handle_from_flock(
            group_file)
        providers = discover_databases(self._group)
        if not providers:
            raise RuntimeError(
                f"No Yokan databases discovered from group file {group_file!r}")

        # Keep the Address objects alive for as long as the database handles.
        self._addresses = [self._engine.lookup(provider.address)
                           for provider in providers]
        self._databases = [
            self._yokan_client.make_database_handle(
                address=address, provider_id=provider.provider_id)
            for address, provider in zip(self._addresses, providers)]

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

    def snapshot(self, backup_dir, remove_source=False):
        """Copy every database to ``backup_dir`` on a persistent file system.

        Each daemon writes its databases to node-local storage. At the end of a
        job that storage is lost, so this method copies the databases to a shared
        file system (for example the machine's parallel file system). Call it
        before you shut the deployment down.

        The method writes one sub-directory per database, named
        ``shard-<rank>-<provider_id>``, under ``backup_dir``. The daemons do the
        copies, and the Bedrock group runs them at the same time. Restore the data
        later with :meth:`restore`.

        If ``remove_source`` is false (the default) the databases stay live and
        the store stays usable. If ``remove_source`` is true each database is
        destroyed after its copy, so the store is no longer usable.
        """
        dest = os.path.join(backup_dir, _SHARD_TEMPLATE)
        self._group.select(type="yokan").snapshot(
            dest, remove_source=remove_source)

    def restore(self, backup_dir, local_dir):
        """Restore every database from ``backup_dir`` into node-local storage.

        Call this on a new, empty deployment, before you use the store. The new
        deployment must have the same number of databases as the snapshot. The
        method copies each snapshot from ``backup_dir`` to ``local_dir`` on the
        daemon's node and attaches it, so the store holds the data again.

        ``backup_dir`` is the directory that :meth:`snapshot` wrote. ``local_dir``
        is the node-local root for the restored files; each database uses
        ``<local_dir>/shard-<rank>-<provider_id>``.
        """
        shards = glob.glob(os.path.join(backup_dir, "shard-*"))
        if len(shards) != self.num_databases:
            raise RuntimeError(
                f"snapshot in {backup_dir!r} has {len(shards)} databases, but "
                f"this deployment has {self.num_databases}; the key-to-database "
                f"mapping would not line up")
        src = os.path.join(backup_dir, _SHARD_TEMPLATE)
        new_root = os.path.join(local_dir, _SHARD_TEMPLATE)
        self._group.select(type="yokan").restore(
            src, config={"new_root": new_root})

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
