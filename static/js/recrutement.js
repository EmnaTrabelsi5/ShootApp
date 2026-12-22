/* YALLA • Popup des demandes de recrutement du staff : vérifié au chargement puis toutes les 20 s. */
(() => {
  "use strict";
  const url = document.currentScript.dataset.recrutementUrl;
  const VUES = "yalla-recrutement-plus-tard";
  let enCours = false;

  const reportees = () => {
    try { return JSON.parse(sessionStorage.getItem(VUES)) || []; } catch { return []; }
  };
  const reporter = (cle) => {
    try { sessionStorage.setItem(VUES, JSON.stringify([...reportees(), cle])); } catch { /* stockage bloqué */ }
  };

  const occupe = () => {
    const actif = document.activeElement;
    return document.hidden || document.querySelector("dialog[open]")
      || (actif && (actif.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(actif.tagName)));
  };

  const afficher = ({ cle, html }) => {
    if (!cle || reportees().includes(cle) || occupe()) return;
    const boite = document.createElement("div");
    boite.innerHTML = html;               // HTML rendu et échappé par Django
    const dialog = boite.querySelector("dialog");
    dialog.querySelectorAll("[name=next]").forEach((c) => { c.value = location.pathname + location.search; });
    dialog.querySelector("[data-plus-tard]")?.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => { reporter(cle); dialog.remove(); });
    const refuser = dialog.querySelector("[data-refuser]");
    refuser?.addEventListener("click", (e) => {
      const motif = dialog.querySelector("[data-motif]");
      if (!motif.hidden) return;          // 2e clic : on envoie le refus
      e.preventDefault();
      motif.hidden = false;
      refuser.textContent = "Confirmer le refus";
      motif.querySelector("input").focus();
    });
    document.body.append(dialog);
    dialog.showModal();
  };

  const verifier = async () => {
    if (enCours || occupe()) return;
    enCours = true;
    try {
      const r = await fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" });
      if (r.ok) afficher(await r.json());
    } catch { /* hors connexion : on réessaiera */ } finally { enCours = false; }
  };
  verifier();
  setInterval(verifier, 20000);
  document.addEventListener("visibilitychange", verifier);
})();
