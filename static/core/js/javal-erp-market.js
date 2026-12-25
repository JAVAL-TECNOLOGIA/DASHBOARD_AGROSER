(function () {
    'use strict';
    var body = document.body;
    var root = document.documentElement;
    var sidebar = document.getElementById('sidebar');
    var overlay = document.getElementById('javal-sidebar-overlay');
    var mobileMenu = document.getElementById('javal-mobile-menu');
    var mobileMore = document.getElementById('javal-mobile-more');
    var collapse = document.getElementById('javal-sidebar-collapse');
    var search = document.getElementById('javal-market-search');
    var themeToggle = document.getElementById('javal-theme-toggle');

    function setMobileMenu(open) {
        body.classList.toggle('javal-mobile-sidebar-open', open);
        if (mobileMenu) mobileMenu.setAttribute('aria-expanded', open ? 'true' : 'false');
    }

    [mobileMenu, mobileMore].forEach(function (button) {
        if (button) button.addEventListener('click', function () { setMobileMenu(!body.classList.contains('javal-mobile-sidebar-open')); });
    });
    if (overlay) overlay.addEventListener('click', function () { setMobileMenu(false); });
    if (sidebar) sidebar.addEventListener('click', function (event) {
        if (window.innerWidth < 768 && event.target.closest('a')) setMobileMenu(false);
    });

    function closeOtherSubmenus(activeItem) {
        if (!sidebar) return;
        sidebar.querySelectorAll('.javal-sidebar-nav li.has-sub.open').forEach(function (other) {
            if (other === activeItem) return;
            other.classList.remove('open');
            var otherToggle = other.querySelector('.javal-sub-toggle');
            if (otherToggle) otherToggle.setAttribute('aria-expanded', 'false');
        });
    }

    document.querySelectorAll('.javal-sub-toggle').forEach(function (button) {
        button.addEventListener('click', function () {
            var item = button.closest('.has-sub');
            if (!item) return;
            if (body.classList.contains('javal-sidebar-collapsed') && window.innerWidth >= 768) {
                body.classList.remove('javal-sidebar-collapsed');
                try { localStorage.setItem('javal-sidebar-collapsed-v2', '0'); } catch (error) {}
                syncSidebarCollapseControl();
                closeOtherSubmenus(item);
                item.classList.add('open');
                button.setAttribute('aria-expanded', 'true');
                return;
            }
            var willOpen = !item.classList.contains('open');
            closeOtherSubmenus(willOpen ? item : null);
            item.classList.toggle('open', willOpen);
            button.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        });
    });

    function syncSidebarCollapseControl() {
        if (!collapse) return;
        var isCollapsed = body.classList.contains('javal-sidebar-collapsed');
        var label = isCollapsed ? 'Expandir menú' : 'Contraer menú';
        var icon = collapse.querySelector('i');
        if (icon) icon.className = isCollapsed ? 'fa fa-angle-double-right' : 'fa fa-angle-double-left';
        collapse.setAttribute('aria-label', label);
        collapse.setAttribute('title', label);
        collapse.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');
        var text = collapse.querySelector('span');
        if (text) text.textContent = label;
    }
    if (collapse) collapse.addEventListener('click', function () {
        body.classList.toggle('javal-sidebar-collapsed');
        try { localStorage.setItem('javal-sidebar-collapsed-v2', body.classList.contains('javal-sidebar-collapsed') ? '1' : '0'); } catch (error) {}
        syncSidebarCollapseControl();
    });
    try { if (localStorage.getItem('javal-sidebar-collapsed-v2') === '1' && window.innerWidth >= 1100) body.classList.add('javal-sidebar-collapsed'); } catch (error) {}
    syncSidebarCollapseControl();

    function updateThemeIcon() {
        if (!themeToggle) return;
        var dark = root.getAttribute('data-javal-theme') === 'dark';
        themeToggle.innerHTML = dark ? '<i class="fa fa-moon"></i>' : '<i class="fa fa-sun"></i>';
    }
    if (themeToggle) themeToggle.addEventListener('click', function () {
        var next = root.getAttribute('data-javal-theme') === 'dark' ? 'light' : 'dark';
        root.setAttribute('data-javal-theme', next);
        try { localStorage.setItem('javal-market-theme', next); } catch (error) {}
        updateThemeIcon();
    });
    updateThemeIcon();

    function filterMenu() {
        if (!search || !sidebar) return;
        var query = search.value.trim().toLocaleLowerCase('es');
        var visible = 0;
        sidebar.querySelectorAll('.javal-sidebar-nav>ul>li').forEach(function (item) {
            var matches = !query || item.textContent.toLocaleLowerCase('es').indexOf(query) !== -1;
            item.style.display = matches ? '' : 'none';
            if (matches) visible += 1;
            if (item.classList.contains('has-sub')) {
                var toggle = item.querySelector('.javal-sub-toggle');
                if (query && matches) {
                    item.classList.add('open');
                    if (toggle) toggle.setAttribute('aria-expanded', 'true');
                } else if (!query) {
                    var shouldStayOpen = item.classList.contains('active');
                    item.classList.toggle('open', shouldStayOpen);
                    if (toggle) toggle.setAttribute('aria-expanded', shouldStayOpen ? 'true' : 'false');
                }
            }
        });
        var empty = sidebar.querySelector('.javal-menu-empty');
        if (empty) empty.toggleAttribute('hidden', !query || visible > 0);
    }
    if (search) {
        search.addEventListener('input', filterMenu);
        search.addEventListener('keydown', function (event) { if (event.key === 'Escape') { search.value = '';filterMenu();search.blur(); } });
    }
    document.addEventListener('keydown', function (event) {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && search) { event.preventDefault();search.focus(); }
        if (event.key === 'Escape') setMobileMenu(false);
    });

    window.addEventListener('resize', function () { if (window.innerWidth >= 768) setMobileMenu(false); });
})();
