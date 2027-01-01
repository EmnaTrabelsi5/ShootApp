/* Stade en plein après-midi : pelouse, lignes, but, tribunes, public, toit et projecteurs. Unités en mètres, but attaqué en x = 52,5. */
import * as THREE from "three";

const alea = (() => { let s = 7; return () => (s = (s * 16807) % 2147483647) / 2147483647; })();
const toile = (l, h, dessin, srgb = true) => { const c = document.createElement("canvas"); c.width = l; c.height = h; dessin(c.getContext("2d"), l, h); const t = new THREE.CanvasTexture(c); if (srgb) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 16; return t; };

const BRUIT = `
  float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float bruit(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
    return mix(mix(hash(i), hash(i+vec2(1,0)), f.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), f.x), f.y); }
  float tonte(vec2 p){ return smoothstep(-0.06, 0.06, sin(p.x * 3.14159 / 5.5)); }`;

function lignes() {
  const L = 4096, l = 2654, e = L / 109;
  return toile(L, l, (x) => {
    x.fillStyle = "#000"; x.fillRect(0, 0, L, l);
    x.translate(L / 2, l / 2); x.scale(e, e); x.strokeStyle = "#fff"; x.fillStyle = "#fff"; x.lineWidth = .12;
    x.strokeRect(-52.5, -34, 105, 68); x.beginPath(); x.moveTo(0, -34); x.lineTo(0, 34); x.stroke();
    x.beginPath(); x.arc(0, 0, 9.15, 0, 7); x.stroke(); x.beginPath(); x.arc(0, 0, .15, 0, 7); x.fill();
    for (const s of [-1, 1]) {
      x.strokeRect(s > 0 ? 36 : -52.5, -20.16, 16.5, 40.32); x.strokeRect(s > 0 ? 47 : -52.5, -9.16, 5.5, 18.32);
      x.beginPath(); x.arc(s * 41.5, 0, .11, 0, 7); x.fill();
      const o = Math.acos(5.5 / 9.15); x.beginPath(); x.arc(s * 41.5, 0, 9.15, (s > 0 ? Math.PI : 0) - o, (s > 0 ? Math.PI : 0) + o); x.stroke();
      for (const c of [-1, 1]) { x.beginPath(); const d = s > 0 ? (c > 0 ? Math.PI : Math.PI / 2) : (c > 0 ? -Math.PI / 2 : 0); x.arc(s * 52.5, c * 34, 1, d, d + Math.PI / 2); x.stroke(); }
    }
  }, false);
}

