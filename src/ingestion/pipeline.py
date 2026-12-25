import asyncio
from db.frontier_repo import FrontierRepository
from db.lexical_repo import LexicalRepository
from db.vector_repo import VectorRepository
from ingestion.embedder import TextEmbedder
from ingestion.fetcher import PageFetcher
from ingestion.lemmatizer import lemmatizer
from ingestion.parser import parser
from ingestion.robots import RobotsGuard
from models import CrawledDocument
from config import settings


class IngestionPipeline:
    def __init__(
        self,
        frontier_repo: FrontierRepository,
        lexical_repo: LexicalRepository,
        vector_repo: VectorRepository,
        fetcher: PageFetcher,
        embedder: TextEmbedder,
        robots: RobotsGuard | None = None,
        max_concurrent_embeds: int = settings.max_concurrent_embeds,
    ) -> None:
        self.frontier = frontier_repo
        self.lexical = lexical_repo
        self.vector = vector_repo
        self.fetcher = fetcher
        self.embedder = embedder
        self.robots = robots or RobotsGuard()
        # Limits how many workers can call the Gemini Embedding API at the exact same time
        self._embed_semaphore = asyncio.Semaphore(max_concurrent_embeds)

    async def process_url(self, url: str) -> str:
        """Processes a single URL end-to-end.

        Returns one of: 'indexed', 'unchanged', 'disallowed', or 'failed'.
        """
        try:
            # 1. Politeness check (robots.txt + per-domain delay)
            if not await self.robots.can_fetch(url):
                await self.frontier.update_status(url, "skipped")
                return "disallowed"

            await self.robots.wait_for_turn(url)

            # 2. Fetch raw HTML (Tier 1 httpx -> Tier 2 Playwright fallback)
            html, _tier = await self.fetcher.fetch(url)
            if not html:
                await self.frontier.update_status(url, "failed")
                return "failed"

            # 3. Parse into ParsedPage (paragraph-preserving text + decoupled SHA-256 hash)
            page = parser.parse(url, html)

            # 4. Always update link graph & frontier even if page text is unchanged
            if page.outgoing_links:
                await self.frontier.record_links_and_centrality(
                    source_url=url,
                    target_urls=page.outgoing_links,
                )

            # 5. Hash check: skip lemmatization, chunking, and Gemini API if unchanged
            existing_hash = await self.lexical.get_content_hash(url)
            if existing_hash and existing_hash == page.content_hash:
                await self.frontier.update_status(url, "done")
                return "unchanged"

            # 6. Lemmatize for BM25 lexical index
            term_frequencies, total_words = lemmatizer.term_frequencies(page.clean_text)

            # 7. Chunk + batch-embed (guarded by Semaphore to protect Gemini free-tier RPM)
            chunks = self.embedder.chunk_text(page.clean_text)
            async with self._embed_semaphore:
                chunks = await self.embedder.embed_chunks(chunks)

            doc = CrawledDocument(
                url=page.url,
                title=page.title,
                meta_description=page.meta_description,
                content_hash=page.content_hash,
                total_words=total_words,
                term_frequencies=term_frequencies,
                outgoing_links=page.outgoing_links,
                chunks=chunks,
            )

            # 8. Persist lexical stats/postings and vectors (halfvec)
            await self.lexical.upsert_document_terms(
                url=doc.url,
                title=doc.title,
                meta_description=doc.meta_description,
                content_hash=doc.content_hash,
                total_words=doc.total_words,
                term_frequencies=doc.term_frequencies,
            )
            await self.vector.upsert_document_embeddings(
                url=doc.url,
                chunks=doc.chunks,
            )

            await self.frontier.update_status(url, "done")
            return "indexed"

        except Exception as exc:
            print(f"[pipeline error] {url}: {exc}")
            await self.frontier.update_status(url, "failed")
            return "failed"

    async def _worker(
        self,
        worker_id: int,
        max_pages: int,
        stats: dict[str, int],
        claimed_state: dict[str, int],
        lock: asyncio.Lock,
    ) -> None:
        """Continuously claims and processes URLs until max_pages or queue is empty."""
        while True:
            async with lock:
                if claimed_state["count"] >= max_pages:
                    return
                claimed_state["count"] += 1

            url = await self.frontier.claim_next_url()
            if not url:
                return

            print(f"[worker-{worker_id}] processing {url}")
            status = await self.process_url(url)

            async with lock:
                stats[status] += 1

    async def run(self, max_pages: int = settings.max_crawl_pages, concurrency: int = settings.crawl_concurrency) -> dict[str, int]:
        """Spawns concurrent async workers to crawl up to max_pages from the frontier queue."""
        stats = {"indexed": 0, "unchanged": 0, "disallowed": 0, "failed": 0}
        claimed_state = {"count": 0}
        lock = asyncio.Lock()

        workers = [
            asyncio.create_task(
                self._worker(i + 1, max_pages, stats, claimed_state, lock)
            )
            for i in range(concurrency)
        ]
        await asyncio.gather(*workers)
        return stats