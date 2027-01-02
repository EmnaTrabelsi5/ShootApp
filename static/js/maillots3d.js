/* =========================================================
   YALLA • Maillots en 3D (three.js)
   - tringle : chaque maillot est un vrai volume (tissu bombé, plis, manches),
     suspendu à son cintre ; il suit les boutons de la page (glisser, filtres,
     survol, balancement) et pivote de face au survol
   - fiche : le maillot décroché tourne en 3D (dos ↔ face)
   Si WebGL n'est pas disponible, les maillots dessinés (SVG) restent affichés.
   ========================================================= */
import * as THREE from "three";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const gs = window.gsap;
const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const FONT = '"Barlow Condensed", "Inter", sans-serif';

/* ---------- Silhouette du maillot (mêmes unités que le SVG : 220 × 300) ---------- */
const Y0 = 30, Y1 = 300; // zone du tissu (le crochet est au-dessus)
const CONTOUR = (() => {
  const p = [[82, 36]];
  const q = (c, f, n) => { const a = p[p.length - 1]; for (let i = 1; i <= n; i++) { const t = i / n, u = (1 - t) ** 2, v = 2 * (1 - t) * t, w = t * t; p.push([u * a[0] + v * c[0] + w * f[0], u * a[1] + v * c[1] + w * f[1]]); } };
  const l = (f, n) => { const a = p[p.length - 1]; for (let i = 1; i <= n; i++) { const t = i / n; p.push([a[0] + (f[0] - a[0]) * t, a[1] + (f[1] - a[1]) * t]); } };
  q([110, 46], [138, 36], 12);          // col (dos)
  l([178, 47], 7);                      // épaule
  q([195, 68], [208, 103], 9);          // manche, bord extérieur
  l([186, 118], 5);                     // bas de manche
  l([166, 92], 6);                      // dessous de bras
  q([160, 190], [169, 287], 16);        // flanc
  q([110, 298], [51, 287], 16);         // bas du maillot
  q([60, 190], [54, 92], 16);           // flanc
  l([34, 118], 6);
  l([12, 103], 5);
  q([25, 68], [42, 47], 9);
  l([82, 36], 7);
  p.pop();
  return p;
})();

const dedans = (x, y) => {
  let c = false;
  for (let i = 0, j = CONTOUR.length - 1; i < CONTOUR.length; j = i++) {
    const [xi, yi] = CONTOUR[i], [xj, yj] = CONTOUR[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};
const plusProche = (x, y) => {
  let best = Infinity, bx = 0, by = 0;
  for (let i = 0, j = CONTOUR.length - 1; i < CONTOUR.length; j = i++) {
    const [ax, ay] = CONTOUR[j], [cx, cy] = CONTOUR[i];
    const dx = cx - ax, dy = cy - ay;
    let t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1);
    t = Math.max(0, Math.min(1, t));
    const px = ax + dx * t, py = ay + dy * t, d = (x - px) ** 2 + (y - py) ** 2;
    if (d < best) { best = d; bx = px; by = py; }
  }
  return [Math.sqrt(best), bx, by];
};

/* Grille calée sur la silhouette : les points extérieurs sont ramenés sur le bord */
const GRILLE = (() => {
  const NX = 66, NY = 88, n = (NX + 1) * (NY + 1);
  const sx = new Float32Array(n), sy = new Float32Array(n), d = new Float32Array(n);
  for (let j = 0; j <= NY; j++) for (let i = 0; i <= NX; i++) {
    const k = j * (NX + 1) + i;
    let x = (220 * i) / NX, y = Y0 + ((Y1 - Y0) * j) / NY;
    const [dist, bx, by] = plusProche(x, y);
    if (dedans(x, y)) d[k] = dist; else { x = bx; y = by; d[k] = 0; }
    sx[k] = x; sy[k] = y;
  }
  const avant = [], arriere = [];
  const garde = (a, b, c) => {
    const cx = (sx[a] + sx[b] + sx[c]) / 3, cy = (sy[a] + sy[b] + sy[c]) / 3;
    const aire = Math.abs((sx[b] - sx[a]) * (sy[c] - sy[a]) - (sx[c] - sx[a]) * (sy[b] - sy[a]));
    return aire > 0.02 && dedans(cx, cy);
  };
  for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
    const a = j * (NX + 1) + i, b = a + 1, c = a + NX + 1, e = c + 1;
    if (garde(a, c, b)) { avant.push(a, c, b); arriere.push(a, b, c); }
    if (garde(b, c, e)) { avant.push(b, c, e); arriere.push(b, e, c); }
  }
  // Pour chaque point : l'intervalle de tissu qui le contient sur sa ligne (horizontale) et sur sa
  // colonne (verticale). Ils donnent la « section » locale du maillot : large pour le torse, étroite
  // pour les manches. Le volume est ensuite une demi-ellipse sur cette section (un vrai tube de
  // tissu, et non plus un coussin plat aux bords pincés).
  const coupe = (axe, v) => {
    const res = [];
    for (let i = 0, j = CONTOUR.length - 1; i < CONTOUR.length; j = i++) {
      const a = CONTOUR[j], b = CONTOUR[i];
      const p = axe ? 1 : 0, q = axe ? 0 : 1;              // axe 0 : ligne y = v ; axe 1 : colonne x = v
      if ((a[q] > v) !== (b[q] > v)) res.push(a[p] + ((v - a[q]) * (b[p] - a[p])) / (b[q] - a[q]));
    }
    return res.sort((m, o) => m - o);
  };
  const dans = (liste, v) => {
    for (let i = 0; i + 1 < liste.length; i += 2) if (v >= liste[i] && v <= liste[i + 1]) return [liste[i], liste[i + 1]];
    return null;
  };
  const hx = new Float32Array(n * 2), vy = new Float32Array(n * 2);
  for (let k = 0; k < n; k++) {
    const h = d[k] > 0 && dans(coupe(0, sy[k]), sx[k]);
    const v = d[k] > 0 && dans(coupe(1, sx[k]), sy[k]);
    hx[k * 2] = h ? h[0] : sx[k]; hx[k * 2 + 1] = h ? h[1] : sx[k];
    vy[k * 2] = v ? v[0] : sy[k]; vy[k * 2 + 1] = v ? v[1] : sy[k];
  }
  return { n, sx, sy, d, avant, arriere, hx, vy };
})();

const lisse = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

/* Proportions d'un vrai maillot : le dessin 2D est un peu long ; en 3D le bas du torse est
   raccourci et le corps légèrement élargi (la texture suit, elle est calée sur les UV). */
