from collections.abc import Sequence
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel
from qdrant_client import QdrantClient, models

from nova_docintel.embeddings.cache import CachedEmbeddings

from .contracts import AccessScope, ChunkSource


class DenseHit(BaseModel):
    score: float
    source: ChunkSource


class IndexResult(BaseModel):
    upserted: int
    unchanged: int
    removed: int


def connect_qdrant(path: Path, url: str | None = None, api_key: str | None = None) -> QdrantClient:
    if url:
        return QdrantClient(url=url, api_key=api_key, timeout=30)
    path.parent.mkdir(parents=True, exist_ok=True)
    return QdrantClient(path=str(path))


def _equal(field: str, value: str) -> models.FieldCondition:
    return models.FieldCondition(key=field, match=models.MatchValue(value=value))


def _any(field: str, values: Sequence[str]) -> models.FieldCondition:
    return models.FieldCondition(key=field, match=models.MatchAny(any=list(values)))


def _require_completed(result: models.UpdateResult) -> None:
    if result.status != models.UpdateStatus.COMPLETED:
        raise RuntimeError(f"Qdrant update {result.operation_id} returned {result.status}; retry from SQLite")


class DenseIndex:
    def __init__(self, client: QdrantClient, collection: str, embeddings: CachedEmbeddings) -> None:
        self.client = client
        self.collection = collection
        self.embeddings = embeddings
        dimension = embeddings.provider.dimension
        if not client.collection_exists(collection):
            client.create_collection(
                collection, vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE)
            )
        configured = client.get_collection(collection).config.params.vectors
        if (
            not isinstance(configured, models.VectorParams)
            or configured.size != dimension
            or configured.distance != models.Distance.COSINE
        ):
            raise ValueError(f"{collection} must use a single {dimension}-dimensional cosine vector")

    def sync(self, sources: Sequence[ChunkSource]) -> IndexResult:
        """Synchronize a dedicated collection against a complete SQLite snapshot."""
        if not sources:
            raise ValueError("the SQLite snapshot has no chunks; use explicit document deletion")
        desired = {
            str(uuid5(NAMESPACE_URL, f"nova-docintel:chunk:{source.chunk_id}")): {
                **source.model_dump(mode="json"), "embedding_profile": self.embeddings.profile,
            }
            for source in sources
        }
        if len(desired) != len(sources):
            raise ValueError("snapshot contains duplicate chunk IDs")
        changed = dict(desired)
        remove: list[int | str] = []
        obsolete = 0
        offset = None
        while True:
            records, offset = self.client.scroll(
                self.collection, offset=offset, limit=128, with_payload=True, with_vectors=False
            )
            for point in records:
                identity = str(point.id)
                target = desired.get(identity)
                if target is None:
                    obsolete += 1
                    remove.append(point.id)
                elif point.payload == target:
                    changed.pop(identity)
                else:
                    # Remove old payloads before replacement so stale access metadata cannot survive a failed upsert.
                    remove.append(point.id)
            if offset is None:
                break

        vectors = self.embeddings.encode([str(payload["text"]) for payload in changed.values()])
        points = [
            models.PointStruct(id=identity, vector=vector, payload=payload)
            for (identity, payload), vector in zip(changed.items(), vectors, strict=True)
        ]
        for start in range(0, len(remove), 128):
            _require_completed(self.client.delete(
                self.collection, models.PointIdsList(points=remove[start:start + 128]), wait=True
            ))
        for start in range(0, len(points), 128):
            _require_completed(self.client.upsert(self.collection, points[start:start + 128], wait=True))
        return IndexResult(upserted=len(points), unchanged=len(sources) - len(points), removed=obsolete)

    def delete_document(self, document_id: str, *, version: str | None = None) -> int:
        conditions = [_equal("document_id", document_id)]
        if version is not None:
            conditions.append(_equal("version", version))
        selected = models.Filter(must=conditions)
        count = self.client.count(self.collection, count_filter=selected, exact=True).count
        if count:
            _require_completed(self.client.delete(self.collection, models.FilterSelector(filter=selected), wait=True))
        return count

    def search(
        self, query: str, access: AccessScope, *, top_k: int = 5,
        document_id: str | None = None, version: str | None = None, include_history: bool = False,
        allowed_artifact_ids: frozenset[str] | None = None,
    ) -> list[DenseHit]:
        if not query.strip() or top_k < 1:
            raise ValueError("query must contain text and top_k must be positive")
        if not access.roles or not access.classifications or allowed_artifact_ids == frozenset():
            return []
        # Query text is transient. Only indexed synthetic passages are persisted in the embedding cache.
        [vector] = self.embeddings.provider.embed([query], batch_size=1)
        response = self.client.query_points(
            self.collection, query=vector,
            query_filter=self._search_filter(access, document_id, version, include_history, allowed_artifact_ids),
            limit=top_k, with_payload=True, with_vectors=False,
        )
        return [
            DenseHit(score=point.score, source=ChunkSource.model_validate(point.payload))
            for point in response.points
        ]

    def eligible_sources(
        self, access: AccessScope, *, document_id: str | None, version: str | None,
        include_history: bool = False,
        allowed_artifact_ids: frozenset[str] | None = None,
    ) -> list[ChunkSource]:
        if not access.roles or not access.classifications or allowed_artifact_ids == frozenset():
            return []
        selected = self._search_filter(access, document_id, version, include_history, allowed_artifact_ids)
        sources = []
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, scroll_filter=selected, offset=offset,
                limit=128, with_payload=True, with_vectors=False,
            )
            sources.extend(ChunkSource.model_validate(point.payload) for point in points)
            if offset is None:
                return sources

    def _search_filter(
        self, access: AccessScope, document_id: str | None, version: str | None, include_history: bool,
        allowed_artifact_ids: frozenset[str] | None,
    ) -> models.Filter:
        conditions = [
            _equal("embedding_profile", self.embeddings.profile),
            _any("authorized_roles", sorted(access.roles)),
            _any("classification", sorted(access.classifications)),
        ]
        if document_id is not None:
            conditions.append(_equal("document_id", document_id))
        if allowed_artifact_ids is not None:
            conditions.append(_any("artifact_id", sorted(allowed_artifact_ids)))
        if version is not None:
            conditions.append(_equal("version", version))
        elif not include_history:
            conditions.append(_any("document_status", ("current", "issued")))
        return models.Filter(must=conditions)