function pelouse(herbe) {
  herbe.wrapS = herbe.wrapT = THREE.RepeatWrapping; herbe.colorSpace = THREE.SRGBColorSpace; herbe.anisotropy = 16;
  const m = new THREE.MeshStandardMaterial({ map: herbe, roughness: .92 });
  m.onBeforeCompile = s => {
    s.uniforms.lignes = { value: lignes() };
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec2 vSol;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvSol = (modelMatrix * vec4(position, 1.0)).xz;");
    s.fragmentShader = s.fragmentShader.replace("#include <common>", `#include <common>\nvarying vec2 vSol; uniform sampler2D lignes; ${BRUIT}`)
      .replace("#include <map_fragment>", `
        vec3 h1 = texture2D(map, vSol / 2.1).rgb, h2 = texture2D(map, vSol.yx / 9.0 + 0.37).rgb;
        float lum = dot(h1, vec3(0.35, 0.5, 0.15)) * 0.75 + dot(h2, vec3(0.35, 0.5, 0.15)) * 0.25;
        vec3 vert = mix(vec3(0.030, 0.082, 0.018), vec3(0.128, 0.236, 0.060), clamp(lum * 4.0, 0.0, 1.0));
        // bandes de tonte : l'herbe couchée vers nous est plus foncée, plus une tonte croisée très légère
        float bande = tonte(vSol), croix = smoothstep(-0.08, 0.08, sin(vSol.y * 3.14159 / 5.67));
        vert *= mix(vec3(0.74, 0.80, 0.80), vec3(1.20, 1.16, 1.06), bande) * mix(0.96, 1.04, croix);
        vert *= 0.93 + 0.14 * bruit(vSol * 0.22) * (0.8 + 0.4 * bruit(vSol * 3.1));
        if (abs(vSol.x) > 54.5 || abs(vSol.y) > 36.0) vert *= vec3(0.70, 0.78, 0.80);
        float gard = length((vSol - vec2(50.6, 0.0)) * vec2(0.62, 0.30)), point = length(vSol - vec2(41.5, 0.0)) * 1.1;
        float use = max(1.0 - smoothstep(0.35, 1.5, gard), (1.0 - smoothstep(0.1, 0.8, point)) * 0.8) * smoothstep(0.30, 0.75, bruit(vSol * 1.9) * 0.6 + bruit(vSol * 7.0) * 0.4);
        vert = mix(vert, vec3(0.165, 0.150, 0.070) * (0.6 + lum * 2.2), use * 0.32);
        float blanc = texture2D(lignes, vec2(vSol.x / 109.0 + 0.5, 0.5 - vSol.y / 70.63)).r;
        blanc *= 0.72 + 0.4 * lum * 4.0 * 0.5;
        diffuseColor.rgb = mix(vert, vec3(0.78, 0.82, 0.76), clamp(blanc, 0.0, 0.95));`);
  };
  const g = new THREE.Mesh(new THREE.PlaneGeometry(150, 110).rotateX(-Math.PI / 2), m); g.receiveShadow = true;
  return g;
}

/** Vrais brins d'herbe autour du point regardé, affichés seulement quand la caméra est proche du sol. */
function brins() {
  const nb = 90000, cote = 15, g = new THREE.InstancedBufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute([-.5, 0, 0, .5, 0, 0, -.32, .5, 0, .32, .5, 0, 0, 1, 0], 3));
  g.setAttribute("normal", new THREE.Float32BufferAttribute([0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0], 3));
  g.setIndex([0, 1, 2, 1, 3, 2, 2, 3, 4]);
  const d = new Float32Array(nb * 4); for (let i = 0; i < nb * 4; i++) d[i] = alea();
  g.setAttribute("alea", new THREE.InstancedBufferAttribute(d, 4)); g.instanceCount = nb;
  const u = { centre: { value: new THREE.Vector2() }, lignes: { value: null } };
  const m = new THREE.MeshStandardMaterial({ side: THREE.DoubleSide, roughness: .8 });
  m.onBeforeCompile = s => {
    Object.assign(s.uniforms, u);
    s.vertexShader = s.vertexShader.replace("#include <common>", `#include <common>\nattribute vec4 alea; uniform vec2 centre; varying vec3 vBrin; ${BRUIT}`)
      .replace("#include <begin_vertex>", `
        vec2 c = alea.xy * ${cote}.0; vec2 base = centre + mod(c - centre, ${cote}.0) - ${cote / 2};
        float r = length(base - centre) / ${cote / 2}; float taille = (0.016 + 0.020 * alea.z) * (1.0 - smoothstep(0.65, 1.0, r));
        float an = alea.w * 6.283; vec2 dir = vec2(cos(an), sin(an));
        vec3 transformed = vec3(base.x, 0.0, base.y);
        transformed.xz += dir * position.x * 0.0055 + vec2(-dir.y, dir.x) * position.y * position.y * 0.016 * (alea.z + 0.3);
        transformed.y = position.y * taille;
        vBrin = mix(vec3(0.024, 0.066, 0.014), vec3(0.110, 0.208, 0.052), position.y) * mix(vec3(0.74, 0.80, 0.80), vec3(1.20, 1.16, 1.06), tonte(base)) * (0.75 + 0.5 * alea.x);`);
    s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying vec3 vBrin;").replace("#include <color_fragment>", "diffuseColor.rgb = vBrin;")
      .replace("#include <normal_fragment_begin>", "vec3 normal = normalize((viewMatrix * vec4(0.0, 1.0, 0.0, 0.0)).xyz); vec3 nonPerturbedNormal = normal;");
  };
  const o = new THREE.Mesh(g, m); o.frustumCulled = false; o.receiveShadow = true; o.userData.centre = u.centre.value;
  return o;
}

