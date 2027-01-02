/* =========================================================
   YALLA • Analyse IA de l'effectif (page Joueurs)
   Bouton #ai-open → fenêtre #ai-dlg. Les chiffres viennent de joueurApp/ia.py
   (analyse_effectif), qui fait les mêmes calculs que la fiche de chaque joueur.
   ========================================================= */
(() => {
  const btn = document.getElementById("ai-open"), dlg = document.getElementById("ai-dlg");
  if (!btn || !dlg) return;
  const body = document.getElementById("ai-body"), sub = document.getElementById("ai-sub");
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ZONES = {
    RISQUE: ["z-risque", "Risque élevé"], VIGILANCE: ["z-vigilance", "Vigilance"], OPTIMAL: ["z-optimal", "Optimale"],
    SOUS_CHARGE: ["z-sous", "Sous-charge"], AUCUNE: ["z-aucune", "Sans charge"],
  };
  const TEND = { HAUSSE: ["up", "↗", "En hausse"], BAISSE: ["down", "↘", "En baisse"], STABLE: ["flat", "→", "Stable"] };
  let donnees = null, filtre = "tous", equipe = "", texte = "";

  const carte = (valeur, libelle, cls = "") => `<div class="ai-kpi ${cls}"><b>${valeur}</b><span>${libelle}</span></div>`;

  function ligne(l, top) {
    const z = ZONES[l.zone] || ZONES.AUCUNE, t = TEND[l.tendance];
    const pc = l.note == null ? 0 : Math.max(4, Math.min(100, ((l.note - 3) / 7) * 100));
    return `<li class="ai-row${l.disponible ? "" : " is-out"}" data-id="${l.id}">
      <span class="ai-num">${esc(l.numero ?? "–")}</span>
      <span class="ai-who"><b>${esc(l.nom)}${top ? ' <i class="ai-star" title="Parmi les 3 plus en forme">★</i>' : ""}</b>
        <small>${esc(l.poste_libelle)} · ${esc(l.equipe)}${l.disponible ? "" : ` · <em>${esc(l.statut)}</em>`}</small></span>
      <span class="ai-forme" title="${l.note == null ? "Aucun match joué" : `Forme ${l.note}/10 sur ${l.matchs} match(s)`}">
        <span class="ai-bar"><i style="width:${pc}%"></i></span>
        <b>${l.note == null ? "–" : l.note.toFixed(1)}</b>
        ${t ? `<span class="ai-t ai-t-${t[0]}" title="${t[2]}">${t[1]}</span>` : '<span class="ai-t"></span>'}
      </span>
      <span class="ai-zone ${z[0]}" title="${esc(l.conseil)}">${z[1]}${l.acwr != null ? ` <small>${l.acwr.toFixed(2)}</small>` : ""}</span>
      <button type="button" class="ai-voir" data-ai-fiche="${l.id}" aria-label="Voir la fiche de ${esc(l.nom)}">Fiche</button>
    </li>`;
  }

  function garde(l) {
    if (equipe && l.equipe !== equipe) return false;
    if (texte && !l.nom.toLowerCase().includes(texte)) return false;
    if (filtre === "surveiller") return l.zone === "RISQUE" || l.zone === "VIGILANCE" || l.tendance === "BAISSE";
    if (filtre === "forme") return l.note != null && l.note >= 7;
    if (filtre === "indispo") return !l.disponible;
    return true;
  }

  function liste() {
    const top = new Set(donnees.en_forme);
    const rows = donnees.joueurs.filter(garde);
    const ul = body.querySelector(".ai-list");
    ul.innerHTML = rows.length ? rows.map((l) => ligne(l, top.has(l.id))).join("")
      : '<li class="ai-vide">Aucun joueur pour ce filtre.</li>';
    body.querySelector(".ai-count").textContent = `${rows.length} joueur${rows.length > 1 ? "s" : ""}`;
  }

  function rendu(d) {
    donnees = d;
    const r = d.resume;
    const date = new Date(d.date + "T12:00").toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
    sub.textContent = `${d.total} joueur${d.total > 1 ? "s" : ""} analysé${d.total > 1 ? "s" : ""} · ${date}`;
    const equipes = [...new Set(d.joueurs.map((l) => l.equipe))].sort();
    const alertes = d.joueurs.filter((l) => l.zone === "RISQUE" && l.disponible).slice(0, 4);
    const top = d.en_forme.map((id) => d.joueurs.find((l) => l.id === id)).filter(Boolean);
    body.innerHTML = `
      <div class="ai-kpis">
        ${carte(r.note_moyenne == null ? "–" : r.note_moyenne.toFixed(1), "Forme moyenne /10", "is-main")}
        ${carte(r.hausse, "En hausse", "is-up")}
        ${carte(r.baisse, "En baisse", "is-down")}
        ${carte(r.risque, "Risque élevé", "is-risk")}
        ${carte(r.vigilance, "Vigilance", "is-warn")}
        ${carte(r.optimal, "Charge optimale", "is-ok")}
      </div>
      <div class="ai-insights">
        <div class="ai-ins ai-ins-ok"><h3>Les plus en forme</h3>${top.length ? `<ol>${top.map((l) => `<li><b>${esc(l.nom)}</b> <span>${l.note.toFixed(1)}</span></li>`).join("")}</ol>` : "<p>Pas encore de match joué.</p>"}</div>
        <div class="ai-ins ai-ins-risk"><h3>À ménager</h3>${alertes.length ? `<ul>${alertes.map((l) => `<li><b>${esc(l.nom)}</b> <span>${l.acwr != null ? "ACWR " + l.acwr.toFixed(2) : "reprise"}</span></li>`).join("")}</ul>${r.risque > alertes.length ? `<p class="ai-more">+ ${r.risque - alertes.length} autre(s) dans la liste</p>` : ""}` : "<p>Aucun joueur disponible en zone de risque.</p>"}</div>
      </div>
      <div class="ai-tools">
        <div class="ai-tabs" role="tablist" aria-label="Filtrer les joueurs">
          <button type="button" role="tab" data-f="tous" aria-selected="true">Tous</button>
          <button type="button" role="tab" data-f="surveiller" aria-selected="false">À surveiller</button>
          <button type="button" role="tab" data-f="forme" aria-selected="false">En forme ≥ 7</button>
          <button type="button" role="tab" data-f="indispo" aria-selected="false">Indisponibles <small>${r.indisponibles}</small></button>
        </div>
        <div class="ai-tools-r">
          ${equipes.length > 1 ? `<select class="ai-sel" aria-label="Équipe"><option value="">Toutes les équipes</option>${equipes.map((e) => `<option>${esc(e)}</option>`).join("")}</select>` : ""}
          <input class="ai-q" type="search" placeholder="Chercher un joueur" aria-label="Chercher un joueur">
        </div>
      </div>
      <div class="ai-legend"><span class="ai-count"></span><span>Trié du plus exposé au moins exposé · survole une zone pour le conseil</span></div>
      <ul class="ai-list"></ul>
      <p class="ai-methode">${esc(d.methode)}</p>`;
    liste();
  }

  async function charger() {
    body.innerHTML = '<div class="ai-loading"><span></span><span></span><span></span></div>';
    sub.textContent = "Calcul en cours…";
    try {
      const r = await fetch(btn.dataset.url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
      if (!r.ok) throw new Error(r.status);
      rendu(await r.json());
    } catch (e) {
      sub.textContent = "";
      body.innerHTML = '<p class="ai-err">L\'analyse n\'a pas pu être calculée. Réessaie dans un instant.</p>';
      donnees = null;
    }
  }

  btn.addEventListener("click", () => {
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    document.documentElement.classList.add("ai-lock");
    if (!donnees) charger();
  });
  const fermer = () => { dlg.open && dlg.close(); };
  dlg.addEventListener("close", () => document.documentElement.classList.remove("ai-lock"));
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg || e.target.closest("[data-ai-close]")) return fermer();
    const tab = e.target.closest("[data-f]");
    if (tab) {
      filtre = tab.dataset.f;
      body.querySelectorAll("[data-f]").forEach((b) => b.setAttribute("aria-selected", String(b === tab)));
      return liste();
    }
    const voir = e.target.closest("[data-ai-fiche]");
    if (voir) {
      const id = voir.dataset.aiFiche;
      fermer();
      const cible = document.querySelector(`#ef-body [data-open-locker="${id}"]`) || document.querySelector(`[data-open-locker="${id}"]`);
      if (cible) setTimeout(() => cible.click(), 30);
    }
  });
  dlg.addEventListener("input", (e) => {
    if (e.target.matches(".ai-q")) { texte = e.target.value.trim().toLowerCase(); liste(); }
  });
  dlg.addEventListener("change", (e) => {
    if (e.target.matches(".ai-sel")) { equipe = e.target.value; liste(); }
  });
})();
