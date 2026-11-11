"""Discovery of Yokan databases from a Flock group file.

Wagashi uses the Bedrock client to build a service group handle from the Flock
group file written by the daemons. It then reads each process's configuration and
collects every Yokan provider. Each Yokan provider hosts one local database, so a
database is identified by the pair (process address, Yokan provider id).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DatabaseLocation:
    """Location of a single Yokan database: a process address and provider id."""

    address: str
    provider_id: int


def discover_databases(bedrock_client, group_file: str):
    """Return the sorted list of Yokan database locations in the service group.

    The list is sorted by (address, provider_id) so every client that reads the
    same group computes the same order, which is required for the modulo routing
    to agree across clients.
    """
    group = bedrock_client.make_service_group_handle_from_flock(group_file)
    locations = []
    for index in range(len(group)):
        process = group[index]
        config = process.config
        for provider in config.get("providers", []):
            if provider.get("type") == "yokan":
                locations.append(DatabaseLocation(
                    address=process.address,
                    provider_id=int(provider["provider_id"])))
    locations.sort(key=lambda location: (location.address, location.provider_id))
    return locations
