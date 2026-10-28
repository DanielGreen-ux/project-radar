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
                <section class="border-t border-radar-border pt-4 space-y-3" aria-labelledby="pw-check-heading">
                    <div>
                        <h2 id="pw-check-heading" class="text-sm font-semibold text-radar-text">Check an existing password</h2>
                        <p class="text-xs text-radar-muted mt-1">The check runs in this browser; the password is not sent or saved. It gives basic indicators, not a score or crack-time estimate.</p>
                    </div>
                    <div>
                        <label for="pw-check-input" class="block text-xs text-radar-muted mb-1">Password to check</label>
                        <input id="pw-check-input" type="password" maxlength="256" autocomplete="off" autocapitalize="none" spellcheck="false" class="${FIELD} font-mono min-h-[44px]" />
                    </div>
                    <div class="flex flex-wrap gap-2">
                        <button id="pw-check-go" type="button" class="${BTN_PRIMARY}">Check locally</button>
                        <button id="pw-check-clear" type="button" class="${BTN_GHOST}">Clear password</button>
                    </div>
                    <div id="pw-check-error" class="hidden text-xs text-red-400" role="alert"></div>
                    <div id="pw-check-result" class="hidden rounded-md border border-radar-border bg-radar-bg p-3" aria-live="polite">
                        <h3 class="text-xs font-semibold text-radar-text mb-2">Local indicators</h3>
                        <ul id="pw-check-findings" class="space-y-1 text-xs text-radar-muted"></ul>
                    </div>
                    <p class="text-xs text-radar-muted">These checks are limited and cannot tell whether a password is reused or has appeared in a breach. Use a unique password; no local check guarantees account security.</p>
                </section>
            </div>
        `;

        const lenSlider = document.getElementById("pw-len");
        const lenVal = document.getElementById("pw-len-val");
        const out = document.getElementById("pw-out");
        const err = document.getElementById("pw-err");
        const checkInput = document.getElementById("pw-check-input");
        const checkError = document.getElementById("pw-check-error");
        const checkResult = document.getElementById("pw-check-result");
        const checkFindings = document.getElementById("pw-check-findings");

        function clearCheckMessages() {
            checkError.textContent = "";
            checkError.classList.add("hidden");
            checkResult.classList.add("hidden");
            checkFindings.replaceChildren();
        }

        function includesSimpleSequence(value) {
            const sequences = [
                "0123456789", "9876543210",
                "abcdefghijklmnopqrstuvwxyz", "zyxwvutsrqponmlkjihgfedcba",
                "qwertyuiop", "poiuytrewq", "asdfghjkl", "lkjhgfdsa", "zxcvbnm", "mnbvcxz",
            ];
            return sequences.some((sequence) => {
                for (let index = 0; index <= sequence.length - 3; index += 1) {
                    if (value.includes(sequence.slice(index, index + 3))) return true;
                }
                return false;
            });
        }

        function checkExistingPassword() {
            clearCheckMessages();
            const password = checkInput.value;
            if (!password) {
                checkError.textContent = "Enter a password to check locally.";
                checkError.classList.remove("hidden");
                return;
            }

            const characters = Array.from(password);
            const normalized = password.toLowerCase();
            const groups = [
                ["lower case", /[a-z]/.test(password)],
                ["uppercase", /[A-Z]/.test(password)],
                ["digits", /[0-9]/.test(password)],
                ["other characters or spaces", /[^A-Za-z0-9]/.test(password)],
            ].filter((group) => group[1]).map((group) => group[0]);
            const repeatedRun = /(.)\1{2,}/.test(password);
            const sequenceFound = includesSimpleSequence(normalized);
            const commonPatterns = [
                "password", "passw0rd", "qwerty", "letmein", "welcome", "admin",
                "123456", "abc123", "iloveyou", "monkey", "dragon",
            ];
            const matchedPattern = commonPatterns.find((pattern) => normalized.includes(pattern));
            let lengthNote;
            if (characters.length < 12) {
                lengthNote = "Below 12 characters; a longer, unique passphrase may be harder to guess.";
            } else if (characters.length < 16) {
                lengthNote = "12–15 characters; consider a longer, unique password for more margin.";
            } else {
                lengthNote = "16 or more characters; length is one useful indicator, not a guarantee.";
            }
            const findings = [
                "Length: " + characters.length + " characters. " + lengthNote,
                "Character groups present: " + groups.length + " of 4" + (groups.length ? " (" + groups.join(", ") + ")" : " (none detected)"),
                repeatedRun
                    ? "A run of three or more identical characters was found."
                    : "No run of three or more identical characters was found.",
                sequenceFound
                    ? "A simple keyboard or ascending/descending sequence was found."
                    : "No checked keyboard or numeric/alphabetic sequence was found.",
                matchedPattern
                    ? "Matched a pattern in a short built-in common-password list; this list is not exhaustive."
                    : "No match in a short built-in common-password list; that does not prove the password is unique.",
            ];
            findings.forEach((finding) => {
                const item = document.createElement("li");
                item.textContent = finding;
                checkFindings.appendChild(item);
            });
            checkResult.classList.remove("hidden");
        }

        document.getElementById("pw-check-go").addEventListener("click", checkExistingPassword);
        document.getElementById("pw-check-clear").addEventListener("click", () => {
            checkInput.value = "";
            clearCheckMessages();
            checkInput.focus();
        });
        checkInput.addEventListener("input", clearCheckMessages);
        checkInput.addEventListener("keydown", (event) => {
            if (event.key === "Enter") checkExistingPassword();
        });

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

    // ---------- Tool: Link Inspector ----------
    function renderLinkInspector() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="link-inspector-input" class="block text-xs text-radar-muted mb-1">Paste a link or domain</label>
                    <textarea id="link-inspector-input" rows="3" class="${TEXTAREA}" placeholder="https://example.com/path?utm_source=..." autocomplete="off" spellcheck="false"></textarea>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="link-inspector-go" type="button" class="${BTN_PRIMARY}">Inspect locally</button>
                    <button id="link-inspector-clear" type="button" class="${BTN_GHOST}">Clear</button>
                </div>
                <p class="text-xs text-radar-muted">This parses the link only. Radar does not open it, follow redirects, expand short links, or check a reputation database.</p>
                <div id="link-inspector-error" class="hidden text-xs text-red-400" role="alert"></div>
                <div id="link-inspector-result" class="hidden space-y-4" aria-live="polite">
                    <section class="rounded-md border border-radar-border bg-radar-bg p-4">
                        <h2 class="text-sm font-semibold text-radar-text mb-3">Parsed details</h2>
                        <dl class="grid gap-3 sm:grid-cols-2 text-sm">
                            <div><dt class="text-xs text-radar-muted">Website domain</dt><dd id="link-inspector-host" class="mt-1 font-mono break-all"></dd></div>
                            <div><dt class="text-xs text-radar-muted">Link type</dt><dd id="link-inspector-scheme" class="mt-1 font-mono"></dd></div>
                            <div><dt class="text-xs text-radar-muted">Extra items in link</dt><dd id="link-inspector-query-count" class="mt-1"></dd></div>
                        </dl>
                    </section>
                    <section>
                        <h2 class="text-sm font-semibold text-radar-text mb-2">Indicators to review</h2>
                        <div id="link-inspector-indicators" class="space-y-2"></div>
                    </section>
                    <p class="text-xs text-radar-muted">These limited checks are clues, not a safety verdict. A link with no listed indicators can still be harmful.</p>
                </div>
            </div>
        `;

        const input = document.getElementById("link-inspector-input");
        const error = document.getElementById("link-inspector-error");
        const result = document.getElementById("link-inspector-result");
        const hostOutput = document.getElementById("link-inspector-host");
        const schemeOutput = document.getElementById("link-inspector-scheme");
        const queryCountOutput = document.getElementById("link-inspector-query-count");
        const indicatorsOutput = document.getElementById("link-inspector-indicators");

        const SHORTENER_DOMAINS = new Set([
            "bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "buff.ly",
            "is.gd", "v.gd", "cutt.ly", "rebrand.ly", "lnkd.in", "rb.gy",
            "tiny.cc", "shorturl.at", "s.id", "clck.ru",
        ]);
        const TRACKING_KEYS = new Set([
            "gclid", "dclid", "fbclid", "msclkid", "mc_cid", "mc_eid",
            "igshid", "yclid", "twclid", "ttclid", "li_fat_id",
        ]);
        const CONFUSABLE_HOST_CHARS = /[\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u03b1\u03bf\u03c1\u03c5\u03c7]/i;

        function rawHostFrom(candidate) {
            const match = candidate.match(/^https?:\/\/([^/?#]*)/i);
            if (!match) return "";
            let authority = match[1];
            const at = authority.lastIndexOf("@");
            if (at >= 0) authority = authority.slice(at + 1);
            if (authority.startsWith("[")) {
                const closeBracket = authority.indexOf("]");
                return closeBracket >= 0 ? authority.slice(0, closeBracket + 1) : authority;
            }
            const colon = authority.lastIndexOf(":");
            if (colon >= 0 && /^\d+$/.test(authority.slice(colon + 1))) {
                authority = authority.slice(0, colon);
            }
            return authority.replace(/\.$/, "");
        }

        function parseLink(raw) {
            const text = String(raw || "").trim();
            if (!text) throw new Error("Paste a link or domain to inspect.");
            if (text.length > 4096) throw new Error("That link is too long to inspect here.");
            if (/[\u0000-\u001f\u007f]/.test(text)) throw new Error("Remove control characters and try again.");

            let candidate = text;
            const explicitScheme = text.match(/^([a-z][a-z0-9+.-]*):/i);
            const hostWithPort = /^[a-z0-9.-]+:\d+(?:[/?#]|$)/i.test(text)
                && (text.slice(0, text.indexOf(":")).includes(".") || /^localhost:/i.test(text));
            if (explicitScheme && !/^https?:\/\//i.test(text) && !text.startsWith("//") && !hostWithPort) {
                throw new Error("Use an http:// or https:// link, or enter a domain without a scheme.");
            }
            if (text.startsWith("//")) candidate = "https:" + text;
            else if (!/^https?:\/\//i.test(text)) candidate = "https://" + text;

            let url;
            try {
                url = new URL(candidate);
            } catch (_) {
                throw new Error("That does not look like a valid web link or domain.");
            }
            if (url.protocol !== "http:" && url.protocol !== "https:") {
                throw new Error("Only http and https links can be inspected.");
            }
            if (!url.hostname) throw new Error("A hostname is required.");
            return { url, originalHost: rawHostFrom(candidate), assumedScheme: !/^https?:\/\//i.test(text) };
        }

        function isShortener(host) {
            return Array.from(SHORTENER_DOMAINS).some(
                (domain) => host === domain || host.endsWith("." + domain)
            );
        }

        function addIndicator(items, title, detail, kind) {
            items.push({ title, detail, kind: kind || "caution" });
        }

        function showIndicators(parsed) {
            const { url, originalHost, assumedScheme } = parsed;
            const host = url.hostname.toLowerCase().replace(/\.$/, "");
            const labels = host.split(".");
            const punycodeLabels = labels.filter((label) => label.startsWith("xn--"));
            const tracking = Array.from(url.searchParams.keys()).filter((key) => {
                const lower = key.toLowerCase();
                return lower.startsWith("utm_") || TRACKING_KEYS.has(lower);
            });
            const items = [];

            if (assumedScheme) {
                addIndicator(items, "Added https:// for parsing", "The link had no scheme, so https:// was added to parse the domain. The link was not opened.", "info");
            }
            if (url.protocol === "http:") {
                addIndicator(items, "HTTP link", "HTTP does not encrypt the connection between a browser and the destination.");
            }
            if (isShortener(host)) {
                addIndicator(items, "Shortened link", "This uses a link-shortening service. The destination is not expanded or checked.");
            }
            if (tracking.length) {
                addIndicator(items, "Possible tracking tags", "Found: " + tracking.join(", ") + ". Values are not displayed.", "info");
            }
            if (punycodeLabels.length || /[^\x00-\x7f]/.test(originalHost)) {
                addIndicator(items, "Unusual or encoded characters in the domain", "Some non-English or encoded characters appear in the website domain. This can be legitimate; compare the spelling carefully.");
            }
            if (CONFUSABLE_HOST_CHARS.test(originalHost)) {
                addIndicator(items, "Possible lookalike spelling", "A character in the entered domain can resemble a different letter. Automatic checks are limited.");
            }
            if (url.username || url.password) {
                addIndicator(items, "Extra text before the domain", "Text before @ can disguise the actual website address. Check the domain shown above.");
            }
            if (url.port) {
                addIndicator(items, "Non-default port number", "This link uses port " + url.port + ". The number alone does not show whether a destination is legitimate.", "info");
            }

            hostOutput.textContent = url.hostname;
            schemeOutput.textContent = url.protocol.replace(":", "").toUpperCase();
            queryCountOutput.textContent = String(Array.from(url.searchParams.keys()).length);
            indicatorsOutput.replaceChildren();

            if (!items.length) {
                const note = document.createElement("p");
                note.className = "rounded-md border border-radar-border bg-radar-bg p-3 text-sm text-radar-muted";
                note.textContent = "These limited checks did not find the listed patterns. That does not mean the link is safe.";
                indicatorsOutput.appendChild(note);
            } else {
                items.forEach((item) => {
                    const card = document.createElement("div");
                    card.className = "rounded-md border border-radar-border bg-radar-bg p-3";
                    const title = document.createElement("p");
                    title.className = item.kind === "info" ? "text-sm font-semibold text-radar-text" : "text-sm font-semibold text-amber-300";
                    title.textContent = item.title;
                    const detail = document.createElement("p");
                    detail.className = "text-xs text-radar-muted mt-1";
                    detail.textContent = item.detail;
                    card.append(title, detail);
                    indicatorsOutput.appendChild(card);
                });
            }
            error.classList.add("hidden");
            error.textContent = "";
            result.classList.remove("hidden");
        }

        document.getElementById("link-inspector-go").addEventListener("click", () => {
            result.classList.add("hidden");
            error.classList.add("hidden");
            error.textContent = "";
            try {
                showIndicators(parseLink(input.value));
            } catch (e) {
                error.textContent = e.message;
                error.classList.remove("hidden");
            }
        });

        document.getElementById("link-inspector-clear").addEventListener("click", () => {
            input.value = "";
            result.classList.add("hidden");
            error.classList.add("hidden");
            error.textContent = "";
            input.focus();
        });
    }

    // ---------- Tool: Sensitive Info Scanner ----------
    function renderSensitiveInfoScanner() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="sensitive-info-input" class="block text-xs text-radar-muted mb-1">Paste text to check</label>
                    <textarea id="sensitive-info-input" rows="9" maxlength="100000" class="${TEXTAREA}" placeholder="Paste an email, message, or text excerpt here..." aria-describedby="sensitive-info-help" spellcheck="false"></textarea>
                    <p id="sensitive-info-help" class="text-xs text-radar-muted mt-1">Up to 100,000 characters. Matched text will not be shown in the results.</p>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="sensitive-info-scan" type="button" class="${BTN_PRIMARY}">Scan text</button>
                    <button id="sensitive-info-clear" type="button" class="${BTN_GHOST}">Clear</button>
                </div>
                <p class="text-xs text-radar-muted">The scan runs in this browser. Radar does not receive or save the text. It checks common formats only, so it can miss sensitive details or flag ordinary text.</p>
                <div id="sensitive-info-error" class="hidden text-xs text-red-400" role="alert"></div>
                <div id="sensitive-info-result" class="hidden space-y-3" aria-live="polite">
                    <div id="sensitive-info-summary" class="rounded-md border border-radar-border bg-radar-bg p-3 text-sm"></div>
                    <div id="sensitive-info-findings" class="space-y-2"></div>
                    <p class="text-xs text-radar-muted">Review the original text before sharing it. A clean result is not a guarantee that the text contains no sensitive information.</p>
                </div>
            </div>
        `;

        const MAX_TEXT_LENGTH = 100000;
        const input = document.getElementById("sensitive-info-input");
        const error = document.getElementById("sensitive-info-error");
        const result = document.getElementById("sensitive-info-result");
        const summary = document.getElementById("sensitive-info-summary");
        const findingsOutput = document.getElementById("sensitive-info-findings");

        const CATEGORIES = [
            { key: "emails", label: "Email address" },
            { key: "phones", label: "Phone-like number" },
            { key: "cards", label: "Payment card number" },
            { key: "secretFields", label: "Password or secret in a labeled field" },
            { key: "serviceTokens", label: "Recognized service key or access token" },
            { key: "privateKeys", label: "Private-key block" },
            { key: "labeledIds", label: "ID number after a label" },
            { key: "ipAddresses", label: "IPv4 address" },
        ];

        const PRIVATE_KEY_RE = /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]{0,20000}?-----END [A-Z0-9 ]*PRIVATE KEY-----/g;
        const EMAIL_RE = /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi;
        const CARD_RE = /(^|[^\d])(\d(?:[ -]?\d){12,18})(?!\d)/g;
        const ID_RE = /\b(?:NIN|BVN|TIN|SSN|social[\s-]+security(?:[\s-]+number)?|national[\s-]+ID(?:[\s-]+number)?|tax[\s-]+ID|passport(?:[\s-]+(?:no|number))?|identity[\s-]+number|ID[\s-]+number)\b\s*[:#=-]?\s*([A-Z0-9][A-Z0-9-]{5,19})\b/gi;
        const IPV4_RE = /\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b/g;
        const SECRET_FIELD_RE = /\b(?:[A-Z0-9]+[_-])*(?:password|passwd|pwd|passphrase|secret|private[ _-]?key|api[ _-]?key|access[ _-]?token|auth[ _-]?token|client[ _-]?secret|token)(?:[_-][A-Z0-9]+)*\b\s*[:=]\s*(?:"[^"\r\n]{4,512}"|'[^'\r\n]{4,512}'|[^\s,;]{4,512})/gi;
        const SERVICE_TOKEN_RES = [
            /\bAKIA[A-Z0-9]{16}\b/g,
            /\b(?:gh[pousr]_[A-Za-z0-9]{20,255}|github_pat_[A-Za-z0-9_]{20,255})\b/g,
            /\bxox[baprs]-[A-Za-z0-9-]{10,}\b/g,
            /\bAIza[0-9A-Za-z_-]{30,}\b/g,
            /\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{12,}\b/g,
            /\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b/g,
            /\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}/gi,
        ];
        const PHONE_RE = /(^|[^\w])(\+?\d[\d \t().-]{5,}\d)(?!\w)/g;

        function hasLuhnChecksum(value) {
            const digits = value.replace(/\D/g, "");
            if (digits.length < 13 || digits.length > 19) return false;
            let sum = 0;
            let doubleDigit = false;
            for (let i = digits.length - 1; i >= 0; i -= 1) {
                let digit = Number(digits[i]);
                if (doubleDigit) {
                    digit *= 2;
                    if (digit > 9) digit -= 9;
                }
                sum += digit;
                doubleDigit = !doubleDigit;
            }
            return sum % 10 === 0;
        }

        function isDateLikeNumber(value) {
            const plain = value.trim();
            return /^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})$/.test(plain);
        }

        function lineStartsFor(text) {
            const starts = [0];
            for (let i = 0; i < text.length; i += 1) {
                if (text.charCodeAt(i) === 10) starts.push(i + 1);
            }
            return starts;
        }

        function lineNumberAt(index, lineStarts) {
            let low = 0;
            let high = lineStarts.length;
            while (low < high) {
                const middle = (low + high) >> 1;
                if (lineStarts[middle] <= index) low = middle + 1;
                else high = middle;
            }
            return low;
        }

        function scanText(text) {
            const findings = {
                emails: [], phones: [], cards: [], secretFields: [],
                serviceTokens: [], privateKeys: [], labeledIds: [], ipAddresses: [],
            };
            const lineStarts = lineStartsFor(text);
            const phoneExcludedRanges = [];

            function collect(category, regex, options) {
                const settings = options || {};
                const captureIndex = settings.captureIndex || 0;
                regex.lastIndex = 0;
                let match;
                while ((match = regex.exec(text)) !== null) {
                    const value = captureIndex ? match[captureIndex] : match[0];
                    if (!value) {
                        if (match[0].length === 0) regex.lastIndex += 1;
                        continue;
                    }
                    const start = match.index + (captureIndex ? match[0].lastIndexOf(value) : 0);
                    const end = start + value.length;
                    if (settings.validate && !settings.validate(value, match)) continue;
                    if (settings.excludePhoneOverlap && phoneExcludedRanges.some(
                        (range) => start < range.end && end > range.start
                    )) continue;

                    const list = findings[category];
                    if (!list.some((item) => start < item.end && end > item.start)) {
                        list.push({ start, end, line: lineNumberAt(start, lineStarts) });
                        if (settings.excludeFromPhone) phoneExcludedRanges.push({ start, end });
                    }
                    if (match[0].length === 0) regex.lastIndex += 1;
                }
            }

            collect("privateKeys", PRIVATE_KEY_RE);
            collect("emails", EMAIL_RE);
            collect("cards", CARD_RE, { captureIndex: 2, validate: hasLuhnChecksum, excludeFromPhone: true });
            collect("labeledIds", ID_RE, { captureIndex: 1, excludeFromPhone: true });
            collect("ipAddresses", IPV4_RE, { excludeFromPhone: true });
            collect("secretFields", SECRET_FIELD_RE);
            SERVICE_TOKEN_RES.forEach((pattern) => collect("serviceTokens", pattern));
            collect("phones", PHONE_RE, {
                captureIndex: 2,
                validate: (value) => {
                    const digits = value.replace(/\D/g, "");
                    return digits.length >= 7 && digits.length <= 15 && !isDateLikeNumber(value);
                },
                excludePhoneOverlap: true,
            });

            return findings;
        }

        function displayFindings(findings) {
            const active = CATEGORIES
                .map((category) => ({ ...category, matches: findings[category.key] }))
                .filter((category) => category.matches.length > 0);
            const total = active.reduce((sum, category) => sum + category.matches.length, 0);
            findingsOutput.replaceChildren();

            if (!total) {
                summary.textContent = "No matches found by these limited checks. That does not guarantee the text contains no sensitive information.";
                summary.className = "rounded-md border border-radar-border bg-radar-bg p-3 text-sm text-radar-muted";
                result.classList.remove("hidden");
                return;
            }

            summary.textContent = total + " possible match" + (total === 1 ? "" : "es") +
                " across " + active.length + " type" + (active.length === 1 ? "" : "s") +
                ". Matched text is hidden.";
            summary.className = "rounded-md border border-radar-border bg-radar-bg p-3 text-sm font-medium text-radar-text";

            active.forEach((category) => {
                const card = document.createElement("div");
                card.className = "rounded-md border border-radar-border bg-radar-bg p-3";
                const title = document.createElement("p");
                title.className = "text-sm font-semibold text-radar-text";
                title.textContent = category.label + " — " + category.matches.length +
                    " possible match" + (category.matches.length === 1 ? "" : "es");
                const lines = Array.from(new Set(category.matches.map((item) => item.line))).sort((a, b) => a - b);
                const shownLines = lines.slice(0, 8).join(", ");
                const extraLines = lines.length > 8 ? ", and " + (lines.length - 8) + " more" : "";
                const detail = document.createElement("p");
                detail.className = "text-xs text-radar-muted mt-1";
                detail.textContent = "Line" + (lines.length === 1 ? " " : "s ") + shownLines + extraLines;
                card.append(title, detail);
                findingsOutput.appendChild(card);
            });
            result.classList.remove("hidden");
        }

        function hideMessages() {
            error.textContent = "";
            error.classList.add("hidden");
            result.classList.add("hidden");
        }

        document.getElementById("sensitive-info-scan").addEventListener("click", () => {
            hideMessages();
            const text = input.value;
            if (!text.trim()) {
                error.textContent = "Paste or type some text to scan.";
                error.classList.remove("hidden");
                return;
            }
            if (text.length > MAX_TEXT_LENGTH) {
                error.textContent = "This tool scans up to 100,000 characters. Split longer text into smaller sections.";
                error.classList.remove("hidden");
                return;
            }
            displayFindings(scanText(text));
        });

        input.addEventListener("input", hideMessages);
        document.getElementById("sensitive-info-clear").addEventListener("click", () => {
            input.value = "";
            hideMessages();
            input.focus();
        });
    }

    // ---------- Tool: Deadline & Time Zone Converter ----------
    function renderDeadlineTimeZone() {
        root.innerHTML = `
            <div class="space-y-4">
                <div class="grid gap-4 sm:grid-cols-2">
                    <div>
                        <label for="deadline-date-time" class="block text-xs text-radar-muted mb-1">Deadline date and time</label>
                        <input id="deadline-date-time" type="datetime-local" step="60" class="${FIELD}" />
                    </div>
                    <div>
                        <label for="deadline-source-zone" class="block text-xs text-radar-muted mb-1">Time zone the deadline is in</label>
                        <input id="deadline-source-zone" list="deadline-time-zone-options" value="Africa/Lagos" autocomplete="off" class="${FIELD}" />
                    </div>
                    <div>
                        <label for="deadline-target-zone" class="block text-xs text-radar-muted mb-1">Convert to time zone</label>
                        <input id="deadline-target-zone" list="deadline-time-zone-options" autocomplete="off" class="${FIELD}" />
                    </div>
                    <div>
                        <label for="deadline-event-title" class="block text-xs text-radar-muted mb-1">Calendar event name</label>
                        <input id="deadline-event-title" type="text" maxlength="80" value="Deadline" class="${FIELD}" />
                    </div>
                </div>
                <datalist id="deadline-time-zone-options"></datalist>
                <p class="text-xs text-radar-muted">Type a city (such as London or Lagos) or an IANA time zone (such as Europe/London). The list is available in your browser; no live service is used.</p>
                <div id="deadline-ambiguity" class="hidden rounded-md border border-amber-400/40 bg-amber-400/5 p-3">
                    <label for="deadline-ambiguity-choice" class="block text-xs font-semibold text-radar-text mb-1">Clock-change time</label>
                    <select id="deadline-ambiguity-choice" class="${FIELD}"></select>
                    <p class="text-xs text-radar-muted mt-1">Clocks change in this time zone, so this local time occurs more than once. Choose the occurrence you mean.</p>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="deadline-convert" type="button" class="${BTN_PRIMARY}">Convert deadline</button>
                    <button id="deadline-download" type="button" disabled class="${BTN_GHOST} disabled:opacity-50 disabled:cursor-not-allowed">Download calendar event (.ics)</button>
                    <button id="deadline-clear" type="button" class="${BTN_TEXT}">Clear</button>
                </div>
                <p class="text-xs text-radar-muted">Conversion and countdown run in this browser. Calendar export uses the converted time and stays on your device unless you choose to import the file elsewhere.</p>
                <div id="deadline-error" class="hidden text-xs text-red-400" role="alert"></div>
                <div id="deadline-result" class="hidden space-y-3" aria-live="polite">
                    <section class="rounded-md border border-radar-border bg-radar-bg p-4">
                        <h2 class="text-sm font-semibold text-radar-text mb-3">Converted deadline</h2>
                        <dl class="grid gap-3 sm:grid-cols-2 text-sm">
                            <div><dt id="deadline-source-label" class="text-xs text-radar-muted">Deadline time</dt><dd id="deadline-source-value" class="mt-1 font-medium"></dd></div>
                            <div><dt id="deadline-target-label" class="text-xs text-radar-muted">Converted time</dt><dd id="deadline-target-value" class="mt-1 font-medium"></dd></div>
                            <div><dt id="deadline-device-label" class="text-xs text-radar-muted">Your device time</dt><dd id="deadline-device-value" class="mt-1"></dd></div>
                            <div><dt class="text-xs text-radar-muted">UTC equivalent</dt><dd id="deadline-utc-value" class="mt-1"></dd></div>
                            <div class="sm:col-span-2"><dt class="text-xs text-radar-muted">Time remaining (based on this device's clock)</dt><dd id="deadline-countdown" class="mt-1 font-semibold text-radar-accent"></dd></div>
                        </dl>
                    </section>
                    <p class="text-xs text-radar-muted">Calendar files can be imported into most calendar apps. Check the imported event’s displayed time before relying on it.</p>
                </div>
            </div>
        `;

        const dateInput = document.getElementById("deadline-date-time");
        const sourceZoneInput = document.getElementById("deadline-source-zone");
        const targetZoneInput = document.getElementById("deadline-target-zone");
        const titleInput = document.getElementById("deadline-event-title");
        const error = document.getElementById("deadline-error");
        const result = document.getElementById("deadline-result");
        const ambiguity = document.getElementById("deadline-ambiguity");
        const ambiguityChoice = document.getElementById("deadline-ambiguity-choice");
        const downloadButton = document.getElementById("deadline-download");
        const timeZoneOptions = document.getElementById("deadline-time-zone-options");
        const sourceLabel = document.getElementById("deadline-source-label");
        const targetLabel = document.getElementById("deadline-target-label");
        const deviceLabel = document.getElementById("deadline-device-label");
        const sourceValue = document.getElementById("deadline-source-value");
        const targetValue = document.getElementById("deadline-target-value");
        const deviceValue = document.getElementById("deadline-device-value");
        const utcValue = document.getElementById("deadline-utc-value");
        const countdown = document.getElementById("deadline-countdown");

        const COMMON_ZONES = [
            "Africa/Abidjan", "Africa/Accra", "Africa/Cairo", "Africa/Johannesburg",
            "Africa/Lagos", "Africa/Nairobi", "America/Anchorage", "America/Chicago",
            "America/Denver", "America/Los_Angeles", "America/New_York", "America/Sao_Paulo",
            "America/Toronto", "America/Vancouver", "Asia/Dubai", "Asia/Hong_Kong",
            "Asia/Kolkata", "Asia/Riyadh", "Asia/Seoul", "Asia/Shanghai", "Asia/Singapore",
            "Asia/Tokyo", "Australia/Melbourne", "Australia/Sydney", "Europe/Amsterdam",
            "Europe/Berlin", "Europe/Dublin", "Europe/London", "Europe/Paris", "Europe/Rome",
            "Pacific/Auckland",
        ];
        const ZONE_ALIASES = Object.freeze({
            lagos: "Africa/Lagos", abuja: "Africa/Lagos", accra: "Africa/Accra",
            nairobi: "Africa/Nairobi", johannesburg: "Africa/Johannesburg", cairo: "Africa/Cairo",
            london: "Europe/London", dublin: "Europe/Dublin", paris: "Europe/Paris",
            berlin: "Europe/Berlin", amsterdam: "Europe/Amsterdam", rome: "Europe/Rome",
            "new york": "America/New_York", toronto: "America/Toronto", vancouver: "America/Vancouver",
            chicago: "America/Chicago", denver: "America/Denver", "los angeles": "America/Los_Angeles",
            "sao paulo": "America/Sao_Paulo", dubai: "Asia/Dubai", "hong kong": "Asia/Hong_Kong",
            mumbai: "Asia/Kolkata", kolkata: "Asia/Kolkata", delhi: "Asia/Kolkata",
            riyadh: "Asia/Riyadh", seoul: "Asia/Seoul", shanghai: "Asia/Shanghai",
            singapore: "Asia/Singapore", tokyo: "Asia/Tokyo", sydney: "Australia/Sydney",
            melbourne: "Australia/Melbourne", auckland: "Pacific/Auckland", utc: "UTC", gmt: "UTC",
        });
        const ZONE_LABELS = {
            "Africa/Abidjan": "Abidjan", "Africa/Accra": "Accra", "Africa/Cairo": "Cairo",
            "Africa/Johannesburg": "Johannesburg", "Africa/Lagos": "Lagos, Nigeria",
            "Africa/Nairobi": "Nairobi", "America/Chicago": "Chicago", "America/Denver": "Denver",
            "America/Los_Angeles": "Los Angeles", "America/New_York": "New York",
            "America/Sao_Paulo": "São Paulo", "America/Toronto": "Toronto",
            "America/Vancouver": "Vancouver", "Asia/Dubai": "Dubai", "Asia/Hong_Kong": "Hong Kong",
            "Asia/Kolkata": "Mumbai / Delhi", "Asia/Riyadh": "Riyadh", "Asia/Seoul": "Seoul",
            "Asia/Shanghai": "Shanghai", "Asia/Singapore": "Singapore", "Asia/Tokyo": "Tokyo",
            "Australia/Melbourne": "Melbourne", "Australia/Sydney": "Sydney",
            "Europe/Amsterdam": "Amsterdam", "Europe/Berlin": "Berlin", "Europe/Dublin": "Dublin",
            "Europe/London": "London", "Europe/Paris": "Paris", "Europe/Rome": "Rome",
            "Pacific/Auckland": "Auckland", UTC: "UTC",
        };

        let deviceZone = "Africa/Lagos";
        try {
            deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone || deviceZone;
        } catch (_) {
            // Keep the Lagos fallback if the browser does not expose its local zone.
        }
        targetZoneInput.value = deviceZone;

        const availableZones = ["UTC", ...COMMON_ZONES];
        try {
            if (typeof Intl.supportedValuesOf === "function") {
                availableZones.push(...Intl.supportedValuesOf("timeZone"));
            }
        } catch (_) {
            // The common-zone list remains available on older browsers.
        }
        Array.from(new Set(availableZones)).forEach((zone) => {
            const option = document.createElement("option");
            option.value = zone;
            const city = ZONE_LABELS[zone] || zone.split("/").pop().replace(/_/g, " ");
            option.label = city + " — " + zone;
            timeZoneOptions.appendChild(option);
        });

        let conversionState = null;
        let countdownTimer = null;

        function resolveTimeZone(value) {
            const entered = String(value || "").trim();
            if (!entered) throw new Error("Choose a time zone for both the deadline and the conversion.");
            const aliasKey = entered.toLowerCase();
            const zone = Object.prototype.hasOwnProperty.call(ZONE_ALIASES, aliasKey)
                ? ZONE_ALIASES[aliasKey]
                : entered;
            try {
                new Intl.DateTimeFormat("en-US", { timeZone: zone }).format(new Date());
            } catch (_) {
                throw new Error("Choose a time zone from the list, or type a city or IANA name such as Europe/London.");
            }
            return zone;
        }

        function parseWallTime(value) {
            const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value || "");
            if (!match) throw new Error("Enter a valid deadline date and time.");
            const parts = {
                year: Number(match[1]), month: Number(match[2]), day: Number(match[3]),
                hour: Number(match[4]), minute: Number(match[5]), second: 0,
            };
            if (parts.year < 1900 || parts.year > 9999 || parts.month < 1 || parts.month > 12 ||
                parts.day < 1 || parts.day > 31 || parts.hour > 23 || parts.minute > 59) {
                throw new Error("Enter a valid calendar date and time.");
            }
            const check = new Date(Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute));
            if (check.getUTCFullYear() !== parts.year || check.getUTCMonth() !== parts.month - 1 ||
                check.getUTCDate() !== parts.day) {
                throw new Error("That date does not exist. Check the day and month.");
            }
            return parts;
        }

        function zonedParts(date, zone) {
            const formatter = new Intl.DateTimeFormat("en-US-u-ca-gregory-nu-latn", {
                timeZone: zone,
                year: "numeric", month: "2-digit", day: "2-digit",
                hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
            });
            const values = {};
            formatter.formatToParts(date).forEach((part) => {
                if (part.type !== "literal") values[part.type] = Number(part.value);
            });
            return {
                year: values.year, month: values.month, day: values.day,
                hour: values.hour, minute: values.minute, second: values.second,
            };
        }

        function sameWallTime(left, right) {
            return left.year === right.year && left.month === right.month && left.day === right.day &&
                left.hour === right.hour && left.minute === right.minute && left.second === right.second;
        }

        function possibleInstants(parts, zone) {
            const wallEpoch = Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second);
            const offsets = new Set();
            for (let hours = -48; hours <= 48; hours += 3) {
                const probeEpoch = wallEpoch + hours * 60 * 60 * 1000;
                const local = zonedParts(new Date(probeEpoch), zone);
                const localAsUtc = Date.UTC(local.year, local.month - 1, local.day, local.hour, local.minute, local.second);
                offsets.add(localAsUtc - probeEpoch);
            }
            const instants = [];
            offsets.forEach((offset) => {
                const candidate = wallEpoch - offset;
                if (sameWallTime(zonedParts(new Date(candidate), zone), parts) && !instants.includes(candidate)) {
                    instants.push(candidate);
                }
            });
            return instants.sort((a, b) => a - b);
        }

        function zoneDisplayName(zone) {
            const city = ZONE_LABELS[zone] || zone.split("/").pop().replace(/_/g, " ");
            return city + " (" + zone + ")";
        }

        function formatZonedDate(date, zone) {
            return new Intl.DateTimeFormat(undefined, {
                timeZone: zone,
                weekday: "short", year: "numeric", month: "short", day: "numeric",
                hour: "numeric", minute: "2-digit", timeZoneName: "short",
            }).format(date);
        }

        function plural(value, word) {
            return value + " " + word + (value === 1 ? "" : "s");
        }

        function timeRemaining(deadline) {
            const difference = deadline.getTime() - Date.now();
            if (difference <= 0) return "This deadline has passed.";
            const minutes = Math.ceil(difference / 60000);
            const days = Math.floor(minutes / 1440);
            const hours = Math.floor((minutes % 1440) / 60);
            const remainder = minutes % 60;
            return plural(days, "day") + ", " + plural(hours, "hour") + ", " + plural(remainder, "minute") + " remaining";
        }

        function renderSelectedInstant() {
            if (!conversionState) return;
            const selectedIndex = ambiguityChoice.value === "" ? 0 : Number(ambiguityChoice.value);
            const timestamp = conversionState.instants[selectedIndex] || conversionState.instants[0];
            const deadline = new Date(timestamp);
            sourceLabel.textContent = "Deadline in " + zoneDisplayName(conversionState.sourceZone);
            targetLabel.textContent = "Converted to " + zoneDisplayName(conversionState.targetZone);
            deviceLabel.textContent = "Your device time (" + zoneDisplayName(deviceZone) + ")";
            sourceValue.textContent = formatZonedDate(deadline, conversionState.sourceZone);
            targetValue.textContent = formatZonedDate(deadline, conversionState.targetZone);
            deviceValue.textContent = formatZonedDate(deadline, deviceZone);
            utcValue.textContent = formatZonedDate(deadline, "UTC");
            countdown.textContent = timeRemaining(deadline);
            result.classList.remove("hidden");
            downloadButton.disabled = false;
            if (countdownTimer) clearInterval(countdownTimer);
            countdownTimer = setInterval(() => {
                if (conversionState) countdown.textContent = timeRemaining(new Date(
                    conversionState.instants[ambiguityChoice.value === "" ? 0 : Number(ambiguityChoice.value)]
                ));
            }, 60000);
        }

        function invalidateConversion() {
            conversionState = null;
            error.textContent = "";
            error.classList.add("hidden");
            result.classList.add("hidden");
            ambiguity.classList.add("hidden");
            downloadButton.disabled = true;
            if (countdownTimer) {
                clearInterval(countdownTimer);
                countdownTimer = null;
            }
        }

        function convertDeadline() {
            invalidateConversion();
            try {
                const wallTime = parseWallTime(dateInput.value);
                const sourceZone = resolveTimeZone(sourceZoneInput.value);
                const targetZone = resolveTimeZone(targetZoneInput.value);
                sourceZoneInput.value = sourceZone;
                targetZoneInput.value = targetZone;
                const instants = possibleInstants(wallTime, sourceZone);
                if (!instants.length) {
                    throw new Error("That local time does not exist in this time zone because clocks change. Choose a different time.");
                }
                conversionState = { instants, sourceZone, targetZone };
                ambiguityChoice.replaceChildren();
                if (instants.length > 1) {
                    ambiguity.classList.remove("hidden");
                    instants.forEach((instant, index) => {
                        const option = document.createElement("option");
                        option.value = String(index);
                        const occurrence = index === 0 ? "Earlier occurrence" :
                            (index === instants.length - 1 ? "Later occurrence" : "Occurrence " + (index + 1));
                        option.textContent = occurrence + " — " + formatZonedDate(new Date(instant), sourceZone);
                        ambiguityChoice.appendChild(option);
                    });
                    ambiguityChoice.value = "0";
                }
                renderSelectedInstant();
            } catch (e) {
                conversionState = null;
                error.textContent = e.message;
                error.classList.remove("hidden");
            }
        }

        function escapeIcsText(value) {
            return String(value)
                .replace(/\\/g, "\\\\")
                .replace(/\r\n|\r|\n/g, "\\n")
                .replace(/,/g, "\\,")
                .replace(/;/g, "\\;");
        }

        function foldIcsLine(line) {
            const encoder = new TextEncoder();
            let output = "";
            let current = "";
            let byteCount = 0;
            for (const character of line) {
                const characterBytes = encoder.encode(character).length;
                if (byteCount + characterBytes > 75) {
                    output += current + "\r\n ";
                    current = character;
                    byteCount = 1 + characterBytes;
                } else {
                    current += character;
                    byteCount += characterBytes;
                }
            }
            return output + current;
        }

        function icsDate(date) {
            return date.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
        }

        function downloadCalendarEvent() {
            if (!conversionState) return;
            const index = ambiguityChoice.value === "" ? 0 : Number(ambiguityChoice.value);
            const deadline = new Date(conversionState.instants[index] || conversionState.instants[0]);
            const eventName = titleInput.value.trim() || "Deadline";
            const uid = "deadline-" + deadline.getTime() + "-" + Math.random().toString(36).slice(2) + "@local.radar.invalid";
            const lines = [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//Radar//Deadline and Time Zone Converter//EN",
                "CALSCALE:GREGORIAN",
                "BEGIN:VEVENT",
                "UID:" + uid,
                "DTSTAMP:" + icsDate(new Date()),
                "DTSTART:" + icsDate(deadline),
                "DURATION:PT15M",
                "SUMMARY:" + escapeIcsText(eventName),
                "END:VEVENT",
                "END:VCALENDAR",
            ];
            const contents = lines.map(foldIcsLine).join("\r\n") + "\r\n";
            const file = new Blob([contents], { type: "text/calendar;charset=utf-8" });
            const objectUrl = URL.createObjectURL(file);
            const anchor = document.createElement("a");
            anchor.href = objectUrl;
            anchor.download = "deadline.ics";
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
            setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
        }

        document.getElementById("deadline-convert").addEventListener("click", convertDeadline);
        ambiguityChoice.addEventListener("change", renderSelectedInstant);
        dateInput.addEventListener("input", invalidateConversion);
        sourceZoneInput.addEventListener("input", invalidateConversion);
        targetZoneInput.addEventListener("input", invalidateConversion);
        downloadButton.addEventListener("click", downloadCalendarEvent);
        document.getElementById("deadline-clear").addEventListener("click", () => {
            dateInput.value = "";
            sourceZoneInput.value = "Africa/Lagos";
            targetZoneInput.value = deviceZone;
            titleInput.value = "Deadline";
            invalidateConversion();
            dateInput.focus();
        });
    }

    // ---------- Tool: Suspicious Message & Offer Analyzer ----------
    function renderMessageOfferAnalyzer() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="message-offer-input" class="block text-xs text-radar-muted mb-1">Paste a message or offer to review</label>
                    <textarea id="message-offer-input" rows="9" maxlength="30000" class="${TEXTAREA}" placeholder="Paste text from an email, chat, job, grant, or reward offer..." aria-describedby="message-offer-help" spellcheck="false"></textarea>
                    <p id="message-offer-help" class="text-xs text-radar-muted mt-1">Up to 30,000 characters. Results show warning types and line numbers, not excerpts.</p>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="message-offer-analyze" type="button" class="${BTN_PRIMARY}">Review message locally</button>
                    <button id="message-offer-clear" type="button" class="${BTN_GHOST}">Clear</button>
                </div>
                <p class="text-xs text-radar-muted">The review runs in this browser. Radar does not receive or save the text. Links are never opened or checked; use Link Inspector to review a URL locally.</p>
                <div id="message-offer-error" class="hidden text-xs text-red-400" role="alert"></div>
                <div id="message-offer-result" class="hidden space-y-3" aria-live="polite">
                    <div id="message-offer-summary" class="rounded-md border border-radar-border bg-radar-bg p-3 text-sm"></div>
                    <section>
                        <h2 class="text-sm font-semibold text-radar-text mb-2">Possible warning signs</h2>
                        <div id="message-offer-findings" class="space-y-2"></div>
                    </section>
                    <p class="text-xs text-radar-muted">These pattern matches are not proof of fraud. Genuine messages can contain some of these phrases, and scams may use different wording. Verify the sender using contact details you find independently—not only details in the message.</p>
                </div>
            </div>
        `;

        const MAX_TEXT_LENGTH = 30000;
        const input = document.getElementById("message-offer-input");
        const error = document.getElementById("message-offer-error");
        const result = document.getElementById("message-offer-result");
        const summary = document.getElementById("message-offer-summary");
        const findingsOutput = document.getElementById("message-offer-findings");

        const CATEGORIES = [
            {
                label: "Asks for a fee or payment before a job, reward, or withdrawal",
                patterns: [
                    /\b(?:registration|processing|activation|withdrawal|verification|application|release|training|security)\s+fees?\b/gi,
                    /\b(?:up[\s-]?front|advance)\s+(?:payments?|fees?|deposits?)\b/gi,
                    /\bpay\s+(?:first|in\s+advance|to\s+(?:apply|receive|claim|unlock|release|withdraw))\b/gi,
                    /\b(?:deposit|send|transfer)\s+(?:a\s+)?(?:fee|payment|money|funds)\s+to\s+(?:receive|claim|unlock|release|withdraw)\b/gi,
                ],
            },
            {
                label: "Promises guaranteed returns or fast earnings",
                patterns: [
                    /\b(?:guaranteed|risk[-\s]?free)\s+(?:(?:daily|weekly|monthly|high)\s+)?(?:profits?|returns?|earnings?|income|salary|payments?)\b/gi,
                    /\b100\s*%\s+(?:guaranteed|profits?|returns?|income)\b/gi,
                    /\b(?:double|triple)\s+(?:your\s+)?(?:money|investment)\b/gi,
                    /\bearn\s+(?:up\s+to\s+)?(?:[$€£₦]\s*)?\d[\d,.]*\s+(?:a|per)\s+(?:day|week|month)\b/gi,
                ],
            },
            {
                label: "Uses pressure or urgency",
                patterns: [
                    /\b(?:act\s+now|limited[\s-]+time|today\s+only|last\s+chance|offer\s+expires?|urgent(?:ly)?|hurry|immediately|right\s+away|before\s+it(?:'s|’s)\s+too\s+late)\b/gi,
                ],
            },
            {
                label: "Requests passwords, one-time codes, or wallet secrets",
                filter: isProtectiveSecretAdvice,
                patterns: [
                    /\b(?:share|send|provide|enter|reply\s+with|give|tell|submit)\s+(?:me\s+)?(?:your\s+)?(?:passwords?|passcodes?|pins?|otps?|one[-\s]?time\s+(?:password|code|passcode)s?|verification\s+codes?|security\s+codes?|seed\s+phrases?|recovery\s+phrases?|private\s+keys?|wallet\s+phrases?)\b/gi,
                    /\b(?:we|i|our\s+(?:team|agent)|the\s+agent)\s+(?:need|needs|require|requires|request|requests)\s+(?:you\s+to\s+)?(?:send|share|provide|enter)\s+(?:your\s+)?(?:passwords?|passcodes?|pins?|otps?|one[-\s]?time\s+(?:password|code|passcode)s?|verification\s+codes?|security\s+codes?|seed\s+phrases?|recovery\s+phrases?|private\s+keys?|wallet\s+phrases?)\b/gi,
                ],
            },
            {
                label: "Suggests gift cards, crypto, or another hard-to-reverse payment",
                patterns: [
                    /\b(?:pay|send|transfer|deposit|buy|purchase|use)\b(?:\s+\w+){0,4}\s+\b(?:gift[\s-]*cards?|bitcoin|crypto(?:currency)?|usdt|wire\s+transfers?|western\s+union|moneygram)\b/gi,
                    /\b(?:gift[\s-]*cards?|bitcoin|crypto(?:currency)?|usdt|wire\s+transfers?|western\s+union|moneygram)\b[^\n.!?]{0,40}\b(?:payment|pay|send|transfer|deposit)\b/gi,
                ],
            },
            {
                label: "Pushes the conversation to private messaging",
                patterns: [
                    /\b(?:move|take)\s+(?:the\s+)?(?:conversation|chat|discussion)\s+(?:to|over\s+to)\s+(?:whatsapp|telegram|signal)\b/gi,
                    /\b(?:whatsapp|telegram|signal)\s+(?:only|me\s+only)\b/gi,
                    /\bmessage\s+me\s+on\s+(?:whatsapp|telegram|signal)\b/gi,
                    /\bcontact\s+me\s+(?:only\s+)?on\s+(?:whatsapp|telegram|signal)\b/gi,
                ],
            },
        ];

        function isProtectiveSecretAdvice(text, match) {
            const prefix = text.slice(Math.max(0, match.index - 40), match.index);
            return /\b(?:never|do\s+not|don't|cannot|can't)\s+(?:ever\s+)?$/i.test(prefix);
        }

        function lineStartsFor(text) {
            const starts = [0];
            for (let i = 0; i < text.length; i += 1) {
                if (text.charCodeAt(i) === 10) starts.push(i + 1);
            }
            return starts;
        }

        function lineNumberAt(index, lineStarts) {
            let low = 0;
            let high = lineStarts.length;
            while (low < high) {
                const middle = (low + high) >> 1;
                if (lineStarts[middle] <= index) low = middle + 1;
                else high = middle;
            }
            return low;
        }

        function scanMessage(text) {
            const lineStarts = lineStartsFor(text);
            return CATEGORIES.map((category) => {
                const matches = [];
                category.patterns.forEach((pattern) => {
                    pattern.lastIndex = 0;
                    let match;
                    while ((match = pattern.exec(text)) !== null) {
                        if (category.filter && category.filter(text, match)) continue;
                        const start = match.index;
                        const end = start + match[0].length;
                        if (!matches.some((item) => start < item.end && end > item.start)) {
                            matches.push({ start, end, line: lineNumberAt(start, lineStarts) });
                        }
                        if (match[0].length === 0) pattern.lastIndex += 1;
                    }
                });
                return { label: category.label, matches };
            }).filter((category) => category.matches.length > 0);
        }

        function displayFindings(active) {
            findingsOutput.replaceChildren();
            const total = active.reduce((sum, category) => sum + category.matches.length, 0);
            if (!total) {
                summary.textContent = "No listed warning signs found. This does not verify the message or prove that the offer is trustworthy.";
                summary.className = "rounded-md border border-radar-border bg-radar-bg p-3 text-sm text-radar-muted";
                result.classList.remove("hidden");
                return;
            }

            summary.textContent = total + " possible signal" + (total === 1 ? "" : "s") +
                " across " + active.length + " type" + (active.length === 1 ? "" : "s") +
                ". This is not a scam verdict.";
            summary.className = "rounded-md border border-amber-400/40 bg-amber-400/5 p-3 text-sm font-medium text-amber-200";
            active.forEach((category) => {
                const card = document.createElement("div");
                card.className = "rounded-md border border-radar-border bg-radar-bg p-3";
                const title = document.createElement("p");
                title.className = "text-sm font-semibold text-radar-text";
                title.textContent = category.label + " — " + category.matches.length +
                    " possible match" + (category.matches.length === 1 ? "" : "es");
                const lines = Array.from(new Set(category.matches.map((item) => item.line))).sort((a, b) => a - b);
                const shownLines = lines.slice(0, 8).join(", ");
                const moreLines = lines.length > 8 ? ", and " + (lines.length - 8) + " more" : "";
                const detail = document.createElement("p");
                detail.className = "text-xs text-radar-muted mt-1";
                detail.textContent = "Line" + (lines.length === 1 ? " " : "s ") + shownLines + moreLines;
                card.append(title, detail);
                findingsOutput.appendChild(card);
            });
            result.classList.remove("hidden");
        }

        function hideMessages() {
            error.textContent = "";
            error.classList.add("hidden");
            result.classList.add("hidden");
        }

        document.getElementById("message-offer-analyze").addEventListener("click", () => {
            hideMessages();
            const text = input.value;
            if (!text.trim()) {
                error.textContent = "Paste or type a message to review.";
                error.classList.remove("hidden");
                return;
            }
            if (text.length > MAX_TEXT_LENGTH) {
                error.textContent = "This tool reviews up to 30,000 characters. Split longer text into smaller sections.";
                error.classList.remove("hidden");
                return;
            }
            displayFindings(scanMessage(text));
        });

        input.addEventListener("input", hideMessages);
        document.getElementById("message-offer-clear").addEventListener("click", () => {
            input.value = "";
            hideMessages();
            input.focus();
        });
    }

    // ---------- Tool: Screenshot Redactor ----------
    function renderScreenshotRedactor() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label for="screenshot-redactor-file" class="block text-xs text-radar-muted mb-1">Choose a screenshot or image</label>
                    <input id="screenshot-redactor-file" type="file" accept="image/png,image/jpeg,image/webp" class="${FIELD}" aria-describedby="screenshot-redactor-help" />
                    <p id="screenshot-redactor-help" class="text-xs text-radar-muted mt-1">PNG, JPEG, or WebP; up to 20 MB and 15 megapixels. Processing stays in this browser. The original file is not changed or uploaded.</p>
                </div>
                <div id="screenshot-redactor-error" class="hidden text-xs text-red-400" role="alert"></div>
                <section id="screenshot-redactor-editor" class="hidden space-y-3">
                    <p class="text-xs text-radar-muted">Drag or touch across each private detail to cover it with a solid black mask. Masks are applied to the image used for export; Undo and Clear only affect this in-browser working copy.</p>
                    <div class="max-h-[90vh] rounded-md border border-radar-border bg-radar-bg p-3" style="overflow:auto">
                        <canvas id="screenshot-redactor-canvas" class="block h-auto" style="max-width:100%;touch-action:none;cursor:crosshair" tabindex="0" role="img" aria-label="Image preview. Drag across private details to cover them with solid black masks."></canvas>
                    </div>
                    <p id="screenshot-redactor-status" class="text-xs text-radar-muted" aria-live="polite"></p>
                    <div class="flex flex-wrap gap-2">
                        <button id="screenshot-redactor-undo" type="button" class="${BTN_GHOST}" disabled>Undo last redaction</button>
                        <button id="screenshot-redactor-clear-masks" type="button" class="${BTN_GHOST}" disabled>Clear redactions</button>
                        <button id="screenshot-redactor-download" type="button" class="${BTN_PRIMARY}" disabled>Download redacted PNG</button>
                        <button id="screenshot-redactor-reset" type="button" class="${BTN_GHOST}">Choose another image</button>
                    </div>
                    <p class="text-xs text-radar-muted">Export re-encodes the pixels as a new PNG, without copying the source image's metadata. Redactions are manual: use solid masks, cover every occurrence, and inspect the downloaded image before sharing. Blurring can leave text readable, so it is not used here.</p>
                </section>
            </div>
        `;

        const MAX_FILE_BYTES = 20 * 1024 * 1024;
        const MAX_PIXEL_COUNT = 15_000_000;
        const MAX_DIMENSION = 12_000;
        const canvas = document.getElementById("screenshot-redactor-canvas");
        const context = canvas.getContext("2d");
        const fileInput = document.getElementById("screenshot-redactor-file");
        const editor = document.getElementById("screenshot-redactor-editor");
        const error = document.getElementById("screenshot-redactor-error");
        const status = document.getElementById("screenshot-redactor-status");
        const undoButton = document.getElementById("screenshot-redactor-undo");
        const clearButton = document.getElementById("screenshot-redactor-clear-masks");
        const downloadButton = document.getElementById("screenshot-redactor-download");
        let sourceImage = null;
        let masks = [];
        let dragging = false;
        let dragStart = null;
        let dragCurrent = null;
        let loadVersion = 0;
        let currentObjectUrl = null;

        function showError(message) {
            error.textContent = message;
            error.classList.remove("hidden");
        }

        function hideError() {
            error.textContent = "";
            error.classList.add("hidden");
        }

        function maskRectangle(first, second) {
            return {
                x: Math.min(first.x, second.x),
                y: Math.min(first.y, second.y),
                width: Math.abs(second.x - first.x),
                height: Math.abs(second.y - first.y),
            };
        }

        function updateControls(message) {
            const count = masks.length;
            undoButton.disabled = count === 0;
            clearButton.disabled = count === 0;
            downloadButton.disabled = count === 0 || !sourceImage;
            if (message) {
                status.textContent = message;
            } else if (!count) {
                status.textContent = "No redactions yet. Drag across each detail you want covered; export is enabled after you add a mask.";
            } else {
                status.textContent = count + " solid black redaction" + (count === 1 ? "" : "s") + " applied to the working image.";
            }
        }

        function redrawCanvas(showDraft = true) {
            if (!sourceImage || !canvas.width || !canvas.height) return;
            context.clearRect(0, 0, canvas.width, canvas.height);
            context.drawImage(sourceImage, 0, 0, canvas.width, canvas.height);
            context.fillStyle = "#000000";
            masks.forEach((mask) => context.fillRect(mask.x, mask.y, mask.width, mask.height));

            if (showDraft && dragging && dragStart && dragCurrent) {
                const draft = maskRectangle(dragStart, dragCurrent);
                context.fillStyle = "rgba(0, 0, 0, 0.45)";
                context.fillRect(draft.x, draft.y, draft.width, draft.height);
                const bounds = canvas.getBoundingClientRect();
                const scale = bounds.width ? canvas.width / bounds.width : 1;
                context.save();
                context.strokeStyle = "#fbbf24";
                context.lineWidth = Math.max(1, 2 * scale);
                context.setLineDash([5 * scale, 3 * scale]);
                context.strokeRect(draft.x, draft.y, draft.width, draft.height);
                context.restore();
            }
        }

        function imagePoint(event) {
            const bounds = canvas.getBoundingClientRect();
            if (!bounds.width || !bounds.height) return { x: 0, y: 0 };
            return {
                x: Math.max(0, Math.min(canvas.width, (event.clientX - bounds.left) * canvas.width / bounds.width)),
                y: Math.max(0, Math.min(canvas.height, (event.clientY - bounds.top) * canvas.height / bounds.height)),
            };
        }

        function beginRedaction(event) {
            if (!sourceImage || event.button !== 0) return;
            event.preventDefault();
            dragging = true;
            dragStart = imagePoint(event);
            dragCurrent = dragStart;
            if (canvas.setPointerCapture) canvas.setPointerCapture(event.pointerId);
            redrawCanvas();
            updateControls("Selecting an area. Release to apply a solid black mask.");
        }

        function moveRedaction(event) {
            if (!dragging) return;
            dragCurrent = imagePoint(event);
            redrawCanvas();
        }

        function finishRedaction(event) {
            if (!dragging) return;
            dragCurrent = imagePoint(event);
            const mask = maskRectangle(dragStart, dragCurrent);
            dragging = false;
            dragStart = null;
            dragCurrent = null;
            if (mask.width >= 2 && mask.height >= 2) {
                masks.push(mask);
                redrawCanvas(false);
                updateControls();
            } else {
                redrawCanvas(false);
                updateControls("That selection was too small. Drag over a larger area to add a redaction.");
            }
        }

        function cancelRedaction() {
            if (!dragging) return;
            dragging = false;
            dragStart = null;
            dragCurrent = null;
            redrawCanvas(false);
            updateControls("Redaction selection canceled.");
        }

        function revokeCurrentUrl() {
            if (currentObjectUrl) {
                URL.revokeObjectURL(currentObjectUrl);
                currentObjectUrl = null;
            }
        }

        function resetImage() {
            loadVersion += 1;
            revokeCurrentUrl();
            sourceImage = null;
            masks = [];
            dragging = false;
            dragStart = null;
            dragCurrent = null;
            canvas.width = 0;
            canvas.height = 0;
            editor.classList.add("hidden");
            fileInput.value = "";
            hideError();
            status.textContent = "";
        }

        function loadImage(file) {
            resetImage();
            if (!file) return;
            const allowedTypes = new Set(["image/png", "image/jpeg", "image/webp"]);
            if (!allowedTypes.has((file.type || "").toLowerCase())) {
                showError("Choose a PNG, JPEG, or WebP image. SVG and animated images are not supported.");
                return;
            }
            if (file.size > MAX_FILE_BYTES) {
                showError("This image is over 20 MB. Choose a smaller file to keep local editing responsive.");
                return;
            }

            const token = loadVersion;
            const objectUrl = URL.createObjectURL(file);
            currentObjectUrl = objectUrl;
            const image = new Image();
            image.onload = () => {
                if (token !== loadVersion) {
                    URL.revokeObjectURL(objectUrl);
                    return;
                }
                const width = image.naturalWidth;
                const height = image.naturalHeight;
                if (!width || !height || width > MAX_DIMENSION || height > MAX_DIMENSION || width * height > MAX_PIXEL_COUNT) {
                    revokeCurrentUrl();
                    showError("This image is too large to edit here. Choose an image no larger than 15 megapixels or 12,000 pixels on either side.");
                    return;
                }
                sourceImage = image;
                masks = [];
                canvas.width = width;
                canvas.height = height;
                editor.classList.remove("hidden");
                redrawCanvas(false);
                updateControls();
                revokeCurrentUrl();
            };
            image.onerror = () => {
                if (token === loadVersion) {
                    revokeCurrentUrl();
                    showError("The image could not be decoded. Try a PNG, JPEG, or WebP file.");
                } else {
                    URL.revokeObjectURL(objectUrl);
                }
            };
            image.src = objectUrl;
        }

        function downloadRedactedPng() {
            if (!sourceImage || masks.length === 0) return;
            redrawCanvas(false);
            canvas.toBlob((blob) => {
                if (!blob) {
                    showError("The browser could not create the PNG. Try a smaller image.");
                    return;
                }
                const objectUrl = URL.createObjectURL(blob);
                const anchor = document.createElement("a");
                anchor.href = objectUrl;
                anchor.download = "redacted-screenshot.png";
                document.body.appendChild(anchor);
                anchor.click();
                anchor.remove();
                window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
                updateControls("PNG downloaded. Inspect the exported image at full size before sharing.");
            }, "image/png");
        }

        fileInput.addEventListener("change", () => {
            const file = fileInput.files && fileInput.files[0];
            loadImage(file);
        });
        canvas.addEventListener("pointerdown", beginRedaction);
        canvas.addEventListener("pointermove", moveRedaction);
        canvas.addEventListener("pointerup", finishRedaction);
        canvas.addEventListener("pointercancel", cancelRedaction);
        undoButton.addEventListener("click", () => {
            if (!masks.length) return;
            masks.pop();
            redrawCanvas(false);
            updateControls();
        });
        clearButton.addEventListener("click", () => {
            if (!masks.length) return;
            masks = [];
            redrawCanvas(false);
            updateControls();
        });
        downloadButton.addEventListener("click", downloadRedactedPng);
        document.getElementById("screenshot-redactor-reset").addEventListener("click", resetImage);
    }

    // ---------- Tool: Earnings & Net Return Calculator ----------
    function renderEarningsNetReturnCalculator() {
        root.innerHTML = `
            <div class="space-y-4">
                <p class="text-xs text-radar-muted">Enter amounts in one unit, such as NGN or USD. This calculator does not convert currencies or predict whether you will be paid.</p>
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                        <label for="earnings-gross" class="block text-xs text-radar-muted mb-1">Expected gross payout</label>
                        <input id="earnings-gross" type="number" min="0" max="1000000000" step="0.01" inputmode="decimal" class="${FIELD}" placeholder="e.g., 50000" />
                    </div>
                    <div>
                        <label for="earnings-currency" class="block text-xs text-radar-muted mb-1">Currency or unit label</label>
                        <input id="earnings-currency" type="text" maxlength="8" class="${FIELD}" value="NGN" aria-describedby="earnings-currency-help" />
                        <p id="earnings-currency-help" class="text-xs text-radar-muted mt-1">Label only; no exchange-rate lookup.</p>
                    </div>
                    <div>
                        <label for="earnings-upfront" class="block text-xs text-radar-muted mb-1">Up-front fees</label>
                        <input id="earnings-upfront" type="number" min="0" max="1000000000" step="0.01" inputmode="decimal" class="${FIELD}" value="0" />
                    </div>
                    <div>
                        <label for="earnings-other-costs" class="block text-xs text-radar-muted mb-1">Other costs</label>
                        <input id="earnings-other-costs" type="number" min="0" max="1000000000" step="0.01" inputmode="decimal" class="${FIELD}" value="0" aria-describedby="earnings-costs-help" />
                        <p id="earnings-costs-help" class="text-xs text-radar-muted mt-1">For example, data, transport, or withdrawal charges.</p>
                    </div>
                    <div>
<label for="earnings-hours" class="block text-xs text-radar-muted mb-1">Time required (whole hours)</label>
                        <input id="earnings-hours" type="number" min="0" max="100000" step="1" inputmode="numeric" class="${FIELD}" placeholder="e.g., 12" />
                    </div>
                    <div>
                        <label for="earnings-minutes" class="block text-xs text-radar-muted mb-1">Additional minutes</label>
                        <input id="earnings-minutes" type="number" min="0" max="59" step="1" inputmode="numeric" class="${FIELD}" value="0" />
                    </div>
                    <div class="sm:col-span-2">
                        <label for="earnings-target-rate" class="block text-xs text-radar-muted mb-1">Target minimum hourly rate <span class="text-radar-muted">(optional)</span></label>
                        <input id="earnings-target-rate" type="number" min="0" max="1000000000" step="0.01" inputmode="decimal" class="${FIELD}" placeholder="Enter a rate to calculate the payout needed to meet it" />
                    </div>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="earnings-calculate" type="button" class="${BTN_PRIMARY}">Calculate</button>
                    <button id="earnings-clear" type="button" class="${BTN_GHOST}">Clear</button>
                </div>
                <div id="earnings-error" class="hidden text-xs text-red-400" role="alert"></div>
                <section id="earnings-result" class="hidden space-y-3" aria-live="polite">
                    <h2 class="text-sm font-semibold text-radar-text">Estimate from your inputs</h2>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Gross payout</p>
                            <p id="earnings-gross-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Total fees and costs</p>
                            <p id="earnings-costs-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Net after costs</p>
                            <p id="earnings-net-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                            <p id="earnings-net-note" class="text-xs text-radar-muted mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Effective hourly rate</p>
                            <p id="earnings-hourly-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                    </div>
                    <p id="earnings-time-output" class="text-xs text-radar-muted"></p>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Zero-net break-even payout</p>
                            <p id="earnings-breakeven-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                            <p class="text-xs text-radar-muted mt-1">Covers entered costs only; it does not pay for your time.</p>
                        </div>
                        <div id="earnings-target-card" class="hidden rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Payout needed for your target hourly rate</p>
                            <p id="earnings-target-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                    </div>
                    <div class="rounded-md border border-radar-border bg-radar-bg p-3 text-xs text-radar-muted">
                        <p class="font-semibold text-radar-text mb-1">Formulas</p>
                        <p>Net = gross payout − up-front fees − other costs.</p>
                        <p>Effective hourly rate = net ÷ total hours.</p>
                        <p>Zero-net break-even = total costs. Target payout = total costs + target hourly rate × total hours.</p>
                    </div>
                </section>
                <p class="text-xs text-radar-muted">This is arithmetic, not a legitimacy or payment guarantee. A result cannot verify a job, grant, reward, or sender. Check fees and terms independently before paying or sharing sensitive information.</p>
            </div>
        `;

        const amountLimit = 1_000_000_000;
        const hoursLimit = 100_000;
        const grossInput = document.getElementById("earnings-gross");
        const currencyInput = document.getElementById("earnings-currency");
        const upfrontInput = document.getElementById("earnings-upfront");
        const otherCostsInput = document.getElementById("earnings-other-costs");
        const hoursInput = document.getElementById("earnings-hours");
        const minutesInput = document.getElementById("earnings-minutes");
        const targetRateInput = document.getElementById("earnings-target-rate");
        const error = document.getElementById("earnings-error");
        const result = document.getElementById("earnings-result");
        const targetCard = document.getElementById("earnings-target-card");
        const numberFormat = new Intl.NumberFormat("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });

        function readAmount(input, label, required = false, limit = amountLimit) {
            const raw = input.value.trim();
            if (!raw) {
                if (required) throw new Error("Enter the " + label + ".");
                return null;
            }
            const value = Number(raw);
            if (!Number.isFinite(value) || value < 0 || value > limit) {
                throw new Error(label + " must be a number from 0 to " + numberFormat.format(limit) + ".");
            }
            return value;
        }

        function formatMoney(amount, unit) {
            return unit + " " + numberFormat.format(amount);
        }

        function hideMessages() {
            error.textContent = "";
            error.classList.add("hidden");
            result.classList.add("hidden");
        }

        function calculate() {
            hideMessages();
            targetCard.classList.add("hidden");
            try {
                const gross = readAmount(grossInput, "expected gross payout", true);
                const upfront = readAmount(upfrontInput, "up-front fees") || 0;
                const otherCosts = readAmount(otherCostsInput, "other costs") || 0;
                const hours = readAmount(hoursInput, "hours", false, hoursLimit) || 0;
                const minutes = readAmount(minutesInput, "additional minutes", false, 59) || 0;
                const targetRate = readAmount(targetRateInput, "target hourly rate");
                const unit = currencyInput.value.trim().toUpperCase();
                if (!/^[A-Z0-9]{1,8}$/.test(unit)) {
                    throw new Error("Use a short currency or unit label such as NGN, USD, or USDT.");
                }
                if (!Number.isInteger(hours)) {
                    throw new Error("Hours must be a whole number; use the minutes field for partial hours.");
                }
                if (!Number.isInteger(minutes)) {
                    throw new Error("Additional minutes must be a whole number from 0 to 59.");
                }
                const totalHours = hours + minutes / 60;
                if (totalHours <= 0) {
                    throw new Error("Enter a time greater than zero to calculate an hourly rate.");
                }

                currencyInput.value = unit;
                const totalCosts = upfront + otherCosts;
                const net = gross - totalCosts;
                const hourlyRate = net / totalHours;
                document.getElementById("earnings-gross-output").textContent = formatMoney(gross, unit);
                document.getElementById("earnings-costs-output").textContent = formatMoney(totalCosts, unit);
                document.getElementById("earnings-net-output").textContent = formatMoney(net, unit);
                document.getElementById("earnings-net-note").textContent = net < 0
                    ? "Entered costs exceed the payout by " + formatMoney(Math.abs(net), unit) + "."
                    : "Based only on the values you entered.";
                document.getElementById("earnings-hourly-output").textContent = formatMoney(hourlyRate, unit) + " per hour";
                document.getElementById("earnings-time-output").textContent =
                    "Time entered: " + numberFormat.format(hours) + " hours and " + numberFormat.format(minutes) + " minutes (" +
                    numberFormat.format(totalHours) + " hours total).";
                document.getElementById("earnings-breakeven-output").textContent = formatMoney(totalCosts, unit);
                if (targetRate !== null) {
                    document.getElementById("earnings-target-output").textContent =
                        formatMoney(totalCosts + targetRate * totalHours, unit);
                    targetCard.classList.remove("hidden");
                }
                result.classList.remove("hidden");
            } catch (exception) {
                error.textContent = exception.message;
                error.classList.remove("hidden");
            }
        }

        document.getElementById("earnings-calculate").addEventListener("click", calculate);
        [grossInput, currencyInput, upfrontInput, otherCostsInput, hoursInput, minutesInput, targetRateInput]
            .forEach((input) => input.addEventListener("input", hideMessages));
        document.getElementById("earnings-clear").addEventListener("click", () => {
            grossInput.value = "";
            currencyInput.value = "NGN";
            upfrontInput.value = "0";
            otherCostsInput.value = "0";
            hoursInput.value = "";
            minutesInput.value = "0";
            targetRateInput.value = "";
            hideMessages();
            targetCard.classList.add("hidden");
            grossInput.focus();
        });
    }

    // ---------- Tool: Naira Reward Converter ----------
    function renderNairaRewardConverter() {
        root.innerHTML = `
            <div class="space-y-4">
                <p class="text-xs text-radar-muted">Enter a reward amount and the NGN-per-unit rate you choose. No exchange-rate service is contacted; the estimate uses only your rate.</p>
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                        <label for="naira-reward-amount" class="block text-xs text-radar-muted mb-1">Reward amount</label>
                        <input id="naira-reward-amount" type="number" min="0" max="1000000000" step="any" inputmode="decimal" class="${FIELD}" placeholder="e.g., 100" />
                    </div>
                    <div>
                        <label for="naira-reward-unit" class="block text-xs text-radar-muted mb-1">Reward currency or unit</label>
                        <input id="naira-reward-unit" type="text" maxlength="8" class="${FIELD}" value="USD" aria-describedby="naira-reward-unit-help" />
                        <p id="naira-reward-unit-help" class="text-xs text-radar-muted mt-1">For example, USD or USDT. This is a label, not a price lookup.</p>
                    </div>
                    <div>
                        <label for="naira-reward-rate" class="block text-xs text-radar-muted mb-1">Rate: NGN per 1 unit</label>
                        <input id="naira-reward-rate" type="number" min="0" max="1000000" step="any" inputmode="decimal" class="${FIELD}" placeholder="Enter a rate from your chosen source" />
                    </div>
                    <div>
                        <label for="naira-reward-fees" class="block text-xs text-radar-muted mb-1">Additional fees in NGN <span class="text-radar-muted">(optional)</span></label>
                        <input id="naira-reward-fees" type="number" min="0" max="1000000000000000" step="0.01" inputmode="decimal" class="${FIELD}" value="0" />
                    </div>
                </div>
                <div class="flex flex-wrap gap-2">
                    <button id="naira-reward-calculate" type="button" class="${BTN_PRIMARY}">Estimate in Naira</button>
                    <button id="naira-reward-clear" type="button" class="${BTN_GHOST}">Clear</button>
                </div>
                <div id="naira-reward-error" class="hidden text-xs text-red-400" role="alert"></div>
                <section id="naira-reward-result" class="hidden space-y-3" aria-live="polite">
                    <h2 class="text-sm font-semibold text-radar-text">Estimate using your entered rate</h2>
                    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Reward entered</p>
                            <p id="naira-reward-source-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Rate used</p>
                            <p id="naira-reward-rate-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Estimated NGN before fees</p>
                            <p id="naira-reward-gross-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                        </div>
                        <div class="rounded-md border border-radar-border bg-radar-bg p-3">
                            <p class="text-xs text-radar-muted">Estimated NGN after fees</p>
                            <p id="naira-reward-net-output" class="text-sm font-semibold text-radar-text mt-1"></p>
                            <p id="naira-reward-net-note" class="text-xs text-radar-muted mt-1"></p>
                        </div>
                    </div>
                    <div class="rounded-md border border-radar-border bg-radar-bg p-3 text-xs text-radar-muted">
                        <p class="font-semibold text-radar-text mb-1">Formula</p>
                        <p>Before fees = reward amount × your NGN-per-unit rate.</p>
                        <p>After fees = before-fee estimate − additional fees entered in NGN.</p>
                    </div>
                </section>
                <p class="text-xs text-radar-muted">Rates can change and providers may use different rates or fees. This estimate is not a promised payout and does not verify a reward or offer. No live market rate is shown.</p>
            </div>
        `;

        const amountLimit = 1_000_000_000;
        const rateLimit = 1_000_000;
        const feeLimit = 1_000_000_000_000_000;
        const amountInput = document.getElementById("naira-reward-amount");
        const unitInput = document.getElementById("naira-reward-unit");
        const rateInput = document.getElementById("naira-reward-rate");
        const feesInput = document.getElementById("naira-reward-fees");
        const error = document.getElementById("naira-reward-error");
        const result = document.getElementById("naira-reward-result");
        const moneyFormat = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        const sourceFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 });
        const rateFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

        function parseValue(input, label, required, maximum) {
            const raw = input.value.trim();
            if (!raw) {
                if (required) throw new Error("Enter the " + label + ".");
                return 0;
            }
            const value = Number(raw);
            if (!Number.isFinite(value) || value < 0 || value > maximum) {
                throw new Error(label + " must be between 0 and " + maximum.toLocaleString("en-US") + ".");
            }
            return value;
        }

        function hideMessages() {
            error.textContent = "";
            error.classList.add("hidden");
            result.classList.add("hidden");
        }

        function calculate() {
            hideMessages();
            try {
                const amount = parseValue(amountInput, "reward amount", true, amountLimit);
                const rate = parseValue(rateInput, "NGN-per-unit rate", true, rateLimit);
                const fees = parseValue(feesInput, "additional NGN fees", false, feeLimit);
                const unit = unitInput.value.trim().toUpperCase();
                if (!/^[A-Z0-9]{1,8}$/.test(unit)) {
                    throw new Error("Enter a short unit label such as USD, USDT, or USDC.");
                }
                if (rate <= 0) {
                    throw new Error("The NGN-per-unit rate must be greater than zero.");
                }
                const grossNaira = amount * rate;
                if (!Number.isFinite(grossNaira)) {
                    throw new Error("That amount and rate are too large to calculate.");
                }
                const netNaira = grossNaira - fees;
                unitInput.value = unit;
                document.getElementById("naira-reward-source-output").textContent = sourceFormat.format(amount) + " " + unit;
                document.getElementById("naira-reward-rate-output").textContent = "NGN " + rateFormat.format(rate) + " per " + unit;
                document.getElementById("naira-reward-gross-output").textContent = "NGN " + moneyFormat.format(grossNaira);
                document.getElementById("naira-reward-net-output").textContent = "NGN " + moneyFormat.format(netNaira);
                document.getElementById("naira-reward-net-note").textContent = netNaira < 0
                    ? "Entered fees exceed the converted estimate by NGN " + moneyFormat.format(Math.abs(netNaira)) + "."
                    : "Based only on the rate and fees you entered.";
                result.classList.remove("hidden");
            } catch (exception) {
                error.textContent = exception.message;
                error.classList.remove("hidden");
            }
        }

        document.getElementById("naira-reward-calculate").addEventListener("click", calculate);
        [amountInput, unitInput, rateInput, feesInput].forEach((input) => input.addEventListener("input", hideMessages));
        document.getElementById("naira-reward-clear").addEventListener("click", () => {
            amountInput.value = "";
            unitInput.value = "USD";
            rateInput.value = "";
            feesInput.value = "0";
            hideMessages();
            amountInput.focus();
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
        "link-inspector": renderLinkInspector,
        "sensitive-info-scanner": renderSensitiveInfoScanner,
        "deadline-time-zone": renderDeadlineTimeZone,
        "message-offer-analyzer": renderMessageOfferAnalyzer,
        "screenshot-redactor": renderScreenshotRedactor,
        "earnings-net-return-calculator": renderEarningsNetReturnCalculator,
        "naira-reward-converter": renderNairaRewardConverter,
    };

    const fn = RENDERERS[toolId];
    if (fn) fn();
})();
