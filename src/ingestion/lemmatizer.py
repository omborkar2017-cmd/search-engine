import re
from collections import Counter
import simplemma

# Compact English stopword set (replaces spaCy's built-in stopword list)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "has", "have", "he", "in", "is", "it", "its", "of", "on", "or", "that",
    "the", "this", "to", "was", "were", "what", "when", "where", "which",
    "while", "who", "will", "with", "would", "can", "could", "should", "do",
    "does", "did", "been", "being", "had", "not", "no", "into", "about",
    "over", "after", "before", "between", "under", "again", "then", "than",
}

# Matches alphabetical words of length >= 2 (skips punctuation, numbers, 1-char noise)
WORD_PATTERN = re.compile(r"[a-z]{2,}")


class TextLemmatizer:
    def __init__(self, lang: str = "en") -> None:
        self.lang = lang

    def normalize(self, text: str) -> list[str]:
        """Converts raw text into a list of lowercased, stopword-free lemmas."""
        if not text:
            return []

        raw_tokens = WORD_PATTERN.findall(text.lower())
        lemmas: list[str] = []

        for token in raw_tokens:
            if token in STOPWORDS:
                continue
            lemma = simplemma.lemmatize(token, lang=self.lang)
            if len(lemma) > 1 and lemma not in STOPWORDS:
                lemmas.append(lemma)

        return lemmas

    def term_frequencies(self, text: str) -> tuple[dict[str, int], int]:
        """Returns (word -> frequency dict, total_word_count) for BM25 indexing."""
        tokens = self.normalize(text)
        return dict(Counter(tokens)), len(tokens)


# Shared singleton instance
lemmatizer = TextLemmatizer()