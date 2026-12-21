
document.addEventListener("DOMContentLoaded", function () {
    const sidebar = document.getElementById("sidebar");
    const toggle = document.getElementById("sidebar-toggle");
    const overlay = document.getElementById("sidebar-overlay");

    if (!sidebar || !toggle || !overlay) {
        return;
    }

    function openSidebar() {
        sidebar.classList.remove("translate-x-full");
        overlay.classList.remove("hidden");
        document.body.classList.add("sidebar-open");
    }

    function closeSidebar() {
        sidebar.classList.add("translate-x-full");
        overlay.classList.add("hidden");
        document.body.classList.remove("sidebar-open");
    }

    toggle.addEventListener("click", function () {
        const isOpen = !sidebar.classList.contains("translate-x-full");

        if (isOpen) {
            closeSidebar();
        } else {
            openSidebar();
        }
    });

    overlay.addEventListener("click", closeSidebar);

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
            closeSidebar();
        }
    });

    window.addEventListener("resize", function () {
        if (window.innerWidth >= 1024) {
            closeSidebar();
        }
    });
});

// Keep the navigation context visible and identify the current destination.
document.addEventListener("DOMContentLoaded", function () {
    const currentPath = window.location.pathname.replace(/\/+$/, "") || "/";
    const links = Array.from(document.querySelectorAll("#sidebar a[href]"));
    let bestMatch = null;
    let bestLength = -1;

    links.forEach(function (link) {
        try {
            const url = new URL(link.href, window.location.origin);
            const path = url.pathname.replace(/\/+$/, "") || "/";
            const exact = path === currentPath;
            const nested = path !== "/" && currentPath.startsWith(path + "/");
            if ((exact || nested) && path.length > bestLength) {
                bestMatch = link;
                bestLength = path.length;
            }
        } catch (error) {
            // Ignore malformed navigation URLs without breaking the sidebar.
        }
    });

    if (bestMatch) {
        bestMatch.classList.add("active");
        const parentGroup = bestMatch.closest("details.sidebar-group");
        if (parentGroup) parentGroup.open = true;
    }
});
