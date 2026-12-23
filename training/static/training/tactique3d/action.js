/* La scène : demande de l'entraîneur, préparation des 22 joueurs, ballon, caméras et enchaînement télé. */
import * as THREE from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { TexturePass } from "three/addons/postprocessing/TexturePass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";
import { charger, Joueur } from "./joueurs.js";
import { creerStade, creerBallon, creerContacts } from "./stade.js";
import { ambiance } from "./son.js";
import { simuler } from "./tactique.js";
import { concevoir, bonneTactique, affronter, reussie } from "./ia.js";
const M = new URL("m/", import.meta.url).href;      // dossier des modèles, textures et mouvements

const $ = id => document.getElementById(id), borne = (x, m, M) => Math.min(M, Math.max(m, x)), V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
let DUREE = 1, scenario = null;

const rendu = new THREE.WebGLRenderer({ canvas: $("vue"), antialias: false, powerPreference: "high-performance" });
rendu.shadowMap.enabled = true; rendu.shadowMap.type = THREE.PCFSoftShadowMap; rendu.toneMapping = THREE.NeutralToneMapping; rendu.toneMappingExposure = 1.0;
const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(20, 16 / 9, .1, 400);

const NOUS = { nom: "YALLA", maillot: 0x0b7a4b, short: 0xf2f4f2, chaussettes: 0x0b7a4b, bord: 0xffffff }, EUX = { nom: "RIVAL", maillot: 0xe8590c, short: 0x15181d, chaussettes: 0xe8590c, bord: 0x15181d }, GARDIEN = { nom: "RIVAL", maillot: 0x1fb6d9, short: 0x0b3a4a, chaussettes: 0x1fb6d9, bord: 0x06222c }, NOTRE_GARDIEN = { nom: "YALLA", maillot: 0xf2c230, short: 0x23262b, chaussettes: 0xf2c230, bord: 0x23262b };
const VISAGES = ["Male_Adult_04", "Male_Adult_12", "Male_Adult_08", "Male_Adult_07", "Male_Adult_16", "Police_Male_06", "Male_Adult_11", "Male_Adult_10", "Male_Adult_20"];

let joueurs, P, stade, ballon, segments, contacts, pastilles, son = ambiance({});
function creerEquipes() {
  P = {};
  for (const [camp, tenue, but] of [["a", NOUS, NOTRE_GARDIEN], ["d", EUX, GARDIEN]]) for (let n = 1; n <= 11; n++) P[camp + n] = new Joueur({ cle: camp + n, nom: String(n), numero: n, tenue: n === 1 ? but : tenue, visage: VISAGES[(n * (camp === "a" ? 1 : 2) + (camp === "a" ? 0 : 4)) % 9], gardien: n === 1 });
  joueurs = Object.values(P); joueurs.forEach(p => { p.groupe.visible = false; scene.add(p.groupe); });
  // numéros posés sur l'herbe, visibles seulement dans la vue tactique
  pastilles = joueurs.map(p => { const c = document.createElement("canvas"); c.width = c.height = 128; const x = c.getContext("2d"); x.fillStyle = p.cle[0] === "a" ? "#fff" : "#15181d"; x.beginPath(); x.arc(64, 64, 62, 0, 7); x.fill(); x.fillStyle = p.cle[0] === "a" ? "#0b5a38" : "#ff9a55"; x.font = "800 88px 'Barlow Condensed', Impact, sans-serif"; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(p.numero, 64, 70); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
    const m = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 2.1).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false })); m.position.y = .03; m.renderOrder = 2; m.visible = false; scene.add(m); return m; });
}

/* ---- calcul des mouvements, réparti sur plusieurs cœurs ---- */
let equipe;
function recruter() {
  const nb = borne((navigator.hardwareConcurrency || 4) - 1, 2, 10);
  return equipe ??= fetch(M + "captures.json").then(r => r.json()).then(base => Promise.all(Array.from({ length: nb }, () => new Promise((ok, ko) => {
    const w = new Worker(new URL("ouvrier.js", import.meta.url)); w.onerror = e => ko(new Error(e.message || "calcul des mouvements impossible")); w.onmessage = () => ok(w); w.postMessage({ base });
  }))));
}
async function cuireTous(sim, avance) {
  const ouvriers = await recruter(), file = sim.joueurs.slice(), R = {}; let fait = 0;
  await Promise.all(ouvriers.map(async w => { while (file.length) { const j = file.shift(); R[j.cle] = await new Promise((ok, ko) => { w.onmessage = ({ data }) => data.erreur ? ko(new Error(data.erreur)) : ok(data.r); w.postMessage({ id: j.cle, joueur: { ...j, ballon: sim.ballon } }); }); avance(++fait, sim.joueurs.length); } }));
  return R;
}

