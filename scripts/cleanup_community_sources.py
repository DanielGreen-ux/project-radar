import asyncio
from sqlmodel import select
from app.database import async_session
from app.models import Source, SourceType


async def main():
    async with async_session() as session:
        result = await session.execute(
            select(Source).where(Source.source_type == SourceType.COMMUNITY)
        )
        rows = result.scalars().all()
        for row in rows:
            print(f"Deleting: {row.title} (opportunity_id={row.opportunity_id})")
            await session.delete(row)
        await session.commit()
        print(f"Deleted {len(rows)} community-sourced rows.")


if __name__ == "__main__":
    asyncio.run(main())