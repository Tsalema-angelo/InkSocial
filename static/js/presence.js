/* Présence InkSocial : un heartbeat par minute et une lecture groupée des statuts. */
(function () {
    "use strict";

    const body = document.body;
    const heartbeatUrl = body.dataset.presenceHeartbeatUrl;
    const statusUrl = body.dataset.presenceStatusUrl;
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.content : "";
    const heartbeatInterval = 60 * 1000;
    let heartbeatInProgress = false;
    let statusInProgress = false;

    if (!heartbeatUrl || !statusUrl) {
        return;
    }

    function visibleUserIds() {
        return [...new Set(
            [...document.querySelectorAll("[data-presence-user-id]")]
                .map((element) => Number(element.dataset.presenceUserId))
                .filter((userId) => Number.isInteger(userId) && userId > 0)
        )].slice(0, 100);
    }

    async function sendHeartbeat() {
        if (heartbeatInProgress || document.visibilityState !== "visible") {
            return;
        }

        heartbeatInProgress = true;
        try {
            await fetch(heartbeatUrl, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "X-Requested-With": "XMLHttpRequest",
                    "X-CSRF-Token": csrfToken,
                },
            });
        } catch (error) {
            // La prochaine itération réessaiera, notamment après un retour réseau.
        } finally {
            heartbeatInProgress = false;
        }
    }

    async function refreshIndicators() {
        const userIds = visibleUserIds();
        if (!userIds.length || statusInProgress) {
            return;
        }

        statusInProgress = true;
        try {
            const response = await fetch(
                `${statusUrl}?ids=${encodeURIComponent(userIds.join(","))}`,
                {credentials: "same-origin"}
            );
            if (!response.ok) {
                return;
            }

            const data = await response.json();
            const statuses = data.statuses || {};

            document.querySelectorAll("[data-presence-user-id]").forEach((element) => {
                const online = statuses[element.dataset.presenceUserId] === true;
                element.classList.toggle("is-online", online);
                element.hidden = !online;
            });

            document.querySelectorAll("[data-presence-status-user-id]").forEach((element) => {
                const online = statuses[element.dataset.presenceStatusUserId] === true;
                const label = element.querySelector("[data-presence-status-label]");

                element.classList.toggle("users-status--active", online);
                element.classList.toggle("users-status--inactive", !online);

                const onlineClass = element.dataset.presenceOnlineClass;
                const offlineClass = element.dataset.presenceOfflineClass;
                if (onlineClass && offlineClass) {
                    element.classList.toggle(onlineClass, online);
                    element.classList.toggle(offlineClass, !online);
                }

                if (label) {
                    label.textContent = online ? "En ligne" : "Hors ligne";
                }
            });
        } catch (error) {
            // Garder le dernier état connu est plus discret qu'un clignotement.
        } finally {
            statusInProgress = false;
        }
    }

    function refreshPresence() {
        sendHeartbeat();
        refreshIndicators();
    }

    refreshPresence();
    window.setInterval(refreshPresence, heartbeatInterval);

    document.addEventListener("visibilitychange", function () {
        if (document.visibilityState === "visible") {
            refreshPresence();
        }
    });

    window.addEventListener("focus", refreshPresence);
    window.addEventListener("online", refreshPresence);
}());