const PIED = { passe2: "R_Toe0", frappe: "L_Toe0", frappe2: "R_Toe0", tacle: "R_Toe0", tete: "Head" }, inverse = o => o.startsWith("L_") ? "R_" + o.slice(2) : o.startsWith("R_") ? "L_" + o.slice(2) : o;
function installer(plan, sim, mouvements) {
  DUREE = sim.duree; scenario = { plan, sim }; const M = sim.moments, tir = M.find(m => m.type === "tir");
  for (const j of sim.joueurs) {
    const plus = j.cle === "d1" && tir && !tir.contre ? { plonge: tir.t1 - .7 } : {};
    if (tir && j.camp === "nous" && j.cle !== tir.de && !j.garde) plus.gestes = tir.but ? [{ clip: "applaudir", debut: tir.t1 + .5 + j.numero * .06, boucle: true, haut: true, entree: .5 }] : j.numero % 3 === 0 ? [{ clip: "colere", debut: tir.t1 + .6, depuis: .3, haut: true, entree: .5 }] : [];
    P[j.cle].recevoir(mouvements[j.cle], plus); P[j.cle].groupe.visible = true;
  }
  poserBallon(M, sim, tir); preparerCameraTele(); preparerPlans(tir, M.find(m => m.coupe || m.type === "duel"));
  const S = {}; for (const m of M) { S[m.t0] = m.type === "duel" ? "touche" : m.type === "tir" ? "tir" : m.type === "centre" || m.haute ? "centre" : "passe"; S[m.t1] ??= m.type === "tir" ? (m.but ? "but" : "arret") : m.type === "duel" ? "arret" : "touche"; } son.evenements(S);
  $("score-but").textContent = "0 - 0"; etat.temps = 0; etat.plan = -1; dernier = null;
}
function poserBallon(M, sim, tir) {
  const appui = (cle, t) => { const g = sim.joueurs.find(j => j.cle === cle).gestes.find(g => Math.abs(g.t - t) < .02), o = PIED[g.clip.replace("~", "")]; return [g.clip.endsWith("~") ? inverse(o) : o, g.clip]; };
  const devant = (p, j, t, d) => { const c = j.cap[Math.min(j.n - 1, Math.round(t * 60))]; return p.add(V(Math.sin(c) * d, 0, Math.cos(c) * d)); };
  const frappe = (cle, t, aerien) => { const [o, clip] = appui(cle, t), p = P[cle].point(t, o); if (clip === "tete") return devant(p, P[cle], t, .16).add(V(0, .12, 0)); devant(p, P[cle], t, .13); p.y = aerien ? Math.max(.16, p.y + .04) : .115; return p; };
  const controle = (cle, t) => { const j = P[cle], c = j.cap[Math.round(t * 60)], [a, b] = ["L_Toe0", "R_Toe0"].map(o => j.point(t, o)), av = p => p.x * Math.sin(c) + p.z * Math.cos(c), p = av(a) > av(b) ? a : b; return devant(p, j, t, .2).setY(.11); };
  // le défenseur touche le ballon du pied qui tacle ; sans geste, il le contrôle normalement
  const gagne = (cle, t) => { const g = sim.joueurs.find(j => j.cle === cle).gestes.find(g => g.def && Math.abs(g.t - t) < .03); if (!g) return controle(cle, t); const o = PIED[g.clip.replace("~", "")], p = P[cle].point(t, g.clip.endsWith("~") ? inverse(o) : o); return p.add(V(Math.sin(g.cap) * .15, 0, Math.cos(g.cap) * .15)).setY(.11); };
  const vol = (t0, t1, A, B, courbe = 0) => { const D = t1 - t0, vy = (B.y - A.y) / D + 4.9 * D, n = V(B.z - A.z, 0, A.x - B.x).normalize(); return { t0, t1, f: t => { const u = (t - t0) / D, s = t - t0; return V(A.x + (B.x - A.x) * u, A.y + vy * s - 4.9 * s * s, A.z + (B.z - A.z) * u).addScaledVector(n, courbe * 4 * u * (1 - u)); } }; };
  const roule = (t0, t1, A, B, frein = .22) => ({ t0, t1, f: t => { const u = borne((t - t0) / (t1 - t0), 0, 1), s = u * (1 + frein * (1 - u)); return V().lerpVectors(A, B, s); } });
  // conduite de balle : le ballon repart du pied qui passe devant, roule, ralentit, et le joueur le rattrape
  const conduite = (p, t0, t1, A, B) => {
    const avance = t => { p.poser(t, 0, null); const c = p.cap[Math.round(t * 60)], s = Math.sin(c), k = Math.cos(c); let m = null; for (const n of ["L_Toe0", "R_Toe0"]) { const w = p.os[n].getWorldPosition(V()), d = (w.x - p.groupe.position.x) * s + (w.z - p.groupe.position.z) * k; if (!m || d > m.d) m = { d, p: w.add(V(s * .16, 0, k * .16)).setY(.11) }; } return m; };
    // pendant une roulette, la semelle emmène le ballon sous le corps
    const spins = sim.joueurs.find(j => P[j.cle] === p).gestes.filter(g => g.clip.startsWith("spin") && g.t > t0 && g.t < t1).map(g => ({ a: g.t - .3, b: Math.min(g.t + .7, t1 - .2), cap: g.cap })), dans = t => spins.some(s => t > s.a - .12 && t < s.b + .12);
    const L = [], touches = [{ t: t0, p: A }]; for (let t = t0; t <= t1; t += 1 / 60) L.push({ t, ...avance(t) });
    for (let i = 1; i < L.length - 1; i++) if (!dans(L[i].t) && L[i].d >= L[i - 1].d && L[i].d > L[i + 1].d && L[i].t - touches.at(-1).t > .42 && t1 - L[i].t > .34) touches.push(L[i]);
    for (const s of spins) for (let t = Math.max(s.a, t0 + .05); t < s.b; t += 1 / 30) { const k = Math.min(p.n - 1, Math.round(t * 60)), u = (t - s.a) / (s.b - s.a), av = .42 - .2 * Math.sin(u * Math.PI); touches.push({ t, direct: true, p: V(p.x[k] + Math.sin(s.cap) * av, .11, p.z[k] + Math.cos(s.cap) * av) }); }
    touches.sort((a, b) => a.t - b.t); touches.push({ t: t1, p: B });
    return { t0, t1, f: t => { let i = 0; while (i < touches.length - 2 && t >= touches[i + 1].t) i++; const a = touches[i], b = touches[i + 1], u = borne((t - a.t) / (b.t - a.t), 0, 1), r = a.direct && b.direct ? 0 : i === touches.length - 2 ? .15 : .42; return V().lerpVectors(a.p, b.p, u * (1 + r * (1 - u))); } };
  };
  segments = []; const p0 = P[sim.premier]; let porteur = p0, t = 0, ici = V(p0.x[0] + Math.sin(p0.cap[0]) * .6, .11, p0.z[0] + Math.cos(p0.cap[0]) * .6);
  M.forEach((m, i) => {
    if (m.type === "duel") {      // le ballon est au point de contact entre les deux pieds, puis il suit le défenseur
      if (m.pour) {      // tacle glissé : le pied chasse le ballon, un coéquipier le ramasse plus loin
        const A = gagne(m.vers, m.t0), B = controle(m.pour, m.t1); segments.push(conduite(porteur, t, m.t0, ici, A), roule(m.t0, m.t1, A, B, .6)); porteur = P[m.pour]; t = m.t1; ici = B; return;
      }
      const A = gagne(m.vers, m.t0), B = controle(m.vers, m.t1); segments.push(conduite(porteur, t, m.t0, ici, A), roule(m.t0, m.t1, A, B, m.glisse ? .5 : .2)); porteur = P[m.vers]; t = m.t1; ici = B; return;
    }
    const volee = m.t0 - t < .02, A = volee && i ? ici : frappe(m.de, m.t0, false); if (!volee) segments.push(conduite(porteur, t, m.t0, ici, A));
    const s = M[i + 1];
    if (m.contre) {      // le ballon tape le défenseur et part sur le côté
      const B = gagne(m.contre, m.t1).setY(.25), s = B.z > A.z ? 1 : -1, r1 = V(B.x - 3, .11, B.z + s * 5), r2 = V(B.x - 4.5, .11, B.z + s * 8.5);
      segments.push(vol(m.t0, m.t1, A, B), vol(m.t1, m.t1 + .6, B, r1), roule(m.t1 + .6, m.t1 + 1.9, r1, r2), roule(m.t1 + 1.9, 99, r2, r2, 0));
    } else if (m.type === "tir") {
      const z = m.cote, B = m.but ? V(52.55, .5 + (sim.n * 7 % 10) * .13, z * 2.9) : P.d1.point(m.t1, "L_Hand", "R_Hand").add(V(-.12, 0, 0));
      segments.push(vol(m.t0, m.t1, A, B, .15 * z));
      if (m.but) { const F = V(54.1, Math.max(.3, B.y - .15), z * 3.05), S = V(53.9, .11, z * 2.8); segments.push(vol(m.t1, m.t1 + .09, B, F), vol(m.t1 + .09, m.t1 + .5, F, S), roule(m.t1 + .5, m.t1 + 1.3, S, V(53.5, .11, z * 2.6)), roule(m.t1 + 1.3, 99, V(53.5, .11, z * 2.6), V(53.5, .11, z * 2.6), 0)); }
      else { const r1 = V(52.9, .11, z * 8), r2 = V(54.4, .11, z * 11.5); segments.push(vol(m.t1, m.t1 + .8, B, r1), roule(m.t1 + .8, m.t1 + 1.8, r1, r2), roule(m.t1 + 1.8, 99, r2, r2, 0)); }
    } else {
      const direct = s && s.t0 - m.t1 < .02, B = direct ? frappe(m.vers, m.t1, true) : m.coupe ? gagne(m.vers, m.t1) : controle(m.vers, m.t1); porteur = P[m.vers]; t = m.t1; ici = B;
      segments.push(m.haute ? vol(m.t0, m.t1, A, B, m.type === "centre" ? (A.z < B.z ? -1 : 1) * .9 : .4) : roule(m.t0, m.t1, A, B));
      if (m.coupe) { const suite = m.t1 + (m.glisse ? 1.05 : .4), C = controle(m.vers, suite); segments.push(roule(m.t1, suite, B, C, m.glisse ? .5 : .2)); t = suite; ici = C; }
    }
  });
  if (!tir) { const p = porteur, c = p.cap[p.n - 1]; segments.push(conduite(p, t, DUREE - .02, ici, V(p.x[p.n - 1] + Math.sin(c) * .5, .11, p.z[p.n - 1] + Math.cos(c) * .5))); segments.push(roule(DUREE - .02, 99, posBallon(DUREE - .021), posBallon(DUREE - .021), 0)); }
}
const posBallon = t => (segments.find(s => t < s.t1) ?? segments.at(-1)).f(t);
const axe = V(), qr = new THREE.Quaternion(); let dernier;
function placerBallon(t, dt) {
  const p = posBallon(t); ballon.position.copy(p);
  if (dt && dernier) { const d = p.clone().sub(dernier), l = d.length(); if (l > 1e-5 && l < 3) { axe.set(d.z, 0, -d.x); if (axe.lengthSq() > 1e-9) ballon.quaternion.premultiply(qr.setFromAxisAngle(axe.normalize(), l / .11 * (p.y > .2 ? .35 : 1))); } }
  dernier = p; return p;
}

