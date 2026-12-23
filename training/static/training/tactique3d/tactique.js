/* Simulateur : joue le plan de l'entraîneur sur un vrai terrain, contre onze défenseurs qui réagissent, et signale ce qui ne marche pas.
   Repère du terrain : x de -52,5 (notre but) à 52,5 (but adverse), z de -34 (côté gauche) à 34 (côté droit), en mètres. */
const norme = (a, b) => Math.sqrt(a * a + b * b);
const PAS = 1 / 60, borne = (x, a, b) => Math.min(b, Math.max(a, x)), dist = (a, b) => norme(a.x - b.x, a.z - b.z);
export const enMetres = ([x, y]) => ({ x: borne(+x, 1, 99) * 1.05 - 52.5, z: (borne(+y, 2, 98) - 50) * .68 });
const enPlan = p => `(${Math.round((p.x + 52.5) / 1.05)}, ${Math.round(p.z / .68 + 50)})`;

export const DEPART = { 1: [5, 50], 2: [30, 85], 3: [30, 15], 4: [22, 62], 5: [22, 38], 6: [38, 50], 7: [62, 86], 8: [48, 66], 9: [66, 50], 10: [50, 34], 11: [62, 14] };
export const BLOCS = { bas: 33, median: 22, haut: 9 };      // position de la ligne défensive adverse, en mètres devant le rond central
/* 4-4-2 adverse : [profondeur par rapport à la ligne défensive, couloir] */
const ADVERSE = { 1: null, 2: [0, -19], 4: [0, -6.5], 5: [0, 6.5], 3: [0, 19], 7: [-10, -19], 6: [-10.5, -6], 8: [-10.5, 6], 11: [-10, 19], 9: [-21, -5], 10: [-23, 6] };
/* L'adversaire est très agressif : deux joueurs sur le ballon, marquage au corps, bloc avancé, et un joueur dribblé revient tout de suite. */
export const RAGE = { ligne: -1, marque: 1.5, colle: .75, retour: 6.6, renfort: 2.3, retard: 9, presse: .7, contact: 1.3, patience: .05, allonge: 1.05, dribbles: 6, conduites: 4, pied: .5, appel: .7, large: 1.8, leurre: 2.6, vif: 13, fixe: .16, tous: 1, cote: 3, couvre: 9, ecart: 4.5, approche: 6, battu: 1.7, zone: 0, vue: 1, repli: 6, etage: 1, largeur: 5, jet: 4.5, ligneP: .5, jambe: 1.2, prudence: 0, delai: .3, elan: .2, lire: 1, explose: .7, esquive: 5, repos: .7, place: 1.6, voir: 2.4, oeil: 10, lit: .15, appui: 5, force: 9, nerf: .26 };
const PORTEE = .8;      // un défenseur touche tout ballon au sol qui passe à moins de 80 cm
const allonge = t => { const d = Math.max(0, t - .35); return Math.min(3 * d * d, d * 5); };      // ce qu'il parcourt après avoir vu partir le ballon
const TYPES = ["passe", "conduite", "dribble", "tikitaka", "centre", "tir"], balleAuPied = e => e?.action === "conduite" || e?.action === "dribble";

/** Vérifie la forme du plan rendu par l'IA. Renvoie la liste des erreurs. */
export function verifier(p) {
  const E = [], point = v => Array.isArray(v) && v.length === 2 && v.every(n => Number.isFinite(+n));
  if (!p || !Array.isArray(p.etapes) || !p.etapes.length) return ["Le plan ne contient aucune étape."];
  if (p.etapes.length > 9) E.push("Le plan a plus de 9 étapes : garde les plus importantes.");
  if (p.adversaire && !(p.adversaire in BLOCS)) E.push("adversaire doit valoir bas, median ou haut.");
  for (const [n, v] of Object.entries(p.depart ?? {})) if (!(n in DEPART) || !point(v)) E.push(`Position de départ invalide pour le joueur ${n}.`);
  let porteur = null;
  p.etapes.forEach((e, i) => {
    const N = `Étape ${i + 1}`;
    if (!TYPES.includes(e.action)) return E.push(`${N} : action doit valoir ${TYPES.join(", ")}.`);
    if (!(e.joueur in DEPART)) return E.push(`${N} : joueur doit être un numéro de 1 à 11.`);
    if (porteur !== null && +e.joueur !== porteur) E.push(`${N} : c'est le ${porteur} qui a le ballon, pas le ${e.joueur}.`);
    if (e.action !== "tir" && !point(e.zone)) E.push(`${N} : zone doit être [x, y].`);
    if (e.action === "passe" || e.action === "centre" || e.action === "tikitaka") { if (!(e.vers in DEPART) || (+e.vers === +e.joueur && e.action !== "tikitaka")) E.push(`${N} : vers doit être le numéro d'un autre joueur.`); porteur = +e.vers; } else porteur = +e.joueur;
    if (e.action === "tir" && i < p.etapes.length - 1) E.push(`${N} : le tir doit être la dernière étape.`);
    for (const c of e.courses ?? []) if (!(c.joueur in DEPART) || !point(c.zone)) E.push(`${N} : une course est invalide.`);
  });
  return E;
}

/**
 * Joue le plan contre une défense. Renvoie les trajets, les gestes, les moments du ballon, les fautes du plan (hors-jeu, course trop longue…) et le résultat.
 * defense : { ligne: mètres en plus, decale: glissement latéral, pression: true, marque: numéro suivi de près, lecture: étape dont la passe est anticipée }
 */
