/* Yalla • Footballeurs réalistes et animés (attente, marche, course, frappe).
   Modèles Microsoft Rocketbox (licence MIT) : static/stade/footballeurs, chargés au premier joueur créé. */
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { clone } from "three/addons/utils/SkeletonUtils.js";

const DOSSIER = new URL("../../stade/footballeurs/", import.meta.url).href;
// Visage, teinte de la peau et dreadlocks : varient d'un joueur à l'autre
const PROFILS = [[1, 0xffffff], [2, 0xffffff], [1, 0xe8d0bd], [2, 0xe6d4c6, true], [1, 0xc9a68e], [2, 0xb5937e]];

const textures = new Map();
async function chargerTexture(fichier) {
  const t = await new THREE.TextureLoader().loadAsync(DOSSIER + fichier);
  t.flipY = false;
  t.anisotropy = 4;
  if (!["relief.jpg", "tenue.png"].includes(fichier)) t.colorSpace = THREE.SRGBColorSpace;
  textures.set(fichier, t);
}

let chargement = null;
export function chargerModeles() {
  return chargement ??= Promise.all([
    ...[1, 2].map(n => new GLTFLoader().loadAsync(`${DOSSIER}joueur${n}.glb`)),
    ...["corps1.jpg", "corps2.jpg", "tete1.jpg", "tete2.jpg", "meches.webp", "relief.jpg", "tenue.png"].map(chargerTexture),
  ]);
}

function textureNumero(numero) {
  const cle = "n" + numero;
  if (!textures.has(cle)) {
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const ctx = c.getContext("2d", { willReadFrequently: true });   // dessin sans carte graphique : chiffres nets
    ctx.fillRect(0, 0, 128, 128);
    ctx.fillStyle = "#fff";
    ctx.font = "800 136px 'Barlow Condensed', Inter, sans-serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(numero, 64, 72, 112);
    const t = new THREE.CanvasTexture(c);
    t.flipY = false;
    textures.set(cle, t);
  }
  return textures.get(cle);
}

