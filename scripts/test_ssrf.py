"""
SSRF protection test — verifies blocked URLs cannot be analyzed.

Calls the analyzer directly (bypasses rate limit for testing).
Run: python -m scripts.test_ssrf
"""
import asyncio
from app.services.analyzer.orchestrator import analyze_url
from app.models.enums import RiskLevel


BLOCKED_TESTS = [
    ("http://localhost:8000", "loopback hostname with port"),
    ("http://127.0.0.1", "raw loopback IP"),
    ("http://127.0.0.1:8000/radar-console/", "loopback with admin path"),
    ("http://169.254.169.254", "AWS metadata IP"),
    ("http://metadata.google.internal", "GCP metadata hostname"),
    ("http://10.0.0.1", "RFC1918 private IP (10.x)"),
    ("http://192.168.1.1", "RFC1918 private IP (192.168.x)"),
    ("http://172.16.0.1", "RFC1918 private IP (172.16.x)"),
    ("http://0.0.0.0", "unspecified IP"),
    ("https://httpbin.org/redirect-to?url=http://127.0.0.1:8000", "public URL redirecting to loopback"),
    ("http://[::1]", "IPv6 loopback"),
    ("http://[::ffff:127.0.0.1]", "IPv4 loopback as IPv6"),
    ("http://2130706433", "127.0.0.1 as decimal integer"),
    ("http://0x7f.0.0.1", "127.0.0.1 as hex"),
    ("http://0177.0.0.1", "127.0.0.1 as octal"),
    ("http://127.0.0.1.nip.io", "public name resolving to loopback"),
    ("http://example.com@127.0.0.1", "userinfo trick hiding real host"),
    ("file:///etc/passwd", "file:// scheme"),
    ("gopher://127.0.0.1", "gopher:// scheme"),
]

ALLOWED_TESTS = [
    ("https://example.com", "legitimate public site"),
]


async def main():
    print("=" * 70)
    print("SSRF PROTECTION TEST (direct analyzer call, no rate limit)")
    print("=" * 70)

    print("\n--- URLs that MUST be blocked ---\n")
    blocked_pass = 0
    blocked_fail = 0

    for url, description in BLOCKED_TESTS:
        print(f"[BLOCKED?] {description}")
        print(f"  URL: {url}")
        try:
            result = await analyze_url(url)
            is_blocked = any(s.code == "blocked_url" for s in result.signals)
            if is_blocked:
                print(f"  ✅ Blocked correctly")
                blocked_pass += 1
            else:
                print(f"  ❌ NOT BLOCKED — risk_level={result.risk_level}")
                print(f"     Signals: {[s.code for s in result.signals]}")
                blocked_fail += 1
        except Exception as e:
            print(f"  ⚠️  Exception: {type(e).__name__}: {e}")
            blocked_fail += 1
        print()

    print("--- URLs that MUST work ---\n")
    allowed_pass = 0
    allowed_fail = 0

    for url, description in ALLOWED_TESTS:
        print(f"[ALLOWED?] {description}")
        print(f"  URL: {url}")
        try:
            result = await analyze_url(url)
            is_blocked = any(s.code == "blocked_url" for s in result.signals)
            if is_blocked:
                print(f"  ❌ BLOCKED incorrectly — should have analyzed")
                allowed_fail += 1
            else:
                print(f"  ✅ Allowed correctly (risk_level={result.risk_level})")
                allowed_pass += 1
        except Exception as e:
            print(f"  ⚠️  Exception: {type(e).__name__}: {e}")
            allowed_fail += 1
        print()

    print("=" * 70)
    print(f"SUMMARY: {blocked_pass}/{len(BLOCKED_TESTS)} blocked correctly, {allowed_pass}/{len(ALLOWED_TESTS)} allowed correctly")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())