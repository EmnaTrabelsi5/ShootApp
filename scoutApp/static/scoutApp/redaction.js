/* Rapport de scouting : le bouton « Rédiger avec l'IA » remplit le champ Observations.
   Rien n'est enregistré : le scout relit, corrige, puis envoie le formulaire. */
(() => {
  "use strict";
  const bloc = document.querySelector("[data-redaction-ia]");
  const observations = document.getElementById("id_observations");
  if (!bloc || !observations) return;

  const bouton = bloc.querySelector("[data-redaction-lancer]");
  const annuler = bloc.querySelector("[data-redaction-annuler]");
  const etat = bloc.querySelector("[data-redaction-etat]");
  const champs = ["joueur", "evaluation_technique", "evaluation_physique", "evaluation_tactique", "evaluation_mentale"];
  let remarques = "", dernierBrouillon = null;

  const dire = (texte, erreur = false) => {
    etat.textContent = texte;
    etat.classList.toggle("is-error", erreur);
  };

  bouton.addEventListener("click", async () => {
    const manquant = champs.map((nom) => document.getElementById(`id_${nom}`)).find((c) => !c.value || !c.checkValidity());
    if (manquant) {
      dire("Choisissez un joueur et donnez les quatre notes (0 à 10) d'abord.", true);
      manquant.focus();
      return;
    }
    // Relancer sans rien changer repart des remarques d'origine, pas du brouillon précédent
    if (observations.value !== dernierBrouillon) remarques = observations.value;

    const donnees = new FormData();
    champs.forEach((nom) => donnees.append(nom, document.getElementById(`id_${nom}`).value));
    donnees.append("remarques", remarques);
    bouton.disabled = true;
    observations.readOnly = true;
    dire("Rédaction en cours… cela peut prendre jusqu'à une minute.");
    try {
      const reponse = await fetch(bloc.dataset.url, {
        method: "POST", body: donnees, headers: { "X-CSRFToken": window.jetonCsrf() },
      });
      if (!(reponse.headers.get("content-type") || "").includes("json")) throw new Error("Session expirée : reconnectez-vous.");
      const resultat = await reponse.json();
      if (!reponse.ok) throw new Error(resultat.erreur || "Le brouillon n'a pas pu être rédigé.");
      observations.value = dernierBrouillon = resultat.texte;
      observations.rows = 16;
      annuler.hidden = false;
      dire(resultat.source === "gemini"
        ? "Brouillon rédigé par l'IA. Relisez-le et corrigez-le avant d'enregistrer."
        : `Brouillon automatique, sans IA (${resultat.erreur}) Relisez-le avant d'enregistrer.`);
    } catch (erreur) {
      dire(erreur instanceof TypeError ? "Le serveur ne répond pas : réessayez." : erreur.message, true);
    } finally {
      bouton.disabled = false;
      observations.readOnly = false;
    }
  });

  annuler.addEventListener("click", () => {
    observations.value = remarques;
    dernierBrouillon = null;
    annuler.hidden = true;
    dire("Vos remarques d'origine sont de retour.");
  });
})();
