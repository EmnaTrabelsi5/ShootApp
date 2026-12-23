/* Agent tacticien : l'IA écrit un plan, le simulateur le teste, l'IA corrige ce qui ne marche pas. */
import { verifier, simuler, affronter, corriger, changements, reussie, DEPART } from "./tactique.js";

// La consigne donnée à l'IA est dans training/agent_tactique.py : le serveur l'ajoute à chaque demande.
function lire(texte) {
  const a = texte.indexOf("{"), b = texte.lastIndexOf("}"); if (a < 0 || b < a) throw new Error("pas de JSON");
  return JSON.parse(texte.slice(a, b + 1));
}

/** Complète un oubli courant : le receveur d'une passe est le joueur de l'action suivante. */
function completer(plan) {
  plan.etapes?.forEach((e, i) => { const s = plan.etapes[i + 1]; if ((e.action === "passe" || e.action === "centre") && s?.joueur && (!e.vers || +e.vers === +e.joueur) && +s.joueur !== +e.joueur) e.vers = s.joueur; });
}

/** L'IA confond parfois la gauche et la droite : si tous les joueurs de couloir sont du mauvais côté, on retourne le plan. */
function remettreLesCotes(plan, demande) {
  if (/invers|permut|chang\w* de c[oô]t|faux pied/i.test(demande)) return;
  const attendu = { 2: 1, 7: 1, 3: -1, 11: -1 }, cote = L => { const v = L.filter(([n, z]) => attendu[n] && Array.isArray(z) && Math.abs(z[1] - 50) > 18).map(([n, z]) => Math.sign(z[1] - 50) * attendu[n]); return v.length && v.every(x => x < 0); }, miroir = z => [z[0], 100 - z[1]];
  if (cote(Object.entries(plan.depart ?? {}))) for (const n in plan.depart) plan.depart[n] = miroir(plan.depart[n]);
  const E = plan.etapes ?? [], Z = E.flatMap(e => [e.zone && [e.vers ?? e.joueur, e.zone], ...(e.courses ?? []).map(c => [c.joueur, c.zone])]).filter(Boolean);
  if (cote(Z)) for (const e of E) { if (e.zone) e.zone = miroir(e.zone); for (const c of e.courses ?? []) c.zone = miroir(c.zone); }
}

const MOTS = { dribble: /dri+b|[ée]limin|provoqu|crochet|d[ée]bord|roulette|un contre un|1 ?contre ?1/i, passe: /pass|centr|t[iy]+[ck]?[kq]|une?.?deux|appui|relai|\bser[tv]|donn|lanc|renvers|combin|possession|d[ée]cal|remi[st]|jeu court|transversal|profondeur|contre.?att|sortie|relan|circul|trouve|[ée]cart/i, tiki: /t[iy]+[ckq]+u?[iy]?\W?ta/i, seul: /dri+b|[ée]limin|provoqu|crochet|roulette/i, tir: /marqu|\bbuts?\b|\btir|frapp|fini|conclu/i, retouche: /plut[oô]t|au lieu|chang|modifi|m[eê]me|ajout|enl[eè]v|retire|remplac/i };
/** Le plan fait-il ce que l'entraîneur a écrit ? Renvoie les écarts. */
export function ecarts(demande, plan) {
  if (MOTS.retouche.test(demande)) return []; const a = plan.etapes.map(e => e.action), E = [], ballonne = a.filter(x => x === "passe" || x === "centre" || x === "tikitaka").length;
  if (MOTS.dribble.test(demande) && !a.includes("dribble")) E.push("L'entraîneur demande un dribble : il faut une étape dribble.");
  if (MOTS.seul.test(demande) && !MOTS.passe.test(demande) && ballonne) E.push("L'entraîneur demande seulement un dribble : retire toutes les passes, le même joueur garde le ballon.");
  if (MOTS.tiki.test(demande) && !a.includes("tikitaka")) E.push("L'entraîneur demande un tiki-taka : il faut une étape tikitaka.");
  if (MOTS.tir.test(demande) && a.at(-1) !== "tir") E.push("L'entraîneur demande de finir l'action : la dernière étape doit être un tir.");
  return E;
}
/** Dernier recours : une passe qu'il n'a pas demandée est retirée, le dribbleur garde le ballon. */
function obeir(demande, plan) {
  if (!ecarts(demande, plan).some(x => x.includes("seulement un dribble"))) return; const n = plan.etapes.find(e => e.action === "dribble")?.joueur; if (!n) return;
  plan.etapes = plan.etapes.filter(e => ["dribble", "conduite", "tir"].includes(e.action)).map(e => ({ ...e, joueur: n, texte: +e.joueur === +n ? e.texte : e.action === "tir" ? `Le ${n} frappe` : `Le ${n} continue son dribble` }));
}

