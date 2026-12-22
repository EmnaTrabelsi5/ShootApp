/* Module « Gestion des matchs » : petits comportements, sans bibliothèque.
   1. Garder la position de la page quand on change de semaine, de saison ou d'onglet.
   2. Confettis sur le podium d'une compétition terminée.
   3. Mini-calendrier pour choisir une semaine (page Calendrier des matchs).
   4. Recherche dans les longues listes StatsBomb (page Importer des statistiques).
   5. Rapport de l'analyste : lecture à voix haute et bouton « Rédaction en cours… ». */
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


  /* ---------- 3. Mini-calendrier : choisir une semaine ----------
     Clic sur « du … au … » : un calendrier mensuel s'ouvre. On change de mois avec
     les flèches, la molette ou Page préc. / Page suiv. Cliquer un jour ouvre sa semaine
     (les filtres compétition / statut sont gardés). Les jours avec match ont un point. */
  var MOIS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
              "Septembre", "Octobre", "Novembre", "Décembre"];
  var JOURS = ["L", "M", "M", "J", "V", "S", "D"];

  function iso(d) {
    var m = d.getMonth() + 1, j = d.getDate();
    return d.getFullYear() + "-" + (m < 10 ? "0" : "") + m + "-" + (j < 10 ? "0" : "") + j;
  }
  function depuisIso(texte) {
    var p = texte.split("-");
    return new Date(+p[0], +p[1] - 1, +p[2]);
  }
  function lundiDe(d) {
    var l = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    l.setDate(l.getDate() - ((l.getDay() + 6) % 7));
    return l;
  }

  function initMiniCalendrier() {
    var bouton = document.getElementById("semaine-bouton");
    var cal = document.getElementById("mini-cal");
    if (!bouton || !cal) return;
    var grille = cal.querySelector(".mini-cal-grille");
    var titre = cal.querySelector(".mini-cal-mois");
    var lundiChoisi = cal.dataset.lundi;
    var aujourdhui = cal.dataset.aujourdhui;
    var modele = cal.dataset.modele;
    var avecMatchs = {};
    try {
      JSON.parse(document.getElementById("jours-avec-matchs").textContent)
        .forEach(function (j) { avecMatchs[j] = true; });
    } catch (e) { /* pas de données : pas de points */ }

    var base = depuisIso(lundiChoisi);
    var mois = new Date(base.getFullYear(), base.getMonth(), 1);

    function dessiner() {
      titre.textContent = MOIS[mois.getMonth()] + " " + mois.getFullYear();
      grille.innerHTML = "";
      var entete = document.createElement("div");
      entete.className = "mini-cal-ligne mini-cal-entete";
      JOURS.forEach(function (j) {
        var c = document.createElement("span");
        c.textContent = j;
        entete.appendChild(c);
      });
      grille.appendChild(entete);

      var jour = lundiDe(mois);
      for (var semaine = 0; semaine < 6; semaine++) {
        var lundi = iso(jour);
        var ligne = document.createElement("div");
        ligne.className = "mini-cal-ligne mini-cal-semaine" + (lundi === lundiChoisi ? " is-choisie" : "");
        ligne.setAttribute("role", "row");
        for (var k = 0; k < 7; k++) {
          var lien = document.createElement("a");
          var j = iso(jour);
          lien.href = modele.replace("AAAA-MM-JJ", lundi);
          lien.textContent = jour.getDate();
          lien.className = "mini-cal-jour"
            + (jour.getMonth() !== mois.getMonth() ? " is-hors-mois" : "")
            + (j === aujourdhui ? " is-aujourdhui" : "")
            + (avecMatchs[j] ? " a-match" : "");
          lien.setAttribute("role", "gridcell");
          lien.setAttribute("aria-label", jour.getDate() + " " + MOIS[jour.getMonth()] + " " + jour.getFullYear()
            + (avecMatchs[j] ? " (match)" : "") + " : voir la semaine");
          ligne.appendChild(lien);
          jour.setDate(jour.getDate() + 1);
        }
        grille.appendChild(ligne);
        if (jour.getMonth() !== mois.getMonth() && semaine >= 3) break;
      }
    }

    function changerMois(pas) {
      mois = new Date(mois.getFullYear(), mois.getMonth() + pas, 1);
      dessiner();
    }
    function ouvrir() {
      mois = new Date(base.getFullYear(), base.getMonth(), 1);
      dessiner();
      cal.hidden = false;
      bouton.setAttribute("aria-expanded", "true");
      var choisi = cal.querySelector(".is-choisie a") || cal.querySelector(".mini-cal-jour");
      if (choisi) choisi.focus({ preventScroll: true });
    }
    function fermer(rendreFocus) {
      cal.hidden = true;
      bouton.setAttribute("aria-expanded", "false");
      if (rendreFocus) bouton.focus();
    }

    bouton.addEventListener("click", function () { cal.hidden ? ouvrir() : fermer(false); });
    cal.querySelectorAll("[data-mois]").forEach(function (b) {
      b.addEventListener("click", function () { changerMois(+b.dataset.mois); });
    });
    // Molette : un cran = un mois (on bloque le défilement de la page au-dessus du calendrier)
    var verrou = false;
    cal.addEventListener("wheel", function (e) {
      e.preventDefault();
      if (verrou || Math.abs(e.deltaY) < 4) return;
      verrou = true;
      changerMois(e.deltaY > 0 ? 1 : -1);
      setTimeout(function () { verrou = false; }, 160);
    }, { passive: false });
    cal.addEventListener("keydown", function (e) {
      if (e.key === "Escape") fermer(true);
      if (e.key === "PageDown") { e.preventDefault(); changerMois(1); }
      if (e.key === "PageUp") { e.preventDefault(); changerMois(-1); }
    });
    document.addEventListener("click", function (e) {
      if (!cal.hidden && !cal.contains(e.target) && !bouton.contains(e.target)) fermer(false);
    });
  }

  /* ---------- 4. Recherche dans une liste déroulante ----------
     <input data-filtre-select="id-du-select"> : à chaque lettre, la liste ne garde que les
     options qui contiennent le texte (sans tenir compte des accents ni des majuscules).
     Entrée : s'il ne reste qu'un choix, il est sélectionné (et la liste des compétitions s'ouvre). */
  function sansAccents(texte) {
    return texte.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  }

  function initRecherchesSelect() {
    document.querySelectorAll("[data-filtre-select]").forEach(function (champ) {
      var liste = document.getElementById(champ.dataset.filtreSelect);
      if (!liste) return;
      var compte = champ.parentNode.querySelector("[data-filtre-compte]");
      var toutes = Array.prototype.map.call(liste.options, function (o) {
        return { valeur: o.value, texte: o.text, cle: sansAccents(o.text), choisie: o.selected };
      });

      function filtrer() {
        var mots = sansAccents(champ.value.trim()).split(/\s+/).filter(Boolean);
        var choisie = liste.value;
        var gardees = toutes.filter(function (o) {
          return !o.valeur || o.valeur === choisie || mots.every(function (m) { return o.cle.indexOf(m) !== -1; });
        });
        liste.innerHTML = "";
        gardees.forEach(function (o) {
          var option = new Option(o.texte, o.valeur, false, o.valeur === choisie);
          liste.add(option);
        });
        var nb = gardees.filter(function (o) { return o.valeur; }).length;
        if (compte) compte.textContent = mots.length ? nb + " résultat" + (nb > 1 ? "s" : "") : "";
        return gardees.filter(function (o) { return o.valeur; });
      }

      champ.addEventListener("input", filtrer);
      champ.addEventListener("keydown", function (e) {
        if (e.key !== "Enter") return;
        e.preventDefault();
        var restantes = filtrer();
        if (restantes.length === 1) {
          liste.value = restantes[0].valeur;
          if (liste.getAttribute("onchange")) liste.form.submit();
          else liste.focus();
        }
      });
    });
  }

  /* ---------- 5. Rapport de l'analyste ----------
     La voix est celle du navigateur (speechSynthesis) : gratuite, sans serveur ni clé.
     Les boutons restent cachés si l'ordinateur n'a pas de voix française.
     Le texte est lu phrase par phrase : Chrome coupe les longues lectures. */
  function initVoix() {
    var zone = document.querySelector("[data-voix-boutons]");
    var synthese = window.speechSynthesis;
    if (!zone || !synthese || !window.SpeechSynthesisUtterance) return;
    var lire = zone.querySelector("[data-voix-lire]");
    var stop = zone.querySelector("[data-voix-stop]");
    var voix = null, etat = "arret", lecture = 0, parole = null;

    function choisirVoix() {
      function note(v) {   // d'abord la France, puis une voix installée sur l'ordinateur (sans Internet)
        return (/^fr[-_]FR/i.test(v.lang) ? 2 : 0) + (v.localService ? 1 : 0);
      }
      voix = synthese.getVoices()
        .filter(function (v) { return /^fr\b/i.test(v.lang.replace("_", "-")); })
        .sort(function (a, b) { return note(b) - note(a); })[0] || null;
      zone.hidden = !voix;
    }

    function phrases() {
      var liste = [];
      document.querySelectorAll("#rapport [data-voix]").forEach(function (element) {
        var texte = (element.dataset.voix || element.textContent)
          .replace(/(\d)\s*[–-]\s*(\d)/g, "$1 à $2")     // « 2–1 » se lit « 2 à 1 »
          .replace(/(\d)\+(\d)/g, "$1 plus $2")
          .replace(/\bxG\b/gi, "x G")                  // lu lettre par lettre
          .trim();
        (texte.match(/.+?(?:[.!?](?=\s)|$)/g) || []).forEach(function (phrase) {
          if (phrase.trim()) liste.push({ element: element, texte: phrase.trim() });
        });
      });
      return liste;
    }

    function surligner(element) {
      document.querySelectorAll("#rapport .is-lu").forEach(function (e) { e.classList.remove("is-lu"); });
      if (element) element.classList.add("is-lu");
    }
    function changer(nouvel) {
      etat = nouvel;
      lire.textContent = { arret: "Écouter", lecture: "Pause", pause: "Reprendre" }[etat];
      stop.hidden = etat === "arret";
    }
    function arreter() {
      lecture++;                     // les phrases de l'ancienne lecture sont ignorées
      synthese.cancel();
      synthese.resume();             // sinon une lecture arrêtée en pause bloque la suivante
      surligner(null);
      changer("arret");
    }
    function demarrerLecture() {
      synthese.cancel();
      var numero = ++lecture, liste = phrases();
      changer("lecture");
      function suivant(i) {
        if (numero !== lecture) return;
        if (i >= liste.length) { arreter(); return; }
        parole = new SpeechSynthesisUtterance(liste[i].texte);
        parole.voice = voix;
        parole.lang = voix.lang;
        parole.onstart = function () { if (numero === lecture) surligner(liste[i].element); };
        parole.onend = function () { suivant(i + 1); };
        parole.onerror = function () { if (numero === lecture) arreter(); };
        synthese.speak(parole);
      }
      suivant(0);
    }

    lire.addEventListener("click", function () {
      if (etat === "arret") demarrerLecture();
      else if (etat === "lecture") { synthese.pause(); changer("pause"); }
      else { synthese.resume(); changer("lecture"); }
    });
    stop.addEventListener("click", arreter);
    window.addEventListener("pagehide", arreter);
    choisirVoix();                   // certains navigateurs chargent les voix un peu plus tard
    if (synthese.addEventListener) synthese.addEventListener("voiceschanged", choisirVoix);
  }

  // <form data-attente="texte"> : après le clic, le bouton est bloqué et affiche ce texte
  function initAttente() {
    document.querySelectorAll("form[data-attente]").forEach(function (formulaire) {
      var bouton = formulaire.querySelector("button[type=submit]"), texte = bouton.textContent;
      formulaire.addEventListener("submit", function () {
        bouton.disabled = true;
        bouton.textContent = formulaire.dataset.attente;
      });
      // Retour avec le bouton « Précédent » : la page revient telle quelle, on débloque
      window.addEventListener("pageshow", function () { bouton.disabled = false; bouton.textContent = texte; });
    });
  }

  function demarrer() {
    restaurer();
    initVoix();
    initAttente();
    initMiniCalendrier();
    initRecherchesSelect();
    var podium = document.querySelector(".podium[data-confettis]");
    if (!podium) return;
    lancerConfettis(podium);
    var bouton = podium.querySelector("[data-rejouer-confettis]");
    if (bouton) bouton.addEventListener("click", function () { lancerConfettis(podium); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", demarrer);
  else demarrer();
})();
