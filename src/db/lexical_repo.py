import math
import asyncpg
from config import settings
from models import SignalRankItem


class LexicalRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_content_hash(self, url: str) -> str | None:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT content_hash FROM page_lengths WHERE url = $1;",
                url,
            )

    async def upsert_document_terms(
        self,
        url: str,
        title: str,
        meta_description: str,
        content_hash: str,
        total_words: int,
        term_frequencies: dict[str, int],
    ) -> None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO page_lengths (url, title, meta_description, content_hash, total_words)
                    VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT (url) DO UPDATE
                    SET title = EXCLUDED.title,
                        meta_description = EXCLUDED.meta_description,
                        content_hash = EXCLUDED.content_hash,
                        total_words = EXCLUDED.total_words;
                    """,
                    url,
                    title,
                    meta_description,
                    content_hash,
                    total_words,
                )

                # Clear stale tokens if this URL is being re-crawled
                await conn.execute("DELETE FROM inverted_index WHERE url = $1;", url)

                if term_frequencies:
                    await conn.executemany(
                        """
                        INSERT INTO inverted_index (word, url, frequency)
                        VALUES ($1, $2, $3);
                        """,
                        [(word, url, freq) for word, freq in term_frequencies.items()],
                    )

    async def search_bm25(
        self, query_terms: list[str], limit: int = 50
    ) -> list[SignalRankItem]:
        unique_terms = list(set(query_terms))
        if not unique_terms:
            return []

        async with self.pool.acquire() as conn:
            stats = await conn.fetchrow(
                """
                SELECT COUNT(*) AS total_docs,
                       COALESCE(AVG(total_words), 1.0) AS avgdl
                FROM page_lengths;
                """
            )
            total_docs = stats["total_docs"]
            avgdl = float(stats["avgdl"]) or 1.0

            if total_docs == 0:
                return []

            df_rows = await conn.fetch(
                """
                SELECT word, COUNT(url) AS doc_freq
                FROM inverted_index
                WHERE word = ANY($1::text[])
                GROUP BY word;
                """,
                unique_terms,
            )
            doc_freq_map = {row["word"]: int(row["doc_freq"]) for row in df_rows}

            if not doc_freq_map:
                return []

            posting_rows = await conn.fetch(
                """
                SELECT inv.word, inv.url, inv.frequency, pl.total_words
                FROM inverted_index inv
                JOIN page_lengths pl ON inv.url = pl.url
                WHERE inv.word = ANY($1::text[]);
                """,
                list(doc_freq_map.keys()),
            )

        k1 = settings.bm25_k1
        b = settings.bm25_b
        raw_bm25: dict[str, float] = {}
        matched_terms: dict[str, set[str]] = {}

        for row in posting_rows:
            word = row["word"]
            url = row["url"]
            tf = int(row["frequency"])
            doc_len = int(row["total_words"])
            n_q = doc_freq_map[word]

            idf = math.log(max((total_docs - n_q + 0.5) / (n_q + 0.5) + 1.0, 0.0001))
            denom = tf + k1 * (1.0 - b + b * (doc_len / avgdl))
            term_score = idf * (tf * (k1 + 1.0)) / denom

            raw_bm25[url] = raw_bm25.get(url, 0.0) + term_score
            matched_terms.setdefault(url, set()).add(word)

        total_unique = len(unique_terms)
        scored_urls: list[tuple[str, float]] = []
        for url, score in raw_bm25.items():
            coordination = len(matched_terms[url]) / total_unique
            scored_urls.append((url, score * coordination))

        scored_urls.sort(key=lambda x: x[1], reverse=True)
        return [
            SignalRankItem(url=url, rank=idx, raw_score=score)
            for idx, (url, score) in enumerate(scored_urls[:limit], start=1)
        ]

    async def get_page_metadata(
        self, urls: list[str]
    ) -> dict[str, tuple[str, str]]:
        """Returns {url: (title, meta_description)} for the requested URLs."""
        if not urls:
            return {}

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT url, COALESCE(title, '') AS title, COALESCE(meta_description, '') AS meta_description
                FROM page_lengths
                WHERE url = ANY($1::text[]);
                """,
                urls,
            )

        return {
            row["url"]: (row["title"], row["meta_description"])
            for row in rows
        }