/* ---- caméras ---- */
let suiviTV;
function preparerCameraTele() {      // suit le ballon avec l'inertie d'un vrai cadreur
  const n = Math.ceil(DUREE * 60) + 2, X = new Float32Array(n), Z = new Float32Array(n); let x = borne(posBallon(0).x + 4, -38, 46), z = posBallon(0).z * .62, vx = 0, vz = 0;
  for (let i = 0; i < n; i++) { const b = posBallon(Math.min(DUREE, i / 60 + .25)), bx = borne(b.x + 3.5, -38, 46.5), bz = b.z * (b.z > 0 ? 1 : .62); vx += ((bx - x) * 7 - vx * 5.0) / 60; vz += ((bz - z) * 7 - vz * 5.0) / 60; x += vx / 60; z += vz / 60; X[i] = x; Z[i] = z; }
  suiviTV = t => { const f = borne(t * 60, 0, n - 1.01), i = Math.floor(f), u = f - i; return V(X[i] * (1 - u) + X[i + 1] * u, 0, Z[i] * (1 - u) + Z[i + 1] * u); };
}
const tremble = (t, a) => V(Math.sin(t * 2.1) + Math.sin(t * 3.7), Math.sin(t * 2.9 + 1), 0).multiplyScalar(a);
let cadreTir;
const VUES = {
  tele(t) { const c = suiviTV(t); return { pos: V(c.x * .9 + 2.5, 17.5, 43 + c.z * .35), but: V(c.x + .07 * Math.sin(t * 2.3) + .04 * Math.sin(t * 5.1), .8 + .04 * Math.sin(t * 3.1 + 1), c.z), champ: 20 - 3.5 * THREE.MathUtils.smoothstep(c.x, 26, 42) + .12 * Math.sin(t * 1.7) }; },
  tactique(t) { const c = suiviTV(t), x = borne(c.x * .72, -24, 24); return { pos: V(x, 66, 46), but: V(x, 0, 5), champ: 50 }; },
  bord(t) { const c = suiviTV(t); const z = Math.min(36, 17 + c.z * .6), d = Math.hypot(6, z - c.z); return { pos: V(c.x - 5, 1.7, z), but: V(c.x + 1, 1.05, c.z), champ: borne(2 * Math.atan(3.9 / d) * 57.3, 26, 48) }; },
  // tout près du dribbleur, à hauteur de hanche
pres(t) { const { x, z } = centre(t), h = gros.find(([a, b]) => t > a && t < b)?.[2] ?? 0; return { pos: V(x + .9 + h * 1.6, 1.3 + h * 1.3, z + 5), but: V(x + .15, .62, z), champ: 36 }; },
  surface(t) { const k = cadreTir; if (!k) return VUES.bord(t); const u = t - k.t; return { pos: V(k.x - 6.2 + u * .35, 1.15, k.z + k.s * 4.6), but: V(k.x + 3 + u * 1.2, 1.1, k.z * .72), champ: 42 }; },
  filet(t) { const k = cadreTir; if (!k) return VUES.bord(t); const b = posBallon(borne(t, k.t - .6, k.fin + .1)); return { pos: V(52.2, 1.35, -k.cote * 8.4), but: V(b.x * .3 + k.x * .7 - 2, 1.05, b.z * .3 + k.z * .5), champ: 42 }; },
};
/* Enchaînement : direct télé, puis deux ralentis s'il y a un tir. */
let PLANS = [], TOTAL = 1, gros = [];
/** Position lissée du ballon, pour une caméra proche qui ne tremble pas. */
function centre(t) { let x = 0, z = 0; for (let k = -4; k <= 4; k++) { const b = posBallon(borne(t + k * .11, 0, DUREE)); x += b.x / 9; z += b.z / 9; } return { x, z }; }
/** Un dribble se filme toujours du même côté (sens du jeu) ; la caméra monte si un joueur passe devant elle. */
function masque(a, b) {
  let n = 0;
  for (let t = Math.max(0, a); t < Math.min(b, DUREE); t += .2) { const o = centre(t); for (const k in P) { const p = P[k], f = Math.min(p.n - 1, Math.round(t * 60)), dz = p.z[f] - o.z; if (dz > .5 && dz < 6 && Math.abs(p.x[f] - o.x - .5) < 1.8) n++; } }
  return n > 1 ? 1 : 0;
}
function preparerPlans(tir, perte) {
  cadreTir = null; PLANS = [{ vue: "tele", de: 0, a: DUREE - .05, v: 1 }];
  if (tir) { const b = posBallon(tir.t0), s = b.z >= 0 ? 1 : -1; cadreTir = { t: tir.t0, fin: tir.t1, x: b.x, z: b.z, s, cote: tir.cote };
    PLANS[0].a = Math.min(DUREE - .05, tir.t1 + 1.7); PLANS.push({ vue: "surface", de: tir.t0 - .6, a: tir.t1 + .6, v: .55, ralenti: true }); }
  if (perte) { const b = posBallon(perte.t1); cadreTir = { t: perte.t1, fin: perte.t1, x: b.x, z: b.z, s: b.z >= 0 ? 1 : -1, cote: 1 }; PLANS.push({ vue: "surface", de: Math.max(0, perte.t1 - 1.3), a: perte.t1 + .5, v: .55, ralenti: true }); }
  // moments où la vue « Gros plan », choisie à la main, doit monter un peu pour ne pas être masquée
  gros = []; for (const t of scenario.sim.feintes) { const a = t - .8, b = t + 1.5, d = gros.at(-1); if (d && a - d[1] < 1.4) d[1] = b; else gros.push([a, b]); }
  // et quand un défenseur prend le ballon au sol
  if (perte) { const d = gros.at(-1), t = perte.type === "duel" ? perte.t0 : perte.t1, a = t - .9; if (d && a - d[1] < 1.4) d[1] = t + 2.4; else if (!perte.haute) gros.push([a, t + 2.4]); }
  for (const g of gros) g[2] = masque(g[0], g[1]);
  let c = 0; for (const p of PLANS) { p.t0 = c; c += (p.a - p.de) / p.v; } TOTAL = c;
}