/** Cage de compétition : poteaux ronds, filet à mailles hexagonales tendu vers deux mâts arrière, barre au sol. */
function but(x, sens) {
  const g = new THREE.Group(), blanc = new THREE.MeshPhysicalMaterial({ color: 0xffffff, roughness: .28, clearcoat: .8, clearcoatRoughness: .2 }), gris = new THREE.MeshStandardMaterial({ color: 0x2a3036, roughness: .5, metalness: .4 }), corde = new THREE.MeshStandardMaterial({ color: 0xf2f4f5, roughness: .9 });
  const P = (a, b, c) => new THREE.Vector3(a, b, c), D = 3.72, H = 2.5, HF = 2.42, F = 2.05, M = 3.5;
  const tube = (A, B, r, m = blanc) => { const d = P().subVectors(B, A), o = new THREE.Mesh(new THREE.CylinderGeometry(r, r, d.length(), 18), m); o.position.addVectors(A, B).multiplyScalar(.5); o.quaternion.setFromUnitVectors(P(0, 1, 0), d.normalize()); o.castShadow = o.receiveShadow = true; g.add(o); };
  for (const s of [-1, 1]) {
    tube(P(0, 0, s * D), P(0, H, s * D), .06);
    const rot = new THREE.Mesh(new THREE.SphereGeometry(.06, 18, 12), blanc); rot.position.set(0, H, s * D); g.add(rot);
    tube(P(M, 0, s * (D + .5)), P(M, 2.75, s * (D + .5)), .045, gris);                     // mât arrière
    tube(P(M, 2.7, s * (D + .5)), P(F, HF, s * D), .008, corde);                           // corde qui tend le filet
    tube(P(0, .025, s * D), P(F, .025, s * D), .025); 
  }
  tube(P(0, H, -D), P(0, H, D), .06); tube(P(F, .025, -D), P(F, .025, D), .025); tube(P(F, HF, -D), P(F, HF, D), .007, corde);
  // maille hexagonale : un motif qui se répète tous les 2 x 1 hexagones
  const maille = toile(222, 128, c => {
    c.clearRect(0, 0, 222, 128); c.strokeStyle = "#fff"; c.lineWidth = 9; c.lineCap = "round"; const R = 74;
    for (const [cx, cy] of [[0, 0], [222, 0], [0, 128], [222, 128], [111, 64], [111, -64], [111, 192]]) { c.beginPath(); for (let k = 0; k < 7; k++) { const a = k * Math.PI / 3; c[k ? "lineTo" : "moveTo"](cx + R * Math.cos(a), cy + R * Math.sin(a)); } c.stroke(); }
  });
  maille.wrapS = maille.wrapT = THREE.RepeatWrapping;
  const mat = new THREE.MeshStandardMaterial({ map: maille, transparent: true, side: THREE.DoubleSide, depthWrite: false, roughness: .85, color: 0xffffff });
  // de loin les mailles deviennent un voile blanc au lieu de disparaître
  mat.onBeforeCompile = q => { q.fragmentShader = q.fragmentShader.replace("#include <map_fragment>", "#include <map_fragment>\ndiffuseColor.rgb = vec3(0.92); float loin = smoothstep(0.04, 0.5, max(fwidth(vMapUv.x), fwidth(vMapUv.y))); diffuseColor.a = mix(diffuseColor.a, 0.42, loin);"); };
  const pan = (A, B, C, E, creux) => {        // quatre coins : bas gauche, bas droit, haut gauche, haut droit ; creux : flèche du filet
    const n = 28, m = 14, pos = [], uv = [], idx = [], l = A.distanceTo(B), h = A.distanceTo(C), p = P(), q = P();
    for (let j = 0; j <= m; j++) for (let i = 0; i <= n; i++) {
      const u = i / n, v = j / m; p.lerpVectors(A, B, u); q.lerpVectors(C, E, u); p.lerp(q, v);
      p.addScaledVector(creux, Math.sin(u * Math.PI) ** .7 * Math.sin(v * Math.PI) * (1 + .25 * Math.sin(u * 19) * Math.sin(v * 7)));
      pos.push(p.x, Math.max(.01, p.y), p.z); uv.push(u * l / .21, v * h / .121);
      if (i < n && j < m) { const a = j * (n + 1) + i; idx.push(a, a + 1, a + n + 1, a + 1, a + n + 2, a + n + 1); }
    }
    const G = new THREE.BufferGeometry(); G.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); G.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); G.setIndex(idx); G.computeVertexNormals();
    const o = new THREE.Mesh(G, mat); o.receiveShadow = true; g.add(o);
  };
  pan(P(F, .02, -D), P(F, .02, D), P(F, HF, -D), P(F, HF, D), P(.10, 0, 0));
  pan(P(0, HF + .06, -D), P(0, HF + .06, D), P(F, HF, -D), P(F, HF, D), P(0, -.13, 0));
  for (const s of [-1, 1]) pan(P(0, .02, s * D), P(F, .02, s * D), P(0, HF + .05, s * D), P(F, HF, s * D), P(0, 0, s * .05));
  g.position.x = x; if (sens < 0) g.rotation.y = Math.PI;
  return g;
}

