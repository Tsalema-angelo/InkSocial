/** Actualise le badge des notifications depuis toute page connectée. */
document.addEventListener("DOMContentLoaded", () => {
    const badges = document.querySelectorAll("[data-realtime-notification-count]");
    const countUrl = document.body.dataset.notificationCountUrl;

    if (!badges.length || !countUrl) return;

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
            const response = await fetch(countUrl, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
            });
            if (!response.ok) return;
            const { total_unread } = await response.json();
            updateBadges(total_unread);
        } catch (_) {
            // La prochaine vérification réessaiera en cas de coupure réseau.
        }
    };

    refresh();
    window.setInterval(refresh, 5000);
});
