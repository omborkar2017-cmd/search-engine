from pydantic import BaseModel, Field


class TextChunk(BaseModel):
    """In-memory chunk used only during ingestion & embedding; 'content' is NOT stored in DB."""
    chunk_index: int
    content: str
    embedding: list[float] | None = None


class ParsedPage(BaseModel):
    url: str
    title: str = ""
    meta_description: str = ""
    clean_text: str
    content_hash: str
    outgoing_links: list[str]


class CrawledDocument(BaseModel):
    url: str
    title: str = ""
    meta_description: str = ""
    content_hash: str = ""
    total_words: int
    term_frequencies: dict[str, int]
    outgoing_links: list[str]
    chunks: list[TextChunk]


class SignalRankItem(BaseModel):
    url: str
    rank: int
    raw_score: float


class SearchResultItem(BaseModel):
    url: str
    title: str = ""
    description: str = ""
    rrf_score: float
    lexical_rank: int | None = None
    vector_rank: int | None = None
    centrality_rank: int | None = None
    in_degree: int = 0


class SearchResponse(BaseModel):
    query: str
    normalized_tokens: list[str]
    cache_hit: bool
    latency_ms: float
    results: list[SearchResultItem] = Field(default_factory=list)