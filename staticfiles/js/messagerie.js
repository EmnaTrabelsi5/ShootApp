/* =========================================================
   YALLA • Messagerie du club : liste, discussion, polling JSON
   ========================================================= */
(() => {
  "use strict";
  const racine = document.querySelector("[data-msg]");
  if (!racine) return;

  const CFG = JSON.parse(document.getElementById("config-messagerie").textContent);
  const MOI = CFG.moi;
  const CSRF = racine.querySelector("[name=csrfmiddlewaretoken]")?.value || "";
  const $ = (s, el = document) => el.querySelector(s);
  const url = (gabarit, id) => gabarit.replace("/0/", `/${id}/`);
  const POLL_FIL = 2500, POLL_LISTE = 4000, POLL_CACHE = 12000;

  const SVG = (p, extra = "") => `<svg class="lucide" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"${extra}>${p}</svg>`;
  const IC = {
    sourire: SVG('<circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><line x1="9" x2="9.01" y1="9" y2="9"/><line x1="15" x2="15.01" y1="9" y2="9"/>'),
    repondre: SVG('<polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/>'),
    poubelle: SVG('<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'),
    sourdine: SVG('<path d="M8.7 3A6 6 0 0 1 18 8a21.3 21.3 0 0 0 .6 5"/><path d="M17 17H3s3-2 3-9a4.67 4.67 0 0 1 .3-1.7"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/><path d="m2 2 20 20"/>'),
    fichier: SVG('<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'),
    x: SVG('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
    coche: SVG('<path d="M20 6 9 17l-5-5"/>'),
  };

  /* ---------- Éléments ---------- */
  const el = {
    convs: $("[data-convs]"), recherche: $("[data-recherche]"), enligne: $("[data-enligne]"), enligneRang: $("[data-enligne-rang]"),
    accueil: $("[data-accueil]"), discussion: $("[data-discussion]"),
    teteAvatar: $("[data-tete-avatar]"), teteTitre: $("[data-tete-titre]"), teteStatut: $("[data-tete-statut]"),
    infos: $("[data-infos]"), scroll: $("[data-scroll]"), flux: $("[data-flux]"), plus: $("[data-action=plus]"),
    ecrit: $("[data-ecrit]"), ecritTxt: $("[data-ecrit-txt]"),
    saisie: $("[data-saisie]"), texte: $("[data-texte]"), envoyer: $("[data-envoyer]"), fichier: $("[data-fichier]"),
    reponse: $("[data-reponse]"), reponseTitre: $("[data-reponse-titre]"), reponseTxt: $("[data-reponse-txt]"),
    piece: $("[data-piece]"), pieceApercu: $("[data-piece-apercu]"), pieceNom: $("[data-piece-nom]"),
    emojis: $("[data-emojis]"), sourdine: $("[data-action=sourdine]"), btnInfos: $("[data-action=infos]"),
    dialog: $("[data-dialog]"), dq: $("[data-dialog-q]"), dliste: $("[data-dialog-liste]"), dchoisis: $("[data-choisis]"),
    dnomBloc: $("[data-dialog-nom-bloc]"), dnom: $("[data-dialog-nom]"), dok: $("[data-dialog-ok]"),
  };

  /* ---------- État ---------- */
  const S = {
    convs: [], courant: null, info: null, messages: new Map(), depuis: null, plusAnciens: false,
    reponse: null, piece: null, envoiEnCours: false, signatureFil: "", dernierEcrit: 0, palette: null,
    choisis: new Map(),
  };

  /* ---------- Outils ---------- */
  const echap = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const COULEURS = ["#0b6b3a", "#15803d", "#3f7d12", "#0e7490", "#7c3aed", "#b45309", "#be123c", "#1d4ed8", "#4d7c0f", "#a16207"];
  const couleur = (id) => COULEURS[Math.abs(Number(id) || 0) % COULEURS.length];

  function avatar(u, taille, enLigne = u?.en_ligne) {
    if (!u) return "";
    const style = `--av:${couleur(u.id)}${taille ? `;--t:${taille}px` : ""}`;
    const contenu = u.photo ? `<img src="${echap(u.photo)}" alt="" loading="lazy">` : echap(u.initiales);
    return `<span class="msg-av${enLigne ? " en-ligne" : ""}" style="${style}" title="${echap(u.nom)}">${contenu}</span>`;
  }
  function avatarConv(c, taille) {
    if (c.est_groupe) {
      const [a, b] = c.membres;
      return `<span class="msg-av msg-av-groupe${c.en_ligne ? " en-ligne" : ""}" style="--t:${taille}px">${avatar(a, 0, false)}${avatar(b || MOI, 0, false)}</span>`;
    }
    return avatar(c.membres[0], taille, c.en_ligne);
  }

  function relatif(iso, court = true) {
    if (!iso) return "";
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return court ? "maintenant" : "à l'instant";
    if (s < 3600) return `${Math.floor(s / 60)} min`;
    if (s < 86400) return `${Math.floor(s / 3600)} h`;
    if (s < 7 * 86400) return `${Math.floor(s / 86400)} j`;
    return `${Math.floor(s / (7 * 86400))} sem`;
  }
  const heure = (d) => d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  const memeJour = (a, b) => a.toDateString() === b.toDateString();
  function libelleSeparateur(d) {
    const auj = new Date();
    const hier = new Date(); hier.setDate(auj.getDate() - 1);
    if (memeJour(d, auj)) return `Aujourd'hui ${heure(d)}`;
    if (memeJour(d, hier)) return `Hier ${heure(d)}`;
    const opts = (auj - d) < 6 * 86400000 ? { weekday: "long" } : { weekday: "short", day: "numeric", month: "long", year: d.getFullYear() !== auj.getFullYear() ? "numeric" : undefined };
    return `${d.toLocaleDateString("fr-FR", opts)} ${heure(d)}`.replace(/^./, (c) => c.toUpperCase());
  }
  function statutPresence(u) {
    if (u.en_ligne) return "En ligne";
    if (!u.actif_le) return "";
    return `Actif il y a ${relatif(u.actif_le, false).replace("à l'instant", "1 min")}`;
  }
  const taille = (o) => (o > 1048576 ? `${(o / 1048576).toFixed(1)} Mo` : `${Math.max(1, Math.round(o / 1024))} Ko`);
  const emojiSeul = (t) => /^(\p{Extended_Pictographic}|\p{Emoji_Component}|‍|️|\s){1,8}$/u.test(t) && /\p{Extended_Pictographic}/u.test(t) && [...t.replace(/\s/g, "")].length <= 6;
  function lier(texte) {
    return echap(texte).replace(/\bhttps?:\/\/[^\s<]+/g, (u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`);
  }

  function toast(texte, erreur = true) {
    const box = document.querySelector(".toasts");
    if (!box) return alert(texte);
    const t = document.createElement("div");
    t.className = `toast ${erreur ? "toast-error" : ""}`;
    t.innerHTML = `${erreur ? IC.x : IC.coche}<span>${echap(texte)}</span>`;
    box.appendChild(t);
    setTimeout(() => t.remove(), 4000);
  }

  async function requete(adresse, options = {}) {
    const opts = { credentials: "same-origin", headers: { Accept: "application/json" }, ...options };
    if (opts.method === "POST") opts.headers["X-CSRFToken"] = CSRF;
    const r = await fetch(adresse, opts);
    if (r.status === 401) { location.href = `/connexion/?next=${encodeURIComponent(location.pathname)}`; throw new Error("401"); }
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Object.assign(new Error(d.erreur || `Erreur ${r.status}`), { statut: r.status });
    return d;
  }
  const poster = (adresse, donnees) => {
    const corps = donnees instanceof FormData ? donnees : new URLSearchParams(donnees || {});
    return requete(adresse, { method: "POST", body: corps });
  };

  /* =========================================================
     Liste des conversations
     ========================================================= */
  function apercuConv(c) {
    if (c.ecrit.length) return c.est_groupe ? `${c.ecrit[0]} écrit…` : "Écrit…";
    if (c.non_lus > 1) return `${c.non_lus > 4 ? "4+" : c.non_lus} nouveaux messages`;
    const prefixe = c.apercu_moi ? "Vous : " : c.apercu_auteur ? `${c.apercu_auteur} : ` : "";
    return prefixe + c.apercu;
  }

  function afficherListe() {
    const q = el.recherche.value.trim().toLowerCase();
    const liste = S.convs.filter((c) => !q || c.titre.toLowerCase().includes(q) || c.membres.some((m) => m.nom.toLowerCase().includes(q) || m.role.toLowerCase().includes(q)));
    if (!S.convs.length) {
      el.convs.innerHTML = `<p class="msg-convs-vide">Aucune discussion pour l'instant.<br>Clique sur le crayon pour écrire à quelqu'un.</p>`;
      return;
    }
    if (!liste.length) { el.convs.innerHTML = `<p class="msg-convs-vide">Aucune discussion ne correspond à « ${echap(q)} ».</p>`; return; }
    el.convs.innerHTML = liste.map((c) => `
      <a class="msg-conv${c.non_lus ? " non-lu" : ""}${c.id === S.courant ? " courant" : ""}${c.sourdine ? " sourdine" : ""}${c.ecrit.length ? " ecrit" : ""}"
         href="${c.url}" data-conv="${c.id}" role="listitem">
        ${avatarConv(c, 54)}
        <span class="msg-conv-txt">
          <span class="msg-conv-titre">${echap(c.titre)}</span>
          <span class="msg-conv-ligne"><span class="msg-conv-apercu">${echap(apercuConv(c))}</span><time datetime="${c.dernier_le}">${relatif(c.dernier_le)}</time></span>
        </span>
        <span class="msg-conv-marques">${c.sourdine ? IC.sourdine : ""}${c.non_lus ? '<span class="msg-point-bleu" aria-label="Non lu"></span>' : ""}</span>
      </a>`).join("");
  }

  function afficherEnLigne(utilisateurs) {
    el.enligne.hidden = !utilisateurs.length;
    el.enligneRang.innerHTML = utilisateurs.map((u) => `
      <button type="button" class="msg-enligne-item" data-ecrire-a="${u.id}" title="Écrire à ${echap(u.nom)} (${echap(u.role)})">
        ${avatar(u, 54, true)}<small>${echap(u.prenom)}</small>
      </button>`).join("");
  }

  async function chargerListe() {
    try {
      const d = await requete(CFG.urls.conversations);
      S.convs = d.conversations;
      afficherListe();
      afficherEnLigne(d.en_ligne);
      window.yallaBadgeMessages?.(d.non_lus);
      document.title = d.non_lus ? `(${d.non_lus}) Messages • YALLA` : "Messages • YALLA";
    } catch (e) { /* hors ligne : on réessaie au prochain tour */ }
  }

  /* =========================================================
     Discussion
     ========================================================= */
  function ouvrir(id, { historique = true } = {}) {
    id = Number(id);
    if (!id) return fermer(historique);
    if (S.courant !== id) {
      S.courant = id; S.info = null; S.messages = new Map(); S.depuis = null; S.signatureFil = "";
      annulerReponse(); retirerPiece(); el.texte.value = ""; majEnvoyer();
      el.flux.innerHTML = '<div class="msg-chargement"><span></span><span></span><span></span></div>';
      el.infos.hidden = true; el.btnInfos.setAttribute("aria-expanded", "false");
      const c = S.convs.find((x) => x.id === id);
      if (c) { c.non_lus = 0; enTete({ titre: c.titre, est_groupe: c.est_groupe, sourdine: c.sourdine, membres: [MOI, ...c.membres] }); }
    }
    el.accueil.hidden = true; el.discussion.hidden = false; racine.classList.add("voir-fil");
    if (historique && location.pathname !== url(CFG.urls.conversation, id)) history.pushState({ id }, "", url(CFG.urls.conversation, id));
    afficherListe();
    chargerFil(true);
    setTimeout(() => el.texte.focus(), 50);
  }

  function fermer(historique = true) {
    S.courant = null;
    el.discussion.hidden = true; el.accueil.hidden = false; racine.classList.remove("voir-fil");
    if (historique && location.pathname !== CFG.urls.boite) history.pushState({}, "", CFG.urls.boite);
    afficherListe();
  }

  function enTete(info) {
    const autres = info.membres.filter((m) => m.id !== MOI.id);
    const enLigne = autres.filter((m) => m.en_ligne);
    if (info.est_groupe) {
      el.teteAvatar.innerHTML = avatarConv({ est_groupe: true, membres: autres, en_ligne: enLigne.length > 0 }, 44);
    } else {
      el.teteAvatar.innerHTML = avatar(autres[0], 44);
    }
    el.teteTitre.textContent = info.titre;
    let statut;
    if (info.ecrit?.length) statut = info.est_groupe ? `${info.ecrit.join(", ")} ${info.ecrit.length > 1 ? "écrivent" : "écrit"}…` : "En train d'écrire…";
    else if (info.est_groupe) statut = `${info.membres.length} membres${enLigne.length ? ` · ${enLigne.length} en ligne` : ""}`;
    else if (autres[0]) statut = [autres[0].role, statutPresence(autres[0])].filter(Boolean).join(" · ");
    el.teteStatut.textContent = statut || "";
    el.teteStatut.classList.toggle("vert", Boolean(info.ecrit?.length || (!info.est_groupe && autres[0]?.en_ligne)));
    el.sourdine.setAttribute("aria-pressed", String(Boolean(info.sourdine)));
    el.sourdine.title = info.sourdine ? "Réactiver les notifications" : "Mettre en sourdine";
    el.infos.innerHTML = `<h3>${info.est_groupe ? "Membres du groupe" : "Infos"}</h3>` + info.membres.map((m) => `
      <div class="msg-membre">${avatar(m, 36)}<div><b>${echap(m.id === MOI.id ? `${m.nom} (vous)` : m.nom)}</b><small>${echap([m.role, m.id === MOI.id ? "" : statutPresence(m)].filter(Boolean).join(" · "))}</small></div></div>`).join("");
  }

  const presDuBas = () => el.scroll.scrollHeight - el.scroll.scrollTop - el.scroll.clientHeight < 120;
  const versLeBas = () => { el.scroll.scrollTop = el.scroll.scrollHeight; };

  async function chargerFil(initial = false) {
    const id = S.courant;
    if (!id) return;
    const params = new URLSearchParams({ actif: document.hidden ? "0" : "1" });
    if (S.depuis && !initial) params.set("depuis", S.depuis);
    try {
      const d = await requete(`${url(CFG.urls.detail, id)}?${params}`);
      if (id !== S.courant) return;
      if (initial || !S.depuis) S.plusAnciens = d.plus_anciens;
      S.depuis = d.maintenant;
      S.info = d.conversation;
      let nouveaux = 0;
      d.messages.forEach((m) => { if (!S.messages.has(m.id)) nouveaux++; S.messages.set(m.id, m); });
      enTete(S.info);
      const etaitEnBas = presDuBas();
      afficherFil(initial ? 0 : nouveaux);
      if (initial || (nouveaux && etaitEnBas)) versLeBas();
      const c = S.convs.find((x) => x.id === id);
      if (c && c.non_lus && !document.hidden) { c.non_lus = 0; afficherListe(); }
    } catch (e) {
      if (e.statut === 404) { toast("Cette conversation n'existe pas ou tu n'en fais pas partie."); fermer(); }
    }
  }

  async function chargerPlusAnciens() {
    const premier = Math.min(...S.messages.keys());
    if (!isFinite(premier)) return;
    const hauteurAvant = el.scroll.scrollHeight;
    const d = await requete(`${url(CFG.urls.detail, S.courant)}?avant=${premier}`);
    d.messages.forEach((m) => S.messages.set(m.id, m));
    S.plusAnciens = d.plus_anciens;
    afficherFil(0, true);
    el.scroll.scrollTop = el.scroll.scrollHeight - hauteurAvant;
  }

  function trier() {
    return [...S.messages.values()].sort((a, b) => (a.cree_le < b.cree_le ? -1 : a.cree_le > b.cree_le ? 1 : a.id - b.id));
  }

  function texteVu(liste) {
    const dernier = liste[liste.length - 1];
    if (!dernier || !dernier.moi || dernier.supprime || !S.info) return "";
    const lecteurs = S.info.lectures.filter((l) => l.lu_le && l.lu_le >= dernier.cree_le);
    if (!S.info.est_groupe) return lecteurs.length ? `Vu ${relatif(lecteurs[0].lu_le) === "maintenant" ? "" : `il y a ${relatif(lecteurs[0].lu_le)}`}`.trim() : "Envoyé";
    if (!lecteurs.length) return "Envoyé";
    if (lecteurs.length === S.info.lectures.length && lecteurs.length > 3) return "Vu par tout le monde";
    return `Vu par ${lecteurs.map((l) => l.prenom).join(", ")}`;
  }

  function afficherFil(nbNouveaux = 0, force = false) {
    const liste = trier();
    const vu = texteVu(liste);
    const ecrit = S.info?.ecrit || [];
    // On ne reconstruit le fil que si quelque chose a changé (évite de perdre le survol)
    const signature = JSON.stringify([liste.map((m) => [m.id, m.supprime, m.reactions]), vu, S.plusAnciens, S.palette]);
    el.ecrit.hidden = !ecrit.length;
    el.ecritTxt.textContent = ecrit.length && S.info.est_groupe ? `${ecrit.join(", ")} ${ecrit.length > 1 ? "écrivent" : "écrit"}…` : "";
    if (!force && signature === S.signatureFil) return;
    S.signatureFil = signature;
    el.plus.hidden = !S.plusAnciens;

    if (!liste.length) {
      const autres = (S.info?.membres || []).filter((m) => m.id !== MOI.id);
      el.flux.innerHTML = `<div class="msg-accueil" style="padding:40px 10px">${S.info?.est_groupe ? avatarConv({ est_groupe: true, membres: autres }, 84) : avatar(autres[0], 84)}<h2>${echap(S.info?.titre || "")}</h2><p>Dis bonjour 👋 C'est le début de votre discussion.</p></div>`;
      return;
    }
    const membres = new Map((S.info?.membres || []).map((m) => [m.id, m]));
    let html = "";
    liste.forEach((m, i) => {
      const prec = liste[i - 1], suiv = liste[i + 1];
      const d = new Date(m.cree_le);
      const coupure = !prec || d - new Date(prec.cree_le) > 30 * 60000 || !memeJour(d, new Date(prec.cree_le));
      if (coupure) html += `<div class="msg-separateur">${echap(libelleSeparateur(d))}</div>`;
      const debut = coupure || prec.auteur_id !== m.auteur_id || d - new Date(prec.cree_le) > 5 * 60000 || m.reponse_a;
      const fin = !suiv || suiv.auteur_id !== m.auteur_id || new Date(suiv.cree_le) - d > 5 * 60000 || suiv.reponse_a
        || new Date(suiv.cree_le) - d > 30 * 60000 || !memeJour(d, new Date(suiv.cree_le));
      html += ligneMessage(m, { debut, fin, auteur: membres.get(m.auteur_id), nouveau: i >= liste.length - nbNouveaux, dernier: i === liste.length - 1 ? vu : "" });
    });
    el.flux.innerHTML = html;
    el.flux.querySelectorAll("img").forEach((img) => img.addEventListener("load", () => { if (presDuBas()) versLeBas(); }, { once: true }));
  }

  function ligneMessage(m, { debut, fin, auteur, nouveau, dernier }) {
    const classes = ["msg-ligne", m.moi ? "moi" : "", debut ? "debut" : "", fin ? "fin" : "", nouveau ? "nouveau" : "", S.palette === m.id ? "menu-ouvert" : ""].filter(Boolean).join(" ");
    const titre = new Date(m.cree_le).toLocaleString("fr-FR", { dateStyle: "full", timeStyle: "short" });
    let citation = "";
    if (m.reponse_a && !m.supprime) {
      const r = m.reponse_a;
      const qui = m.moi ? (r.moi ? "Vous vous êtes répondu" : `Vous avez répondu à ${r.auteur}`)
        : (r.moi ? `${m.auteur} vous a répondu` : r.auteur_id === m.auteur_id ? `${m.auteur} s'est répondu` : `${m.auteur} a répondu à ${r.auteur}`);
      citation = `<div class="msg-citation"><small>${IC.repondre}${echap(qui)}</small><button type="button" data-aller="${r.id}">${echap(r.apercu)}</button></div>`;
    }
    let contenu = "";
    if (m.supprime) {
      contenu = `<div class="msg-bulle supprime">${m.moi ? "Vous avez supprimé un message" : "Message supprimé"}</div>`;
    } else {
      const p = m.piece_jointe;
      if (p && p.image) contenu += `<a class="msg-image" href="${p.url}" target="_blank" rel="noopener"><img src="${p.url}" alt="${echap(p.nom)}" loading="lazy"></a>`;
      else if (p) contenu += `<a class="msg-fichier" href="${p.url}" download="${echap(p.nom)}">${IC.fichier}<span><b>${echap(p.nom)}</b><small>${taille(p.taille)} · Télécharger</small></span></a>`;
      if (m.texte) contenu += `<div class="msg-bulle${emojiSeul(m.texte) ? " emoji-seul" : ""}">${lier(m.texte)}</div>`;
    }
    const reactions = m.reactions.length ? `<div class="msg-reactions">${m.reactions.map((r) => `
      <button type="button" class="${r.moi ? "moi" : ""}" data-reagir="${m.id}" data-emoji="${echap(r.emoji)}" title="${echap(r.noms.join(", "))}">${r.emoji}${r.n > 1 ? `<b>${r.n}</b>` : ""}</button>`).join("")}</div>` : "";
    const actions = m.supprime ? "" : `<div class="msg-actions">
        <button type="button" data-palette="${m.id}" title="Réagir" aria-label="Réagir">${IC.sourire}</button>
        <button type="button" data-repondre="${m.id}" title="Répondre" aria-label="Répondre">${IC.repondre}</button>
        ${m.moi ? `<button type="button" data-supprimer="${m.id}" title="Supprimer" aria-label="Supprimer">${IC.poubelle}</button>` : ""}
      </div>`;
    const maReaction = m.reactions.find((r) => r.moi)?.emoji;
    const palette = S.palette === m.id ? `<div class="msg-palette" role="menu">${CFG.emojis_reaction.map((e) => `<button type="button" class="${e === maReaction ? "moi" : ""}" data-reagir="${m.id}" data-emoji="${e}" aria-label="Réagir ${e}">${e}</button>`).join("")}</div>` : "";
    const nomAuteur = S.info?.est_groupe && !m.moi && debut ? `<span class="msg-auteur">${echap(m.auteur)}</span>` : "";
    return `
      <div class="${classes}" id="m${m.id}" data-id="${m.id}">
        ${m.moi ? "" : avatar(auteur || { id: m.auteur_id, initiales: m.auteur.slice(0, 2).toUpperCase(), nom: m.auteur }, 30, false)}
        <div class="msg-corps" title="${echap(titre)}">${nomAuteur}${citation}${contenu}${reactions}${dernier ? `<span class="msg-statut">${echap(dernier)}</span>` : ""}</div>
        ${actions}${palette}
      </div>`;
  }

  /* ---------- Envoi ---------- */
  function majEnvoyer() {
    el.envoyer.disabled = S.envoiEnCours || (!el.texte.value.trim() && !S.piece);
    el.texte.style.height = "auto";
    el.texte.style.height = `${Math.min(el.texte.scrollHeight, 140)}px`;
    el.texte.style.overflowY = el.texte.scrollHeight > 140 ? "auto" : "hidden";
  }

  async function envoyer() {
    const texte = el.texte.value.trim();
    if ((!texte && !S.piece) || S.envoiEnCours || !S.courant) return;
    const fd = new FormData();
    fd.append("texte", texte);
    if (S.piece) fd.append("fichier", S.piece);
    if (S.reponse) fd.append("reponse_a", S.reponse.id);
    S.envoiEnCours = true; majEnvoyer();
    const sauvegarde = { texte: el.texte.value, reponse: S.reponse, piece: S.piece };
    el.texte.value = ""; annulerReponse(); retirerPiece(); el.emojis.hidden = true; majEnvoyer();
    try {
      const d = await poster(url(CFG.urls.envoyer, S.courant), fd);
      S.messages.set(d.message.id, d.message);
      afficherFil(1);
      versLeBas();
      chargerListe();
    } catch (e) {
      toast(e.message || "Le message n'a pas pu être envoyé.");
      el.texte.value = sauvegarde.texte;
      if (sauvegarde.reponse) repondre(sauvegarde.reponse.id);
      if (sauvegarde.piece) choisirPiece(sauvegarde.piece);
    } finally {
      S.envoiEnCours = false; majEnvoyer(); el.texte.focus();
    }
  }

  function signalerEcriture() {
    const t = Date.now();
    if (!S.courant || t - S.dernierEcrit < 3000 || !el.texte.value.trim()) return;
    S.dernierEcrit = t;
    poster(url(CFG.urls.ecrit, S.courant)).catch(() => {});
  }

  /* ---------- Répondre / pièce jointe ---------- */
  function repondre(id) {
    const m = S.messages.get(Number(id));
    if (!m) return;
    S.reponse = m;
    el.reponse.hidden = false;
    el.reponseTitre.textContent = m.moi ? "Réponse à vous-même" : `Réponse à ${m.auteur}`;
    el.reponseTxt.textContent = m.texte || (m.piece_jointe ? (m.piece_jointe.image ? "📷 Photo" : `📎 ${m.piece_jointe.nom}`) : "");
    el.texte.focus();
  }
  function annulerReponse() { S.reponse = null; el.reponse.hidden = true; }

  function choisirPiece(f) {
    if (!f) return;
    if (f.size > CFG.taille_max) { toast("Fichier trop lourd (10 Mo maximum)."); el.fichier.value = ""; return; }
    S.piece = f;
    el.piece.hidden = false;
    el.pieceNom.textContent = `${f.name} · ${taille(f.size)}`;
    if (f.type.startsWith("image/")) {
      el.pieceApercu.innerHTML = `<img alt="" src="${URL.createObjectURL(f)}">`;
    } else el.pieceApercu.innerHTML = IC.fichier;
    majEnvoyer();
    el.texte.focus();
  }
  function retirerPiece() { S.piece = null; el.fichier.value = ""; el.piece.hidden = true; el.pieceApercu.innerHTML = ""; majEnvoyer(); }

  /* ---------- Réactions / suppression ---------- */
  async function reagir(id, emoji) {
    S.palette = null;
    try {
      const d = await poster(url(CFG.urls.reagir, id), { emoji });
      S.messages.set(d.message.id, d.message);
      afficherFil();
    } catch (e) { toast(e.message); }
  }
  async function supprimer(id) {
    if (!confirm("Supprimer ce message pour tout le monde ?")) return;
    try {
      const d = await poster(url(CFG.urls.supprimer, id));
      S.messages.set(d.message.id, d.message);
      afficherFil();
      chargerListe();
    } catch (e) { toast(e.message); }
  }

  /* =========================================================
     Popup « Nouveau message »
     ========================================================= */
  let minuterieRecherche;
  async function chercher() {
    const d = await requete(`${CFG.urls.utilisateurs}?q=${encodeURIComponent(el.dq.value)}`);
    el.dliste.innerHTML = d.utilisateurs.length ? d.utilisateurs.map((u) => `
      <button type="button" class="msg-choix" role="option" aria-selected="${S.choisis.has(u.id)}" data-choix='${echap(JSON.stringify(u))}'>
        ${avatar(u, 44)}<span class="msg-choix-txt"><b>${echap(u.nom)}</b><small>${echap([u.role, u.en_ligne ? "En ligne" : ""].filter(Boolean).join(" · "))}</small></span>
        <span class="msg-coche">${IC.coche}</span>
      </button>`).join("") : `<p class="msg-convs-vide">Personne ne correspond à « ${echap(el.dq.value)} ».</p>`;
  }
  function majDialog() {
    el.dchoisis.innerHTML = [...S.choisis.values()].map((u) => `<button type="button" data-retirer-choix="${u.id}" title="Retirer">${echap(u.prenom)}${IC.x}</button>`).join("");
    const n = S.choisis.size;
    el.dnomBloc.hidden = n < 2;
    el.dok.disabled = n === 0;
    el.dok.textContent = n >= 2 ? `Créer le groupe (${n + 1})` : "Discuter";
    el.dliste.querySelectorAll("[data-choix]").forEach((b) => b.setAttribute("aria-selected", String(S.choisis.has(JSON.parse(b.dataset.choix).id))));
  }
  function ouvrirDialog() {
    S.choisis.clear(); el.dq.value = ""; el.dnom.value = ""; majDialog();
    el.dialog.showModal ? el.dialog.showModal() : el.dialog.setAttribute("open", "");
    chercher().then(() => el.dq.focus());
  }
  async function demarrer(ids, nom = "") {
    try {
      const d = await requete(CFG.urls.nouvelle, {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": CSRF },
        body: JSON.stringify({ membres: ids, nom }),
      });
      el.dialog.open && el.dialog.close();
      await chargerListe();
      ouvrir(d.id);
    } catch (e) { toast(e.message); }
  }

  /* =========================================================
     Événements
     ========================================================= */
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-action],[data-conv],[data-palette],[data-reagir],[data-repondre],[data-supprimer],[data-aller],[data-ecrire-a],[data-choix],[data-retirer-choix]");
    if (!t) {
      if (S.palette && !e.target.closest(".msg-palette")) { S.palette = null; afficherFil(); }
      if (!el.emojis.hidden && !e.target.closest("[data-emojis]")) el.emojis.hidden = true;
      if (!el.infos.hidden && !e.target.closest("[data-infos]")) { el.infos.hidden = true; el.btnInfos.setAttribute("aria-expanded", "false"); }
      return;
    }
    const d = t.dataset;
    if (d.conv) { if (e.ctrlKey || e.metaKey) return; e.preventDefault(); ouvrir(d.conv); return; }
    if (d.palette) { S.palette = S.palette === Number(d.palette) ? null : Number(d.palette); afficherFil(); return; }
    if (d.reagir) { reagir(d.reagir, d.emoji); return; }
    if (d.repondre) { repondre(d.repondre); return; }
    if (d.supprimer) { supprimer(d.supprimer); return; }
    if (d.aller) {
      const cible = document.getElementById(`m${d.aller}`);
      if (cible) { cible.scrollIntoView({ behavior: "smooth", block: "center" }); cible.animate?.([{ background: "rgba(212,255,58,.45)" }, { background: "transparent" }], { duration: 1400 }); }
      else toast("Ce message est plus ancien : affiche les messages précédents.", false);
      return;
    }
    if (d.ecrireA) { demarrer([Number(d.ecrireA)]); return; }
    if (d.choix) {
      const u = JSON.parse(d.choix);
      S.choisis.has(u.id) ? S.choisis.delete(u.id) : S.choisis.set(u.id, u);
      majDialog(); el.dq.focus(); return;
    }
    if (d.retirerChoix) { S.choisis.delete(Number(d.retirerChoix)); majDialog(); return; }
    switch (d.action) {
      case "nouveau": ouvrirDialog(); break;
      case "fermer-dialog": el.dialog.close(); break;
      case "retour": fermer(); break;
      case "plus": chargerPlusAnciens(); break;
      case "annuler-reponse": annulerReponse(); break;
      case "retirer-piece": retirerPiece(); break;
      case "emoji": el.emojis.hidden = !el.emojis.hidden; break;
      case "infos": el.infos.hidden = !el.infos.hidden; el.btnInfos.setAttribute("aria-expanded", String(!el.infos.hidden)); break;
      case "sourdine":
        poster(url(CFG.urls.sourdine, S.courant)).then((r) => {
          if (S.info) S.info.sourdine = r.sourdine;
          el.sourdine.setAttribute("aria-pressed", String(r.sourdine));
          toast(r.sourdine ? "Conversation en sourdine : elle ne compte plus dans le badge." : "Notifications réactivées.", false);
          chargerListe();
        }).catch((err) => toast(err.message));
        break;
    }
  });

  el.emojis.innerHTML = CFG.emojis.map((e) => `<button type="button" data-inserer="${e}">${e}</button>`).join("");
  el.emojis.addEventListener("click", (e) => {
    const b = e.target.closest("[data-inserer]");
    if (!b) return;
    const { selectionStart: a, selectionEnd: z, value } = el.texte;
    el.texte.value = value.slice(0, a) + b.dataset.inserer + value.slice(z);
    el.texte.selectionStart = el.texte.selectionEnd = a + b.dataset.inserer.length;
    el.texte.focus(); majEnvoyer();
  });

  el.texte.addEventListener("input", () => { majEnvoyer(); signalerEcriture(); });
  el.texte.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); envoyer(); }
    if (e.key === "Escape") { annulerReponse(); el.emojis.hidden = true; }
  });
  el.texte.addEventListener("paste", (e) => {
    const f = [...(e.clipboardData?.files || [])][0];
    if (f) { e.preventDefault(); choisirPiece(f); }
  });
  el.saisie.addEventListener("submit", (e) => { e.preventDefault(); envoyer(); });
  el.fichier.addEventListener("change", () => choisirPiece(el.fichier.files[0]));
  el.scroll.addEventListener("dragover", (e) => e.preventDefault());
  el.scroll.addEventListener("drop", (e) => { e.preventDefault(); choisirPiece(e.dataTransfer.files[0]); });
  el.recherche.addEventListener("input", afficherListe);
  el.dq.addEventListener("input", () => { clearTimeout(minuterieRecherche); minuterieRecherche = setTimeout(chercher, 200); });
  el.dq.addEventListener("keydown", (e) => {
    if (e.key === "Backspace" && !el.dq.value && S.choisis.size) { S.choisis.delete([...S.choisis.keys()].pop()); majDialog(); }
  });
  el.dok.addEventListener("click", () => demarrer([...S.choisis.keys()], el.dnom.value));
  el.dialog.addEventListener("click", (e) => { if (e.target === el.dialog) el.dialog.close(); });
  window.addEventListener("popstate", () => {
    const m = location.pathname.match(/\/messages\/(\d+)\/?$/);
    m ? ouvrir(m[1], { historique: false }) : fermer(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && S.palette) { S.palette = null; afficherFil(); }
  });

  /* ---------- Polling ---------- */
  function boucle(fn, delai) {
    const tour = async () => {
      await fn();
      setTimeout(tour, document.hidden ? POLL_CACHE : delai);
    };
    setTimeout(tour, delai);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { chargerListe(); chargerFil(); } });

  /* ---------- Démarrage ---------- */
  chargerListe().then(() => { if (CFG.conversation) ouvrir(CFG.conversation, { historique: false }); });
  boucle(() => chargerFil(), POLL_FIL);
  boucle(chargerListe, POLL_LISTE);
})();
