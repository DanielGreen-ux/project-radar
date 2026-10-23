import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin
import logging

import httpx
import whois
import dns.resolver

from app.services.analyzer.schemas import NetworkInfo, DomainInfo, Signal
from app.services.analyzer.safe_url import validate_url, UnsafeURLError
from app.models.enums import RiskSeverity
from app.services.analyzer.redirects import redirect_summary


USER_AGENT = "Mozilla/5.0 (compatible; RadarBot/0.1; +https://radar.local/bot)"
logger = logging.getLogger("radar.analyzer")


def _classify_error(error_msg: str) -> str:
    """Classify an error message into a kind: tls, connect, timeout, blocked, unknown."""
    msg = (error_msg or "").lower()
    if "blocked" in msg:
        return "blocked"
    if "timed out" in msg or "timeout" in msg:
        return "timeout"
    if "ssl" in msg or "tls" in msg or "certificate" in msg:
        return "tls"
    if "connect" in msg:
        return "connect"
    return "unknown"


async def _safe_get(url: str, timeout: float = 8.0) -> tuple[Optional[httpx.Response], list[str], Optional[str]]:
    """
    GET with SSRF protection, redirect cap, and size cap.
    Returns (response, redirect_chain, error).
    """
    chain: list[str] = [url]

    try:
        validate_url(url)
    except UnsafeURLError as e:
        return None, chain, f"Blocked: {e}"

    timeout_cfg = httpx.Timeout(timeout, connect=5.0)
    current_url = url

    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout_cfg,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for _ in range(3):
            try:
                response = await client.get(current_url)
            except httpx.TimeoutException:
                return None, chain, "Request timed out"
            except httpx.HTTPError as e:
                return None, chain, f"Network error: {type(e).__name__}"

            if 300 <= response.status_code < 400 and "location" in response.headers:
                next_url = urljoin(current_url, response.headers["location"])
                try:
                    validate_url(next_url)
                except UnsafeURLError as e:
                    return None, chain, f"Blocked redirect: {e}"
                chain.append(next_url)
                current_url = next_url
                continue

            if len(response.content) > 2 * 1024 * 1024:
                return None, chain, "Response exceeds 2MB limit"

            return response, chain, None

        return None, chain, "Too many redirects (max 3)"


async def probe_network(url: str, timeout: float = 8.0) -> tuple[NetworkInfo, list[Signal]]:
    signals: list[Signal] = []
    info = NetworkInfo()

    start = time.perf_counter()
    response, chain, error = await _safe_get(url, timeout=timeout)

    # If HTTPS failed due to connect or TLS, try HTTP fallback
    if error and url.startswith("https://"):
        error_kind = _classify_error(error)
        if error_kind in ("tls", "connect"):
            http_url = url.replace("https://", "http://", 1)
            fallback_response, fallback_chain, fallback_error = await _safe_get(
                http_url, timeout=min(5.0, timeout)
            )
            if fallback_response is not None:
                info.error = None
                info.final_url = str(fallback_response.url)
                info.status_code = fallback_response.status_code
                info.server = fallback_response.headers.get("server")
                info.https_available = False
                info.redirect_chain = fallback_chain
                error = None
                response = fallback_response
                chain = fallback_chain

    # Define request_succeeded — this was missing in the earlier version
    request_succeeded = error is None and response is not None

    if request_succeeded:
        info.https_available = str(response.url).startswith("https://") if not hasattr(info, 'https_available') or info.https_available is None else info.https_available
        # Recompute in case fallback set it
        if str(response.url).startswith("http://"):
            info.https_available = False

        info.final_url = str(response.url)
        info.status_code = response.status_code
        info.server = response.headers.get("server")
        info.content_type = response.headers.get("content-type")
        info.redirect_chain = chain
        info.response_time_ms = int((time.perf_counter() - start) * 1000)

        if not info.https_available:
            signals.append(Signal(
                code="no_https",
                label="No HTTPS",
                detail="The site does not use HTTPS, so traffic is unencrypted.",
                severity=RiskSeverity.MEDIUM,
                weight=2,
            ))

        if len(info.redirect_chain) > 3:
            signals.append(Signal(
                code="excessive_redirects",
                label="Excessive redirects",
                detail=f"{len(info.redirect_chain)} hops before final destination.",
                severity=RiskSeverity.MEDIUM,
                weight=2,
            ))

        if (
            info.redirect_chain
            and info.redirect_chain[0].startswith("https://")
            and info.final_url
            and not info.final_url.startswith("https://")
        ):
            signals.append(Signal(
                code="https_downgrade",
                label="HTTPS downgrade during redirect",
                detail="Site starts HTTPS but redirects to HTTP.",
                severity=RiskSeverity.HIGH,
                weight=3,
            ))

        if info.status_code and info.status_code >= 400:
            signals.append(Signal(
                code="http_error_status",
                label=f"HTTP error {info.status_code}",
                detail="Server returned an error status.",
                severity=RiskSeverity.LOW,
                weight=1,
            ))

        # Cross-domain redirect
        if info.redirect_chain and len(info.redirect_chain) > 1:
            start_url = info.redirect_chain[0]
            final_url = info.final_url or info.redirect_chain[-1]
            summary = redirect_summary(start_url, final_url, len(info.redirect_chain) - 1)
            info.redirect_summary = summary
            if summary["cross_domain"]:
                signals.append(Signal(
                    code="cross_domain_redirect",
                    label="Redirects to a different domain",
                    detail=f"Final destination: {summary['final_host']}",
                    severity=RiskSeverity.INFO,
                    weight=0,
                ))
    else:
        info.error = error
        info.redirect_chain = chain
        info.response_time_ms = int((time.perf_counter() - start) * 1000)

        if error and error.startswith("Blocked"):
            signals.append(Signal(
                code="blocked_url",
                label="This address can't be analyzed",
                detail=None,
                severity=RiskSeverity.INFO,
                weight=0,
            ))
            logger.info(f"Blocked URL analysis: {error}")
        else:
            signals.append(Signal(
                code="site_unreachable",
                label="Site unreachable from Radar",
                detail=error or "Request did not complete.",
                severity=RiskSeverity.INFO,
                weight=0,
            ))

    return info, signals


