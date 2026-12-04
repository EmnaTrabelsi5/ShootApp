/* YALLA • Vue Mois : un clic sur un jour affiche ses séances à côté du calendrier */
(function () {
  const jours = [...document.querySelectorAll("[data-jour]")];

  function choisir(jour) {
    jours.forEach(j => j.setAttribute("aria-pressed", j === jour));
    document.querySelectorAll("[data-jour-detail]").forEach(d => { d.hidden = d.dataset.jourDetail !== jour.dataset.jour; });
  }

  jours.forEach(j => j.addEventListener("click", () => choisir(j)));
  // à l'ouverture : aujourd'hui, sinon le premier jour du mois qui a une séance
  choisir(jours.find(j => j.classList.contains("cm-auj")) || jours.find(j => j.querySelector(".cm-maillots > *")) || jours[0]);
})();