/** Corps : la tenue est blanche dans la texture ; le masque dit où mettre la couleur du maillot, du short et des chaussettes. */
function matiereCorps(profil, teinte, tenue, numero) {
  const m = new THREE.MeshStandardMaterial({ map: textures.get(`corps${profil}.jpg`), normalMap: textures.get("relief.jpg"), roughness: 0.8 });
  m.onBeforeCompile = s => {
    const couleur = c => ({ value: new THREE.Color(c) });
    Object.assign(s.uniforms, {
      masque: { value: textures.get("tenue.png") }, numero: { value: textureNumero(numero) }, teinte: couleur(teinte),
      cMaillot: couleur(tenue.maillot), cShort: couleur(tenue.short), cChaussettes: couleur(tenue.chaussettes), cBord: couleur(tenue.bord),
    });
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>
        uniform sampler2D masque, numero;
        uniform vec3 teinte, cMaillot, cShort, cChaussettes, cBord;`)
      .replace("#include <map_fragment>", `#include <map_fragment>
        vec3 zone = texture2D(masque, vMapUv).rgb;
        vec2 dos = (vec2(0.578, 0.372) - vMapUv) / vec2(0.156, 0.180);      // rectangle du numéro, à l'envers dans la texture
        float chiffre = all(greaterThan(dos, vec2(0.0))) && all(lessThan(dos, vec2(1.0))) ? texture2D(numero, dos).r : 0.0;
        float bord = min(zone.r, min(zone.g, zone.b)), tissu = max(zone.r, max(zone.g, zone.b));
        zone -= bord;
        vec3 habit = zone.r * mix(cMaillot, cBord, chiffre) + zone.g * cShort + zone.b * cChaussettes + bord * cBord;
        diffuseColor.rgb *= habit + (1.0 - tissu) * teinte;`);
  };
  return m;
}

const AXE_X = new THREE.Vector3(1, 0, 0), AXE_Z = new THREE.Vector3(0, 0, 1);
const axe = new THREE.Vector3(), parent = new THREE.Quaternion(), rotation = new THREE.Quaternion();

/** tenue : { maillot, short, chaussettes, bord } ; indice : fait varier le visage et la peau. */
export function creerJoueur(tenue, indice, numero, gardien = false) {
  const groupe = new THREE.Group();
  const [profil, teinte, dreadlocks] = PROFILS[indice % PROFILS.length];
  let mixer, actions, os, gestes, allure = 0, frappe = -1;

  chargerModeles().then(modeles => {
    const corps = clone(modeles[profil - 1].scene);
    corps.scale.setScalar(0.01);                // le modèle est en centimètres
    os = {};
    corps.traverse(o => {
      if (o.isBone) os[o.name.replace("Bip01_", "")] = o;
      if (!o.isMesh) return;
      o.material = o.name === "body" ? matiereCorps(profil, teinte, tenue, numero)
        : o.name === "head" ? new THREE.MeshStandardMaterial({ map: textures.get(`tete${profil}.jpg`), color: teinte, roughness: 0.65 })
        : new THREE.MeshStandardMaterial({ map: textures.get("meches.webp"), alphaTest: 0.4, side: THREE.DoubleSide, roughness: 0.9 });
      o.visible = o.name !== "opacity" || !!dreadlocks;
      o.castShadow = o.receiveShadow = true;
      o.frustumCulled = false;                  // la boîte du modèle ne suit pas l'animation
    });
    mixer = new THREE.AnimationMixer(corps);
    actions = Object.fromEntries(modeles[0].animations.map(a => [a.name, mixer.clipAction(a).play()]));
    Object.values(actions).forEach(a => { a.time = (indice * 0.37) % a.getClip().duration; });
    gestes = [os.L_UpperArm, os.R_UpperArm, os.R_Thigh, os.R_Calf].map(o => [o, o.quaternion.clone()]);
    groupe.add(corps);
    animer(0, 0);
  });

  /** Tourne un os autour d'un axe du joueur (x : sa gauche, z : devant lui). */
  function tourner(o, direction, angle) {
    parent.identity();
    for (let p = o.parent; p !== groupe; p = p.parent) parent.premultiply(p.quaternion);
    axe.copy(direction).applyQuaternion(parent.invert());
    o.quaternion.premultiply(rotation.setFromAxisAngle(axe, angle));
  }

  /** vitesse en m/s : passe en douceur de l'attente à la marche, puis à la course. */
  function animer(dt, vitesse) {
    if (!mixer) return;
    const borne = THREE.MathUtils.clamp;
    allure += (vitesse - allure) * (dt ? Math.min(1, dt * 7) : 1);
    const marche = borne(allure / 1.1, 0, 1), course = borne((allure - 1.7) / 1, 0, 1);
    actions.idle.setEffectiveWeight(1 - marche);
    actions.walk.setEffectiveWeight(marche * (1 - course)).setEffectiveTimeScale(borne(allure / 1.6, 0.6, 1.6));
    actions.run.setEffectiveWeight(marche * course).setEffectiveTimeScale(borne(allure / 3.5, 0.75, 1.6));
    gestes.forEach(([o, q]) => o.quaternion.copy(q));      // enlève le geste de l'image précédente
    mixer.update(dt);
    gestes.forEach(([o, q]) => q.copy(o.quaternion));
    if (gardien) {                              // bras écartés, prêt à plonger
      tourner(os.L_UpperArm, AXE_Z, 0.4); tourner(os.R_UpperArm, AXE_Z, -0.4);
    }
    if (frappe >= 0) {                          // la jambe droite s'arme, puis frappe
      frappe += dt / 0.5;
      if (frappe >= 1) { frappe = -1; return; }
      const arme = Math.sin(Math.PI * Math.min(frappe / 0.4, 1)), tir = Math.sin(Math.PI * borne((frappe - 0.3) / 0.7, 0, 1));
      tourner(os.R_Thigh, AXE_X, 0.6 * arme - 1.1 * tir);
      tourner(os.R_Calf, AXE_X, 1.1 * arme);
    }
  }
  return { groupe, animer, frapper() { frappe = 0; } };
}
