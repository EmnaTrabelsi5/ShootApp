/* Joueurs : modèles, tenues, mélange des mouvements, inclinaison du corps, regard et pieds ancrés au sol. */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { clone } from "three/addons/utils/SkeletonUtils.js";
const M = new URL("m/", import.meta.url).href;      // dossier des modèles, textures et mouvements

const OS = ["root", "Pelvis", "Spine", "Spine1", "Spine2", "Neck", "Head",
  ...["L", "R"].flatMap(c => ["Clavicle", "UpperArm", "Forearm", "Hand", "Thigh", "Calf", "Foot", "Toe0"].map(o => `${c}_${o}`))];
const FICHIERS = ["corps1.jpg", "corps2.jpg", "relief.jpg", "tenue.png"];
const textures = {}, modeles = [], tetes = {};
const HAUT = OS.map(o => /Spine|Neck|Head|Clavicle|Arm|arm|Hand/.test(o) ? 1 : 0);
let CLIPS, DOIGTS;

export async function charger(avance) {
  let fait = 0;
  const { visages, donnees } = await fetch(M + "tetes.json").then(r => r.json()), nb = FICHIERS.length + 3 + visages.length;
  const octets = b64 => Uint8Array.from(atob(b64), c => c.charCodeAt(0)).buffer, corps = octets(donnees);
  for (const v of visages) for (const k of ["tete", "cheveux"]) if (v[k]) v[k].geo = geometrie(corps, v[k]);
  const suivi = p => p.then(r => { avance(++fait / nb); return r; });
  const lecteurT = new THREE.TextureLoader(), lecteurM = new GLTFLoader();
  const image = (f, couleur) => lecteurT.loadAsync(M + f).then(t => { t.flipY = false; t.anisotropy = 8; if (couleur) t.colorSpace = THREE.SRGBColorSpace; return t; });
  await Promise.all([
    ...FICHIERS.map(f => suivi(image(f, /^corps/.test(f)).then(t => { textures[f] = t; }))),
    ...visages.map(v => suivi(Promise.all([image(`tete_${v.code}.jpg`, true), image(`relief_${v.code}.jpg`), v.cheveux && image(`cheveux_${v.code}.png`, true)])
      .then(([peau, relief, cheveux]) => { tetes[v.nom] = { ...v, peau, relief, mèches: cheveux }; }))),
    ...[1, 2].map(n => suivi(lecteurM.loadAsync(`${M}joueur${n}.glb`).then(g => { modeles[n - 1] = g; }))),
    suivi(fetch(M + "mouvements.json").then(r => r.json()).then(j => { CLIPS = preparer(j); })),
  ]);
}

/** Relit une tête ou une coiffure dans le fichier binaire commun. */
function geometrie(b, { off, n, i }) {
  const g = new THREE.BufferGeometry(); let o = off;
  for (const [nom, T, k, norme] of [["position", Float32Array, 3], ["normal", Int8Array, 4, true], ["uv", Float32Array, 2], ["skinIndex", Uint8Array, 4], ["skinWeight", Uint8Array, 4, true]]) {
    g.setAttribute(nom, new THREE.BufferAttribute(new T(b, o, n * k), k, norme)); o += n * k * T.BYTES_PER_ELEMENT;
  }
  return g.setIndex(new THREE.BufferAttribute(new Uint16Array(b, o, i), 1));
}

/** Range chaque mouvement en tableaux rapides à lire ; la moyenne du déplacement est retirée (le trajet s'en charge). */
function preparer(brut) {
  const clips = {};
  DOIGTS = brut.doigts; delete brut.doigts;
  for (const [nom, c] of Object.entries(brut)) {
    const q = new Float32Array(c.n * OS.length * 4), p = new Float32Array(c.pos);
    OS.forEach((o, k) => { for (let i = 0; i < c.n; i++) for (let a = 0; a < 4; a++) q[(i * OS.length + k) * 4 + a] = c.bones[o][i * 4 + a]; });
    const d = [p[(c.n - 1) * 3] - p[0], p[(c.n - 1) * 3 + 2] - p[2]];
    if (!nom.startsWith("plonge")) for (let i = 0; i < c.n; i++) { p[i * 3] -= d[0] * i / (c.n - 1); p[i * 3 + 2] -= d[1] * i / (c.n - 1); }
    clips[nom] = { n: c.n, dur: c.dur, q, p, sol: new Float32Array(c.sol) };
  }
  return clips;
}

