/* Conversation en direct : envoi, images, réception Socket.IO et repli HTTP. */
document.addEventListener("DOMContentLoaded", () => {
    const container = document.querySelector("[data-message-conversation]");
    const form = document.querySelector(".messages-composer");
    const input = document.getElementById("message-input");
    const imageInput = document.getElementById("message-image");
    const imagePreview = document.getElementById("message-image-preview");

    if (!container) return;

    const conversationId = Number(container.dataset.messageConversation) || null;
    const currentUserId = Number(container.dataset.currentUser);
    const conversationIds = JSON.parse(container.dataset.messageConversations || "[]");
    const conversationUrl = container.dataset.realtimeConversationUrl;
    const listUrl = container.dataset.realtimeListUrl;
    const socket = typeof io === "undefined" ? null : io();

    const setBadge = (selector, count) => {
        const badge = document.querySelector(selector);
        if (!badge) return;
        badge.dataset.count = String(count);
        badge.textContent = count > 99 ? "99+" : String(count);
        badge.hidden = count === 0;
    };

    const showNotification = (text) => {
        const notice = document.createElement("div");
        notice.className = "messages-realtime-notice";
        notice.textContent = text;
        notice.setAttribute("role", "status");
        notice.style.cssText = "position:fixed;right:1rem;bottom:1rem;z-index:9999;max-width:22rem;padding:0.8rem 1rem;border-radius:0.5rem;background:#1d1d1d;color:#fff;box-shadow:0 4px 16px #0006";
        document.body.append(notice);
        window.setTimeout(() => notice.remove(), 5000);
    };

    const updateConversation = (message, unreadCount = null) => {
        const wrapper = document.querySelector(`[data-conversation-id="${message.conversation_id}"]`);
        if (!wrapper) return;

        const preview = wrapper.querySelector("[data-last-message]");
        if (preview) {
            preview.classList.remove("messages-contact__empty");
            preview.textContent = `${message.expediteur_id === currentUserId ? "Vous : " : ""}${message.apercu || message.contenu}`;
        }

        const time = wrapper.querySelector("[data-last-message-time]");
        if (time) time.textContent = message.heure;

        if (unreadCount !== null) {
            setBadge(`[data-conversation-id="${message.conversation_id}"] [data-conversation-unread]`, unreadCount);
        }

        wrapper.parentElement?.prepend(wrapper);
    };

    const appendMessage = (message) => {
        updateConversation(message);
        if (message.conversation_id !== conversationId) return;
        if (document.querySelector(`[data-message-id="${message.id}"]`)) return;

        document.querySelector(".messages-chat-empty")?.remove();
        let messagesHistory = document.querySelector(".messages-history");
        if (!messagesHistory) {
            messagesHistory = document.createElement("div");
            messagesHistory.className = "messages-history";
            document.getElementById("messages-chat-body").append(messagesHistory);
        }

        const mine = message.expediteur_id === currentUserId;
        const row = document.createElement("article");
        row.className = `message-row${mine ? " message-row--sent" : " message-row--received"}`;
        row.dataset.messageId = message.id;

        const content = document.createElement("div");
        content.className = "message-row__content";
        const bubble = document.createElement("div");
        bubble.className = "message-bubble";
        if (message.contenu) {
            const text = document.createElement("p");
            text.textContent = message.contenu;
            bubble.append(text);
        }
        if (message.image_url) {
            const imageLink = document.createElement("a");
            imageLink.className = "message-image";
            imageLink.href = message.image_url;
            imageLink.target = "_blank";
            imageLink.rel = "noopener";
            const image = document.createElement("img");
            image.src = message.image_url;
            image.alt = "Image envoyée dans la conversation";
            image.loading = "lazy";
            imageLink.append(image);
            bubble.append(imageLink);
        }

        const meta = document.createElement("div");
        meta.className = "message-meta";
        const time = document.createElement("time");
        time.textContent = message.heure;
        meta.append(time);
        if (mine) {
            const status = document.createElement("span");
            status.className = "message-meta__status";
            status.textContent = "Envoyé";
            meta.append(status);
        }

        content.append(bubble, meta);
        row.append(content);
        messagesHistory.append(row);

        const chatBody = document.getElementById("messages-chat-body");
        chatBody.scrollTop = chatBody.scrollHeight;
    };

    socket?.on("connect", () => {
        conversationIds.forEach((id) => {
            socket.emit("join_conversation", { conversation_id: id });
        });
    });

    socket?.on("message_created", appendMessage);

    socket?.on("inbox_updated", ({ message, conversation_unread, total_unread }) => {
        updateConversation(message, conversation_unread);
        setBadge("[data-realtime-message-count]", total_unread);
        const summary = document.querySelector("[data-realtime-unread-summary]");
        if (summary) summary.textContent = `${total_unread} message(s) non lu(s)`;
        showNotification(`Nouveau message : ${message.contenu}`);
    });

    const newestMessageId = () => Math.max(
        0,
        ...Array.from(document.querySelectorAll("[data-message-id]")).map(
            (element) => Number(element.dataset.messageId) || 0
        )
    );

    const refreshConversation = async () => {
        if (!conversationId || !conversationUrl) return;

        try {
            const response = await fetch(
                `${conversationUrl}?after=${newestMessageId()}`,
                { headers: { "X-Requested-With": "XMLHttpRequest" } }
            );
            if (!response.ok) return;

            const { messages, total_unread } = await response.json();
            messages.forEach(appendMessage);
            setBadge("[data-realtime-message-count]", total_unread);
        } catch (_) {
            // Le cycle suivant réessaiera automatiquement.
        }
    };

    refreshConversation();
    window.setInterval(refreshConversation, 5000);

    const refreshConversationList = async () => {
        if (!listUrl || document.activeElement?.matches(".messages-search input")) {
            return;
        }

        try {
            const response = await fetch(listUrl, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            if (!response.ok) return;

            const updatedDocument = new DOMParser().parseFromString(
                await response.text(),
                "text/html"
            );
            const currentList = document.querySelector(".messages-contacts");
            const updatedList = updatedDocument.querySelector(".messages-contacts");
            if (!currentList || !updatedList) return;

            currentList.replaceWith(updatedList);
            if (conversationId) {
                updatedList.querySelector(
                    `[data-conversation-id="${conversationId}"] .messages-contact`
                )?.classList.add("active");
            }
        } catch (_) {
            // Le cycle suivant réessaiera automatiquement.
        }
    };

    window.setInterval(refreshConversationList, 5000);

    imageInput?.addEventListener("change", () => {
        const file = imageInput.files?.[0];
        if (!imagePreview) return;
        imagePreview.hidden = !file;
        imagePreview.textContent = file ? `Image prête : ${file.name}` : "";
    });

    form?.addEventListener("submit", (event) => {
        // Une image passe par le formulaire multipart, jamais par Socket.IO.
        if (!socket?.connected || imageInput?.files?.length) return;

        event.preventDefault();
        const contenu = input.value.trim();
        if (!contenu) return;

        const submitButton = form.querySelector("button[type='submit']");
        submitButton.disabled = true;
        socket.emit("send_message", { conversation_id: conversationId, contenu }, (result) => {
            submitButton.disabled = false;
            if (!result?.ok) {
                alert(result?.error || "Impossible d'envoyer le message.");
                return;
            }
            input.value = "";
            input.style.height = "auto";
        });
    });
});
