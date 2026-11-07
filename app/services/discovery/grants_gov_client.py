"""Narrow Grants.gov API client with pinned public-IP HTTPS connections.

Only the two documented POST endpoints are callable. Redirects, proxies,
cookies, arbitrary URLs, and unbounded response bodies are not supported.
"""
from dataclasses import dataclass
import asyncio
import http.client
import ipaddress
import json
import socket
import ssl
from typing import Any


API_HOST = "api.grants.gov"
SEARCH_PATH = "/v1/api/search2"
DETAIL_PATH = "/v1/api/fetchOpportunity"
MAX_SEARCH_BYTES = 768 * 1024
MAX_DETAIL_BYTES = 2 * 1024 * 1024
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 12
MAX_ATTEMPTS = 2


class GrantsGovAPIError(RuntimeError):
    def __init__(self, code: str, *, status_code: int | None = None):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class APIResponse:
    status_code: int
    body: dict[str, Any]


def _public_ip_addresses(host: str) -> list[str]:
    try:
        records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise GrantsGovAPIError("dns_resolution_failed") from exc

    addresses: list[str] = []
    for record in records:
        raw_ip = record[4][0]
        try:
            parsed = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        except ValueError as exc:
            raise GrantsGovAPIError("dns_address_invalid") from exc
        # Fail closed if any answer is private, reserved, loopback, link-local,
        # multicast, unspecified, or otherwise not globally routable.
        if not parsed.is_global:
            raise GrantsGovAPIError("dns_address_not_public")
        normalized = parsed.compressed
        if normalized not in addresses:
            addresses.append(normalized)
    if not addresses:
        raise GrantsGovAPIError("dns_no_addresses")
    return sorted(addresses)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a vetted numeric IP while verifying TLS for the API hostname."""

    def __init__(self, hostname: str, pinned_ip: str, *, timeout: float):
        context = ssl.create_default_context()
        super().__init__(hostname, port=443, timeout=timeout, context=context)
        self._pinned_ip = pinned_ip
        self._tls_hostname = hostname

    def connect(self) -> None:
        raw = socket.create_connection(
            (self._pinned_ip, self.port),
            timeout=self.timeout,
            source_address=self.source_address,
        )
        try:
            peer = ipaddress.ip_address(raw.getpeername()[0].split("%", 1)[0])
            expected = ipaddress.ip_address(self._pinned_ip)
            if peer != expected:
                raise GrantsGovAPIError("peer_ip_mismatch")
            if self._tunnel_host:
                # No proxy/tunnel is configured or supported for this client.
                raise GrantsGovAPIError("proxy_tunnel_not_allowed")
            self.sock = self._context.wrap_socket(raw, server_hostname=self._tls_hostname)
            # Keep DNS/connect/TLS establishment short while allowing the
            # bounded response body its separately documented read window.
            self.sock.settimeout(READ_TIMEOUT_SECONDS)
        except Exception:
            raw.close()
            raise


def _blocking_post_json(
    path: str,
    payload: dict[str, Any],
    *,
    user_agent: str,
    max_bytes: int,
) -> APIResponse:
    if path not in {SEARCH_PATH, DETAIL_PATH}:
        raise GrantsGovAPIError("endpoint_not_allowlisted")

    pinned_ip = _public_ip_addresses(API_HOST)[0]
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    connection = _PinnedHTTPSConnection(
        API_HOST,
        pinned_ip,
        timeout=CONNECT_TIMEOUT_SECONDS,
    )
    try:
        connection.request(
            "POST",
            path,
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "User-Agent": user_agent,
                "Connection": "close",
            },
        )
        response = connection.getresponse()
        status = int(response.status)
        if 300 <= status < 400:
            # Do not follow API redirects; a redirect is an operator-review event.
            raise GrantsGovAPIError("unexpected_redirect", status_code=status)
        length_header = response.getheader("Content-Length")
        if length_header:
            try:
                if int(length_header) > max_bytes:
                    raise GrantsGovAPIError("response_too_large", status_code=status)
            except ValueError:
                raise GrantsGovAPIError("invalid_content_length", status_code=status)
        raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise GrantsGovAPIError("response_too_large", status_code=status)
        if status != 200:
            raise GrantsGovAPIError("http_error", status_code=status)
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GrantsGovAPIError("invalid_json", status_code=status) from exc
        if not isinstance(decoded, dict):
            raise GrantsGovAPIError("invalid_json_schema", status_code=status)
        return APIResponse(status_code=status, body=decoded)
    except GrantsGovAPIError:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as exc:
        raise GrantsGovAPIError("transport_error") from exc
    finally:
        connection.close()


class GrantsGovAPIClient:
    """The live implementation. Tests should inject a mocked client instead."""

    def __init__(self, contact_url: str):
        self.user_agent = f"Radar-OpportunityDiscovery/1.0 (+{contact_url})"

    async def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        max_bytes: int,
    ) -> APIResponse:
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = await asyncio.to_thread(
                    _blocking_post_json,
                    path,
                    payload,
                    user_agent=self.user_agent,
                    max_bytes=max_bytes,
                )
                error_code = response.body.get("errorcode")
                if str(error_code) != "0":
                    raise GrantsGovAPIError("api_error", status_code=response.status_code)
                return response
            except GrantsGovAPIError as exc:
                retryable = exc.status_code == 429 or (
                    exc.status_code is not None and 500 <= exc.status_code <= 599
                )
                if not retryable or attempt + 1 >= MAX_ATTEMPTS:
                    raise
                # Low-volume, bounded backoff; no unbounded polling or scheduler.
                await asyncio.sleep(1.0 * (attempt + 1))
        raise GrantsGovAPIError("retry_exhausted")

    async def search(self, *, start_record_num: int, rows: int) -> APIResponse:
        safe_rows = max(1, min(int(rows), 20))
        safe_start = max(0, int(start_record_num))
        return await self._post_json(
            SEARCH_PATH,
            {
                "rows": safe_rows,
                "startRecordNum": safe_start,
                "oppStatuses": "posted|closed|archived",
            },
            max_bytes=MAX_SEARCH_BYTES,
        )

    async def fetch_opportunity(self, opportunity_id: str) -> APIResponse:
        if not opportunity_id.isdigit() or len(opportunity_id) > 20:
            raise GrantsGovAPIError("invalid_source_record_id")
        return await self._post_json(
            DETAIL_PATH,
            {"opportunityId": int(opportunity_id)},
            max_bytes=MAX_DETAIL_BYTES,
        )
