/* Suggestions de mentions pour les publications et les commentaires du fil. */
(function () {
    "use strict";

    const feed = document.querySelector(".feed-page[data-mention-url]");
    if (!feed) return;

    const endpoint = feed.dataset.mentionUrl;
    const inputs = feed.querySelectorAll(
        ".create-input, .comment-composer input[name='contenu']"
    );
    let activeMenu = null;
    let requestController = null;

    function closeMenu() {
        if (activeMenu) activeMenu.remove();
        activeMenu = null;
    }

    function mentionAtCursor(input) {
        const cursor = input.selectionStart;
        const beforeCursor = input.value.slice(0, cursor);
        const match = /(?:^|\s)@([A-Za-z0-9_.-]{1,50})$/.exec(beforeCursor);

        if (!match) return null;

        return {
            query: match[1],
            start: cursor - match[0].length + (match[0].startsWith(" ") ? 1 : 0),
            end: cursor,
        };
    }

    function insertMention(input, mention, user) {
        input.setRangeText(`@${user.pseudo} `, mention.start, mention.end, "end");
        input.dispatchEvent(new Event("input", {bubbles: true}));
        input.focus();
        closeMenu();
    }

    function showMenu(input, mention, users) {
        closeMenu();
        if (!users.length) return;

        const container = input.closest(".comment-composer, .create-input-wrap");
        if (!container) return;

        const menu = document.createElement("div");
        menu.className = "mention-suggestions";
        menu.setAttribute("role", "listbox");

        users.forEach((user) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "mention-suggestion";
            button.setAttribute("role", "option");

            const image = document.createElement("img");
            image.src = user.avatar;
            image.alt = "";

            const identity = document.createElement("span");
            const pseudo = document.createElement("strong");
            pseudo.textContent = `@${user.pseudo}`;
            const name = document.createElement("small");
            name.textContent = user.name;
            identity.append(pseudo, name);
            button.append(image, identity);

            button.addEventListener("mousedown", (event) => {
                event.preventDefault();
                insertMention(input, mention, user);
            });
            menu.append(button);
        });

        container.append(menu);
        activeMenu = menu;
    }

    async function updateSuggestions(input) {
        const mention = mentionAtCursor(input);
        if (!mention) {
            closeMenu();
            return;
        }

        if (requestController) requestController.abort();
        requestController = new AbortController();

        try {
            const response = await fetch(
                `${endpoint}?q=${encodeURIComponent(mention.query)}`,
                {credentials: "same-origin", signal: requestController.signal}
            );
            if (!response.ok) return;

            const data = await response.json();
            if (mentionAtCursor(input)?.query === mention.query) {
                showMenu(input, mention, data.users || []);
            }
        } catch (error) {
            if (error.name !== "AbortError") closeMenu();
        }
    }

    inputs.forEach((input) => {
        input.addEventListener("input", () => updateSuggestions(input));
        input.addEventListener("blur", () => {
            window.setTimeout(closeMenu, 120);
        });
        input.addEventListener("keydown", (event) => {
            if (event.key === "Escape") closeMenu();
        });
    });

    document.addEventListener("click", (event) => {
        if (!event.target.closest(".mention-suggestions")) closeMenu();
    });
}());