/** Drapeaux de corner. */
function abords() {
  const g = new THREE.Group(), blanc = new THREE.MeshStandardMaterial({ color: 0xf6f6f2, roughness: .5 }), tissu = new THREE.MeshStandardMaterial({ color: 0xf2d21b, roughness: .8, side: THREE.DoubleSide });
  for (const x of [-52.5, 52.5]) for (const z of [-34, 34]) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(.018, .018, 1.5, 8), blanc); m.position.set(x, .75, z); m.castShadow = true;
    const f = new THREE.PlaneGeometry(.42, .3, 8, 1), p = f.attributes.position; for (let i = 0; i < p.count; i++) p.setZ(i, Math.sin((p.getX(i) + .21) * 13) * .035); f.computeVertexNormals();
    const d = new THREE.Mesh(f, tissu); d.position.set(x - Math.sign(x) * .22, 1.34, z); d.castShadow = true; g.add(m, d);
  }
  return g;
}

/** Contour arrondi autour du terrain, à la distance d ; renvoie points et normales. */
function contour(d, n = 160) {
  const a = 58, b = 40, r = 9, pts = [], droit = [2 * (b - r), 2 * (a - r)], arc = Math.PI * r / 2, tot = 2 * (droit[0] + droit[1]) + 4 * arc;
  for (let i = 0; i <= n; i++) {
    let s = (i / n) * tot, x, z, nx, nz;
    for (let c = 0; c < 4; c++) {
      const L = droit[c % 2], an = c * Math.PI / 2, ca = Math.cos(an), sa = Math.sin(an), h = c % 2 ? b : a, k = c % 2 ? a : b;
      if (s <= L + 1e-6) { const u = -k + r + s, v = h; x = v * ca - u * sa; z = v * sa + u * ca; nx = ca; nz = sa; break; } s -= L;
      if (s <= arc + 1e-6) { const q = s / r, u = k - r + Math.sin(q) * r, v = h - r + Math.cos(q) * r; x = v * ca - u * sa; z = v * sa + u * ca; nx = Math.cos(an + q); nz = Math.sin(an + q); break; } s -= arc;
    }
    pts.push([x + nx * d, z + nz * d, nx, nz]);
  }
  return pts;
}
function ruban(profil, mat, n) {           // profil : [[distance, hauteur], …] tiré le long du contour
  const pos = [], idx = [], K = profil.length;
  const C = profil.map(([d]) => contour(d, n)), T = C[0].length;
  for (let k = 0; k < K; k++) for (let i = 0; i < T; i++) pos.push(C[k][i][0], profil[k][1], C[k][i][1]);
  for (let k = 0; k < K - 1; k++) for (let i = 0; i < T - 1; i++) { const a = k * T + i; idx.push(a, a + 1, a + T, a + 1, a + T + 1, a + T); }
  let g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx); g = g.toNonIndexed(); g.computeVertexNormals();
  return new THREE.Mesh(g, mat);
}

