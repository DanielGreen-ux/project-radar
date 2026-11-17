"""Link analyzer runs back to the opportunity they describe.

The checker is a public tool: anyone can paste any URL. When the URL happens to
belong to an opportunity Radar already lists, the run is evidence about that
opportunity and should refresh its "last checked" stamp. Until this module
existed nothing wrote Opportunity.last_checked_at, so the detail page claimed
"Automated analysis - not yet run" even when a run existed.

Matching is deliberately conservative: exact hostname equality after stripping
a leading "www." - not suffix matching, which would let layerzero.net.evil.example
refresh a listing for layerzero.net.
"""

from typing import Optional
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AnalysisRun, Opportunity, Source
from app.models.enums import SourceType
from app.services.opportunity_visibility import public_opportunity_clause


def host_of(url: Optional[str]) -> Optional[str]:
    """Lowercase hostname of a URL, without a leading "www.". None if unusable."""
    if not url:
        return None
    candidate = url.strip()
    if "//" not in candidate:
        candidate = f"//{candidate}"
    try:
        host = urlparse(candidate, scheme="https").hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host or None


async def link_run_to_opportunity(
    session: AsyncSession, run: AnalysisRun
) -> Optional[int]:
    """Attach `run` to the opportunity with the same official hostname.

    Also refreshes Opportunity.last_checked_at and the listing's automated
    Source row so the detail page shows a real check date. Returns the
    opportunity id when a match was made, otherwise None.
    """
    target_host = host_of(run.target_url)
    if not target_host:
        return None

    rows = (
        await session.execute(
            select(Opportunity)
            .where(Opportunity.official_url.is_not(None))
            .where(public_opportunity_clause(Opportunity.id))
        )
    ).scalars().all()

    match = next((o for o in rows if host_of(o.official_url) == target_host), None)
    if match is None:
        return None

    run.opportunity_id = match.id
    match.last_checked_at = run.created_at

    automated_source = (
        await session.execute(
            select(Source).where(
                Source.opportunity_id == match.id,
                Source.source_type == SourceType.AUTOMATED,
            )
        )
    ).scalars().first()
    if automated_source is not None:
        automated_source.last_checked_at = run.created_at

    session.add(run)
    session.add(match)
    if automated_source is not None:
        session.add(automated_source)
    await session.commit()
    return match.id
