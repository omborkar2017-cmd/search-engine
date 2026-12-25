# Run locally:
#   uv run python scripts/storage_stats.py
import asyncio
import json
import sys

sys.path.insert(0, "src")

from db.connection import db
from db.vector_repo import VectorRepository


async def main() -> None:
    await db.connect()
    try:
        stats = await VectorRepository(db.pool).get_storage_stats()
        print(json.dumps(stats, indent=2, default=str))
    finally:
        await db.disconnect()


if __name__ == "__main__":
    asyncio.run(main())