/** Public : 16 supporters filmés en 3D, 8 images qui applaudissent puis 8 images bras levés, choisies selon la ferveur. */
function publicTribunes(places, atlas) {
  atlas.colorSpace = THREE.SRGBColorSpace; atlas.anisotropy = 4;
  const geo = new THREE.PlaneGeometry(1.2, 2.4).translate(0, 1.16, 0), n = places.length;
  const vue = new Float32Array(n * 2), m = new THREE.InstancedMesh(geo, null, n), M = new THREE.Matrix4(), c = new THREE.Color();
  places.forEach(([x, y, z, a], i) => {
    const e = .94 + alea() * .1; M.makeRotationY(a + (alea() - .5) * .35).scale(new THREE.Vector3(alea() < .5 ? -e : e, e, e)).setPosition(x, y, z); m.setMatrixAt(i, M);
    m.setColorAt(i, c.setScalar(.34 + alea() * .4)); vue[i * 2] = Math.floor(alea() * 16); vue[i * 2 + 1] = alea();
  });
  geo.setAttribute("vue", new THREE.InstancedBufferAttribute(vue, 2));
  const u = { temps: { value: 0 }, ferveur: { value: 0 } };
  m.material = new THREE.MeshLambertMaterial({ map: atlas, alphaTest: .5, side: THREE.DoubleSide });
  m.material.onBeforeCompile = s => {
    Object.assign(s.uniforms, u);
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute vec2 vue; uniform float temps, ferveur;")
      .replace("#include <uv_vertex>", `#include <uv_vertex>
        float h = fract(vue.y * 13.7), leve = step(vue.y, ferveur * 0.85), rang = floor(vue.x / 2.0);
        float img = mod(floor(temps * (6.0 + 3.0 * h) + vue.y * 97.0) * max(leve, step(0.45, h)) + floor(vue.y * 14.0), 14.0); img = img > 7.0 ? 14.0 - img : img;
        vMapUv = vec2((mod(vue.x, 2.0) * 16.0 + leve * 8.0 + img + mix(0.02, 0.98, vMapUv.x)) / 32.0, (7.0 - rang + vMapUv.y) / 8.0);`)
      .replace("#include <begin_vertex>", "#include <begin_vertex>\ntransformed.y += leve * abs(sin(temps * (4.0 + h * 3.0) + vue.y * 40.0)) * 0.16 * ferveur; transformed.x += sin(temps * 1.1 + vue.y * 50.0) * 0.03 * uv.y;")
      .replace("#include <beginnormal_vertex>", "vec3 objectNormal = vec3(0.0, 0.5, 0.86);");
  };
  m.frustumCulled = false; m.userData = u;
  return m;
}

