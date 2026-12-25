# Run locally:
#   uv run python scripts/run_crawl.py
# Or inside Docker (when the crawler profile is enabled):
#   docker compose --profile crawler run --rm crawler
import asyncio
import sys

sys.path.insert(0, "src")

from config import settings
from db.connection import db
from db.frontier_repo import FrontierRepository
from db.lexical_repo import LexicalRepository
from db.vector_repo import VectorRepository
from ingestion.embedder import TextEmbedder
from ingestion.fetcher import PageFetcher
from ingestion.pipeline import IngestionPipeline

# Replace or extend with your target seed URLs
SEED_URLS: list[str] = [
    "https://docs.python.org/3/library/asyncio.html",
    "https://fastapi.tiangolo.com/",
]


async def main() -> None:
    await db.connect()
    try:
        await db.init_schema()

        frontier_repo = FrontierRepository(db.pool)
        lexical_repo = LexicalRepository(db.pool)
        vector_repo = VectorRepository(db.pool)
        fetcher = PageFetcher()
        embedder = TextEmbedder()

        pipeline = IngestionPipeline(
            frontier_repo=frontier_repo,
            lexical_repo=lexical_repo,
            vector_repo=vector_repo,
            fetcher=fetcher,
            embedder=embedder,
        )

        # Reset any interrupted 'processing' rows & enqueue seed URLs
        await frontier_repo.seed_urls(SEED_URLS)

        stats = await pipeline.run(
            max_pages=settings.max_crawl_pages,
            concurrency=settings.crawl_concurrency,
        )
        print(f"Crawl finished: {stats}")
    finally:
        await db.disconnect()


if __name__ == "__main__":
    asyncio.run(main())