/* ---- image ---- */
const image = new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: 4 }); image.depthTexture = new THREE.DepthTexture(4, 4, THREE.UnsignedIntType);
const compo = new EffectComposer(rendu, new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType }));
// profondeur de champ : l'arrière-plan devient flou dans les plans rapprochés, comme avec un vrai téléobjectif
const PLEIN = "varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }";
const flou = new ShaderPass({ uniforms: { tDiffuse: { value: null }, prof: { value: image.depthTexture }, net: { value: 8 }, force: { value: 0 }, ratio: { value: 1.7 } }, vertexShader: PLEIN,
  fragmentShader: `uniform sampler2D tDiffuse, prof; uniform float net, force, ratio; varying vec2 vUv;
    float dist(vec2 p){ float z = texture2D(prof, p).r; return 0.1 * 400.0 / (400.0 - z * 399.9); }
    float rayon(float d){ return force * clamp((abs(d - net) - net * 0.35) / d, 0.0, 1.0); }
    void main(){ float d0 = dist(vUv), r0 = rayon(d0); vec3 s = texture2D(tDiffuse, vUv).rgb; float w = 1.0;
      if (r0 > 0.0004) for (int i = 1; i < 22; i++) { float a = float(i) * 2.39996, r = sqrt(float(i) / 22.0) * r0; vec2 p = vUv + vec2(cos(a), sin(a) * ratio) * r;
        float d = dist(p), k = d > d0 - 1.0 ? 1.0 : smoothstep(0.0, r0, rayon(d)); s += min(texture2D(tDiffuse, p).rgb, vec3(4.0)) * k; w += k; }
      gl_FragColor = vec4(s / w, 1.0); }` });
