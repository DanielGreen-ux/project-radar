import asyncio
from sqlmodel import select
from app.database import async_session
from app.models import AnalysisRun


async def main():
    async with async_session() as session:
        result = await session.execute(select(AnalysisRun))
        runs = result.scalars().all()
        print(f"Total analysis runs: {len(runs)}")
        for r in runs[-5:]:
            print(f"  - {r.target_url} → score {r.risk_score} ({r.risk_level.value if r.risk_level else 'unknown'})")


if __name__ == "__main__":
    asyncio.run(main())