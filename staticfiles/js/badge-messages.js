/* YALLA • Badge « Messages » du menu : rafraîchi toutes les 20 s sur toutes les pages. */
(() => {
  "use strict";
  const badge = document.querySelector("[data-badge-messages]");
  if (!badge || !badge.dataset.url) return;
  const afficher = (n) => {
    badge.textContent = n > 99 ? "99+" : String(n);
    badge.hidden = !n;
  };
  window.yallaBadgeMessages = afficher; // la page /messages/ le met à jour directement
  if (document.body.classList.contains("page-messagerie")) return; // la messagerie a son propre polling
  const rafraichir = () => {
    if (document.hidden) return;
    fetch(badge.dataset.url, { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && afficher(d.non_lus))
      .catch(() => {});
  };
  setInterval(rafraichir, 20000);
  document.addEventListener("visibilitychange", rafraichir);
})();
