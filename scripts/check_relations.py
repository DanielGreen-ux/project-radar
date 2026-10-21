import asyncio
from sqlmodel import select

from app.database import async_session
from app.models import RiskIndicator, Source, CommunityReport


async def main():
    async with async_session() as session:
        risks = (await session.execute(select(RiskIndicator))).scalars().all()
        sources = (await session.execute(select(Source))).scalars().all()
        reports = (await session.execute(select(CommunityReport))).scalars().all()

        print(f"Risk indicators: {len(risks)}")
        print(f"Sources:         {len(sources)}")
        print(f"Reports:         {len(reports)}")


if __name__ == "__main__":
    asyncio.run(main())