export function simuler(plan, defense = {}) {
  const ligne0 = (BLOCS[plan.adversaire] ?? BLOCS.median) + (defense.ligne ?? 0) + (plan.adversaire === "bas" ? 0 : RAGE.ligne), problemes = [], moments = [], legendes = [];
  const joueur = (cle, numero, camp, p) => ({ cle, numero, camp, x: p.x, z: p.z, vx: camp === "nous" ? 1.6 : -.8, vz: 0, ax: 0, az: 0, X: [], Z: [], maison: { ...p }, but: null, gestes: [], porte: [] });
  const A = {}, D = {};
  for (const n in DEPART) A[n] = joueur("a" + n, +n, "nous", enMetres(plan.depart?.[n] ?? DEPART[n]));
  const E = plan.etapes.map((e, k) => ({ ...e, src: k })), ballon = { x: A[E[0].joueur].x, z: A[E[0].joueur].z };
  // le ballon commence dans les pieds de quelqu'un : personne d'autre au même endroit
  const lignes = { x: 0 };
  const placeDef = (n, b) => { if (n === "1") { const dx = 52.5 - b.x, dz = -b.z, l = norme(dx, dz) || 1, r = borne(l * .16, 1.1, 5); return { x: 52.5 - dx / l * r, z: borne(-dz / l * r, -3, 3) }; } const [p, z] = ADVERSE[n]; return { x: lignes.x + p + (p < -15 ? borne(b.x - lignes.x + 19, -9, 9) * .5 : 0), z: borne(z * (b.x > 18 ? .72 : .86) + b.z * .42 + (defense.decale ?? 0), -32, 32) }; };
  const ligne = b => Math.max(ligne0, Math.min(46.5, b.x + 7));
  lignes.x = ligne(ballon); for (const n in ADVERSE) D[n] = joueur("d" + n, +n, "eux", placeDef(n, ballon));
  const T = [...Object.values(A), ...Object.values(D)], champ = Object.values(D).filter(d => d.numero !== 1);
  const B = []; let i = 0, phase = "tenir", t = 0, libre = .35, tk = 0, vol = null, porteur = A[E[0].joueur], entree = -1, attente = 0, fin = null, prise = 0, resultat = null, lecteur = null, garde = null, serre = 0;
  const ballon0 = { ...ballon };

  const temps = (p, q, v = 7.6) => { const d = dist(p, q); if (d < .5) return 0; const vers = ((q.x - p.x) * p.vx + (q.z - p.z) * p.vz) / d; return d / v + .55 * (1 - borne(vers / 7, -.6, 1)); };
  const duree = (e, d) => e.action === "centre" || e.haute ? .45 + d / 25 : Math.max(.38, d / (13.5 + d * .26));
  const horsJeu = () => { const x = Object.values(D).map(d => d.x).sort((a, b) => b - a)[1]; return Math.max(x, ballon.x, 0); };

  function coupe(e, a, b, T1, marge = 0, dans = 0) {      // un défenseur peut-il toucher le ballon avant son arrivée ?
    const L = dist(a, b), haute = e.action === "centre" || e.haute; let pire = null;
    for (const d of champ) {
if (norme(d.x - (a.x + b.x) / 2, d.z - (a.z + b.z) / 2) > L / 2 + 5 + allonge(T1)) continue;
      for (let s = .06; s <= 1; s += .04) {
      const p = { x: a.x + (b.x - a.x) * s, z: a.z + (b.z - a.z) * s }, reste = L * (1 - s);
      if (haute && s > .12 && s < .9) continue;
      const m = PORTEE + marge + (reste < 2.2 ? 0 : allonge(s * T1)) - (dans ? Math.min(norme(d.x + d.vx * dans - p.x, d.z + d.vz * dans - p.z), norme(d.x + d.vx * (dans + Math.min(.6, s * T1)) - p.x, d.z + d.vz * (dans + Math.min(.6, s * T1)) - p.z)) : dist(d, p)); if (m > 0 && (!pire || m > pire.m)) pire = { m, d, p, s };
      } }
    return pire;
  }
  /* ---- l'intelligence de notre équipe : regarder avant de jouer ---- */
  const num = k => (E[Math.min(k, E.length - 1)]?.src ?? 0) + 1;
  /** Note d'une passe de a vers le point z : null si un défenseur peut la couper ou arrive sur le receveur en même temps que le ballon. */
  function sure(e, a, z, r, marge = .45, place = .9) {
    if (Math.abs(z.z) > 32.8 || z.x > 50.5 || z.x < -46) return null;
    const d = dist(a, z), base = duree(e, d), eta = temps(r, z); if (d < 5.5 || eta > base * 1.45 + .75) return null;
    const T1 = borne(eta - .38, base, base * 1.45); if (coupe(e, a, z, T1, marge + RAGE.prudence, .3)) return null;
    let espace = 9; for (const q of champ) espace = Math.min(espace, dist(q, z) - (q.battu > t ? 0 : Math.min(2.2, (T1 + .3) * 1.5)));
    return espace > place ? { z, T1, espace, d } : null;
  }
  const autour = (z, R) => [z, ...R.flatMap(q => [0, 1, 2, 3, 4, 5, 6, 7].map(k => ({ x: z.x + Math.cos(k * Math.PI / 4) * q, z: z.z + Math.sin(k * Math.PI / 4) * q })))];
  const enJeu = z => z.x < Math.max(horsJeu() - .6, ballon.x);
  /** La passe demandée est fermée : même receveur, un peu plus loin, ou ballon levé. */
  function autrePoint(e, r, z) {
    const tir = E[i + 1]?.action === "tir", but = { x: 52.5, z: 0 }; let m = null;
    for (const haute of e.action === "centre" ? [true] : [!!e.haute, !e.haute]) for (const q of [...autour(z, [3, 6, 9]), ...[.75, .5, .3].map(u => ({ x: r.x + (z.x - r.x) * u, z: r.z + (z.z - r.z) * u })), ...autour({ x: r.x + r.vx * .5, z: r.z + r.vz * .5 }, [3, 6])]) {
      if (haute && e.action !== "centre" && dist(porteur, q) < 18) continue; if (tir && dist(q, but) > 18) continue;
      if (r.x > horsJeu() + .1 && q.x > ballon.x) continue;
      const s = sure({ ...e, haute }, porteur, q, r, .45 - .15 * Math.min(2, t - attente), .9 - RAGE.presse * Math.min(2.5, t - attente)); if (!s) continue; const n = Math.min(s.espace, 5) * .9 - dist(q, z) * .25 - (haute !== !!e.haute ? 1 : 0) - (tir ? dist(q, but) * .15 : 0); if (!m || n > m.n) m = { n, z: q, haute };
    }
    return m;
  }
  /** Le coéquipier libre le mieux placé pour recevoir un ballon court. vers : le point où l'équipe veut aller. */
  function soutien(vers, sauf = [], loin = 19, recul = 7) {
    let m = null; const e = { action: "passe" };
    for (const k of Object.values(A)) {
      if (k === porteur || k.numero === 1 || sauf.includes(k)) continue; const l = dist(k, porteur); if (l > loin + 5) continue;
      for (const q of autour({ x: k.x + k.vx * .4, z: k.z + k.vz * .4 }, [3])) {
        if (!enJeu(q)) continue; const s = sure(e, porteur, q, k, E[i]?.action === "tikitaka" ? .3 : .55, E[i]?.action === "tikitaka" ? .55 : .9); if (!s || s.d > loin || dist(q, vers) - dist(porteur, vers) > recul) continue;
        const n = Math.min(s.espace, 6) * .8 + (dist(porteur, vers) - dist(q, vers)) * .28 - Math.abs(s.d - 11) * .12; if (!m || n > m.n) m = { n, k, z: q, espace: s.espace };
      }
    }
    return m;
  }
  const plat = q => [(q.x + 52.5) / 1.05, q.z / .68 + 50]; let relais = 0, dernier = null; const unedeux = new Set();
  /** Passe d'appui : le porteur joue sur un partenaire libre, qui continue l'action ou lui rend le ballon plus loin. */
  function appui(e, urgence) {
    if (!e.auto && !e.tiki) return false;      // on ne rajoute jamais une passe que l'entraîneur n'a pas demandée : seulement pendant un tiki-taka
    if (relais >= 4 || (e.action !== "passe" && unedeux.has(e.src)) || (e.action === "centre" && !urgence)) return false; const r = e.vers && e.action === "passe" ? A[e.vers] : null, z = e.action === "tir" ? { x: 46, z: 0 } : enMetres(e.zone), m = soutien(z, dernier && dernier !== r ? [dernier] : [], 19, urgence ? 12 : 5); if (!m || (m.n < 1.2 && !urgence)) return false;
    relais++; if (!r) unedeux.add(e.src); const p = porteur, a = { action: "passe", auto: true, src: e.src, vers: m.k.numero, zone: plat(m.z), ok: true, texte: r === m.k ? `Le ${p.numero} joue vite sur le ${r.numero}` : r ? `Passe fermée : le ${p.numero} s'appuie sur le ${m.k.numero}` : `Le ${p.numero} joue le une-deux avec le ${m.k.numero}` };
    if (r) { if (m.k === r) E.splice(i, 1, a); else E.splice(i, 0, a); }
    else { const l = dist(p, z) || 1, g = Math.min(l, 9), v = { x: p.x + (z.x - p.x) / l * g, z: p.z + (z.z - p.z) / l * g }; a.courses = [{ joueur: p.numero, zone: plat(v) }]; E.splice(i, 0, a, { action: "passe", auto: true, src: e.src, vers: p.numero, zone: plat(v), texte: `Le ${m.k.numero} remet au ${p.numero}` }); }
    return true;
  }
  /** Tiki-taka : une série de passes courtes vers le partenaire le plus libre, puis le ballon va à celui que l'entraîneur a choisi. */
  function tiki(e) {
    e.reste ??= borne(+e.passes || 4, 2, 7); const z = enMetres(e.zone), but = A[e.vers];
    if (e.reste <= 1) { if (porteur === but) E.splice(i, 1); else E.splice(i, 1, { ...e, action: "passe", tiki: true, texte: `Le ${porteur.numero} trouve le ${but.numero}` }); return true; }
    const m = soutien(z, [...(e.dernier ? [e.dernier] : []), ...(e.reste > 2 ? [but] : [])], 16) ?? soutien(z, [], 20); if (!m) { if (t - attente > 1.6) { E.splice(i, 1, { ...e, action: "passe", tiki: true, texte: `Le ${porteur.numero} trouve le ${but.numero}` }); return porteur !== but || (E.splice(i, 1), true); } return false; }
    e.reste--; e.dernier = porteur; E.splice(i, 0, { action: "passe", auto: true, vite: true, src: e.src, vers: m.k.numero, zone: plat(m.z), ok: true, texte: e.reste === borne(+e.passes || 4, 2, 7) - 1 ? e.texte : `Tiki-taka : le ${porteur.numero} pour le ${m.k.numero}` }); return true;
  }
  /** Ceux qui n'ont pas de course demandée viennent se montrer : 8 à 13 m du ballon, dans un espace, avec une ligne de passe ouverte. */
  function seDemarquer() {
    for (const j of Object.values(A)) j.appel = null; if (phase === "fini") return;
    const src = vol ? vol.b : porteur, L = Object.values(A).filter(j => j !== porteur && j !== vol?.r && !j.but && j.numero !== 1).sort((a, b) => dist(a, src) - dist(b, src)).slice(0, 4), choisis = [];
    for (const j of L) {
      let m = null; for (const q of autour(j, [3, 6])) { const d = dist(q, src); if (d > 22 || Math.abs(q.z) > 32 || !enJeu(q)) continue; let esp = 7; for (const k of champ) esp = Math.min(esp, dist(k, q)); for (const k of choisis) if (dist(k, q) < 7) esp -= 4;
        const n = Math.min(esp, 6) - Math.abs(d - 11) * .35 - (coupe({ action: "passe" }, src, q, duree({}, d), .3) ? 3 : 0) - dist(q, j) * .12; if (!m || n > m.n) m = { n, q }; }
      if (m) { j.appel = m.q; choisis.push(m.q); }
    }
  }
  function geste(j, clip, ti, cible) { const cap = Math.atan2(cible.x - j.x, cible.z - j.z); j.gestes.push({ clip, t: ti, cap }); j.vise = { t: ti, cap }; }
  /** Geste du défenseur qui touche le ballon à l'instant ti : tacle glissé s'il arrive lancé, pied opposé (tacle debout) s'il est en place. */
  function tacler(d, ti, cible, glisse) { d.gestes = d.gestes.filter(g => g.t < ti - .75); geste(d, glisse ? "tacle" + (d.numero % 2 ? "~" : "") : "passe2" + (d.numero % 2 ? "~" : ""), ti, cible); Object.assign(d.gestes.at(-1), glisse ? { def: true } : { def: true, r: 1.5, a: .6 }); if (glisse) d.glisse = { t: ti, cap: d.gestes.at(-1).cap }; }
  let lutte = null, pose = null;
  /** Le défenseur se lance : le porteur l'a-t-il lu ? S'il a de la place d'un côté, il glisse le ballon de ce côté et le tacle passe dans le vide. */
  function esquive(d) {
    const p = porteur, e = E[i], pied = balleAuPied(e); if (!RAGE.esquive || t - (p.esq ?? -9) < RAGE.repos || (p.nEsq ?? 0) >= (e?.action === "dribble" ? RAGE.esquive : pied ? Math.min(2, RAGE.esquive) : 1)) return false;
    const z = e && e.action !== "tir" ? enMetres(e.zone) : { x: 52.5, z: 0 }, l = dist(p, z) || 1, ux = (z.x - p.x) / l, uz = (z.z - p.z) / l; let m = null;
    for (const c of [1, -1]) { const q = { x: p.x + ux * 1.4 - uz * c * 1.9, z: p.z + uz * 1.4 + ux * c * 1.9 }; if (Math.abs(q.z) > 32.3 || q.x > 51) continue; if (((d.x - p.x) * -uz + (d.z - p.z) * ux) * c > .45) continue; const n = Math.min(5, ...champ.filter(k => k !== d).map(k => norme(k.x + k.vx * .4 - q.x, k.z + k.vz * .4 - q.z))); if (n > RAGE.place && (!m || n > m.n)) m = { n, c }; }
    if (!m) return false;
    p.esq = t; p.nEsq = (p.nEsq ?? 0) + 1; const g = dist(d, p) || 1; tacler(d, t + .22, devantLui(p), norme(d.vx, d.vz) > 4.5); d.gestes.at(-1).rate = true; serre = 0; d.contact = 0; d.battu = t + 1.3; d.leurre = t + .4;
    const f = { d, c: m.c, t: t - RAGE.fixe, ux, uz, x: p.x, z: p.z }; d.feinte = f; feintes.push(t); if (pied) feinte = f; p.explose = t + .9; return true;
  }
  /** Où est le ballon qu'il conduit : devant lui, dans le sens de sa course récente, même s'il vient de freiner ou de reculer. */
  const devantLui = p => { const v = norme(p.sx ?? 1, p.sz ?? 0) || 1; return { x: p.x + (p.sx ?? 1) / v * .75, z: p.z + (p.sz ?? 0) / v * .75 }; };
  function armer(e, cible) {
    tk = t + (e.vite ? .3 : .38); phase = "arme"; pose = devantLui(porteur); porteur.elan = { x: cible.x, z: cible.z };
    // on centre et on frappe du pied extérieur au couloir, comme un joueur du bon pied
    const clip = e.action === "tir" ? "frappe2" + (porteur.z < -6 ? "~" : "") : e.action === "centre" || (e.haute && dist(porteur, cible) > 24) ? "frappe" + (porteur.z > 0 ? "~" : "") : "passe2" + ((porteur.numero + i) % 3 === 0 ? "~" : "");
    geste(porteur, clip, tk, cible);
    // le défenseur tout près tend la jambe pour contrer le ballon
    const k = champ.reduce((m, q) => dist(q, porteur) < dist(m, porteur) ? q : m); if (e.action !== "tir" && dist(k, porteur) < 1.7 && !k.gestes.some(g => Math.abs(g.t - tk) < .7)) { const l = dist(porteur, cible) || 1; tacler(k, tk + .26, { x: porteur.x + (cible.x - porteur.x) / l * 1.2, z: porteur.z + (cible.z - porteur.z) / l * 1.2 }, false); k.gestes.at(-1).rate = true; }
  }
  /** Le joueur est-il seul face au but : proche, l'angle ouvert, personne devant lui ni sur lui ? */
  function seul(p, portee) {
    const d = norme(52.5 - p.x, p.z), ouv = Math.atan2(7.32 * (52.5 - p.x), (52.5 - p.x) ** 2 + p.z ** 2 - 13.4) * 180 / Math.PI; if (d > portee || ouv < 22) return false;
    return !champ.some(q => { const s = ((q.x - p.x) * (52.5 - p.x) - (q.z - p.z) * p.z) / (d * d); return dist(q, p) < 1.3 || (s > 0 && s < .95 && norme(q.x - p.x - (52.5 - p.x) * s, q.z - p.z + p.z * s) < 1.2); });
  }
  function tirer(e, instant, tete) {
    const G = D[1], d = norme(52.5 - ballon.x, ballon.z), cote = ballon.z > G.z ? -1 : 1;
    const gene = champ.filter(q => { const s = borne(((q.x - ballon.x) * (52.5 - ballon.x) - q.z * ballon.z + ballon.z * ballon.z) / (d * d || 1), 0, .8), px = ballon.x + (52.5 - ballon.x) * s, pz = ballon.z * (1 - s); return norme(q.x - px, q.z - pz) < (tete ? .7 : .65) && (!tete || dist(q, ballon) < 1.5); });
    const ouverture = Math.atan2(7.32 * (52.5 - ballon.x), (52.5 - ballon.x) ** 2 + ballon.z ** 2 - 13.4) * 180 / Math.PI;
    const proche = champ.reduce((m, q) => Math.min(m, dist(q, ballon)), 99), bloque = gene.reduce((m, q) => !m || dist(q, ballon) < dist(m, ballon) ? q : m, null);
    if (d > 27) problemes.push(`Le tir du ${porteur.numero} part de ${Math.round(d)} m du but : c'est trop loin.`);
    if (bloque && d <= 27) {
      const l = dist(bloque, ballon), T1 = Math.max(.1, l / 23); tacler(bloque, instant + T1, ballon, norme(bloque.vx, bloque.vz) > 3.2 && l > 1.8); moments.push({ type: "tir", t0: instant, t1: instant + T1, de: porteur.cle, contre: bloque.cle, cote, d });
      resultat = { type: "contre", etape: num(i) - 1, par: bloque.numero, zone: enPlan(ballon), texte: `Le ${bloque.numero} adverse se jette devant le ${porteur.numero} et contre le tir.` };
      phase = "fini"; fin = instant + T1 + 1.8; ballon.vise = { x: ballon.x - 5, z: ballon.z + (bloque.z > ballon.z ? 7 : -7), t0: instant + T1, t1: instant + T1 + 1.2, a: { x: bloque.x, z: bloque.z } }; return;
    }
    // seul un défenseur placé entre le tireur et le but, ou collé à son côté de loin, peut le gêner ; de près et l'angle ouvert, il marque
    const colle = champ.some(q => { const g = dist(q, ballon); return g < (d < 12 ? .75 : 1.05) && ((q.x - ballon.x) * (52.5 - ballon.x) - (q.z - ballon.z) * ballon.z) / (g * d || 1) > (d < 12 ? .5 : .15); });
    const but = d < 20 && ouverture > (d < 9 ? 11 : 15) && !colle, T1 = Math.max(.34, d / 23);
    moments.push({ type: "tir", t0: instant, t1: instant + T1, de: porteur.cle, but, cote, d }); G.gestes.push({ clip: cote > 0 ? "plongeD" : "plongeD~", t: instant + T1 + (but ? .12 : 0), cap: -Math.PI / 2 }); G.fige = instant - .35;
    resultat = but ? { type: "but", etape: num(i) - 1, texte: `But du ${porteur.numero} !` } : { type: "arret", etape: num(i) - 1, zone: enPlan(ballon), texte: `Le gardien arrête le tir du ${porteur.numero}${colle ? ", gêné par un défenseur" : d >= 20 ? ", parti de loin" : ", parti d'un angle fermé"}.` };
    phase = "fini"; fin = instant + T1 + 2; ballon.vise = { x: 53.5, z: cote * 2.9, t0: instant, t1: instant + T1, a: { ...ballon } };
  }

  /** Un contre un : le porteur fixe le défenseur, feinte d'un côté et accélère de l'autre. Le défenseur est pris à contre-pied. */
  /** Balle au pied, il lève la tête : il vise l'espace entre les défenseurs, tout en avançant vers sa zone. */
  function couloir(p, z) {
    const l = dist(p, z); if (l < 3) return z; const a0 = Math.atan2(z.z - p.z, z.x - p.x), av = Math.atan2(p.vz, p.vx); let m = null;
    for (let k = -5; k <= 5; k++) { const a = a0 + k * .2, ux = Math.cos(a), uz = Math.sin(a); let e = 4;
      for (const s of [2, 4.5, 7]) { const q = { x: p.x + ux * s, z: p.z + uz * s }, h = s / 6.5; if (s < l + 1 && (Math.abs(q.z) > 32.5 || q.x > 51.5)) e -= 3; for (const d of champ) e = Math.min(e, norme(d.x + d.vx * h - q.x, d.z + d.vz * h - q.z) + (s - 2) * .25); }
      const n = e * RAGE.vue - Math.abs(k) * .3 - Math.abs(Math.atan2(Math.sin(a - av), Math.cos(a - av))) * .6; if (!m || n > m.n) m = { n, q: { x: p.x + ux * Math.min(l, 6), z: p.z + uz * Math.min(l, 6) } }; }
    return m.q;
  }
  let feinte = null, elimines = 0, tours = 0; const feintes = [];
  function dribbler(z) {
    const p = porteur, l = dist(p, z) || 1, ux = (z.x - p.x) / l, uz = (z.z - p.z) / l;
    if (!feinte) {
      if (elimines >= RAGE[E[i].action === "dribble" ? "dribbles" : "conduites"]) return;      // personne ne passe trois défenseurs de suite
      const d = champ.find(d => { const g = dist(d, p); const vite = ((p.vx - d.vx) * (d.x - p.x) + (p.vz - d.vz) * (d.z - p.z)) / (g || 1); return !(d.battu > t) && (g < 2.4 || g < vite * RAGE.appel) && ((d.x - p.x) * ux + (d.z - p.z) * uz) / (g || 1) > .35; });
      if (!d) { if (champ.some(d => { const g = dist(d, p); return !(d.battu > t) && g < 5.5 && ((d.x - p.x) * ux + (d.z - p.z) * uz) / (g || 1) > .5; })) p.allure = p.explose > t ? 8.4 : RAGE.approche; return; }
      // il lit la suite : de quel côté reste-t-il de la place, une fois ce défenseur passé, contre ceux qui arrivent derrière ?
      const place = c => { let n = 0; for (const [av, la, h, poids] of [[1, 1.8, .45, 1], [3.6, 2.2, .85, 1], [6.5, 1.6, 1.3, .6]]) { const q = { x: d.x + ux * av - uz * c * la, z: d.z + uz * av + ux * c * la }; let e = 5; for (const k of champ) if (k !== d) e = Math.min(e, norme(k.x + k.vx * h * RAGE.lire - q.x, k.z + k.vz * h * RAGE.lire - q.z)); n += poids * (e - (Math.abs(q.z) > 32 || q.x > 51 ? 6 : 0)); }
        return n / 2 - RAGE.cote * ((d.x + d.vx * .3 - p.x) * -uz + (d.z + d.vz * .3 - p.z) * ux) * c; };
      feinte = { d, c: place(1) >= place(-1) ? 1 : -1, t, ux, uz, x: p.x, z: p.z }; elimines++; feintes.push(t); d.battu = t + RAGE.battu; d.feinte = feinte; tacler(d, t + .32, { x: p.x + uz * feinte.c * 1.1, z: p.z - ux * feinte.c * 1.1 }, false), d.gestes.at(-1).rate = true;
      // la roulette au premier défenseur quand il a la place, un crochet sinon
      const q = { x: d.x + ux * 1.4 - uz * feinte.c * 1.15, z: d.z + uz * 1.4 + ux * feinte.c * 1.15 };
      if (E[i].action === "dribble" && tours++ % 2 === 0 && dist(p, d) > 1.35 && dist(p, q) > 2.5) { feinte.roulette = q; geste(p, "spin" + (feinte.c > 0 ? "~" : ""), t + .34, q); }
    }
    if (feinte.roulette) { if (t - feinte.t > 1.08) { feinte = null; return; } p.but = { x: feinte.roulette.x + (feinte.roulette.x - feinte.x) * .3, z: feinte.roulette.z + (feinte.roulette.z - feinte.z) * .3 }; p.allure = 3.1; return; }
    const f = feinte, d = f.d, passe = (p.x - d.x) * f.ux + (p.z - d.z) * f.uz;
    if (passe > .7 || t - f.t > 1.5) { feinte = null; p.explose = t + RAGE.explose; p.allure = 8.4; return; }
    if (t - f.t < RAGE.fixe) { p.but = { x: p.x + f.ux * 2 + f.uz * f.c * .4, z: p.z + f.uz * 2 - f.ux * f.c * .4 }; p.allure = 4; }
    else { const l = ((p.x - d.x) * -f.uz + (p.z - d.z) * f.ux) * f.c, w = borne((RAGE.large - l) * 3, 0, 5); p.but = { x: p.x + f.ux * 2.5 - f.uz * f.c * w, z: p.z + f.uz * 2.5 + f.ux * f.c * w }; p.allure = 8.4; }
  }
  let perdu = false, horsjeu = null;
  function perdre() { perdu = true; phase = "fini"; fin = t + 1.8; porteur.porte.push([t, 99]); }

  for (let f = 0; ; f++) {
    t = f * PAS; let e = E[i];
    /* ---- déroulé de la tactique ---- */
    if (phase === "tenir" && !e) { phase = "fini"; fin = t + 1.4; }
    if (phase !== "fini" && f % 12 === 6) seDemarquer();
    if (phase === "tenir" && e?.action === "tikitaka" && t >= libre && f % 2 === 0) { if (entree !== i || !e.vu) { e.vu = true; attente = t; for (const c of e.courses ?? []) { const j = A[c.joueur]; if (j !== porteur) { j.but = enMetres(c.zone); j.allure = 6.5; } } } if (tiki(e)) { entree = -1; e = E[i]; } }
    // pressé : le porteur s'appuie sur un partenaire libre avant de perdre le ballon
    if (phase === "tenir" && e && !feinte && t >= Math.min(libre, prise + .15) && serre > .08 && e.action !== "tikitaka" && !(e.action === "tir" && ballon.x > 34) && f % 3 === 0 && appui(e, true)) { serre = 0; entree = -1; e = E[i]; }
    if (phase === "tenir" && !e) { phase = "fini"; fin = t + 1.4; }
    // seul devant le but : il n'attend pas, il frappe
    if (phase === "tenir" && e && e.action !== "tir" && t >= libre && ballon.x > 34 && E.at(-1).action === "tir" && !feinte && seul(porteur, balleAuPied(e) ? 13 : 16) && (balleAuPied(e) || t - attente > .3)) {
      E.splice(i, E.length - i, { action: "tir", joueur: porteur.numero, src: E.at(-1).src, ouvert: true, approche: true, vite: true, texte: `Seul devant le but, le ${porteur.numero} frappe` }); entree = -1; e = E[i];
    }
    if (phase === "tenir" && e && e.action !== "tikitaka") {
      if (entree !== i) { entree = i; attente = t; legendes.push({ t, etape: num(i) - 1, texte: e.texte }); for (const c of e.courses ?? []) { const j = A[c.joueur]; if (j !== porteur || !balleAuPied(e)) { j.but = enMetres(c.zone); j.allure = 7.9; j.libreA = t; } } }
      if (balleAuPied(e)) {
        const z = enMetres(e.zone); porteur.but = couloir(porteur, z); porteur.allure = porteur.explose > t ? 8.4 : 7.3; dribbler(porteur.but);
        if ((dist(porteur, z) < 1.6 && !feinte) || t - attente > (e.loin ? 5 : e.auto ? .9 : 6)) { porteur.maison = z; feinte = null; elimines = 0; i++; libre = Math.max(libre, t + .1); continue2(f); continue; }
      } else if (e.action === "tir") {
        if (t >= libre) {      // tir fermé : une touche de côté pour ouvrir l'angle, une seule fois
          const but = { x: 52.5, z: 0 }, ferme = a => champ.some(q => { const l = dist(a, but), s = ((q.x - a.x) * (but.x - a.x) + (q.z - a.z) * (but.z - a.z)) / (l * l); return s > 0 && s < .8 && norme(q.x - a.x - (but.x - a.x) * s, q.z - a.z - (but.z - a.z) * s) < 1 || (dist(q, a) < 1.2 && s > 0); });
          if (!e.approche && dist(porteur, but) > 18.5) { e.approche = true; const l = dist(porteur, but), u = (l - 15) / l; E.splice(i, 0, { action: "conduite", auto: true, loin: true, src: e.src, zone: plat({ x: porteur.x + (but.x - porteur.x) * u, z: porteur.z + (but.z - porteur.z) * u }), texte: `Le ${porteur.numero} s'approche du but` }); libre = t; continue2(f); continue; }
          if (seul(porteur, 17)) e.ouvert = e.vite = true;
          let m = null; if (!e.ouvert && serre < .08 && (ferme(porteur) || dist(porteur, but) > 19)) { e.ouvert = true; for (const q of autour(porteur, [2.5, 4.5])) if (q !== porteur && q.x < 48 && !ferme(q)) { const n = -dist(q, but) - dist(q, porteur) * .4 - Math.abs(q.z) * .4; if (!m || n > m.n) m = { n, q }; } }
          if (m) { E.splice(i, 0, { action: "conduite", auto: true, src: e.src, zone: plat(m.q), texte: `Le ${porteur.numero} se décale pour ouvrir l'angle` }); libre = t; } else armer(e, but);
        }
      }
      else {
        if (e.action === "centre" && !e.avance && t >= libre && porteur.x < 27) {      // trop loin pour centrer : il avance d'abord dans le couloir
          e.avance = true; E.splice(i, 0, { action: "conduite", auto: true, loin: true, src: e.src, zone: plat({ x: 32, z: (porteur.z < 0 ? -1 : 1) * Math.max(20, Math.abs(porteur.z)) }), texte: `Le ${porteur.numero} avance dans le couloir` }); continue2(f); continue;
        }
        const r = A[e.vers], z = enMetres(e.zone), eta = temps(r, z), base = duree(e, dist(porteur, z)), T1 = borne(eta - .38, base, base * 1.45);
        r.but = z; r.rdv = Math.max(libre, t) + .38 + T1; r.allure = 8.4;
        // il regarde : la passe est-elle ouverte ? Sinon il change de point, s'appuie sur un partenaire ou garde le ballon
        const pret = t >= libre && (eta <= T1 + .5 || t - attente > .9); let jouer = pret;
        if (e.auto && !e.change && t >= libre && t - attente > .5 && f % 6 === 0 && !sure(e, porteur, z, r, .3)) {      // l'appui n'est plus libre : un autre partenaire
          const m = soutien(e.retour ? enMetres(e.zone) : { x: 46, z: ballon.z * .5 }, [], 24); if (m && !(E[i + 1] && !E[i + 1].vers)) { r.but = null; e.change = true; const autre = m.k.numero !== +e.vers; e.vers = m.k.numero; e.zone = plat(m.z); if (autre) e.texte = `Le ${porteur.numero} change d'avis et joue sur le ${e.vers}`; entree = -1; if (E[i + 1]?.vers === e.vers) E.splice(i, 1, { ...E[i + 1], ok: true }), E.splice(i + 1, 1); }
        } else
        if (pret && (t - attente < (e.action === "centre" ? 1.2 : 4) || (t - attente < 5 && e.action !== "centre" && coupe(e, porteur, z, T1, .1, .3)))) {      // il ne donne jamais le ballon à un adversaire : il le garde en cherchant une ouverture
          jouer = false;
          if (f % 5 === 0) { const hjeu = horsJeu();
            if (!(r.x > hjeu + .1 && z.x > hjeu) && sure(e, porteur, z, r, .3 - .1 * Math.min(2, t - attente), .9 - RAGE.presse * Math.min(2.5, t - attente))) jouer = true;
            else { const m = autrePoint(e, r, z); if (m) { e.zone = plat(m.z); e.haute = m.haute; r.but = m.z; if (temps(r, m.z) <= duree(e, dist(porteur, m.z)) * 1.45 + .75) jouer = true; } else if (t - attente > .7 && appui(e, t - attente > 1.4)) { entree = -1; } }
          }
        }
        if (jouer && entree === i) {
          if (t - attente > 4) problemes.push(`Étape ${num(i)} : le ${r.numero} est trop loin de ${enPlan(z)}, il arrive environ ${(eta - T1 - .38).toFixed(1)} s après le ballon.`);
          armer(e, enMetres(e.zone));
        }
      }
      // le joueur servi à l'étape suivante anticipe sa course
      const s = E[i + 1]; if (s && (s.action === "passe" || s.action === "centre") && !balleAuPied(e)) { const r = A[s.vers]; if (r !== porteur && r !== A[e.vers]) { const z = enMetres(s.zone); if (temps(r, z) > Math.max(0, libre - t) + 2.2) { r.but = z; r.allure = 8; r.rdv = null; } } }
    }
    // il voit arriver le défenseur, même de côté ou dans son dos, et l'évite avant le contact
    if (phase === "tenir" && !feinte && t > prise + .15) {
      const d = champ.find(d => { if (d.battu > t) return false; const g = dist(d, porteur), v = ((porteur.vx - d.vx) * (d.x - porteur.x) + (porteur.vz - d.vz) * (d.z - porteur.z)) / (g || 1); return g > 1.05 && g < RAGE.voir && g - 1 < v * .3; }); if (d) esquive(d);
    }
    // duel : un défenseur bien placé devant le porteur finit par lui prendre le ballon
    if (phase === "tenir" && t > .5) {
      const o = E[i] && E[i].action !== "tir" ? enMetres(E[i].zone) : { x: 52.5, z: 0 }, l = dist(o, porteur) || 1, long = !balleAuPied(E[i]) && t - prise > 2.5, d = champ.find(d => { const g = dist(d, porteur); return g < (long ? 1.7 : 1.35) && !(d.battu > t) && ((d.x - porteur.x) * (o.x - porteur.x) + (d.z - porteur.z) * (o.z - porteur.z)) / (g * l || 1) > (long ? -2 : .25); });
      const colle = !feinte && champ.some(k => !(k.battu > t) && dist(k, porteur) < .95); serre = d ? serre + PAS * (colle ? 1.8 : 1) : Math.max(0, serre - PAS * 2);
      // le défenseur choisit son moment, puis se lance : le pied arrive sur le ballon 0,3 s plus tard
      if (d && serre > (balleAuPied(E[i]) ? .2 : t - prise < 1.2 ? .5 : .35) * RAGE.delai && !esquive(d)) {
        const g = dist(d, porteur) || 1, ux = (porteur.x - d.x) / g, uz = (porteur.z - d.z) / g, glisse = norme(d.vx, d.vz) > 2.6 || norme(porteur.vx, porteur.vz) > 3.8;
        lutte = { d, ux, uz, glisse, t1: t + RAGE.elan }; phase = "tacle"; feinte = null; tacler(d, lutte.t1, porteur, glisse);
      }
      // au contact, sur le côté ou dans le dos : le défenseur ne reste jamais collé sans rien tenter. Il prend le ballon si son pied peut l'atteindre, sinon il pique et manque
      if (phase === "tenir" && (!feinte || RAGE.tous) && t > prise + .1) {
        const v = norme(porteur.vx, porteur.vz) || 1, bx = porteur.x + porteur.vx / v * .45, bz = porteur.z + porteur.vz / v * .45;
        for (const k of champ) {
          // le ballon est dans ses pieds : il le prend tout de suite
          const u = borne(((k.x - porteur.x) * porteur.vx + (k.z - porteur.z) * porteur.vz) / v, .35, .95); if (norme(k.x - porteur.x - porteur.vx / v * u, k.z - porteur.z - porteur.vz / v * u) < RAGE.pied || dist(k, devantLui(porteur)) < RAGE.pied - .1) if ((RAGE.tous || !(k.battu > t)) && !(k.leurre > t && dist(k, devantLui(porteur)) > RAGE.pied * .8)) {
            const g = dist(k, porteur) || 1, glisse = norme(k.vx, k.vz) > 4.5; k.battu = 0; lutte = { d: k, ux: (porteur.x - k.x) / g, uz: (porteur.z - k.z) / g, glisse, t1: t + RAGE.elan }; phase = "tacle"; feinte = null; tacler(k, lutte.t1, porteur, glisse); break; }
          k.contact = !(k.battu > t) && dist(k, porteur) < RAGE.contact ? (k.contact ?? 0) + PAS : Math.max(0, (k.contact ?? 0) - PAS * 2); if (k.contact < RAGE.patience) continue;
          k.contact = 0; const g = dist(k, porteur) || 1, ux = (porteur.x - k.x) / g, uz = (porteur.z - k.z) / g, atteint = norme(k.x - bx, k.z - bz) < RAGE.allonge;
          if (atteint && esquive(k)) break;
          if (atteint) { const glisse = norme(k.vx, k.vz) > 4.5; lutte = { d: k, ux, uz, glisse, t1: t + RAGE.elan }; phase = "tacle"; tacler(k, lutte.t1, porteur, glisse); break; }
          tacler(k, t + .26, { x: bx, z: bz }, false); k.gestes.at(-1).rate = true; k.battu = t + 1.1; k.feinte = { t: t - .5, x: k.x, z: k.z, ux, uz, c: 1 };
        }
      }
    } else serre = 0;
    // il arme sa passe, mais le ballon est déjà dans les pieds d'un défenseur : il le perd
    if (phase === "arme" && t < tk - .05) {
      const l = dist(porteur, porteur.elan) || 1, k = champ.find(k => dist(k, pose) < RAGE.pied || [.5, 1].some(u => norme(k.x - porteur.x - (porteur.elan.x - porteur.x) / l * u, k.z - porteur.z - (porteur.elan.z - porteur.z) / l * u) < RAGE.pied));
      if (k) { const g = dist(k, porteur) || 1, glisse = norme(k.vx, k.vz) > 4.5; porteur.gestes.pop(); porteur.vise = null; k.battu = 0; lutte = { d: k, ux: (porteur.x - k.x) / g, uz: (porteur.z - k.z) / g, glisse, t1: t + RAGE.elan }; phase = "tacle"; tacler(k, lutte.t1, porteur, glisse); }
    }
    if (phase === "tacle" && t >= lutte.t1 && dist(lutte.d, porteur) > (lutte.glisse ? 1.65 : 1.35)) {      // trop court : le porteur est déjà parti, le tacle est manqué
      const d = lutte.d, l = dist(d, porteur) || 1; d.battu = t + 1.1; d.feinte = { t: t - .5, x: d.x, z: d.z, ux: (porteur.x - d.x) / l, uz: (porteur.z - d.z) / l, c: 1 }; if (!lutte.glisse) d.gestes.at(-1).rate = true; phase = "tenir"; serre = 0; lutte = null;
    }
    if (phase === "tacle" && t >= lutte.t1) {
      const { d, glisse } = lutte; ballon.x = porteur.x; ballon.z = porteur.z; moments.push({ type: "duel", glisse, t0: t, t1: t + (glisse ? 1.05 : .4), de: porteur.cle, vers: d.cle }); if (prise < t) porteur.porte.push([prise, t]);
      resultat = { type: "duel", etape: num(i) - 1, par: d.numero, zone: enPlan(porteur), texte: `Le ${d.numero} adverse ${glisse ? "tacle et prend le ballon au" : "prend le ballon dans les pieds du"} ${porteur.numero}${E[i]?.action === "dribble" ? " pendant son dribble" : t - prise < 1.3 && prise ? ", dès son contrôle" : t - Math.max(prise, attente) > 2.2 ? ", qui le garde trop longtemps" : ", bien pressé"}.` }; porteur.maison = { x: porteur.x, z: porteur.z }; porteur.but = null; porteur.ref = { ...ballon }; 
      if (glisse) {      // le tacle glissé chasse le ballon loin du porteur, vers le coéquipier le mieux placé pour le ramasser
        const { ux, uz } = lutte, a0 = Math.atan2(uz, ux), perdant = porteur; { const v = norme(perdant.vx, perdant.vz) || 1; perdant.gestes = perdant.gestes.filter(g => g.t < t - .3); perdant.chute = { t, ux: perdant.vx / v, uz: perdant.vz / v, v: Math.min(4, v) }; perdant.gestes.push({ clip: "chute", t: t + .06, cap: Math.atan2(perdant.vx, perdant.vz) }); } let m = null;
        for (const a of [.8, 1.15, 1.5]) for (const c of [1, -1]) { const F = { x: borne(perdant.x + Math.cos(a0 + a * c) * 5.5, -48, 49), z: borne(perdant.z + Math.sin(a0 + a * c) * 5.5, -32, 32) }, k = champ.filter(k => k !== d).reduce((m, k) => dist(k, F) < dist(m, F) ? k : m), n = dist(k, F) - Math.min(6, ...Object.values(A).filter(q => q !== perdant).map(q => dist(q, F))) * .5; if (!m || n < m.n) m = { n, F, k }; }
        const T1 = borne(temps(m.k, m.F), .8, 1.7), M = moments.at(-1); M.t1 = t + T1; M.pour = m.k.cle; m.k.battu = 0; m.k.glisse = null; vol = { t0: t, t1: t + T1, a: { ...ballon }, b: m.F, r: m.k, coupe: true }; phase = "vol";
      } else { porteur = d; prise = t; perdre(); }
    }
    // au dernier moment, un défenseur se jette sur la trajectoire : il retient sa passe
    if (phase === "arme" && e.vers && (e.feintes ?? 0) < 2 && t > tk - .2 && t <= tk - .2 + PAS) {
      const z = enMetres(e.zone), base = duree(e, dist(porteur, z)), c = coupe(e, porteur, z, borne(temps(A[e.vers], z), base, base * 1.45), .1, .2);
      if (c && c.m > .1) { E[i] = e = { ...e, feintes: (e.feintes ?? 0) + 1 }; porteur.gestes.pop(); porteur.vise = null; phase = "tenir"; attente = Math.max(attente, t - 2); }
    }
    if (phase === "arme" && t >= tk) {
      ballon.x = porteur.x; ballon.z = porteur.z; if (prise < tk) porteur.porte.push([prise, tk]);
      if (e.action === "tir") tirer(e, tk);
      else {
        const r = A[e.vers], z = enMetres(e.zone), base = duree(e, dist(porteur, z)), T1 = borne(temps(r, z), base, base * 1.45), tete = E[i + 1]?.action === "tir" && (e.action === "centre" || e.haute) && (E[i + 1].tete ?? dist(ballon, z) > 17), hj = horsJeu(), c = coupe(e, ballon, z, T1);
        if (r.x > hj + .3 && z.x > hj && r.x > ballon.x) horsjeu ??= { type: "horsjeu", etape: num(i) - 1, texte: `Hors-jeu du ${r.numero} : l'action est refusée.` }, problemes.push(`Étape ${num(i)} : le ${r.numero} est hors-jeu de ${(r.x - hj).toFixed(1)} m au moment de la passe.`);
        if (e.action === "centre" && ballon.x < 20) problemes.push(`Étape ${num(i)} : le centre du ${porteur.numero} part de trop loin (x = ${Math.round((ballon.x + 52.5) / 1.05)}). Ajoute avant une conduite ou une passe jusqu'à x = 78 au moins, près de la ligne de touche.`);
        if (c && c.m > .2) {      // le défenseur est assez près : il part sur la trajectoire et prend le ballon
          const d = c.d; vol = { t0: tk, t1: tk + c.s * T1, a: { ...ballon }, b: c.p, r: d, coupe: true }; phase = "vol"; porteur.but = null; porteur.maison = { x: porteur.x, z: porteur.z }; porteur.ref = { ...ballon };
          if (e.action !== "centre" && !e.haute) { const l = dist(d, c.p), lance = l > 1.3 && l / Math.max(.1, c.s * T1) > 2; tacler(d, vol.t1, lance ? c.p : vol.a, lance); if (lance) { vol.b = { x: c.p.x, z: c.p.z }; vol.glisse = { ux: (c.p.x - d.x) / l, uz: (c.p.z - d.z) / l }; } }
          moments.push({ type: e.action === "centre" ? "centre" : "passe", haute: e.action === "centre" || !!e.haute, t0: vol.t0, t1: vol.t1, de: porteur.cle, vers: d.cle, coupe: true });
          resultat = { type: "interception", etape: num(i) - 1, par: d.numero, zone: enPlan(c.p), texte: `Le ${d.numero} adverse coupe ${e.action === "centre" ? "le centre" : "la passe"} du ${porteur.numero} vers le ${r.numero}.` };
        } else {
        vol = { t0: tk, t1: tk + T1, a: { ...ballon }, b: z, r, haute: e.action === "centre" || !!e.haute, de: porteur };
        // les défenseurs proches de la trajectoire se jettent pour couper la passe
        vol.jetes = []; for (const d of champ) { if (d.battu > t + .2) continue; let m = null; for (let s = vol.haute ? .86 : .12; s <= .95; s += .03) { const p = { x: ballon.x + (z.x - ballon.x) * s, z: ballon.z + (z.z - ballon.z) * s }, l = dist(d, p), q = l - 6 * Math.max(0, s * T1 - .15); if (l < RAGE.jet && (!m || q < m.q)) m = { d, p, s, l, q }; } if (m) vol.jetes.push(m); }
        vol.jetes = vol.jetes.sort((a, b) => a.q - b.q).slice(0, 2); for (const m of vol.jetes) if (m.q < 2.2 && !m.d.gestes.some(g => Math.abs(g.t - tk - m.s * T1) < .8)) { const l = m.l || 1, loin = m.q > .5 && m.s * T1 > .3; tacler(m.d, tk + m.s * T1 + .05, m.p, loin); Object.assign(m.d.gestes.at(-1), { rate: true }); if (loin) m.d.glisse = { t: tk + m.s * T1 + .05, cap: Math.atan2(m.p.x - m.d.x, m.p.z - m.d.z) }; } r.but = z; r.rdv = vol.t1 - (tete ? .3 : 0); r.allure = 8.3; phase = "vol";
        moments.push({ type: e.action === "centre" ? "centre" : "passe", haute: e.action === "centre" || !!e.haute, t0: vol.t0, t1: vol.t1, de: porteur.cle, vers: r.cle });
        porteur.maison = { x: Math.min(porteur.x + 6, 46), z: porteur.z * .92 }; porteur.but = null; porteur.ref = { ...ballon };      // il donne et il suit l'action
        const s = E[i + 1]; if (s?.action === "tir" && (e.action === "centre" || e.haute)) { vol.volee = true; vol.tete = tete; geste(r, tete ? "tete" : "frappe2" + (z.z < -6 ? "~" : ""), vol.t1, { x: 52.5 + (r.x - z.x), z: r.z - z.z }); r.gestes.at(-1).cap = Math.atan2(52.5 - z.x, -z.z); r.vise = { t: vol.t1, cap: r.gestes.at(-1).cap }; }
        }
      }
    }
    if (phase === "vol") {
      const u = borne((t - vol.t0) / (vol.t1 - vol.t0), 0, 1); ballon.x = vol.a.x + (vol.b.x - vol.a.x) * u; ballon.z = vol.a.z + (vol.b.z - vol.a.z) * u;
      // contact réel : le ballon ne passe jamais à travers un adversaire
      if (!vol.coupe && !vol.volee && u > .06 && u < .97 && (!vol.haute || u < .1)) {
        const jete = vol.jetes?.find(m => t >= m.d.gestes.at(-1)?.t - .12 && t <= m.d.gestes.at(-1)?.t + .05 && m.d.gestes.at(-1).rate && dist(m.d, ballon) < RAGE.jambe), d = jete?.d ?? champ.reduce((m, k) => dist(k, ballon) < dist(m, ballon) ? k : m);
        if ((jete || dist(d, ballon) < PORTEE - .1) && dist(vol.r, ballon) > dist(d, ballon)) {
          const M = moments.at(-1); M.t1 = t; M.vers = d.cle; M.coupe = true; resultat = { type: "interception", etape: num(i) - 1, par: d.numero, zone: enPlan(ballon), texte: `Le ${d.numero} adverse coupe la passe du ${porteur.numero} vers le ${vol.r.numero}.` };
          // il s'était déjà jeté : c'est ce geste qui touche le ballon ; sinon il le contrôle au passage
          const g = jete && d.gestes.at(-1); if (g) { g.rate = false; const T2 = Math.max(t, g.t); g.t = T2; M.t1 = T2; M.glisse = g.clip.startsWith("tacle"); vol = { ...vol, t1: T2, r: d, coupe: true, jetes: null, glisse: M.glisse && { ux: Math.sin(g.cap), uz: Math.cos(g.cap) }, b: { ...ballon } }; }
          else { tacler(d, t, vol.a, false); vol = { ...vol, t1: t, r: d, coupe: true, jetes: null, b: { ...ballon } }; }
        }
      }
      if (t >= vol.t1 && vol.coupe) { porteur = vol.r; prise = vol.t1; const g = vol.glisse; vol = null; perdre(); if (g) { moments.at(-1).glisse = true; fin = t + 2.3; } }
      else if (t >= vol.t1) { dernier = porteur; porteur = vol.r; prise = vol.t1; const v = vol; vol = null; i++; porteur.rdv = null; porteur.maison = { ...v.b };
        if (v.volee) { legendes.push({ t, etape: num(i) - 1, texte: E[i].texte }); tirer(E[i], v.t1, v.tete); }
        else { phase = "tenir"; const s = E[i]; let a = 0; if (s && !balleAuPied(s)) { const z = s.action === "tir" ? { x: 52.5, z: 0 } : enMetres(s.zone), c = Math.atan2(z.x - porteur.x, z.z - porteur.z), d = Math.atan2(v.a.x - v.b.x, v.a.z - v.b.z); a = Math.abs(Math.atan2(Math.sin(c - d), Math.cos(c - d))); } libre = t + .28 + a * .14; porteur.but = null; } }
    } else if (phase !== "fini" || perdu) { ballon.x = porteur.x; ballon.z = porteur.z; }
    else if (ballon.vise) { const v = ballon.vise, u = borne((t - v.t0) / (v.t1 - v.t0), 0, 1); ballon.x = v.a.x + (v.x - v.a.x) * u; ballon.z = v.a.z + (v.z - v.a.z) * u; }

    /* ---- déplacements ---- */
    lignes.x += (ligne(B.length > 40 ? { x: B.at(-40) } : ballon) - lignes.x) * .03;
    const vu = B.length > RAGE.oeil * 2 ? { x: B[B.length - RAGE.oeil * 2], z: B[B.length - RAGE.oeil * 2 + 1] } : ballon, hj = horsJeu();
    const but0 = vol ? (t - vol.t0 < RAGE.lit && !vol.coupe ? vol.a : vol.b) : ballon, auPied = phase === "tenir" && balleAuPied(e), tenu = phase === "tenir" || phase === "arme";
    // chacun calcule où il peut couper la course du porteur : le pressing vient de face, pas de derrière
    const gl = norme(52.5 - but0.x, but0.z) || 1, gx = (52.5 - but0.x) / gl, gz = -but0.z / gl, bvx = tenu ? porteur.vx : 0, bvz = tenu ? porteur.vz : 0;
    const route = d => { let q; for (let s = 0; s <= 3; s += .2) { q = { x: but0.x + bvx * s + gx * 1.1, z: but0.z + bvz * s + gz * 1.1 }; if (norme(d.x + d.vx * .2 - q.x, d.z + d.vz * .2 - q.z) <= 7.8 * s + .5) return { s, q }; } return { s: 3 + dist(d, but0) * .1, q }; };
    const plans = phase === "fini" && ballon.vise ? [] : champ.map(d => { const o = route(d); return { d, ...o, n: o.s + (d.battu > t ? 1.6 : 0) - (d.presse ? .3 : 0) + dist(d, but0) * .02 }; }).sort((a, b) => a.n - b.n), chasse = plans[0], chasseur = chasse?.d;
    champ.forEach(d => { d.presse = d === chasseur; });
    // couverture : les défenseurs devant le porteur viennent se placer sur sa route (un seul, ou deux s'ils ont choisi de doubler)
    const barrage = new Map();
    if (auPied) {
      const o = enMetres(e.zone), l = dist(o, ballon) || 1, ux = (o.x - ballon.x) / l, uz = (o.z - ballon.z) / l;
      champ.filter(d => d !== chasseur && !(d.battu > t)).map(d => ({ d, k: (d.x - ballon.x) * ux + (d.z - ballon.z) * uz, l: Math.abs((d.x - ballon.x) * uz - (d.z - ballon.z) * ux) })).filter(q => q.k > 1 && q.k < l + 5 && q.l < 9).sort((a, b) => a.l + a.k * .3 - b.l - b.k * .3).slice(0, defense.double ? 2 : 1)
        .forEach((q, n) => { const k = Math.min(defense.double && !n ? 3 : Math.max(2.6, q.k - 1.5), l + 1); barrage.set(q.d, { x: ballon.x + ux * k, z: ballon.z + uz * k }); });
    }
    // le pressing : un deuxième joueur vient fermer le porteur sur le côté et lui coupe la passe courte
    const renfort = plans.filter(o => o.d !== chasseur && !(o.d.battu > t) && !barrage.has(o.d) && o.d !== garde && o.d !== lecteur?.d && dist(o.d, but0) < RAGE.zone && ((o.d.x - but0.x) * gx + (o.d.z - but0.z) * gz) > -.5).reduce((m, o) => { const n = o.s * 4 + dist(o.d, but0) * .5 - (o.d.renfort ? 1.5 : 0); return !m || n < m.n ? { d: o.d, n } : m; }, null)?.d;
    // la couverture : un troisième se place toujours entre le porteur et le but, quelques mètres derrière le premier
    const cx = but0.x + bvx * .5 + gx * RAGE.couvre, cz = but0.z + bvz * .5 + gz * RAGE.couvre, couvreur = plans.filter(o => o.d !== chasseur && o.d !== renfort && !barrage.has(o.d) && o.d !== lecteur?.d && o.d !== garde && !(o.d.battu > t)).reduce((m, o) => { const n = norme(o.d.x - cx, o.d.z - cz) - (o.d.couvre ? 1.5 : 0); return !m || n < m.n ? { d: o.d, n } : m; }, null)?.d;
    champ.forEach(d => { d.couvre = d === couvreur; });
    champ.forEach(d => { d.renfort = d === renfort; });
    // dépassés : un seul poursuit de près, les autres reviennent vers le but en s'étageant vers l'intérieur, jamais en file
    const repli = new Map(), bord = Math.abs(but0.z) > 8 ? -Math.sign(but0.z) : 0; if (tenu) champ.filter(d => d !== chasseur && d !== couvreur && d !== garde && d !== lecteur?.d && !barrage.has(d) && dist(d, but0) < 12 && (d.x - but0.x) * gx + (d.z - but0.z) * gz < .5).sort((a, b) => dist(a, but0) - dist(b, but0))
      .forEach((d, n) => { const k = bord || (n % 2 ? -1 : 1) * (feintes.length % 2 ? 1 : -1), av = n ? RAGE.etage + n * 2.5 : 2, l = n ? RAGE.largeur + n * 3 : 1.5; repli.set(d, { x: but0.x + bvx * .8 + gx * av, z: borne(but0.z + bvz * .8 + gz * av + k * l, -32, 32) }); });
    // marquage : chaque attaquant dangereux est pris par le défenseur libre le plus proche
    const pris = new Map(); for (const a of Object.values(A)) { if (a === porteur || a.x < lignes.x - 13) continue; let m = null; for (const d of champ) { if (d === chasseur || d === renfort || d === couvreur || repli.has(d) || pris.has(d)) continue; const s = placeDef(String(d.numero), vu), l = norme(s.x - a.x, s.z - a.z); if (l < 9.5 && (!m || l < m.l)) m = { d, l }; } if (m) pris.set(m.d, a); }
    // la défense suit son plan : un joueur suivi de près, une passe anticipée dès que le ballon arrive au passeur
    if (defense.marque && !garde) { const a = A[defense.marque]; garde = champ.reduce((m, d) => !m || dist(d, a) < dist(m, a) ? d : m, null); }
    if (defense.lecture === e?.src && !e?.auto && (phase === "tenir" || phase === "arme") && e?.vers && t > attente + .3) {
      const z = enMetres(e.zone), a = porteur; let m = null;
      for (const d of champ) if (d !== chasseur) for (let s = e.action === "centre" || e.haute ? .92 : .3; s < .95; s += .1) { const p = { x: a.x + (z.x - a.x) * s, z: a.z + (z.z - a.z) * s }, l = dist(d, p) - (d === lecteur?.d ? 2 : 0); if (!m || l < m.l) m = { d, p, l }; }
      lecteur = m;
    } else if (phase === "vol" || defense.lecture !== e?.src) lecteur = null;
    for (const j of T) {
      let c, v = 5, seuil = .7;
      if (j.chute) { const u = t - j.chute.t; c = { x: j.x + j.chute.ux, z: j.z + j.chute.uz }; v = Math.max(0, j.chute.v * (1 - u / .9)); seuil = 0; }      // taclé, il trébuche et tombe
      else if (j.camp === "nous") {
        if (j.but) {
          c = j.but; const d = dist(j, c); v = j.allure ?? 6.5; seuil = .25;
          if (j.rdv) { const reste = j.rdv - t; if (phase === "vol" && j === vol.r) v = Math.min(8.4, d / Math.max(.12, reste)); else { v = temps(j, c) >= reste - .25 ? Math.min(8.1, v) : 1.6; if (d < 1) v = 1; } }
          else if (d < 1 && j !== porteur) { j.maison = { ...c }; j.ref = { ...ballon }; j.but = null; }
          // on reste en jeu tant que la passe n'est pas partie
          if ((phase !== "vol" || j !== vol.r) && j !== porteur && c.x > hj - 1.4 && c.x > ballon.x - .4) { c = { x: Math.max(ballon.x - .4, hj - 1.4), z: c.z }; if (dist(j, c) < 1.2) v = Math.min(v, 1.5); if (j.x > hj) v = 6; }
        } else if (j === porteur && phase !== "fini") { if (j.prise !== prise) { j.prise = prise; j.recu = j.x; } const s = E[i], z = s && s.action !== "tir" ? enMetres(s.zone) : { x: 52.5, z: 0 }; const d = dist(j, z) || 1; c = { x: j.x + (z.x - j.x) / d * 2, z: j.z + (z.z - j.z) / d * 2 }; const libreDevant = phase === "tenir" && d > 6 && t > libre && !champ.some(k => { const g = dist(k, j); return g < 6.5 && !(k.battu > t) && ((k.x - j.x) * (z.x - j.x) + (k.z - j.z) * (z.z - j.z)) / (g * d || 1) > .3; }); v = phase === "arme" ? (champ.some(k => dist(k, j) < 2.2 && (k.x - j.x) * (z.x - j.x) + (k.z - j.z) * (z.z - j.z) > 0) ? 1 : 3.2) : libreDevant ? 5.6 : 3.4; seuil = 0; if (phase === "tenir") { const q = champ.reduce((m, k) => dist(k, j) < dist(m, j) ? k : m), g = dist(q, j); if (g < 3.6 && !(q.battu > t)) {      // serré : il emmène le ballon vers l'espace libre, sans s'arrêter ni repartir vers son propre but
          let m = null; const vj = norme(j.vx, j.vz) || 1; for (let k = 0; k < 12; k++) { const a = k * Math.PI / 6, ux = Math.cos(a), uz = Math.sin(a), p = { x: j.x + ux * 2.6, z: j.z + uz * 2.6 }; if (Math.abs(p.z) > 32.5 || p.x > 50.5) continue; let e = 5; for (const k of champ) if (!(k.battu > t)) e = Math.min(e, norme(k.x + k.vx * .4 - p.x, k.z + k.vz * .4 - p.z)); const n = e + (ux * j.vx + uz * j.vz) / vj * .9 + (ux * (z.x - j.x) + uz * (z.z - j.z)) / d * .9 - Math.max(0, (j.recu ?? j.x) - 3 - p.x) * 1.5; if (!m || n > m.n) m = { n, p }; }
          if (m) c = m.p; v = 4.8; } } }
        else if (j.numero === 1) { c = { x: borne(j.maison.x + (ballon.x - ballon0.x) * .12, -51, -30), z: ballon.z * .12 }; v = 3; }
        else { const r = j.ref ?? ballon0; c = j.appel && phase !== "fini" ? { ...j.appel } : { x: j.maison.x + (ballon.x - r.x) * .42, z: borne(j.maison.z + (ballon.z - r.z) * .16, -32.5, 32.5) }; if (c.x > hj - .6) c.x = hj - .6; v = borne(dist(j, c) * (j.appel ? 1.7 : .9), 1.2, j.appel ? 7.6 : 6.6); seuil = 1.1; }
      } else {
        c = placeDef(String(j.numero), vu); v = borne(dist(j, c) * 1.2, 1, 8); seuil = .8;
        if (j.numero === 1) { v = 3.4; seuil = .25; if (j.fige && t > j.fige) v = 0; }
        else if (vol?.coupe && j === vol.r) { c = vol.glisse ? { x: vol.b.x - vol.glisse.ux * .9, z: vol.b.z - vol.glisse.uz * .9 } : vol.b; v = Math.min(8.4, dist(j, c) / Math.max(.1, vol.t1 - t)); seuil = .05; }
        else if (vol?.jetes?.some(m => m.d === j && t < vol.t0 + m.s * (vol.t1 - vol.t0) + .1)) { c = vol.jetes.find(m => m.d === j).p; v = 8.2; seuil = .05; }
        else if (lutte?.d === j && phase === "tacle") { const r = lutte.glisse ? 1.4 : 1; c = { x: porteur.x - lutte.ux * r, z: porteur.z - lutte.uz * r }; v = Math.min(8, dist(j, c) / Math.max(.08, lutte.t1 - t)); seuil = .05; }
        else if (j.glisse && t >= j.glisse.t && t < j.glisse.t + .85) { const u = (t - j.glisse.t) / .85; c = { x: j.x + Math.sin(j.glisse.cap) * 2, z: j.z + Math.cos(j.glisse.cap) * 2 }; v = 3.6 * (1 - u) + .3; seuil = 0; }
        else if (perdu && j === porteur) { c = { x: j.x - 8, z: j.z * .96 }; v = 5.8; }
        else if (j.battu > t && !perdu) { const f = j.feinte, u = t - f.t; c = u < .5 ? { x: f.x + f.ux * .6 + f.uz * f.c * RAGE.leurre, z: f.z + f.uz * .6 - f.ux * f.c * RAGE.leurre } : repli.get(j) ?? { x: but0.x + bvx * .8 + gx * 3, z: but0.z + bvz * .8 + gz * 3 }; v = u < .5 ? 6 : RAGE.retour; seuil = 0; }
        else if (barrage.has(j)) { c = barrage.get(j); v = borne(dist(j, c) * 2, .8, 7.8); seuil = .3; }
        else if (lecteur?.d === j) { c = lecteur.p; v = borne(dist(j, c) * 2.2, .5, 7.8); seuil = .3; }
        else if (garde === j && j !== chasseur) { const a = A[defense.marque], dx = ballon.x - a.x, dz = ballon.z - a.z, l = norme(dx, dz) || 1; c = { x: a.x + dx / l * 1.1 + .5, z: a.z + dz / l * 1.1 }; v = borne(dist(j, c) * 2, .5, 8); seuil = .3; }
        else if (j === chasseur) { const p = but0, dx = 52.5 - p.x, dz = -p.z * .8, l = norme(dx, dz) || 1, r = defense.pression ? .8 : auPied ? .95 : 1; c = chasse.s > .3 && chasse.s < 3 ? chasse.q : { x: p.x + dx / l * r, z: p.z + dz / l * r }; const d = dist(j, c); v = borne(d * 2.6, .8, defense.pression ? 8.5 : 8.1); seuil = .25; }
        else if (j === renfort) { const p = but0, dx = j.x - p.x, dz = j.z - p.z, l = norme(dx, dz) || 1, r = RAGE.renfort; c = { x: p.x + (dx / l * .8 + .2) * r, z: p.z + dz / l * r }; v = borne(dist(j, c) * 2.2, .8, 7.9); seuil = .3; }
        else if (repli.has(j)) { c = repli.get(j); v = RAGE.repli; seuil = .4; }
        else if (j === couvreur) { c = { x: cx, z: cz }; v = borne(dist(j, c) * 2, 1, 8.2); seuil = .4; }
        else if (pris.has(j)) { const q = pris.get(j), h = Math.max(0, q.X.length - RAGE.retard), a = q.X.length ? { x: q.X[h], z: q.Z[h] } : q, dx = 52.5 - a.x, dz = -a.z, l = norme(dx, dz) || 1; const k = RAGE.colle, b = norme(but0.x - a.x, but0.z - a.z) || 1, m = { x: a.x + dx / l * RAGE.marque * (1 - RAGE.ligneP) + (but0.x - a.x) / b * 1.9 * RAGE.ligneP, z: a.z + dz / l * RAGE.marque * (1 - RAGE.ligneP) + (but0.z - a.z) / b * 1.9 * RAGE.ligneP }; c = { x: c.x * (1 - k) + m.x * k, z: c.z * (1 - k) + m.z * k }; v = borne(dist(j, c) * 2, 1, 8.2); }
      }
      // personne ne reste planté : arrivé à sa place, chacun continue de trottiner autour, pour garder ses appuis et se rendre disponible
      const occupe = j.chute || j === porteur || j === chasseur || j === renfort || j === couvreur || repli.has(j) || j.numero === 1 || (vol && j === vol.r) || lutte?.d === j || j.battu > t || barrage.has(j) || (j.glisse && t >= j.glisse.t - .5) || (j.vise && Math.abs(t - j.vise.t) < .7);
      if (!occupe && norme(c.x - j.x, c.z - j.z) < 2.6) { const w = t * (1.15 + j.numero * .03) + j.numero * 2.1 + (j.camp === "eux" ? 1.3 : 0), R = j.rdv ? .7 : 1.35; c = { x: c.x + Math.cos(w) * R, z: c.z + Math.sin(w) * R }; v = Math.max(v, 2.2); seuil = .1; }
      if (phase === "fini" && t > fin - 1.8) v = Math.min(v, 2.2);
      const dx = c.x - j.x, dz = c.z - j.z, d = norme(dx, dz); let wx = 0, wz = 0;
      j.bouge = j.bouge ? d > seuil * .4 : d > seuil; if (j.bouge && d > .02) { const s = Math.min(v, j.rdv && phase === "vol" && j === vol.r ? v : Math.sqrt(2 * 3.4 * d)); wx = dx / d * s; wz = dz / d * s; }
      for (const k of T) if (k !== j) { const ex = j.x - k.x, ez = j.z - k.z, l = norme(ex, ez), m = j.camp === "eux" && k.camp === "eux" ? RAGE.ecart : 1.55; if (l < m && l > .01) { const p = (m - l) * (j === porteur && phase === "arme" ? .1 : j === porteur || (vol && j === vol.r) || (phase === "tacle" && j === lutte.d) ? .6 : 4.2); wx += ex / l * p; wz += ez / l * p; } else if (auPied && j === porteur && !feinte && k.camp === "eux" && l < 2.6) { const p = (2.6 - l) * 2.2; wx += ex / l * p; wz += ez / l * p; } }
      const eux = j.camp === "eux" && j.numero !== 1, mx = feinte && (j === porteur || j === feinte.d) ? RAGE.vif : eux ? RAGE.force : 7.5; let ax = (wx - j.vx) * (eux ? RAGE.appui : 4), az = (wz - j.vz) * (eux ? RAGE.appui : 4); const la = norme(ax, az); if (la > mx) { ax *= mx / la; az *= mx / la; }
      const nerf = eux ? RAGE.nerf : .16; j.ax += (ax - j.ax) * nerf; j.az += (az - j.az) * nerf; j.vx += j.ax * PAS; j.vz += j.az * PAS; j.x = borne(j.x + j.vx * PAS, -52, 52.2); j.z = borne(j.z + j.vz * PAS, -33.8, 33.8); }
    for (let k = 0; k < 2; k++) for (let a = 0; a < T.length; a++) for (let b = a + 1; b < T.length; b++) { const p = T[a], q = T[b], ex = p.x - q.x, ez = p.z - q.z, l = norme(ex, ez) || .01, m = 1.0; if (l < m) { const fixe = j => j === porteur || (vol && j === vol.r) ? 0 : 1, wa = fixe(p), wb = fixe(q), w = wa + wb || 1, c = (m - l) * .25; p.x += ex / l * c * wa / w; p.z += ez / l * c * wa / w; q.x -= ex / l * c * wb / w; q.z -= ez / l * c * wb / w; } }
    for (const j of T) { j.sx = (j.sx ?? j.vx) + (j.vx - (j.sx ?? j.vx)) * .06; j.sz = (j.sz ?? j.vz) + (j.vz - (j.sz ?? j.vz)) * .06; j.X.push(j.x); j.Z.push(j.z); }
    B.push(ballon.x, ballon.z);
    if (fin !== null && t >= fin) break;
    if (t > 26) { problemes.push("L'action dure trop longtemps : fais moins d'étapes."); fin = t; break; }
  }
  function continue2(f) { for (const j of T) { j.x += j.vx * PAS; j.z += j.vz * PAS; j.X.push(j.x); j.Z.push(j.z); } B.push(ballon.x, ballon.z); }
  for (let k = legendes.length - 2; k >= 0; k--) if (legendes[k + 1].t - legendes[k].t < .5) { legendes[k + 1].t = legendes[k].t; legendes.splice(k, 1); }
  if (horsjeu && resultat?.type !== "interception" && resultat?.type !== "duel") resultat = horsjeu;
  // un tacle manqué doit vraiment manquer, mais il doit se voir : si le pied passait sur le ballon, le défenseur pique un peu à côté ou un peu plus tard
  const ecart = (d, ti, cap) => { let m = 9;
    for (let f = Math.round(ti * 60) - 12; f <= ti * 60 + 12; f += 3) { const k = borne(f, 0, d.X.length - 1), a = Math.max(0, k - 4), vx = B[k * 2] - B[a * 2], vz = B[k * 2 + 1] - B[a * 2 + 1], l = norme(vx, vz) || 1; m = Math.min(m, norme(d.X[k] + Math.sin(cap) * .55 - B[k * 2] - vx / l * .45, d.Z[k] + Math.cos(cap) * .55 - B[k * 2 + 1] - vz / l * .45)); }
    return m; };
  for (const d of champ) d.gestes = d.gestes.filter(g => { if (!g.rate) return true;
    for (const dt of [0, .1, .2, .3, .4]) for (const a of [0, .45, -.45, .9, -.9, 1.3, -1.3]) if (ecart(d, g.t + dt, g.cap + a) >= .95) { g.t += dt; g.cap += a; return true; }
    return false; });
  const n = B.length / 2, joueurs = T.map(j => ({ cle: j.cle, numero: j.numero, camp: j.camp, x: j.X, z: j.Z, n, gestes: j.gestes.filter(g => g.t < (n - 6) / 60).sort((a, b) => a.t - b.t), porte: j.porte, loin: !j.gestes.length && !j.porte.length, garde: j.numero === 1, def: j.camp === "eux" }));
  return { n, duree: (n - 1) / 60, feintes, joueurs, ballon: B, moments, legendes, resultat: resultat ?? { type: "fin", etape: plan.etapes.length - 1, texte: "L'équipe garde le ballon jusqu'au bout." }, defense, problemes: [...new Set(problemes)], premier: A[plan.etapes[0].joueur].cle };
}

