/* YALLA • Popup « Détails de la séance » : clic sur une séance du calendrier */
(function () {
  const overlay = document.getElementById("modal-details");
  if (!overlay) return;
  const form = document.getElementById("form-planif");
  const urlBase = (form && form.dataset.urlBase) || "/seances/";
  const body = document.getElementById("sd-body");
  const kicker = document.getElementById("sd-kicker");
  const titre = document.getElementById("sd-titre").querySelector(".marker");
  const sousTitre = document.getElementById("sd-date");
  let courante = null;

  const esc = v => String(v ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const icones = () => { if (window.lucide) window.lucide.createIcons(); };

  function show() {
    overlay.hidden = false;
    requestAnimationFrame(() => overlay.classList.add("open"));
    document.body.style.overflow = "hidden";
  }
  function hide() {
    overlay.classList.remove("open");
    document.body.style.overflow = "";
    setTimeout(() => { overlay.hidden = true; }, 200);
  }

  function bloc(icone, titreBloc, contenu, extra) {
    return `<section class="sd-block"><h4><i data-lucide="${icone}"></i>${titreBloc}${extra || ""}</h4>${contenu}</section>`;
  }
  const vide = txt => `<p class="sd-vide">${txt}</p>`;
  const initiales = nom => nom.split(" ").map(m => m[0] || "").join("").slice(0, 2).toUpperCase();

  function rendu(s) {
    const d = s.details || {};
    const o = (s.objectif || "").toLowerCase();
    kicker.innerHTML = `<span class="grp-badge o-${esc(o)}"><i class="g-dot"></i>${esc(d.objectif_label)}</span>`
      + `<span class="sd-type t-${esc((s.type_seance || "").toLowerCase())}">${esc(d.type_label)}</span>`;
    titre.textContent = (s.titre || "").toUpperCase();
    sousTitre.textContent = d.date_label || s.date;

    const desc = s.description
      ? `<p class="sd-desc">${esc(s.description).replace(/\n/g, "<br>")}</p>` : vide("Aucune description.");
    if (s.type_seance === "REPOS") { body.innerHTML = desc; return; }      // un repos n'a ni horaire, ni joueurs, ni exercices

    const infos = `<div class="sd-infos">
      <div><i data-lucide="clock"></i><span>Horaire</span><b>${esc(d.horaire)}</b></div>
      <div><i data-lucide="timer"></i><span>Durée</span><b>${esc(d.duree || "—")}</b></div>
      <div><i data-lucide="gauge"></i><span>RPE</span><b>${esc(d.rpe)}<small>/10</small></b></div>
      <div><i data-lucide="map-pin"></i><span>Terrain</span><b>${esc(s.terrain || "—")}</b></div>
      <div><i data-lucide="users"></i><span>Effectif prévu</span><b>${esc(s.nb_joueurs)} joueurs</b></div>
    </div>`;

    const joueurs = (d.joueurs || []).length
      ? `<ul class="sd-joueurs">${d.joueurs.map(j => `
          <li class="st-${esc((j.statut || "").toLowerCase())}" title="${esc(j.motif || j.poste)}">
            ${j.photo ? `<img src="${esc(j.photo)}" alt="">` : `<span class="sd-ini">${esc(initiales(j.nom))}</span>`}
            <span class="sd-j-nom"><b>${j.numero ? "#" + esc(j.numero) + " " : ""}${esc(j.nom)}</b><em>${esc(j.poste)}${j.motif ? " · " + esc(j.motif) : ""}</em></span>
          </li>`).join("")}</ul>`
      : vide("Aucun joueur convoqué.");

    const exIds = (d.exercices || []).map(e => e.id).join(",");
    const exercices = (d.exercices || []).length
      ? `<ul class="sd-liste">${d.exercices.map(e => `
          <li><b>${esc(e.nom)}</b><span>${esc(e.objectif)}${e.duree ? " · " + esc(e.duree) + " min" : ""}</span></li>`).join("")}</ul>`
      : vide("Aucun exercice 3D.");
    const btn3d = exIds
      ? `<button type="button" class="btn-3d sd-3d" data-voir3d="${esc(exIds)}"><i data-lucide="box"></i>Voir en 3D</button>` : "";

    const materiel = (d.materiel || []).length
      ? `<ul class="sd-materiel">${d.materiel.map(m => `<li><b>${esc(m.quantite)}</b>${esc(m.nom)}</li>`).join("")}</ul>`
      : vide("Aucun matériel choisi.");

    const ateliers = (d.ateliers || []).length
      ? bloc("list-ordered", "Ateliers", `<ol class="sd-liste sd-ateliers">${d.ateliers.map(a => `
          <li><b>${esc(a.numero)}. ${esc(a.titre)}</b><span>${esc(a.duree_minutes)} min${a.description ? " · " + esc(a.description) : ""}${a.materiel ? " · " + esc(a.materiel) : ""}</span></li>`).join("")}</ol>`,
        `<em class="sd-count">${esc(d.ateliers_total)} min</em>`)
      : "";

    const memeJour = (d.meme_jour || []).length
      ? `<div class="sd-autres"><span>Séances ce jour :</span>${d.meme_jour.map(x =>
          `<button type="button" data-sd-ouvrir="${x.id}" class="${x.id === s.id ? "active" : ""}">${esc(x.horaire)} · ${esc(x.titre)}</button>`).join("")}</div>`
      : "";

    body.innerHTML = memeJour + infos
      + bloc("align-left", "Description", desc)
      + bloc("users", "Joueurs convoqués", joueurs, `<em class="sd-count">${(d.joueurs || []).length}</em>`)
      + bloc("box", "Exercices 3D", exercices + btn3d, `<em class="sd-count">${(d.exercices || []).length}</em>`)
      + bloc("package", "Matériel", materiel)
      + ateliers;
    icones();
  }

  async function ouvrir(pk) {
    courante = null;
    kicker.innerHTML = "";
    titre.textContent = "SÉANCE";
    sousTitre.textContent = "";
    body.innerHTML = `<div class="sd-loading">Chargement…</div>`;
    if (overlay.hidden) show();
    try {
      const resp = await fetch(`${urlBase}seance/${pk}/`, { headers: { "X-Requested-With": "XMLHttpRequest" } });
      if (!resp.ok) throw new Error();
      courante = await resp.json();
      rendu(courante);
    } catch (e) {
      body.innerHTML = `<div class="sd-loading sd-erreur">Impossible de charger la séance.</div>`;
    }
  }

  // Clic (ou Entrée) sur une carte de séance, sauf sur le bouton « Voir en 3D »
  document.querySelectorAll("[data-details]").forEach(el => {
    el.addEventListener("click", e => {
      if (e.target.closest("button, a")) return;
      ouvrir(el.dataset.details);
    });
    el.addEventListener("keydown", e => {
      if ((e.key === "Enter" || e.key === " ") && e.target === el) { e.preventDefault(); ouvrir(el.dataset.details); }
    });
  });

  body.addEventListener("click", e => {
    const b = e.target.closest("[data-sd-ouvrir]");
    if (b) ouvrir(b.dataset.sdOuvrir);
  });
  overlay.querySelectorAll("[data-fermer]").forEach(el => el.addEventListener("click", hide));
  overlay.addEventListener("click", e => { if (e.target === overlay) hide(); });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || overlay.hidden) return;
    const v3d = document.getElementById("modal-3d");
    if (v3d && !v3d.hidden) return;
    hide();
  });
})();
