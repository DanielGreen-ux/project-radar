"""Browser QA for local-only toolbox inputs.

Install the optional browser-test dependency and Chromium once:
    python -m pip install -r requirements-dev.txt
    python -m playwright install chromium

Then run:
    python scripts/test_tool_input_privacy.py

The script starts Radar against a dedicated, retained SQLite QA database. It
checks every tool card, watches browser connection APIs, and verifies that
search/filter interactions do not submit a query or navigate. It never deletes
the QA database or writes tool inputs to Radar.
"""
from __future__ import annotations

import asyncio
import base64
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen
from urllib.parse import quote

from playwright.async_api import async_playwright


ROOT = Path(__file__).resolve().parents[1]
QA_DB = ROOT / "qa_tools_privacy_phase5.db"
WAIT_SECONDS = 45
API_RESOURCE_TYPES = {"fetch", "xhr", "websocket", "eventsource"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_METADATA_MARKER = b"RADAR_PRIVATE_METADATA_TEST"


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    checksum = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)


def make_test_png(width: int = 240, height: int = 120) -> bytes:
    row = b"\x00" + b"\xf5\xf5\xf5" * width
    pixels = row * height
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    metadata = b"Comment\x00" + PNG_METADATA_MARKER
    return (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"tEXt", metadata)
        + png_chunk(b"IDAT", zlib.compress(pixels))
        + png_chunk(b"IEND", b"")
    )


def png_chunk_types(data: bytes) -> set[bytes]:
    chunk_types: set[bytes] = set()
    offset = len(PNG_SIGNATURE)
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        if offset + length + 12 > len(data):
            break
        chunk_types.add(kind)
        offset += length + 12
        if kind == b"IEND":
            break
    return chunk_types


NETWORK_GUARD = r"""
(() => {
    const attempts = [];
    Object.defineProperty(window, "__toolNetworkAttempts", { value: attempts });
    const record = (kind, target) => {
        attempts.push({ kind, target: String(target ?? "") });
    };

    window.fetch = (input) => {
        record("fetch", input && input.url ? input.url : input);
        return Promise.reject(new Error("Blocked by local-input privacy QA"));
    };

    const NativeXHR = window.XMLHttpRequest;
    window.XMLHttpRequest = function () {
        const xhr = new NativeXHR();
        xhr.open = (method, url) => {
            record("XMLHttpRequest", `${method} ${url}`);
            throw new Error("Blocked by local-input privacy QA");
        };
        return xhr;
    };
    window.XMLHttpRequest.prototype = NativeXHR.prototype;

    if (navigator.sendBeacon) {
        Object.defineProperty(navigator, "sendBeacon", {
            configurable: true,
            value: (url) => {
                record("sendBeacon", url);
                return false;
            },
        });
    }

    if (window.WebSocket) {
        window.WebSocket = function (url) {
            record("WebSocket", url);
            throw new Error("Blocked by local-input privacy QA");
        };
    }

    if (window.EventSource) {
        window.EventSource = function (url) {
            record("EventSource", url);
            throw new Error("Blocked by local-input privacy QA");
        };
    }
})();
"""


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def sqlite_url(path: Path) -> str:
    # SQLAlchemy accepts the absolute POSIX-style path on both Windows and POSIX.
    return "sqlite+aiosqlite:///" + path.resolve().as_posix()


def start_server(port: int, log_file):
    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "development",
            "DATABASE_URL": sqlite_url(QA_DB),
            "SECRET_KEY": "qa-only-local-tool-input-privacy-key",
            "ACCOUNTS_ENABLED": "false",
            "COMMUNITY_VOTES_ENABLED": "false",
        }
    )
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )


def wait_for_server(process: subprocess.Popen, base_url: str, log_file) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    last_error = "server did not respond"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log_file.seek(0)
            output = log_file.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"QA server exited early.\n{output}")
        try:
            with urlopen(base_url + "/health", timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError) as exc:
            last_error = str(exc)
        time.sleep(0.2)
    raise RuntimeError(f"QA server did not become ready: {last_error}")


def request_summary(requests):
    return [
        f"{item['type']} {item['method']} {item['url']}"
        for item in requests
    ]


