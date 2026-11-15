"""Offline tests for the Web3.Career client. No network, no token, no database.

Every case injects a transport, so nothing here can reach the provider even by
accident. The fixture payloads mirror the documented response shape: a root array
of metadata strings with one nested array of job dictionaries.

Run:  python -m scripts.test_web3career_client
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.discovery import web3career_client as client_module  # noqa: E402
from app.services.discovery.web3career_adapter import (  # noqa: E402
    MAX_RECORDS_PER_PAYLOAD,
    Web3CareerAdapterError,
)
from app.services.discovery.web3career_client import (  # noqa: E402
    API_MAX_LIMIT,
    DEFAULT_LIMIT,
    TOKEN_ENV_VAR,
    HttpResponse,
    Web3CareerAuthError,
    Web3CareerClient,
    Web3CareerClientError,
    Web3CareerConfigurationError,
    Web3CareerRateLimitError,
    Web3CareerResponseError,
    Web3CareerTransportError,
)

TEST_TOKEN = "tok_fixture_never_a_real_token"

# The exact string the provider will hand us: tracking params already present,
# in their order, and the one thing we must never touch.
APPLY_URL = "https://web3.career/apply/155983?utm_source=web3career&utm_medium=api&ref=radar"


def job(index: int, *, apply_url: str = APPLY_URL) -> dict:
    return {
        "id": 155983 + index,
        "title": f"Solidity Engineer {index}",
        "description": "<p>Build things. Contact hiring{'@'}example.com or +1 555 0100.</p>",
        "apply_url": apply_url,
        "url": f"https://web3.career/solidity-engineer-acme/{155983 + index}",
        "company": "Acme",
        "location": "Remote",
        "date": "2026-11-01",
        "tags": ["solidity", "remote"],
    }


def payload(records: list[dict], *, metadata: bool = True) -> bytes:
    root: list = []
    if metadata:
        root.append("Web3.Career API")
        root.append("page 1")
    root.append(records)
    return json.dumps(root).encode("utf-8")


class Recorder:
    """A transport that replays queued responses and records what it saw."""

    def __init__(self, *responses: HttpResponse) -> None:
        self._responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, url: str, headers, timeout) -> HttpResponse:
        self.calls.append({"url": url, "headers": dict(headers), "timeout": timeout})
        if not self._responses:
            raise AssertionError(f"unexpected extra request: {url}")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def urls(self) -> list[str]:
        return [call["url"] for call in self.calls]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(transport, clock: Clock | None = None, **kwargs) -> Web3CareerClient:
    clock = clock or Clock()
    kwargs.setdefault("token", TEST_TOKEN)
    kwargs.setdefault("rand", lambda: 0.5)  # midpoint: jitter factor exactly 1.0
    return Web3CareerClient(
        transport=transport, sleep=clock.sleep, monotonic=clock.monotonic, **kwargs
    )


class ConfigurationTests(unittest.TestCase):
    def test_missing_token_fails_before_any_request(self):
        recorder = Recorder()
        client = Web3CareerClient(token="", transport=recorder)
        with self.assertRaises(Web3CareerConfigurationError) as ctx:
            client.fetch()
        self.assertIn(TOKEN_ENV_VAR, str(ctx.exception))
        self.assertEqual(recorder.calls, [])

    def test_token_is_read_from_the_environment(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        previous = __import__("os").environ.get(TOKEN_ENV_VAR)
        __import__("os").environ[TOKEN_ENV_VAR] = TEST_TOKEN
        try:
            client = Web3CareerClient(transport=recorder)
            result = client.fetch()
        finally:
            if previous is None:
                __import__("os").environ.pop(TOKEN_ENV_VAR, None)
            else:
                __import__("os").environ[TOKEN_ENV_VAR] = previous
        self.assertEqual(len(result.records), 1)
        self.assertEqual(len(recorder.calls), 1)

    def test_limit_bounds_are_enforced_without_a_request(self):
        for bad in (0, -1, API_MAX_LIMIT + 1, 10_000, True, "10", 3.0):
            with self.subTest(limit=bad):
                recorder = Recorder()
                client = make_client(recorder)
                with self.assertRaises(Web3CareerConfigurationError):
                    client.fetch(limit=bad)
                self.assertEqual(recorder.calls, [])

    def test_limit_above_staging_cap_is_refused(self):
        recorder = Recorder()
        client = make_client(recorder)
        with self.assertRaises(Web3CareerConfigurationError) as ctx:
            client.fetch(limit=MAX_RECORDS_PER_PAYLOAD + 1)
        self.assertIn("staging cap", str(ctx.exception))
        self.assertEqual(recorder.calls, [])

    def test_default_limit_matches_the_staging_cap(self):
        self.assertEqual(DEFAULT_LIMIT, MAX_RECORDS_PER_PAYLOAD)

    def test_filter_slugs_are_validated(self):
        for bad in ("United States", "united states", "Solidity", "a/b", "-x", "x-", ""):
            with self.subTest(tag=bad):
                recorder = Recorder()
                with self.assertRaises(Web3CareerConfigurationError):
                    make_client(recorder).fetch(tag=bad)
                self.assertEqual(recorder.calls, [])
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        make_client(recorder).fetch(tag="solidity", country="united-states", remote=True)
        self.assertIn("tag=solidity", recorder.urls[0])
        self.assertIn("country=united-states", recorder.urls[0])
        self.assertIn("remote=true", recorder.urls[0])


class SuccessTests(unittest.TestCase):
    def test_mixed_type_root_array_is_parsed(self):
        recorder = Recorder(HttpResponse(200, payload([job(1), job(2)])))
        result = make_client(recorder).fetch()
        self.assertEqual(len(result.records), 2)
        self.assertEqual(result.attempts, 1)
        self.assertFalse(result.from_cache)

    def test_apply_url_is_preserved_byte_for_byte(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        result = make_client(recorder).fetch()
        self.assertEqual(result.records[0].destination_url, APPLY_URL)
        # Nothing may be appended, reordered, or stripped - not even a slash.
        self.assertEqual(len(result.records[0].destination_url), len(APPLY_URL))
        self.assertIn("utm_source=web3career", result.records[0].destination_url)
        self.assertIn("ref=radar", result.records[0].destination_url)

    def test_request_url_carries_the_token_and_the_page_limit(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        make_client(recorder).fetch(limit=5, show_description=False)
        url = recorder.urls[0]
        self.assertIn("limit=5", url)
        self.assertIn(f"token={TEST_TOKEN}", url)
        self.assertNotIn("show_description", url)

    def test_returned_url_never_contains_the_token(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        result = make_client(recorder).fetch()
        self.assertNotIn(TEST_TOKEN, result.url)

    def test_empty_body_is_zero_results_not_an_error(self):
        recorder = Recorder(HttpResponse(200, b""))
        result = make_client(recorder).fetch()
        self.assertEqual(result.records, [])
        self.assertEqual(result.raw_record_count, 0)

    def test_empty_jobs_array_is_zero_results(self):
        recorder = Recorder(HttpResponse(200, payload([])))
        result = make_client(recorder).fetch()
        self.assertEqual(result.records, [])


class RetryTests(unittest.TestCase):
    def test_rate_limit_then_success_uses_two_waits(self):
        clock = Clock()
        recorder = Recorder(
            HttpResponse(429), HttpResponse(429), HttpResponse(200, payload([job(1)]))
        )
        result = make_client(recorder, clock).fetch()
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(len(clock.slept), 2)
        self.assertAlmostEqual(clock.slept[0], 1.0)  # 1s, no jitter at rand=0.5
        self.assertAlmostEqual(clock.slept[1], 2.0)  # doubling

    def test_backoff_is_capped_and_jittered(self):
        for rand, expected_first in ((0.0, 0.8), (0.5, 1.0), (1.0, 1.2)):
            with self.subTest(rand=rand):
                clock = Clock()
                recorder = Recorder(HttpResponse(503))
                client = make_client(recorder, clock, rand=lambda r=rand: r, max_retries=1)
                with self.assertRaises(Web3CareerTransportError):
                    client.fetch()
                self.assertAlmostEqual(clock.slept[0], expected_first)

        clock = Clock()
        recorder = Recorder(*[HttpResponse(500) for _ in range(4)])
        client = make_client(recorder, clock, max_retries=3)
        with self.assertRaises(Web3CareerTransportError):
            client.fetch()
        self.assertEqual(len(clock.slept), 3)
        self.assertAlmostEqual(clock.slept[0], 1.0)
        self.assertAlmostEqual(clock.slept[1], 2.0)
        self.assertAlmostEqual(clock.slept[2], 4.0)
        self.assertLessEqual(max(clock.slept), 10.0)

    def test_retry_after_header_is_honoured(self):
        clock = Clock()
        recorder = Recorder(
            HttpResponse(429, b"", {"retry-after": "5"}),
            HttpResponse(200, payload([job(1)])),
        )
        make_client(recorder, clock).fetch()
        self.assertAlmostEqual(clock.slept[0], 5.0)

    def test_rate_limit_exhaustion_raises_the_specific_error(self):
        clock = Clock()
        recorder = Recorder(*[HttpResponse(429) for _ in range(10)])
        with self.assertRaises(Web3CareerRateLimitError):
            make_client(recorder, clock, max_retries=3).fetch()
        self.assertEqual(len(recorder.calls), 4)

    def test_network_failure_is_retried_then_raised(self):
        clock = Clock()
        recorder = Recorder(*[ConnectionResetError("boom") for _ in range(10)])
        with self.assertRaises(Web3CareerTransportError):
            make_client(recorder, clock, max_retries=2).fetch()
        self.assertEqual(len(recorder.calls), 3)


class NoRetryOnAuthTests(unittest.TestCase):
    def test_401_and_403_are_not_retried(self):
        for status in (401, 403):
            with self.subTest(status=status):
                clock = Clock()
                recorder = Recorder(*[HttpResponse(status) for _ in range(10)])
                with self.assertRaises(Web3CareerAuthError):
                    make_client(recorder, clock).fetch()
                self.assertEqual(len(recorder.calls), 1)
                self.assertEqual(clock.slept, [])

    def test_auth_error_never_echoes_the_token(self):
        for status in (401, 403):
            with self.subTest(status=status):
                recorder = Recorder(HttpResponse(status))
                with self.assertRaises(Web3CareerAuthError) as ctx:
                    make_client(recorder).fetch()
                self.assertNotIn(TEST_TOKEN, str(ctx.exception))
                self.assertIn(client_module.REDACTED, str(ctx.exception))

    def test_other_4xx_fails_immediately(self):
        for status in (400, 404, 422):
            with self.subTest(status=status):
                clock = Clock()
                recorder = Recorder(HttpResponse(status, b'{"error":"bad request"}'))
                with self.assertRaises(Web3CareerResponseError):
                    make_client(recorder, clock).fetch()
                self.assertEqual(len(recorder.calls), 1)
                self.assertEqual(clock.slept, [])


class PayloadTests(unittest.TestCase):
    def test_malformed_json_is_a_response_error(self):
        recorder = Recorder(HttpResponse(200, b"<html>not json</html>"))
        with self.assertRaises(Web3CareerResponseError):
            make_client(recorder).fetch()

    def test_unknown_shape_is_a_response_error(self):
        recorder = Recorder(HttpResponse(200, json.dumps({"unexpected": "shape"}).encode()))
        with self.assertRaises(Web3CareerResponseError):
            make_client(recorder).fetch()

    def test_over_cap_payload_is_rejected_whole(self):
        records = [job(i) for i in range(MAX_RECORDS_PER_PAYLOAD + 1)]
        recorder = Recorder(HttpResponse(200, payload(records)))
        with self.assertRaises(Web3CareerResponseError) as ctx:
            make_client(recorder).fetch()
        self.assertIn("staging cap", str(ctx.exception))

    def test_adapter_error_is_wrapped_and_token_free(self):
        recorder = Recorder(HttpResponse(200, b"{bad"))
        with self.assertRaises(Web3CareerResponseError) as ctx:
            make_client(recorder).fetch()
        self.assertNotIn(TEST_TOKEN, str(ctx.exception))


class CacheTests(unittest.TestCase):
    def test_second_identical_call_is_served_from_cache(self):
        clock = Clock()
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        client = make_client(recorder, clock)
        first = client.fetch(limit=5)
        second = client.fetch(limit=5)
        self.assertFalse(first.from_cache)
        self.assertTrue(second.from_cache)
        self.assertEqual(second.attempts, 0)
        self.assertEqual(len(recorder.calls), 1)

    def test_cache_expires_after_five_minutes(self):
        clock = Clock()
        recorder = Recorder(HttpResponse(200, payload([job(1)])), HttpResponse(200, payload([job(2)])))
        client = make_client(recorder, clock)
        client.fetch(limit=5)
        clock.now += 299
        self.assertTrue(client.fetch(limit=5).from_cache)
        clock.now += 2
        self.assertFalse(client.fetch(limit=5).from_cache)
        self.assertEqual(len(recorder.calls), 2)

    def test_different_filters_do_not_share_a_cache_entry(self):
        clock = Clock()
        recorder = Recorder(HttpResponse(200, payload([job(1)])), HttpResponse(200, payload([job(2)])))
        client = make_client(recorder, clock)
        client.fetch(limit=5, tag="solidity")
        client.fetch(limit=5, country="nigeria")
        self.assertEqual(len(recorder.calls), 2)

    def test_cache_can_be_bypassed(self):
        clock = Clock()
        recorder = Recorder(HttpResponse(200, payload([job(1)])), HttpResponse(200, payload([job(2)])))
        client = make_client(recorder, clock)
        client.fetch(limit=5)
        client.fetch(limit=5, use_cache=False)
        self.assertEqual(len(recorder.calls), 2)

    def test_invalidate_cache_forces_a_refetch(self):
        clock = Clock()
        recorder = Recorder(HttpResponse(200, payload([job(1)])), HttpResponse(200, payload([job(2)])))
        client = make_client(recorder, clock)
        client.fetch(limit=5)
        client.invalidate_cache()
        client.fetch(limit=5)
        self.assertEqual(len(recorder.calls), 2)


class DiagnosticModeTests(unittest.TestCase):
    """normalize=False exists so --inspect can show a payload the adapter rejects."""

    def test_default_still_fails_loudly(self):
        # No url field and a non-numeric id: nothing to derive a canonical link from,
        # so this record cannot be mapped and a scheduled run must refuse it.
        broken = {"id": "not-a-number", "title": "Engineer", "apply_url": APPLY_URL}
        recorder = Recorder(HttpResponse(200, payload([broken])))
        with self.assertRaises(Web3CareerResponseError):
            make_client(recorder).fetch()

    def test_normalize_false_returns_the_payload_without_raising(self):
        broken = {"id": "not-a-number", "title": "Engineer", "apply_url": APPLY_URL}
        recorder = Recorder(HttpResponse(200, payload([broken])))
        result = make_client(recorder).fetch(normalize=False)
        self.assertEqual(result.records, [])
        self.assertIsNotNone(result.normalize_error)
        self.assertIn("source URL", result.normalize_error)
        self.assertTrue(result.payload)  # the raw payload is still available

    def test_normalize_false_still_returns_records_when_they_normalize(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        result = make_client(recorder).fetch(normalize=False)
        self.assertEqual(len(result.records), 1)
        self.assertIsNone(result.normalize_error)


class TokenHygieneTests(unittest.TestCase):
    """One sweep: no failure mode may leak the token."""

    def test_no_error_message_contains_the_token(self):
        scenarios = [
            (Web3CareerAuthError, [HttpResponse(401)]),
            (Web3CareerAuthError, [HttpResponse(403)]),
            (Web3CareerResponseError, [HttpResponse(400, b"bad")]),
            (Web3CareerResponseError, [HttpResponse(200, b"not json")]),
            (Web3CareerRateLimitError, [HttpResponse(429) for _ in range(10)]),
            (Web3CareerTransportError, [HttpResponse(503) for _ in range(10)]),
            (Web3CareerTransportError, [ConnectionResetError("x") for _ in range(10)]),
        ]
        for expected, responses in scenarios:
            with self.subTest(expected=expected.__name__):
                recorder = Recorder(*responses)
                with self.assertRaises(expected) as ctx:
                    make_client(recorder, max_retries=2).fetch()
                message = str(ctx.exception)
                self.assertNotIn(TEST_TOKEN, message)
                self.assertNotIn("tok_", message)

    def test_user_agent_identifies_radar_and_can_carry_contact(self):
        recorder = Recorder(HttpResponse(200, payload([job(1)])))
        client = make_client(recorder, contact_url="https://radar-discover.vercel.app")
        client.fetch()
        agent = recorder.calls[0]["headers"]["User-Agent"]
        self.assertTrue(agent.startswith("Radar-OpportunityDiscovery/1.0"))
        self.assertIn("radar-discover.vercel.app", agent)

    def test_client_error_hierarchy_is_catchable_at_the_base(self):
        for exc in (
            Web3CareerAuthError,
            Web3CareerRateLimitError,
            Web3CareerTransportError,
            Web3CareerResponseError,
            Web3CareerConfigurationError,
        ):
            self.assertTrue(issubclass(exc, Web3CareerClientError))

    def test_adapter_error_type_is_not_leaked_from_fetch(self):
        recorder = Recorder(HttpResponse(200, b"{oops"))
        with self.assertRaises(Web3CareerClientError) as ctx:
            make_client(recorder).fetch()
        self.assertNotIsInstance(ctx.exception, Web3CareerAdapterError)


if __name__ == "__main__":
    unittest.main(verbosity=2)
