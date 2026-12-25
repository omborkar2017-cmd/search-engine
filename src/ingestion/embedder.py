import asyncio
import math
import time
from collections import deque
from google import genai
from google.genai import types
from google.genai.errors import ClientError
from langchain_text_splitters import RecursiveCharacterTextSplitter
from config import settings
from models import TextChunk


def _l2_normalize(vec: list[float]) -> list[float]:
    """Scales a vector to unit length so cosine distance works accurately on 768-dim MRL vectors."""
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        return vec
    return [x / norm for x in vec]


def _estimate_tokens(text: str) -> int:
    """Rough safe estimate (~1.6 tokens per word for English + code/docs)."""
    return max(1, int(len(text.split()) * 1.6))


class TextEmbedder:
    def __init__(
        self,
        model_name: str | None = None,
        dim: int | None = None,
        chunk_size: int = settings.chunk_size_words,
        chunk_overlap: int = settings.chunk_overlap_words,
        rpm_limit: int = settings.rpm_limit,       # Requests per minute (safe margin)
        tpm_limit: int = settings.tpm_limit,     # Tokens per minute (under Gemini's 30k free tier)
        rpd_limit: int = settings.rpd_limit,      # Requests per day
    ) -> None:
        self.model_name = model_name or settings.embedding_model
        self.dim = dim or settings.embedding_dim
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            length_function=lambda s: len(s.split()),
            separators=["\n\n", "\n", ". ", " ", ""],
        )

        # Rate-limit state (mirrors RobotsGuard's lock + delay pattern)
        self._lock = asyncio.Lock()
        self._rpm_delay = 60.0 / rpm_limit
        self._tpm_limit = tpm_limit
        self._rpd_limit = rpd_limit
        self._last_request_time: float = 0.0
        self._daily_requests: int = 0
        self._token_window: deque[tuple[float, int]] = deque()  # (timestamp, tokens)

    async def _wait_for_turn(self, est_tokens: int) -> None:
        """Waits until RPM, TPM, and RPD budgets allow sending this batch."""
        async with self._lock:
            # 1. RPD check (fail fast instead of wasting retries)
            if self._daily_requests >= self._rpd_limit:
                raise RuntimeError(
                    f"Daily embedding request limit reached ({self._rpd_limit} RPD)."
                )

            # 2. RPM check (exact same pattern as RobotsGuard.wait_for_turn)
            now = time.monotonic()
            elapsed = now - self._last_request_time
            if elapsed < self._rpm_delay:
                await asyncio.sleep(self._rpm_delay - elapsed)

            # 3. TPM check (drop entries older than 60s, wait if over budget)
            while True:
                now = time.monotonic()
                while self._token_window and (now - self._token_window[0][0]) >= 60.0:
                    self._token_window.popleft()

                used_tokens = sum(t for _, t in self._token_window)
                if used_tokens + est_tokens <= self._tpm_limit or not self._token_window:
                    break

                # Wait just until the oldest entry expires from the 60s window
                wait = 60.0 - (now - self._token_window[0][0]) + 0.5
                print(
                    f"[embedder] TPM budget {used_tokens}/{self._tpm_limit}, "
                    f"waiting {wait:.1f}s for next batch (~{est_tokens} tokens)..."
                )
                await asyncio.sleep(wait)

            # Record this request against all 3 budgets
            stamp = time.monotonic()
            self._last_request_time = stamp
            self._daily_requests += 1
            self._token_window.append((stamp, est_tokens))

    def _split_batches_by_tokens(
        self, texts: list[str], max_batch_tokens: int = 15000, max_batch_items: int = 100
    ) -> list[list[str]]:
        """Groups chunks into batches that stay under both max_batch_tokens and max_batch_items."""
        batches: list[list[str]] = []
        current_batch: list[str] = []
        current_tokens = 0

        for text in texts:
            est = _estimate_tokens(text)
            if current_batch and (
                current_tokens + est > max_batch_tokens
                or len(current_batch) >= max_batch_items
            ):
                batches.append(current_batch)
                current_batch = []
                current_tokens = 0

            current_batch.append(text)
            current_tokens += est

        if current_batch:
            batches.append(current_batch)
        return batches

    def chunk_text(self, text: str) -> list[TextChunk]:
        """Splits clean page text along paragraph/sentence boundaries into in-memory TextChunks."""
        if not text or not text.strip():
            return []

        raw_chunks = self.splitter.split_text(text)
        return [
            TextChunk(chunk_index=i, content=chunk)
            for i, chunk in enumerate(raw_chunks)
        ]

    def _embed_sync(self, texts: list[str], task_type: str) -> list[list[float]]:
        """Calls Gemini Embedding API synchronously with retry/backoff on occasional 429s."""
        for attempt in range(4):
            try:
                response = self.client.models.embed_content(
                    model=self.model_name,
                    contents=texts,
                    config=types.EmbedContentConfig(
                        task_type=task_type,
                        output_dimensionality=self.dim,
                    ),
                )
                return [_l2_normalize(list(emb.values)) for emb in response.embeddings]
            except ClientError as exc:
                if "429" not in str(exc) or attempt == 3:
                    raise
                wait = 15 * (attempt + 1)
                print(f"[embedder] 429 hit, sleeping {wait}s (attempt {attempt + 1}/4)...")
                time.sleep(wait)

    async def embed_chunks(self, chunks: list[TextChunk]) -> list[TextChunk]:
        """Attaches 768-dim embeddings to TextChunks in token-aware, rate-limited batches."""
        if not chunks:
            return []

        texts = [c.content for c in chunks]
        batches = self._split_batches_by_tokens(texts)
        all_vectors: list[list[float]] = []

        for batch in batches:
            est_tokens = sum(_estimate_tokens(t) for t in batch)
            await self._wait_for_turn(est_tokens)
            vectors = await asyncio.to_thread(
                self._embed_sync, batch, "RETRIEVAL_DOCUMENT"
            )
            all_vectors.extend(vectors)

        for chunk, vec in zip(chunks, all_vectors):
            chunk.embedding = vec
        return chunks

    async def embed_query(self, query: str) -> list[float]:
        """Embeds a single user search query for retrieval."""
        await self._wait_for_turn(_estimate_tokens(query))
        vectors = await asyncio.to_thread(
            self._embed_sync, [query], "RETRIEVAL_QUERY"
        )
        return vectors[0]