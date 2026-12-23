/* Son du stade, entièrement synthétisé : rumeur du public, coups de pied et montée au moment du tir. */
export function ambiance() {
  let instants = [], but = Infinity, fin = Infinity, ctx, general, rumeur, clameur, actif = false, avant = 0;

  const bruit = (duree, rose) => {
    const b = ctx.createBuffer(2, ctx.sampleRate * duree, ctx.sampleRate);
    for (let c = 0; c < 2; c++) { const d = b.getChannelData(c); let a = 0, e = 0, f = 0; for (let i = 0; i < d.length; i++) { const w = Math.random() * 2 - 1; if (!rose) { d[i] = w; continue; } a = .997 * a + w * .03; e = .96 * e + w * .1; f = .7 * f + w * .3; d[i] = (a + e + f) * .5; } }
    return b;
  };
  function nappe(tampon, freq, q, vitesse, sortie) {
    const s = ctx.createBufferSource(), f = ctx.createBiquadFilter(); s.buffer = tampon; s.loop = true; s.playbackRate.value = vitesse; f.type = "bandpass"; f.frequency.value = freq; f.Q.value = q;
    // de lentes vagues donnent l'impression de milliers de voix
    const g = ctx.createGain(), o = ctx.createOscillator(), p = ctx.createGain(); g.gain.value = .7; o.frequency.value = .11 + Math.random() * .35; p.gain.value = .28; o.connect(p).connect(g.gain); o.start();
    s.connect(f).connect(g).connect(sortie); s.start(0, Math.random() * 3);
  }
  function preparer() {
    ctx = new AudioContext(); general = ctx.createGain(); general.gain.value = 0;
    const c = ctx.createDynamicsCompressor(); general.connect(c).connect(ctx.destination);
    rumeur = ctx.createGain(); clameur = ctx.createGain(); rumeur.gain.value = .3; clameur.gain.value = 0; rumeur.connect(general); clameur.connect(general);
    const r = bruit(6, true); for (const [f, q, v] of [[260, .8, 1], [480, 1.2, .93], [850, 1.4, 1.07]]) nappe(r, f, q, v, rumeur);
    for (const [f, q, v] of [[620, 2.2, 1.1], [980, 2.6, .9], [1500, 2, 1.2]]) nappe(r, f, q, v, clameur);
  }
  function coup(nom, vitesse) {
    const t = ctx.currentTime, force = { passe: .55, touche: .3, centre: .85, tir: 1, arret: .8, but: .5 }[nom], k = Math.max(.45, vitesse), o = ctx.createOscillator(), g = ctx.createGain();
    o.frequency.setValueAtTime((nom === "arret" ? 210 : 165) * k, t); o.frequency.exponentialRampToValueAtTime(48 * k, t + .12 / k); g.gain.setValueAtTime(force, t); g.gain.exponentialRampToValueAtTime(.001, t + .2 / k); o.connect(g).connect(general); o.start(t); o.stop(t + .5);
    const s = ctx.createBufferSource(), f = ctx.createBiquadFilter(), h = ctx.createGain(); s.buffer = coup.b ??= bruit(.2); f.type = "lowpass"; f.frequency.value = 2600 * k; h.gain.setValueAtTime(force * .4, t); h.gain.exponentialRampToValueAtTime(.001, t + .05 / k); s.connect(f).connect(h).connect(general); s.start(t);
  }
  return {
    /** Moments sonores de la tactique : { instant: "passe" | "centre" | "tir" | … }. */
    evenements(E) { instants = Object.entries(E).map(([t, nom]) => [+t, nom]); but = instants.find(e => e[1] === "but")?.[0] ?? Infinity; fin = instants.find(e => e[1] === "arret")?.[0] ?? Infinity; avant = 0; },
    async basculer() { if (!ctx) preparer(); actif = !actif; if (actif) await ctx.resume(); general.gain.setTargetAtTime(actif ? .8 : 0, ctx.currentTime, .15); return actif; },
    pause(oui) { if (actif) general.gain.setTargetAtTime(oui ? 0 : .8, ctx.currentTime, .1); },
    maj(t, dt, ferveur, vitesse) {
      if (actif && dt) {
        for (const [e, nom] of instants) if (avant < e && t >= e && t - avant < .3) coup(nom, vitesse);
        const apres = t > but ? 1.7 : t > fin ? Math.exp(-(t - fin) * .6) : 1;
        rumeur.gain.setTargetAtTime(.25 + ferveur * .3, ctx.currentTime, .3); clameur.gain.setTargetAtTime(Math.max(0, ferveur - .3) * 1.1 * apres * (vitesse < 1 ? .5 : 1), ctx.currentTime, .18);
      }
      avant = t;
    },
  };
}