const N = OS.length;
const pose = () => ({ q: new Float32Array(N * 4), p: new Float32Array(3) });
function lire(clip, t, boucle, dans) {
  let f = t / clip.dur * (clip.n - 1);
  if (boucle) { const m = clip.n - 1; f = ((f % m) + m) % m; } else f = Math.min(Math.max(f, 0), clip.n - 1.001);
  const i = Math.floor(f), u = f - i, a = i * N * 4, b = a + N * 4;
  for (let k = 0; k < N * 4; k += 4) nlerp(clip.q, a + k, clip.q, b + k, u, dans.q, k);
  for (let k = 0; k < 3; k++) dans.p[k] = clip.p[i * 3 + k] * (1 - u) + clip.p[i * 3 + 3 + k] * u;
  return dans;
}
function nlerp(A, a, B, b, u, D, d) {
  const s = A[a] * B[b] + A[a + 1] * B[b + 1] + A[a + 2] * B[b + 2] + A[a + 3] * B[b + 3] < 0 ? -u : u;
  let x = A[a] * (1 - u) + B[b] * s, y = A[a + 1] * (1 - u) + B[b + 1] * s, z = A[a + 2] * (1 - u) + B[b + 2] * s, w = A[a + 3] * (1 - u) + B[b + 3] * s;
  const l = 1 / Math.hypot(x, y, z, w);
  D[d] = x * l; D[d + 1] = y * l; D[d + 2] = z * l; D[d + 3] = w * l;
}
function meler(A, B, u, haut) {
  if (u <= 0) return;
  for (let k = 0; k < N * 4; k += 4) if (!haut || HAUT[k / 4]) nlerp(A.q, k, B.q, k, u, A.q, k);
  if (!haut) for (let k = 0; k < 3; k++) A.p[k] += (B.p[k] - A.p[k]) * u;
}

const ecriture = (l, h, dessin) => {
  const c = document.createElement("canvas"); c.width = l; c.height = h; const x = c.getContext("2d");
  x.fillRect(0, 0, l, h); x.fillStyle = "#fff"; x.textAlign = "center"; x.textBaseline = "middle"; dessin(x);
  const t = new THREE.CanvasTexture(c); t.flipY = false; t.anisotropy = 8; return t;
};
const POLICE = "'Barlow Condensed', Impact, sans-serif";