const galbe = (x, y) => [110 + (x - 110) * (1 + 0.07 * lisse(95, 150, y)), y < 100 ? y : 100 + (y - 100) * 0.86];

/* Une moitié du maillot : cote = +1 (dos, nom et numéro), -1 (devant, écusson)
   Volume : demi-ellipse sur la section locale (torse profond, manches en tubes), puis les plis
   d'un maillot qui pend sur son cintre : plis verticaux qui s'ouvrent vers le bas, plis en
   diagonale sous les bras, ourlet légèrement ondulé. */
function moitie(ph1, ph2, cote) {
  const { n, sx, sy, d, hx, vy } = GRILLE;
  const pos = new Float32Array(n * 3), uv = new Float32Array(n * 2);
  const ellipse = (a, b, v, max, k) => {
    const w = (b - a) / 2;
    if (w <= 0.01) return 0;
    const u = Math.min(1, Math.abs(v - (a + b) / 2) / w);
    return Math.min(w * k, max) * Math.sqrt(1 - u * u);
  };
  for (let k = 0; k < n; k++) {
    const x = sx[k], y = sy[k];
    let z = 0;
    if (d[k] > 0) {
      const zh = ellipse(hx[k * 2], hx[k * 2 + 1], x, 21, 0.42);          // section horizontale
      const zv = ellipse(vy[k * 2], vy[k * 2 + 1], y, 21, 0.55);          // section verticale (manches)
      z = Math.min(zh, zv);
      const bord = Math.min(d[k] / 9, 1);                                 // les plis s'effacent sur les bords
      const bas = lisse(110, 292, y);
      // plis verticaux : le tissu tombe du cintre et s'ouvre vers le bas
      z += bord * bas * (2.6 * Math.sin(x * 0.085 + ph1 + y * 0.004) + 1.4 * Math.sin(x * 0.19 + ph2));
      // plis en diagonale qui partent des aisselles
      const diag = lisse(86, 150, y) * (1 - lisse(150, 230, y));
      z += bord * diag * 1.6 * Math.sin((x - 110) * 0.11 * Math.sign(x - 110 || 1) - y * 0.09 + ph2);
      // poitrine un peu plus pleine sous le col, épaules arrondies par le cintre
      z += 3 * Math.exp(-(((y - 60) / 22) ** 2)) * Math.exp(-(((x - 110) / 46) ** 2)) * bord;
    }
    // ourlet et bas de manche : léger mouvement du tissu
    const yy = y + (d[k] === 0 && y > 270 ? 1.6 * Math.sin(x * 0.12 + ph1) : 0);
    const [gx, gy] = galbe(x, yy);
    pos[k * 3] = gx - 110;
    pos[k * 3 + 1] = -(gy - 4);
    pos[k * 3 + 2] = z * cote;
    uv[k * 2] = cote > 0 ? x / 220 : 1 - x / 220;
    uv[k * 2 + 1] = 1 - (y - Y0) / (Y1 - Y0);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  g.setIndex(cote > 0 ? GRILLE.avant : GRILLE.arriere);
  g.computeVertexNormals();
  return g;
}

/* Bords côtelés en relief : col et bas de manches (de vrais tubes, couleur d'accent) */
const bordure = (pts, r) => new THREE.TubeGeometry(
  new THREE.CatmullRomCurve3(pts.map(([x, y, z = 0]) => { const [gx, gy] = galbe(x, y); return new THREE.Vector3(gx - 110, -(gy - 4), z); })), 24, r, 8, false);
// dos (z > 0) : col rond ; devant (z < 0) : col en V
const GEO_COL = bordure([[82, 36, 0], [96, 39.5, 3], [110, 41, 4], [124, 39.5, 3], [138, 36, 0], [126, 43, -3], [110, 52, -4], [94, 43, -3], [82, 36, 0]], 2.1);
const GEO_POIGNETS = [
  bordure([[208, 103, 0], [197, 110.5, 6], [186, 118, 0], [197, 110.5, -6], [208, 103, 0]], 1.9),
  bordure([[12, 103, 0], [23, 110.5, 6], [34, 118, 0], [23, 110.5, -6], [12, 103, 0]], 1.9),
];
const couleurAccent = (gk) => (gk ? 0x151515 : 0xc9f23a);
const couleurInterieur = (gk) => (gk ? 0x4a3608 : 0x0a2c18);   // l'envers du tissu, dans l'ombre
const bords = (mat) => [GEO_COL, ...GEO_POIGNETS].map((g) => new THREE.Mesh(g, mat));
const VARIANTES = [[0.4, 1.9], [2.2, 0.3], [4.1, 3.3]].map(([a, b]) => ({ dos: moitie(a, b, 1), devant: moitie(a, b, -1) }));

/* ---------- Le vrai maillot : un modèle 3D ----------
   static/vendor/models/maillot.glb vient du modèle libre « Blank Soccer Jersey » de mint.gg
   (licence CC0 1.0, aucune attribution exigée, voir static/vendor/models/LICENCE.txt).
   Le fichier ne garde que la géométrie (positions, normales, triangles : 400 Ko au lieu de 1,2 Mo).
   Il est converti dans les unités du dessin (220 × 300) : la texture peinte (nom, numéro, motif)
   y est projetée de face et de dos. Si le fichier manque, le maillot dessiné plus haut sert. */
let MODELE = null;
const M_ECHELLE = 125.2, M_HAUT = 0.9517, M_Y = 28;   // haut du col du modèle → y = 28 du dessin
async function chargeModele() {
  const rep = await fetch(new URL("../vendor/models/maillot.glb?v=1", import.meta.url));
  if (!rep.ok) throw new Error(`maillot.glb : ${rep.status}`);
  const buf = await rep.arrayBuffer();
  const vue = new DataView(buf);
  if (vue.getUint32(0, true) !== 0x46546c67) throw new Error("maillot.glb : pas un fichier glTF");
  const lj = vue.getUint32(12, true);
  const j = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, lj)));
  const b0 = 20 + lj + 8;
  const lit = (i, T, k) => { const a = j.accessors[i], bv = j.bufferViews[a.bufferView]; return new T(buf, b0 + (bv.byteOffset || 0), a.count * k); };
  const P = lit(0, Float32Array, 3), N = lit(1, Float32Array, 3), I = lit(2, Uint16Array, 1);
  const n = P.length / 3, S = M_ECHELLE;
  const pos = new Float32Array(n * 3), nor = new Float32Array(n * 3), uvDos = new Float32Array(n * 2), uvDvt = new Float32Array(n * 2);
  const poignet = new Uint8Array(n);
  let maxP = [-Infinity, -Infinity];
  const axe = (X, Y) => 0.24 * Math.abs(X) - 0.97 * Y;          // le long de la manche, vers le bas de manche
  for (let k = 0; k < n; k++) {
    // le modèle regarde vers +z : on le tourne d'un demi-tour (le dos, avec le numéro, vers +z)
    const X = -P[k * 3], Y = P[k * 3 + 1], Z = -P[k * 3 + 2];
    const sx = 110 + X * S, sy = M_Y + (M_HAUT - Y) * S;
    pos[k * 3] = X * S; pos[k * 3 + 1] = -(sy - 4); pos[k * 3 + 2] = Z * S - 12;   // l'arête des épaules (un peu vers le dos) sur le cintre
    nor[k * 3] = -N[k * 3]; nor[k * 3 + 1] = N[k * 3 + 1]; nor[k * 3 + 2] = -N[k * 3 + 2];
    uvDos[k * 2] = sx / 220; uvDvt[k * 2] = 1 - sx / 220;
    uvDos[k * 2 + 1] = uvDvt[k * 2 + 1] = 1 - (sy - Y0) / (Y1 - Y0);
    if (Math.abs(X) > 0.5 && Y > 0) { const a = axe(X, Y), c = X > 0 ? 1 : 0; if (a > maxP[c]) maxP[c] = a; }
  }
  // l'ouverture des manches : la surface tournée vers le bout de la manche (on y voit l'intérieur)
  for (let k = 0; k < n; k++) {
    const X = -P[k * 3], Y = P[k * 3 + 1];
    if (Math.abs(X) <= 0.5 || Y <= 0 || axe(X, Y) < maxP[X > 0 ? 1 : 0] - 0.035) continue;
    if (nor[k * 3] * Math.sign(X) * 0.24 - nor[k * 3 + 1] * 0.97 > 0.5) poignet[k] = 1;
  }
  // chaque triangle va au dos, au devant (selon le côté vers lequel il regarde) ou aux bas de manches
  const iDos = [], iDvt = [], iPgn = [];
  for (let t = 0; t < I.length; t += 3) {
    const a = I[t], b = I[t + 1], c = I[t + 2];
    if (poignet[a] && poignet[b] && poignet[c]) { iPgn.push(a, b, c); continue; }
    (nor[a * 3 + 2] + nor[b * 3 + 2] + nor[c * 3 + 2] >= 0 ? iDos : iDvt).push(a, b, c);
  }
  const aPos = new THREE.BufferAttribute(pos, 3), aNor = new THREE.BufferAttribute(nor, 3);
  const geo = (uv, idx) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", aPos); g.setAttribute("normal", aNor);
    g.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
    g.setIndex(idx); g.computeBoundingSphere();
    return g;
  };
  MODELE = { dos: geo(uvDos, iDos), devant: geo(uvDvt, iDvt), poignets: geo(uvDos, iPgn) };
}
// Les pièces d'un maillot : le modèle 3D s'il est chargé, sinon le maillot dessiné
function pieces(i, m) {
  if (MODELE) {
    const dos = new THREE.Mesh(MODELE.dos, m.dos), dvt = new THREE.Mesh(MODELE.devant, m.devant);
    return { dos, dvt, bords: [new THREE.Mesh(MODELE.poignets, m.interieur)] };
  }
  const v = VARIANTES[i % VARIANTES.length];
  return { dos: new THREE.Mesh(v.dos, m.dos), dvt: new THREE.Mesh(v.devant, m.devant), bords: bords(m.accent) };
}

