import math
from ingestion.embedder import TextEmbedder, _estimate_tokens, _l2_normalize


def test_l2_normalize_unit_length():
    vec = _l2_normalize([3.0, 4.0])
    assert math.isclose(vec[0], 0.6, rel_tol=1e-6)
    assert math.isclose(vec[1], 0.8, rel_tol=1e-6)
    assert math.isclose(math.sqrt(sum(x * x for x in vec)), 1.0, rel_tol=1e-6)


def test_l2_normalize_zero_vector():
    assert _l2_normalize([0.0, 0.0, 0.0]) == [0.0, 0.0, 0.0]


def test_estimate_tokens():
    assert _estimate_tokens("") == 1
    assert _estimate_tokens("one two three four five") == 8  # int(5 * 1.6)


def test_split_batches_by_tokens_respects_caps():
    embedder = TextEmbedder()
    # 10 words each -> 16 estimated tokens per chunk
    texts = [" ".join(["word"] * 10) for _ in range(5)]
    batches = embedder._split_batches_by_tokens(texts, max_batch_tokens=35, max_batch_items=10)
    # 2 chunks (32 tokens) fit; 3rd chunk (48 tokens) starts a new batch
    assert [len(b) for b in batches] == [2, 2, 1]


def test_chunk_text_empty():
    embedder = TextEmbedder()
    assert embedder.chunk_text("") == []
    assert embedder.chunk_text("   \n  ") == []