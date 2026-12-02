/** Met à jour le compteur de messages depuis n'importe quelle page connectée. */
document.addEventListener("DOMContentLoaded", () => {
    const badges = document.querySelectorAll("[data-realtime-message-count]");
    const inboxUrl = document.body.dataset.messageInboxUrl;

    // La page appartient à un visiteur non connecté ou ne possède pas de badge.
    if (!badges.length || !inboxUrl) return;

    const updateBadges = (count) => {
        const normalizedCount = Math.max(0, Number(count) || 0);
        const label = normalizedCount > 99 ? "99+" : String(normalizedCount);

        badges.forEach((badge) => {
            badge.dataset.count = String(normalizedCount);
            badge.textContent = label;
            badge.hidden = normalizedCount === 0;
        });
    };

    const refresh = async () => {
        try {
            const response = await fetch(inboxUrl, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            if (!response.ok) return;
            const { total_unread } = await response.json();
            updateBadges(total_unread);
        } catch (_) {
            // Une indisponibilité réseau temporaire sera retentée au prochain cycle.
        }
    };

    if (typeof io !== "undefined") {
        const socket = io();
        socket.on("inbox_updated", ({ total_unread }) => updateBadges(total_unread));
    }

    refresh();
    window.setInterval(refresh, 5000);
});
