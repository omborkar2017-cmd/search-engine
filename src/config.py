from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # External Services (required — no defaults, so startup fails fast if missing)
    supabase_db_url: str
    gemini_api_key: str
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    max_concurrent_embeds: int = 1

    # Crawler Settings
    bot_name: str = "SearchEngineV2Bot/1.0 (+educational-project)"
    default_crawl_delay: float = 1.0
    max_crawl_pages: int = 80
    crawl_concurrency: int = 4
    enable_ui_expansion: bool = False  # Opt-in Tier 3 hover/click expansion
    chunk_size_words: int = 400
    chunk_overlap_words: int = 60

    # BM25 & RRF Ranking Hyperparameters
    bm25_k1: float = 1.25
    bm25_b: float = 0.75
    rrf_k: int = 60
    rrf_weight_lexical: float = 1.0
    rrf_weight_vector: float = 1.0
    rrf_weight_centrality: float = 0.5

    # Naive Cache
    cache_ttl_seconds: int = 3600
    
    # Ratelimit
    rpm_limit: int = 100
    tpm_limit: int = 25000
    rpd_limit: int = 1000


settings = Settings()