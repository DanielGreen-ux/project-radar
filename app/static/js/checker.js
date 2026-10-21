(function () {
    const form = document.getElementById("checker-form");
    const input = document.getElementById("checker-input");
    const submitBtn = document.getElementById("checker-submit");
    const loadingEl = document.getElementById("checker-loading");
    const errorEl = document.getElementById("checker-error");
    const resultsEl = document.getElementById("checker-results");
    const infoPanel = document.getElementById("checker-info-panels");

    if (!form) return;

    function escapeHtml(str) {
        if (str === null || str === undefined) return "";
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function formatDate(iso) {
        if (!iso) return "";
        try {
            const d = new Date(iso);
            return d.toLocaleString("en-NG", {
                month: "short",
                day: "numeric",
                year: "numeric",
                hour: "numeric",
                minute: "2-digit",
            });
        } catch {
            return "";
        }
    }

    function humanAge(days) {
        if (days == null) return null;
        if (days < 1) return "less than a day";
        if (days < 30) return `${days} day${days === 1 ? "" : "s"}`;
        if (days < 365) {
            const months = Math.round(days / 30);
            return `about ${months} month${months === 1 ? "" : "s"}`;
        }
        const years = Math.round(days / 365);
        return `about ${years} year${years === 1 ? "" : "s"}`;
    }

    function formatShortDate(date) {
        try {
            return date.toLocaleDateString("en-NG", { month: "short", day: "numeric" });
        } catch {
            return "";
        }
    }

    function checkRow(label, valueHtml, status) {
        const color = status === "ok" ? "text-radar-text"
                    : status === "warn" ? "text-yellow-400"
                    : "text-radar-muted";
        return `
            <div class="flex justify-between items-start gap-4 py-2 border-b border-radar-border/50 last:border-b-0 text-xs">
                <span class="text-radar-muted shrink-0">${escapeHtml(label)}</span>
                <span class="${color} text-right break-all">${valueHtml}</span>
            </div>
        `;
    }

    function renderResult(data) {
        const net = data.network || {};
        const domain = data.domain || {};
        const content = data.content || {};
        const sigs = data.signals || [];

        // Count actual risk indicators (excluding informational signals)
        const indicatorCount = sigs.filter(s =>
            !["blocked_url", "site_unreachable"].includes(s.code) && s.weight > 0
        ).length;

        // Partial failure detection
        const checksRun = [
            net.status_code != null,
            domain.ip_address != null,
            domain.age_days != null,
            content.title != null,
        ].filter(Boolean).length;
        const partialFailure = checksRun > 0 && checksRun < 4 && net.error != null;

        // Determine honest heading
        let heading;
        if (sigs.some(s => s.code === "blocked_url")) {
            heading = "Analysis blocked";
        } else if (sigs.some(s => s.code === "site_unreachable") && !partialFailure) {
            heading = "Site could not be reached";
        } else if (partialFailure) {
            heading = "Could not complete all checks";
        } else if (indicatorCount === 0) {
            heading = "0 risk indicators detected";
        } else {
            heading = `${indicatorCount} risk indicator${indicatorCount === 1 ? "" : "s"} detected`;
        }

        const checkedAt = data.analyzed_at ? formatDate(data.analyzed_at) : "";
        const checkedLabel = data.duration_ms != null
            ? `Checked just now · ${checkedAt}`
            : checkedAt;

        const checks = [];

        checks.push(checkRow(
            "HTTPS",
            net.https_available ? "Yes" : (net.error ? "could not check" : "No"),
            net.https_available ? "ok" : (net.error ? "unknown" : "warn")
        ));

        const redirectSummary = net.redirect_summary || null;
        let redirectText = "could not check";
        if (!net.error) {
            if (redirectSummary) {
                redirectText = redirectSummary.text;
            } else {
                const redirectCount = (net.redirect_chain || []).length - 1;
                redirectText = redirectCount === 0 ? "none" : `${redirectCount}`;
            }
        }
        checks.push(checkRow(
            "Redirects",
            escapeHtml(redirectText),
            net.error ? "unknown" : "ok"
        ));

        checks.push(checkRow(
            "HTTP status",
            net.status_code != null ? String(net.status_code) : "could not check",
            net.status_code != null && net.status_code < 400 ? "ok" : "unknown"
        ));

        checks.push(checkRow(
            "Server",
            net.server ? escapeHtml(net.server) : "not disclosed",
            net.server ? "ok" : "unknown"
        ));

        checks.push(checkRow(
            "IP address",
            domain.ip_address ? `<span class="font-mono">${escapeHtml(domain.ip_address)}</span>` : "could not check",
            domain.ip_address ? "ok" : "unknown"
        ));

        const ageLabel = domain.age_days != null
            ? `${humanAge(domain.age_days)} (registered ${new Date(domain.registered_at).getFullYear()})`
            : "could not check";
        checks.push(checkRow("Domain age", ageLabel, domain.age_days != null ? "ok" : "unknown"));

        checks.push(checkRow(
            "Registrar",
            domain.registrar ? escapeHtml(domain.registrar) : "could not check",
            domain.registrar ? "ok" : "unknown"
        ));

        // Certificate — show expiry date, not just days
        let certLabel = "could not check";
        let certStatus = "unknown";
        if (domain.cert_issuer) {
            certStatus = "ok";
            const parts = [escapeHtml(domain.cert_issuer)];
            if (domain.cert_valid_days != null) {
                const expires = new Date();
                expires.setDate(expires.getDate() + domain.cert_valid_days);
                parts.push(`expires ${formatShortDate(expires)}`);
            }
            certLabel = parts.join(" · ");
        }
        checks.push(checkRow("Certificate", certLabel, certStatus));

        checks.push(checkRow(
            "Page title",
            content.title ? escapeHtml(content.title) : "not found",
            content.title ? "ok" : "unknown"
        ));

        checks.push(checkRow(
            "Last modified",
            content.last_modified ? escapeHtml(content.last_modified) : "not disclosed",
            content.last_modified ? "ok" : "unknown"
        ));

        checks.push(checkRow(
            "Payment language",
            content.has_payment_keywords ? "detected" : "none found",
            content.has_payment_keywords ? "warn" : "ok"
        ));

        const techs = content.technologies || [];
        checks.push(checkRow(
            "Technologies",
            techs.length ? techs.map(t => `<span class="text-xs px-2 py-0.5 rounded-full bg-radar-accent/10 border border-radar-accent/30 text-radar-accent">${escapeHtml(t)}</span>`).join(" ") : "none found in the page source",
            "ok"
        ));

        const socials = Object.entries(content.social_links || {});
        checks.push(checkRow(
            "Public links",
            socials.length ? socials.map(([p, u]) => `<a href="https://${escapeHtml(u)}" target="_blank" rel="noopener noreferrer nofollow" class="text-radar-accent hover:underline">${escapeHtml(p)}</a>`).join(" · ") : "none found in the page source",
            "ok"
        ));

        let signalsSection = "";
        if (sigs.length > 0) {
            const signalsHtml = sigs.map((s) => {
                const isBlocked = s.code === "blocked_url";
                const isUnreachable = s.code === "site_unreachable";
                const color = isBlocked || isUnreachable ? "text-radar-muted"
                            : s.severity === "high" ? "text-yellow-400"
                            : s.severity === "medium" ? "text-yellow-400"
                            : s.severity === "low" ? "text-blue-400"
                            : "text-radar-muted";
                return `
                    <div class="flex items-start gap-2 py-2 text-xs">
                        <span class="${color} mt-0.5 shrink-0">●</span>
                        <div class="flex-1 min-w-0">
                            <div class="text-radar-text">${escapeHtml(s.label)}</div>
                            ${s.detail ? `<div class="text-radar-muted mt-0.5">${escapeHtml(s.detail)}</div>` : ""}
                        </div>
                    </div>
                `;
            }).join("");
            signalsSection = `
                <div class="mb-6 border-b border-radar-border pb-4">
                    ${signalsHtml}
                </div>
            `;
        }

        resultsEl.innerHTML = `
            <div class="border border-radar-border rounded-lg p-6 bg-radar-panel">
                <div class="flex flex-col md:flex-row md:items-start md:justify-between gap-3 mb-6">
                    <div class="min-w-0 flex-1">
                        <div class="text-xs text-radar-muted mb-1">Analyzed URL</div>
                        <div class="text-sm text-radar-text break-all font-mono">${escapeHtml(data.target_url)}</div>
                    </div>
                    <div class="text-xs text-radar-muted md:text-right shrink-0">
                        ${escapeHtml(checkedLabel)}
                    </div>
                </div>

                <h2 class="text-lg font-semibold text-radar-text mb-4">${escapeHtml(heading)}</h2>

                ${signalsSection}

                <div class="mb-6">
                    <h3 class="text-sm font-semibold mb-2">Checks run</h3>
                    <div>${checks.join("")}</div>
                </div>

                <div class="mb-4 rounded-md border border-radar-border bg-radar-bg/40 p-4 text-sm text-radar-text">
                    ${escapeHtml(data.assessment)}
                </div>

                <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-3 pt-4 border-t border-radar-border">
                    <p class="text-xs text-radar-muted">
                        Automated analysis cannot guarantee legitimacy. Verify independently before participating.
                    </p>
                    <button type="button" id="checker-reset"
                            class="text-xs px-3 py-1.5 rounded-md border border-radar-border text-radar-muted hover:text-radar-text hover:border-radar-accent transition whitespace-nowrap">
                        Check another URL
                    </button>
                </div>
            </div>
        `;

        resultsEl.classList.remove("hidden");
        if (infoPanel) infoPanel.classList.add("hidden");

        document.getElementById("checker-reset").addEventListener("click", () => {
            resultsEl.classList.add("hidden");
            resultsEl.innerHTML = "";
            input.value = "";
            if (infoPanel) infoPanel.classList.remove("hidden");
            input.focus();
            window.scrollTo({ top: 0, behavior: "smooth" });
        });
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const url = input.value.trim();
        if (!url) return;

        errorEl.classList.add("hidden");
        resultsEl.classList.add("hidden");
        resultsEl.innerHTML = "";
        loadingEl.classList.remove("hidden");
        submitBtn.disabled = true;
        submitBtn.innerHTML = "Analyzing...";

        try {
            const response = await fetch("/api/checker", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ url }),
            });

            let data;
            try {
                data = await response.json();
            } catch {
                data = {};
            }

            if (response.status === 429) {
                errorEl.textContent = "Too many checks. Please try again in a minute.";
                errorEl.classList.remove("hidden");
                return;
            }

            if (!response.ok) {
                throw new Error(data.detail || "Analysis failed");
            }

            renderResult(data);
        } catch (err) {
            errorEl.textContent = err.message || "Something went wrong. Please try again.";
            errorEl.classList.remove("hidden");
        } finally {
            loadingEl.classList.add("hidden");
            submitBtn.disabled = false;
            submitBtn.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" class="w-4 h-4" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg> Analyze`;
        }
    });

    document.querySelectorAll(".sample-url").forEach((btn) => {
        btn.addEventListener("click", () => {
            input.value = btn.dataset.url;
            input.focus();
        });
    });
})();