/** Ombre de contact, douce et sombre, juste sous chaque chaussure et sous le ballon. */
export function creerContacts(nb) {
  const t = toile(64, 64, x => { const g = x.createRadialGradient(32, 32, 2, 32, 32, 32); g.addColorStop(0, "rgba(0,0,0,.85)"); g.addColorStop(.5, "rgba(0,0,0,.35)"); g.addColorStop(1, "rgba(0,0,0,0)"); x.fillStyle = g; x.fillRect(0, 0, 64, 64); });
  const n = nb * 2 + 1, m = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2 }), n);
  const o = new THREE.Object3D(), a = new THREE.Vector3(), b = new THREE.Vector3(); m.frustumCulled = false; m.renderOrder = 1;
  const poser = (i, x, y, z, l, L, cap, haut) => { const f = Math.max(0, 1 - y / haut); o.position.set(x, .006, z); o.rotation.y = cap; o.scale.set(l * (.4 + .6 * f) * (f > 0 ? 1 : 0), 1, L * (.4 + .6 * f) * (f > 0 ? 1 : 0)); o.updateMatrix(); m.setMatrixAt(i, o.matrix); };
  m.maj = (joueurs, ballon) => {
    let i = 0;
    for (const j of joueurs) for (const c of ["L", "R"]) { j.os[c + "_Foot"].getWorldPosition(a); j.os[c + "_Toe0"].getWorldPosition(b); poser(i++, (a.x + b.x) / 2, Math.max(0, Math.min(b.y, a.y - .1)), (a.z + b.z) / 2, .24, .46, Math.atan2(b.x - a.x, b.z - a.z), .22); }
    const p = ballon.position; poser(i, p.x, Math.max(0, p.y - .11), p.z, .28, .28, 0, .8); m.instanceMatrix.needsUpdate = true;
  };
  return m;
}

