/* YALLA • Un formulaire resté ouvert dans un autre onglet pendant une connexion garde un ancien code CSRF (erreur 403).
   À l'envoi, on reprend le code actuel du cookie, comme Django le recommande pour les requêtes JavaScript. */
(() => {
  "use strict";
  window.jetonCsrf = () => document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1] || "";
  document.addEventListener("submit", (e) => {
    const champ = e.target.querySelector?.("input[name=csrfmiddlewaretoken]"), jeton = window.jetonCsrf();
    if (champ && jeton) champ.value = jeton;
  }, true);
})();
