"""
SSRF protection for the analyzer.

The analyzer makes HTTP requests to URLs users provide. Without validation,
this could be used to probe internal services (localhost, admin panels,
cloud metadata endpoints). This module blocks those destinations.

Rules:
- Reject well-known blocked hostnames (localhost, metadata, etc.)
- Reject reserved TLDs (.local, .internal, .localhost)
- Resolve the hostname; reject if any resolved IP is private, loopback,
  link-local, reserved, multicast, or unspecified
- The validation runs both on the initial URL and on every redirect target
"""
import ipaddress
import socket
from urllib.parse import urlparse


# Hostnames that must never be contacted
BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata",
    "metadata.google.internal",
    "metadata.google.internal.",
    "instance-data",
    "instance-data.",
    "0.0.0.0",
    "::1",
    "[::1]",
    "127.0.0.1",
}

# Domain suffixes reserved for internal networks
BLOCKED_SUFFIXES = (
    ".internal",
    ".local",
    ".localhost",
    ".test",
    ".example",
    ".invalid",
)


class UnsafeURLError(ValueError):
    """Raised when a URL points to a blocked destination."""
    pass


def _is_blocked_ip(ip_str: str) -> bool:
    """
    Return True if the given IP is in a range that should never be contacted
    by the analyzer.
    """
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    return (
        ip.is_private           # 10/8, 172.16/12, 192.168/16, fc00::/7
        or ip.is_loopback       # 127/8, ::1
        or ip.is_link_local     # 169.254/16, fe80::/10
        or ip.is_reserved       # 240/4, etc.
        or ip.is_multicast
        or ip.is_unspecified    # 0.0.0.0, ::
    )


def validate_url(url: str) -> None:
    parsed = urlparse(url)

    # 1. Reject non-http(s) schemes (file://, gopher://, ftp://, javascript:, etc.)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise UnsafeURLError(f"Only http and https URLs can be analyzed (got {scheme or 'no scheme'}).")

    host = (parsed.hostname or "").lower().strip()

    if not host:
        raise UnsafeURLError("URL has no hostname.")

    # 1. Exact hostname match
    if host in BLOCKED_HOSTNAMES:
        raise UnsafeURLError(f"Blocked hostname: {host}")

    # 2. Reserved suffix match
    if any(host.endswith(suffix) for suffix in BLOCKED_SUFFIXES):
        raise UnsafeURLError(f"Blocked hostname suffix: {host}")

    # 3. If it's a raw IP address, check directly
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip = None

    if ip is not None:
        if _is_blocked_ip(str(ip)):
            raise UnsafeURLError(f"Blocked IP address: {host}")
        return # Not an IP, resolve below

    # 4. Resolve DNS and check every returned IP
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise UnsafeURLError(f"DNS resolution failed for {host}: {e}")

    for info in infos:
        addr = info[4][0]
        if _is_blocked_ip(addr):
            raise UnsafeURLError(f"Hostname {host} resolves to blocked IP {addr}")