import os
import pytest
from db.connection import db
from ingestion.embedder import TextEmbedder

pytestmark = pytest.mark.integration


async def test_supabase_connection_and_schema():
    if os.getenv("SUPABASE_DB_URL", "").startswith("postgresql://test:"):
        pytest.skip("Skipping live DB test (dummy credentials active)")

    await db.connect()
    try:
        async with db.pool.acquire() as conn:
            assert await conn.fetchval("SELECT 1;") == 1
            exists = await conn.fetchval(
                "SELECT to_regclass('public.chunks_halfvec') IS NOT NULL;"
            )
            assert exists is True
    finally:
        await db.disconnect()


async def test_gemini_embedder_live():
    if os.getenv("GEMINI_API_KEY") == "test-dummy-key":
        pytest.skip("Skipping live Gemini test (dummy key active)")

    embedder = TextEmbedder()
    vec = await embedder.embed_query("python asyncio")
    assert len(vec) == embedder.dim