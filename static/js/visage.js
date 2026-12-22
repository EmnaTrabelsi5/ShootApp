/* YALLA • Caméra pour la connexion par visage. Les images vont seulement au serveur du site. */
(() => {
  const pause = (ms) => new Promise((r) => setTimeout(r, ms));
  let flux = null;

  async function ouvrir(video) {
    if (!navigator.mediaDevices) throw new Error("La caméra ne marche que sur http://127.0.0.1 ou en https.");
    let nouveau;
    try {
      nouveau = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
    } catch (e) {
      throw new Error(e.name === "NotAllowedError" ? "Autorise la caméra dans ton navigateur, puis réessaie."
        : e.name === "NotFoundError" ? "Aucune caméra trouvée." : "La caméra est déjà utilisée ou ne répond pas.");
    }
    fermer();
    flux = nouveau;
    video.srcObject = flux;
    await video.play();
  }
  function fermer() { flux?.getTracks().forEach((t) => t.stop()); flux = null; }

  function photo(video) {
    const c = document.createElement("canvas");
    c.width = 480; c.height = Math.round(480 * video.videoHeight / video.videoWidth) || 360;
    c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);   // non inversée : seul l'aperçu est en miroir
    return new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
  }
  async function envoyer(url, donnees, jeton) {
    const r = await fetch(url, { method: "POST", body: donnees, headers: { "X-CSRFToken": window.jetonCsrf?.() || jeton }, credentials: "same-origin" });
    try { return await r.json(); } catch { throw new Error("Le serveur ne répond pas correctement. Recharge la page."); }
  }

  /* ---------- Connexion ---------- */
  const dialogue = document.getElementById("vs-dialogue");
  if (dialogue) {
    const bouton = document.getElementById("vs-ouvrir"), video = dialogue.querySelector("video");
    const texte = document.getElementById("vs-consigne"), barre = dialogue.querySelector("progress");
    const reessayer = document.getElementById("vs-reessayer"), identifiant = document.getElementById("id_username");
    const jeton = document.querySelector(".cx-form [name=csrfmiddlewaretoken]").value;
    let essai = 0;   // un essai abandonné s'arrête de lui-même

    async function lancer() {
      const moi = ++essai, actif = () => moi === essai && dialogue.open;
      reessayer.hidden = true; barre.value = 0; dialogue.dataset.etat = dialogue.dataset.geste = ""; texte.textContent = "Ouverture de la caméra…";
      try {
        await ouvrir(video);
        if (!actif()) { if (moi === essai) fermer(); return; }
        const d = new FormData();
        d.append("identifiant", identifiant.value.trim());
        d.append("next", document.querySelector(".cx-form [name=next]").value);
        let rep = await envoyer(dialogue.dataset.debut, d, jeton);
        while (actif() && rep.etat === "encours") {
          texte.textContent = rep.consigne; barre.max = rep.total; barre.value = rep.etape;
          dialogue.dataset.geste = rep.geste || "";
          await pause(250);
          if (!actif()) return;
          const f = new FormData(); f.append("image", await photo(video), "i.jpg");
          rep = await envoyer(dialogue.dataset.image, f, jeton);
        }
        if (!actif()) return;
        if (rep.etat !== "ok") throw new Error(rep.message);
        barre.value = barre.max; dialogue.dataset.etat = "ok"; texte.textContent = "C'est bien toi !";
        fermer(); location.assign(rep.url);
      } catch (e) {
        if (!actif()) return;
        fermer(); dialogue.dataset.geste = ""; dialogue.dataset.etat = "echec"; texte.textContent = e.message; reessayer.hidden = false;
      }
    }
    bouton.addEventListener("click", () => {
      if (!identifiant.value.trim()) {
        document.getElementById("vs-manque").hidden = false; identifiant.focus(); return;
      }
      document.getElementById("vs-manque").hidden = true;
      dialogue.showModal(); lancer();
    });
    reessayer.addEventListener("click", lancer);
    document.getElementById("vs-fermer").addEventListener("click", () => dialogue.close());
    dialogue.addEventListener("close", () => { essai++; fermer(); });
  }

  /* ---------- Activation ---------- */
  const form = document.getElementById("vs-activer");
  if (form) {
    const video = form.querySelector("video"), texte = document.getElementById("vs-consigne"), bouton = form.querySelector("[type=submit]");
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      bouton.disabled = true; form.dataset.etat = "";
      try {
        texte.textContent = "Ouverture de la caméra…";
        await ouvrir(video);
        const d = new FormData(form);
        for (let i = 3; i > 0; i--) { texte.textContent = `Regarde la caméra bien en face… ${i}`; await pause(800); }
        texte.textContent = "Ne bouge plus…";
        for (let i = 0; i < 8; i++) { d.append("images", await photo(video), `${i}.jpg`); await pause(250); }
        fermer(); texte.textContent = "Vérification…";
        const rep = await envoyer(form.action, d, form.querySelector("[name=csrfmiddlewaretoken]").value);
        if (rep.etat !== "ok") throw new Error(rep.message);
        location.reload();
      } catch (e) { fermer(); form.dataset.etat = "echec"; texte.textContent = e.message; bouton.disabled = false; }
    });
  }
  window.addEventListener("pagehide", fermer);
})();