/* Cintre en bois + crochet chromé (le crochet s'enroule autour de la tringle, en y = 0) */
const GEO_CINTRE = new THREE.TubeGeometry(new THREE.CatmullRomCurve3([
  new THREE.Vector3(-60, -50, 0), new THREE.Vector3(-35, -40, 0), new THREE.Vector3(0, -27, 0),
  new THREE.Vector3(35, -40, 0), new THREE.Vector3(60, -50, 0),
]), 40, 3.4, 10, false);
const GEO_CROCHET = new THREE.TubeGeometry(new THREE.CatmullRomCurve3([
  new THREE.Vector3(0, -27, 0), new THREE.Vector3(0, -15, 0), new THREE.Vector3(0, -6, 3),
  new THREE.Vector3(0, 1, 7), new THREE.Vector3(0, 7, 3.5), new THREE.Vector3(0, 7, -3),
  new THREE.Vector3(0, 2, -7), new THREE.Vector3(0, -3, -6),
]), 40, 1.5, 8, false);

/* ---------- Tissu partagé : maille « nid d'abeille » des maillots de sport ----------
   Calculée UNE fois pour tous les maillots (avant : un grain aléatoire repeint pixel par pixel
   sur chaque maillot, soit des dizaines de milliers d'opérations par maillot). */