/* ---- l'adversaire intelligent ---- */
const VALEUR = { but: 0, horsjeu: 2, fin: 1, arret: 1, contre: 2, duel: 3, interception: 3 };
const attaque = p => p.etapes.at(-1).action === "tir";
/** Ce que l'adversaire peut essayer contre ce plan, du plus simple au plus risqué. */
export const lister = plan => defenses(plan);
function defenses(plan) {
  const L = [{ nom: "il presse à deux et colle tes joueurs" }], E = plan.etapes, fin = E.findLast(e => e.zone)?.zone, cote = fin && fin[1] < 50 ? -1 : 1;
  L.push({ decale: cote * 4, nom: `il glisse vers le côté ${cote < 0 ? "gauche" : "droit"} de ton attaque` }, { ligne: 5, nom: "il presse le ballon et garde sa ligne basse" }, { ligne: -6, nom: "il presse très haut, avec sa ligne avancée" }, { pression: true, nom: "il se jette sur le porteur du ballon" });
  for (const n of new Set(E.filter(e => e.vers).map(e => +e.vers).reverse())) L.push({ marque: n, nom: `il suit de près ton ${n}` });
  if (E.some(balleAuPied)) L.push({ double: true, nom: "il envoie deux joueurs sur ton porteur de balle" });
  return L;
}
const cout = s => VALEUR[s.resultat.type] - s.resultat.etape * .01 + s.problemes.length * 2 + Math.max(0, s.duree - 12) * .02;
/**
 * L'adversaire se prépare : il joue la tactique contre chacune de ses défenses. Si elle en bat au moins la moitié, elle est bonne : elle passe, mais contre celle de ces défenses qui résiste le plus.
 * Sinon il choisit la défense qui l'arrête le plus tôt. Renvoie { sim, passe: défenses battues, total }.
 */
