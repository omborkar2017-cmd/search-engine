# search-engine

[![CI](https://github.com/omborkar2017-cmd/search-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/omborkar2017-cmd/search-engine/actions/workflows/ci.yml)

A hybrid web search engine built with Python 3.13, `uv`, FastAPI, Supabase PostgreSQL (`pgvector`), and the Gemini Embedding API. It combines lexical Okapi BM25, dense `halfvec(768)` vector retrieval, and link-graph centrality through Reciprocal Rank Fusion (RRF), backed by a tiered `httpx`/Playwright crawler and PostgreSQL TTL query caching.

---

## Architecture & Hybrid Ranking

```text
Ingestion:
  Seed URLs -> crawl_frontier (SKIP LOCKED) -> RobotsGuard -> PageFetcher (httpx -> Playwright)
            -> HTMLParser (clean text + SHA-256 hash + links)
            -> graph_edges & page_metrics (in-degree)
            -> [if content_hash changed]
                 ├─ TextLemmatizer (simplemma) -> inverted_index + page_lengths
                 └─ TextEmbedder (Gemini 768-dim L2-norm) -> chunks_halfvec (HNSW)

Query:
  GET /search?q=... -> TextLemmatizer -> query_cache (TTL hit -> return)
                    -> [cache miss]
                         ├─ BM25 (inverted_index + page_lengths + coordination factor)
                         ├─ Vector Search (chunks_halfvec cosine distance via HNSW)
                         └─ Centrality (candidate-scoped page_metrics.in_degree_score)
                    -> RRFRanker (k=60) -> attach metadata -> query_cache -> JSON response
```

### Ingestion Pipeline
- **Frontier & Concurrency (`src/ingestion/pipeline.py`, `src/db/frontier_repo.py`)**: Async worker tasks claim pending URLs from `crawl_frontier` using `SELECT ... FOR UPDATE SKIP LOCKED`. On startup, `seed_urls` resets any interrupted `processing` rows back to `pending` for crash recovery.
- **Politeness (`src/ingestion/robots.py`)**: `RobotsGuard` fetches and caches `robots.txt` per origin, enforces per-domain crawl delays via async locks, and fails closed on `401`/`403`/`5xx` or network errors.
- **Tiered Fetching (`src/ingestion/fetcher.py`)**:
  - **Tier 1 (`httpx`)**: Fast async HTML fetch with redirect handling and `text/html` validation.
  - **Tier 2 (`Playwright`)**: Headless Chromium fallback triggered automatically when an empty SPA mount root (`#root`, `#app`, `#__next`, `#__nuxt`) is detected or stripped main body text is under 150 characters. Images, stylesheets, fonts, and media requests are aborted to limit memory and bandwidth.
  - **Tier 3 (Opt-in UI Expansion)**: Enabled via `ENABLE_UI_EXPANSION=true`; hovers navigation controls to expose dynamically mounted SPA routes.
- **Parsing & Incremental Hashing (`src/ingestion/parser.py`)**: Extracts `<title>`, `<meta name="description">`, and normalized outgoing links (preserving SPA `#/` hash routes) before removing boilerplate tags (`script`, `style`, `noscript`, `svg`, `iframe`, `nav`, `header`, `footer`, `aside`). Computes a whitespace-collapsed SHA-256 `content_hash`. Link graph edges are always updated, while unchanged pages skip lemmatization, chunking, and embedding API calls.
- **Chunking & Embeddings (`src/ingestion/embedder.py`)**: Splits clean text along paragraph and sentence boundaries (`RecursiveCharacterTextSplitter`, 400-word chunks with 60-word overlap) and embeds batches using Gemini `gemini-embedding-001` (`RETRIEVAL_DOCUMENT`, 768 dimensions, L2-normalized) under token-aware batching and RPM/TPM/RPD rate limiting. Only `halfvec(768)` vectors are stored in `chunks_halfvec`; raw chunk text is discarded after embedding to keep database storage compact.

### Ranking Signals & Reciprocal Rank Fusion
For each cache-miss query, candidate pools (default `candidate_limit=50`) are retrieved from three signals and merged:

1. **Lexical BM25 (`src/db/lexical_repo.py`)**: Queries lemmatized postings in `inverted_index` joined with `page_lengths`, scoring documents with Okapi BM25 (`k1=1.25`, `b=0.75`) multiplied by a query-term coordination factor (`matched_unique_terms / total_unique_query_terms`).
2. **Dense Vector Search (`src/db/vector_repo.py`)**: Embeds the query via Gemini (`RETRIEVAL_QUERY`, L2-normalized 768-dim) and queries `chunks_halfvec` using a pgvector HNSW index (`halfvec_cosine_ops`), aggregating chunk distances per document with `MIN(embedding <=> query)`.
3. **Graph Centrality (`src/db/frontier_repo.py`)**: Ranks the union of BM25 and vector candidate URLs by `page_metrics.in_degree_score`, maintained incrementally from unique non-self edges in `graph_edges`.
4. **RRF Fusion (`src/search/ranker.py`)**: Combines per-signal ranks using:

   ```text
   RRF(url) = sum( w_s / (k + rank_s(url)) )   for s in {bm25, vector, centrality}
   ```

   with defaults `k=60`, `w_bm25=1.0`, `w_vector=1.0`, and `w_centrality=0.5`, breaking ties deterministically by URL ascending.

### Query Caching
`CacheRepository` (`src/db/cache_repo.py`) stores serialized `SearchResultItem` payloads in PostgreSQL (`query_cache` JSONB). Cache keys are constructed from sorted, deduplicated query lemmas (`" ".join(sorted(set(normalized_tokens)))`), making lookups insensitive to word order, casing, stopwords, and duplicate terms. Entries expire according to `CACHE_TTL_SECONDS` (default `3600` seconds).

---

## Project Structure

```text
search-engine/
├── .github/
│   └── workflows/
│       └── ci.yml                 # GitHub Actions workflow for unit, API, and live integration tests
├── scripts/
│   ├── benchmark_quant.py         # Benchmarks halfvec vs. 1-bit quantization latency, recall, and storage
│   └── run_crawl.py               # CLI entry point to seed URLs and run the async ingestion pipeline
├── src/
│   ├── api/
│   │   └── main.py                # FastAPI application, lifespan pool setup, /health and /search routes
│   ├── db/
│   │   ├── __init__.py            # Package marker for database repositories
│   │   ├── cache_repo.py          # PostgreSQL JSONB TTL query cache and deterministic key builder
│   │   ├── connection.py          # asyncpg connection pool, pgvector registration, and DDL schema init
│   │   ├── frontier_repo.py       # Crawl frontier queue (SKIP LOCKED), link graph, and in-degree queries
│   │   ├── lexical_repo.py        # Inverted index persistence, Okapi BM25 scoring, and page metadata lookup
│   │   └── vector_repo.py         # halfvec(768) embedding storage, cosine search, and DB size stats
│   ├── ingestion/
│   │   ├── embedder.py            # Text chunking, L2-normalized Gemini embeddings, and RPM/TPM/RPD limiter
│   │   ├── fetcher.py             # Tiered PageFetcher (httpx, Playwright fallback, opt-in UI expansion)
│   │   ├── lemmatizer.py          # simplemma-based tokenizer, stopword filter, and term frequency counter
│   │   ├── parser.py              # BeautifulSoup HTML cleaner, URL normalizer, and SHA-256 content hasher
│   │   ├── pipeline.py            # Concurrent worker orchestration from frontier claim through DB indexing
│   │   └── robots.py              # Per-origin robots.txt parser, cache, and crawl-delay rate limiter
│   ├── search/
│   │   ├── engine.py              # End-to-end search orchestrator (normalize, cache, retrieve, fuse)
│   │   └── ranker.py              # Weighted Reciprocal Rank Fusion (RRF) ranker with deterministic tie-breaks
│   ├── config.py                  # Pydantic Settings configuration loaded from environment / .env
│   └── models.py                  # Pydantic data models for ingestion documents, rank signals, and API output
├── tests/
│   ├── conftest.py                # Test path setup and dummy CI credential fallback when .env is absent
│   ├── test_api.py                # FastAPI /health and /search validation and mocked response tests
│   ├── test_cache.py              # Unit tests for deterministic cache key normalization
│   ├── test_embedder.py           # Unit tests for L2 normalization, token estimation, and batch splitting
│   ├── test_integration.py        # Live integration tests against Supabase PostgreSQL and Gemini API
│   ├── test_lemmatizer.py         # Unit tests for normalization, stopword filtering, and term counts
│   ├── test_parser.py             # Unit tests for HTML noise stripping, link normalization, and hashing
│   └── test_ranker.py             # Unit tests for RRF score fusion, tie-breaking, and result limits
├── .dockerignore                  # Excludes git, env files, tests, scripts, and caches from Docker context
├── .env.example                   # Template environment configuration for Supabase, Gemini, and crawler
├── .gitignore                     # Git ignore rules for env files, virtualenvs, and Python caches
├── Dockerfile                     # Slim Python 3.13 + uv API image (with optional crawler target reference)
├── README.md                      # Project overview, architecture, setup, API, Docker, and CI guide
├── docker-compose.yml             # Local Docker Compose definition for the API service and healthcheck
├── pyproject.toml                 # Project metadata, runtime/dev dependencies, and pytest configuration
└── uv.lock                        # Locked dependency resolution graph for reproducible installs
```

---

## Tech Stack

| Category | Technologies |
| --- | --- |
| Language & Packaging | Python 3.13, `uv` |
| API & Validation | FastAPI, Uvicorn, Pydantic v2, `pydantic-settings` |
| Database & Vector Search | Supabase PostgreSQL, `asyncpg`, `pgvector` (`halfvec(768)` + HNSW) |
| Embeddings & NLP | Gemini Embedding API (`google-genai`, `gemini-embedding-001`), `simplemma`, `langchain-text-splitters` |
| Web Crawling & Parsing | `httpx`, Playwright (Chromium), BeautifulSoup4 |
| Testing, Containers & CI | Pytest (`pytest-asyncio`), Ruff, Docker / Docker Compose, GitHub Actions |

---

## Local Setup & Running

### 1. Clone the repository

```bash
git clone https://github.com/omborkar2017-cmd/search-engine.git
cd search-engine
```

### 2. Configure environment variables

Copy `.env.example` to `.env` and fill in your Supabase PostgreSQL connection string and Gemini API key:

```bash
cp .env.example .env
```

| Variable | Required | `.env.example` Value / Default | Description |
| --- | --- | --- | --- |
| `SUPABASE_DB_URL` | Yes | — | PostgreSQL connection URL (Supabase pooler or direct connection) |
| `GEMINI_API_KEY` | Yes | — | Google Gemini API key for query and document embeddings |
| `EMBEDDING_MODEL` | No | `gemini-embedding-001` | Gemini embedding model name |
| `EMBEDDING_DIM` | No | `768` | Output dimensionality for `halfvec(N)` embeddings |
| `MAX_CRAWL_PAGES` | No | `100` (code default: `80`) | Maximum pages to claim per crawl run |
| `CRAWL_CONCURRENCY` | No | `4` | Number of concurrent async crawl workers |
| `ENABLE_UI_EXPANSION` | No | `false` | Enables opt-in Tier 3 Playwright hover expansion |
| `CACHE_TTL_SECONDS` | No | `3600` | TTL in seconds for `query_cache` entries |

### 3. Install dependencies

```bash
uv sync
```

If you plan to run the crawler locally against JavaScript-rendered pages (Tier 2 fallback), install Playwright's Chromium binary once:

```bash
uv run playwright install chromium
```

### 4. Start the FastAPI server

```bash
uv run uvicorn api.main:app --app-dir src --reload
```

On startup, the application connects the `asyncpg` pool, registers `pgvector`, and runs `CREATE TABLE IF NOT EXISTS` DDL to initialize the schema automatically.

- API base URL: `http://localhost:8000`
- Interactive Swagger UI: `http://localhost:8000/docs`

### 5. Run the web crawler

Edit `SEED_URLS` in `scripts/run_crawl.py` if you want to index custom domains, then run:

```bash
uv run python scripts/run_crawl.py
```

---

## API Reference

### `GET /health`

Checks that the `asyncpg` pool is initialized and verifies database connectivity (`SELECT 1;`).

- **200 OK**:
  ```json
  { "status": "ok" }
  ```
- **503 Service Unavailable**: Returned if the database pool is not initialized.

### `GET /search`

Executes a hybrid search query across lexical BM25, `halfvec(768)` vector search, and candidate graph centrality, fused with RRF.

**Query Parameters**

| Parameter | Type | Required | Constraints | Description |
| --- | --- | --- | --- | --- |
| `q` | `string` | Yes | `min_length=1`, `max_length=200` | Search query string |
| `limit` | `integer` | No | `1 <= limit <= 50` (default `10`) | Maximum number of results to return |

**Example Request**

```bash
curl "http://localhost:8000/search?q=fastapi+dependency+injection&limit=5"
```

**Example Response (`200 OK`)**

```json
{
  "query": "fastapi dependency injection",
  "normalized_tokens": ["fastapi", "dependency", "injection"],
  "cache_hit": false,
  "latency_ms": 184.32,
  "results": [
    {
      "url": "https://fastapi.tiangolo.com/tutorial/dependencies/",
      "title": "Dependencies - FastAPI",
      "description": "FastAPI has a very powerful but intuitive Dependency Injection system.",
      "rrf_score": 0.040984,
      "lexical_rank": 1,
      "vector_rank": 1,
      "centrality_rank": 2,
      "in_degree": 14
    }
  ]
}
```

- `cache_hit`: `true` when served directly from `query_cache`, `false` when computed live.
- `latency_ms`: End-to-end execution time in milliseconds.
- `lexical_rank`, `vector_rank`, `centrality_rank`: 1-based per-signal ranks (or `null` if the URL did not appear in that signal).

---

## Docker

The primary container setup builds a slim, non-root (`appuser`) API-only image based on `python:3.13-slim` with `uv` and a built-in `/health` check:

```bash
docker compose up --build
```

The API listens on `http://localhost:8000` and reads configuration from `.env`.

### Optional Multi-Target API + Playwright Crawler Setup

Both `Dockerfile` and `docker-compose.yml` include a commented multi-target reference configuration that splits the build into a shared `base` stage, a slim `api` target, and a `crawler` target that installs Playwright's Chromium binary and OS libraries under the `crawler` Compose profile. Uncomment those blocks in both files to run containerized one-off crawls with:

```bash
docker compose --profile crawler run --rm crawler
```

---

## Testing & CI

### Running Tests Locally

Unit and API tests run fully offline without hitting Supabase or Gemini (`tests/conftest.py` injects dummy credentials when no local `.env` file is present):

```bash
uv run pytest -v -m "not integration"
```

Live integration tests verify Supabase PostgreSQL connectivity (`chunks_halfvec` schema check) and a live Gemini embedding request using credentials from `.env` (or environment variables):

```bash
uv run pytest -v -m integration
```

### GitHub Actions CI

The workflow in `.github/workflows/ci.yml` runs on pushes and pull requests to `main`:

1. Installs `uv` with caching, provisions Python 3.13, and installs locked dependencies (`uv sync --frozen`).
2. Runs offline unit and API tests (`uv run pytest -v -m "not integration"`).
3. Runs live integration tests (`uv run pytest -v -m integration`) using repository secrets:
   - `SUPABASE_DB_URL`
   - `GEMINI_API_KEY`

To skip live integration tests on documentation or non-database commits while still running unit and API tests, include `[skip-int]` in the commit message:

```bash
git commit -m "Update README [skip-int]"
```
