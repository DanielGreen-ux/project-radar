(function () {
    const root = document.getElementById("tool-root");
    if (!root) return;

    const toolId = root.dataset.tool;
    if (!toolId) return;

    // ---------- Shared utilities ----------
    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    // Every tool used to leave the previous result on screen when the new
    // input failed, so the output no longer matched the box next to it.
    function resetOutput(el) {
        if (!el) return;
        if ("value" in el && el.tagName !== "DIV") el.value = "";
        else el.textContent = "";
    }

    function clearErr(el) {
        el.classList.add("hidden");
        el.textContent = "";
    }

    function showErr(errEl, outputEl, msg) {
        resetOutput(outputEl);
        errEl.textContent = msg;
        errEl.classList.remove("hidden");
    }

    // Success notes use the same slot as errors but different colour.
    function showNote(errEl, msg) {
        errEl.textContent = msg;
        errEl.classList.remove("hidden", "text-red-400");
        errEl.classList.add("text-radar-muted");
    }

    function hideNote(errEl) {
        errEl.classList.add("hidden");
        errEl.classList.remove("text-radar-muted");
        errEl.classList.add("text-red-400");
        errEl.textContent = "";
    }

    // Copy silently failed before: no feedback, and the clipboard API is
    // unavailable outside a secure context (plain http, some embedded webviews).
    async function copyFromButton(btn, text) {
        if (!text) return;
        if (!btn.dataset.label) btn.dataset.label = btn.textContent.trim();
        let ok = false;
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
                ok = true;
            } else {
                const ta = document.createElement("textarea");
                ta.value = text;
                ta.setAttribute("readonly", "");
                ta.style.position = "fixed";
                ta.style.top = "-1000px";
                document.body.appendChild(ta);
                ta.select();
                ok = document.execCommand("copy");
                document.body.removeChild(ta);
            }
        } catch (_) {
            ok = false;
        }
        btn.textContent = ok ? "Copied" : "Copy failed";
        clearTimeout(btn._resetTimer);
        btn._resetTimer = setTimeout(() => {
            btn.textContent = btn.dataset.label;
        }, 1400);
    }

    const BTN = "inline-flex items-center justify-center min-h-[44px] px-4 py-2 rounded-md text-sm";
    const BTN_PRIMARY = BTN + " bg-radar-accent text-black font-medium hover:bg-radar-accentSoft";
    const BTN_GHOST = BTN + " border border-radar-border hover:border-radar-accent";
    const BTN_TEXT = "inline-flex items-center justify-center min-h-[44px] px-3 py-2 text-radar-muted hover:text-radar-text text-sm";
    const FIELD = "w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none";
    const FIELD_MONO = FIELD + " font-mono";
    const TEXTAREA = FIELD + " font-mono resize-y";

    // ---------- Tool: Base64 ----------
    function renderBase64() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="b64-in" class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="b64-in" rows="5" class="${TEXTAREA}" placeholder="Type text or Base64..."></textarea>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="b64-encode" class="${BTN_PRIMARY}">Encode</button>
                    <button id="b64-decode" class="${BTN_GHOST}">Decode</button>
                    <button id="b64-copy" class="${BTN_TEXT} ml-auto">Copy output</button>
                </div>
                <div>
                    <label for="b64-out" class="block text-xs text-radar-muted mb-1">Output</label>
                    <textarea id="b64-out" rows="5" readonly class="${TEXTAREA}"></textarea>
                </div>
                <div id="b64-err" class="hidden text-xs text-red-400"></div>
                <p class="text-xs text-radar-muted">Decode accepts URL-safe (<code>-</code> <code>_</code>), unpadded and line-wrapped input.</p>
            </div>
        `;

        const input = document.getElementById("b64-in");
        const output = document.getElementById("b64-out");
        const err = document.getElementById("b64-err");

        // Normalise what people actually paste: JWTs (url-safe, unpadded),
        // wrapped certificate bodies, stray spaces.
        function normaliseBase64(raw) {
            const cleaned = String(raw)
                .replace(/\s+/g, "")
                .replace(/-/g, "+")
                .replace(/_/g, "/");
            const remainder = cleaned.length % 4;
            if (remainder === 1) {
                throw new Error("length");
            }
            return remainder === 0 ? cleaned : cleaned + "=".repeat(4 - remainder);
        }

        document.getElementById("b64-encode").addEventListener("click", () => {
            hideNote(err);
            try {
                const bytes = new TextEncoder().encode(input.value);
                // Chunked: one big string concat per byte is quadratic on large input.
                let binary = "";
                const chunk = 4096;
                for (let i = 0; i < bytes.length; i += chunk) {
                    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                }
                output.value = btoa(binary);
            } catch (e) {
                showErr(err, output, "Encode failed: " + e.message);
            }
        });

        document.getElementById("b64-decode").addEventListener("click", () => {
            hideNote(err);
            const raw = input.value.trim();
            if (!raw) return showErr(err, output, "Nothing to decode.");
            let bytes;
            try {
                const binary = atob(normaliseBase64(raw));
                bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
            } catch (e) {
                return showErr(err, output, "That is not valid Base64.");
            }

            try {
                output.value = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
            } catch (_) {
                // Binary payloads used to render as mojibake with no warning.
                const head = bytes.subarray(0, 256);
                const hex = Array.from(head).map((b) => b.toString(16).padStart(2, "0")).join(" ");
                output.value = hex;
                showNote(
                    err,
                    `Not valid UTF-8 text — showing ${bytes.length} byte${bytes.length === 1 ? "" : "s"}` +
                    (bytes.length > 256 ? " (first 256 as hex)" : " as hex") + "."
                );
            }
        });

        document.getElementById("b64-copy").addEventListener("click", (ev) => {
            copyFromButton(ev.currentTarget, output.value);
        });
    }

    // ---------- Tool: URL encoder/decoder ----------
    function renderUrl() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="url-in" class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="url-in" rows="5" class="${TEXTAREA}" placeholder="https://example.com/?q=hello world"></textarea>
                </div>
                <div class="flex flex-wrap gap-2 items-center">
                    <button id="url-encode" class="${BTN_PRIMARY}">Encode</button>
                    <button id="url-decode" class="${BTN_GHOST}">Decode</button>
                    <button id="url-copy" class="${BTN_TEXT} ml-auto">Copy output</button>
                </div>
                <label class="inline-flex items-center gap-2 min-h-[44px] text-sm text-radar-muted">
                    <input id="url-plus" type="checkbox" class="accent-radar-accent" /> Treat <code>+</code> as a space when decoding
                </label>
                <div>
                    <label for="url-out" class="block text-xs text-radar-muted mb-1">Output</label>
                    <textarea id="url-out" rows="5" readonly class="${TEXTAREA}"></textarea>
                </div>
                <div id="url-err" class="hidden text-xs text-red-400"></div>
                <p class="text-xs text-radar-muted">A full URL keeps its <code>://</code>, <code>/</code>, <code>?</code> and <code>&amp;</code>; anything else is encoded as a single value.</p>
            </div>
        `;

        const input = document.getElementById("url-in");
        const output = document.getElementById("url-out");
        const err = document.getElementById("url-err");
        const plusAsSpace = document.getElementById("url-plus");

        document.getElementById("url-encode").addEventListener("click", () => {
            hideNote(err);
            const raw = input.value;
            if (!raw) return showErr(err, output, "Nothing to encode.");
            // encodeURIComponent() used to turn "https://x.com/?q=a b" into
            // "https%3A%2F%2F..." which is never what the user wanted.
            const looksLikeUrl = /^[a-z][a-z0-9+.-]*:\/\//i.test(raw.trim());
            output.value = looksLikeUrl ? encodeURI(raw) : encodeURIComponent(raw);
            if (looksLikeUrl) {
                showNote(err, "Encoded as a full URL — the scheme and separators were left alone.");
            }
        });

        // Decode what can be decoded instead of refusing the whole string
        // because one sequence is broken.
        function decodeLoose(text) {
            let source = text;
            if (plusAsSpace.checked) source = source.replace(/\+/g, "%20");
            let out = "";
            let bad = 0;
            let i = 0;
            while (i < source.length) {
                if (source[i] !== "%") {
                    out += source[i];
                    i++;
                    continue;
                }
                let j = i;
                while (j + 2 < source.length && source[j] === "%" && /^[0-9A-Fa-f]{2}$/.test(source.slice(j + 1, j + 3))) {
                    j += 3;
                }
                if (j === i) {
                    out += "%";
                    bad++;
                    i++;
                    continue;
                }
                const run = source.slice(i, j);
                try {
                    out += decodeURIComponent(run);
                } catch (_) {
                    out += run;
                    bad++;
                }
                i = j;
            }
            return { text: out, bad: bad };
        }

        document.getElementById("url-decode").addEventListener("click", () => {
            hideNote(err);
            const raw = input.value;
            if (!raw) return showErr(err, output, "Nothing to decode.");
            const result = decodeLoose(raw);
            output.value = result.text;
            if (result.bad > 0) {
                showNote(
                    err,
                    result.bad + " sequence" + (result.bad === 1 ? "" : "s") +
                    " could not be decoded and " + (result.bad === 1 ? "was" : "were") + " left as typed."
                );
            }
        });

        document.getElementById("url-copy").addEventListener("click", (ev) => {
            copyFromButton(ev.currentTarget, output.value);
        });
    }

    // ---------- Tool: Hash generator ----------
    function renderHash() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="hash-in" class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="hash-in" rows="4" class="${TEXTAREA}" placeholder="Type or paste text..."></textarea>
                </div>
                <div>
                    <label for="hash-algo" class="block text-xs text-radar-muted mb-1">Algorithm</label>
                    <select id="hash-algo" class="${FIELD} min-h-[44px]">
                        <option value="SHA-1">SHA-1</option>
                        <option value="SHA-256" selected>SHA-256</option>
                        <option value="SHA-512">SHA-512</option>
                    </select>
                </div>
                <button id="hash-go" class="${BTN_PRIMARY}">Generate hash</button>
                <div>
                    <label for="hash-out" class="block text-xs text-radar-muted mb-1">Hash</label>
                    <textarea id="hash-out" rows="3" readonly class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-xs font-mono resize-y break-all"></textarea>
                </div>
                <div id="hash-err" class="hidden text-xs text-red-400"></div>
                <p class="text-xs text-radar-muted">Note: MD5 is not available in the browser. Use SHA-1, SHA-256, or SHA-512.</p>
            </div>
        `;

        const input = document.getElementById("hash-in");
        const algo = document.getElementById("hash-algo");
        const output = document.getElementById("hash-out");
        const err = document.getElementById("hash-err");

        document.getElementById("hash-go").addEventListener("click", async () => {
            hideNote(err);
            if (!window.crypto || !window.crypto.subtle) {
                return showErr(err, output, "Hashing needs a secure (https) page. Open Radar over https and try again.");
            }
            try {
                const data = new TextEncoder().encode(input.value);
                const buf = await crypto.subtle.digest(algo.value, data);
                const hex = Array.from(new Uint8Array(buf))
                    .map((b) => b.toString(16).padStart(2, "0"))
                    .join("");
                output.value = hex;
            } catch (e) {
                showErr(err, output, "Hashing failed: " + e.message);
            }
        });
    }

    // ---------- Tool: UUID ----------
    function renderUuid() {
        root.innerHTML = `
            <div class="space-y-4">
                <div class="flex flex-wrap gap-3 items-end">
                    <div>
                        <label for="uuid-count" class="block text-xs text-radar-muted mb-1">How many?</label>
                        <input id="uuid-count" type="number" min="1" max="100" value="1" class="${FIELD} w-24 min-h-[44px]" />
                    </div>
                    <button id="uuid-go" class="${BTN_PRIMARY}">Generate</button>
                    <button id="uuid-copy" class="${BTN_TEXT} ml-auto">Copy all</button>
                </div>
                <div>
                    <label for="uuid-out" class="block text-xs text-radar-muted mb-1">UUIDs (v4)</label>
                    <textarea id="uuid-out" rows="8" readonly class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-xs font-mono resize-y"></textarea>
                </div>
            </div>
        `;

        const countEl = document.getElementById("uuid-count");
        const output = document.getElementById("uuid-out");

        function uuidv4() {
            if (crypto.randomUUID) return crypto.randomUUID();
            return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
                const r = (crypto.getRandomValues(new Uint8Array(1))[0] % 16);
                const v = c === "x" ? r : (r & 0x3) | 0x8;
                return v.toString(16);
            });
        }

        function generate() {
            const n = Math.max(1, Math.min(100, parseInt(countEl.value, 10) || 1));
            const lines = [];
            for (let i = 0; i < n; i++) lines.push(uuidv4());
            output.value = lines.join("\n");
        }

        document.getElementById("uuid-go").addEventListener("click", generate);
        document.getElementById("uuid-copy").addEventListener("click", (ev) => {
            copyFromButton(ev.currentTarget, output.value);
        });

        generate();
    }

    // ---------- Tool: Password ----------
    function renderPassword() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="pw-len" class="block text-xs text-radar-muted mb-1">Length: <span id="pw-len-val">20</span></label>
                    <input id="pw-len" type="range" min="8" max="64" value="20" class="w-full min-h-[44px]" />
                </div>
                <div class="space-y-2 text-sm">
                    <label class="flex items-center gap-2 min-h-[44px]"><input id="pw-upper" type="checkbox" checked class="accent-radar-accent" /> Uppercase (A–Z)</label>
                    <label class="flex items-center gap-2 min-h-[44px]"><input id="pw-lower" type="checkbox" checked class="accent-radar-accent" /> Lowercase (a–z)</label>
                    <label class="flex items-center gap-2 min-h-[44px]"><input id="pw-digits" type="checkbox" checked class="accent-radar-accent" /> Digits (0–9)</label>
                    <label class="flex items-center gap-2 min-h-[44px]"><input id="pw-symbols" type="checkbox" checked class="accent-radar-accent" /> Symbols (!@#$…)</label>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="pw-go" class="${BTN_PRIMARY}">Generate</button>
                    <button id="pw-copy" class="${BTN_TEXT}">Copy</button>
                </div>
                <div>
                    <label for="pw-out" class="block text-xs text-radar-muted mb-1">Password</label>
                    <input id="pw-out" readonly class="${FIELD} font-mono min-h-[44px]" />
                </div>
                <div id="pw-err" class="hidden text-xs text-red-400"></div>
                <p class="text-xs text-radar-muted">Every character set you tick is guaranteed to appear at least once.</p>
            </div>
        `;

        const lenSlider = document.getElementById("pw-len");
        const lenVal = document.getElementById("pw-len-val");
        const out = document.getElementById("pw-out");
        const err = document.getElementById("pw-err");

        const SETS = {
            upper: "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            lower: "abcdefghijklmnopqrstuvwxyz",
            digits: "0123456789",
            symbols: "!@#$%^&*()-_=+[]{};:,.<>?",
        };

        lenSlider.addEventListener("input", () => { lenVal.textContent = lenSlider.value; });

        // Unbiased draw: 2^32 is not a multiple of the alphabet length, so
        // reducing with % skews the distribution and favours low characters.
        function randBelow(n) {
            if (n <= 0) return 0;
            const limit = Math.floor(0x100000000 / n) * n;
            const buf = new Uint32Array(1);
            let v;
            do {
                crypto.getRandomValues(buf);
                v = buf[0];
            } while (v >= limit);
            return v % n;
        }

        function shuffle(chars) {
            for (let i = chars.length - 1; i > 0; i--) {
                const j = randBelow(i + 1);
                const tmp = chars[i];
                chars[i] = chars[j];
                chars[j] = tmp;
            }
            return chars;
        }

        function build() {
            hideNote(err);
            const length = parseInt(lenSlider.value, 10);
            const active = Object.keys(SETS).filter(
                (key) => document.getElementById("pw-" + key).checked
            );
            if (active.length === 0) {
                out.value = "";
                return showErr(err, out, "Select at least one character set.");
            }

            const pool = active.map((key) => SETS[key]).join("");
            // One guaranteed character from each chosen set, then fill and shuffle.
            const chars = active.map((key) => {
                const set = SETS[key];
                return set[randBelow(set.length)];
            });
            while (chars.length < length) {
                chars.push(pool[randBelow(pool.length)]);
            }
            out.value = shuffle(chars).join("");
        }

        document.getElementById("pw-go").addEventListener("click", build);
        document.getElementById("pw-copy").addEventListener("click", (ev) => {
            copyFromButton(ev.currentTarget, out.value);
        });

        build();
    }

    // ---------- Tool: Timestamp ----------
    function renderTimestamp() {
        root.innerHTML = `
            <div class="grid md:grid-cols-2 gap-6">
                <div>
                    <label for="ts-unix" class="block text-xs text-radar-muted mb-1">Unix timestamp (seconds or milliseconds)</label>
                    <input id="ts-unix" type="text" inputmode="numeric" class="${FIELD_MONO} min-h-[44px]" placeholder="1700000000" />
                    <button id="ts-unix-go" class="${BTN_PRIMARY} mt-3">Convert →</button>
                    <div id="ts-unix-out" class="mt-3 text-sm text-radar-text font-mono break-all"></div>
                </div>
                <div>
                    <label for="ts-date" class="block text-xs text-radar-muted mb-1">Date (ISO or any parseable format)</label>
                    <input id="ts-date" type="text" class="${FIELD_MONO} min-h-[44px]" placeholder="2025-01-01T12:00:00Z" />
                    <button id="ts-date-go" class="${BTN_PRIMARY} mt-3">← Convert</button>
                    <div id="ts-date-out" class="mt-3 text-sm text-radar-text font-mono break-all"></div>
                </div>
            </div>
            <div class="flex flex-wrap items-center gap-2 mt-6">
                <button id="ts-now" class="${BTN_TEXT}">Use current time</button>
            </div>
            <div id="ts-err" class="hidden text-xs text-red-400 mt-3"></div>
        `;

        const unixIn = document.getElementById("ts-unix");
        const dateIn = document.getElementById("ts-date");
        const unixOut = document.getElementById("ts-unix-out");
        const dateOut = document.getElementById("ts-date-out");
        const err = document.getElementById("ts-err");

        // Milliseconds are pasted constantly (JS Date.now(), API payloads).
        // Multiplying those by 1000 used to produce the year 57425.
        function parseUnix(raw) {
            const text = String(raw).trim();
            if (!text) throw new Error("Enter a Unix timestamp.");
            if (!/^-?\d+(\.\d+)?$/.test(text)) {
                throw new Error("That is not a Unix timestamp — only digits are accepted.");
            }
            const n = Number(text);
            if (!Number.isFinite(n)) throw new Error("That number is too large to convert.");
            const magnitude = Math.abs(n);
            if (magnitude >= 1e14) throw new Error("That number is too large to be a timestamp.");
            const asMilliseconds = magnitude >= 1e11;
            return {
                milliseconds: asMilliseconds ? n : n * 1000,
                asMilliseconds: asMilliseconds,
            };
        }

        document.getElementById("ts-unix-go").addEventListener("click", () => {
            hideNote(err);
            resetOutput(unixOut);
            let parsed;
            try {
                parsed = parseUnix(unixIn.value);
            } catch (e) {
                return showErr(err, unixOut, e.message);
            }
            const d = new Date(parsed.milliseconds);
            if (isNaN(d.getTime())) return showErr(err, unixOut, "That timestamp is out of range.");
            unixOut.textContent = "ISO: " + d.toISOString() + " · Local: " + d.toString();
            if (parsed.asMilliseconds) {
                showNote(err, "Read as milliseconds (" + Math.floor(parsed.milliseconds / 1000) + " seconds).");
            }
        });

        document.getElementById("ts-date-go").addEventListener("click", () => {
            hideNote(err);
            resetOutput(dateOut);
            const raw = dateIn.value.trim();
            if (!raw) return showErr(err, dateOut, "Enter a date.");
            const d = new Date(raw);
            if (isNaN(d.getTime())) return showErr(err, dateOut, "Invalid date.");
            dateOut.textContent =
                "Unix: " + Math.floor(d.getTime() / 1000) +
                " · UTC: " + d.toISOString().replace(".000Z", "Z");
            // "2025-01-01" is parsed as UTC midnight while "2025-01-01 09:00"
            // is parsed as local time — same-looking inputs, different answers.
            if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
                showNote(err, "A date without a time is treated as UTC midnight.");
            }
        });

        document.getElementById("ts-now").addEventListener("click", () => {
            hideNote(err);
            const now = new Date();
            unixIn.value = Math.floor(now.getTime() / 1000);
            dateIn.value = now.toISOString();
        });
    }

    // ---------- Tool: Regex ----------
    function renderRegex() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="re-pattern" class="block text-xs text-radar-muted mb-1">Pattern</label>
                    <input id="re-pattern" type="text" class="${FIELD_MONO} min-h-[44px]" placeholder="\\d+" />
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Flags</label>
                    <div class="flex flex-wrap gap-x-4">
                        <label class="flex items-center gap-2 min-h-[44px] text-sm"><input id="re-g" type="checkbox" checked class="accent-radar-accent" /> g (global)</label>
                        <label class="flex items-center gap-2 min-h-[44px] text-sm"><input id="re-i" type="checkbox" class="accent-radar-accent" /> i (ignore case)</label>
                        <label class="flex items-center gap-2 min-h-[44px] text-sm"><input id="re-m" type="checkbox" class="accent-radar-accent" /> m (multiline)</label>
                    </div>
                </div>
                <div>
                    <label for="re-input" class="block text-xs text-radar-muted mb-1">Test string</label>
                    <textarea id="re-input" rows="5" class="${TEXTAREA}"></textarea>
                </div>
                <button id="re-go" class="${BTN_PRIMARY}">Test</button>
                <div id="re-err" class="hidden text-xs text-red-400"></div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Matches</label>
                    <div id="re-out" class="border border-radar-border rounded-md p-3 bg-radar-bg text-sm font-mono whitespace-pre-wrap break-all min-h-[80px]"></div>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Highlighted</label>
                    <div id="re-highlight" class="border border-radar-border rounded-md p-3 bg-radar-bg text-sm whitespace-pre-wrap break-all min-h-[80px]"></div>
                </div>
            </div>
        `;

        const pattern = document.getElementById("re-pattern");
        const input = document.getElementById("re-input");
        const out = document.getElementById("re-out");
        const highlight = document.getElementById("re-highlight");
        const err = document.getElementById("re-err");
        const goBtn = document.getElementById("re-go");

        const MATCH_LIMIT = 2000;
        const TIMEOUT_MS = 2000;

        // Matching runs in a worker so "(a+)+$" against a long string cannot
        // lock up the page: we terminate the worker and report instead.
        function runInWorker(regexPattern, flags, text) {
            return new Promise((resolve) => {
                let worker;
                try {
                    worker = new Worker("/static/js/regex-worker.js");
                } catch (e) {
                    resolve({ error: "Could not start the regex sandbox: " + e.message });
                    return;
                }
                let settled = false;
                const finish = (payload) => {
                    if (settled) return;
                    settled = true;
                    clearTimeout(timer);
                    worker.terminate();
                    resolve(payload);
                };
                const timer = setTimeout(() => {
                    finish({ timeout: true });
                }, TIMEOUT_MS);
                worker.onmessage = (ev) => finish(ev.data || {});
                worker.onerror = () => finish({ error: "The regex sandbox crashed." });
                worker.postMessage({
                    pattern: regexPattern,
                    flags: flags,
                    text: text,
                    limit: MATCH_LIMIT,
                });
            });
        }

        goBtn.addEventListener("click", async () => {
            hideNote(err);
            out.textContent = "";
            highlight.textContent = "";
            if (!pattern.value) return;

            let flags = "";
            if (document.getElementById("re-g").checked) flags += "g";
            if (document.getElementById("re-i").checked) flags += "i";
            if (document.getElementById("re-m").checked) flags += "m";

            goBtn.disabled = true;
            goBtn.textContent = "Testing…";
            const result = await runInWorker(pattern.value, flags, input.value);
            goBtn.disabled = false;
            goBtn.textContent = "Test";

            if (result.timeout) {
                showErr(err, out, "That pattern took longer than 2 s and was stopped — usually nested quantifiers like (a+)+. Try a simpler pattern.");
                return;
            }
            if (result.error) {
                return showErr(err, out, result.error);
            }

            const matches = result.matches || [];
            if (matches.length === 0) {
                out.textContent = "No matches.";
                highlight.textContent = input.value;
                return;
            }

            out.textContent = matches
                .map((m, i) => "[" + i + '] "' + m.value + '" at index ' + m.index)
                .join("\n");

            let rendered = "";
            let last = 0;
            matches.forEach((m) => {
                if (!m.value) return; // zero-width matches would render invisible marks
                rendered += escapeHtml(input.value.slice(last, m.index));
                rendered += '<mark class="bg-radar-accent/30 text-radar-text rounded px-0.5">' +
                    escapeHtml(m.value) + "</mark>";
                last = m.index + m.value.length;
            });
            rendered += escapeHtml(input.value.slice(last));
            highlight.innerHTML = rendered;

            if (result.truncated) {
                showNote(err, "Showing the first " + MATCH_LIMIT + " matches.");
            }
        });
    }

    // ---------- Dispatch ----------
    const RENDERERS = {
        base64: renderBase64,
        url: renderUrl,
        hash: renderHash,
        uuid: renderUuid,
        password: renderPassword,
        timestamp: renderTimestamp,
        regex: renderRegex,
    };

    const fn = RENDERERS[toolId];
    if (fn) fn();
})();