const MAILLE = 64;                                   // taille du motif (px), répété sur le tissu
const hauteurMaille = (x, y) => {
  // petits trous en quinconce (maille piquée) + côtes verticales très légères
  const u = (x / MAILLE) * 8, v = (y / MAILLE) * 8 + ((Math.floor((x / MAILLE) * 8) % 2) * 0.5);
  const fu = u - Math.floor(u) - 0.5, fv = v - Math.floor(v) - 0.5;
  const trou = Math.exp(-(fu * fu + fv * fv) * 38);
  return 1 - 0.85 * trou + 0.08 * Math.sin((x / MAILLE) * Math.PI * 16);
};
const GRAIN = (() => {                               // motif dessiné sur la texture (ombres des trous)
  const c = document.createElement("canvas"); c.width = c.height = MAILLE;
  const ctx = c.getContext("2d"), img = ctx.createImageData(MAILLE, MAILLE);
  for (let y = 0; y < MAILLE; y++) for (let x = 0; x < MAILLE; x++) {
    const h = hauteurMaille(x, y), i = (y * MAILLE + x) * 4;
    const clair = h > 0.9;
    img.data[i] = img.data[i + 1] = img.data[i + 2] = clair ? 255 : 0;
    img.data[i + 3] = clair ? 8 : Math.round((1 - h) * 45);
  }
  ctx.putImageData(img, 0, 0);
  return c;
})();
let normaleMaille = null;                            // relief de la maille pour la lumière (normal map)
function normaleTissu() {
  if (normaleMaille) return normaleMaille;
  const c = document.createElement("canvas"); c.width = c.height = MAILLE;
  const ctx = c.getContext("2d"), img = ctx.createImageData(MAILLE, MAILLE);
  const h = (x, y) => hauteurMaille((x + MAILLE) % MAILLE, (y + MAILLE) % MAILLE);
  for (let y = 0; y < MAILLE; y++) for (let x = 0; x < MAILLE; x++) {
    const dx = (h(x + 1, y) - h(x - 1, y)) * 2.2, dy = (h(x, y + 1) - h(x, y - 1)) * 2.2;
    const l = Math.hypot(dx, dy, 1), i = (y * MAILLE + x) * 4;
    img.data[i] = ((-dx / l) * 0.5 + 0.5) * 255;
    img.data[i + 1] = ((dy / l) * 0.5 + 0.5) * 255;
    img.data[i + 2] = ((1 / l) * 0.5 + 0.5) * 255;
    img.data[i + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  normaleMaille = new THREE.CanvasTexture(c);
  normaleMaille.wrapS = normaleMaille.wrapT = THREE.RepeatWrapping;
  normaleMaille.repeat.set(20, 25);
  return normaleMaille;
}

/* ---------- Texture : le tissu, le nom, le numéro ---------- */
function trace(ctx) {
  ctx.beginPath();
  if (MODELE) { ctx.rect(-20, -20, 260, 360); return; }   // le modèle 3D a sa propre silhouette
  CONTOUR.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.closePath();
}
function texteAjuste(ctx, txt, x, y, max) {
  const w = ctx.measureText(txt).width;
  if (w <= max) { ctx.fillText(txt, x, y); return; }
  ctx.save(); ctx.translate(x, y); ctx.scale(max / w, 1); ctx.fillText(txt, 0, 0); ctx.restore();
}
/* Col et bas de manches du modèle 3D, calés sur ses bords (mesurés sur le modèle, en unités du dessin) */
function colEtPoignets(ctx, { face, accent, fond }) {
  const cotes = (tracer, n) => {                       // fines côtes du tricot
    ctx.strokeStyle = "rgba(0,0,0,.2)"; ctx.lineWidth = 0.55;
    for (let i = 1; i < n; i++) { ctx.beginPath(); tracer(i / n); ctx.stroke(); }
  };
  if (face) {
    // l'intérieur du maillot, vu par l'encolure en V : le tissu à l'envers, dans l'ombre
    ctx.fillStyle = fond; ctx.beginPath();
    ctx.moveTo(84, 26); ctx.lineTo(88, 47); ctx.lineTo(110, 66); ctx.lineTo(133, 46); ctx.lineTo(137, 26); ctx.closePath(); ctx.fill();
    ctx.fillStyle = "rgba(0,0,0,.42)"; ctx.fill();
    // bande du col en V
    ctx.fillStyle = accent; ctx.beginPath();
    ctx.moveTo(80, 44); ctx.lineTo(110, 77); ctx.lineTo(141, 43); ctx.lineTo(133, 43); ctx.lineTo(110, 63); ctx.lineTo(88, 44); ctx.closePath(); ctx.fill();
    cotes((t) => { ctx.moveTo(80 + 8 * t, 44); ctx.lineTo(110, 77 - 14 * t); ctx.lineTo(141 - 8 * t, 43); }, 5);
  } else {
    ctx.fillStyle = accent; ctx.beginPath();
    ctx.moveTo(82, 28); ctx.lineTo(138, 28); ctx.lineTo(138, 40); ctx.quadraticCurveTo(110, 47, 82, 40); ctx.closePath(); ctx.fill();
    cotes((t) => { ctx.moveTo(82, 37 + 2 * t); ctx.quadraticCurveTo(110, 37 + 8 * t, 138, 37 + 2 * t); }, 4);
  }
  // bas de manches : une bande côtelée le long de l'ouverture (qui descend vers le corps)
  for (const s of [1, -1]) {
    const X = (x) => (s > 0 ? x : 220 - x);
    ctx.fillStyle = accent; ctx.beginPath();
    ctx.moveTo(X(4), 141); ctx.lineTo(X(52), 151); ctx.lineTo(X(49), 138.5); ctx.lineTo(X(13), 130.5); ctx.closePath(); ctx.fill();
    cotes((t) => { ctx.moveTo(X(12 - 2 * t), 131 + 8 * t); ctx.lineTo(X(49 + 1 * t), 139 + 8 * t); }, 4);
  }
}
function peindre(canvas, { num = "", nom = "", gk = false, face = false }) {
  const W = canvas.width, H = canvas.height, ctx = canvas.getContext("2d");
  const ky = H / (Y1 - Y0);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, W, H);
  ctx.setTransform(W / 220, 0, 0, ky, 0, -Y0 * ky);
  const fond = gk ? "#e3ad12" : "#0f7a40";
  const encre = gk ? "#151515" : "#f4f4ef";
  const accent = gk ? "#151515" : "#c9f23a";
  if (MODELE) ctx.translate(0, M_Y - 36);               // le col du modèle est un peu plus haut
  ctx.fillStyle = fond; ctx.fillRect(-10, -10, 240, 340);

  ctx.save(); trace(ctx); ctx.clip();
  // Impression par sublimation, comme les maillots de match : deux zones sombres en diagonale
  // (épaule droite, bas gauche) au bord « coup de pinceau », fondues par une trame de points.
  const sombre = gk ? "#1a1a1a" : "#083c20";
  let graine = 7;
  const alea = () => ((graine = (graine * 16807) % 2147483647) / 2147483647);
  const PENTE = 0.85, HAUT = -58, BAS = 178;             // droites y = PENTE·x + c
  const bordPinceau = (c, dessus) => {
    ctx.beginPath();
    ctx.moveTo(-20, dessus ? -20 : 330);
    for (let x = -20; x <= 240; x += 5) ctx.lineTo(x, PENTE * x + c + (alea() - 0.5) * 9 + Math.sin(x * 0.21) * 3);
    ctx.lineTo(240, dessus ? -20 : 330);
    ctx.closePath(); ctx.fill();
    // quelques gouttes de pinceau qui débordent du bord
    for (let i = 0; i < 14; i++) {
      const x = alea() * 240 - 10, y = PENTE * x + c + (dessus ? 1 : -1) * (3 + alea() * 10);
      ctx.beginPath(); ctx.arc(x, y, 0.6 + alea() * 1.4, 0, Math.PI * 2); ctx.fill();
    }
  };
  ctx.fillStyle = sombre;
  bordPinceau(HAUT, true);
  bordPinceau(BAS, false);
  // trame de points : plus gros près des zones sombres, ils disparaissent vers le centre
  const PAS = 3.6;
  for (let gy = 20; gy < 310; gy += PAS) for (let gx = -10 + ((gy / PAS) % 2) * PAS / 2; gx < 230; gx += PAS) {
    const dHaut = gy - (PENTE * gx + HAUT), dBas = PENTE * gx + BAS - gy;
    const dist = Math.min(dHaut, dBas) / Math.sqrt(1 + PENTE * PENTE);
    if (dist <= 0 || dist > 32) continue;
    const r = (PAS * 0.5) * (1 - dist / 32) ** 1.2;
    if (r < 0.35) continue;
    ctx.beginPath(); ctx.arc(gx, gy, r, 0, Math.PI * 2); ctx.fill();
  }
  // empiècements des manches, plus sombres
  ctx.fillStyle = gk ? "rgba(0,0,0,.18)" : "rgba(0,0,0,.2)";
  if (MODELE) {
    // manches du modèle : plus longues, elles tombent le long du corps
    for (const s of [1, -1]) {
      ctx.beginPath(); ctx.moveTo(110 + s * 66, 56); ctx.lineTo(110 + s * 60, 133); ctx.lineTo(110 + s * 66, 160);
      ctx.lineTo(110 + s * 110, 160); ctx.lineTo(110 + s * 110, 90); ctx.closePath(); ctx.fill();
    }
  } else {
    ctx.beginPath(); ctx.moveTo(42, 47); ctx.lineTo(56, 92); ctx.lineTo(34, 118); ctx.lineTo(12, 103); ctx.closePath(); ctx.fill();
    ctx.beginPath(); ctx.moveTo(178, 47); ctx.lineTo(164, 92); ctx.lineTo(186, 118); ctx.lineTo(208, 103); ctx.closePath(); ctx.fill();
  }
  ctx.restore();

  ctx.lineCap = "round"; ctx.lineJoin = "round";
  if (!MODELE) {
  // volume : le tissu s'assombrit vers les bords et sous les bras, s'éclaire au centre
  ctx.save(); trace(ctx); ctx.clip();
  const volume = ctx.createLinearGradient(0, 0, 220, 0);
  volume.addColorStop(0, "rgba(0,0,0,.32)"); volume.addColorStop(0.24, "rgba(0,0,0,.04)");
  volume.addColorStop(0.5, "rgba(255,255,255,.07)"); volume.addColorStop(0.76, "rgba(0,0,0,.04)"); volume.addColorStop(1, "rgba(0,0,0,.34)");
  ctx.fillStyle = volume; ctx.fillRect(0, 30, 220, 270);
  const bas = ctx.createLinearGradient(0, 200, 0, 300);
  bas.addColorStop(0, "rgba(0,0,0,0)"); bas.addColorStop(1, "rgba(0,0,0,.18)");
  ctx.fillStyle = bas; ctx.fillRect(0, 200, 220, 100);
  // coutures : épaules, emmanchures, flancs (fines piqûres)
  ctx.strokeStyle = "rgba(0,0,0,.35)"; ctx.lineWidth = 0.9; ctx.setLineDash([2.2, 2.2]);
  ctx.beginPath();
  ctx.moveTo(82, 37); ctx.lineTo(44, 48); ctx.moveTo(138, 37); ctx.lineTo(176, 48);
  ctx.moveTo(44, 50); ctx.quadraticCurveTo(58, 70, 56, 94); ctx.moveTo(176, 50); ctx.quadraticCurveTo(162, 70, 164, 94);
  ctx.moveTo(55, 96); ctx.quadraticCurveTo(59, 190, 53, 284); ctx.moveTo(165, 96); ctx.quadraticCurveTo(161, 190, 167, 284);
  ctx.stroke(); ctx.setLineDash([]);
  ctx.restore();
  // bandes sur les flancs (bande pleine, thermocollée)
  ctx.strokeStyle = encre; ctx.globalAlpha = 0.8; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(59, 140); ctx.quadraticCurveTo(61, 210, 58, 276); ctx.moveTo(161, 140); ctx.quadraticCurveTo(159, 210, 162, 276); ctx.stroke();
  ctx.globalAlpha = 1;
  // bas de manches
  ctx.strokeStyle = accent; ctx.lineWidth = 7;
  ctx.beginPath(); ctx.moveTo(203, 101); ctx.lineTo(183, 113); ctx.moveTo(17, 101); ctx.lineTo(37, 113); ctx.stroke();
  // ourlet
  ctx.strokeStyle = encre; ctx.globalAlpha = 0.7; ctx.lineWidth = 3.5;
  ctx.beginPath(); ctx.moveTo(52, 277); ctx.quadraticCurveTo(110, 288, 168, 277); ctx.stroke(); ctx.globalAlpha = 1;
  }
  // col
  if (MODELE) colEtPoignets(ctx, { face, accent, fond });
  else {
  ctx.fillStyle = accent; ctx.beginPath();
  if (face) { ctx.moveTo(82, 36); ctx.lineTo(110, 68); ctx.lineTo(138, 36); ctx.lineTo(130, 36); ctx.lineTo(110, 58); ctx.lineTo(90, 36); }
  else { ctx.moveTo(82, 36); ctx.quadraticCurveTo(110, 46, 138, 36); ctx.lineTo(135, 44); ctx.quadraticCurveTo(110, 54, 85, 44); }
  ctx.closePath(); ctx.fill();
  // côtes du col (fines lignes)
  ctx.strokeStyle = "rgba(0,0,0,.22)"; ctx.lineWidth = 0.6;
  for (let t = 0.15; t < 1; t += 0.17) {
    ctx.beginPath();
    if (face) { ctx.moveTo(86 + 6 * t, 36); ctx.lineTo(110, 58 + 8 * t); ctx.lineTo(134 - 6 * t, 36); }
    else { ctx.moveTo(84, 38 + 6 * t); ctx.quadraticCurveTo(110, 48 + 6 * t, 136, 38 + 6 * t); }
    ctx.stroke();
  }
  }

  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic"; ctx.fillStyle = encre;
  if (!face) {
    // flocage : ombre portée légère + liseré, comme un numéro thermocollé
    ctx.font = `800 23px ${FONT}`;
    ctx.shadowColor = "rgba(0,0,0,.35)"; ctx.shadowBlur = 1.5; ctx.shadowOffsetY = 0.8;
    texteAjuste(ctx, nom, 110, 99, 118);
    ctx.font = `800 114px ${FONT}`;
    ctx.shadowBlur = 3; ctx.shadowOffsetY = 1.6;
    ctx.lineWidth = 5; ctx.strokeStyle = accent === "#151515" ? "rgba(255,255,255,.55)" : accent;
    ctx.strokeText(num, 110, 215);
    ctx.shadowColor = "transparent";
    texteAjuste(ctx, num, 110, 215, 150);
  } else {
    ctx.beginPath(); ctx.arc(146, 104, 15, 0, Math.PI * 2);
    ctx.fillStyle = "#0b1a10"; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = accent === "#151515" ? "#c9f23a" : accent; ctx.stroke();
    ctx.fillStyle = "#c9f23a"; ctx.font = `800 21px ${FONT}`; ctx.fillText("Y", 146, 112);
    ctx.fillStyle = encre; ctx.font = `800 26px ${FONT}`; ctx.fillText(num, 74, 114);
    ctx.font = '30px "Permanent Marker", cursive'; ctx.fillText("YALLA", 110, 170);
  }
  // maille du tissu : un motif calculé une seule fois, répété (rapide)
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.save();
  ctx.setTransform(W / 220, 0, 0, ky, 0, -Y0 * ky); trace(ctx); ctx.clip();
  ctx.setTransform(W / 2800, 0, 0, W / 2800, 0, 0);
  ctx.fillStyle = ctx.createPattern(GRAIN, "repeat");
  ctx.fillRect(0, 0, 2800, (H * 2800) / W);
  ctx.restore();
}
function texture(canvas, renderer) {
  const t = new THREE.CanvasTexture(canvas);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return t;
}

function lumieres(scene) {
  scene.add(new THREE.HemisphereLight(0xffe6c4, 0x24140a, 1.25));
  const cle = new THREE.DirectionalLight(0xffd6a0, 2.6);
  scene.add(cle, cle.target);
  const contre = new THREE.DirectionalLight(0xffa65a, 1.6);   // le bandeau LED, derrière en haut
  scene.add(contre, contre.target);
  const appoint = new THREE.DirectionalLight(0xa9c2ff, 0.45);
  scene.add(appoint, appoint.target);
  return { cle, contre, appoint };
}
const chrome = () => new THREE.MeshStandardMaterial({ color: 0xd5d8db, metalness: 0.75, roughness: 0.28 });
const bois = () => new THREE.MeshStandardMaterial({ color: 0xcaa173, metalness: 0, roughness: 0.6 });
// Polyester de maillot : mat, avec le relief de la maille qui accroche la lumière
const tissu = (map, couleur = 0xffffff) => new THREE.MeshPhysicalMaterial({
  map, color: couleur, roughness: 0.66, metalness: 0,
  normalMap: normaleTissu(), normalScale: new THREE.Vector2(0.32, 0.32),
  sheen: 0.22, sheenRoughness: 0.75, sheenColor: new THREE.Color(0xdfe8e2),   // reflet doux du polyester
  side: MODELE ? THREE.FrontSide : THREE.DoubleSide,        // le modèle est un volume fermé
});
const cote = (couleur) => new THREE.MeshStandardMaterial({ color: couleur, roughness: 0.8, metalness: 0,
  normalMap: normaleTissu(), normalScale: new THREE.Vector2(0.9, 0.9) });

function nouveauRendu() {
  const r = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
  r.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  r.outputColorSpace = THREE.SRGBColorSpace;
  r.toneMapping = THREE.ACESFilmicToneMapping;
  r.toneMappingExposure = 1.2;
  r.setClearColor(0x000000, 0);
  return r;
}

const opacite = (el) => { const v = el?.style.opacity; return v === "" || v == null ? 1 : parseFloat(v); };
const prop = (el, p) => (gs && el ? parseFloat(gs.getProperty(el, p)) || 0 : 0);

/* =================== LA TRINGLE =================== */
async function tringle() {
  const zone = $("#penderie"), rail = $("#lr-rail"), track = $("#lr-track"), barre = $(".vr-bar", rail || document);
  const boutons = rail ? $$(".shirt", rail) : [];
  if (!rail || !track || !barre || !boutons.length) return;

  const rendu = nouveauRendu();
  rendu.shadowMap.enabled = true;
  rendu.shadowMap.type = THREE.PCFSoftShadowMap;
  const toile = rendu.domElement;
  toile.className = "vr-gl";
  toile.setAttribute("aria-hidden", "true");
  // styles posés ici aussi : sans eux (ancienne feuille CSS en cache), la toile pousserait la tringle à l'infini
  toile.style.cssText = "position:absolute;left:0;top:0;width:100%;height:100%;z-index:0;pointer-events:none;display:block";

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(20, 1, 1, 6000);
  const L = lumieres(scene);
  L.cle.castShadow = true;
  L.cle.shadow.mapSize.set(2048, 1024);
  L.cle.shadow.bias = -0.0004;
  L.cle.shadow.normalBias = 1.2;

  const tige = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 28), chrome());
  tige.rotation.z = Math.PI / 2;
  tige.castShadow = true;
  scene.add(tige);
  const mur = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.42 }));
  mur.receiveShadow = true;
  scene.add(mur);

  // texture d'attente (tissu uni) : le shader est compilé une seule fois, avec texture
  const unis = {};
  const uni = (gk) => {
    if (!unis[gk]) { const c = document.createElement("canvas"); c.width = c.height = 4; const x = c.getContext("2d"); x.fillStyle = gk ? "#e3ad12" : "#0f7a40"; x.fillRect(0, 0, 4, 4); unis[gk] = texture(c, rendu); }
    return unis[gk];
  };
  const devants = {};
  const devant = (gk) => {
    if (!devants[gk]) { const c = document.createElement("canvas"); c.width = 512; c.height = 640; peindre(c, { gk, face: true }); devants[gk] = texture(c, rendu); }
    return devants[gk];
  };

  const items = boutons.map((btn, i) => {
    const kit = $(".kit", btn), s3 = $(".shirt-3d", btn);
    const gk = !!kit?.classList.contains("kit-gk");
    const nom = ($(".kit-name", btn)?.textContent || "").trim();
    const num = ($(".kit-num", btn)?.textContent || "").trim();
    // La texture du dos (nom + numéro) est peinte plus tard, seulement quand le maillot
    // approche de l'écran (voir peindreEnAttente) : en attendant, le tissu est uni.
    const mats = [tissu(uni(gk)), tissu(devant(gk)), bois(), chrome(), cote(MODELE ? couleurInterieur(gk) : couleurAccent(gk))];
    const p = pieces(i, { dos: mats[0], devant: mats[1], accent: mats[4], interieur: mats[4] });
    const dos = p.dos, dvt = p.dvt;
    const cintre = new THREE.Mesh(GEO_CINTRE, mats[2]), crochet = new THREE.Mesh(GEO_CROCHET, mats[3]);
    [dos, dvt, cintre, crochet].forEach((m) => { m.castShadow = true; });
    dos.receiveShadow = dvt.receiveShadow = true;           // les manches et le cintre font de l'ombre sur le tissu
    const racine = new THREE.Group(), balance = new THREE.Group(), pivot = new THREE.Group();
    pivot.add(dos, dvt, cintre, ...p.bords);
    balance.add(crochet, pivot);
    racine.add(balance);
    scene.add(racine);
    const profil = -1.2 + Math.sin(i * 12.9898) * 0.06; // de profil, un peu irrégulier
    return { btn, kit, s3, racine, balance, pivot, mats, profil, rot: profil, z: 0, op: 1, cle: "", gk, nom, num, peint: false };
  });

  // Quelques maillots peints par image, en commençant par ceux qui sont à l'écran
  const peindreEnAttente = (aPeindre) => {
    let n = 0;
    for (const it of aPeindre) {
      if (n++ >= 4) break;
      const c = document.createElement("canvas"); c.width = 512; c.height = 640;
      peindre(c, { num: it.num, nom: it.nom, gk: it.gk });
      it.mats[0].map = texture(c, rendu);
      it.peint = true;
    }
    return n > 0;
  };

  let W = 0, H = 0, barreY = 0, echelle = 1, sale = true;
  const mesure = () => {
    W = rail.clientWidth; H = rail.clientHeight;
    if (!W || !H || H > 2000) return;
    rendu.setSize(W, H, false);
    camera.aspect = W / H;
    camera.position.set(0, 0, H / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
    camera.updateProjectionMatrix();
    barreY = barre.offsetTop + barre.offsetHeight / 2;
    echelle = (items[0].s3.offsetWidth || 180) / 220;
    const r = Math.max(2, barre.offsetHeight / 2);
    tige.scale.set(r, barre.offsetWidth + 40, r);
    tige.position.set(barre.offsetLeft + barre.offsetWidth / 2 - W / 2, H / 2 - barreY, 0);
    mur.scale.set(W * 2, H * 2, 1);
    mur.position.set(0, 0, -95 * echelle);
    L.cle.position.set(-W * 0.18, H * 0.55, 900); L.cle.target.position.set(0, -H * 0.1, 0);
    const cam = L.cle.shadow.camera;
    cam.left = -W * 0.75; cam.right = W * 0.75; cam.top = H * 0.9; cam.bottom = -H * 0.9; cam.near = 10; cam.far = 3000;
    cam.updateProjectionMatrix();
    L.contre.position.set(0, H * 0.6, -700);
    L.appoint.position.set(W * 0.6, -H * 0.2, 500);
    items.forEach((it) => it.racine.scale.setScalar(echelle));
    sale = true;
  };

  let enCours = false, visible = false, avant = 0, raf = 0;
  const image = (now) => {
    raf = enCours ? requestAnimationFrame(image) : 0;
    const dt = Math.min(0.05, (now - (avant || now)) / 1000); avant = now;
    const k = reduce ? 1 : 1 - Math.exp(-dt * 9);
    const rr = rail.getBoundingClientRect();
    const tire = rail.classList.contains("is-dragging");
    const baseTrack = track.offsetTop;
    let bouge = sale; sale = false;
    const aPeindre = [];
    for (const it of items) {
      const r = it.btn.getBoundingClientRect();
      const vu = r.width > 0 && !it.btn.classList.contains("is-taken");
      if (it.racine.visible !== vu) { it.racine.visible = vu; bouge = true; }
      if (!vu) continue;
      if (!it.peint && r.right > rr.left - 300 && r.left < rr.right + 300) aPeindre.push(it);
      const dy = r.top - rr.top - (baseTrack + it.btn.offsetTop) + prop(it.s3, "y");
      const X = r.left - rr.left + r.width / 2 - W / 2;
      const Y = H / 2 - (barreY + dy);
      const survol = !tire && it.btn.matches(":hover, :focus-visible");
      // même angle apparent partout sur la tringle (on compense la perspective)
      const comp = -Math.atan(X / camera.position.z);
      const cibleRot = (survol ? 0 : it.profil) + comp, cibleZ = survol ? 30 : 0;
      it.rot += (cibleRot - it.rot) * k;
      it.z += (cibleZ - it.z) * k;
      if (Math.abs(cibleRot - it.rot) < 1e-4) it.rot = cibleRot;
      if (Math.abs(cibleZ - it.z) < 1e-3) it.z = cibleZ;
      const sw = -prop(it.kit, "rotation") * (Math.PI / 180);
      const op = opacite(it.btn) * opacite(it.s3);
      const cle = `${X.toFixed(1)}|${Y.toFixed(1)}|${it.rot.toFixed(4)}|${it.z.toFixed(2)}|${sw.toFixed(4)}|${op.toFixed(3)}`;
      if (cle === it.cle) continue;
      it.cle = cle; bouge = true;
      it.racine.position.set(X, Y, it.z * echelle);
      it.balance.rotation.z = sw;
      it.pivot.rotation.y = it.rot;
      if (op !== it.op) {
        it.op = op;
        it.mats.forEach((m) => { m.transparent = op < 0.999; m.opacity = op; });
      }
    }
    if (aPeindre.length && peindreEnAttente(aPeindre)) bouge = true;
    if (bouge) rendu.render(scene, camera);
  };
  const lance = () => {
    const doit = visible && !document.hidden;
    if (doit && !enCours) { enCours = true; avant = 0; raf = requestAnimationFrame(image); }
    else if (!doit && enCours) { enCours = false; cancelAnimationFrame(raf); }
  };

  rail.prepend(toile);
  mesure();
  // compilation des shaders sans bloquer la page (quand la carte graphique le permet)
  try { if (rendu.compileAsync) await rendu.compileAsync(scene, camera); } catch (e) { /* compilé au premier rendu */ }
  image(performance.now());
  zone.classList.add("is-3d");
  new ResizeObserver(() => { mesure(); }).observe(rail);
  new IntersectionObserver((e) => { visible = e[0].isIntersecting; lance(); }, { rootMargin: "120px" }).observe(rail);
  document.addEventListener("visibilitychange", lance);
}

