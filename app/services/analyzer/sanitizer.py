import re
from urllib.parse import urlparse, urlunparse
import tldextract

from app.services.analyzer.schemas import Signal
from app.models.enums import RiskSeverity


SUSPICIOUS_TLDS = {
    "zip", "mov", "xyz", "top", "click", "gq", "tk", "ml", "cf", "ga", "work",
    "loan", "download", "racing", "win", "bid", "stream",
}

IP_URL_PATTERN = re.compile(r"^https?://\d{1,3}(\.\d{1,3}){3}")


def normalize_url(raw: str) -> tuple[str, list[Signal], str]:
    """
    Return (normalized_url, signals). Never raises for user input.
    """
    signals: list[Signal] = []
    raw = (raw or "").strip()

    if not raw:
        raise ValueError("Empty URL")

    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw

    parsed = urlparse(raw)
    if not parsed.netloc:
        raise ValueError("URL has no host")

    # Remove fragments, keep query
    cleaned = urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path or "/",
        parsed.params,
        parsed.query,
        "",
    ))

    extracted = tldextract.extract(cleaned)
    registered_domain = ".".join(p for p in [extracted.domain, extracted.suffix] if p)

    # Signal: IP address used instead of domain
    if IP_URL_PATTERN.match(cleaned):
        signals.append(Signal(
            code="ip_in_url",
            label="IP address used in URL",
            detail="Legitimate services rarely serve content from raw IPs.",
            severity=RiskSeverity.HIGH,
            weight=2,
        ))

    # Signal: suspicious TLD
    if extracted.suffix.lower() in SUSPICIOUS_TLDS:
        signals.append(Signal(
            code="suspicious_tld",
            label=f"Suspicious top-level domain (.{extracted.suffix})",
            detail=f".{extracted.suffix} is often used in short-lived or scam sites.",
            severity=RiskSeverity.MEDIUM,
            weight=2,
        ))

    # Signal: excessive subdomains
    if extracted.subdomain and extracted.subdomain.count(".") >= 2:
        signals.append(Signal(
            code="excessive_subdomains",
            label="Multiple subdomain levels",
            detail=f"Subdomain: {extracted.subdomain}",
            severity=RiskSeverity.MEDIUM,
            weight=2,
        ))

    # Signal: punycode (homograph attack indicator)
    if "xn--" in parsed.netloc.lower():
        signals.append(Signal(
            code="punycode_domain",
            label="Punycode-encoded domain",
            detail="May be imitating a well-known brand using lookalike characters.",
            severity=RiskSeverity.HIGH,
            weight=3,
        ))

    return cleaned, signals, registered_domain