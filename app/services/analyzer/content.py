import re
from bs4 import BeautifulSoup

from app.services.analyzer.schemas import ContentInfo, Signal
from app.services.analyzer.network import _safe_get
from app.models.enums import RiskSeverity


PAYMENT_KEYWORDS = {
    "deposit", "recharge", "top up", "top-up", "minimum deposit",
    "activation fee", "investment", "guaranteed profit", "guaranteed return",
    "double your", "withdraw after", "pay to unlock",
}

SUSPICIOUS_CTA_KEYWORDS = {
    "join now", "limited slots", "only today", "act fast", "first come",
}

TECH_PATTERNS = {
    "WordPress": [r'wp-content', r'wp-includes'],
    "Shopify": [r'cdn\.shopify\.com', r'shopify'],
    "Wix": [r'wix\.com', r'wixstatic'],
    "Squarespace": [r'squarespace'],
    "Next.js": [r'__next'],
    "React": [r'react', r'_react'],
    "Vue": [r'vue\.js', r'__vue__'],
    "Django": [r'csrfmiddlewaretoken'],
    "Cloudflare": [r'cloudflare'],
    "Google Analytics": [r'googletagmanager', r'google-analytics'],
    "Stripe": [r'js\.stripe\.com'],
    "PayPal": [r'paypal'],
}

SOCIAL_PATTERNS = {
    "twitter": r'(?:twitter\.com|x\.com)/[A-Za-z0-9_]+',
    "discord": r'discord\.(?:gg|com)/[A-Za-z0-9]+',
    "telegram": r't\.me/[A-Za-z0-9_]+',
    "github": r'github\.com/[A-Za-z0-9_.-]+',
    "linkedin": r'linkedin\.com/(?:company|in)/[A-Za-z0-9_-]+',
    "facebook": r'facebook\.com/[A-Za-z0-9.]+',
    "instagram": r'instagram\.com/[A-Za-z0-9_.]+',
}


async def extract_content(url: str, timeout: float = 8.0) -> tuple[ContentInfo, list[Signal]]:
    signals: list[Signal] = []
    info = ContentInfo()

    response, _chain, error = await _safe_get(url, timeout=timeout)

    if error or response is None:
        info.error = error or "Fetch failed"
        return info, signals

    html = response.text
    info.last_modified = response.headers.get("last-modified")

    try:
        soup = BeautifulSoup(html, "html.parser")

        if soup.title and soup.title.string:
            info.title = soup.title.string.strip()[:200]

        meta_desc = soup.find("meta", attrs={"name": "description"})
        if meta_desc and meta_desc.get("content"):
            info.description = meta_desc["content"].strip()[:300]

        info.h1_count = len(soup.find_all("h1"))
        info.form_count = len(soup.find_all("form"))
        info.has_password_field = bool(soup.find_all("input", attrs={"type": "password"}))
        info.external_scripts = len([
            s for s in soup.find_all("script", src=True)
            if s["src"].startswith(("http://", "https://"))
        ])

        page_text = soup.get_text(" ", strip=True).lower()
        info.has_payment_keywords = any(k in page_text for k in PAYMENT_KEYWORDS)

        html_lower = html.lower()
        for tech, patterns in TECH_PATTERNS.items():
            if any(re.search(p, html_lower) for p in patterns):
                info.technologies.append(tech)

        for platform, pattern in SOCIAL_PATTERNS.items():
            match = re.search(pattern, html)
            if match:
                info.social_links[platform] = match.group(0)

        if info.has_payment_keywords:
            signals.append(Signal(
                code="aggressive_deposit_language",
                label="Aggressive payment language detected",
                detail="Page mentions deposits, activation fees, or 'guaranteed profit'.",
                severity=RiskSeverity.HIGH,
                weight=3,
            ))

        if any(k in page_text for k in SUSPICIOUS_CTA_KEYWORDS):
            signals.append(Signal(
                code="urgency_language",
                label="Artificial urgency language",
                detail="Page uses pressure phrases like 'limited slots' or 'act fast'.",
                severity=RiskSeverity.MEDIUM,
                weight=1,
            ))

        if info.h1_count == 0 and info.title is None:
            signals.append(Signal(
                code="missing_page_metadata",
                label="Missing page title and heading",
                detail="Legitimate platforms usually have proper titles and headings.",
                severity=RiskSeverity.LOW,
                weight=1,
            ))

    except Exception as e:
        info.error = f"Parse failed: {type(e).__name__}"

    return info, signals