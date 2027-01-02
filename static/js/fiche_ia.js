/* Fiche IA du joueur : forme, fatigue et remplaçants (calculés par joueurApp/ia.py).
   penderie.js appelle window.yallaFicheIA(url) à chaque ouverture d'une fiche. */
(() => {
  const zone = () => document.getElementById("cs-ia");
  const cache = new Map();
  let demande = 0;

  const el = (tag, cls, txt) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  };
  const virgule = (n) => String(n).replace(".", ",");
  const dateCourte = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
  const FLECHES = { HAUSSE: ["↗", "En hausse"], BAISSE: ["↘", "En baisse"], STABLE: ["→", "Stable"] };

  function bloc(titre) {
    const b = el("div", "ia-bloc");
    b.appendChild(el("h3", "ia-titre", titre));
    return b;
  }

  function blocForme(f) {
    const b = bloc("Forme");
    if (f.note == null) { b.appendChild(el("p", "ia-vide", f.message || "Pas assez de données.")); return b; }
    const ligne = el("div", "ia-ligne");
    const note = el("div", "ia-note");
    note.append(el("b", "", virgule(f.note)), el("small", "", "/10"));
    ligne.appendChild(note);
    const [fleche, sens] = FLECHES[f.tendance] || FLECHES.STABLE;
    const det = el("div", "ia-det");
    det.append(
      el("span", `ia-tendance t-${f.tendance.toLowerCase()}`, `${fleche} ${sens}`),
      el("span", "", `Moyenne saison ${virgule(f.saison)} · ${f.matchs} match${f.matchs > 1 ? "s" : ""}`),
    );
    if (!f.fiable) det.appendChild(el("span", "ia-alerte-txt", "Moins de 3 matchs : note peu fiable"));
    ligne.appendChild(det);
    b.appendChild(ligne);

    // Mini-graphique des 5 derniers matchs (barres)
    const barres = el("ol", "ia-barres");
    barres.setAttribute("aria-label", "Notes des derniers matchs");
    f.derniers.forEach((m) => {
      const li = el("li");
      const h = Math.min(70, Math.max(8, ((m.note - 4) / 5) * 70));   // % de la colonne (le reste : note et date)
      const barre = el("span", "ia-barre");
      barre.style.height = `${h}%`;
      const bilan = [m.buts ? `${m.buts} but${m.buts > 1 ? "s" : ""}` : "", m.passes ? `${m.passes} passe${m.passes > 1 ? "s" : ""} déc.` : ""].filter(Boolean).join(", ");
      li.title = `${dateCourte(m.date)} · ${m.adversaire} · ${m.minutes} min${bilan ? ` · ${bilan}` : ""}`;
      li.append(el("em", "", virgule(m.note)), barre, el("small", "", dateCourte(m.date)));
      barres.appendChild(li);
    });
    b.appendChild(barres);
    return b;
  }

  function blocFatigue(f) {
    const b = bloc("Fatigue");
    const ligne = el("div", `ia-fatigue z-${f.zone.toLowerCase()}`);
    ligne.append(el("span", "ia-pastille"), el("b", "", f.libelle));
    if (f.acwr != null) ligne.appendChild(el("span", "ia-acwr", `ratio ${virgule(f.acwr)}`));
    b.appendChild(ligne);
    b.appendChild(el("p", "ia-conseil", f.conseil));
    const detail = `Charge 7 jours : ${f.aigue} · moyenne par semaine sur 28 jours : ${f.chronique}`;
    b.appendChild(el("p", "ia-meta", detail));
    if (f.decale) b.appendChild(el("p", "ia-meta", `Calculée au ${dateCourte(f.reference)}, dernière activité du club.`));
    return b;
  }

  function blocRemplacants(d) {
    const b = bloc(`Remplaçants conseillés (joueur ${d.statut.toLowerCase()})`);
    if (!d.remplacants.length) { b.appendChild(el("p", "ia-vide", "Aucun coéquipier disponible.")); return b; }
    const liste = el("ol", "ia-remp");
    d.remplacants.forEach((r) => {
      const li = el("li", r.meme_poste ? "" : "hors-poste");
      const tete = el("div", "ia-remp-tete");
      tete.append(el("span", "ia-remp-num", r.numero || "–"), el("b", "", r.nom), el("span", "ia-score", `${r.score}/100`));
      li.appendChild(tete);
      const jauge = el("span", "ia-jauge");
      const plein = el("i");
      plein.style.width = `${r.score}%`;
      jauge.appendChild(plein);
      li.appendChild(jauge);
      const raisons = el("ul", "ia-raisons");
      r.raisons.forEach((t) => raisons.appendChild(el("li", "", t)));
      li.appendChild(raisons);
      liste.appendChild(li);
    });
    b.appendChild(liste);
    return b;
  }

  function afficher(d) {
    const z = zone();
    if (!z) return;
    z.replaceChildren();
    const tete = el("div", "ia-head");
    tete.append(el("span", "ia-k", "Analyse IA"), el("span", "ia-badge", "sans API"));
    z.append(tete, blocForme(d.forme), blocFatigue(d.fatigue));
    if (d.absent) z.appendChild(blocRemplacants(d));
    const m = el("p", "ia-methode", d.methode);
    z.appendChild(m);
  }

  window.yallaFicheIA = (url) => {
    const z = zone();
    if (!z || !url) return;
    const n = ++demande;
    if (cache.has(url)) { afficher(cache.get(url)); return; }
    z.replaceChildren(el("p", "ia-chargement", "Analyse IA en cours…"));
    fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then((d) => { cache.set(url, d); if (n === demande) afficher(d); })
      .catch(() => { if (n === demande) z.replaceChildren(el("p", "ia-vide", "Analyse IA indisponible pour ce joueur.")); });
  };
})();
