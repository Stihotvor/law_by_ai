"""Clean-up of the Qdrant collections that a test made."""

from qdrant_client import QdrantClient


def drop_vectors(client: QdrantClient, alias: str) -> None:
    """Delete every collection of *alias*; Qdrant drops the alias with its collection."""
    for found in client.get_collections().collections:
        if found.name == alias or found.name.startswith(f"{alias}--"):
            client.delete_collection(found.name)
