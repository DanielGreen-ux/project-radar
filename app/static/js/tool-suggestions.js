(function () {
    const modal = document.getElementById("suggest-modal");
    if (!modal) return;

    const openBtn = document.getElementById("open-suggest-modal");
    const closeBtn = document.getElementById("close-suggest-modal");
    const cancelBtn = document.getElementById("cancel-suggest");
    const form = document.getElementById("suggest-form");
    const submitBtn = document.getElementById("submit-suggest");
    const errorEl = document.getElementById("suggest-error");
    const successEl = document.getElementById("suggest-success");

    function openModal() {
        modal.classList.remove("hidden");
        errorEl.classList.add("hidden");
        successEl.classList.add("hidden");
        form.reset();
        setTimeout(() => {
            const first = form.querySelector("input[name='tool_name']");
            if (first) first.focus();
        }, 50);
    }

    function closeModal() {
        modal.classList.add("hidden");
    }

    openBtn.addEventListener("click", openModal);
    closeBtn.addEventListener("click", closeModal);
    cancelBtn.addEventListener("click", closeModal);

    modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
    });

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !modal.classList.contains("hidden")) closeModal();
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        errorEl.classList.add("hidden");
        successEl.classList.add("hidden");
        submitBtn.disabled = true;
        submitBtn.textContent = "Submitting...";

        const fd = new FormData(form);
        const payload = {
            tool_name: fd.get("tool_name") || null,
            category: fd.get("category") || "other",
            description: fd.get("description") || "",
            reason: fd.get("reason") || null,
            reference_url: fd.get("reference_url") || null,
            email: fd.get("email") || null,
            website: fd.get("website") || "",
        };

        try {
            const response = await fetch("/api/tool-suggestions", {
                method: "POST",
                headers: { "Content-Type": "application/json", "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')?.content || "" },
                body: JSON.stringify(payload),
            });

            let data;
            try { data = await response.json(); } catch { data = {}; }

            if (response.status === 429) {
                errorEl.textContent = "You've submitted several suggestions recently. Please try again later.";
                errorEl.classList.remove("hidden");
                return;
            }

            if (!response.ok) {
                throw new Error(data.detail || "Submission failed.");
            }

            successEl.textContent = data.message || "Suggestion received. Thank you.";
            successEl.classList.remove("hidden");
            form.querySelectorAll("input, textarea, select").forEach((el) => {
                el.disabled = true;
            });
            submitBtn.classList.add("hidden");
            cancelBtn.textContent = "Close";
        } catch (err) {
            errorEl.textContent = err.message || "Something went wrong. Please try again.";
            errorEl.classList.remove("hidden");
        } finally {
            submitBtn.disabled = false;
            submitBtn.textContent = "Send suggestion";
        }
    });

    // Re-enable the form when it is opened again after a successful suggestion.
    openBtn.addEventListener("click", () => {
        form.querySelectorAll("input, textarea, select").forEach((el) => {
            el.disabled = false;
        });
        submitBtn.classList.remove("hidden");
        submitBtn.disabled = false;
        submitBtn.textContent = "Send suggestion";
        cancelBtn.textContent = "Cancel";
    });
})();