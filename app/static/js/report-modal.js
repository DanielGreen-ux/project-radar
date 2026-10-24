(function () {
    const modal = document.getElementById("report-modal");
    if (!modal) return;

    const openBtn = document.getElementById("open-report-modal");
    const closeBtn = document.getElementById("close-report-modal");
    const cancelBtn = document.getElementById("cancel-report");
    const form = document.getElementById("report-form");
    const submitBtn = document.getElementById("submit-report");
    const errorEl = document.getElementById("report-error");
    const successEl = document.getElementById("report-success");

    function openModal() {
        modal.classList.remove("hidden");
        errorEl.classList.add("hidden");
        successEl.classList.add("hidden");
        form.reset();
        // Focus the report type select
        setTimeout(() => {
            const select = form.querySelector("select[name='report_type']");
            if (select) select.focus();
        }, 50);
    }

    function closeModal() {
        modal.classList.add("hidden");
    }

    openBtn.addEventListener("click", openModal);
    closeBtn.addEventListener("click", closeModal);
    cancelBtn.addEventListener("click", closeModal);

    // Close on backdrop click
    modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
    });

    // Close on Escape
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !modal.classList.contains("hidden")) {
            closeModal();
        }
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();

        errorEl.classList.add("hidden");
        successEl.classList.add("hidden");
        submitBtn.disabled = true;
        submitBtn.textContent = "Submitting...";

        const formData = new FormData(form);
        const payload = {
            opportunity_id: parseInt(formData.get("opportunity_id"), 10),
            report_type: formData.get("report_type"),
            body: formData.get("body"),
            website: formData.get("website") || "",
        };

        try {
            const response = await fetch("/api/reports", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')?.content || "" },
                body: JSON.stringify(payload),
            });

            const data = await response.json();

            if (!response.ok) {
                const msg = typeof data.detail === "string"
                    ? data.detail
                    : "Please check your inputs and try again.";
                throw new Error(msg);
            }

            successEl.textContent = data.message || "Thanks. Your report will appear once reviewed.";
            successEl.classList.remove("hidden");

            // Hide the form fields after success (keep the success message)
            form.querySelectorAll("select, textarea, input:not([type='hidden'])").forEach((el) => {
                el.disabled = true;
            });
            submitBtn.classList.add("hidden");
            cancelBtn.textContent = "Close";
            cancelBtn.classList.remove("text-radar-muted");
            cancelBtn.classList.add("text-radar-accent");
        } catch (err) {
            errorEl.textContent = err.message || "Something went wrong. Please try again.";
            errorEl.classList.remove("hidden");
            submitBtn.disabled = false;
            submitBtn.textContent = "Submit report";
        }
    });

    // Re-enable form fields when modal reopens (after a previous success)
    openBtn.addEventListener("click", () => {
        form.querySelectorAll("select, textarea, input:not([type='hidden'])").forEach((el) => {
            el.disabled = false;
        });
        submitBtn.classList.remove("hidden");
        submitBtn.disabled = false;
        submitBtn.textContent = "Submit report";
        cancelBtn.textContent = "Cancel";
        cancelBtn.classList.add("text-radar-muted");
        cancelBtn.classList.remove("text-radar-accent");
    });
})();