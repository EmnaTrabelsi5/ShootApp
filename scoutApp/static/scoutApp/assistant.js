/* Assistant scouting : envoie la phrase et les filtres précédents, affiche la réponse préparée par le serveur. */
(() => {
  "use strict";
  const bloc = document.querySelector("[data-assistant]");
  if (!bloc) return;
  const fil = bloc.querySelector("[data-assistant-fil]");
  const form = bloc.querySelector("[data-assistant-form]");
  const champ = form.elements.message;
  const envoyer = form.querySelector("[type=submit]");
  const reset = bloc.querySelector("[data-assistant-reset]");
  const exemples = bloc.querySelector("[data-assistant-exemples]");
  let filtres = null, occupe = false;

  const bulle = (classe, texte) => {
    const div = document.createElement("div");
    div.className = `scout-chat-bulle ${classe}`;
    div.textContent = texte;
    fil.append(div);
    div.scrollIntoView({ block: "nearest" });
    return div;
  };

  const demander = async (message) => {
    if (occupe || !message) return;
    occupe = envoyer.disabled = reset.disabled = true;
    exemples.hidden = true;
    champ.value = "";
    bulle("is-user", message);
    const reponse = bulle("is-bot", "Je cherche… cela peut prendre jusqu'à une minute.");
    const donnees = new FormData();
    donnees.append("message", message);
    if (filtres) donnees.append("filtres", JSON.stringify(filtres));
    try {
      const retour = await fetch(bloc.dataset.url, {
        method: "POST", body: donnees, headers: { "X-CSRFToken": window.jetonCsrf() },
      });
      if (!(retour.headers.get("content-type") || "").includes("json")) throw new Error("Session expirée : reconnectez-vous.");
      const resultat = await retour.json();
      if (!retour.ok) throw new Error(resultat.erreur || "La recherche a échoué.");
      reponse.innerHTML = resultat.html;   // HTML produit et échappé par le template Django
      if (resultat.compris) filtres = resultat.filtres;
      reponse.previousElementSibling.scrollIntoView({ block: "start" });
    } catch (erreur) {
      reponse.classList.add("is-error");
      reponse.textContent = erreur instanceof TypeError ? "Le serveur ne répond pas : réessayez." : erreur.message;
      champ.value = message;
    } finally {
      occupe = envoyer.disabled = reset.disabled = false;
      reset.hidden = false;
      champ.placeholder = "Affinez : « et seulement les Tunisiens »";
      champ.focus({ preventScroll: true });
    }
  };

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    demander(champ.value.trim());
  });
  exemples.addEventListener("click", (e) => {
    if (e.target.matches("button")) demander(e.target.textContent.trim());
  });
  reset.addEventListener("click", () => {
    filtres = null;
    fil.replaceChildren();
    exemples.hidden = false;
    reset.hidden = true;
    champ.placeholder = "Ex. : un milieu qui fait beaucoup de passes décisives";
    champ.focus();
  });
})();
