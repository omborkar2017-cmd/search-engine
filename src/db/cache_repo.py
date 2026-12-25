import json
import asyncpg
from config import settings
from models import SearchResultItem


class CacheRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    @staticmethod
    @staticmethod
    def build_key(normalized_tokens: list[str]) -> str:
        """Builds a deterministic cache key from sorted, unique tokens."""
        return " ".join(sorted(set(normalized_tokens)))

    async def get_cached_results(
        self, cache_key: str
    ) -> list[SearchResultItem] | None:
        """Returns cached SearchResultItems if present and not expired; otherwise None."""
        ttl_seconds = getattr(settings, "cache_ttl_seconds", 3600)

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT response_json
                FROM query_cache
                WHERE cache_key = $1
                  AND created_at >= NOW() - ($2 * INTERVAL '1 second');
                """,
                cache_key,
                ttl_seconds,
            )

        if not row:
            return None

        raw_data = row["response_json"]
        if isinstance(raw_data, str):
            raw_data = json.loads(raw_data)

        return [SearchResultItem.model_validate(item) for item in raw_data]

    async def set_cached_results(
        self, cache_key: str, results: list[SearchResultItem]
    ) -> None:
        """Inserts or refreshes a cached search response in JSONB format."""
        payload = json.dumps([item.model_dump() for item in results])

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO query_cache (cache_key, response_json, created_at)
                VALUES ($1, $2::jsonb, NOW())
                ON CONFLICT (cache_key) DO UPDATE
                SET response_json = EXCLUDED.response_json,
                    created_at = NOW();
                """,
                cache_key,
                payload,
            )

    async def clear_expired(self) -> int:
        """Deletes expired cache rows to keep the 500 MB free tier lean."""
        ttl_seconds = getattr(settings, "cache_ttl_seconds", 3600)

        async with self.pool.acquire() as conn:
            status = await conn.execute(
                """
                DELETE FROM query_cache
                WHERE created_at < NOW() - ($1 * INTERVAL '1 second');
                """,
                ttl_seconds,
            )
        # asyncpg returns strings like "DELETE 3"
        return int(status.split()[-1])