const lueur = new UnrealBloomPass(new THREE.Vector2(4, 4), .22, .5, 1.1);
const finition = new ShaderPass({ uniforms: { tDiffuse: { value: null }, temps: { value: 0 }, point: { value: new THREE.Vector2(1, 1) } }, vertexShader: PLEIN,
  fragmentShader: `uniform sampler2D tDiffuse; uniform float temps; uniform vec2 point; varying vec2 vUv; void main(){ vec2 d = vUv - 0.5; vec3 c = texture2D(tDiffuse, vUv).rgb;
    vec3 n = texture2D(tDiffuse, vUv + vec2(0.0, point.y)).rgb, s = texture2D(tDiffuse, vUv - vec2(0.0, point.y)).rgb, e = texture2D(tDiffuse, vUv + vec2(point.x, 0.0)).rgb, o = texture2D(tDiffuse, vUv - vec2(point.x, 0.0)).rgb;
    c = clamp(c + (c * 4.0 - n - s - e - o) * 0.16, min(c, min(min(n, s), min(e, o))), max(c, max(max(n, s), max(e, o)))); // contours plus nets, sans halo
    float l = dot(c, vec3(0.3, 0.59, 0.11)); c = mix(vec3(l), c, 1.0); c = mix(c, c * c * (3.0 - 2.0 * c), 0.28); c *= 1.0 - dot(d, d) * 0.14;
    c += (fract(sin(dot(vUv * 913.0 + temps, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) * 0.008; gl_FragColor = vec4(c, 1.0); }` });
