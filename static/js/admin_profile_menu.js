(function () {
    "use strict";

    const menu = document.querySelector("[data-admin-profile-menu]");
    if (!menu) return;

    const button = menu.querySelector("[data-admin-profile-menu-button]");
    const panel = menu.querySelector("[data-admin-profile-menu-panel]");
    if (!button || !panel) return;

    function closeMenu() {
        panel.hidden = true;
        button.setAttribute("aria-expanded", "false");
    }

    button.addEventListener("click", () => {
        const isOpen = !panel.hidden;
        panel.hidden = isOpen;
        button.setAttribute("aria-expanded", String(!isOpen));
    });

    document.addEventListener("click", (event) => {
        if (!menu.contains(event.target)) closeMenu();
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") closeMenu();
    });
}());
