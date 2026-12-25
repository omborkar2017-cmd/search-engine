from models import SignalRankItem
from search.ranker import RRFRanker


def test_rrf_combines_signals_and_tracks_ranks():
    ranker = RRFRanker(k=60, bm25_weight=1.0, vector_weight=1.0, centrality_weight=0.5)
    bm25 = [
        SignalRankItem(url="https://a.com", rank=1, raw_score=5.0),
        SignalRankItem(url="https://b.com", rank=2, raw_score=3.0),
    ]
    vec = [
        SignalRankItem(url="https://b.com", rank=1, raw_score=0.9),
        SignalRankItem(url="https://c.com", rank=2, raw_score=0.7),
    ]
    cent = [
        SignalRankItem(url="https://b.com", rank=1, raw_score=10.0),
    ]

    results = ranker.fuse(bm25, vec, cent, limit=3)
    assert results[0]["url"] == "https://b.com"
    assert results[0]["ranks"] == {"bm25": 2, "vector": 1, "centrality": 1}
    assert results[0]["rrf_score"] > results[1]["rrf_score"]


def test_rrf_deterministic_tie_break():
    ranker = RRFRanker(k=60, bm25_weight=1.0, vector_weight=1.0, centrality_weight=0.0)
    bm25 = [SignalRankItem(url="https://z.com", rank=1, raw_score=1.0)]
    vec = [SignalRankItem(url="https://a.com", rank=1, raw_score=1.0)]

    results = ranker.fuse(bm25, vec, [], limit=2)
    assert [r["url"] for r in results] == ["https://a.com", "https://z.com"]


def test_rrf_respects_limit():
    ranker = RRFRanker()
    bm25 = [SignalRankItem(url=f"https://{i}.com", rank=i, raw_score=1.0) for i in range(1, 15)]
    results = ranker.fuse(bm25, [], [], limit=5)
    assert len(results) == 5