/** Petits réglages sans l'IA : décale une zone de quelques mètres ou lève le ballon, tant que cela retire des problèmes. */
export async function regler(plan, sim, budget = 48) {
  let m = { plan, sim };
  while (budget > 0 && m.sim.problemes.length) {
    const p = m.sim.problemes[0], E = m.plan.etapes, n = Number(p.match(/^Étape (\d+)/)?.[1] ?? E.length); let k = n - 1; while (k > 0 && !E[k].zone) k--;
    let mieux = null;
    const essais = [[0, 0, true], ...[4, 8].flatMap(d => [[-d, 0], [d, 0], [0, -d], [0, d], [-d, -d], [-d, d], [d, -d], [d, d]])];
    for (const [dx, dy, haute] of essais) {
      if (budget-- <= 0) break; const e = E[k]; if (haute && (e.haute || e.action !== "passe")) continue;
      const q = structuredClone(m.plan), z = q.etapes[k].zone; q.etapes[k].zone = [Math.min(97, Math.max(3, +z[0] + dx)), Math.min(96, Math.max(4, +z[1] + dy))]; if (haute) q.etapes[k].haute = true;
      const s = simuler(q); if (s.problemes.length < (mieux ?? m).sim.problemes.length) mieux = { plan: q, sim: s }; if (!s.problemes.length) break;
      await new Promise(f => setTimeout(f));
    }
    if (!mieux) break; m = mieux;
  }
  return m;
}

/**
 * demande : la phrase de l'entraîneur ; appel(messages) → texte de l'IA ; dire(message) : avancement affiché.
 * Renvoie { plan, sim, essais, corrige } avec le meilleur plan trouvé.
 */
export async function concevoir(demande, appel, dire = () => {}, precedent = null, essaisMax = 3) {
  const contexte = precedent ? `\n\nTactique affichée en ce moment :\n${JSON.stringify(precedent)}\nSi l'entraîneur demande un changement, modifie cette tactique et garde le reste. S'il décrit une autre tactique, repars de zéro.` : "";
  const M = [{ role: "user", content: `${contexte}\n\nMESSAGE DE L'ENTRAÎNEUR :\n${demande}` }]; let mieux = null; const vus = [];
  for (let k = 1; k <= essaisMax; k++) {
    dire(k === 1 ? "L'IA place les joueurs" : `L'IA corrige : ${vus.at(-1)}`);
    let texte; try { texte = await appel(M); } catch (e) { if (mieux) break; throw e; }
    let plan, soucis, sim = null;
    try { plan = lire(texte); if (plan.refus) return { refus: String(plan.refus) }; completer(plan); remettreLesCotes(plan, demande); plan.depart = { ...DEPART, ...plan.depart }; soucis = verifier(plan); if (!soucis.length) { soucis = ecarts(demande, plan); if (soucis.length && k === essaisMax) { obeir(demande, plan); soucis = verifier(plan); } } } catch { soucis = ["La réponse n'est pas un objet JSON valide."]; }
    if (!soucis.length) { dire("Le simulateur teste la tactique"); ({ plan, sim } = await regler(plan, simuler(plan))); soucis = sim.problemes; texte = JSON.stringify(plan); if (!mieux || soucis.length < mieux.sim.problemes.length) mieux = { plan, sim }; }
    if (!soucis.length) return { plan, sim, essais: k, vus };
    vus.push(soucis[0]);
    M.push({ role: "assistant", content: texte }, { role: "user", content: `Le simulateur a testé ce plan et a trouvé ces problèmes :\n- ${soucis.join("\n- ")}\nCorrige-les en gardant l'idée de l'entraîneur : change les zones, le moment des courses, la position de départ, ou choisis une passe haute ou au sol. Réponds avec le plan JSON complet, sans texte autour.` });
  }
  if (!mieux) throw new Error("L'IA n'a pas réussi à écrire un plan jouable.");
  return { ...mieux, essais: essaisMax, vus };
}

/**
 * La tactique a échoué : on cherche la bonne contre la même défense. D'abord la même idée mieux réglée, puis l'IA change le plan si cela ne suffit pas.
 * Renvoie { plan, sim, passe, total, conseils } ou null.
 */
export async function bonneTactique(demande, plan, sim, appel, dire = () => {}) {
  const souffle = () => new Promise(f => setTimeout(f)), avance = u => dire("L'IA cherche la bonne tactique", u);
  const m = await corriger(plan, sim, 5000, souffle, avance); if (reussie(m.plan, m.sim)) return { ...m, conseils: changements(plan, m.plan) };
  if (!appel) return null; dire("L'IA change le plan pour passer cette défense", .6);
  try {
    const texte = await appel([{ role: "user", content: `DEMANDE DE L'ENTRAÎNEUR :\n${demande || plan.titre}\n\nPLAN ACTUEL :\n${JSON.stringify(plan)}\n\nCe plan a échoué. Défense adverse : ${sim.defense.nom}. Résultat à l'étape ${sim.resultat.etape + 1} : ${sim.resultat.texte} (zone ${sim.resultat.zone ?? "inconnue"}).\nDonne la bonne tactique contre cette défense : garde l'intention de l'entraîneur et le joueur qui finit l'action, mais change le chemin. Attaque l'espace que cette défense laisse libre, joue plus vite, change de côté ou passe par un joueur libre. Réponds avec le plan JSON complet et ajoute un champ "conseils" : 2 ou 3 phrases courtes qui expliquent à l'entraîneur ce qui change et pourquoi.` }]);
    const p = lire(texte), conseils = (p.conseils ?? []).map(String).slice(0, 4); delete p.conseils; completer(p); remettreLesCotes(p, demande ?? ""); p.depart = { ...DEPART, ...p.depart }; if (verifier(p).length) return null;
    const n = await corriger(p, simuler(p, sim.defense), 5000, souffle, avance); return reussie(n.plan, n.sim) ? { ...n, conseils } : null;
  } catch (e) { console.warn("l'IA n'a pas trouvé de bonne tactique", e); return null; }
}
export { affronter, reussie };
