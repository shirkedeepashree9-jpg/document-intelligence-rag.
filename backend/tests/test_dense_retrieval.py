import math
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

import pytest
from qdrant_client import models

from nova_docintel.embeddings.cache import CachedEmbeddings
from nova_docintel.embeddings.provider import MiniLMProvider, Vector, _load_model
from nova_docintel.retrieval.dense import AccessScope, ChunkSource, DenseIndex, connect_qdrant

LOCAL_MODEL = Path(__file__).resolve().parents[2] / "data/local/minilm"


class FixtureProvider:
    model_id = "fixture"
    revision = "rev-1"
    dimension = 384
    preprocessing = "test-normalization-v1"

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], int]] = []

    def embed(self, texts: Sequence[str], *, batch_size: int) -> list[Vector]:
        self.calls.append((list(texts), batch_size))
        return [[1.0, *([0.0] * (self.dimension - 1))] for _ in texts]


def source(
    label: str, *, role: str = "Planner", classification: str = "Synthetic training data",
    version: str = "2.0", status: str = "current",
) -> ChunkSource:
    return ChunkSource(
        document_id="NOV-MNT-NVM-101", artifact_id=f"NOV-MNT-NVM-101-v{version}",
        chunk_id=label, version=version, document_status=status, page_number=2,
        text=f"Synthetic content {label}", classification=classification, authorized_roles=[role],
    )


def test_cache_persists_and_keys_by_revision_and_preprocessing(tmp_path: Path) -> None:
    db = tmp_path / "cache.sqlite3"
    provider = FixtureProvider()
    with closing(CachedEmbeddings(db, provider, batch_size=3)) as cache:
        vectors = cache.encode(["same", "other", "same"])
        assert len(vectors) == 3 and vectors[0] == vectors[2]
        assert len(vectors[0]) == 384 and math.hypot(*vectors[0]) == 1
        assert provider.calls == [(["same", "other"], 3)]

    fresh_provider = FixtureProvider()
    with closing(CachedEmbeddings(db, fresh_provider, batch_size=1)) as cache:
        assert cache.encode(["same"]) == vectors[:1]
        assert fresh_provider.calls == []
    fresh_provider.revision = "rev-2"
    with closing(CachedEmbeddings(db, fresh_provider, batch_size=1)) as cache:
        cache.encode(["same"])
    fresh_provider.preprocessing = "test-normalization-v2"
    with closing(CachedEmbeddings(db, fresh_provider, batch_size=1)) as cache:
        cache.encode(["same"])
    assert fresh_provider.calls == [(["same"], 1), (["same"], 1)]


def test_local_qdrant_persistence_idempotence_and_deletion(tmp_path: Path) -> None:
    provider = FixtureProvider()
    cache_path = tmp_path / "cache.sqlite3"
    qdrant_path = tmp_path / "qdrant"
    original = [source("old", version="1.0", status="superseded"), source("active")]
    with (
        closing(CachedEmbeddings(cache_path, provider, batch_size=2)) as cache,
        closing(connect_qdrant(qdrant_path)) as client,
    ):
        index = DenseIndex(client, "test", cache)
        assert index.sync(original).model_dump() == {"upserted": 2, "unchanged": 0, "removed": 0}
        vectors = client.get_collection("test").config.params.vectors
        assert isinstance(vectors, models.VectorParams)
        assert vectors.size == 384 and vectors.distance == models.Distance.COSINE

    fresh_provider = FixtureProvider()
    with (
        closing(CachedEmbeddings(cache_path, fresh_provider, batch_size=2)) as cache,
        closing(connect_qdrant(qdrant_path)) as client,
    ):
        index = DenseIndex(client, "test", cache)
        assert client.count("test", exact=True).count == 2
        assert index.sync(original).model_dump() == {"upserted": 0, "unchanged": 2, "removed": 0}
        assert fresh_provider.calls == []
        assert index.sync([original[0], source("replacement")]).model_dump() == {
            "upserted": 1, "unchanged": 1, "removed": 1,
        }
        assert index.delete_document(original[0].document_id, version="1.0") == 1
        [point] = client.scroll("test", limit=10)[0]
        assert point.payload is not None and point.payload["chunk_id"] == "replacement"
        assert index.delete_document(original[0].document_id) == 1
        assert index.delete_document(original[0].document_id) == 0


def test_search_filters_before_top_k_and_requires_access(tmp_path: Path) -> None:
    current = source("current")
    archived = source("archived", version="1.0", status="superseded")
    other_role = source("different-role", role="Other")
    other_class = source("different-class", classification="Synthetic restricted")
    access = AccessScope(roles={"Planner", "Unrelated"}, classifications={"Synthetic training data"})
    with (
        closing(CachedEmbeddings(tmp_path / "cache.sqlite3", FixtureProvider(), batch_size=2)) as cache,
        closing(connect_qdrant(tmp_path / "qdrant")) as client,
    ):
        index = DenseIndex(client, "test", cache)
        index.sync([current, archived, other_role, other_class])
        [hit] = index.search("check interval", access, top_k=1)
        assert hit.source == current and hit.score == pytest.approx(1.0)
        [history] = index.search("check interval", access, top_k=1, document_id=current.document_id, version="1.0")
        assert history.source == archived
        assert index.search("check interval", access, document_id="OTHER") == []
        assert index.search("check interval", AccessScope(roles=set(), classifications=access.classifications)) == []
        assert index.search("check interval", AccessScope(roles={"Unrelated"}, classifications=access.classifications)) == []
        assert index.search("check interval", AccessScope(roles=access.roles, classifications=set())) == []


@pytest.mark.skipif(not (LOCAL_MODEL / "model.safetensors").is_file(), reason="pinned MiniLM assets are optional for offline unit tests")
def test_real_minilm_dimensions_normalization_and_input_limit() -> None:
    before = _load_model.cache_info().misses
    provider = MiniLMProvider(LOCAL_MODEL)
    vector, another = provider.embed(["Simulated seal inspection.", "Record a maintenance check."], batch_size=1)
    assert len(vector) == len(another) == 384
    assert math.hypot(*vector) == pytest.approx(1, abs=1e-5)
    assert vector != another
    separate_provider = MiniLMProvider(LOCAL_MODEL)
    with pytest.raises(ValueError, match="limit 256"):
        separate_provider.embed(["inspection " * 300], batch_size=1)
    assert _load_model.cache_info().misses == before + 1