def probe_domain(registered_domain: str) -> tuple[Optional[DomainInfo], list[Signal]]:
    signals: list[Signal] = []
    if not registered_domain:
        return None, signals

    info = DomainInfo(domain=registered_domain)

    try:
        w = whois.whois(registered_domain)
        created = w.creation_date
        if isinstance(created, list):
            created = created[0]
        if created:
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            info.registered_at = created
            age = (datetime.now(timezone.utc) - created).days
            info.age_days = age
        info.registrar = w.registrar if isinstance(w.registrar, str) else None
        exp = w.expiration_date
        if isinstance(exp, list):
            exp = exp[0]
        info.expires_at = exp
        info.country = w.country if isinstance(w.country, str) else None
    except Exception as e:
        info.error = f"WHOIS lookup unavailable ({type(e).__name__})"

    try:
        answers = dns.resolver.resolve(registered_domain, "A")
        info.ip_address = str(answers[0])
    except Exception:
        pass

    try:
        import ssl
        import socket
        context = ssl.create_default_context()
        with socket.create_connection((registered_domain, 443), timeout=5) as sock:
            with context.wrap_socket(sock, server_hostname=registered_domain) as ssock:
                cert = ssock.getpeercert()
                for item in cert.get("issuer", []):
                    for key, val in item:
                        if key == "organizationName":
                            info.cert_issuer = val
                            break
                if "notAfter" in cert:
                    try:
                        # %Z here is always GMT, so attach UTC before subtracting.
                        expires = datetime.strptime(
                            cert["notAfter"], "%b %d %H:%M:%S %Y %Z"
                        ).replace(tzinfo=timezone.utc)
                        info.cert_valid_days = (expires - datetime.now(timezone.utc)).days
                    except Exception:
                        pass
    except Exception:
        pass

    if info.age_days is not None:
        if info.age_days < 30:
            signals.append(Signal(
                code="recent_domain_30d",
                label="Recently registered domain",
                detail=f"Domain is only {info.age_days} day(s) old.",
                severity=RiskSeverity.HIGH,
                weight=3,
            ))
        elif info.age_days < 180:
            signals.append(Signal(
                code="recent_domain_180d",
                label="Newly registered domain",
                detail=f"Domain is {info.age_days} days old.",
                severity=RiskSeverity.MEDIUM,
                weight=2,
            ))

    return info, signals