function matiereCorps(profil, teinte, tenue, numero, gants) {
  const m = new THREE.MeshPhysicalMaterial({ map: textures[`corps${profil}.jpg`], normalMap: textures["relief.jpg"], roughness: .74, sheen: .3, sheenRoughness: .55 });
  m.normalScale.set(1.25, 1.25);
  const chiffre = ecriture(256, 256, x => { x.font = `800 270px ${POLICE}`; x.fillText(numero, 128, 144, 224); });
  const devant = ecriture(512, 256, x => { x.font = `800 118px ${POLICE}`; x.fillText(tenue.nom, 256, 186, 470); x.font = `800 76px ${POLICE}`; x.fillText(numero, 120, 62);
    x.beginPath(); x.moveTo(356, 24); x.lineTo(424, 24); x.lineTo(424, 66); x.quadraticCurveTo(420, 98, 390, 110); x.quadraticCurveTo(360, 98, 356, 66); x.fill(); x.fillStyle = "#000"; x.font = `800 62px ${POLICE}`; x.fillText(tenue.nom[0], 390, 66); });
  const val = h => ({ value: new THREE.Color(h) });
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, { masque: { value: textures["tenue.png"] }, numero: { value: chiffre }, devant: { value: devant }, teinte: { value: new THREE.Vector3(...teinte) }, gants: { value: gants ? 1 : 0 },
      cMaillot: val(tenue.maillot), cShort: val(tenue.short), cChaussettes: val(tenue.chaussettes), cBord: val(tenue.bord) });
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vRepos; varying float vMain; attribute float mainPart;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvRepos = position; vMain = mainPart;");
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>
        uniform sampler2D masque, numero, devant; uniform vec3 teinte, cMaillot, cShort, cChaussettes, cBord; uniform float gants; varying vec3 vRepos; varying float vMain; float habille;`)
      .replace("#include <map_fragment>", `#include <map_fragment>
        vec3 zone = texture2D(masque, vMapUv).rgb;
        vec2 dos = (vec2(0.578, 0.372) - vMapUv) / vec2(0.156, 0.180);
        float ch = all(greaterThan(dos, vec2(0.0))) && all(lessThan(dos, vec2(1.0))) ? texture2D(numero, dos).r : 0.0;
        // vRepos : corps debout, bras écartés, z vers le haut, y négatif devant (en cm)
        vec2 torse = vec2(vRepos.x / 34.0 + 0.5, (141.0 - vRepos.z) / 17.0);
        if (vRepos.y < -2.0 && all(greaterThan(torse, vec2(0.0))) && all(lessThan(torse, vec2(1.0)))) ch = max(ch, texture2D(devant, torse).r);
        if (vRepos.y < -2.0 && abs(vRepos.x) < 15.0 && vRepos.z > 116.0 && vRepos.z < 131.5) zone = vec3(1.0, 0.0, 0.0);
        float bord = min(zone.r, min(zone.g, zone.b)), tissu = max(zone.r, max(zone.g, zone.b));
        zone -= bord;
        float raies = 0.90 + 0.10 * smoothstep(-0.25, 0.25, sin(vRepos.x * 1.05));
        float flanc = smoothstep(0.90, 0.96, abs(dot(normalize(vec2(vRepos.x, vRepos.y + 1.5)), vec2(1.0, 0.0)))) * step(abs(vRepos.x), 24.0) * step(vRepos.z, 136.0);
        vec3 habit = zone.r * mix(cMaillot * raies, cBord, max(ch, flanc * 0.85)) + zone.g * mix(cShort, cMaillot, flanc * 0.8) + zone.b * cChaussettes + bord * cBord;
        float maille = 0.94 + 0.06 * sin(vRepos.x * 26.0) * sin(vRepos.z * 26.0);
        float gant = gants * smoothstep(0.35, 0.6, vMain) * (1.0 - tissu), relief = clamp(diffuseColor.g * 5.0, 0.35, 1.1);
        diffuseColor.rgb *= habit * mix(1.0, maille, tissu) + (1.0 - tissu) * teinte;
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.86, 0.90, 0.30) * relief, gant); habille = tissu;`)
      .replace("#include <roughnessmap_fragment>", "float roughnessFactor = mix(0.50, 0.80, habille);")
      .replace("#include <lights_physical_fragment>", "#include <lights_physical_fragment>\nmaterial.sheenColor *= habille;");
  };
  return m;
}
/** Peau et cheveux : la peau luit un peu (effort), les cheveux restent mats. */
function matiereTete(v) {
  const m = new THREE.MeshPhysicalMaterial({ map: v.peau, normalMap: v.relief, roughness: .5, specularIntensity: .8 });
  m.onBeforeCompile = s => { s.fragmentShader = s.fragmentShader.replace("#include <roughnessmap_fragment>", "float clair = smoothstep(0.015, 0.09, dot(diffuseColor.rgb, vec3(0.3, 0.59, 0.11))); float roughnessFactor = mix(0.95, 0.52, clair);")
    .replace("#include <lights_physical_fragment>", "#include <lights_physical_fragment>\nmaterial.specularColor *= mix(0.25, 1.0, clair); material.diffuseColor += diffuseColor.rgb * vec3(0.10, 0.02, 0.0) * clair;"); };
  return m;
}
/** Bas du cou, repris sur le modèle d'origine pour boucher le vide entre chaque visage et le col. */
let cou;
function geoCou() {
  if (cou) return cou;
  let src; modeles[0].scene.traverse(o => { if (o.name === "head") src = o.geometry; });
  const g = src.clone(), P = g.attributes.position, I = src.index.array, idx = [];
  for (let i = 0; i < I.length; i += 3) if ([0, 1, 2].every(k => P.getZ(I[i + k]) < 164)) idx.push(I[i], I[i + 1], I[i + 2]);
  const q = P.clone(); for (let i = 0; i < q.count; i++) { const f = borne((q.getZ(i) - 150) / 5, 0, 1) * .13 - .035; q.setX(i, q.getX(i) * (1 - f)); q.setY(i, 1 + (q.getY(i) - 1) * (1 - f)); }
  g.setAttribute("position", q); g.setIndex(idx); return cou = g;
}

const V = () => new THREE.Vector3(), Q = () => new THREE.Quaternion();
const a = V(), b = V(), c = V(), cible = V(), ab = V(), at = V(), perp = V(), genou = V(), v1 = V(), v2 = V(), q1 = Q(), q2 = Q(), qp = Q(), qPied = Q();

/** Tourne un os de `delta` (rotation exprimée dans le monde). */
function tournerMonde(os, delta) {
  os.parent.getWorldQuaternion(qp); os.getWorldQuaternion(q2);
  os.quaternion.copy(qp.invert().multiply(q1.copy(delta).multiply(q2)));
  os.updateWorldMatrix(false, true);
}
const dq = Q();
const borne = (x, m, M) => Math.min(M, Math.max(m, x)), doux = u => { u = borne(u, 0, 1); return u * u * (3 - 2 * u); };
const PAS = 1 / 60;

/** Un joueur relit les mouvements calculés par moteur.mjs : on peut afficher n'importe quel instant, donc rejouer au ralenti. */
export class Joueur {
  constructor({ cle, nom, numero, tenue, visage, gardien }) {
    Object.assign(this, { nom, numero, gardien });
    const face = tetes[visage], m = numero % 2 + 1, teinte = face.teinte[m];
    this.groupe = new THREE.Group();
    const corps = clone(modeles[m - 1].scene); corps.scale.setScalar(.01);
    this.os = {};
    let squelette;
    corps.traverse(o => {
      if (/^Bip01/.test(o.name)) this.os[o.name.replace(/^Bip01_?/, "") || "root"] = o;
      if (!o.isMesh) return;
      if (o.name !== "body") { o.visible = false; return; }
      squelette = o; o.material = matiereCorps(m, teinte, tenue, numero, gardien);
      if (!o.geometry.attributes.mainPart) {      // repère les mains, pour les gants du gardien
        const { skinIndex: I, skinWeight: W } = o.geometry.attributes, M = new Float32Array(I.count), mains = o.skeleton.bones.map(b => /Hand|Finger/.test(b.name));
        for (let i = 0; i < I.count; i++) for (let k = 0; k < 4; k++) if (mains[I.getComponent(i, k)]) M[i] += W.getComponent(i, k);
        o.geometry.setAttribute("mainPart", new THREE.BufferAttribute(M, 1));
      }
    });
    // les têtes sont rangées dans l'ordre d'os du premier modèle
    let ordre; modeles[0].scene.traverse(o => { if (o.name === "body") ordre = o.skeleton.bones.map(b => b.name); });
    const S = squelette.skeleton, rang = ordre.map(n => S.bones.findIndex(b => b.name === n)), ossature = new THREE.Skeleton(rang.map(i => S.bones[i]), rang.map(i => S.boneInverses[i]));
    const ajouter = (geo, mat) => { const o = new THREE.SkinnedMesh(geo, mat); o.bind(ossature, squelette.bindMatrix); squelette.parent.add(o); return o; };
    ajouter(face.tete.geo, matiereTete(face));
    ajouter(geoCou(), new THREE.MeshStandardMaterial({ color: new THREE.Color(...face.cou).multiplyScalar(.9), roughness: .6, side: THREE.DoubleSide }));
    if (face.cheveux) ajouter(face.cheveux.geo, new THREE.MeshLambertMaterial({ map: face.mèches, alphaTest: .42, side: THREE.DoubleSide }));
    corps.traverse(o => { if (o.isMesh && o.visible) { o.castShadow = o.receiveShadow = true; o.frustumCulled = false; } });
    for (const [n, q] of Object.entries(DOIGTS[gardien ? "marche" : "sprint"])) this.os[n.replace("Bip01_", "")]?.quaternion.fromArray(q);
    if (gardien) for (const c of ["L_Hand", "R_Hand"]) this.os[c].scale.setScalar(1.14);
    this.groupe.add(corps);
    this.liste = OS.map(o => this.os[o]);
    this.A = pose(); this.B = pose(); this.C = pose();
    this.regard = Q();
    this.cle = cle;
  }
  /** Donne au joueur les mouvements calculés pour la tactique. */
  recevoir(capture, { gestes = [], plonge = Infinity } = {}) { this.capture = capture; this.gestes = gestes; this.plonge = plonge; this.lacet = this.incl = undefined; this.suivreCapture(); }

  /** Mouvement déjà assemblé à partir de vraies captures (voir mm.mjs) : on relit la position, le cap et la vitesse. */
  suivreCapture() {
    const { n, r } = this.capture; this.n = n;
    for (const [k, j] of [["x", 0], ["z", 2], ["cap", 3]]) { this[k] = new Float32Array(n); for (let i = 0; i < n; i++) this[k][i] = r[i * 4 + j]; }
    this.v = new Float32Array(n); for (let i = 0; i < n; i++) { const a = Math.max(0, i - 6), b = Math.min(n - 1, i + 6); this.v[i] = Math.hypot(this.x[b] - this.x[a], this.z[b] - this.z[a]) / ((b - a) * PAS); }
  }
  /** Place le squelette à l'instant t. dt = 0 : saut dans le temps. */
  poser(t, dt, ballon) {
    const f = borne(t / PAS, 0, this.n - 1.001), i = Math.floor(f), u = f - i, { q, r } = this.capture, A = this.A, B = this.B, a = i * N * 4;
    for (let k = 0; k < N * 4; k += 4) nlerp(q, a + k, q, a + N * 4 + k, u, A.q, k);
    for (const g of this.gestes) {        // réactions du haut du corps, par-dessus la marche
      if (!g.haut || t <= g.debut) continue;
      lire(CLIPS[g.clip], (g.depuis ?? 0) + t - g.debut, !!g.boucle, B); meler(A, B, doux((t - g.debut) / (g.entree ?? .4)), true);
    }
    this.liste.forEach((o, j) => o.quaternion.fromArray(A.q, j * 4));
    const G = this.groupe, L = j => r[i * 4 + j] * (1 - u) + r[i * 4 + 4 + j] * u; let d = r[i * 4 + 7] - r[i * 4 + 3]; d -= Math.round(d / (2 * Math.PI)) * 2 * Math.PI;
    this.os.root.position.set(0, L(1) * 100, 0).applyQuaternion(this.redresse ??= this.os.root.parent.quaternion.clone().invert());
    G.position.set(L(0), 0, L(2)); G.rotation.set(0, r[i * 4 + 3] + d * u, 0); G.updateMatrixWorld(true);
    const plongeon = this.gardien ? doux((t - this.plonge) / .3) : 0;
    if (ballon && plongeon < .5) this.regarder(ballon, dt, 1 - plongeon);
  }

  regarder(ballon, dt, force) {
    const G = this.groupe, tete = this.os.Head, cou = this.os.Neck;
    tete.getWorldPosition(a); v1.subVectors(ballon, a);
    let d = Math.atan2(v1.x, v1.z) - G.rotation.y; d = Math.atan2(Math.sin(d), Math.cos(d));
    if (Math.abs(d) > 2.3) d = 0;
    const lacet = borne(d, -1.05, 1.05) * .85 * force, bas = borne(-Math.atan2(v1.y, Math.hypot(v1.x, v1.z)), -.5, .55) * .7 * force;
    const u = dt ? 1 - Math.exp(-dt * 7) : 1;
    this.lacet = (this.lacet ?? lacet) + (lacet - (this.lacet ?? lacet)) * u; this.incl = (this.incl ?? bas) + (bas - (this.incl ?? bas)) * u;
    v2.set(Math.cos(G.rotation.y), 0, -Math.sin(G.rotation.y));
    for (const [o, part] of [[cou, .45], [tete, .55]]) {
      tournerMonde(o, dq.setFromAxisAngle(cible.set(0, 1, 0), this.lacet * part));
      tournerMonde(o, dq.setFromAxisAngle(v2, this.incl * part));
    }
  }
  /** Position monde d'un os à l'instant t (sert à placer le ballon pile au contact). */
  point(t, ...noms) {
    this.poser(t, 0, null);
    const s = V(); for (const n of noms) s.add(this.os[n].getWorldPosition(V())); return s.multiplyScalar(1 / noms.length);
  }
}