/* =================== LA FICHE (maillot décroché) =================== */
async function fiche() {
  const wrap = $("#casier"), bouton = $("#fx-kit"), flip = $("#fx-flip"), panneau = $(".fx", wrap || document);
  if (!wrap || !bouton || !flip) return;

  const rendu = nouveauRendu();
  const toile = rendu.domElement;
  toile.className = "fx-gl";
  toile.setAttribute("aria-hidden", "true");
  toile.style.cssText = "position:absolute;left:-30%;top:-10%;width:160%;height:120%;pointer-events:none;display:block";
  bouton.style.position = "relative";
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(24, 1, 1, 5000);
  const L = lumieres(scene);
  L.cle.position.set(-260, 420, 900);
  L.contre.position.set(80, 500, -700);
  L.appoint.position.set(500, -100, 400);

  const cDos = document.createElement("canvas"); cDos.width = 1024; cDos.height = 1280;
  const cDvt = document.createElement("canvas"); cDvt.width = 1024; cDvt.height = 1280;
  const tDos = texture(cDos, rendu), tDvt = texture(cDvt, rendu);
  const racine = new THREE.Group(), pivot = new THREE.Group();
  const accent = cote(couleurAccent(false));
  const p = pieces(0, { dos: tissu(tDos), devant: tissu(tDvt), accent, interieur: accent });
  pivot.add(p.dos, p.dvt, new THREE.Mesh(GEO_CINTRE, bois()), new THREE.Mesh(GEO_CROCHET, chrome()), ...p.bords);
  pivot.position.y = 132; // centre du maillot au centre de l'image
  racine.add(pivot);
  scene.add(racine);

  const remplit = () => {
    const gk = panneau.classList.contains("pos-gardien");
    const num = ($("#fx-num")?.textContent || "").replace("–", "").trim();
    const nom = ($("#cs-nomfam")?.textContent || "").trim().toUpperCase().slice(0, 12);
    peindre(cDos, { num, nom, gk });
    peindre(cDvt, { num, gk, face: true });
    accent.color.set(MODELE ? couleurInterieur(gk) : couleurAccent(gk));
    tDos.needsUpdate = tDvt.needsUpdate = true;
  };
  const mesure = () => {
    const w = toile.clientWidth, h = toile.clientHeight;
    if (!w || !h) return;
    rendu.setSize(w, h, false);
    camera.aspect = w / h;
    // le maillot (300 unités) occupe la hauteur du bouton, la toile déborde de 20 %
    camera.position.set(0, 0, (300 * 1.2) / 2 / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
    camera.updateProjectionMatrix();
  };

  let tilt = 0, cibleTilt = 0, rot = 0, enCours = false, avant = 0, t0 = performance.now();
  const stage = $(".fx-stage", wrap);
  stage.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    const r = bouton.getBoundingClientRect();
    cibleTilt = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / r.width)) * 0.45;
  });
  stage.addEventListener("pointerleave", () => { cibleTilt = 0; });

  const image = (now) => {
    if (!enCours) return;
    requestAnimationFrame(image);
    const dt = Math.min(0.05, (now - (avant || now)) / 1000); avant = now;
    const k = reduce ? 1 : 1 - Math.exp(-dt * 6);
    const t = (now - t0) / 1000;
    const cible = flip.classList.contains("is-front") ? Math.PI : 0;
    rot += (cible - rot) * k;
    tilt += (cibleTilt - tilt) * k;
    pivot.rotation.y = rot + tilt + (reduce ? 0 : Math.sin(t * 0.7) * 0.07);
    racine.rotation.z = reduce ? 0 : Math.sin(t * 1.1) * 0.018;
    rendu.render(scene, camera);
  };
  const etat = () => {
    const ouvert = !wrap.hidden;
    if (ouvert && !enCours) {
      enCours = true; avant = 0;
      rot = flip.classList.contains("is-front") ? Math.PI : 0;
      requestAnimationFrame(() => { mesure(); requestAnimationFrame(image); });
    } else if (!ouvert) enCours = false;
  };

  let attente = 0;
  const change = () => { cancelAnimationFrame(attente); attente = requestAnimationFrame(remplit); };
  new MutationObserver(change).observe($("#fx-num"), { childList: true, characterData: true, subtree: true });
  new MutationObserver(change).observe($("#cs-nomfam"), { childList: true, characterData: true, subtree: true });
  new MutationObserver(change).observe(panneau, { attributes: true, attributeFilter: ["class"] });
  new MutationObserver(etat).observe(wrap, { attributes: true, attributeFilter: ["hidden"] });
  new ResizeObserver(mesure).observe(bouton);

  bouton.appendChild(toile);
  wrap.classList.add("is-3d");
  remplit();
  etat();
}

