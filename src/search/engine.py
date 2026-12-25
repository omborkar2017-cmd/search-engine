import time
from db.cache_repo import CacheRepository
from db.frontier_repo import FrontierRepository
from db.lexical_repo import LexicalRepository
from db.vector_repo import VectorRepository
from ingestion.embedder import TextEmbedder
from ingestion.lemmatizer import lemmatizer
from models import SearchResponse, SearchResultItem
from search.ranker import RRFRanker, ranker as default_ranker


class SearchEngine:
    """Orchestrates query lemmatization, TTL caching, hybrid retrieval, and RRF fusion."""

    def __init__(
        self,
        lexical_repo: LexicalRepository,
        vector_repo: VectorRepository,
        frontier_repo: FrontierRepository,
        cache_repo: CacheRepository,
        embedder: TextEmbedder,
        ranker: RRFRanker = default_ranker,
    ) -> None:
        self.lexical = lexical_repo
        self.vector = vector_repo
        self.frontier = frontier_repo
        self.cache = cache_repo
        self.embedder = embedder
        self.ranker = ranker

    async def search(
        self,
        query: str,
        limit: int = 10,
        candidate_limit: int = 50,
    ) -> SearchResponse:
        """Executes a hybrid search query with cache-first lookup."""
        t0 = time.monotonic()

        # 1. Normalize & lemmatize query terms
        normalized_tokens = lemmatizer.normalize(query)
        if not normalized_tokens:
            return SearchResponse(
                query=query,
                normalized_tokens=[],
                cache_hit=False,
                latency_ms=round((time.monotonic() - t0) * 1000, 2),
                results=[],
            )

        # 2. Cache check using exact deterministic key
        cache_key = self.cache.build_key(normalized_tokens)
        cached_items = await self.cache.get_cached_results(cache_key)
        if cached_items is not None:
            return SearchResponse(
                query=query,
                normalized_tokens=normalized_tokens,
                cache_hit=True,
                latency_ms=round((time.monotonic() - t0) * 1000, 2),
                results=cached_items[:limit],
            )

        # 3. Lexical BM25 search + query embedding
        bm25_results = await self.lexical.search_bm25(
            query_terms=normalized_tokens, limit=candidate_limit
        )
        query_embedding = await self.embedder.embed_query(query)

        # 4. Vector search (halfvec)
        vector_results = await self.vector.search_vectors(
            query_embedding=query_embedding,
            limit=candidate_limit,
        )

        # 5. Candidate-scoped centrality ranking
        candidate_urls = list(
            {item.url for item in bm25_results} | {item.url for item in vector_results}
        )
        centrality_results, in_degree_map = await self.frontier.rank_candidates_by_centrality(
            candidate_urls
        )

        # 6. Reciprocal Rank Fusion
        fused = self.ranker.fuse(
            bm25_results=bm25_results,
            vector_results=vector_results,
            centrality_results=centrality_results,
            limit=limit,
        )

        # 7. Attach title & meta_description from page_lengths
        top_urls = [item["url"] for item in fused]
        metadata_map = await self.lexical.get_page_metadata(top_urls)

        result_items: list[SearchResultItem] = []
        for item in fused:
            url = item["url"]
            ranks = item["ranks"]
            title, meta_description = metadata_map.get(url, ("", ""))
            result_items.append(
                SearchResultItem(
                    url=url,
                    title=title,
                    description=meta_description,
                    rrf_score=item["rrf_score"],
                    lexical_rank=ranks.get("bm25"),
                    vector_rank=ranks.get("vector"),
                    centrality_rank=ranks.get("centrality"),
                    in_degree=in_degree_map.get(url, 0),
                )
            )

        # 8. Store in TTL query cache
        await self.cache.set_cached_results(cache_key, result_items)

        return SearchResponse(
            query=query,
            normalized_tokens=normalized_tokens,
            cache_hit=False,
            latency_ms=round((time.monotonic() - t0) * 1000, 2),
            results=result_items,
        )