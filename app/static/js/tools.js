(function () {
    const root = document.getElementById("tool-root");
    if (!root) return;

    const toolId = root.dataset.tool;
    if (!toolId) return;

    // ---------- Utilities ----------
    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    // ---------- Tool: Base64 ----------
    function renderBase64() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="b64-in" rows="5" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none font-mono resize-y" placeholder="Type text or Base64..."></textarea>
                </div>
                <div class="flex gap-2">
                    <button id="b64-encode" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Encode</button>
                    <button id="b64-decode" class="border border-radar-border px-4 py-2 rounded-md hover:border-radar-accent text-sm">Decode</button>
                    <button id="b64-copy" class="ml-auto text-radar-muted hover:text-radar-text text-sm px-3 py-2">Copy output</button>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Output</label>
                    <textarea id="b64-out" rows="5" readonly class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono resize-y"></textarea>
                </div>
                <div id="b64-err" class="hidden text-xs text-red-400"></div>
            </div>
        `;

        const input = document.getElementById("b64-in");
        const output = document.getElementById("b64-out");
        const err = document.getElementById("b64-err");

        function clearErr() { err.classList.add("hidden"); err.textContent = ""; }
        function showErr(msg) { err.textContent = msg; err.classList.remove("hidden"); }

        document.getElementById("b64-encode").addEventListener("click", () => {
            clearErr();
            try {
                const bytes = new TextEncoder().encode(input.value);
                let binary = "";
                bytes.forEach((b) => { binary += String.fromCharCode(b); });
                output.value = btoa(binary);
            } catch (e) {
                showErr("Encode failed: " + e.message);
            }
        });

        document.getElementById("b64-decode").addEventListener("click", () => {
            clearErr();
            try {
                const binary = atob(input.value.trim());
                const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
                output.value = new TextDecoder().decode(bytes);
            } catch (e) {
                showErr("Invalid Base64 input.");
            }
        });

        document.getElementById("b64-copy").addEventListener("click", async () => {
            if (!output.value) return;
            try { await navigator.clipboard.writeText(output.value); } catch (_) {}
        });
    }

    // ---------- Tool: URL encoder/decoder ----------
    function renderUrl() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="url-in" rows="5" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none font-mono resize-y" placeholder="https://example.com/?q=hello world"></textarea>
                </div>
                <div class="flex gap-2">
                    <button id="url-encode" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Encode</button>
                    <button id="url-decode" class="border border-radar-border px-4 py-2 rounded-md hover:border-radar-accent text-sm">Decode</button>
                    <button id="url-copy" class="ml-auto text-radar-muted hover:text-radar-text text-sm px-3 py-2">Copy output</button>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Output</label>
                    <textarea id="url-out" rows="5" readonly class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono resize-y"></textarea>
                </div>
                <div id="url-err" class="hidden text-xs text-red-400"></div>
            </div>
        `;

        const input = document.getElementById("url-in");
        const output = document.getElementById("url-out");
        const err = document.getElementById("url-err");

        document.getElementById("url-encode").addEventListener("click", () => {
            err.classList.add("hidden");
            output.value = encodeURIComponent(input.value);
        });

        document.getElementById("url-decode").addEventListener("click", () => {
            err.classList.add("hidden");
            try {
                output.value = decodeURIComponent(input.value);
            } catch (e) {
                err.textContent = "Invalid encoded URL.";
                err.classList.remove("hidden");
            }
        });

        document.getElementById("url-copy").addEventListener("click", async () => {
            if (!output.value) return;
            try { await navigator.clipboard.writeText(output.value); } catch (_) {}
        });
    }

    // ---------- Tool: Hash generator ----------
    function renderHash() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Input</label>
                    <textarea id="hash-in" rows="4" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none font-mono resize-y" placeholder="Type or paste text..."></textarea>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Algorithm</label>
                    <select id="hash-algo" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none">
                        <option value="SHA-1">SHA-1</option>
                        <option value="SHA-256" selected>SHA-256</option>
                        <option value="SHA-512">SHA-512</option>
                    </select>
                </div>
                <button id="hash-go" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Generate hash</button>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Hash</label>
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
            err.classList.add("hidden");
            try {
                const data = new TextEncoder().encode(input.value);
                const buf = await crypto.subtle.digest(algo.value, data);
                const hex = Array.from(new Uint8Array(buf))
                    .map((b) => b.toString(16).padStart(2, "0"))
                    .join("");
                output.value = hex;
            } catch (e) {
                err.textContent = "Hashing failed: " + e.message;
                err.classList.remove("hidden");
            }
        });
    }

    // ---------- Tool: UUID ----------
    function renderUuid() {
        root.innerHTML = `
            <div class="space-y-4">
                <div class="flex gap-3 items-end">
                    <div>
                        <label class="block text-xs text-radar-muted mb-1">How many?</label>
                        <input id="uuid-count" type="number" min="1" max="100" value="1" class="w-24 bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm focus:border-radar-accent outline-none" />
                    </div>
                    <button id="uuid-go" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Generate</button>
                    <button id="uuid-copy" class="ml-auto text-radar-muted hover:text-radar-text text-sm px-3 py-2">Copy all</button>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">UUIDs (v4)</label>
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
        document.getElementById("uuid-copy").addEventListener("click", async () => {
            if (!output.value) return;
            try { await navigator.clipboard.writeText(output.value); } catch (_) {}
        });

        generate();
    }

    // ---------- Tool: Password ----------
    function renderPassword() {
        root.innerHTML = `
            <div class="space-y-4">
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Length: <span id="pw-len-val">20</span></label>
                    <input id="pw-len" type="range" min="8" max="64" value="20" class="w-full" />
                </div>
                <div class="space-y-2 text-sm">
                    <label class="flex items-center gap-2"><input id="pw-upper" type="checkbox" checked class="accent-radar-accent" /> Uppercase (A–Z)</label>
                    <label class="flex items-center gap-2"><input id="pw-lower" type="checkbox" checked class="accent-radar-accent" /> Lowercase (a–z)</label>
                    <label class="flex items-center gap-2"><input id="pw-digits" type="checkbox" checked class="accent-radar-accent" /> Digits (0–9)</label>
                    <label class="flex items-center gap-2"><input id="pw-symbols" type="checkbox" checked class="accent-radar-accent" /> Symbols (!@#$…)</label>
                </div>
                <div class="flex gap-2">
                    <button id="pw-go" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Generate</button>
                    <button id="pw-copy" class="text-radar-muted hover:text-radar-text text-sm px-3 py-2">Copy</button>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Password</label>
                    <input id="pw-out" readonly class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono" />
                </div>
                <div id="pw-err" class="hidden text-xs text-red-400"></div>
            </div>
        `;

        const lenSlider = document.getElementById("pw-len");
        const lenVal = document.getElementById("pw-len-val");
        const out = document.getElementById("pw-out");
        const err = document.getElementById("pw-err");

        lenSlider.addEventListener("input", () => { lenVal.textContent = lenSlider.value; });

        function build() {
            err.classList.add("hidden");
            const length = parseInt(lenSlider.value, 10);
            let alphabet = "";
            if (document.getElementById("pw-upper").checked) alphabet += "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
            if (document.getElementById("pw-lower").checked) alphabet += "abcdefghijklmnopqrstuvwxyz";
            if (document.getElementById("pw-digits").checked) alphabet += "0123456789";
            if (document.getElementById("pw-symbols").checked) alphabet += "!@#$%^&*()-_=+[]{};:,.<>?";

            if (!alphabet) {
                err.textContent = "Select at least one character set.";
                err.classList.remove("hidden");
                out.value = "";
                return;
            }

            const bytes = crypto.getRandomValues(new Uint32Array(length));
            let pw = "";
            for (let i = 0; i < length; i++) pw += alphabet[bytes[i] % alphabet.length];
            out.value = pw;
        }

        document.getElementById("pw-go").addEventListener("click", build);
        document.getElementById("pw-copy").addEventListener("click", async () => {
            if (!out.value) return;
            try { await navigator.clipboard.writeText(out.value); } catch (_) {}
        });

        build();
    }

    // ---------- Tool: Timestamp ----------
    function renderTimestamp() {
        root.innerHTML = `
            <div class="grid md:grid-cols-2 gap-6">
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Unix timestamp (seconds)</label>
                    <input id="ts-unix" type="text" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono focus:border-radar-accent outline-none" placeholder="1700000000" />
                    <button id="ts-unix-go" class="mt-3 bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Convert →</button>
                    <div id="ts-unix-out" class="mt-3 text-sm text-radar-text font-mono break-all"></div>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Date (ISO or any parseable format)</label>
                    <input id="ts-date" type="text" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono focus:border-radar-accent outline-none" placeholder="2025-01-01T12:00:00Z" />
                    <button id="ts-date-go" class="mt-3 bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">← Convert</button>
                    <div id="ts-date-out" class="mt-3 text-sm text-radar-text font-mono break-all"></div>
                </div>
            </div>
            <button id="ts-now" class="mt-6 text-radar-muted hover:text-radar-text text-sm">Use current time</button>
            <div id="ts-err" class="hidden text-xs text-red-400 mt-3"></div>
        `;

        const unixIn = document.getElementById("ts-unix");
        const dateIn = document.getElementById("ts-date");
        const unixOut = document.getElementById("ts-unix-out");
        const dateOut = document.getElementById("ts-date-out");
        const err = document.getElementById("ts-err");

        function clearErr() { err.classList.add("hidden"); err.textContent = ""; }
        function showErr(m) { err.textContent = m; err.classList.remove("hidden"); }

        document.getElementById("ts-unix-go").addEventListener("click", () => {
            clearErr();
            const n = parseInt(unixIn.value, 10);
            if (isNaN(n)) return showErr("Invalid Unix timestamp.");
            const d = new Date(n * 1000);
            unixOut.textContent = `ISO: ${d.toISOString()} · Local: ${d.toString()}`;
        });

        document.getElementById("ts-date-go").addEventListener("click", () => {
            clearErr();
            const d = new Date(dateIn.value);
            if (isNaN(d.getTime())) return showErr("Invalid date.");
            dateOut.textContent = `Unix: ${Math.floor(d.getTime() / 1000)}`;
        });

        document.getElementById("ts-now").addEventListener("click", () => {
            clearErr();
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
                    <label class="block text-xs text-radar-muted mb-1">Pattern</label>
                    <input id="re-pattern" type="text" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono focus:border-radar-accent outline-none" placeholder="\\d+" />
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Flags</label>
                    <div class="flex gap-4 text-sm">
                        <label class="flex items-center gap-2"><input id="re-g" type="checkbox" checked class="accent-radar-accent" /> g (global)</label>
                        <label class="flex items-center gap-2"><input id="re-i" type="checkbox" class="accent-radar-accent" /> i (ignore case)</label>
                        <label class="flex items-center gap-2"><input id="re-m" type="checkbox" class="accent-radar-accent" /> m (multiline)</label>
                    </div>
                </div>
                <div>
                    <label class="block text-xs text-radar-muted mb-1">Test string</label>
                    <textarea id="re-input" rows="5" class="w-full bg-radar-bg border border-radar-border rounded-md px-3 py-2 text-sm font-mono focus:border-radar-accent outline-none resize-y"></textarea>
                </div>
                <button id="re-go" class="bg-radar-accent text-black font-medium px-4 py-2 rounded-md hover:bg-radar-accentSoft text-sm">Test</button>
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

        document.getElementById("re-go").addEventListener("click", () => {
            err.classList.add("hidden");
            out.textContent = "";
            highlight.innerHTML = "";

            let flags = "";
            if (document.getElementById("re-g").checked) flags += "g";
            if (document.getElementById("re-i").checked) flags += "i";
            if (document.getElementById("re-m").checked) flags += "m";

            if (!pattern.value) return;

            let re;
            try {
                re = new RegExp(pattern.value, flags);
            } catch (e) {
                err.textContent = "Invalid regex: " + e.message;
                err.classList.remove("hidden");
                return;
            }

            const text = input.value;
            const matches = [];
            let m;
            if (flags.includes("g")) {
                while ((m = re.exec(text)) !== null) {
                    matches.push({ value: m[0], index: m.index });
                    if (m.index === re.lastIndex) re.lastIndex++;
                }
            } else {
                m = re.exec(text);
                if (m) matches.push({ value: m[0], index: m.index });
            }

            if (matches.length === 0) {
                out.textContent = "No matches.";
                highlight.textContent = text;
                return;
            }

            out.textContent = matches.map((m, i) =>
                `[${i}] "${m.value}" at index ${m.index}`
            ).join("\n");

            let result = "";
            let last = 0;
            matches.forEach((m) => {
                result += escapeHtml(text.slice(last, m.index));
                result += `<mark class="bg-radar-accent/30 text-radar-text rounded px-0.5">${escapeHtml(m.value)}</mark>`;
                last = m.index + m.value.length;
            });
            result += escapeHtml(text.slice(last));
            highlight.innerHTML = result;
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