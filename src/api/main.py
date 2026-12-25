from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query
from db.cache_repo import CacheRepository
from db.connection import db
from db.frontier_repo import FrontierRepository
from db.lexical_repo import LexicalRepository
from db.vector_repo import VectorRepository
from ingestion.embedder import TextEmbedder
from models import SearchResponse
from search.engine import SearchEngine

engine: SearchEngine | None = None
vector_repo: VectorRepository | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global engine, vector_repo
    await db.connect()
    await db.init_schema()

    lexical_repo = LexicalRepository(db.pool)
    vector_repo = VectorRepository(db.pool)
    frontier_repo = FrontierRepository(db.pool)
    cache_repo = CacheRepository(db.pool)
    embedder = TextEmbedder()

    engine = SearchEngine(
        lexical_repo=lexical_repo,
        vector_repo=vector_repo,
        frontier_repo=frontier_repo,
        cache_repo=cache_repo,
        embedder=embedder,
    )
    yield
    await db.disconnect()


app = FastAPI(
    title="search-engine-v2",
    description="Public read-only hybrid search API (BM25 + pgvector + Centrality + RRF).",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health():
    if not db.pool:
        raise HTTPException(status_code=503, detail="Database not initialized.")

    async with db.pool.acquire() as conn:
        await conn.fetchval("SELECT 1;")

    return {"status": "ok"}


@app.get("/search", response_model=SearchResponse)
async def search(
    q: str = Query(..., min_length=1, max_length=200, description="Search query string"),
    limit: int = Query(10, ge=1, le=50, description="Max results to return"),
):
    if not engine:
        raise HTTPException(status_code=503, detail="Search engine not initialized.")

    return await engine.search(query=q, limit=limit)