import time
import logging
from datetime import datetime, timezone

from app.services.analyzer.sanitizer import normalize_url
from app.services.analyzer.network import probe_network, probe_domain
from app.services.analyzer.content import extract_content
from app.services.analyzer.rules import score, build_assessment, DISCLAIMERS
from app.services.analyzer.schemas import AnalysisResult, NetworkInfo, Signal
from app.services.analyzer.safe_url import validate_url, UnsafeURLError
from app.services.analyzer import cache
from app.models.enums import RiskLevel, RiskSeverity


logger = logging.getLogger("radar.analyzer")


async def analyze_url(raw_url: str) -> AnalysisResult:
    start = time.perf_counter()

    # --- 1. Sanitize ---
    try:
        normalized, url_signals, registered_domain = normalize_url(raw_url)
    except ValueError as e:
        return AnalysisResult(
            target_url=raw_url,
            analyzed_at=datetime.now(timezone.utc),
            duration_ms=int((time.perf_counter() - start) * 1000),
            network=NetworkInfo(error=str(e)),
            signals=[],
            risk_score=0,
            risk_level=RiskLevel.UNKNOWN,
            assessment="The URL could not be analyzed. Please check it and try again.",
            disclaimers=DISCLAIMERS,
            error=str(e),
        )

    # --- 1a. Cache check ---
    cached = cache.get(normalized)
    if cached is not None:
        return cached

    # --- 1b. SSRF check ---
    try:
        validate_url(normalized)
    except UnsafeURLError as e:
        # Log the real reason server-side, don't leak it to the user
        logger.info(f"Blocked URL analysis: {e}")
        result = AnalysisResult(
            target_url=normalized,
            analyzed_at=datetime.now(timezone.utc),
            duration_ms=int((time.perf_counter() - start) * 1000),
            network=NetworkInfo(error="This address can't be analyzed"),
            signals=[Signal(
                code="blocked_url",
                label="This address can't be analyzed",
                detail=None,
                severity=RiskSeverity.INFO,
                weight=0,
            )],
            risk_score=0,
            risk_level=RiskLevel.UNKNOWN,
            assessment="This address can't be analyzed by Radar.",
            disclaimers=DISCLAIMERS,
        )
        cache.put(normalized, result)
        return result

    # --- 2/3/4. Run probes concurrently ---
    import asyncio
    network_task = asyncio.create_task(probe_network(normalized))
    content_task = asyncio.create_task(extract_content(normalized))
    domain_info, domain_signals = probe_domain(registered_domain)
    network_info, network_signals = await network_task
    content_info, content_signals = await content_task

    all_signals = url_signals + network_signals + domain_signals + content_signals
    risk_score, risk_level = score(all_signals)
    assessment = build_assessment(risk_level, len(all_signals), all_signals)

    duration_ms = int((time.perf_counter() - start) * 1000)

    result = AnalysisResult(
        target_url=normalized,
        analyzed_at=datetime.now(timezone.utc),
        duration_ms=duration_ms,
        network=network_info,
        domain=domain_info,
        content=content_info,
        signals=all_signals,
        risk_score=risk_score,
        risk_level=risk_level,
        assessment=assessment,
        disclaimers=DISCLAIMERS,
    )

    cache.put(normalized, result)
    return result