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
     Voix naturelle : MP3 créé par le serveur (voix.py). Sinon, la voix du navigateur (speechSynthesis).
     Les boutons restent cachés si l'ordinateur n'a pas de voix française.
     Le texte est lu phrase par phrase : Chrome coupe les longues lectures. */
  /* Voix naturelle : le fichier MP3 créé par le serveur (Edge-TTS, voix « Denise »).
     S'il ne se charge pas, on passe à la voix du navigateur. Renvoie vrai si le MP3 est utilisé. */
  function initVoixNaturelle(zone, lire, stop, secours) {
    var audio = document.querySelector("[data-voix-audio]");
    if (!audio || !audio.getAttribute("src")) return false;
    var section = document.getElementById("rapport");
    function changer(etat) {
      lire.textContent = { arret: "Écouter", lecture: "Pause", pause: "Reprendre" }[etat];
      stop.hidden = etat === "arret";
      if (section) section.classList.toggle("is-en-lecture", etat === "lecture");
    }
    lire.addEventListener("click", function () {
      if (audio.paused) {
        var promesse = audio.play();
        if (promesse && promesse.catch) promesse.catch(function () { changer("arret"); });
        changer("lecture");
      } else { audio.pause(); changer("pause"); }
    });
    stop.addEventListener("click", function () { audio.pause(); audio.currentTime = 0; changer("arret"); });
    audio.addEventListener("ended", function () { changer("arret"); });
    audio.addEventListener("error", function () {        // fichier introuvable : voix du navigateur
      audio.remove();
      var nouveauLire = lire.cloneNode(true), nouveauStop = stop.cloneNode(true);
      lire.replaceWith(nouveauLire); stop.replaceWith(nouveauStop);
      nouveauStop.hidden = true; nouveauLire.textContent = "Écouter";
      zone.hidden = true;
      secours();
    });
    window.addEventListener("pagehide", function () { audio.pause(); });
    zone.hidden = false;
    return true;
  }

  function initVoix() {
    var zone = document.querySelector("[data-voix-boutons]");
    if (!zone) return;
    if (initVoixNaturelle(zone, zone.querySelector("[data-voix-lire]"), zone.querySelector("[data-voix-stop]"), initVoixNavigateur)) return;
    initVoixNavigateur();
  }

  function initVoixNavigateur() {
    var zone = document.querySelector("[data-voix-boutons]");
    var synthese = window.speechSynthesis;
    if (!zone || !synthese || !window.SpeechSynthesisUtterance) return;
    var lire = zone.querySelector("[data-voix-lire]");
    var stop = zone.querySelector("[data-voix-stop]");
    var voix = null, etat = "arret", lecture = 0, parole = null;

    function choisirVoix() {
      function note(v) {   // la France d'abord, puis les voix « naturelles » (Edge, Google), moins robotiques
        return (/^fr[-_]FR/i.test(v.lang) ? 4 : 0) + (/natural|neural|online/i.test(v.name) ? 2 : 0)
          + (/google/i.test(v.name) ? 1 : 0);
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

  /* ---------- 6. « Pourquoi lui ? » (page Préparer le match) ----------
     Un clic (ou Entrée) sur un joueur du terrain affiche sa fiche à côté du terrain. */
  function initPourquoi() {
    document.querySelectorAll("[data-pourquoi]").forEach(function (zone) {
      var ouverte = null;
      function montrer(id) {
        ouverte = ouverte === id ? null : id;              // un deuxième clic referme la fiche
        zone.querySelectorAll(".prepa-fiche").forEach(function (f) { f.hidden = f.id !== ouverte; });
        zone.querySelectorAll("[data-fiche]").forEach(function (el) {
          el.classList.toggle("is-choisi", el.dataset.fiche === ouverte);
          el.setAttribute("aria-pressed", el.dataset.fiche === ouverte ? "true" : "false");
        });
        zone.classList.toggle("has-fiche", !!ouverte);
      }
      zone.montrer = montrer;
      zone.querySelectorAll("[data-fiche]").forEach(function (el) {
        el.addEventListener("click", function () { if (!zone.vientDeGlisser) montrer(el.dataset.fiche); });
        el.addEventListener("keydown", function (e) {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); montrer(el.dataset.fiche); }
        });
      });
      zone.querySelectorAll("[data-fermer-fiche]").forEach(function (b) {
        b.addEventListener("click", function () {
          var id = ouverte; montrer(ouverte);
          var noeud = id && zone.querySelector('[data-fiche="' + id + '"]');
          if (noeud) noeud.focus();
        });
      });
      document.addEventListener("keydown", function (e) { if (e.key === "Escape" && ouverte) montrer(ouverte); });
      // Après une réponse de l'IA, on ouvre directement la fiche du premier joueur changé
      var premier = zone.querySelector(".noeud-choix.is-nouveau");
      if (premier) montrer(premier.dataset.fiche);
    });
  }

  /* ---------- 6 bis. « Préparer le match » : étapes, onglets, discussion, glisser-déposer ---------- */
  function activerOnglet(groupe, id) {
    var trouve = false;
    groupe.querySelectorAll("[data-onglet]").forEach(function (b) {
      var actif = b.dataset.onglet === id;
      trouve = trouve || actif;
      b.setAttribute("aria-selected", actif ? "true" : "false");
      b.tabIndex = actif ? 0 : -1;
    });
    if (!trouve) return false;
    groupe.querySelectorAll('[role="tabpanel"]').forEach(function (p) { p.hidden = p.id !== id; });
    return true;
  }

  function initOnglets() {
    document.querySelectorAll("[data-onglets]").forEach(function (groupe) {
      var boutons = Array.prototype.slice.call(groupe.querySelectorAll("[data-onglet]"));
      var depart = groupe.querySelector('[data-onglet][aria-selected="true"]') || boutons[0];
      if (depart) activerOnglet(groupe, depart.dataset.onglet);
      boutons.forEach(function (b, i) {
        b.addEventListener("click", function () { activerOnglet(groupe, b.dataset.onglet); });
        b.addEventListener("keydown", function (e) {          // flèches gauche / droite entre les onglets
          var pas = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
          if (!pas) return;
          e.preventDefault();
          var suivant = boutons[(i + pas + boutons.length) % boutons.length];
          activerOnglet(groupe, suivant.dataset.onglet); suivant.focus();
        });
      });
    });
  }

  function initEtapes() {
    function aller(id) {
      var cible = id && document.getElementById(id);
      if (!cible) return;
      var groupe = cible.closest("[data-onglets]");
      if (groupe) activerOnglet(groupe, id);
    }
    document.querySelectorAll("[data-ouvrir-etape]").forEach(function (lien) {
      lien.addEventListener("click", function () { aller(lien.getAttribute("href").slice(1)); });
    });
    if (location.hash) aller(location.hash.slice(1));
  }

  function initFil() {
    document.querySelectorAll("[data-fil]").forEach(function (fil) { fil.scrollTop = fil.scrollHeight; });
  }

  function ecrireQuestion(texte) {
    var champ = document.getElementById("question");
    if (!champ) return;
    champ.value = texte;
    champ.classList.remove("is-pret"); void champ.offsetWidth; champ.classList.add("is-pret");
    champ.focus({ preventScroll: true });
    champ.setSelectionRange(texte.length, texte.length);
    var chat = champ.closest(".salle-chat");
    if (chat && chat.getBoundingClientRect().top > window.innerHeight - 80) chat.scrollIntoView({ behavior: "smooth", block: "end" });
  }

  function initQuestions() {
    document.querySelectorAll("[data-question]").forEach(function (b) {
      b.addEventListener("click", function () { ecrireQuestion(b.dataset.question); });
    });
  }

  /* Glisser un remplaçant du banc sur un titulaire : souris et doigt (Pointer Events).
     Au clavier : Entrée sur le remplaçant, puis Entrée sur le titulaire. */
  function initGlisser() {
    var zone = document.querySelector("[data-glisser]");
    var bancs = document.querySelectorAll("[data-banc][tabindex]");
    if (!zone || !bancs.length || !document.getElementById("question")) return;
    var aide = document.querySelector("[data-aide-banc]");
    var texteAide = aide ? aide.textContent : "";
    var cibles = zone.querySelectorAll("[data-cible]");
    var fantome = null, survol = null, choisiClavier = null;

    function message(nom, cible) {
      return "Fais entrer " + nom + " à la place de " + cible.dataset.nom + " (" + cible.dataset.poste + ") : qu'est-ce que ça change ?";
    }
    function marquer(cible) {
      if (survol === cible) return;
      if (survol) survol.classList.remove("is-survol");
      survol = cible; if (survol) survol.classList.add("is-survol");
    }
    function cibleSous(x, y) {
      var el = document.elementFromPoint(x, y);
      return el && el.closest ? el.closest("[data-cible]") : null;
    }
    function fin(e, chip) {
      if (fantome) { fantome.remove(); fantome = null; }
      zone.classList.remove("is-glisse");
      chip.classList.remove("is-glisse");
      var cible = e && cibleSous(e.clientX, e.clientY);
      marquer(null);
      if (cible) {
        cible.classList.add("is-depose");
        setTimeout(function () { cible.classList.remove("is-depose"); }, 900);
        ecrireQuestion(message(chip.dataset.banc, cible));
        zone.vientDeGlisser = true; setTimeout(function () { zone.vientDeGlisser = false; }, 50);
      }
    }

    bancs.forEach(function (chip) {
      chip.addEventListener("pointerdown", function (e) {
        if (e.button !== 0) return;
        e.preventDefault();
        var depart = { x: e.clientX, y: e.clientY }, bouge = false;
        chip.setPointerCapture(e.pointerId);
        function deplacer(ev) {
          if (!bouge && Math.hypot(ev.clientX - depart.x, ev.clientY - depart.y) < 5) return;
          if (!bouge) {
            bouge = true;
            fantome = chip.cloneNode(true);
            fantome.className = "prepa-banc-joueur prepa-fantome";
            fantome.removeAttribute("tabindex"); fantome.setAttribute("aria-hidden", "true");
            document.body.appendChild(fantome);
            zone.classList.add("is-glisse"); chip.classList.add("is-glisse");
          }
          fantome.style.transform = "translate(" + (ev.clientX + 8) + "px," + (ev.clientY + 8) + "px)";
          marquer(cibleSous(ev.clientX, ev.clientY));
        }
        function lacher(ev) {
          chip.removeEventListener("pointermove", deplacer);
          chip.removeEventListener("pointerup", lacher);
          chip.removeEventListener("pointercancel", lacher);
          if (bouge) fin(ev.type === "pointerup" ? ev : null, chip);
          else if (aide) aide.textContent = "Maintenez et glissez " + chip.dataset.banc + " sur un joueur du terrain.";
        }
        chip.addEventListener("pointermove", deplacer);
        chip.addEventListener("pointerup", lacher);
        chip.addEventListener("pointercancel", lacher);
      });
      chip.addEventListener("keydown", function (e) {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        choisiClavier = choisiClavier === chip ? null : chip;
        bancs.forEach(function (b) { b.classList.toggle("is-glisse", b === choisiClavier); });
        zone.classList.toggle("is-glisse", !!choisiClavier);
        if (aide) aide.textContent = choisiClavier ? "Choisissez le titulaire qui sort (Tab puis Entrée), Échap pour annuler." : texteAide;
        if (choisiClavier && cibles[0]) cibles[0].focus();
      });
    });
    cibles.forEach(function (cible) {
      cible.addEventListener("keydown", function (e) {
        if (!choisiClavier || (e.key !== "Enter" && e.key !== " ")) return;
        e.preventDefault(); e.stopImmediatePropagation();
        var chip = choisiClavier; choisiClavier = null;
        chip.classList.remove("is-glisse"); zone.classList.remove("is-glisse");
        if (aide) aide.textContent = texteAide;
        ecrireQuestion(message(chip.dataset.banc, cible));
      }, true);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && choisiClavier) {
        choisiClavier.classList.remove("is-glisse"); zone.classList.remove("is-glisse");
        choisiClavier.focus(); choisiClavier = null;
        if (aide) aide.textContent = texteAide;
      }
    });
  }

  /* ---------- 6 ter. Rapport : les moments clés placés sur une frise du match ----------
     « 45+2 » est placé à 45 ; la frise va jusqu'à 90, ou plus loin s'il y a une prolongation. */
  function initFriseMatch() {
    document.querySelectorAll("[data-frise-match]").forEach(function (frise) {
      var moments = Array.prototype.slice.call(frise.querySelectorAll("[data-minute]"));
      var minutes = moments.map(function (m) { return parseInt(m.dataset.minute, 10) || 0; });
      var fin = Math.max(90, Math.max.apply(null, minutes.concat([0])));
      var repere = frise.querySelector(".frise-match-repere");
      if (repere) repere.style.left = (45 / fin * 100) + "%";
      var dernier = -100, rang = 0;
      moments.forEach(function (m, i) {
        var position = Math.min(minutes[i] / fin * 100, 100);
        rang = position - dernier < 6 ? 1 - rang : 0;          // deux moments proches : l'un au-dessus de l'autre
        dernier = position;
        m.style.left = position + "%";
        m.classList.toggle("is-haut", rang === 1);
        m.addEventListener("mouseenter", function () { allumer(m.dataset.moment, true); });
        m.addEventListener("mouseleave", function () { allumer(m.dataset.moment, false); });
        m.addEventListener("click", function () {
          var ligne = document.getElementById(m.dataset.moment);
          if (ligne) ligne.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      });
      function allumer(id, oui) {
        var ligne = document.getElementById(id);
        if (ligne) ligne.classList.toggle("is-allume", oui);
      }
      frise.classList.add("is-prete");
    });
  }

  /* ---------- 7. Onglet Analyse : filtres de la carte des tirs ----------
     Par période et par joueur ; le résumé donne le nombre de tirs et l'xG affichés. */
  function nombreFr(n) { return n.toFixed(2).replace(".", ","); }

  function initFiltresTirs() {
    document.querySelectorAll("[data-filtres-tirs]").forEach(function (zone) {
      var periode = "", joueur = "";
      var choix = zone.querySelector("[data-filtre-joueur]");
      var resume = zone.querySelector("[data-filtre-resume]");
      function appliquer() {
        var nb = 0, xg = 0, buts = 0;
        zone.querySelectorAll("[data-tir]").forEach(function (el) {
          var visible = (!periode || el.dataset.periode === periode) && (!joueur || el.dataset.joueur === joueur);
          el.classList.toggle("is-masque", !visible);
          if (visible && el.tagName.toLowerCase() === "circle") {
            nb++; xg += parseFloat(el.dataset.xg) || 0; if (el.dataset.but) buts++;
          }
        });
        if (!resume) return;
        resume.hidden = !periode && !joueur;
        resume.textContent = nb + " tir" + (nb > 1 ? "s" : "") + " affiché" + (nb > 1 ? "s" : "")
          + " · " + buts + " but" + (buts > 1 ? "s" : "") + " · " + nombreFr(xg) + " xG";
      }
      zone.querySelectorAll("[data-filtre-periode]").forEach(function (bouton) {
        bouton.addEventListener("click", function () {
          periode = bouton.dataset.filtrePeriode;
          zone.querySelectorAll("[data-filtre-periode]").forEach(function (b) {
            b.classList.toggle("is-active", b === bouton);
            b.setAttribute("aria-pressed", b === bouton ? "true" : "false");
          });
          appliquer();
        });
      });
      if (choix) choix.addEventListener("change", function () { joueur = choix.value; appliquer(); });
    });
  }

  /* ---------- 8. Onglet Analyse : les passes d'un joueur ----------
     Un clic sur un joueur du réseau garde seulement ses liens ; un deuxième clic remet tout. */
  function initReseau() {
    document.querySelectorAll("[data-reseau]").forEach(function (svg) {
      var resume = svg.closest("figure") && svg.closest("figure").querySelector("[data-reseau-resume]");
      var choisi = null;
      function noms() {
        var n = {};
        svg.querySelectorAll("[data-joueur-reseau]").forEach(function (g) { n[g.dataset.joueurReseau] = g.dataset.nom; });
        return n;
      }
      function montrer(id) {
        choisi = choisi === id ? null : id;
        svg.classList.toggle("is-filtre", !!choisi);
        var partenaires = {}, total = 0, meilleur = null;
        svg.querySelectorAll(".lien").forEach(function (l) {
          var actif = !!choisi && (l.dataset.de === choisi || l.dataset.vers === choisi);
          l.classList.toggle("is-actif", actif);
          if (actif) {
            var autre = l.dataset.de === choisi ? l.dataset.vers : l.dataset.de;
            var nb = parseInt(l.dataset.nombre, 10) || 0;
            partenaires[autre] = (partenaires[autre] || 0) + nb;
            total += nb;
          }
        });
        Object.keys(partenaires).forEach(function (k) { if (!meilleur || partenaires[k] > partenaires[meilleur]) meilleur = k; });
        svg.querySelectorAll("[data-joueur-reseau]").forEach(function (g) {
          var id = g.dataset.joueurReseau;
          g.classList.toggle("is-choisi", id === choisi);
          g.classList.toggle("is-partenaire", !!partenaires[id]);
          g.setAttribute("aria-pressed", id === choisi ? "true" : "false");
        });
        if (!resume) return;
        resume.hidden = !choisi;
        if (choisi) {
          var n = noms();
          resume.textContent = n[choisi] + " : " + total + " passes avec ses coéquipiers proches (liens de 3 passes ou plus)"
            + (meilleur ? ", surtout avec " + n[meilleur] + " (" + partenaires[meilleur] + ")." : ".");
        }
      }
      svg.querySelectorAll("[data-joueur-reseau]").forEach(function (g) {
        g.addEventListener("click", function () { montrer(g.dataset.joueurReseau); });
        g.addEventListener("keydown", function (e) {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); montrer(g.dataset.joueurReseau); }
        });
      });
    });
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
    initPourquoi();
    initOnglets();
    initEtapes();
    initFil();
    initQuestions();
    initGlisser();
    initFriseMatch();
    initFiltresTirs();
    initReseau();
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
