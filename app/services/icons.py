"""
Best-effort favicon fetcher.

Given an official site URL, try to find a usable favicon URL.
Used when creating/editing an opportunity so the admin doesn't have
to hunt down an icon manually.

Never raises. Failures are silent and return None.

Phase 12 (user submissions) and Phase 13 (aggregator imports) will
reuse this service unchanged.
"""
import re
from urllib.parse import urljoin, urlparse

import httpx


USER_AGENT = "Mozilla/5.0 (compatible; RadarBot/0.1; +https://radar.local/bot)"
TIMEOUT = 5.0

# Match <link rel="icon" href="..."> or <link rel="shortcut icon" href="..."> etc.
LINK_ICON_RE = re.compile(
    r"""<link\s+[^>]*rel\s*=\s*["'](?:shortcut\s+)?icon["'][^>]*>""",
    re.IGNORECASE,
)
HREF_RE = re.compile(
    r"""href\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)


def _normalize(url: str) -> str:
    """Ensure the URL has a scheme."""
    if not url:
        return ""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


async def _get_html(url: str) -> str | None:
    """Fetch HTML for a URL. Returns None on any failure."""
    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
                return resp.text
    except Exception:
        return None
    return None


async def _head_exists(url: str) -> bool:
    """Return True if the URL returns a successful image response."""
    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=TIMEOUT,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            resp = await client.head(url)
            if resp.status_code == 200:
                ctype = resp.headers.get("content-type", "").lower()
                if any(t in ctype for t in ("image", "icon", "octet-stream")):
                    return True
    except Exception:
        return False
    return False


async def fetch_favicon(site_url: str) -> str | None:
    """
    Try to find a favicon URL for a site.

    Order:
      1. Parse <link rel="icon" href="..."> from the homepage HTML
      2. Try {origin}/favicon.ico
      3. Try {origin}/apple-touch-icon.png
      4. Return None
    """
    site_url = _normalize(site_url)
    if not site_url:
        return None

    try:
        parsed = urlparse(site_url)
        if not parsed.netloc:
            return None
        origin = f"{parsed.scheme}://{parsed.netloc}"
    except Exception:
        return None

    # 1. Parse <link rel="icon"> tags
    html = await _get_html(site_url)
    if html:
        for tag_match in LINK_ICON_RE.finditer(html):
            tag = tag_match.group(0)
            href_match = HREF_RE.search(tag)
            if not href_match:
                continue
            href = href_match.group(1).strip()
            if not href or href.startswith("data:"):
                continue
            candidate = urljoin(site_url, href)
            if await _head_exists(candidate):
                return candidate

    # 2. /favicon.ico
    ico = f"{origin}/favicon.ico"
    if await _head_exists(ico):
        return ico

    # 3. /apple-touch-icon.png
    apple = f"{origin}/apple-touch-icon.png"
    if await _head_exists(apple):
        return apple

    return None