export function creerStade(scene, herbe, rendu, foulePhotos) {
  scene.background = new THREE.Color(0x9fc4e6); scene.fog = new THREE.Fog(0xb4cde2, 70, 420);
  const ciel = new THREE.Mesh(new THREE.SphereGeometry(330, 32, 16), new THREE.MeshBasicMaterial({ side: THREE.BackSide, fog: false, depthWrite: false, map: toile(1024, 512, (x, l, h) => {
    const g = x.createLinearGradient(0, 0, 0, h / 2); g.addColorStop(0, "#2f6fb8"); g.addColorStop(.6, "#79afe0"); g.addColorStop(1, "#d3e4f1"); x.fillStyle = g; x.fillRect(0, 0, l, h);
    for (let i = 0; i < 260; i++) { const cx = alea() * l, cy = h * (.2 + alea() * .22), r = 8 + alea() * 34, d = x.createRadialGradient(cx, cy, 0, cx, cy, r); d.addColorStop(0, "rgba(255,255,255,.16)"); d.addColorStop(1, "rgba(255,255,255,0)"); x.fillStyle = d; x.fillRect(cx - r, cy - r, 2 * r, 2 * r); }
  }) })); ciel.renderOrder = -1; scene.add(ciel);
  const beton = new THREE.MeshStandardMaterial({ color: 0x8b9198, roughness: .95, side: THREE.DoubleSide }), sombre = new THREE.MeshStandardMaterial({ color: 0x4a5159, roughness: .8, side: THREE.DoubleSide });
  scene.add(pelouse(herbe)); const tapis = brins(); scene.add(tapis);
  const sol = new THREE.Mesh(new THREE.PlaneGeometry(400, 400).rotateX(-Math.PI / 2), new THREE.MeshStandardMaterial({ color: 0x4d5a44, roughness: 1 })); sol.position.y = -.05; scene.add(sol);
  scene.add(but(52.5, 1), but(-52.5, -1), abords());

  // tribunes à deux niveaux
  const gradins = (d0, h0, rangs, pas, marche) => { const p = []; for (let i = 0; i < rangs; i++) p.push([d0 + i * pas, h0 + i * marche], [d0 + (i + 1) * pas, h0 + i * marche]); return p; };
  const bas = gradins(3.5, 1.3, 22, .82, .42), haut = gradins(20, 14.6, 20, .8, .58);
  const siege = new THREE.MeshStandardMaterial({ color: 0x0c5a3a, roughness: .7, side: THREE.DoubleSide });
  scene.add(ruban([[3.5, 0], [3.5, 1.3]], sombre), ruban(bas, siege), ruban([[20, 11.6], [20, 14.6]], sombre), ruban(haut, siege), ruban([[21.5, 10.4], [20, 11.6], [20, 15.5]], sombre));
  const places = [];
  for (const [p, dens] of [[bas, .93], [haut, .9]]) for (let k = 0; k < p.length; k += 2) {
    const C = contour(p[k][0] + .45, 1150);
    for (let i = 0; i < C.length - 1; i++) { const [x, z, nx, nz] = C[i]; if (i % 46 < 2 || alea() > dens || false) continue; places.push([x, p[k][1], z, Math.atan2(-nx, -nz)]); }
  }
  const foule = publicTribunes(places.filter((_, i) => i % 5 < 3), foulePhotos); scene.add(foule);
  // toit et bandeaux lumineux
  scene.add(ruban([[37.5, 25.5], [38.5, 34], [12, 37.5], [12, 36.6], [38, 33]], sombre));
  const lumiere = new THREE.MeshBasicMaterial({ color: new THREE.Color(1.0, 1.05, 1.12).multiplyScalar(1.6), side: THREE.DoubleSide, fog: false });
  scene.add(ruban([[12, 36.9], [12, 36.6]], lumiere));
  const lampe = new THREE.InstancedMesh(new THREE.BoxGeometry(1.1, .8, .2), new THREE.MeshBasicMaterial({ color: new THREE.Color(1, 1.03, 1.08).multiplyScalar(1.6), fog: false }), 200), o = new THREE.Object3D(); let k = 0;
  for (const [x, z, nx, nz] of contour(12.4, 200)) { if (k < 200 && Math.abs(nx * nz) < .05) { o.position.set(x, 35.7, z); o.lookAt(0, 0, 0); o.updateMatrix(); lampe.setMatrixAt(k++, o.matrix); } }
  lampe.count = k; scene.add(lampe);
  // halo des projecteurs dans l'air humide du soir
  const halo = toile(128, 128, x => { const g = x.createRadialGradient(64, 64, 0, 64, 64, 64); g.addColorStop(0, "rgba(255,255,255,.9)"); g.addColorStop(.12, "rgba(225,238,255,.35)"); g.addColorStop(.45, "rgba(190,215,255,.09)"); g.addColorStop(1, "rgba(180,205,255,0)"); x.fillStyle = g; x.fillRect(0, 0, 128, 128); });
  const P = []; for (let i = 0; i < k; i += 3) { lampe.getMatrixAt(i, o.matrix); P.push(...new THREE.Vector3().setFromMatrixPosition(o.matrix).toArray()); }
  const halos = new THREE.Points(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(P, 3)), new THREE.PointsMaterial({ map: halo, size: 15, color: 0x9db4d8, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, fog: false }));
  halos.visible = false; scene.add(halos);      // le soir seulement

  // panneaux publicitaires à LED
  const pub = toile(4096, 128, (x, l, h) => {
    const g = [["#06281b", "#d9fbe9", "YALLA"], ["#0b0f16", "#ff8a1f", "MA TACTIQUE"], ["#e9efe9", "#0a3a27", "ShootApp"], ["#0a3a27", "#ffffff", "ALLEZ YALLA"]];
    g.forEach(([f, c, t], i) => { x.fillStyle = f; x.fillRect(i * l / 4, 0, l / 4, h); x.fillStyle = c; x.font = "800 92px 'Barlow Condensed', Impact, sans-serif"; x.textAlign = "center"; x.textBaseline = "middle"; for (const d of [.25, .75]) x.fillText(t, (i + d) * l / 4, h / 2 + 5, l / 9); });
  });
  pub.wrapS = THREE.RepeatWrapping;
  const mPub = new THREE.MeshBasicMaterial({ map: pub, side: THREE.DoubleSide }); mPub.color.setScalar(.85);
  for (const [l, x, z, r] of [[112, 0, -38.2, 0], [70, 57.6, 0, -Math.PI / 2], [70, -57.6, 0, Math.PI / 2]]) {
    const geo = new THREE.PlaneGeometry(l, .95), uv = geo.attributes.uv; for (let i = 0; i < uv.count; i++) uv.setX(i, uv.getX(i) * l / 34);
    const m = new THREE.Mesh(geo, mPub); m.position.set(x, .5, z); m.rotation.y = r; scene.add(m);
  }

  // éclairage : un soleil d'après-midi et le ciel pour déboucher les ombres
  scene.add(new THREE.HemisphereLight(0xd6e6ff, 0x5b7440, 1.15));
  const spots = [[-34, 46, 26, 4.1, 2048, 0xfff0d6], [40, 30, 34, .55, 0, 0xd6e6ff]].map(([x, y, z, i, ombre, teinte]) => {
    const d = new THREE.DirectionalLight(teinte, i); d.userData.dec = new THREE.Vector3(x, y, z);
    if (ombre) { d.castShadow = true; d.shadow.mapSize.set(ombre, ombre); const c = d.shadow.camera; c.left = c.bottom = -17; c.right = c.top = 17; c.near = 5; c.far = 130; d.shadow.bias = -.00012; d.shadow.normalBias = .012; d.shadow.radius = 3; }
    scene.add(d, d.target); return d;
  });
  tapis.visible = false;
  const pm = new THREE.PMREMGenerator(rendu), cam = new THREE.Vector3(30, 3, 0);
  scene.environment = pm.fromScene(scene, 0, .5, 300, { position: cam }).texture ?? null; scene.environmentIntensity = .6;

  return {
    /** Élargit la zone d'ombre pour la vue d'ensemble. */
    ombres(r) { for (const d of spots) if (d.castShadow && d.shadow.camera.right !== r) { const c = d.shadow.camera; c.left = c.bottom = -r; c.right = c.top = r; c.updateProjectionMatrix(); } },
    maj(temps, centre, ferveur, proche) {
      foule.userData.temps.value = temps; foule.userData.ferveur.value = ferveur; pub.offset.x = -temps * .012;
      const t = 34 / 2048; for (const d of spots) { d.target.position.set(Math.round(centre.x / t) * t, 0, Math.round(centre.z / t) * t); d.position.copy(d.target.position).add(d.userData.dec); }
      tapis.visible = proche; tapis.userData.centre.set(centre.x, centre.z);
    },
  };
}

