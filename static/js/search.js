
"use strict";

document.addEventListener("DOMContentLoaded", () => {
    const searchInput = document.getElementById("searchInput");
    const searchType = document.getElementById("searchType");

    if (!searchInput) {
        return;
    }

    const searchForm = searchInput.closest("form");

    if (!searchForm) {
        return;
    }

    // Rechercher une suggestion ou un style.
    const suggestionButtons = document.querySelectorAll("[data-search]");

    suggestionButtons.forEach((button) => {
        button.addEventListener("click", () => {
            const term = button.dataset.search;

            if (!term) {
                return;
            }

            searchInput.value = term;

            // Un nouveau style doit chercher dans toutes les catégories.
            if (searchType) {
                searchType.value = "all";
            }

            searchForm.requestSubmit();
        });
    });

    // Soumission au clavier avec Entrée.
    searchInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            searchForm.requestSubmit();
        }
    });
});
