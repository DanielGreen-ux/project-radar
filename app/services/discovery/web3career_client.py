"""HTTP client for the Web3.Career Jobs API — transport only, no publishing.

This is the piece the adapter deliberately left out. It fetches bytes, applies the
provider's documented limits, and hands the payload to the existing, already
tested `web3career_adapter` for parsing and normalization. It never decides what
gets published.

Rules this module enforces, each traced to a documented requirement:

* **The token comes from the environment only** (`WEB3CAREER_API_TOKEN`). It is
  never accepted as a literal in code, never logged, and is scrubbed from every
  message this module can raise. Their terms make that a licence condition.
* **`limit` is validated, not trusted**: an integer 1..100 (the API maximum).
  The default is 20 because `web3career_adapter.MAX_RECORDS_PER_PAYLOAD` refuses
  to normalize more than 20 records at a time; asking for more would be fetched
  and then rejected wholesale.
* **Retry only what is safe to retry**: 429, 5xx and transport failures back off
  exponentially (1s → 10s, ±20% jitter, 3 retries). **401 and 403 are never
  retried** — a rejected token stays rejected, and hammering it is how an access
  grant gets suspended.
* **A 5-minute cache** keyed on the exact filter set, because their guidance asks
  for one and because a scheduler retry loop otherwise multiplies our request
  count for identical data.
* **`apply_url` is not touched here at all.** The adapter preserves it byte for
  byte; this client must not rewrite URLs, add parameters, or "helpfully"
  normalize them.
* **No network at import time**, and no network in tests: the transport is
  injectable, so the whole module is exercised offline.

Nothing in this module writes to the database or publishes an opportunity.
"""
from __future__ import annotations

import os
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.services.discovery.web3career_adapter import (
    MAX_RECORDS_PER_PAYLOAD,
    Web3CareerAdapterError,
    normalize_payload,
    parse_json_payload,
)
from app.services.opportunity_intake import FetchedOpportunityInput

TOKEN_ENV_VAR = "WEB3CAREER_API_TOKEN"
BASE_URL = "https://web3.career/api/v1"
API_MAX_LIMIT = 100
DEFAULT_LIMIT = MAX_RECORDS_PER_PAYLOAD
DEFAULT_CACHE_TTL_SECONDS = 300.0
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 10.0
JITTER_RATIO = 0.20
REDACTED = "[redacted]"
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
# Values shaped like a filter slug. The provider returns an empty list for
# unknown-but-wellformed filter values instead of an error, so shape is the only
# thing worth validating here; membership is not knowable without their list.
_SLUG_MAX_LENGTH = 64


class Web3CareerClientError(RuntimeError):
    """Base class for every failure this client can raise."""


class Web3CareerConfigurationError(Web3CareerClientError):
    """The client was constructed or called with unusable configuration."""


class Web3CareerAuthError(Web3CareerClientError):
    """401/403: the token was rejected. Never retried, never echoed."""


class Web3CareerRateLimitError(Web3CareerClientError):
    """429 survived every retry."""


class Web3CareerTransportError(Web3CareerClientError):
    """5xx or network failure survived every retry."""


class Web3CareerResponseError(Web3CareerClientError):
    """A response arrived but could not become records (other 4xx, bad JSON, cap)."""


@dataclass(frozen=True)
class HttpResponse:
    """The minimum a transport must return."""

    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FetchResult:
    """What one fetch produced. `url` is always safe to log."""

    payload: Any
    records: list[FetchedOpportunityInput]
    raw_record_count: int
    from_cache: bool
    attempts: int
    url: str
    # Set only when the caller asked not to normalize and normalization failed.
    # It carries the adapter's reason so a diagnostic run can report it without
    # making a second request.
    normalize_error: str | None = None


Transport = Callable[[str, Mapping[str, str], float], HttpResponse]