const interet = s => resistance(s) - Math.max(0, s.duree - 14) * .05;      // de près, mais sans traîner
export async function affronter(plan, souffle) {
  const L = defenses(plan), S = []; for (const d of L) { S.push(simuler(plan, d)); if (souffle && S.length % 2 === 0) await souffle(); }
  const B = S.filter(s => reussie(plan, s)), P = S.filter(s => !reussie(plan, s));
  const sim = B.length * 2 >= S.length ? B.reduce((m, s) => interet(s) > interet(m) ? s : m) : P.reduce((m, s) => cout(s) > cout(m) + .005 ? s : m);
  return { sim, passe: B.length, total: S.length };
}
/** Une petite variante du plan : zone décalée, ballon levé, départ ou course d'un joueur, tir du pied ou de la tête. L'ordre des actions et les joueurs ne changent pas. */
function varier(plan, A = Math.random) {
  const q = structuredClone(plan), E = q.etapes, au = n => Math.floor(A() * n), pas = m => (A() * 2 - 1) * m, bouger = (z, x, y) => [Math.round(borne(+z[0] + pas(x), 4, 96)), Math.round(borne(+z[1] + pas(y), 5, 95))];
  for (let k = 1 + au(3); k > 0; k--) {
    const e = E[au(E.length)], h = A();
    if (h < .55 && e.zone) e.zone = bouger(e.zone, 11, 14);
    else if (h < .65 && e.action === "passe") e.haute = !e.haute;
    else if (h < .85) { const n = String(A() < .6 && e.vers ? e.vers : e.joueur); q.depart = { ...DEPART, ...q.depart }; q.depart[n] = bouger(q.depart[n], 9, 12); }
    else if (e.courses?.length) { const c = e.courses[au(e.courses.length)]; c.zone = bouger(c.zone, 14, 18); }
    else if (e.action === "tir") e.tete = !e.tete;
  }
  return q;
}
/** Part du temps où un défenseur est vraiment sur le ballon : à moins de 2,5 m. */
export function resistance(sim) {
  const D = sim.joueurs.filter(j => j.def && !j.garde); let s = 0, n = 0;
  for (let f = 0; f < sim.n; f += 6) { n++; if (D.some(d => norme(d.x[f] - sim.ballon[f * 2], d.z[f] - sim.ballon[f * 2 + 1]) < 2.5)) s++; }
  return s / n;
}
/** La bonne tactique contre cette défense : la même idée, avec d'autres zones et d'autres départs. Entre deux solutions, on garde celle qui bat le plus de défenses. */
export async function corriger(plan, sim, dureeMax = 5000, souffle, avance) {
  const t0 = Date.now(), L = defenses(plan); let m = { plan, sim, cout: cout(sim), passe: 0 }, n = 0;
  while (Date.now() - t0 < (m.passe ? dureeMax : dureeMax * 3) && m.passe * 2 < L.length) {      // tant qu'aucune solution ne passe, on cherche plus longtemps
    const q = varier(m.plan); if (++n % 2 === 0 && souffle) { avance?.(Math.min(1, (Date.now() - t0) / dureeMax)); await souffle(); } if (verifier(q).length) continue;
    const s = simuler(q, sim.defense), c = cout(s);
    if (reussie(q, s)) { let passe = 0; for (const d of L) if (reussie(q, simuler(q, d))) passe++; if (passe > m.passe) m = { plan: q, sim: s, cout: c, passe }; }
    else if (!m.passe && c < m.cout - .004) m = { plan: q, sim: s, cout: c, passe: 0 };
  }
  return { ...m, total: L.length, variantes: n };
}
/** Ce qui change entre deux versions d'une même tactique, en mots d'entraîneur. */
export function changements(avant, apres) {
  const L = [], sens = (a, b) => { const x = Math.round((b[0] - a[0]) * 1.05), z = Math.round((b[1] - a[1]) * .68), M = []; if (Math.abs(x) >= 2) M.push(`${Math.abs(x)} m plus ${x > 0 ? "haut" : "bas"}`); if (Math.abs(z) >= 2) M.push(`${Math.abs(z)} m plus à ${z > 0 ? "droite" : "gauche"}`); return M.join(" et "); };
  for (const n in DEPART) { const d = sens(avant.depart?.[n] ?? DEPART[n], apres.depart?.[n] ?? DEPART[n]); if (d) L.push(`Au départ, le ${n} se place ${d}.`); }
  apres.etapes.forEach((e, i) => {
    const a = avant.etapes[i], d = a.zone && sens(a.zone, e.zone), qui = e.vers ? `le ${e.vers} reçoit` : `le ${e.joueur} va`; if (d) L.push(`Étape ${i + 1} : ${qui} le ballon ${d}.`.replace("va le ballon", "conduit le ballon"));
    if (!!a.haute !== !!e.haute && e.action === "passe") L.push(`Étape ${i + 1} : passe ${e.haute ? "en l'air, par-dessus la défense" : "au sol"}.`);
    if (!!a.tete !== !!e.tete && (apres.etapes[i - 1]?.haute || apres.etapes[i - 1]?.action === "centre")) L.push(`Étape ${i + 1} : le ${e.joueur} finit ${e.tete ? "de la tête" : "du pied"}.`);
    (e.courses ?? []).forEach((c, k) => { const d = a.courses?.[k] && sens(a.courses[k].zone, c.zone); if (d) L.push(`Étape ${i + 1} : le ${c.joueur} court ${d}.`); });
  });
  return L;
}
/** Ta tactique passe-t-elle ? But marqué, ou ballon gardé jusqu'au bout s'il n'y a pas de tir. */
export const reussie = (plan, sim) => (attaque(plan) ? sim.resultat.type === "but" : sim.resultat.type === "fin");
