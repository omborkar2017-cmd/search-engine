from ingestion.lemmatizer import TextLemmatizer


def test_normalize_basic_and_stopwords():
    lem = TextLemmatizer()
    tokens = lem.normalize("The Python Crawlers are running fast!")
    assert "the" not in tokens
    assert "are" not in tokens
    assert "python" in tokens
    assert "crawler" in tokens
    assert "run" in tokens or "running" in tokens


def test_normalize_skips_short_and_numeric_tokens():
    lem = TextLemmatizer()
    tokens = lem.normalize("a 123 b 42! api, v2.")
    assert "api" in tokens
    assert "123" not in tokens
    assert "42" not in tokens
    assert "a" not in tokens
    assert "b" not in tokens


def test_normalize_empty_string():
    lem = TextLemmatizer()
    assert lem.normalize("") == []
    assert lem.normalize("   ") == []


def test_term_frequencies_counts_accurately():
    lem = TextLemmatizer()
    freqs, total = lem.term_frequencies("Python python fastapi")
    assert freqs["python"] == 2
    assert freqs["fastapi"] == 1
    assert total == 3