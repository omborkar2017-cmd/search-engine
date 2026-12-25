from unittest.mock import AsyncMock
from fastapi.testclient import TestClient
import api.main as main_module
from models import SearchResponse, SearchResultItem

client = TestClient(main_module.app, raise_server_exceptions=False)


def test_health_returns_503_when_uninitialized(monkeypatch):
    monkeypatch.setattr(main_module.db, "pool", None)
    resp = client.get("/health")
    assert resp.status_code == 503


def test_search_validation_rejects_empty_and_too_long_query(monkeypatch):
    monkeypatch.setattr(main_module, "engine", AsyncMock())

    assert client.get("/search", params={"q": ""}).status_code == 422
    assert client.get("/search", params={"q": "a" * 201}).status_code == 422
    assert client.get("/search", params={"q": "python", "limit": 0}).status_code == 422
    assert client.get("/search", params={"q": "python", "limit": 51}).status_code == 422


def test_search_returns_valid_response(monkeypatch):
    mock_engine = AsyncMock()
    mock_engine.search.return_value = SearchResponse(
        query="python async",
        normalized_tokens=["python", "async"],
        cache_hit=False,
        latency_ms=12.5,
        results=[
            SearchResultItem(
                url="https://docs.python.org/3/library/asyncio.html",
                title="asyncio",
                description="Async I/O",
                rrf_score=0.032,
                lexical_rank=1,
                vector_rank=1,
                centrality_rank=2,
                in_degree=5,
            )
        ],
    )
    monkeypatch.setattr(main_module, "engine", mock_engine)

    resp = client.get("/search", params={"q": "python async", "limit": 5})
    assert resp.status_code == 200
    data = resp.json()
    assert data["query"] == "python async"
    assert len(data["results"]) == 1
    mock_engine.search.assert_awaited_once_with(query="python async", limit=5)