compo.addPass(new TexturePass(image.texture)); compo.addPass(flou); compo.addPass(lueur); compo.addPass(new OutputPass()); compo.addPass(finition);
let echelle = Math.min(devicePixelRatio, 1.5), economie = 0;
/** Ordinateur trop lent : on retire des détails un par un (1 lueur, 2 ombres plus légères, 3 brins d'herbe, 4 résolution de l'écran). L'image reste ainsi nette ; le niveau 5, un peu moins fin, ne sert que sous 24 images/s. */
function alleger(n) {
  economie = n; lueur.enabled = n < 1;
  const cote = n < 2 ? 2048 : 1024; scene.traverse(o => { if (o.isDirectionalLight && o.castShadow && o.shadow.mapSize.x !== cote) { o.shadow.mapSize.set(cote, cote); o.shadow.map?.dispose(); o.shadow.map = null; } });
  const e = Math.min(devicePixelRatio, n < 4 ? 1.5 : 1) * (n < 5 ? 1 : .85); if (e !== echelle) { echelle = e; dimensionner(); }
}
function dimensionner() { const c = $("ecran"), l = c.clientWidth, h = c.clientHeight; rendu.setPixelRatio(echelle); rendu.setSize(l, h, false); compo.setPixelRatio(echelle); compo.setSize(l, h); const L = Math.round(l * echelle), H = Math.round(h * echelle); if (image.width !== L || image.height !== H) { image.depthTexture.dispose(); image.depthTexture = flou.uniforms.prof.value = new THREE.DepthTexture(L, H, THREE.UnsignedIntType); image.dispose(); image.setSize(L, H); } finition.uniforms.point.value.set(1 / L, 1 / H); flou.uniforms.ratio.value = l / h; camera.aspect = l / h; camera.updateProjectionMatrix(); }

