/* =========================================================
   YALLA • Liste « Effectif » (page Joueurs)
   - recherche, filtres (poste, équipe, statut) et tri instantanés, côté navigateur
   - l'état est gardé dans l'URL : ?q=&poste=&equipe=&statut=&tri=
   - « Voir plus » au-delà de 25 lignes
   - sélection multiple + suppression groupée (rôles autorisés seulement)
   Sans JavaScript, le formulaire filtre côté serveur et toute la liste s'affiche.
   ========================================================= */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const section = $("#effectif");
  const body = $("#ef-body");
  if (!section || !body) return;

  const PAGE = 25;
  const form = $("#ef-filters");
  const champQ = $("#ef-q");
  const champEquipe = $("#ef-equipe");
  const champStatut = $("#ef-statut");
  const champTri = $("#ef-tri");
  const btnDir = $("#ef-dir");
  const compteur = $("#ef-count");
  const vide = $("#ef-empty");
  const plusWrap = $("#ef-more-wrap");
  const btnPlus = $("#ef-more");
  const affiches = $("#ef-shown");
  const lignes = $$(".ef-tr", body);
  const enTetes = $$("th[data-sort]", section);
  // <col> par colonne : la colonne triée est légèrement surlignée
  const table = $("#ef-table");
  const ths = $$("thead th", table);
  const colonnes = ths.map(() => document.createElement("col"));
  const cg = document.createElement("colgroup");
  cg.append(...colonnes);
  table.insertBefore(cg, table.tHead);

  const ORDRE_POSTE = { GB: 0, DEF: 1, MIL: 2, ATT: 3 };
  const ORDRE_STATUT = { DISPONIBLE: 0, DISPENSE: 1, BLESSE: 2 };
  const ORDRE_PIED = { DROIT: 0, GAUCHE: 1, AMBI: 2 };
  const nombre = (v) => (v === "" || v == null ? null : Number(v));
  const texte = (v) => (v ? v : null);
  // Mêmes clés que TRIS dans joueurApp/views.py ; null = valeur absente, toujours en fin de liste
  const CLES = {
    nom: (r) => r.dataset.nom,
    numero: (r) => nombre(r.dataset.numero),
    age: (r) => nombre(r.dataset.age),
    taille: (r) => nombre(r.dataset.taille),
    poids: (r) => nombre(r.dataset.poids),
    poste: (r) => ORDRE_POSTE[r.dataset.poste] ?? 9,
    equipe: (r) => texte(r.dataset.equipeNom),
    statut: (r) => ORDRE_STATUT[r.dataset.statut] ?? 9,
    pied: (r) => (r.dataset.pied ? ORDRE_PIED[r.dataset.pied] ?? 9 : null),
    nationalite: (r) => texte(r.dataset.nationalite),
  };
  const compare = (a, b) => (typeof a === "string" ? a.localeCompare(b, "fr", { sensitivity: "base", numeric: true }) : a - b);
  // Ordre par défaut : poste (gardien → attaque), numéro, nom — comme le serveur
  const parDefaut = (a, b) =>
    (CLES.poste(a) - CLES.poste(b)) || ((nombre(a.dataset.numero) ?? 100) - (nombre(b.dataset.numero) ?? 100)) || compare(a.dataset.nom, b.dataset.nom);

  /* ---------- État (lu depuis l'URL) ---------- */
  const params = new URLSearchParams(location.search);
  const triUrl = params.get("tri") || "";
  const etat = {
    q: params.get("q") || "",
    poste: params.get("poste") || "",
    equipe: params.get("equipe") || "",
    statut: params.get("statut") || "",
    tri: CLES[triUrl.replace(/^-/, "")] ? triUrl.replace(/^-/, "") : "",
    desc: triUrl.startsWith("-") && !!CLES[triUrl.slice(1)],
    limite: PAGE,
  };

  const normalise = (s) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").trim();
  const correspond = (r) => {
    if (etat.poste && r.dataset.poste !== etat.poste) return false;
    if (etat.statut && r.dataset.statut !== etat.statut) return false;
    if (etat.equipe && r.dataset.equipe !== etat.equipe) return false;
    if (etat.q.trim()) {
      // chaque mot tapé doit commencer un mot du joueur : « ali » trouve « Ben Ali », « hedi » ne trouve pas « Chedi »
      const mots = normalise(r.dataset.search).split(/[\s'-]+/);
      return normalise(etat.q).split(/\s+/).every((m) => mots.some((x) => x.startsWith(m)));
    }
    return true;
  };

  /* ---------- URL ---------- */
  const ecrireUrl = () => {
    const p = new URLSearchParams(location.search);
    const valeurs = { q: etat.q.trim(), poste: etat.poste, equipe: etat.equipe, statut: etat.statut, tri: etat.tri ? `${etat.desc ? "-" : ""}${etat.tri}` : "" };
    Object.entries(valeurs).forEach(([k, v]) => (v ? p.set(k, v) : p.delete(k)));
    const qs = p.toString();
    try { history.replaceState(history.state, "", `${location.pathname}${qs ? `?${qs}` : ""}${location.hash}`); } catch (e) { /* rien */ }
  };
  // Filtres seulement (pour revenir au même endroit après la suppression groupée)
  const queryFiltres = () => {
    const p = new URLSearchParams();
    if (etat.q.trim()) p.set("q", etat.q.trim());
    ["poste", "equipe", "statut"].forEach((k) => etat[k] && p.set(k, etat[k]));
    if (etat.tri) p.set("tri", `${etat.desc ? "-" : ""}${etat.tri}`);
    const qs = p.toString();
    return qs ? `?${qs}` : "";
  };

  /* ---------- Affichage ---------- */
  const flash = /^#joueur-\d+$/.test(location.hash) ? $(location.hash) : null;
  let visibles = [];

  function appliquer({ garderLimite = false } = {}) {
    if (!garderLimite) etat.limite = PAGE;
    const ok = [], ko = [];
    lignes.forEach((r) => (correspond(r) ? ok : ko).push(r));
    if (etat.tri) {
      const cle = CLES[etat.tri];
      ok.sort((a, b) => {
        const va = cle(a), vb = cle(b);
        if (va == null || vb == null) return va == null && vb == null ? compare(a.dataset.nom, b.dataset.nom) : va == null ? 1 : -1;
        return (etat.desc ? -1 : 1) * compare(va, vb) || compare(a.dataset.nom, b.dataset.nom);
      });
    } else {
      ok.sort(parDefaut);
      if (etat.desc) ok.reverse();
    }
    // Une ligne mise en avant (#joueur-12) reste visible même au-delà de la première page
    if (flash && ok.includes(flash)) etat.limite = Math.max(etat.limite, ok.indexOf(flash) + 1);

    const frag = document.createDocumentFragment();
    ok.forEach((r, i) => { r.dataset.match = ""; r.hidden = i >= etat.limite; frag.appendChild(r); });
    ko.forEach((r) => { delete r.dataset.match; r.hidden = true; frag.appendChild(r); });
    body.appendChild(frag);
    visibles = ok.slice(0, etat.limite);

    // Une ligne filtrée ne reste pas sélectionnée
    ko.forEach((r) => { const c = $(".ef-sel", r); if (c && c.checked) { c.checked = false; r.classList.remove("is-selected"); } });

    const n = ok.length;
    compteur.replaceChildren(Object.assign(document.createElement("b"), { textContent: n }), ` joueur${n > 1 ? "s" : ""}${n < lignes.length ? ` sur ${lignes.length}` : ""}`);
    vide.hidden = n > 0;
    const reste = n - visibles.length;
    plusWrap.hidden = reste <= 0;
    if (reste > 0) {
      affiches.textContent = `${visibles.length} sur ${n} affichés`;
      btnPlus.textContent = `Voir plus (${Math.min(PAGE, reste)})`;
    }

    // En-têtes triables
    enTetes.forEach((th) => {
      const actif = th.dataset.sort === etat.tri;
      th.classList.toggle("is-sorted", actif);
      th.classList.toggle("is-desc", actif && etat.desc);
      if (actif) th.setAttribute("aria-sort", etat.desc ? "descending" : "ascending");
      else th.removeAttribute("aria-sort");
    });
    colonnes.forEach((c, i) => c.classList.toggle("is-sorted", !!etat.tri && ths[i].dataset.sort === etat.tri));
    if (champTri) {
      if (etat.tri && !$(`option[value="${etat.tri}"]`, champTri)) {
        const th = enTetes.find((t) => t.dataset.sort === etat.tri);
        champTri.add(new Option(th ? th.textContent.trim() : etat.tri, etat.tri));
      }
      champTri.value = etat.tri;
    }
    if (btnDir) {
      $("span", btnDir).textContent = etat.desc ? "↓" : "↑";
      btnDir.setAttribute("aria-label", etat.desc ? "Ordre décroissant, cliquer pour inverser" : "Ordre croissant, cliquer pour inverser");
      btnDir.classList.toggle("is-desc", etat.desc);
    }
    ecrireUrl();
    majSelection();
  }

  /* ---------- Contrôles ---------- */
  // Avec JavaScript, tout est instantané : plus besoin du bouton « Filtrer »
  $("#ef-apply")?.setAttribute("hidden", "");
  if (btnDir) btnDir.hidden = false;
  const radios = $$('input[name="poste"]', form);
  const remplirChamps = () => {
    champQ.value = etat.q;
    radios.forEach((r) => { r.checked = r.value === etat.poste; });
    champEquipe.value = $(`option[value="${CSS.escape(etat.equipe)}"]`, champEquipe) ? etat.equipe : "";
    champStatut.value = etat.statut;
  };
  remplirChamps();

  let attente;
  champQ.addEventListener("input", () => { clearTimeout(attente); attente = setTimeout(() => { etat.q = champQ.value; appliquer(); }, 120); });
  radios.forEach((r) => r.addEventListener("change", () => { etat.poste = r.value; appliquer(); }));
  champEquipe.addEventListener("change", () => { etat.equipe = champEquipe.value; appliquer(); });
  champStatut.addEventListener("change", () => { etat.statut = champStatut.value; appliquer(); });
  champTri?.addEventListener("change", () => { etat.tri = champTri.value; etat.desc = false; appliquer({ garderLimite: true }); });
  btnDir?.addEventListener("click", () => { etat.desc = !etat.desc; appliquer({ garderLimite: true }); });
  form.addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(attente); etat.q = champQ.value; appliquer(); });
  enTetes.forEach((th) => $("button", th)?.addEventListener("click", () => {
    if (etat.tri === th.dataset.sort) etat.desc = !etat.desc;
    else { etat.tri = th.dataset.sort; etat.desc = false; }
    appliquer({ garderLimite: true });
  }));
  const reinitialiser = (e) => {
    e?.preventDefault();
    Object.assign(etat, { q: "", poste: "", equipe: "", statut: "", tri: "", desc: false });
    remplirChamps();
    appliquer();
    champQ.focus({ preventScroll: true });
  };
  $$("#ef-reset, [data-ef-reset]", section).forEach((a) => a.addEventListener("click", reinitialiser));
  btnPlus.addEventListener("click", () => {
    const premier = visibles.length;
    etat.limite += PAGE;
    appliquer({ garderLimite: true });
    $(".ef-sel, .ef-info", visibles[premier] || document.body)?.focus({ preventScroll: true });
  });
  // Le filtre de la tringle / des casiers pilote aussi la liste
  document.addEventListener("yalla:poste", (e) => { etat.poste = e.detail || ""; remplirChamps(); appliquer(); });

  /* ---------- Sélection multiple ---------- */
  const barre = $("#ef-bar");
  const toutCocher = $("#ef-all");
  const cases = () => $$(".ef-sel", body);
  const choisis = () => cases().filter((c) => c.checked);

  function majSelection() {
    if (!barre) return;
    const sel = choisis();
    cases().forEach((c) => c.closest("tr").classList.toggle("is-selected", c.checked));
    const n = sel.length;
    barre.hidden = n === 0;
    $("#ef-nsel").textContent = n;
    $("#ef-nsel-txt").textContent = n > 1 ? "joueurs sélectionnés" : "joueur sélectionné";
    const aff = visibles.map((r) => $(".ef-sel", r)).filter(Boolean);
    const nAff = aff.filter((c) => c.checked).length;
    toutCocher.checked = aff.length > 0 && nAff === aff.length;
    toutCocher.indeterminate = nAff > 0 && nAff < aff.length;
    toutCocher.disabled = aff.length === 0;
  }

  if (barre) {
    body.addEventListener("change", (e) => { if (e.target.matches(".ef-sel")) majSelection(); });
    // Coche uniquement les joueurs affichés (après filtres et « Voir plus »)
    toutCocher.addEventListener("change", () => {
      visibles.forEach((r) => { const c = $(".ef-sel", r); if (c) c.checked = toutCocher.checked; });
      majSelection();
    });
    // Un clic sur la ligne (hors boutons et liens) coche la case
    body.addEventListener("click", (e) => {
      if (e.target.closest("a, button, input, label")) return;
      const c = $(".ef-sel", e.target.closest(".ef-tr") || document.createElement("tr"));
      if (!c) return;
      c.checked = !c.checked;
      majSelection();
    });
    $("#ef-unselect").addEventListener("click", () => { cases().forEach((c) => { c.checked = false; }); majSelection(); toutCocher.focus({ preventScroll: true }); });

    // Confirmation dans le style du site, puis POST vers /joueurs/supprimer-selection/
    const fenetre = $("#confirm-multi");
    const formSuppr = $("#form-suppr-multi");
    $("#ef-delete").addEventListener("click", () => {
      const sel = choisis();
      if (!sel.length || !fenetre) return;
      const n = sel.length;
      $("#cm-n").textContent = n > 1 ? `ces ${n} joueurs` : "ce joueur";
      const liste = $("#cm-list");
      liste.replaceChildren(...sel.map((c) => {
        const r = c.closest("tr");
        const li = document.createElement("li");
        li.className = r.className.split(" ").filter((k) => k.startsWith("pos-")).join(" ");
        const num = document.createElement("b");
        num.textContent = r.dataset.numero || "–";
        li.append(num, $(".ef-name strong", r).textContent);
        return li;
      }));
      $("#cm-ids").replaceChildren(...sel.map((c) => Object.assign(document.createElement("input"), { type: "hidden", name: "ids", value: c.value })));
      $("#cm-retour").value = queryFiltres();
      window.yallaCouche?.ouvrir(fenetre);
    });
    formSuppr?.addEventListener("submit", () => { $('button[type="submit"]', formSuppr).disabled = true; });
  }

  appliquer({ garderLimite: true });
})();
