# Run once after crawling a batch of real pages:
# uv run python scripts/benchmark_quant.py
# Used the script to decide between bit and halfvec
import asyncio
import sys
import time

sys.path.insert(0, "src")

from db.connection import db
from db.vector_repo import VectorRepository
from ingestion.embedder import TextEmbedder

TEST_QUERIES: list[tuple[str, str]] = [
    # Python docs (asyncio & stdlib)
    ("python", "asyncio coroutines tasks and futures"),
    ("python", "asyncio synchronization primitives queues and streams"),
    ("python", "networking and interprocess communication subprocesses"),
    # FastAPI
    ("fastapi", "fastapi dependency injection and lifespan dependencies"),
    ("fastapi", "fastapi security http basic auth"),
    ("fastapi", "fastapi deployment https and uvicorn server workers"),
    ("fastapi", "fastapi custom response headers and status codes"),
    ("fastapi", "fastapi testing dependencies with overrides and websockets"),
    # Minor indexed domains (single-page targets)
    ("tools", "uv installation python package manager"),
    ("tools", "deploy fastapi app on railway cloud"),
    # Cross-domain / overlapping vocabulary (stress test for 1-bit quantization)
    ("cross", "async concurrency await and async tests"),
    ("cross", "settings environment variables and configuration"),
]


async def main() -> None:
    await db.connect()
    vector_repo = VectorRepository(db.pool)
    embedder = TextEmbedder()

    print("=== Storage Comparison ===")
    for row in await vector_repo.get_storage_stats():
        print(
            f"  {row['table_name']}: {row['total_size']} "
            f"(heap={row['heap_size']}, idx={row['index_size']})"
        )

    print("\n=== Accuracy (Overlap@10 vs halfvec) & Latency ===")
    totals_ms = {"halfvec": 0.0, "bit": 0.0, "bit_rerank": 0.0}
    bit_overlaps: list[float] = []
    rerank_overlaps: list[float] = []

    for category, query in TEST_QUERIES:
        emb = await embedder.embed_query(query)  # 1 Gemini API call per query
        mode_results: dict[str, list[str]] = {}
        mode_ms: dict[str, float] = {}

        for mode in ("halfvec", "bit", "bit_rerank"):
            t0 = time.monotonic()
            res = await vector_repo.search_vectors(emb, quant_mode=mode, limit=10)
            mode_ms[mode] = (time.monotonic() - t0) * 1000
            mode_results[mode] = [r.url for r in res]
            totals_ms[mode] += mode_ms[mode]

        baseline = set(mode_results["halfvec"])
        denom = len(baseline) or 1
        bit_overlap = len(baseline & set(mode_results["bit"])) / denom
        rerank_overlap = len(baseline & set(mode_results["bit_rerank"])) / denom

        bit_overlaps.append(bit_overlap)
        rerank_overlaps.append(rerank_overlap)

        print(f"\n[{category}] Query: {query!r}")
        print(f"  halfvec    : {mode_ms['halfvec']:6.2f} ms (baseline, {len(baseline)} results)")
        print(f"  bit        : {mode_ms['bit']:6.2f} ms | overlap@10 = {bit_overlap:.0%}")
        print(f"  bit_rerank : {mode_ms['bit_rerank']:6.2f} ms | overlap@10 = {rerank_overlap:.0%}")

        print("  --- Top 5 URLs ---")
        for rank in range(min(5, len(mode_results["halfvec"]))):
            h_url = mode_results["halfvec"][rank]
            b_url = mode_results["bit"][rank] if rank < len(mode_results["bit"]) else "-"
            r_url = mode_results["bit_rerank"][rank] if rank < len(mode_results["bit_rerank"]) else "-"
            b_mark = "✓" if b_url in baseline else "✗"
            r_mark = "✓" if r_url in baseline else "✗"
            print(f"    #{rank+1} halfvec   : {h_url}")
            print(f"       bit    [{b_mark}]: {b_url}")
            print(f"       rerank [{r_mark}]: {r_url}")

    n = len(TEST_QUERIES) or 1
    print("\n=== Summary Averages ===")
    print(f"  halfvec    : {totals_ms['halfvec'] / n:6.2f} ms avg (100% baseline)")
    print(f"  bit        : {totals_ms['bit'] / n:6.2f} ms avg | avg overlap@10 = {sum(bit_overlaps) / n:.0%}")
    print(f"  bit_rerank : {totals_ms['bit_rerank'] / n:6.2f} ms avg | avg overlap@10 = {sum(rerank_overlaps) / n:.0%}")

    await db.disconnect()


if __name__ == "__main__":
    asyncio.run(main())