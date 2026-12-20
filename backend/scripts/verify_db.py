"""Verify the database schema is correct."""

import asyncio
import sys
from pathlib import Path

# Add backend dir to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text

from app.database import close_db, init_db, session_scope


async def main() -> None:
    await init_db()
    async with session_scope() as session:
        result = await session.execute(text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"))
        tables = [row[0] for row in result.fetchall()]
        print("Tables:", tables)

        result = await session.execute(text("SELECT version_num FROM alembic_version"))
        print("Alembic version:", result.scalar())
    await close_db()


if __name__ == "__main__":
    asyncio.run(main())
