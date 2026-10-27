(() => {
    "use strict";

    const searchInput = document.getElementById("tool-search");
    const resultCount = document.getElementById("tool-result-count");
    const emptyState = document.getElementById("tool-empty");
    const clearSearchButton = document.getElementById("tool-search-clear");
    const clearAllButton = document.getElementById("tool-empty-clear");
    const categoryButtons = Array.from(document.querySelectorAll("[data-tool-category]"));
    const toolCards = Array.from(document.querySelectorAll("[data-tool-card]"));

    if (!searchInput || !resultCount || !emptyState || categoryButtons.length === 0) return;

    let activeCategory = "all";

    const normalize = (value) => String(value || "")
        .normalize("NFKD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase();

    const setCategory = (category) => {
        activeCategory = category;
        categoryButtons.forEach((button) => {
            const selected = button.dataset.toolCategory === activeCategory;
            button.setAttribute("aria-pressed", selected ? "true" : "false");
            button.classList.toggle("border-radar-accent", selected);
            button.classList.toggle("text-radar-accent", selected);
            button.classList.toggle("bg-radar-accent/10", selected);
            button.classList.toggle("border-radar-border", !selected);
            button.classList.toggle("text-radar-muted", !selected);
        });
    };

    const applyFilters = () => {
        const queryTerms = normalize(searchInput.value).trim().split(/\s+/).filter(Boolean);
        let visibleCount = 0;

        toolCards.forEach((card) => {
            const categoryMatches = activeCategory === "all" || card.dataset.category === activeCategory;
            const searchableText = normalize(card.dataset.search);
            const queryMatches = queryTerms.every((term) => searchableText.includes(term));
            const visible = categoryMatches && queryMatches;
            card.hidden = !visible;
            if (visible) visibleCount += 1;
        });

        const categoryLabel = categoryButtons.find(
            (button) => button.dataset.toolCategory === activeCategory
        )?.textContent.trim() || "Tools";
        const hasQuery = queryTerms.length > 0;
        if (hasQuery) {
            resultCount.textContent = `${visibleCount} tool${visibleCount === 1 ? "" : "s"} found`;
        } else if (activeCategory === "all") {
            resultCount.textContent = `All Tools (${visibleCount})`;
        } else {
            resultCount.textContent = `${categoryLabel} (${visibleCount})`;
        }

        emptyState.classList.toggle("hidden", visibleCount !== 0);
        if (clearSearchButton) {
            clearSearchButton.classList.toggle("hidden", searchInput.value.length === 0);
        }
    };

    categoryButtons.forEach((button) => {
        button.addEventListener("click", () => {
            setCategory(button.dataset.toolCategory || "all");
            applyFilters();
        });
    });

    searchInput.addEventListener("input", applyFilters);

    clearSearchButton?.addEventListener("click", () => {
        searchInput.value = "";
        applyFilters();
        searchInput.focus();
    });

    clearAllButton?.addEventListener("click", () => {
        searchInput.value = "";
        setCategory("all");
        applyFilters();
        searchInput.focus();
    });

    applyFilters();
})();
