from collections import defaultdict
from models import SignalRankItem
from config import settings


class RRFRanker:
    """Fuses BM25, Vector, and Centrality ranked lists using Reciprocal Rank Fusion."""

    def __init__(
        self,
        k: int = settings.rrf_k,
        bm25_weight: float = settings.rrf_weight_lexical,
        vector_weight: float = settings.rrf_weight_vector,
        centrality_weight: float = settings.rrf_weight_centrality,
    ) -> None:
        self.k = k
        self.weights = {
            "bm25": bm25_weight,
            "vector": vector_weight,
            "centrality": centrality_weight,
        }

    def fuse(
        self,
        bm25_results: list[SignalRankItem],
        vector_results: list[SignalRankItem],
        centrality_results: list[SignalRankItem],
        limit: int = 10,
    ) -> list[dict[str, float | str | dict[str, int]]]:
        """Returns top URLs sorted by combined RRF score with per-signal rank breakdown."""
        scores: dict[str, float] = defaultdict(float)
        signal_ranks: dict[str, dict[str, int]] = defaultdict(dict)

        signals = [
            ("bm25", bm25_results),
            ("vector", vector_results),
            ("centrality", centrality_results),
        ]

        for name, items in signals:
            weight = self.weights[name]
            for item in items:
                scores[item.url] += weight * (1.0 / (self.k + item.rank))
                signal_ranks[item.url][name] = item.rank

        # Deterministic tie-break: highest RRF score first, then URL alphabetically
        sorted_urls = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))

        return [
            {
                "url": url,
                "rrf_score": round(score, 6),
                "ranks": signal_ranks[url],
            }
            for url, score in sorted_urls[:limit]
        ]


ranker = RRFRanker()