/*
 * Regex matching worker.
 *
 * Runs user-supplied patterns off the main thread so a pattern with
 * catastrophic backtracking cannot freeze the tab. The page terminates this
 * worker if it does not answer within its timeout, which is the only reliable
 * way to stop a runaway JS regex.
 */

self.onmessage = function (event) {
    const data = event.data || {};
    const pattern = data.pattern;
    const flags = data.flags || "";
    const text = data.text == null ? "" : String(data.text);
    const limit = data.limit || 2000;

    let re;
    try {
        re = new RegExp(pattern, flags);
    } catch (err) {
        self.postMessage({ error: "Invalid regex: " + err.message });
        return;
    }

    const matches = [];
    let truncated = false;

    try {
        if (flags.indexOf("g") !== -1) {
            let m;
            while ((m = re.exec(text)) !== null) {
                matches.push({ value: m[0], index: m.index });
                // A zero-width match never advances lastIndex on its own.
                if (m[0] === "") re.lastIndex++;
                if (matches.length >= limit) {
                    truncated = true;
                    break;
                }
            }
        } else {
            const m = re.exec(text);
            if (m) matches.push({ value: m[0], index: m.index });
        }
    } catch (err) {
        self.postMessage({ error: "Matching failed: " + err.message });
        return;
    }

    self.postMessage({ matches: matches, truncated: truncated });
};
