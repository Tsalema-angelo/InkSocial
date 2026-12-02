/*
 * Animations globales et effets de défilement.
 * - apparition progressive des sections/cartes au scroll
 * - barre de progression du défilement
 * - bouton « remonter en haut »
 * - défilement doux pour les ancres internes
 * Respecte le réglage système « réduire les animations ».
 */

(function () {
    "use strict";

    var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function showAll() {
        document.querySelectorAll("[data-reveal]").forEach(function (element) {
            element.removeAttribute("data-reveal");
            element.classList.remove("is-visible");
        });
    }

    function init() {
        if (reducedMotion || !("IntersectionObserver" in window)) {
            showAll();
        } else {
            setupReveal();
        }

        setupScrollEffects();
        setupAnchorScrolling();
    }

    function setupReveal() {
        var selectors = [
            "[data-reveal]",
            "main > section",
            ".hero",
            ".about-hero",
            ".services-hero",
            ".contact-hero",
            ".artist-card",
            ".post-card",
            ".search-card",
            ".profile-card",
            ".profile-hero",
            ".profile-about-card",
            ".profile-portfolio-card",
            ".stat-card",
            ".admin-stat-card",
            ".service-card",
            ".step-card",
            ".portfolio-card"
        ];

        var elements = [];

        selectors.forEach(function (selector) {
            document.querySelectorAll(selector).forEach(function (element) {
                if (elements.indexOf(element) === -1 && !element.hasAttribute("data-exclude-reveal")) {
                    elements.push(element);
                }
            });
        });

        if (!elements.length) {
            return;
        }

        var siblingIndexes = new WeakMap();

        elements.forEach(function (element) {
            element.setAttribute("data-reveal", "");

            var parent = element.parentElement || document.body;
            var index = siblingIndexes.get(parent) || 0;
            siblingIndexes.set(parent, index + 1);
            element.style.setProperty("--reveal-delay", Math.min(index * 70, 280) + "ms");
        });

        var observer = new IntersectionObserver(
            function (entries) {
                entries.forEach(function (entry) {
                    if (!entry.isIntersecting) {
                        return;
                    }

                    reveal(entry.target);
                    observer.unobserve(entry.target);
                });
            },
            {
                threshold: 0.1,
                rootMargin: "0px 0px -40px 0px"
            }
        );

        elements.forEach(function (element) {
            observer.observe(element);
        });
    }

    function reveal(element) {
        if (element.dataset.revealDone === "true") {
            return;
        }
        element.dataset.revealDone = "true";
        element.classList.add("is-visible");

        var finished = false;
        function cleanup() {
            if (finished) {
                return;
            }
            finished = true;
            element.removeAttribute("data-reveal");
            element.classList.remove("is-visible");
            element.style.removeProperty("--reveal-delay");
            delete element.dataset.revealDone;
        }

        element.addEventListener("transitionend", function onTransitionEnd(event) {
            if (event.target !== element) {
                return;
            }
            element.removeEventListener("transitionend", onTransitionEnd);
            cleanup();
        });
        window.setTimeout(cleanup, 900);
    }

    function setupScrollEffects() {
        var progress = document.createElement("div");
        progress.className = "scroll-progress";
        progress.setAttribute("aria-hidden", "true");
        document.body.appendChild(progress);

        var backToTop = document.createElement("button");
        backToTop.className = "back-to-top";
        backToTop.type = "button";
        backToTop.setAttribute("aria-label", "Remonter en haut");
        backToTop.textContent = "↑";
        document.body.appendChild(backToTop);

        backToTop.addEventListener("click", function () {
            window.scrollTo({
                top: 0,
                behavior: reducedMotion ? "auto" : "smooth"
            });
        });

        var ticking = false;

        function update() {
            var doc = document.documentElement;
            var max = doc.scrollHeight - window.innerHeight;
            var ratio = max > 0 ? window.scrollY / max : 0;

            progress.style.width = Math.max(0, Math.min(100, ratio * 100)) + "%";
            backToTop.classList.toggle("is-visible", window.scrollY > 350);
            ticking = false;
        }

        window.addEventListener(
            "scroll",
            function () {
                if (!ticking) {
                    window.requestAnimationFrame(update);
                    ticking = true;
                }
            },
            { passive: true }
        );

        window.addEventListener("resize", update, { passive: true });
        update();
    }

    function setupAnchorScrolling() {
        var header = document.querySelector(".site-header, header");

        document.querySelectorAll('a[href^="#"]').forEach(function (link) {
            var href = link.getAttribute("href");
            if (!href || href === "#") {
                return;
            }

            link.addEventListener("click", function (event) {
                var target = document.getElementById(href.slice(1));
                if (!target) {
                    return;
                }

                event.preventDefault();
                var offset = header ? header.offsetHeight + 12 : 0;
                var top = target.getBoundingClientRect().top + window.scrollY - offset;

                window.scrollTo({
                    top: Math.max(0, top),
                    behavior: reducedMotion ? "auto" : "smooth"
                });

                if (window.history && window.history.replaceState) {
                    window.history.replaceState(null, "", href);
                }
            });
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
