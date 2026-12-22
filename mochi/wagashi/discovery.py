"""Discovery of Yokan databases from a Flock group file.

Wagashi uses the Bedrock client to build a service group handle from the Flock
group file written by the daemons. It then selects every Yokan provider in the
group. Each Yokan provider hosts one local database, so a database is one
provider.

The databases are sorted by ``(rank, provider_id)``. The Flock rank is stable: it
is the same on every job. The process address is not stable, because the daemons
get new ports each time they start. A stable order keeps the key-to-database
mapping (``hash(key) % number_of_databases``) the same across a restart. Snapshot
and restore need that stability, or a key would route to a different database than
the one that holds its data.
"""


def discover_databases(group_handle):
    """Return the group's Yokan providers, sorted by ``(rank, provider_id)``.

    ``group_handle`` is a Bedrock ``ServiceGroupHandle``. Each returned item is a
    ``ProviderInfo`` with ``rank``, ``provider_id``, ``address``, ``name``,
    ``type`` and ``tags``.
    """
    collection = group_handle.select(type="yokan")
    providers = [collection[i] for i in range(len(collection))]
    providers.sort(key=lambda p: (p.rank, p.provider_id))
    return providers
