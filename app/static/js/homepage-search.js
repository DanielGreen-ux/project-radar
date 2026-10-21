(function () {
    const form = document.querySelector('form[action="/opportunities"][method="get"]');
    if (!form) return;

    const input = form.querySelector('input[name="q"]');
    if (!input) return;

    // Heuristic: does this look like a URL?
    function looksLikeUrl(value) {
        const v = value.trim();
        if (!v) return false;
        if (v.includes(" ")) return false;                    // URLs don't have spaces
        if (v.startsWith("http://")) return true;
        if (v.startsWith("https://")) return true;
        // Has a dot and a plausible TLD, no protocol
        if (/^[a-z0-9.-]+\.[a-z]{2,}(\/.*)?$/i.test(v)) return true;
        return false;
    }

    form.addEventListener("submit", (e) => {
        const raw = input.value.trim();
        if (!looksLikeUrl(raw)) return;  // let it submit to /opportunities as normal

        e.preventDefault();
        let target = raw;
        if (!/^https?:\/\//i.test(target)) {
            target = "https://" + target;
        }
        window.location.href = "/checker?url=" + encodeURIComponent(target);
    });
})();