export function creerBallon() {
  const f = (1 + Math.sqrt(5)) / 2, S = [];
  for (const a of [-1, 1]) for (const b of [-1, 1]) S.push([0, a, b * f], [a, b * f, 0], [b * f, 0, a]);
  const P = S.map(v => new THREE.Vector3(...v).normalize()), F = [];
  for (let i = 0; i < 12; i++) for (let j = i + 1; j < 12; j++) for (let k = j + 1; k < 12; k++) if (P[i].dot(P[j]) > .4 && P[j].dot(P[k]) > .4 && P[i].dot(P[k]) > .4) F.push(new THREE.Vector3().add(P[i]).add(P[j]).add(P[k]).normalize());
  const L = 768, H = 384, t = toile(L, H, x => {
    const im = x.createImageData(L, H), v = new THREE.Vector3();
    for (let y = 0; y < H; y++) for (let i = 0; i < L; i++) {
      const th = y / H * Math.PI, ph = i / L * 2 * Math.PI; v.set(-Math.cos(ph) * Math.sin(th), Math.cos(th), Math.sin(ph) * Math.sin(th));
      let a = -9, b = -9, noir = false; for (const [T, w] of [[P, -.023], [F, 0]]) for (const p of T) { const d = p.dot(v) + w; if (d > a) { b = a; a = d; noir = T === P; } else if (d > b) b = d; }
      const joint = Math.min(1, (a - b) / .012), c = (noir ? 22 : 236) * (.45 + .55 * joint), q = (y * L + i) * 4; im.data[q] = c; im.data[q + 1] = noir ? c * 1.5 : c; im.data[q + 2] = c; im.data[q + 3] = 255;
    }
    x.putImageData(im, 0, 0);
  });
  const m = new THREE.Mesh(new THREE.SphereGeometry(.11, 40, 28), new THREE.MeshPhysicalMaterial({ map: t, roughness: .38, clearcoat: .5, clearcoatRoughness: .3 })); m.castShadow = true;
  return m;
}
