import asyncpg
from models import SignalRankItem


class FrontierRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def seed_urls(self, urls: list[str]) -> None:
        async with self.pool.acquire() as conn:
            # Crash recovery: reset any URLs left 'processing' by a previous interrupted run
            await conn.execute(
                "UPDATE crawl_frontier SET status = 'pending' WHERE status = 'processing';"
            )
            await conn.executemany(
                """
                INSERT INTO crawl_frontier (url, status)
                VALUES ($1, 'pending')
                ON CONFLICT (url) DO NOTHING;
                """,
                [(u,) for u in urls],
            )

    async def claim_next_url(self) -> str | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE crawl_frontier
                SET status = 'processing', updated_at = NOW()
                WHERE url = (
                    SELECT url FROM crawl_frontier
                    WHERE status = 'pending'
                    ORDER BY updated_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                RETURNING url;
                """
            )
            return row["url"] if row else None

    async def update_status(self, url: str, status: str) -> None:
        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE crawl_frontier SET status = $1, updated_at = NOW() WHERE url = $2;",
                status,
                url,
            )

    async def record_links_and_centrality(
        self, source_url: str, target_urls: list[str]
    ) -> None:
        unique_targets = list(set(target_urls))
        if not unique_targets:
            return

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # 1. Ensure source URL exists in page_metrics
                await conn.execute(
                    """
                    INSERT INTO page_metrics (url, in_degree_score)
                    VALUES ($1, 0)
                    ON CONFLICT (url) DO NOTHING;
                    """,
                    source_url,
                )

                # 2. Bulk-enqueue all discovered URLs in 1 round-trip
                await conn.execute(
                    """
                    INSERT INTO crawl_frontier (url, status)
                    SELECT u, 'pending'
                    FROM UNNEST($1::text[]) AS u
                    ON CONFLICT (url) DO NOTHING;
                    """,
                    unique_targets,
                )

                # 3. Bulk-insert new edges & increment in_degree in 1 round-trip
                await conn.execute(
                    """
                    WITH new_edges AS (
                        INSERT INTO graph_edges (source_url, target_url)
                        SELECT $1, u
                        FROM UNNEST($2::text[]) AS u
                        ON CONFLICT (source_url, target_url) DO NOTHING
                        RETURNING target_url
                    )
                    INSERT INTO page_metrics (url, in_degree_score)
                    SELECT target_url, 1
                    FROM new_edges
                    WHERE target_url <> $1
                    ON CONFLICT (url) DO UPDATE
                    SET in_degree_score = page_metrics.in_degree_score + 1;
                    """,
                    source_url,
                    unique_targets,
                )

    async def rank_candidates_by_centrality(
        self, candidate_urls: list[str]
    ) -> tuple[list[SignalRankItem], dict[str, int]]:
        if not candidate_urls:
            return [], {}

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT url, COALESCE(in_degree_score, 0) AS in_degree
                FROM page_metrics
                WHERE url = ANY($1::text[])
                ORDER BY in_degree DESC, url ASC;
                """,
                candidate_urls,
            )

        in_degree_map = {row["url"]: int(row["in_degree"]) for row in rows}
        ranked = [
            SignalRankItem(url=row["url"], rank=idx, raw_score=float(row["in_degree"]))
            for idx, row in enumerate(rows, start=1)
            if row["in_degree"] > 0
        ]
        return ranked, in_degree_map
    
    
    
# async def record_links_and_centrality(
#             self, source_url: str, target_urls: list[str]
#         ) -> None:
#             unique_targets = list(set(target_urls))
#             async with self.pool.acquire() as conn:
#                 async with conn.transaction():
#                     # Ensure source URL exists in page_metrics
#                     await conn.execute(
#                         """
#                         INSERT INTO page_metrics (url, in_degree_score)
#                         VALUES ($1, 0)
#                         ON CONFLICT (url) DO NOTHING;
#                         """,
#                         source_url,
#                     )
    
#                     for target in unique_targets:
#                         # Enqueue newly discovered URL
#                         await conn.execute(
#                             """
#                             INSERT INTO crawl_frontier (url, status)
#                             VALUES ($1, 'pending')
#                             ON CONFLICT (url) DO NOTHING;
#                             """,
#                             target,
#                         )
#                         # Insert graph edge; only increment in_degree if edge is genuinely new
#                         inserted = await conn.fetchval(
#                             """
#                             INSERT INTO graph_edges (source_url, target_url)
#                             VALUES ($1, $2)
#                             ON CONFLICT (source_url, target_url) DO NOTHING
#                             RETURNING 1;
#                             """,
#                             source_url,
#                             target,
#                         )
#                         if inserted and target != source_url:
#                             await conn.execute(
#                                 """
#                                 INSERT INTO page_metrics (url, in_degree_score)
#                                 VALUES ($1, 1)
#                                 ON CONFLICT (url) DO UPDATE
#                                 SET in_degree_score = page_metrics.in_degree_score + 1;
#                                 """,
#                                 target,
#                             )