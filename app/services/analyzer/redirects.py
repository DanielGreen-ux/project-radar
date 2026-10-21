"""
Redirect analysis — used to display redirect behavior and to flag
cross-domain redirects as a risk indicator.
"""
from urllib.parse import urlsplit


def _site(host: str) -> str:
    """Normalize hostname for comparison: lowercase, strip trailing dot, strip www."""
    host = (host or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def redirect_summary(original_url: str, final_url: str | None, count: int) -> dict:
    """
    Summarize redirect behavior.

    Returns:
      {
        "count": int,
        "text": str,               # human-readable, e.g. "1 (same domain)"
        "cross_domain": bool,      # True if final hostname differs from original
        "final_host": str | None,  # the final hostname, for display
      }
    """
    if count == 0 or not final_url:
        return {
            "count": 0,
            "text": "none",
            "cross_domain": False,
            "final_host": None,
        }

    start = _site(urlsplit(original_url).hostname)
    end = _site(urlsplit(final_url).hostname)
    end_raw = (urlsplit(final_url).hostname or "").lower()

    if start == end:
        return {
            "count": count,
            "text": f"{count} (same domain)",
            "cross_domain": False,
            "final_host": end_raw,
        }

    return {
        "count": count,
        "text": f"{count} (to a different domain: {end_raw})",
        "cross_domain": True,
        "final_host": end_raw,
    }