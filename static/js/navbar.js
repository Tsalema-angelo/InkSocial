
/* =========================================
   INKSOCIAL — NAVBAR MOBILE
========================================= */

document.addEventListener("DOMContentLoaded", () => {
    const navContainer = document.querySelector(
        ".topbar .nav-container"
    );

    const toggleButton = document.querySelector(
        ".topbar .nav-toggle"
    );

    const navigation = document.querySelector(
        "#main-navigation"
    );

    if (!navContainer || !toggleButton || !navigation) {
        return;
    }

    const icon = toggleButton.querySelector("i");

    function closeMenu() {
        navContainer.classList.remove("is-open");

        toggleButton.setAttribute("aria-expanded", "false");
        toggleButton.setAttribute("aria-label", "Ouvrir le menu");

        if (icon) {
            icon.classList.remove("fa-xmark");
            icon.classList.add("fa-bars");
        }
    }

    function openMenu() {
        navContainer.classList.add("is-open");

        toggleButton.setAttribute("aria-expanded", "true");
        toggleButton.setAttribute("aria-label", "Fermer le menu");

        if (icon) {
            icon.classList.remove("fa-bars");
            icon.classList.add("fa-xmark");
        }
    }

    toggleButton.addEventListener("click", () => {
        const isOpen =
            navContainer.classList.contains("is-open");

        if (isOpen) {
            closeMenu();
        } else {
            openMenu();
        }
    });

    // Fermer après avoir cliqué sur un lien.
    navigation.querySelectorAll("a").forEach((link) => {
        link.addEventListener("click", closeMenu);
    });

    // Fermer avec la touche Échap.
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            closeMenu();
            toggleButton.focus();
        }
    });

    // Réinitialiser le menu au retour sur grand écran.
    window.matchMedia("(min-width: 1101px)")
        .addEventListener("change", (event) => {
            if (event.matches) {
                closeMenu();
            }
        });
});

