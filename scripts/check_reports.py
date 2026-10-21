import asyncio
from sqlmodel import select
from app.database import async_session
from app.models import CommunityReport


async def main():
    async with async_session() as session:
        result = await session.execute(
            select(CommunityReport).order_by(CommunityReport.created_at.desc())
        )
        reports = result.scalars().all()
        print(f"Total reports: {len(reports)}")
        for r in reports[:5]:
            print(f"  - [{r.moderation_state.value}] {r.report_type.value}: {r.body[:60]}")


if __name__ == "__main__":
    asyncio.run(main())