(async () => {
  // (plus de contexte WebGL « de test » : en créer un coûtait déjà une demi-seconde)
  if (!window.WebGLRenderingContext) return;
  // le modèle se télécharge pendant que les polices se chargent
  const modele = chargeModele().catch((e) => { console.warn("Modèle 3D du maillot indisponible, maillot dessiné :", e); MODELE = null; });
  try {
    await Promise.all([
      document.fonts.load(`800 40px ${FONT}`),
      document.fonts.load('30px "Permanent Marker"'),
    ]);
  } catch (e) { /* les polices de secours suffisent */ }
  await modele;
  try { await tringle(); } catch (e) { console.warn("Maillots 3D (tringle) indisponibles :", e); $("#penderie")?.classList.remove("is-3d"); }
  // Le maillot 3D de la fiche n'est préparé qu'à la première ouverture d'une fiche :
  // la page n'a plus qu'un seul rendu 3D à préparer au chargement.
  const wrap = $("#casier");
  if (!wrap) return;
  const lanceFiche = async () => {
    try { await fiche(); } catch (e) { console.warn("Maillots 3D (fiche) indisponibles :", e); wrap.classList.remove("is-3d"); }
  };
  if (!wrap.hidden) { lanceFiche(); return; }
  const mo = new MutationObserver(() => { if (!wrap.hidden) { mo.disconnect(); lanceFiche(); } });
  mo.observe(wrap, { attributes: true, attributeFilter: ["hidden"] });
})();
