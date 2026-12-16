(function () {
    'use strict';

    var STORAGE_KEY = 'javal-agro-theme';
    var root = document.documentElement;

    function currentTheme() {
        return root.getAttribute('data-javal-theme') === 'dark' ? 'dark' : 'light';
    }

    function paintTheme(theme, persist) {
        var normalized = theme === 'dark' ? 'dark' : 'light';
        root.setAttribute('data-javal-theme', normalized);
        document.body.setAttribute('data-javal-theme', normalized);
        document.querySelectorAll('[data-javal-theme-value]').forEach(function (button) {
            var active = button.getAttribute('data-javal-theme-value') === normalized;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
        if (persist) {
            try { localStorage.setItem(STORAGE_KEY, normalized); } catch (error) { /* almacenamiento no disponible */ }
        }
    }

    function setupTheme() {
        paintTheme(currentTheme(), false);
        document.querySelectorAll('[data-javal-theme-value]').forEach(function (button) {
            button.addEventListener('click', function () {
                paintTheme(button.getAttribute('data-javal-theme-value'), true);
            });
        });
    }

    function setupNotifications() {
        var toggle = document.getElementById('javal-notification-toggle');
        var panel = document.getElementById('javal-notification-panel');
        if (!toggle || !panel) return;

        function closePanel() {
            panel.hidden = true;
            toggle.classList.remove('is-open');
            toggle.setAttribute('aria-expanded', 'false');
        }

        toggle.addEventListener('click', function (event) {
            event.stopPropagation();
            var willOpen = panel.hidden;
            panel.hidden = !willOpen;
            toggle.classList.toggle('is-open', willOpen);
            toggle.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        });
        panel.addEventListener('click', function (event) { event.stopPropagation(); });
        document.addEventListener('click', closePanel);
        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape') closePanel();
        });
    }

    function setupSubmenus() {
        document.querySelectorAll('#sidebar .nav > li.has-sub').forEach(function (item) {
            var label = item.querySelector(':scope > a > span');
            var submenu = item.querySelector(':scope > .sub-menu');
            if (!submenu) return;
            submenu.setAttribute('data-javal-title', label ? label.textContent.trim() : 'Opciones');
        });

        function decorateFloatingSubmenus() {
            document.querySelectorAll('.float-sub-menu').forEach(function (floatingMenu) {
                if (floatingMenu.getAttribute('data-javal-title')) return;
                var hovered = document.querySelector('#sidebar .nav > li.has-sub:hover');
                var active = document.querySelector('#sidebar .nav > li.has-sub.active');
                var owner = hovered || active;
                var label = owner ? owner.querySelector(':scope > a > span') : null;
                floatingMenu.setAttribute('data-javal-title', label ? label.textContent.trim() : 'Opciones del módulo');
            });
        }

        var observer = new MutationObserver(decorateFloatingSubmenus);
        observer.observe(document.body, { childList: true, subtree: true });
        decorateFloatingSubmenus();
    }

    document.addEventListener('DOMContentLoaded', function () {
        setupTheme();
        setupNotifications();
        setupSubmenus();
    });
})();