const etat = { temps: 0, lecture: false, vitesse: 1, vue: "auto", plan: -1 };
function afficher(temps, dt) {
  if (!scenario) return afficherVide(temps);
  const plan = PLANS.findLast(p => temps >= p.t0) ?? PLANS[0], k = PLANS.indexOf(plan), t = Math.min(DUREE - .05, plan.de + (temps - plan.t0) * plan.v);
  if (k !== etat.plan) { etat.plan = k; dt = 0; $("replay").hidden = !plan.ralenti; }
  const da = dt * plan.v, b = placerBallon(t, da);
  for (const p of joueurs) p.poser(t, da, b);
  const vue = etat.vue === "auto" ? plan.vue : etat.vue, c = VUES[vue](t), etroit = camera.aspect < 1.2 ? 1.35 : 1;
  camera.position.copy(c.pos); if (vue !== "tele") camera.position.add(tremble(temps, .006)); camera.lookAt(c.but); if (camera.fov !== c.champ * etroit) { camera.fov = c.champ * etroit; camera.updateProjectionMatrix(); }
  const haut = vue === "tactique", ferveur = borne((b.x - 12) / 34, .1, 1);
  stade.ombres(haut ? 60 : vue === "tele" ? 24 : 17); stade.maj(temps, haut ? V(c.but.x, 0, 0) : V(borne(c.but.x, -46, 48), 0, vue === "tele" || vue === "bord" || vue === "pres" ? b.z * .75 : c.but.z * .5), ferveur, vue !== "tele" && !haut && economie < 3);
  pastilles.forEach((m, i) => { m.visible = haut; if (haut) m.position.set(joueurs[i].groupe.position.x, .03, joueurs[i].groupe.position.z + 1.5); });
  const tir = scenario.sim.moments.find(m => m.type === "tir"); $("score-but").textContent = tir?.but && (t >= tir.t1 || plan.ralenti) ? "1 - 0" : "0 - 0";
  const R = scenario.sim.resultat, dernier = scenario.sim.moments.at(-1), fini = dernier?.t1 ?? Infinity, lutte = dernier?.type === "duel" && t > dernier.t0 - .5 && t < dernier.t1;
  const L = scenario.sim.legendes.findLast(l => t >= l.t), e = L; const fin = R.type !== "fin" && (t >= fini || plan.ralenti); $("dit").hidden = lutte || !(fin || e?.texte); $("dit").textContent = fin ? R.texte : e?.texte ?? ""; $("dit").dataset.r = fin ? R.type : "";
  const s = 12 * 60 + t; $("chrono").textContent = `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  
  $("piste").value = temps / TOTAL * 1000; finition.uniforms.temps.value = temps % 10;
  const loin = vue === "tele" || haut; flou.enabled = !loin; flou.uniforms.net.value = vue === "filet" ? 5.5 : vue === "bord" ? Math.max(6, camera.position.distanceTo(b)) : vue === "surface" ? 7.5 : camera.position.distanceTo(c.but); flou.uniforms.force.value = vue === "bord" ? .005 : .0075;
  contacts.maj(joueurs, ballon);
  son.maj(t, da, ferveur, plan.v);
  volet(temps);
  rendu.setRenderTarget(image); rendu.render(scene, camera); rendu.setRenderTarget(null); compo.render(dt);
}

/** Avant la première tactique : le stade vide, vu de la tribune. */
function afficherVide(temps) {
  camera.position.set(-14 + Math.sin(temps * .1) * 3, 15, 46); camera.lookAt(16, 1, -6); if (camera.fov !== 34) { camera.fov = 34; camera.updateProjectionMatrix(); }
  ballon.position.set(0, .11, 0); stade.maj(temps, V(10, 0, 0), .2, false); flou.enabled = false; contacts.maj(joueurs, ballon);
  rendu.setRenderTarget(image); rendu.render(scene, camera); rendu.setRenderTarget(null); compo.render(0);
}

/** Volet aux couleurs du match entre le direct et les ralentis. */
function volet(temps) {
  const p = PLANS.find((q, i) => i && Math.abs(temps - q.t0) < .4), v = $("volet"); v.hidden = !p || etat.vue !== "auto" || !etat.lecture;
  if (!v.hidden) v.style.transform = `translateX(${((temps - p.t0) / .4 * 135).toFixed(2)}%) skewX(-18deg)`;
}

let avant = 0, lent = 0, images = 0, chronoIps = 0;
function boucle(maintenant) {
  requestAnimationFrame(boucle);
  const reel = (maintenant - avant) / 1000, dt = Math.min(.05, reel); avant = maintenant; if (document.hidden) return;
  // allège l'image si l'ordinateur ne suit pas, sans compter les moments où l'agent calcule
  images++; if (reel < 1) chronoIps += reel; if (chronoIps >= 1) { const ips = images / chronoIps; $("ips").textContent = `${Math.round(ips)} images/s`; images = chronoIps = 0;
    if (ips < 45 && etat.lecture && !occupe) lent++; else lent = 0; if (lent >= 2 && (economie < 4 || economie < 5 && ips < 24)) { alleger(economie + 1); lent = 0; } }
  if (!scenario) { afficherVide(maintenant / 1000); return; }
  if (!etat.lecture) { if (etat.redessiner) { etat.redessiner = false; afficher(etat.temps, 0); } return; }
  etat.temps += dt * etat.vitesse; if (etat.temps >= TOTAL) { etat.temps = 0; etat.plan = -1; }
  afficher(etat.temps, dt * etat.vitesse);
}

/* ---- la demande de l'entraîneur ---- */
const jouer = v => { etat.lecture = v; $("lire").textContent = v ? "Pause" : "Lecture"; son.pause(!v); };
let occupe = false;
const dire = (texte, u) => { $("etat").textContent = texte; $("jauge").style.width = (u ?? 0) * 100 + "%"; };
const pause = () => new Promise(f => setTimeout(f)); let derniereDemande = "";
/** L'agent passe par le serveur Django : la clé de l'IA et la consigne n'arrivent jamais dans le navigateur. */
const appel = async messages => {
  const { urlIa, csrf } = $("cadre").dataset;
  const r = await fetch(urlIa, { method: "POST", headers: { "Content-Type": "application/json", "X-CSRFToken": csrf, "X-Requested-With": "XMLHttpRequest" }, body: JSON.stringify({ messages }) }).catch(() => null);
  const d = await r?.json().catch(() => null); if (d?.ok) return d.texte;
  throw new Error(d?.erreur ?? (r ? "le serveur n'a pas répondu correctement." : "le serveur ne répond pas. Vérifie qu'il tourne."));
};
let mienne = null, bonne = null;      // la tactique de l'entraîneur et la bonne tactique proposée par l'IA, avec leurs mouvements déjà préparés
async function preparer(x) {
  dire("Les 22 joueurs préparent leurs mouvements", .4);
  x.mouvements ??= await cuireTous(x.sim, (n, sur) => dire(`Les joueurs préparent leurs mouvements : ${n} sur ${sur}`, .4 + .6 * n / sur)); return x;
}
/** Installe une version de la tactique, affiche son résultat et lance l'action. */
function montrer(x) {
  installer(x.plan, x.sim, x.mouvements); const gagne = reussie(x.plan, x.sim), p = x.sim.problemes;
  $("titre").textContent = (x === bonne ? "La bonne tactique : " : "") + x.sim.resultat.texte; $("titre").dataset.r = gagne ? "but" : "perdu";
  $("note").textContent = [`Défense adverse : ${x.sim.defense.nom}.`, `Ta tactique passe contre ${x.passe} défense${x.passe > 1 ? "s" : ""} sur ${x.total}.`.replace("Ta tactique", x === bonne ? "Elle" : "Ta tactique"), !gagne && p.length && `Attention : ${p.join(" ")}`].filter(Boolean).join(" ");
  $("planifier").hidden = !gagne; $("parade").hidden = gagne && x !== bonne; $("parade").textContent = x === bonne ? "Revoir ma tactique" : "Voir la bonne tactique";
  $("conseils").hidden = x !== bonne; $("conseils").replaceChildren(...(x === bonne ? x.conseils : []).slice(0, 5).map(c => Object.assign(document.createElement("li"), { textContent: c })));
  $("travail").hidden = $("accueil").hidden = true; $("barre").hidden = $("score").hidden = false; etat.temps = 0; etat.plan = -1; jouer(!window.sansBoucle); etat.redessiner = true;
}
/** L'adversaire choisit sa défense, puis les joueurs préparent leurs mouvements et l'action commence. */
async function monter(plan) {
  $("travail").hidden = false; dire("L'adversaire se prépare à te résister", .3); await pause();
  const x = await preparer({ plan, ...await affronter(plan, pause) }); mienne = x; bonne = null; montrer(x);
}
async function lancer(travail) {
  if (occupe) return; occupe = true; $("envoyer").disabled = true; $("erreur").textContent = ""; jouer(false); $("travail").hidden = false; dire("L'IA lit ta tactique", .05);
  try { await travail(); } catch (e) { console.error(e); $("travail").hidden = true; $("erreur").textContent = "La tactique n'a pas pu être jouée : " + (e?.message ?? e); }
  occupe = false; $("envoyer").disabled = false;
}
const ecrire = texte => lancer(async () => {
  let k = 0; const r = await concevoir(texte, appel, m => dire(m, Math.min(.38, .08 + .06 * k++)), scenario?.plan ?? null);
  if (r.refus) { $("travail").hidden = true; $("erreur").textContent = r.refus; return; }
  derniereDemande = texte; await monter(r.plan);
});
const parade = () => lancer(async () => {
  if (bonne && scenario.plan === bonne.plan) return montrer(mienne);
  if (!bonne) {
    dire("L'IA cherche la bonne tactique", .05);
    const r = await bonneTactique(derniereDemande, mienne.plan, mienne.sim, appel, (m, u) => dire(m, .05 + .33 * (u ?? 0)));
    if (!r) { $("travail").hidden = true; $("erreur").textContent = "L'IA n'a pas trouvé de tactique qui passe cette défense. Essaie une autre idée : plus vite, ou par l'autre côté."; return; }
    bonne = await preparer(r);
  }
  montrer(bonne);
});

async function demarrer() {
  const jauge = v => dire("Ouverture du stade", v);
  await document.fonts.load("800 40px 'Barlow Condensed'").catch(() => {});
  recruter().catch(() => {});
  const [herbe, foule, exemples] = await Promise.all([new THREE.TextureLoader().loadAsync(M + "gazon.jpg"), new THREE.TextureLoader().loadAsync(M + "public.webp"), fetch(M + "exemples.json").then(r => r.json()), charger(v => jauge(v * .9))]);
  stade = creerStade(scene, herbe, rendu, foule); ballon = creerBallon(); scene.add(ballon); creerEquipes(); contacts = creerContacts(joueurs.length); scene.add(contacts); jauge(1);
  dimensionner(); new ResizeObserver(() => { dimensionner(); etat.redessiner = true; }).observe($("ecran")); await rendu.compileAsync(scene, camera);
  $("lire").onclick = () => jouer(!etat.lecture);
  $("revoir").onclick = () => { etat.temps = 0; etat.plan = -1; jouer(true); };
  $("lenteur").onclick = e => { etat.vitesse = etat.vitesse === 1 ? .3 : 1; e.target.setAttribute("aria-pressed", etat.vitesse !== 1); };
  $("camera").onchange = e => { etat.vue = e.target.value; etat.plan = -1; etat.redessiner = true; };
  $("piste").oninput = e => { etat.temps = e.target.value / 1000 * TOTAL * .9999; etat.plan = -1; jouer(false); etat.redessiner = true; };
  $("son").onclick = async e => { const actif = await son.basculer(); e.target.textContent = actif ? "Couper le son" : "Mettre le son"; e.target.setAttribute("aria-pressed", actif); };
  $("plein").onclick = () => { (document.fullscreenElement ? document.exitFullscreen() : $("stade").requestFullscreen())?.catch?.(() => {}); };
  addEventListener("keydown", e => { if (e.code === "Space" && !/BUTTON|SELECT|TEXTAREA|INPUT/.test(e.target.tagName) && scenario) { e.preventDefault(); jouer(!etat.lecture); } });
  $("parade").onclick = parade;
  // la tactique qui marche devient une séance : la fenêtre « Planifier » s'ouvre déjà remplie, l'entraîneur vérifie et enregistre
  $("planifier").onclick = () => {
    const { plan } = scenario, conseils = bonne && plan === bonne.plan ? bonne.conseils : [];
    const description = [derniereDemande && `Tactique : ${derniereDemande}`, "Déroulement :", ...plan.etapes.map((e, i) => `${i + 1}. ${e.texte}`), conseils.length && "Conseils de l'IA :", ...conseils.map(c => `- ${c}`)].filter(Boolean).join("\n").slice(0, 1900);
    sessionStorage.setItem("tactique3d", JSON.stringify({ titre: `Tactique : ${plan.titre ?? "nouvelle combinaison"}`.slice(0, 140), description })); location.href = $("cadre").dataset.urlPlanning;
  };
  $("demande").onsubmit = e => { e.preventDefault(); const t = $("texte").value.trim(); if (t) ecrire(t); else $("texte").focus(); };
  $("texte").onkeydown = e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("demande").requestSubmit(); } };
  for (const x of exemples) { const b = document.createElement("button"); b.type = "button"; b.textContent = x.demande; b.onclick = () => { $("texte").value = derniereDemande = x.demande; lancer(() => monter(x.plan)); }; $("exemples").append(b); }
  window.essai = { alleger, taille: e => { echelle = e; dimensionner(); }, VUES, etat, afficher, get TOTAL() { return TOTAL; }, get P() { return P; }, get scenario() { return scenario; }, posBallon, rendu, camera, scene, exemples, monter, simuler, segments: () => segments };
  $("travail").hidden = true; $("accueil").hidden = false; if (!window.sansBoucle) requestAnimationFrame(t => { avant = t; boucle(t); });
}
demarrer().catch(e => { console.error(e); dire("La 3D n'a pas pu démarrer : " + e.message, 0); });
