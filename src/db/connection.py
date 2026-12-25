import asyncpg
from pgvector.asyncpg import register_vector
from config import settings


class DatabasePool:
    def __init__(self) -> None:
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        async def _init_conn(conn: asyncpg.Connection) -> None:
            await conn.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            schema = await conn.fetchval(
                """
                SELECT n.nspname
                FROM pg_extension e
                JOIN pg_namespace n ON n.oid = e.extnamespace
                WHERE e.extname = 'vector';
                """
            )
            await register_vector(conn, schema=schema)

        self.pool = await asyncpg.create_pool(
            dsn=settings.supabase_db_url,
            min_size=1,
            max_size=10,
            statement_cache_size=0,
            init=_init_conn,
        )

    async def disconnect(self) -> None:
        if self.pool:
            await self.pool.close()

    async def init_schema(self) -> None:
        if not self.pool:
            raise RuntimeError("Database pool is not connected.")

        dim = settings.embedding_dim
        ddl = f"""
        CREATE EXTENSION IF NOT EXISTS vector;

        CREATE TABLE IF NOT EXISTS crawl_frontier (
            url TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'pending',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE TABLE IF NOT EXISTS inverted_index (
            word TEXT NOT NULL,
            url TEXT NOT NULL,
            frequency INTEGER NOT NULL,
            PRIMARY KEY (word, url)
        );
        CREATE INDEX IF NOT EXISTS idx_inverted_word ON inverted_index (word);

        CREATE TABLE IF NOT EXISTS graph_edges (
            source_url TEXT NOT NULL,
            target_url TEXT NOT NULL,
            PRIMARY KEY (source_url, target_url)
        );

        CREATE TABLE IF NOT EXISTS page_lengths (
            url TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            meta_description TEXT DEFAULT '',
            content_hash TEXT DEFAULT '',
            total_words INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS page_metrics (
            url TEXT PRIMARY KEY,
            in_degree_score INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS chunks_halfvec (
            id BIGSERIAL PRIMARY KEY,
            url TEXT NOT NULL REFERENCES page_lengths(url) ON DELETE CASCADE,
            chunk_index INTEGER NOT NULL,
            embedding halfvec({dim}) NOT NULL,
            UNIQUE (url, chunk_index)
        );
        CREATE INDEX IF NOT EXISTS idx_chunks_halfvec_hnsw
            ON chunks_halfvec USING hnsw (embedding halfvec_cosine_ops);

        -- Naive exact/normalized query cache table
        CREATE TABLE IF NOT EXISTS query_cache (
            cache_key TEXT PRIMARY KEY,
            response_json JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        """
        async with self.pool.acquire() as conn:
            await conn.execute(ddl)


db = DatabasePool()