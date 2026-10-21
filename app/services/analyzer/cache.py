"""
In-memory analysis cache.

Reduces repeated WHOIS + certificate lookups for the same URL.
Keyed by normalized URL. TTL: 10 minutes.

Limitations:
- Per-process (multiple workers = multiple caches)
- Not persisted across restarts
- Not suitable for Postgres-scale deployments (use Redis later)
"""
import time
from typing import Optional
from app.services.analyzer.schemas import AnalysisResult


CACHE_TTL_SECONDS = 600  # 10 minutes
_cache: dict[str, tuple[float, AnalysisResult]] = {}


def get(url: str) -> Optional[AnalysisResult]:
    """Return cached result if fresh, else None."""
    entry = _cache.get(url)
    if not entry:
        return None
    timestamp, result = entry
    if time.time() - timestamp > CACHE_TTL_SECONDS:
        del _cache[url]
        return None
    return result


def put(url: str, result: AnalysisResult) -> None:
    """Store a result. Evicts expired entries opportunistically."""
    # Simple eviction — remove stale entries every so often
    if len(_cache) > 1000:
        now = time.time()
        stale = [k for k, (ts, _) in _cache.items() if now - ts > CACHE_TTL_SECONDS]
        for k in stale:
            del _cache[k]
    _cache[url] = (time.time(), result)


def clear() -> None:
    """Test helper."""
    _cache.clear()