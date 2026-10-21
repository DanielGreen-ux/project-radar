(function () {
    function init() {
        const tabs = document.querySelectorAll('[data-tab]');
        const panels = document.querySelectorAll('[data-panel]');
        if (tabs.length === 0 || panels.length === 0) return;

        const validNames = Array.from(panels).map((p) => p.dataset.panel);

        function activate(name) {
            tabs.forEach((t) => {
                const active = t.dataset.tab === name;
                t.classList.toggle('border-radar-accent', active);
                t.classList.toggle('text-radar-accent', active);
                t.classList.toggle('border-transparent', !active);
                t.classList.toggle('text-radar-muted', !active);
                t.setAttribute('aria-selected', active ? 'true' : 'false');
                t.setAttribute('tabindex', active ? '0' : '-1');
            });
            panels.forEach((p) => {
                p.classList.toggle('hidden', p.dataset.panel !== name);
            });
        }

        tabs.forEach((t) => {
            t.addEventListener('click', (e) => {
                e.preventDefault();
                const name = t.dataset.tab;
                if (!validNames.includes(name)) return;
                history.replaceState(null, '', '#' + name);
                activate(name);
            });
            t.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    t.click();
                }
            });
        });

        const initial = (window.location.hash || '#overview').slice(1);
        activate(validNames.includes(initial) ? initial : 'overview');

        window.addEventListener('hashchange', () => {
            const name = (window.location.hash || '#overview').slice(1);
            if (validNames.includes(name)) activate(name);
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();