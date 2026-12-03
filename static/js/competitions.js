/* Module « Gestion des matchs » : deux petits comportements, sans bibliothèque.
   1. Garder la position de la page quand on change de semaine, de saison ou d'onglet.
   2. Confettis sur le podium d'une compétition terminée. */
(function () {
  "use strict";

  /* ---------- 1. Garder la position de la page ----------
     Chaque changement (‹ ›, onglet, filtre) recharge la page, et le navigateur
     remonte en haut. Avant de partir, on note où se trouvait la barre cliquée
     à l'écran ; à l'arrivée, on fait défiler pour la remettre au même endroit. */
  var CLE = "competitions-position";

  function memoriser(barre) {
    try {
      sessionStorage.setItem(CLE, JSON.stringify({
        chemin: location.pathname,
        barre: barre.id,
        decalage: barre.getBoundingClientRect().top
      }));
    } catch (e) { /* stockage indisponible : on laisse le comportement normal */ }
  }

  document.addEventListener("click", function (evenement) {
    var lien = evenement.target.closest("[data-garder-position] a");
    if (lien) memoriser(lien.closest("[data-garder-position]"));
  });
  // Le menu des compétitions envoie le formulaire avec onchange (pas d'événement submit)
  document.addEventListener("change", function (evenement) {
    var barre = evenement.target.closest("[data-garder-position]");
    if (barre) memoriser(barre);
  });

  function restaurer() {
    var donnees;
    try {
      donnees = JSON.parse(sessionStorage.getItem(CLE));
      sessionStorage.removeItem(CLE);
    } catch (e) { return; }
    if (!donnees || donnees.chemin !== location.pathname) return;
    var barre = document.getElementById(donnees.barre);
    if (!barre) return;
    var haut = barre.getBoundingClientRect().top + window.scrollY - donnees.decalage;
    window.scrollTo({ top: Math.max(0, haut), behavior: "instant" });
  }

  /* ---------- 2. Confettis pour le champion ---------- */
  var COULEURS = ["#d4ff3a", "#f5b800", "#3f7d12", "#0f2118", "#2563eb"];
  var DUREE = 6500; // millisecondes

  function lancerConfettis(podium) {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var ancien = podium.querySelector("canvas.confettis");
    if (ancien) ancien.remove();

    var toile = document.createElement("canvas");
    toile.className = "confettis";
    toile.setAttribute("aria-hidden", "true");
    podium.appendChild(toile);
    var ctx = toile.getContext("2d");
    var ratio = window.devicePixelRatio || 1;
    var largeur = podium.clientWidth, hauteur = podium.clientHeight;
    toile.width = largeur * ratio;
    toile.height = hauteur * ratio;
    ctx.scale(ratio, ratio);

    // Chaque confetti part du haut, au-dessus de la marche du 1er (au centre)
    var morceaux = [];
    for (var i = 0; i < 220; i++) {
      morceaux.push({
        x: largeur / 2 + (Math.random() - 0.5) * largeur * 0.5,
        y: -10 - Math.random() * hauteur * 1.4,   // départs étalés : ça tombe plus longtemps
        vx: (Math.random() - 0.5) * 6,
        vy: 1 + Math.random() * 3,
        taille: 5 + Math.random() * 6,
        angle: Math.random() * Math.PI,
        rotation: (Math.random() - 0.5) * 0.3,
        couleur: COULEURS[i % COULEURS.length]
      });
    }

    var debut = performance.now();
    function image(maintenant) {
      var ecoule = maintenant - debut;
      ctx.clearRect(0, 0, largeur, hauteur);
      ctx.globalAlpha = Math.max(0, 1 - Math.max(0, ecoule - DUREE * 0.7) / (DUREE * 0.3));
      morceaux.forEach(function (m) {
        m.vy = Math.min(m.vy + 0.04, 2.2);  // gravité, avec une vitesse de chute maximale
        m.vx *= 0.99;                        // résistance de l'air
        m.x += m.vx + Math.sin(m.angle) * 0.6;  // léger balancement
        m.y += m.vy;
        m.angle += m.rotation;
        ctx.save();
        ctx.translate(m.x, m.y);
        ctx.rotate(m.angle);
        ctx.fillStyle = m.couleur;
        ctx.fillRect(-m.taille / 2, -m.taille / 4, m.taille, m.taille / 2);
        ctx.restore();
      });
      if (ecoule < DUREE) requestAnimationFrame(image);
      else toile.remove();
    }
    requestAnimationFrame(image);
  }

  function demarrer() {
    restaurer();
    var podium = document.querySelector(".podium[data-confettis]");
    if (!podium) return;
    lancerConfettis(podium);
    var bouton = podium.querySelector("[data-rejouer-confettis]");
    if (bouton) bouton.addEventListener("click", function () { lancerConfettis(podium); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", demarrer);
  else demarrer();
})();
