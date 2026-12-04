/* YALLA • Filtres par objectif (barre du haut, vues Semaine / Mois / Année) : filtrage immédiat, sans recharger la page */
(function () {
  const barre = document.getElementById("se-filtres");
  const week = document.querySelector("[data-calendrier]");   // semaine, mois ou année
  if (!barre || !week) return;
  const info = document.getElementById("filtre-info");
  const chips = barre.querySelectorAll(".chip-groupe[data-objectif]");
  const CODES = ["tactique", "technique", "physique", "finition", "recuperation"];

  function appliquer(code) {
    chips.forEach(c => c.classList.toggle("active", c.dataset.objectif === code));

    CODES.forEach(c => week.classList.remove("o-" + c));
    week.classList.toggle("filtre-actif", !!code);
    if (code) week.classList.add("o-" + code.toLowerCase());
    week.querySelectorAll("[data-objectifs]").forEach(d => {
      const ok = !code || (d.dataset.objectifs || "").split(" ").includes(code);
      d.classList.toggle("dans-filtre", !!code && ok);
      d.classList.toggle("hors-filtre", !!code && !ok);
    });

    const chip = barre.querySelector(`.chip-groupe[data-objectif="${code}"]`);
    if (code && chip && chip.dataset.nb === "0") {
      info.textContent = `Aucune séance « ${chip.dataset.label} » ${barre.dataset.periode || "cette semaine"}.`;
      info.hidden = false;
    } else {
      info.hidden = true;
    }

    // Garder le filtre dans l'adresse et dans les flèches de semaine
    const url = new URL(window.location.href);
    if (code) url.searchParams.set("objectif", code); else url.searchParams.delete("objectif");
    history.replaceState(null, "", url);
    document.querySelectorAll("[data-nav]").forEach(a => {
      const u = new URL(a.href, window.location.href);
      if (code) u.searchParams.set("objectif", code); else u.searchParams.delete("objectif");
      a.href = u.pathname + u.search;
    });
  }

  chips.forEach(c => c.addEventListener("click", e => {
    e.preventDefault();
    const code = c.dataset.objectif;
    appliquer(c.classList.contains("active") && code ? "" : code);   // 2e clic = tout afficher
  }));

  appliquer(barre.dataset.actif || "");
})();