async def run_browser_checks(base_url: str) -> int:
    request_log = []

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context()
        await context.add_init_script(NETWORK_GUARD)

        async def block_external_fonts(route):
            await route.abort()

        await context.route("https://fonts.googleapis.com/**", block_external_fonts)
        await context.route("https://fonts.gstatic.com/**", block_external_fonts)

        page = await context.new_page()
        page.on(
            "request",
            lambda request: request_log.append(
                {
                    "url": request.url,
                    "type": request.resource_type,
                    "method": request.method,
                    "post_data": request.post_data or "",
                }
            ),
        )

        def require_tool_csp(response, route_name: str) -> None:
            if response is None:
                raise AssertionError(f"No HTTP response for {route_name}")
            csp = response.headers.get("content-security-policy", "")
            if "connect-src 'self'" not in csp:
                raise AssertionError(
                    f"Missing connect-src 'self' on {route_name}: status={response.status}, "
                    f"url={response.url}, content_type={response.headers.get('content-type')!r}, csp={csp!r}"
                )
            if "worker-src 'self'" not in csp:
                raise AssertionError(f"Missing worker-src 'self' on {route_name}: {csp!r}")
            if "form-action 'self'" not in csp:
                raise AssertionError(f"Missing form-action 'self' on {route_name}: {csp!r}")

        async def require_no_connection_api_calls(label: str) -> None:
            attempts = await page.evaluate(
                "() => window.__toolNetworkAttempts || []"
            )
            if attempts:
                raise AssertionError(f"{label} attempted a connection API: {attempts}")
            api_requests = [
                item for item in request_log
                if item["type"] in API_RESOURCE_TYPES
            ]
            if api_requests:
                raise AssertionError(
                    f"{label} made connection requests: {request_summary(api_requests)}"
                )

        tool_count = 0
        try:
            response = await page.goto(base_url + "/tools", wait_until="domcontentloaded")
            require_tool_csp(response, "/tools")
            await page.locator("[data-tool-card]").first.wait_for()
            await page.wait_for_timeout(150)
            await require_no_connection_api_calls("/tools page load")

            tool_links = await page.locator("[data-tool-card]").evaluate_all(
                "cards => cards.map(card => ({href: card.href, slug: card.href.split('/').pop(), category: card.dataset.category}))"
            )
            if not tool_links:
                raise AssertionError("No tool cards were rendered for the browser QA")

            # A distinctive query must filter locally, never become a URL or request.
            requests_before_filters = len(request_log)
            original_url = page.url
            await page.locator("#tool-search").fill("sha-256")
            visible = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if visible != ["hash"]:
                raise AssertionError(f"Local keyword search returned {visible}, expected ['hash']")
            await page.locator("#tool-search").fill("hash")
            await page.locator("#tool-search-clear").click()
            await page.locator('[data-tool-category="security"]').click()
            await page.locator("#tool-search").fill("passphrase")
            security_cards = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => ({slug: card.href.split('/').pop(), category: card.dataset.category}))"
            )
            if security_cards != [{"slug": "password", "category": "security"}]:
                raise AssertionError(f"Combined search/category filter returned {security_cards}")
            await page.locator('[data-tool-category="developer"]').click()
            if await page.locator("[data-tool-card]:not([hidden])").count() != 0:
                raise AssertionError("Expected an empty state for an unmatched search/category combination")
            if "hidden" in (await page.locator("#tool-empty").get_attribute("class") or "").split():
                raise AssertionError("The no-results empty state was not shown")
            await page.locator("#tool-empty-clear").click()
            visible_after_reset = await page.locator("[data-tool-card]:not([hidden])").count()
            if visible_after_reset != len(tool_links):
                raise AssertionError(f"Clear filters showed {visible_after_reset} tools, expected {len(tool_links)}")
            await page.locator('[data-tool-category="all"]').click()
            await page.locator("#tool-search").fill("privacy")
            privacy_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if privacy_results != ["sensitive-info-scanner"]:
                raise AssertionError(f"Privacy search did not find the Sensitive Info Scanner: {privacy_results}")
            await page.locator("#tool-search").fill("deadline")
            deadline_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if deadline_results != ["deadline-time-zone"]:
                raise AssertionError(f"Deadline search did not find the converter: {deadline_results}")
            await page.locator("#tool-search").fill("offer")
            offer_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if offer_results != ["message-offer-analyzer"]:
                raise AssertionError(f"Offer search did not find the message analyzer: {offer_results}")
            await page.locator("#tool-search").fill("screenshot")
            screenshot_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if screenshot_results != ["screenshot-redactor"]:
                raise AssertionError(f"Screenshot search did not find the redactor: {screenshot_results}")
            await page.locator("#tool-search").fill("earnings")
            earnings_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if earnings_results != ["earnings-net-return-calculator"]:
                raise AssertionError(f"Earnings search did not find the net return calculator: {earnings_results}")
            await page.locator("#tool-search").fill("naira")
            naira_results = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if naira_results != ["naira-reward-converter"]:
                raise AssertionError(f"Naira search did not find the reward converter: {naira_results}")
            await page.locator("#tool-search-clear").click()
            await page.locator('[data-tool-category="opportunity_research"]').click()
            opportunity_tools = await page.locator("[data-tool-card]:not([hidden])").evaluate_all(
                "cards => cards.map(card => card.href.split('/').pop())"
            )
            if opportunity_tools != ["earnings-net-return-calculator", "naira-reward-converter"]:
                raise AssertionError(f"Opportunity Research category returned {opportunity_tools}")
            await page.locator('[data-tool-category="all"]').click()
            if page.url != original_url:
                raise AssertionError(f"Search/filter changed the page URL: {page.url}")
            await page.wait_for_timeout(150)
            if len(request_log) != requests_before_filters:
                new_requests = request_log[requests_before_filters:]
                raise AssertionError(
                    "Search/category interactions made a network request: "
                    + repr(request_summary(new_requests))
                )
            await require_no_connection_api_calls("search/category interactions")

            # Emulate a common narrow phone width: the category picker stays on
            # one horizontally scrollable row without widening the whole page.
            await page.set_viewport_size({"width": 390, "height": 844})
            response = await page.goto(base_url + "/tools", wait_until="domcontentloaded")
            require_tool_csp(response, "/tools at mobile width")
            await page.locator("[data-tool-card]").first.wait_for()
            await page.wait_for_timeout(100)
            mobile_layout = await page.evaluate("""() => {
                const filter = document.querySelector('[aria-label="Filter tools by category"]');
                const buttons = Array.from(filter.querySelectorAll('button'));
                return {
                    tops: buttons.map(button => Math.round(button.getBoundingClientRect().top)),
                    heights: buttons.map(button => Math.round(button.getBoundingClientRect().height)),
                    filterWidth: filter.clientWidth,
                    filterScrollWidth: filter.scrollWidth,
                    viewportWidth: window.innerWidth,
                    pageWidth: document.documentElement.scrollWidth,
                };
            }""")
            if len(set(mobile_layout["tops"])) > 1:
                raise AssertionError(f"Mobile category chips wrapped onto multiple rows: {mobile_layout}")
            if any(height < 44 for height in mobile_layout["heights"]):
                raise AssertionError(f"Mobile category tap targets are under 44px: {mobile_layout}")
            if mobile_layout["pageWidth"] > mobile_layout["viewportWidth"]:
                raise AssertionError(f"Toolbox causes page-level horizontal overflow: {mobile_layout}")
            await require_no_connection_api_calls("mobile /tools page")

            for item in tool_links:
                slug = item["slug"]
                response = await page.goto(item["href"], wait_until="domcontentloaded")
                require_tool_csp(response, f"/tools/{slug}")
                await page.locator("#tool-root").wait_for()
                await page.wait_for_timeout(100)
                await require_no_connection_api_calls(f"/tools/{slug} page load")

                sentinel = f"RADAR_LOCAL_INPUT_SENTINEL_{slug.upper()}"
                before_action = len(request_log)
                controls = page.locator(
                    "#tool-root input:not([type='checkbox']):not([type='radio']):not([type='range']):not([readonly]), "
                    "#tool-root textarea:not([readonly])"
                )
                control_count = await controls.count()
                for index in range(control_count):
                    control = controls.nth(index)
                    input_type = (await control.get_attribute("type") or "text").lower()
                    if input_type == "file":
                        continue
                    elif input_type == "number":
                        await control.fill("2")
                    elif input_type == "date":
                        await control.fill("2026-10-27")
                    elif input_type == "datetime-local":
                        await control.fill("2026-10-27T12:00")
                    elif input_type in {"time", "month", "week"}:
                        continue
                    else:
                        if slug == "link-inspector" and index == 0:
                            await control.fill(
                                f"https://bit.ly/claim?utm_source={sentinel}&gclid=qa"
                            )
                        else:
                            await control.fill(sentinel)

                buttons = page.locator("#tool-root button")
                action_buttons = page.locator("#tool-root button:visible:not([disabled])")
                if await action_buttons.count():
                    await action_buttons.first.click()
                await page.wait_for_timeout(300)

                if slug == "password":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Password checker overflows at phone width: {page_width}")
                    check_input = page.locator("#pw-check-input")
                    await check_input.fill("Passphrase2024!")
                    await page.locator("#pw-check-go").click()
                    check_result = page.locator("#pw-check-result")
                    if not await check_result.is_visible():
                        raise AssertionError("Password strength check did not render local indicators")
                    details = await check_result.inner_text()
                    for expected in (
                        "Length: 15 characters",
                        "Character groups present: 4 of 4",
                        "No checked keyboard or numeric/alphabetic sequence was found.",
                    ):
                        if expected not in details:
                            raise AssertionError(f"Password check missed {expected!r}: {details}")
                    if "Passphrase2024!" in details:
                        raise AssertionError("Password check echoed the password in its findings")

                    await check_input.fill("qwerty123")
                    await page.locator("#pw-check-go").click()
                    weak_details = await check_result.inner_text()
                    for indicator in ("Below 12 characters", "A simple keyboard", "Matched a pattern"):
                        if indicator not in weak_details:
                            raise AssertionError(f"Password check missed weak-pattern indicator {indicator!r}: {weak_details}")
                    if "qwerty123" in weak_details:
                        raise AssertionError("Password check echoed the entered password")
                    await page.locator("#pw-check-clear").click()
                    if await check_input.input_value() or await check_result.is_visible():
                        raise AssertionError("Password check Clear did not reset the sensitive input and findings")
                    await page.locator("#pw-check-go").click()
                    if not await page.locator("#pw-check-error").is_visible():
                        raise AssertionError("Password check should request input when submitted empty")

                elif slug == "link-inspector":
                    result = page.locator("#link-inspector-result")
                    if not await result.is_visible():
                        raise AssertionError("Link Inspector did not render a valid-link result")
                    details = await result.inner_text()
                    if (
                        "bit.ly" not in details
                        or "Shortened link" not in details
                        or "Possible tracking tags" not in details
                        or "utm_source" not in details
                        or "gclid" not in details
                    ):
                        raise AssertionError(f"Link Inspector missed expected local indicators: {details}")
                    if sentinel in details:
                        raise AssertionError("Link Inspector exposed a query-parameter value in its results")

                    await controls.nth(0).fill("example.com:8080/path")
                    await buttons.first.click()
                    if await page.locator("#link-inspector-host").inner_text() != "example.com":
                        raise AssertionError("Link Inspector did not accept a domain with an explicit port")
                    if "Non-default port number" not in await result.inner_text():
                        raise AssertionError("Link Inspector did not flag the explicit port")

                    await controls.nth(0).fill("https://user@ex\u0430mple.com")
                    await buttons.first.click()
                    idn_details = await result.inner_text()
                    for indicator in (
                        "Extra text before the domain",
                        "Unusual or encoded characters in the domain",
                        "Possible lookalike spelling",
                    ):
                        if indicator not in idn_details:
                            raise AssertionError(f"Link Inspector missed {indicator!r}: {idn_details}")

                    await controls.nth(0).fill("http://example.com")
                    await buttons.first.click()
                    if "HTTP link" not in await result.inner_text():
                        raise AssertionError("Link Inspector did not flag an unencrypted HTTP link")

                    # This resembles a hostname plus port but is an unsupported URI scheme.
                    await controls.nth(0).fill("javascript:123")
                    await buttons.first.click()
                    if not await page.locator("#link-inspector-error").is_visible():
                        raise AssertionError("Link Inspector should reject non-web schemes")
                    if await result.is_visible():
                        raise AssertionError("Link Inspector left a stale result after invalid input")
                    await buttons.nth(1).click()
                    cleared_value = await controls.nth(0).input_value()
                    error_visible = await page.locator("#link-inspector-error").is_visible()
                    if cleared_value or error_visible:
                        raise AssertionError("Link Inspector Clear did not reset the input and messages")

                elif slug == "sensitive-info-scanner":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Sensitive Info Scanner overflows at phone width: {page_width}")
                    sample = "\n".join([
                        "Email: qa.person@example.test",
                        "Phone: +234 803 123 4567",
                        "Card: 4111 1111 1111 1111",
                        "password=FakeSecretValue987",
                        "DB_PASSWORD=FakeDatabaseSecret456",
                        "AWS access key: AKIA1234567890ABCDEF",
                        "BVN: 12345678901",
                        "IP: 192.168.1.25",
                        "-----BEGIN RSA PRIVATE KEY-----",
                        "FAKE_TEST_MATERIAL_NOT_A_REAL_KEY",
                        "-----END RSA PRIVATE KEY-----",
                    ])
                    await controls.nth(0).fill(sample)
                    await buttons.first.click()
                    result = page.locator("#sensitive-info-result")
                    if not await result.is_visible():
                        raise AssertionError("Sensitive Info Scanner did not render results")
                    details = await result.inner_text()
                    expected_categories = (
                        "Email address",
                        "Phone-like number",
                        "Payment card number",
                        "Password or secret in a labeled field",
                        "Recognized service key or access token",
                        "Private-key block",
                        "ID number after a label",
                        "IPv4 address",
                    )
                    for category in expected_categories:
                        if category not in details:
                            raise AssertionError(f"Sensitive Info Scanner missed {category!r}: {details}")
                    if "Line 1" not in details or "Matched text is hidden" not in details:
                        raise AssertionError("Sensitive Info Scanner omitted safe result metadata")
                    if "Password or secret in a labeled field — 2 possible matches" not in details:
                        raise AssertionError("Sensitive Info Scanner missed an environment-style secret label")
                    for secret in (
                        "qa.person@example.test",
                        "+234 803 123 4567",
                        "4111 1111 1111 1111",
                        "FakeSecretValue987",
                        "FakeDatabaseSecret456",
                        "AKIA1234567890ABCDEF",
                        "12345678901",
                        "192.168.1.25",
                        "FAKE_TEST_MATERIAL_NOT_A_REAL_KEY",
                    ):
                        if secret in details:
                            raise AssertionError("Sensitive Info Scanner exposed a matched value")

                    await controls.nth(0).fill("A regular note with no contact details.")
                    await buttons.first.click()
                    if "No matches found" not in await result.inner_text():
                        raise AssertionError("Sensitive Info Scanner did not replace stale findings")
                    await buttons.nth(1).click()
                    cleared_value = await controls.nth(0).input_value()
                    if cleared_value or await result.is_visible():
                        raise AssertionError("Sensitive Info Scanner Clear did not reset its input and results")

                elif slug == "message-offer-analyzer":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Message analyzer overflows at phone width: {page_width}")

                    sample = "\n".join([
                        "Act now: limited time, the offer expires today.",
                        "Pay a registration fee before we release your reward.",
                        "Guaranteed daily returns are waiting for you.",
                        "Send your OTP to our agent.",
                        "Buy gift cards to unlock your earnings.",
                        "Move the conversation to Telegram.",
                        "Remember, never share your password or recovery phrase.",
                    ])
                    await controls.nth(0).fill(sample)
                    await buttons.first.click()
                    result = page.locator("#message-offer-result")
                    if not await result.is_visible():
                        raise AssertionError("Message analyzer did not render its local results")
                    details = await result.inner_text()
                    expected_indicators = (
                        "Uses pressure or urgency",
                        "Asks for a fee or payment before a job, reward, or withdrawal",
                        "Promises guaranteed returns or fast earnings",
                        "Requests passwords, one-time codes, or wallet secrets",
                        "Suggests gift cards, crypto, or another hard-to-reverse payment",
                        "Pushes the conversation to private messaging",
                    )
                    for indicator in expected_indicators:
                        if indicator not in details:
                            raise AssertionError(f"Message analyzer missed {indicator!r}: {details}")
                    if "This is not a scam verdict" not in details:
                        raise AssertionError("Message analyzer should explicitly avoid a scam verdict")
                    secret_category = page.locator("#message-offer-findings > div").filter(
                        has_text="Requests passwords, one-time codes, or wallet secrets"
                    )
                    secret_details = await secret_category.inner_text()
                    if "Line 4" not in secret_details or "Line 7" in secret_details:
                        raise AssertionError(
                            "The analyzer should flag a direct OTP request but ignore protective advice: "
                            f"{secret_details}"
                        )
                    for phrase in (
                        "Act now: limited time",
                        "Pay a registration fee before we release",
                        "Guaranteed daily returns are waiting",
                        "Send your OTP to our agent",
                        "Remember, never share your password",
                        "Move the conversation to Telegram",
                    ):
                        if phrase in details:
                            raise AssertionError("Message analyzer echoed pasted message text in its results")

                    await controls.nth(0).fill(
                        "We offer a 10% discount this month. Please read the terms and contact our office."
                    )
                    await buttons.first.click()
                    if "No listed warning signs found" not in await result.inner_text():
                        raise AssertionError("Message analyzer did not show a neutral no-pattern result")
                    await buttons.nth(1).click()
                    if await controls.nth(0).input_value() or await result.is_visible():
                        raise AssertionError("Message analyzer Clear did not reset its input and results")
                    await buttons.first.click()
                    if not await page.locator("#message-offer-error").is_visible():
                        raise AssertionError("Message analyzer should ask for input when submitted empty")

                elif slug == "screenshot-redactor":
                    source_png = make_test_png()
                    if PNG_METADATA_MARKER not in source_png:
                        raise AssertionError("Screenshot test fixture is missing its metadata marker")
                    await controls.nth(0).set_input_files({
                        "name": "qa-screenshot.png",
                        "mimeType": "image/png",
                        "buffer": source_png,
                    })
                    canvas = page.locator("#screenshot-redactor-canvas")
                    await canvas.wait_for(state="visible")
                    dimensions = await canvas.evaluate(
                        "canvas => ({width: canvas.width, height: canvas.height})"
                    )
                    if dimensions != {"width": 240, "height": 120}:
                        raise AssertionError(f"Screenshot redactor changed image dimensions: {dimensions}")
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Screenshot redactor overflows at phone width: {page_width}")

                    undo = page.locator("#screenshot-redactor-undo")
                    clear_masks = page.locator("#screenshot-redactor-clear-masks")
                    download_button = page.locator("#screenshot-redactor-download")
                    if not await undo.is_disabled() or not await download_button.is_disabled():
                        raise AssertionError("Screenshot redactor should start with no masks or export enabled")

                    async def drag_test_mask():
                        box = await canvas.bounding_box()
                        if not box:
                            raise AssertionError("Screenshot canvas has no visible bounds")
                        x1 = box["x"] + box["width"] * 0.20
                        y1 = box["y"] + box["height"] * 0.25
                        x2 = box["x"] + box["width"] * 0.55
                        y2 = box["y"] + box["height"] * 0.62
                        await page.mouse.move(x1, y1)
                        await page.mouse.down()
                        await page.mouse.move(x2, y2, steps=4)
                        await page.mouse.up()

                    async def canvas_pixel(x: int, y: int):
                        return await canvas.evaluate(
                            "(canvas, point) => Array.from(canvas.getContext('2d').getImageData(point.x, point.y, 1, 1).data)",
                            {"x": x, "y": y},
                        )

                    await drag_test_mask()
                    if await canvas_pixel(60, 50) != [0, 0, 0, 255]:
                        raise AssertionError("Screenshot redaction did not apply an opaque black mask")
                    if await canvas_pixel(20, 20) != [245, 245, 245, 255]:
                        raise AssertionError("Screenshot redaction changed pixels outside the selected area")
                    if await undo.is_disabled() or await download_button.is_disabled():
                        raise AssertionError("Adding a redaction should enable Undo and PNG export")

                    await undo.click()
                    if await canvas_pixel(60, 50) != [245, 245, 245, 255]:
                        raise AssertionError("Undo did not restore the original working image")
                    await drag_test_mask()
                    await clear_masks.click()
                    if await canvas_pixel(60, 50) != [245, 245, 245, 255]:
                        raise AssertionError("Clear redactions did not restore the original working image")
                    await drag_test_mask()

                    async with page.expect_download() as download_info:
                        await download_button.click()
                    download = await download_info.value
                    if download.suggested_filename != "redacted-screenshot.png":
                        raise AssertionError(f"Screenshot redactor used an unexpected filename: {download.suggested_filename}")
                    download_path = await download.path()
                    if not download_path:
                        raise AssertionError("Screenshot redactor did not create a downloadable PNG")
                    exported_png = Path(download_path).read_bytes()
                    if not exported_png.startswith(PNG_SIGNATURE):
                        raise AssertionError("Screenshot redactor export is not a PNG")
                    if PNG_METADATA_MARKER in exported_png:
                        raise AssertionError("Screenshot redactor copied source-image metadata into the export")
                    chunks = png_chunk_types(exported_png)
                    if chunks.intersection({b"tEXt", b"zTXt", b"iTXt", b"eXIf"}):
                        raise AssertionError(f"Screenshot redactor export retained metadata chunks: {chunks}")
                    exported_pixels = await page.evaluate("""async (encoded) => {
                        const image = new Image();
                        image.src = "data:image/png;base64," + encoded;
                        await image.decode();
                        const output = document.createElement("canvas");
                        output.width = image.naturalWidth;
                        output.height = image.naturalHeight;
                        const context = output.getContext("2d");
                        context.drawImage(image, 0, 0);
                        return {
                            width: output.width,
                            height: output.height,
                            masked: Array.from(context.getImageData(60, 50, 1, 1).data),
                            untouched: Array.from(context.getImageData(20, 20, 1, 1).data),
                        };
                    }""", base64.b64encode(exported_png).decode("ascii"))
                    if (
                        exported_pixels["width"] != 240
                        or exported_pixels["height"] != 120
                        or exported_pixels["masked"] != [0, 0, 0, 255]
                        or exported_pixels["untouched"] != [245, 245, 245, 255]
                    ):
                        raise AssertionError(f"Exported PNG did not preserve the redaction correctly: {exported_pixels}")
                    await page.locator("#screenshot-redactor-reset").click()
                    if await page.locator("#screenshot-redactor-editor").is_visible():
                        raise AssertionError("Choose another image did not clear the current preview")

                elif slug == "earnings-net-return-calculator":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Earnings calculator overflows at phone width: {page_width}")

                    await page.locator("#earnings-gross").fill("50000")
                    await page.locator("#earnings-currency").fill("NGN")
                    await page.locator("#earnings-upfront").fill("5000")
                    await page.locator("#earnings-other-costs").fill("2000")
                    await page.locator("#earnings-hours").fill("12")
                    await page.locator("#earnings-minutes").fill("30")
                    await page.locator("#earnings-target-rate").fill("4000")
                    await page.locator("#earnings-calculate").click()
                    result = page.locator("#earnings-result")
                    if not await result.is_visible():
                        raise AssertionError("Earnings calculator did not render its estimate")
                    details = await result.inner_text()
                    for expected in (
                        "NGN 50,000.00",
                        "NGN 7,000.00",
                        "NGN 43,000.00",
                        "NGN 3,440.00 per hour",
                        "NGN 57,000.00",
                        "zero-net break-even = total costs",
                    ):
                        if expected.lower() not in details.lower():
                            raise AssertionError(f"Earnings calculator missed {expected!r}: {details}")
                    if not await page.locator("#earnings-target-card").is_visible():
                        raise AssertionError("Entering a target hourly rate did not show the target payout")

                    await page.locator("#earnings-gross").fill("5000")
                    await page.locator("#earnings-upfront").fill("6000")
                    await page.locator("#earnings-other-costs").fill("0")
                    await page.locator("#earnings-hours").fill("2")
                    await page.locator("#earnings-minutes").fill("0")
                    await page.locator("#earnings-target-rate").fill("")
                    await page.locator("#earnings-calculate").click()
                    negative_details = await result.inner_text()
                    if "NGN -1,000.00" not in negative_details or "NGN -500.00 per hour" not in negative_details:
                        raise AssertionError(f"Earnings calculator did not represent a negative net result: {negative_details}")
                    if await page.locator("#earnings-target-card").is_visible():
                        raise AssertionError("Target payout should be hidden when no target hourly rate is supplied")

                    await page.locator("#earnings-hours").fill("1.5")
                    await page.locator("#earnings-minutes").fill("0")
                    await page.locator("#earnings-calculate").click()
                    if "whole number" not in await page.locator("#earnings-error").inner_text():
                        raise AssertionError("Earnings calculator should direct partial hours to the minutes field")
                    await page.locator("#earnings-hours").fill("0")
                    await page.locator("#earnings-calculate").click()
                    if not await page.locator("#earnings-error").is_visible() or await result.is_visible():
                        raise AssertionError("Earnings calculator should require time greater than zero")
                    await page.locator("#earnings-clear").click()
                    if await page.locator("#earnings-gross").input_value() or await result.is_visible():
                        raise AssertionError("Earnings calculator Clear did not reset inputs and results")
                    await page.locator("#earnings-calculate").click()
                    if not await page.locator("#earnings-error").is_visible():
                        raise AssertionError("Earnings calculator should require a gross payout")

                elif slug == "naira-reward-converter":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Naira converter overflows at phone width: {page_width}")

                    await page.locator("#naira-reward-amount").fill("100")
                    await page.locator("#naira-reward-unit").fill("USD")
                    await page.locator("#naira-reward-rate").fill("1500")
                    await page.locator("#naira-reward-fees").fill("2500")
                    await page.locator("#naira-reward-calculate").click()
                    result = page.locator("#naira-reward-result")
                    if not await result.is_visible():
                        raise AssertionError("Naira converter did not render an estimate")
                    details = await result.inner_text()
                    for expected in (
                        "100 USD",
                        "NGN 1,500 per USD",
                        "NGN 150,000.00",
                        "NGN 147,500.00",
                        "before fees = reward amount × your NGN-per-unit rate",
                    ):
                        if expected.lower() not in details.lower():
                            raise AssertionError(f"Naira converter missed {expected!r}: {details}")
                    page_copy = await page.locator("#tool-root").inner_text()
                    if "No exchange-rate service is contacted" not in page_copy:
                        raise AssertionError("Naira converter did not disclose its manual-rate privacy model")

                    await page.locator("#naira-reward-amount").fill("1")
                    await page.locator("#naira-reward-rate").fill("1500")
                    await page.locator("#naira-reward-fees").fill("2000")
                    await page.locator("#naira-reward-calculate").click()
                    if "NGN -500.00" not in await result.inner_text():
                        raise AssertionError("Naira converter did not report fees above the gross estimate")
                    await page.locator("#naira-reward-rate").fill("0")
                    await page.locator("#naira-reward-calculate").click()
                    if not await page.locator("#naira-reward-error").is_visible() or await result.is_visible():
                        raise AssertionError("Naira converter should reject a zero conversion rate")
                    await page.locator("#naira-reward-clear").click()
                    if await page.locator("#naira-reward-amount").input_value() or await result.is_visible():
                        raise AssertionError("Naira converter Clear did not reset inputs and results")
                    await page.locator("#naira-reward-calculate").click()
                    if not await page.locator("#naira-reward-error").is_visible():
                        raise AssertionError("Naira converter should require a reward amount")

                elif slug == "deadline-time-zone":
                    page_width = await page.evaluate(
                        "() => ({page: document.documentElement.scrollWidth, viewport: window.innerWidth})"
                    )
                    if page_width["page"] > page_width["viewport"]:
                        raise AssertionError(f"Deadline converter overflows at phone width: {page_width}")

                    await controls.nth(0).fill("2027-02-01T12:00")
                    await controls.nth(1).fill("Lagos")
                    await controls.nth(2).fill("UTC")
                    await controls.nth(3).fill("QA, deadline; review")
                    await buttons.first.click()
                    result = page.locator("#deadline-result")
                    if not await result.is_visible():
                        raise AssertionError("Deadline converter did not render a valid conversion")
                    source_text = await page.locator("#deadline-source-value").inner_text()
                    target_text = await page.locator("#deadline-target-value").inner_text()
                    if "12:00" not in source_text or "11:00" not in target_text or "UTC" not in target_text:
                        raise AssertionError(f"Deadline conversion returned unexpected times: {source_text!r}, {target_text!r}")

                    async with page.expect_download() as download_info:
                        await page.locator("#deadline-download").click()
                    download = await download_info.value
                    download_path = await download.path()
                    if not download_path:
                        raise AssertionError("Calendar export did not produce a downloadable file")
                    calendar_text = Path(download_path).read_text(encoding="utf-8")
                    if (
                        "DTSTART:20270201T110000Z" not in calendar_text
                        or r"SUMMARY:QA\, deadline\; review" not in calendar_text
                        or "BEGIN:VCALENDAR" not in calendar_text
                    ):
                        raise AssertionError(f"Calendar export has unexpected contents: {calendar_text!r}")

                    await controls.nth(0).fill("2026-11-01T01:30")
                    await controls.nth(1).fill("America/New_York")
                    await controls.nth(2).fill("UTC")
                    await buttons.first.click()
                    ambiguous_choice = page.locator("#deadline-ambiguity-choice")
                    if not await page.locator("#deadline-ambiguity").is_visible():
                        raise AssertionError("Deadline converter did not identify an ambiguous clock-change time")
                    earlier_time = await page.locator("#deadline-target-value").inner_text()
                    await ambiguous_choice.select_option("1")
                    later_time = await page.locator("#deadline-target-value").inner_text()
                    if "5:30" not in earlier_time or "6:30" not in later_time:
                        raise AssertionError(f"DST occurrence choices were not converted distinctly: {earlier_time!r}, {later_time!r}")

                    await controls.nth(0).fill("2027-03-14T02:30")
                    await buttons.first.click()
                    if await page.locator("#deadline-error").is_hidden() or await result.is_visible():
                        raise AssertionError("Deadline converter should reject a nonexistent daylight-saving time")
                    if "does not exist" not in await page.locator("#deadline-error").inner_text():
                        raise AssertionError("Deadline converter did not explain the daylight-saving gap")
                    await buttons.nth(2).click()
                    if await controls.nth(0).input_value() or await result.is_visible():
                        raise AssertionError("Deadline converter Clear did not reset its date and results")

                attempts = await page.evaluate(
                    "() => window.__toolNetworkAttempts || []"
                )
                if attempts:
                    raise AssertionError(
                        f"/tools/{slug} attempted a connection API after input: {attempts}"
                    )

                action_requests = request_log[before_action:]
                api_requests = [
                    request for request in action_requests
                    if request["type"] in API_RESOURCE_TYPES
                ]
                if api_requests:
                    raise AssertionError(
                        f"/tools/{slug} made connection requests after input: "
                        f"{request_summary(api_requests)}"
                    )

                encoded_sentinel = quote(sentinel, safe="")
                leaked_requests = [
                    request for request in action_requests
                    if sentinel in request["url"]
                    or encoded_sentinel in request["url"]
                    or sentinel in request["post_data"]
                    or encoded_sentinel in request["post_data"]
                ]
                if leaked_requests:
                    raise AssertionError(
                        f"/tools/{slug} sent the test input in a request: "
                        f"{request_summary(leaked_requests)}"
                    )

                # The regex tool lazily loads its same-origin worker on first use.
                # It contains code only; the input is passed to it in browser memory.
                unexpected = [
                    request for request in action_requests
                    if not (
                        request["method"] == "GET"
                        and request["url"].split("?", 1)[0]
                        == base_url + "/static/js/regex-worker.js"
                    )
                ]
                if unexpected:
                    raise AssertionError(
                        f"/tools/{slug} made an unexpected request after input: "
                        f"{request_summary(unexpected)}"
                    )

                tool_count += 1
                print(f"PASS — /tools/{slug}: tool interactions stayed local")

        finally:
            await context.close()
            await browser.close()

        print(f"PASS — local search/category filters made no requests; checked {tool_count} tools")
        return tool_count


def main() -> None:
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryFile() as server_log:
        process = start_server(port, server_log)
        try:
            wait_for_server(process, base_url, server_log)
            checked = asyncio.run(run_browser_checks(base_url))
        except Exception:
            server_log.seek(0)
            output = server_log.read().decode("utf-8", errors="replace")
            if output.strip():
                print("QA server log:\n" + output, file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
        print(f"QA database retained at: {QA_DB}")
        print(f"PASS — browser privacy checks covered {checked} tool pages")


if __name__ == "__main__":
    main()
