import asyncpg
from config import settings
from models import SignalRankItem, TextChunk


class VectorRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def upsert_document_embeddings(
        self, url: str, chunks: list[TextChunk]
    ) -> None:
        """Stores 768-dim halfvec embeddings for a URL.
        Raw chunk text ('content') is NOT stored in PostgreSQL.
        """
        dim = settings.embedding_dim
        valid_chunks = [c for c in chunks if c.embedding is not None]

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("DELETE FROM chunks_halfvec WHERE url = $1;", url)

                if not valid_chunks:
                    return

                halfvec_rows = [
                    (url, c.chunk_index, c.embedding)
                    for c in valid_chunks
                ]

                await conn.executemany(
                    f"""
                    INSERT INTO chunks_halfvec (url, chunk_index, embedding)
                    VALUES ($1, $2, $3::halfvec({dim}));
                    """,
                    halfvec_rows,
                )

    async def search_vectors(
        self,
        query_embedding: list[float],
        limit: int = 50,
    ) -> list[SignalRankItem]:
        """Returns URL-level semantic rankings using halfvec cosine distance."""
        dim = settings.embedding_dim

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                f"""
                SELECT url, MIN(embedding <=> $1::halfvec({dim})) AS dist
                FROM chunks_halfvec
                GROUP BY url
                ORDER BY dist ASC
                LIMIT $2;
                """,
                query_embedding,
                limit,
            )

        return [
            SignalRankItem(url=row["url"], rank=idx, raw_score=1.0 / (1.0 + float(row["dist"])))
            for idx, row in enumerate(rows, start=1)
        ]

    async def get_storage_stats(self) -> dict[str, object]:
        """Returns total database size and per-table disk usage for the public schema."""
        async with self.pool.acquire() as conn:
            db_row = await conn.fetchrow(
                """
                SELECT
                    pg_database_size(current_database()) AS total_db_bytes,
                    pg_size_pretty(pg_database_size(current_database())) AS total_db_size;
                """
            )
            table_rows = await conn.fetch(
                """
                SELECT
                    relname AS table_name,
                    pg_relation_size(relid) AS heap_bytes,
                    pg_indexes_size(relid) AS index_bytes,
                    pg_total_relation_size(relid) AS total_bytes,
                    pg_size_pretty(pg_relation_size(relid)) AS heap_size,
                    pg_size_pretty(pg_indexes_size(relid)) AS index_size,
                    pg_size_pretty(pg_total_relation_size(relid)) AS total_size
                FROM pg_stat_user_tables
                WHERE schemaname = 'public'
                ORDER BY pg_total_relation_size(relid) DESC;
                """
            )
        return {
            "total_db_bytes": db_row["total_db_bytes"],
            "total_db_size": db_row["total_db_size"],
            "tables": [dict(row) for row in table_rows],
        }