def _urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    """Default transport: stdlib only, so no new dependency enters the project."""
    request = Request(url, headers=dict(headers), method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https host
            return HttpResponse(
                status=getattr(response, "status", 200),
                body=response.read(),
                headers={k.lower(): v for k, v in response.headers.items()},
            )
    except Exception as exc:  # URLError, HTTPError, socket timeout, ssl errors
        status = getattr(exc, "code", None)
        body = b""
        if status is not None:
            try:
                body = exc.read() or b""
            except Exception:
                body = b""
            return HttpResponse(status=int(status), body=body)
        raise exc


def _redact(text: str, token: str | None) -> str:
    """Strip the token from anything a developer, log or traceback will see."""
    if token:
        text = text.replace(token, REDACTED)
    return text


def _is_slug(value: str) -> bool:
    """Lowercase, hyphen-separated, ASCII. The provider matches case-sensitively
    and answers an unrecognised value with an empty list rather than an error, so
    an uppercase slug would look like "no jobs today" forever."""
    if not value or len(value) > _SLUG_MAX_LENGTH:
        return False
    return all(
        part and part.isascii() and part.isalnum() and part == part.lower()
        for part in value.split("-")
    )


class Web3CareerClient:
    """A single-use-per-call client for the jobs endpoint.

    Deliberately synchronous and dependency-free: the scheduler that calls it is
    expected to run it off the event loop (the repo already does this for other
    blocking work).
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        base_url: str = BASE_URL,
        transport: Transport | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cache_ttl: float = DEFAULT_CACHE_TTL_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        user_agent: str = "Radar-OpportunityDiscovery/1.0",
        contact_url: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._token = token if token is not None else os.environ.get(TOKEN_ENV_VAR)
        self._base_url = base_url
        self._transport: Transport = transport or _urllib_transport
        self._timeout = timeout
        self._cache_ttl = cache_ttl
        self._max_retries = max(0, int(max_retries))
        self._sleep = sleep
        self._monotonic = monotonic
        self._rand = rand
        self._cache: dict[tuple[tuple[str, str], ...], tuple[float, Any]] = {}

        agent = user_agent if contact_url is None else f"{user_agent} (+{contact_url})"
        self._headers = {"Accept": "application/json", "User-Agent": agent}

    # ------------------------------------------------------------------ public

    def fetch(
        self,
        *,
        limit: int = DEFAULT_LIMIT,
        tag: str | None = None,
        country: str | None = None,
        remote: bool | None = None,
        show_description: bool = False,
        use_cache: bool = True,
        normalize: bool = True,
    ) -> FetchResult:
        """Fetch and normalize one page of listings.

        `show_description=False` for list views; `True` only when a detail view
        genuinely needs the body, per the provider's guidance.
        """
        params = self._build_params(
            limit=limit,
            tag=tag,
            country=country,
            remote=remote,
            show_description=show_description,
        )
        cache_key = tuple(sorted(params.items()))

        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None and cached[0] > self._monotonic():
                payload = cached[1]
                return self._result(
                    payload, params, attempts=0, from_cache=True, normalize=normalize
                )

        payload, attempts = self._request(params)

        if use_cache and self._cache_ttl > 0:
            self._cache[cache_key] = (self._monotonic() + self._cache_ttl, payload)

        return self._result(
            payload, params, attempts=attempts, from_cache=False, normalize=normalize
        )

    def invalidate_cache(self) -> None:
        self._cache.clear()

    # ----------------------------------------------------------------- internal

    def _build_params(
        self,
        *,
        limit: int,
        tag: str | None,
        country: str | None,
        remote: bool | None,
        show_description: bool,
    ) -> dict[str, str]:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise Web3CareerConfigurationError("limit must be an integer.")
        if not 1 <= limit <= API_MAX_LIMIT:
            raise Web3CareerConfigurationError(
                f"limit must be between 1 and {API_MAX_LIMIT}; the provider rejects larger pages."
            )
        if limit > MAX_RECORDS_PER_PAYLOAD:
            raise Web3CareerConfigurationError(
                f"limit {limit} exceeds the {MAX_RECORDS_PER_PAYLOAD}-record staging cap. "
                "Fetching more would be rejected wholesale after the request was paid for."
            )
        if not isinstance(show_description, bool):
            raise Web3CareerConfigurationError("show_description must be True or False.")

        params: dict[str, str] = {"limit": str(limit)}
        for name, value in (("tag", tag), ("country", country)):
            if value is None:
                continue
            if not isinstance(value, str) or not _is_slug(value):
                raise Web3CareerConfigurationError(
                    f"{name} must be a lowercase slug such as 'solidity' or 'united-states'; "
                    "the provider silently returns nothing for values it does not recognise."
                )
            params[name] = value
        if remote is not None:
            if not isinstance(remote, bool):
                raise Web3CareerConfigurationError("remote must be True, False, or None.")
            params["remote"] = "true" if remote else "false"
        if show_description:
            params["show_description"] = "true"
        return params

    def _request(self, params: dict[str, str]) -> tuple[Any, int]:
        token = self._token
        if not token or not token.strip():
            raise Web3CareerConfigurationError(
                f"{TOKEN_ENV_VAR} is not set. It belongs in the environment (Vercel env vars in "
                "production), never in code, never in git, and never in a client-side bundle."
            )

        query = urlencode({**params, "token": token})
        url = f"{self._base_url}?{query}"
        safe_url = _redact(url, token)

        attempts = 0
        last_status: int | None = None
        last_detail = ""

        while True:
            attempts += 1
            try:
                response = self._transport(url, self._headers, self._timeout)
            except Exception as exc:  # network-level failure
                last_status, last_detail = None, type(exc).__name__
                if attempts > self._max_retries:
                    raise Web3CareerTransportError(
                        _redact(
                            f"Network failure after {attempts} attempt(s) for {safe_url} "
                            f"({type(exc).__name__}).",
                            token,
                        )
                    ) from None
                self._sleep(self._backoff(attempts, None))
                continue

            status = response.status
            last_status = status

            if 200 <= status < 300:
                return self._parse(response.body, safe_url, token), attempts

            if status in (401, 403):
                raise Web3CareerAuthError(
                    _redact(
                        f"The API rejected the token (HTTP {status}) for {safe_url}. "
                        "Not retried: a rejected token stays rejected. Check that "
                        f"{TOKEN_ENV_VAR} holds the value issued to Radar and that the "
                        "apply_url link rule is in force.",
                        token,
                    )
                )

            if status in _RETRYABLE_STATUS:
                if attempts > self._max_retries:
                    error_class = (
                        Web3CareerRateLimitError if status == 429 else Web3CareerTransportError
                    )
                    raise error_class(
                        _redact(
                            f"HTTP {status} after {attempts} attempt(s) for {safe_url}.",
                            token,
                        )
                    )
                self._sleep(self._backoff(attempts, response.headers))
                continue

            # Any other 4xx is our mistake, not a transient one: fail immediately.
            raise Web3CareerResponseError(
                _redact(
                    f"HTTP {status} for {safe_url}. {self._short_body(response.body)}",
                    token,
                )
            )

    def _parse(self, body: bytes, safe_url: str, token: str) -> Any:
        if not body:
            # An empty 200 is a real outcome (no listings for that filter), but an
            # empty body is not valid JSON, so treat it as zero results rather than
            # an error - the adapter's contract for "nothing today".
            return []
        try:
            return parse_json_payload(body)
        except Web3CareerAdapterError as exc:
            raise Web3CareerResponseError(
                _redact(f"{exc} Response came from {safe_url}.", token)
            ) from None

    def _result(
        self,
        payload: Any,
        params: dict[str, str],
        *,
        attempts: int,
        from_cache: bool,
        normalize: bool = True,
    ) -> FetchResult:
        records: list[FetchedOpportunityInput] = []
        normalize_error: str | None = None
        try:
            records = normalize_payload(payload)
        except Web3CareerAdapterError as exc:
            # A diagnostic caller (--inspect) needs the payload even when the field
            # mapping is wrong; a scheduler must still fail loudly.
            if normalize:
                raise Web3CareerResponseError(str(exc)) from None
            normalize_error = str(exc)

        public_params = {k: v for k, v in params.items()}
        safe_url = _redact(f"{self._base_url}?{urlencode(public_params)}", self._token)
        return FetchResult(
            payload=payload,
            records=records,
            raw_record_count=len(records),
            from_cache=from_cache,
            attempts=attempts,
            url=safe_url,
            normalize_error=normalize_error,
        )

    def _backoff(self, attempt: int, headers: Mapping[str, str] | None) -> float:
        """Exponential backoff, capped, with ±20% jitter; honours Retry-After."""
        delay = min(BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)), BACKOFF_MAX_SECONDS)
        if headers:
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after:
                try:
                    delay = min(float(retry_after), BACKOFF_MAX_SECONDS)
                except (TypeError, ValueError):
                    pass
        jitter = 1.0 + (self._rand() * 2 - 1) * JITTER_RATIO
        return max(0.0, delay * jitter)

    @staticmethod
    def _short_body(body: bytes, limit: int = 200) -> str:
        try:
            text = body.decode("utf-8", errors="replace").strip()
        except Exception:
            return ""
        text = " ".join(text.split())
        return text[:limit] + ("..." if len(text) > limit else "")


def fetch_web3career_page(**kwargs: Any) -> FetchResult:
    """Convenience wrapper for a one-off call (a script, a preview deploy)."""
    client_kwargs = {
        key: kwargs.pop(key)
        for key in ("token", "transport", "timeout", "cache_ttl", "max_retries", "contact_url")
        if key in kwargs
    }
    return Web3CareerClient(**client_kwargs).fetch(**kwargs)


__all__ = [
    "API_MAX_LIMIT",
    "DEFAULT_LIMIT",
    "FetchResult",
    "HttpResponse",
    "TOKEN_ENV_VAR",
    "Web3CareerAuthError",
    "Web3CareerClient",
    "Web3CareerClientError",
    "Web3CareerConfigurationError",
    "Web3CareerRateLimitError",
    "Web3CareerResponseError",
    "Web3CareerTransportError",
    "fetch_web3career_page",
]
