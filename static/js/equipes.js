/* =========================================================
   YALLA • Modules Équipes & Présidents
   - Recherche dynamique en temps réel (par nom d'équipe ou président)
   - Modal de confirmation de suppression sur arrière-plan flou
   - Validation automatique et réactive à la saisie
   - Données géographiques réelles (contrôle strict pays et villes du monde)
   - Gestion avancée des médias (logo et photo : aperçu, remplacement, suppression)
   - Sélecteurs multi-choix (dropdown staff/scouts, multi-picker joueurs/équipes)
   ========================================================= */

(function () {
  "use strict";

  // ───────────── Utilitaires ─────────────
  function normaliser(texte) {
    if (!texte) return "";
    return texte
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
  }

  function parseDateYMD(val) {
    if (!val) return null;
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(val.trim());
    if (!m) return null;
    var y = parseInt(m[1], 10);
    var mo = parseInt(m[2], 10);
    var d = parseInt(m[3], 10);
    var dt = new Date(y, mo - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) {
      return null;
    }
    return dt;
  }

  function calculerAge(dateNaissanceStr, dateRefStr) {
    var naiss = parseDateYMD(dateNaissanceStr);
    if (!naiss) return null;
    var ref = dateRefStr ? parseDateYMD(dateRefStr) : new Date();
    if (!ref) return null;
    var age = ref.getFullYear() - naiss.getFullYear();
    var m = ref.getMonth() - naiss.getMonth();
    if (m < 0 || (m === 0 && ref.getDate() < naiss.getDate())) {
      age--;
    }
    return age;
  }

  // ───────────── Gestion des erreurs dans le DOM ─────────────
  function setChampEtat(champ, valide, message, neutre) {
    if (!champ) return;
    var conteneur =
      champ.closest(".phone-combo") ||
      champ.closest(".eq-dropdown") ||
      (champ.classList.contains("multi-picker") ? champ : null) ||
      champ.closest(".input-wrap") ||
      champ.parentElement;
    if (!conteneur) return;

    var parentGroupe = conteneur.parentElement;
    var targetId = champ.id || conteneur.id || "";
    var erreurEl = targetId
      ? parentGroupe.querySelector(".form-error[data-for='" + targetId + "']")
      : null;
    if (!erreurEl) {
      erreurEl = parentGroupe.querySelector(".form-error:not([data-for])");
      if (erreurEl && targetId) {
        erreurEl.setAttribute("data-for", targetId);
      }
    }

    if (neutre) {
      champ.classList.remove("is-invalid", "is-valid");
      if (erreurEl) {
        erreurEl.textContent = "";
        erreurEl.style.display = "none";
      }
      return;
    }

    if (valide) {
      champ.classList.remove("is-invalid");
      champ.classList.add("is-valid");
      if (erreurEl) {
        erreurEl.textContent = "";
        erreurEl.style.display = "none";
      }
    } else {
      champ.classList.remove("is-valid");
      champ.classList.add("is-invalid");
      if (!erreurEl) {
        erreurEl = document.createElement("span");
        erreurEl.className = "form-error";
        if (targetId) erreurEl.setAttribute("data-for", targetId);
        conteneur.insertAdjacentElement("afterend", erreurEl);
      }
      erreurEl.textContent = message || "Ce champ est invalide.";
      erreurEl.style.display = "block";
    }
  }

  // ───────────── Modal de suppression avec arrière-plan flou ─────────────
  function initDeleteModal() {
    var modal = document.getElementById("eq-delete-modal");
    var pageContent = document.getElementById("eq-page-content");
    if (!modal || !pageContent) return;

    var titleEl = document.getElementById("eq-delete-title");
    var msgEl = document.getElementById("eq-delete-message");
    var subEl = document.getElementById("eq-delete-sub");
    var formEl = document.getElementById("eq-delete-form");

    function fermerModal() {
      modal.hidden = true;
      pageContent.classList.remove("is-blurred");
      document.body.style.overflow = "";
    }

    function ouvrirModal(trigger) {
      if (titleEl && trigger.dataset.deleteTitle) {
        titleEl.textContent = trigger.dataset.deleteTitle;
      }
      if (msgEl) {
        msgEl.innerHTML = trigger.dataset.deleteMessage || "";
      }
      if (subEl) {
        subEl.textContent = trigger.dataset.deleteSub || "";
      }
      if (formEl) {
        formEl.setAttribute("action", trigger.dataset.deleteUrl || trigger.getAttribute("href"));
      }
      pageContent.classList.add("is-blurred");
      modal.hidden = false;
      document.body.style.overflow = "hidden";
    }

    document.addEventListener("click", function (e) {
      var trigger = e.target.closest("[data-delete-trigger]");
      if (trigger) {
        e.preventDefault();
        ouvrirModal(trigger);
        return;
      }
      if (e.target.closest("[data-delete-cancel]") || e.target === modal) {
        fermerModal();
      }
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !modal.hidden) {
        fermerModal();
      }
    });
  }

  // ───────────── Recherche et filtrage dynamique (Liste) ─────────────
  function initRecherche() {
    var form = document.querySelector("[data-live-search]");
    if (!form) return;
    var cible = document.querySelector(form.dataset.target);
    if (!cible) return;
    var resetBtn = form.querySelector("[data-reset-filters]");
    var minuteur = null;
    var requete = 0;

    function majLiensExport() {
      var params = new URLSearchParams(new FormData(form));
      var propres = new URLSearchParams();
      params.forEach(function (v, k) {
        var trimmed = (v || "").trim();
        if (trimmed) propres.set(k, trimmed);
      });
      var qs = propres.toString();
      document.querySelectorAll("[data-export-link]").forEach(function (link) {
        var base = link.dataset.baseHref || link.getAttribute("href").split("?")[0];
        link.setAttribute("href", base + (qs ? "?" + qs : ""));
      });
    }

    function majBoutonReset() {
      majLiensExport();
      if (!resetBtn) return;
      var actif = false;
      form.querySelectorAll("input[name], select[name]").forEach(function (el) {
        if ((el.value || "").trim() !== "") actif = true;
      });
      resetBtn.hidden = !actif;
    }

    function charger(url, pousser) {
      var ticket = ++requete;
      cible.classList.add("is-loading");
      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
        .then(function (html) {
          if (ticket !== requete) return;
          cible.innerHTML = html;
          if (pousser) history.replaceState(null, "", url);
          majBoutonReset();
        })
        .catch(function () { window.location.href = url; })
        .finally(function () { if (ticket === requete) cible.classList.remove("is-loading"); });
    }

    function urlCourante() {
      var params = new URLSearchParams(new FormData(form));
      var propres = new URLSearchParams();
      params.forEach(function (v, k) {
        var trimmed = (v || "").trim();
        if (trimmed) propres.set(k, trimmed);
      });
      var qs = propres.toString();
      return form.getAttribute("action") + (qs ? "?" + qs : "");
    }

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      clearTimeout(minuteur);
      charger(urlCourante(), true);
    });

    form.addEventListener("input", function (e) {
      if (e.target.type === "text" || e.target.type === "search" || e.target.type === "number") {
        majBoutonReset();
        clearTimeout(minuteur);
        minuteur = setTimeout(function () { charger(urlCourante(), true); }, 200);
      }
    });

    form.addEventListener("change", function (e) {
      if (e.target.tagName === "SELECT") {
        majBoutonReset();
        clearTimeout(minuteur);
        charger(urlCourante(), true);
      }
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", function (e) {
        e.preventDefault();
        clearTimeout(minuteur);
        form.querySelectorAll("input[name], select[name]").forEach(function (el) {
          el.value = "";
        });
        majBoutonReset();
        charger(form.getAttribute("action"), true);
      });
    }

    cible.addEventListener("click", function (e) {
      var lien = e.target.closest("a[data-page]");
      if (!lien) return;
      e.preventDefault();
      var params = new URL(lien.href, window.location.href).searchParams;
      charger(form.getAttribute("action") + "?" + params.toString(), true);
      cible.scrollIntoView({ behavior: "smooth", block: "start" });
    });

    majBoutonReset();
  }

  // ───────────── Gestion Upload Top (Logo & Photo) ─────────────
  function initTopMediaUploader() {
    var fileInput = document.getElementById("id_logo") || document.getElementById("id_photo");
    var preview = document.getElementById("top-media-preview");
    var btnRemove = document.getElementById("btn-remove-media");
    var hiddenSupprimer = document.getElementById("id_supprimer_logo") || document.getElementById("id_supprimer_photo");

    if (!fileInput || !preview) return;

    fileInput.addEventListener("change", function () {
      if (fileInput.files && fileInput.files[0]) {
        var file = fileInput.files[0];
        if (!file.type.match(/^image\/(jpeg|png|jpg)$/i)) {
          setChampEtat(fileInput, false, "Format invalide. Utilisez un fichier JPG ou PNG.");
          return;
        }
        if (file.size > 2 * 1024 * 1024) {
          setChampEtat(fileInput, false, "Le fichier est trop lourd (2 Mo maximum).");
          return;
        }
        var lecteur = new FileReader();
        lecteur.onload = function (e) {
          preview.style.backgroundImage = "url('" + e.target.result + "')";
          if (hiddenSupprimer) hiddenSupprimer.value = "false";
          setChampEtat(fileInput, true);
        };
        lecteur.readAsDataURL(file);
      }
    });

    if (btnRemove) {
      btnRemove.addEventListener("click", function (e) {
        e.preventDefault();
        fileInput.value = "";
        preview.style.backgroundImage = "none";
        if (hiddenSupprimer) hiddenSupprimer.value = "true";

        var estCreation = preview.dataset.creation === "true";
        if (estCreation) {
          setChampEtat(fileInput, false, "L'image est obligatoire lors de la création.");
        } else {
          setChampEtat(fileInput, false, "L'image est obligatoire. Veuillez sélectionner un fichier.");
        }
      });
    }
  }

  // ───────────── Dropdown Multi-Choix (Staff & Scouts) ─────────────
  function initDropdownPickers() {
    var dropdowns = document.querySelectorAll(".eq-dropdown");
    if (!dropdowns.length) return;

    function fermerTous(sauf) {
      dropdowns.forEach(function (dd) {
        if (dd !== sauf) {
          var t = dd.querySelector(".eq-dropdown-trigger");
          var m = dd.querySelector(".eq-dropdown-menu");
          if (t) t.setAttribute("aria-expanded", "false");
          if (m) m.hidden = true;
        }
      });
    }

    dropdowns.forEach(function (dd) {
      var trigger = dd.querySelector(".eq-dropdown-trigger");
      var menu = dd.querySelector(".eq-dropdown-menu");
      var labelEl = dd.querySelector(".eq-dropdown-label");
      var placeholder = dd.dataset.placeholder || "— Sélectionner —";
      if (!trigger || !menu) return;

      function majLabel() {
        var checked = Array.prototype.slice.call(menu.querySelectorAll("input[type='checkbox']:checked"));
        if (!labelEl) return;
        if (checked.length === 0) {
          labelEl.textContent = placeholder;
          labelEl.classList.add("is-placeholder");
        } else {
          var noms = checked.map(function (cb) {
            var sp = cb.parentElement.querySelector("span");
            return sp ? sp.textContent.trim() : "";
          }).filter(Boolean);
          labelEl.textContent = noms.length <= 2
            ? noms.join(", ")
            : noms.slice(0, 2).join(", ") + " (+" + (noms.length - 2) + ")";
          labelEl.classList.remove("is-placeholder");
        }
      }

      trigger.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var ouvert = trigger.getAttribute("aria-expanded") === "true";
        fermerTous(dd);
        trigger.setAttribute("aria-expanded", ouvert ? "false" : "true");
        menu.hidden = ouvert;
      });

      menu.addEventListener("change", function () {
        majLabel();
        dd.dispatchEvent(new CustomEvent("dropdown:change", { bubbles: true }));
      });

      majLabel();
    });

    document.addEventListener("click", function (e) {
      if (!e.target.closest(".eq-dropdown")) {
        fermerTous(null);
      }
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") fermerTous(null);
    });
  }

  // ───────────── Multi-Pickers interactifs (Joueurs & Équipes) ─────────────
  function initMultiPickers() {
    document.querySelectorAll(".multi-picker").forEach(function (picker) {
      var searchInput = picker.querySelector(".multi-picker-search input");
      var items = picker.querySelectorAll(".multi-picker-item");
      var countEl = picker.querySelector(".multi-picker-count");
      var isEquipePicker = picker.id === "picker-equipes";

      var maxSelect = parseInt(picker.dataset.maxSelect || "0", 10) || 0;
      var exactSelect = parseInt(picker.dataset.exactSelect || "0", 10) || 0;
      var hasRadio = !!picker.querySelector("input[type='radio']");
      var limitMsg = picker.querySelector(".eq-picker-limit-msg");

      function updateCount() {
        var n = picker.querySelectorAll("input[type='checkbox']:checked, input[type='radio']:checked").length;
        if (countEl) {
          if (exactSelect > 0) {
            countEl.textContent = n + " / " + exactSelect + " sélectionné" + (n > 1 ? "s" : "") + " (" + exactSelect + " requis)";
          } else if (maxSelect > 0 || hasRadio) {
            var cap = maxSelect > 0 ? maxSelect : 1;
            countEl.textContent = n + " sélectionné" + (n > 1 ? "s" : "") + " (" + cap + " max)";
          } else if (isEquipePicker) {
            countEl.textContent = n + " sélectionnée" + (n > 1 ? "s" : "");
          } else {
            countEl.textContent = n + " sélectionné" + (n > 1 ? "s" : "");
          }
        }
      }

      function syncSelectionClasses() {
        items.forEach(function (it) {
          var inp = it.querySelector("input[type='checkbox'], input[type='radio']");
          if (inp) {
            it.classList.toggle("is-selected", inp.checked);
          }
        });
      }

      items.forEach(function (item) {
        var cb = item.querySelector("input[type='checkbox'], input[type='radio']");
        if (!cb) return;
        cb.addEventListener("change", function () {
          if (maxSelect > 0 && cb.type === "checkbox") {
            var totalChecked = picker.querySelectorAll("input[type='checkbox']:checked").length;
            if (cb.checked && totalChecked > maxSelect) {
              cb.checked = false;
              if (limitMsg) limitMsg.hidden = false;
            } else if (limitMsg) {
              limitMsg.hidden = true;
            }
          }
          syncSelectionClasses();
          updateCount();
          picker.dispatchEvent(new CustomEvent("multipicker:change", { bubbles: true }));
        });
        if (cb.checked) {
          item.classList.add("is-selected");
        }
      });

      if (searchInput) {
        searchInput.addEventListener("input", function () {
          var filtre = normaliser(searchInput.value);
          items.forEach(function (item) {
            var nom = normaliser(item.dataset.name || item.textContent);
            item.style.display = nom.indexOf(filtre) !== -1 ? "flex" : "none";
          });
        });
      }
      updateCount();
    });
  }

  // ───────────── Validation réactive en direct : Équipes ─────────────
  function initValidationEquipe() {
    var form = document.getElementById("equipe-form");
    if (!form) return;

    var nom = document.getElementById("id_nom");
    var niveau = document.getElementById("id_niveau");
    var pays = document.getElementById("id_pays");
    var ville = document.getElementById("id_ville");
    var dateCreation = document.getElementById("id_date_creation");
    var entraineur = document.getElementById("id_entraineur");
    var president = document.getElementById("id_president");
    var description = document.getElementById("id_description");
    var logo = document.getElementById("id_logo");
    var preview = document.getElementById("top-media-preview");
    var charCount = document.getElementById("char-count");
    var villesDatalist = document.getElementById("villes_list");
    var dropdownStaff = document.getElementById("dropdown-staff");
    var dropdownScouts = document.getElementById("dropdown-scouts");
    var pickerJoueurs = document.getElementById("picker-joueurs");

    var paysVillesData = window.PAYS_VILLES_DATA || {};
    var apiVillesUrl = form.dataset.apiVillesUrl || "";
    var villesCache = {};
    var geoMap = null;
    var geoMarker = null;
    var geoTimer = null;
    var mapEl = document.getElementById("eq-geo-map");
    var geoStatusEl = document.getElementById("eq-geo-status");

    function trouverPaysCanonique(pVal) {
      var pNorm = normaliser(pVal);
      for (var p in paysVillesData) {
        if (normaliser(p) === pNorm) return p;
      }
      return null;
    }

    function trouverPaysDepuisGeo(geoPays) {
      if (!geoPays) return null;
      var exact = trouverPaysCanonique(geoPays);
      if (exact) return exact;
      var gNorm = normaliser(geoPays);
      for (var p in paysVillesData) {
        var pNorm = normaliser(p);
        if (gNorm.indexOf(pNorm + " ") === 0 || gNorm.indexOf(" " + pNorm) !== -1) {
          return p;
        }
      }
      return null;
    }

    function trouverVilleCanonique(paysTrouve, vVal) {
      if (!paysTrouve || !vVal) return null;
      var villes = paysVillesData[paysTrouve] || [];
      var vNorm = normaliser(vVal);
      for (var i = 0; i < villes.length; i++) {
        if (normaliser(villes[i]) === vNorm) return villes[i];
      }
      return null;
    }

    function extrairePremiereVilleGeo(paysTrouve, candidats) {
      if (!paysTrouve || !candidats || !candidats.length) return null;
      for (var i = 0; i < candidats.length; i++) {
        var c = candidats[i];
        if (!c) continue;
        var match = trouverVilleCanonique(paysTrouve, c);
        if (match) return match;
      }
      return null;
    }

    function peuplerVillesDatalist(villes) {
      if (!villesDatalist) return;
      villesDatalist.innerHTML = "";
      (villes || []).forEach(function (v) {
        var opt = document.createElement("option");
        opt.value = v;
        villesDatalist.appendChild(opt);
      });
    }

    function majCarteMarqueur(lat, lon, label, zoom) {
      if (!geoMap || typeof window.L === "undefined") return;
      var latNum = parseFloat(lat);
      var lonNum = parseFloat(lon);
      if (isNaN(latNum) || isNaN(lonNum)) return;
      geoMap.setView([latNum, lonNum], zoom || 10);
      if (!geoMarker) {
        geoMarker = window.L.marker([latNum, lonNum]).addTo(geoMap);
      } else {
        geoMarker.setLatLng([latNum, lonNum]);
      }
      if (label) geoMarker.bindPopup(echapperHtml(label)).openPopup();
    }

    function geocoderOpenMeteo(paysNom, villeNom) {
      var reqName = villeNom || paysNom;
      var url = "https://geocoding-api.open-meteo.com/v1/search?" + new URLSearchParams({
        name: reqName,
        count: "10",
        language: "fr",
        format: "json",
      }).toString();

      return fetch(url, { headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          var results = (data && data.results) || [];
          if (!results.length) return null;
          var pNorm = normaliser(paysNom);
          var vNorm = villeNom ? normaliser(villeNom) : "";
          var pick = results.find(function (it) {
            return normaliser(it.country || "") === pNorm && (!vNorm || normaliser(it.name || "") === vNorm);
          }) || results.find(function (it) {
            return normaliser(it.country || "") === pNorm;
          }) || (villeNom ? results[0] : null);
          if (!pick) return null;
          return { lat: pick.latitude, lon: pick.longitude };
        });
    }

    function geocoderPhoton(paysNom, villeNom) {
      var query = villeNom ? (villeNom + ", " + paysNom) : paysNom;
      var url = "https://photon.komoot.io/api/?" + new URLSearchParams({
        q: query,
        limit: "6",
        lang: "fr",
      }).toString();

      return fetch(url, { headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          var feats = (data && data.features) || [];
          var pNorm = normaliser(paysNom);
          var vNorm = villeNom ? normaliser(villeNom) : "";
          var matchesPays = feats.filter(function (f) {
            var props = f.properties || {};
            return trouverPaysDepuisGeo(props.country) === paysNom || normaliser(props.country || "") === pNorm;
          });
          var chosen = null;
          if (vNorm && matchesPays.length) {
            chosen = matchesPays.find(function (f) {
              var pr = f.properties || {};
              return normaliser(pr.name || "") === vNorm || normaliser(pr.city || "") === vNorm;
            }) || matchesPays[0];
          } else if (matchesPays.length) {
            chosen = matchesPays[0];
          }
          if (!chosen || !chosen.geometry || !chosen.geometry.coordinates) return null;
          var coords = chosen.geometry.coordinates;
          return { lat: coords[1], lon: coords[0] };
        });
    }

    function planifierGeocodage(paysNom, villeNom) {
      if (!geoMap || !paysNom) return;
      clearTimeout(geoTimer);
      geoTimer = setTimeout(function () {
        var lbl = (villeNom ? villeNom + ", " : "") + paysNom;
        if (geoStatusEl) {
          geoStatusEl.textContent = "Localisation en cours (" + lbl + ")…";
        }
        geocoderPhoton(paysNom, villeNom)
          .catch(function () { return null; })
          .then(function (pos) {
            if (pos) return pos;
            return geocoderOpenMeteo(paysNom, villeNom).catch(function () { return null; });
          })
          .then(function (pos) {
            if (pos) {
              majCarteMarqueur(pos.lat, pos.lon, lbl, villeNom ? 11 : 5);
              if (geoStatusEl) {
                geoStatusEl.textContent = lbl + " (" + parseFloat(pos.lat).toFixed(3) + ", " + parseFloat(pos.lon).toFixed(3) + ")";
              }
            } else if (geoStatusEl) {
              geoStatusEl.textContent = "Mode hors ligne ou position introuvable : validation locale active.";
            }
          });
      }, 350);
    }

    function reverseGeocodeBigDataCloud(lat, lon) {
      var url = "https://api.bigdatacloud.net/data/reverse-geocode-client?" + new URLSearchParams({
        latitude: String(lat),
        longitude: String(lon),
        localityLanguage: "fr",
      }).toString();

      return fetch(url, { headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          if (!data) return null;
          return {
            country: data.countryName || "",
            cities: [data.city, data.locality, data.principalSubdivision],
          };
        });
    }

    function reverseGeocodePhoton(lat, lon) {
      var url = "https://photon.komoot.io/reverse?" + new URLSearchParams({
        lat: String(lat),
        lon: String(lon),
        lang: "fr",
      }).toString();

      return fetch(url, { headers: { Accept: "application/json" } })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          var feat = data && data.features && data.features[0];
          var props = (feat && feat.properties) || {};
          return {
            country: props.country || "",
            cities: [props.city, props.town, props.village, props.municipality, props.county, props.state, props.name],
          };
        });
    }

    if (mapEl) {
      if (typeof window.L !== "undefined") {
        geoMap = window.L.map(mapEl, { scrollWheelZoom: false }).setView([34.0, 9.0], 5);

        // Tuiles gratuites sans clé API (Esri World Street Map + secours OpenStreetMap France)
        var tuilesPrincipales = window.L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
          attribution: "&copy; Esri &copy; OpenStreetMap",
          maxZoom: 18,
        }).addTo(geoMap);

        var tileErrors = 0;
        var secoursActive = false;
        tuilesPrincipales.on("tileerror", function () {
          tileErrors += 1;
          if (!secoursActive && tileErrors >= 3) {
            secoursActive = true;
            try { geoMap.removeLayer(tuilesPrincipales); } catch (_) {}
            window.L.tileLayer("https://{s}.tile.openstreetmap.fr/osmfr/{z}/{x}/{y}.png", {
              subdomains: "abc",
              attribution: "&copy; OpenStreetMap France",
              maxZoom: 19,
            }).addTo(geoMap);
          }
        });

        setTimeout(function () {
          if (geoMap) geoMap.invalidateSize();
        }, 500);

        geoMap.on("click", function (ev) {
          var lat = ev.latlng.lat;
          var lon = ev.latlng.lng;
          if (geoStatusEl) geoStatusEl.textContent = "Recherche de la ville aux coordonnées sélectionnées…";

          reverseGeocodeBigDataCloud(lat, lon)
            .catch(function () { return null; })
            .then(function (resBdc) {
              var pMatch = resBdc && resBdc.country ? trouverPaysDepuisGeo(resBdc.country) : null;
              var vMatch = pMatch ? extrairePremiereVilleGeo(pMatch, resBdc.cities) : null;
              if (pMatch && vMatch) {
                return { pMatch: pMatch, vMatch: vMatch };
              }
              return reverseGeocodePhoton(lat, lon)
                .catch(function () { return null; })
                .then(function (resPh) {
                  var pPh = resPh && resPh.country ? trouverPaysDepuisGeo(resPh.country) : null;
                  var finalPays = pMatch || pPh;
                  var finalVille = finalPays && resPh ? extrairePremiereVilleGeo(finalPays, resPh.cities) : null;
                  return { pMatch: finalPays, vMatch: vMatch || finalVille };
                });
            })
            .then(function (res) {
              var pMatch = res && res.pMatch;
              var vMatch = res && res.vMatch;
              if (pMatch && pays) {
                pays.value = pMatch;
                validerPays(false, true);
              }
              if (vMatch && ville) {
                ville.value = vMatch;
                validerVille(true);
                majCarteMarqueur(lat, lon, vMatch + ", " + pMatch, 11);
                if (geoStatusEl) geoStatusEl.textContent = vMatch + ", " + pMatch + " sélectionné depuis la carte.";
              } else if (pMatch) {
                if (ville) ville.value = "";
                majCarteMarqueur(lat, lon, pMatch, 6);
                if (geoStatusEl) {
                  geoStatusEl.textContent = "Pays « " + pMatch + " » détecté. Choisissez une ville reconnue dans la liste.";
                }
              } else if (geoStatusEl) {
                geoStatusEl.textContent = "Zone hors liste reconnue — sélectionnez un pays et une ville dans les listes.";
              }
            })
            .catch(function () {
              if (geoStatusEl) {
                geoStatusEl.textContent = "Géocodage inverse indisponible hors ligne.";
              }
            });
        });
      } else {
        if (geoStatusEl) geoStatusEl.textContent = "Carte indisponible hors ligne — repli local PAYS_VILLES_MONDE actif.";
        mapEl.innerHTML = '<div class="eq-geo-map-offline">Carte interactive disponible avec connexion réseau (validation locale active).</div>';
      }
    }

    // 1. Nom
    function validerNom() {
      if (!nom) return true;
      var v = nom.value.trim();
      if (!v) {
        setChampEtat(nom, false, "Le nom de l'équipe est obligatoire.");
        return false;
      }
      if (v.length < 2) {
        setChampEtat(nom, false, "Le nom doit contenir au moins 2 caractères.");
        return false;
      }
      setChampEtat(nom, true);
      return true;
    }
    if (nom) {
      nom.addEventListener("input", validerNom);
      nom.addEventListener("blur", validerNom);
    }

    // Niveau
    function validerNiveau() {
      if (!niveau) return true;
      if (!niveau.value) {
        setChampEtat(niveau, false, "Veuillez choisir un niveau.");
        return false;
      }
      setChampEtat(niveau, true);
      return true;
    }
    if (niveau) niveau.addEventListener("change", validerNiveau);

    // 2. Pays & Villes réels (API /equipes/api/villes/ + repli PAYS_VILLES_MONDE + carte Photon/Open-Meteo/BigDataCloud)
    function chargerVillesApi(paysTrouve, skipGeocode) {
      peuplerVillesDatalist(villesCache[paysTrouve] || paysVillesData[paysTrouve] || []);
      if (!apiVillesUrl || villesCache[paysTrouve]) return;
      fetch(apiVillesUrl + "?pays=" + encodeURIComponent(paysTrouve), {
        headers: { "X-Requested-With": "XMLHttpRequest" },
        credentials: "same-origin",
      })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          if (data && Array.isArray(data.villes) && data.villes.length > 0) {
            villesCache[paysTrouve] = data.villes;
            paysVillesData[paysTrouve] = data.villes;
            if (trouverPaysCanonique(pays ? pays.value.trim() : "") === paysTrouve) {
              peuplerVillesDatalist(data.villes);
              if (ville && ville.value.trim()) validerVille(skipGeocode === true);
            }
          }
        })
        .catch(function () {
          // Repli hors ligne silencieux sur window.PAYS_VILLES_DATA
        });
    }

    function validerPays(silencieux, skipGeocode) {
      if (!pays) return true;
      var pVal = pays.value.trim();
      if (!pVal) {
        if (!silencieux) setChampEtat(pays, false, "Le pays est obligatoire.");
        return false;
      }
      var paysTrouve = trouverPaysCanonique(pVal);

      if (!paysTrouve) {
        setChampEtat(pays, false, "Le pays « " + pVal + " » n'existe pas ou n'est pas reconnu dans le monde.");
        if (villesDatalist) villesDatalist.innerHTML = "";
        return false;
      }

      setChampEtat(pays, true);
      chargerVillesApi(paysTrouve, skipGeocode === true);

      if (ville && ville.value.trim()) {
        validerVille(skipGeocode === true);
      } else if (skipGeocode !== true) {
        planifierGeocodage(paysTrouve, "");
      }
      return true;
    }

    function validerVille(skipGeocode) {
      if (!ville) return true;
      var vVal = ville.value.trim();
      if (!vVal) {
        setChampEtat(ville, false, "La ville est obligatoire.");
        return false;
      }

      var pVal = pays ? pays.value.trim() : "";
      var paysTrouve = trouverPaysCanonique(pVal);

      if (!paysTrouve) {
        setChampEtat(ville, false, "Veuillez d'abord sélectionner un pays valide existant.");
        return false;
      }

      var villeCanon = trouverVilleCanonique(paysTrouve, vVal);
      if (!villeCanon) {
        setChampEtat(ville, false, "La ville « " + vVal + " » n'appartient pas au pays « " + paysTrouve + " » ou n'est pas reconnue.");
        return false;
      }

      setChampEtat(ville, true);
      if (skipGeocode !== true) {
        planifierGeocodage(paysTrouve, villeCanon);
      }
      return true;
    }

    if (pays) {
      pays.addEventListener("input", function () { validerPays(false); });
      pays.addEventListener("change", function () { validerPays(false); });
      if (pays.value.trim()) validerPays(true);
    }
    if (ville) {
      ville.addEventListener("input", function () { validerVille(false); });
      ville.addEventListener("change", function () { validerVille(false); });
    }

    // 3. Date de création
    function validerDateCreation() {
      if (!dateCreation) return true;
      var val = dateCreation.value;
      if (!val) {
        setChampEtat(dateCreation, false, "La date de création est obligatoire.");
        return false;
      }
      var d = parseDateYMD(val);
      if (!d) {
        setChampEtat(dateCreation, false, "Date de création invalide.");
        return false;
      }
      var aujourdhui = new Date();
      aujourdhui.setHours(23, 59, 59, 999);
      if (d > aujourdhui) {
        setChampEtat(dateCreation, false, "La date de création ne peut pas être dans le futur.");
        return false;
      }
      if (d.getFullYear() < 1850) {
        setChampEtat(dateCreation, false, "La date de création est trop ancienne (avant 1850).");
        return false;
      }
      setChampEtat(dateCreation, true);
      return true;
    }
    if (dateCreation) {
      dateCreation.addEventListener("input", validerDateCreation);
      dateCreation.addEventListener("change", validerDateCreation);
      dateCreation.addEventListener("blur", validerDateCreation);
    }

    // 4. Entraîneur (obligatoire)
    function validerEntraineur() {
      if (!entraineur) return true;
      if (!entraineur.value) {
        setChampEtat(entraineur, false, "L'entraîneur est obligatoire pour une équipe.");
        return false;
      }
      setChampEtat(entraineur, true);
      return true;
    }
    if (entraineur) entraineur.addEventListener("change", validerEntraineur);

    // 5. Président (obligatoire)
    function validerPresident() {
      if (!president) return true;
      if (!president.value) {
        setChampEtat(president, false, "Veuillez sélectionner un président pour l'équipe.");
        return false;
      }
      setChampEtat(president, true);
      return true;
    }
    if (president) president.addEventListener("change", validerPresident);

    // 6. Staff & Scouts (au moins 1 chacun)
    function validerDropdown(dd, message) {
      if (!dd) return true;
      var trigger = dd.querySelector(".eq-dropdown-trigger");
      var nb = dd.querySelectorAll("input[type='checkbox']:checked").length;
      if (nb < 1) {
        setChampEtat(trigger, false, message);
        return false;
      }
      setChampEtat(trigger, true);
      return true;
    }
    if (dropdownStaff) {
      dropdownStaff.addEventListener("dropdown:change", function () {
        validerDropdown(dropdownStaff, "Veuillez sélectionner au moins un membre du staff technique.");
      });
    }
    if (dropdownScouts) {
      dropdownScouts.addEventListener("dropdown:change", function () {
        validerDropdown(dropdownScouts, "Veuillez sélectionner au moins un scout.");
      });
    }

    // 7. Joueurs (au moins 11)
    function validerJoueurs() {
      if (!pickerJoueurs) return true;
      var minJ = parseInt(pickerJoueurs.dataset.minSelect || "11", 10) || 11;
      var nb = pickerJoueurs.querySelectorAll("input[type='checkbox']:checked").length;
      if (nb < minJ) {
        setChampEtat(
          pickerJoueurs,
          false,
          "Veuillez sélectionner au moins " + minJ + " joueurs pour l'équipe (" + nb + "/" + minJ + ")."
        );
        return false;
      }
      setChampEtat(pickerJoueurs, true);
      return true;
    }
    if (pickerJoueurs) {
      pickerJoueurs.addEventListener("multipicker:change", validerJoueurs);
    }

    // 8. Description et compteur
    function validerDescription() {
      if (!description) return true;
      var len = description.value.length;
      if (charCount) charCount.textContent = "(" + len + " / 500)";
      if (len > 500) {
        setChampEtat(description, false, "La description ne peut pas dépasser 500 caractères.");
        return false;
      }
      setChampEtat(description, true, "", len === 0);
      return true;
    }
    if (description) {
      description.addEventListener("input", validerDescription);
      validerDescription();
    }

    // 9. Logo obligatoire
    function validerLogo() {
      if (!logo) return true;
      var estCreation = preview && preview.dataset.creation === "true";
      var aFichier = logo.files && logo.files.length > 0;
      var aImageDeja = preview && preview.style.backgroundImage && preview.style.backgroundImage !== "none";
      if (estCreation && !aFichier) {
        setChampEtat(logo, false, "Le logo est obligatoire lors de la création d'une équipe.");
        return false;
      }
      if (!estCreation && !aFichier && !aImageDeja) {
        setChampEtat(logo, false, "Le logo de l'équipe est obligatoire.");
        return false;
      }
      setChampEtat(logo, true);
      return true;
    }

    var noChangeAlert = document.getElementById("eq-nochange-alert");
    var isEdition = form.dataset.mode === "editer";

    function lireValeursCochees(name) {
      return Array.prototype.slice.call(form.querySelectorAll("input[name='" + name + "']:checked"))
        .map(function (cb) { return String(cb.value); })
        .sort()
        .join(",");
    }

    function snapshotFormEquipe() {
      var supprEl = document.getElementById("id_supprimer_logo");
      var hasNewFile = Boolean(logo && logo.files && logo.files.length > 0);
      return JSON.stringify({
        nom: nom ? nom.value.trim() : "",
        niveau: niveau ? niveau.value : "",
        pays: pays ? pays.value.trim() : "",
        ville: ville ? ville.value.trim() : "",
        date_creation: dateCreation ? dateCreation.value : "",
        description: description ? description.value.trim() : "",
        president: president ? president.value : "",
        entraineur: entraineur ? entraineur.value : "",
        staff: lireValeursCochees("staff"),
        scouts: lireValeursCochees("scouts"),
        joueurs: lireValeursCochees("joueurs"),
        supprimer_logo: supprEl ? supprEl.value : "",
        nouveau_logo: hasNewFile
      });
    }

    var snapshotInitial = isEdition ? snapshotFormEquipe() : null;

    function masquerNoChange() {
      if (noChangeAlert) noChangeAlert.hidden = true;
    }

    if (isEdition) {
      form.addEventListener("input", masquerNoChange);
      form.addEventListener("change", masquerNoChange);
      form.addEventListener("dropdown:change", masquerNoChange);
      form.addEventListener("multipicker:change", masquerNoChange);
    }

    // Soumission du formulaire
    form.addEventListener("submit", function (e) {
      var v1 = validerNom();
      var v2 = validerNiveau();
      var v3 = validerPays(false, true);
      var v4 = validerVille(true);
      var v5 = validerDateCreation();
      var v6 = validerEntraineur();
      var v7 = validerPresident();
      var v8 = validerDropdown(dropdownStaff, "Veuillez sélectionner au moins un membre du staff technique.");
      var v9 = validerDropdown(dropdownScouts, "Veuillez sélectionner au moins un scout.");
      var v10 = validerJoueurs();
      var v11 = validerLogo();
      var v12 = validerDescription();

      if (!(v1 && v2 && v3 && v4 && v5 && v6 && v7 && v8 && v9 && v10 && v11 && v12)) {
        e.preventDefault();
        var premierInvalide = form.querySelector(".is-invalid");
        if (premierInvalide) {
          premierInvalide.scrollIntoView({ behavior: "smooth", block: "center" });
          if (typeof premierInvalide.focus === "function") premierInvalide.focus();
        }
        return;
      }

      if (isEdition && snapshotInitial && snapshotFormEquipe() === snapshotInitial) {
        e.preventDefault();
        if (noChangeAlert) {
          noChangeAlert.hidden = false;
          noChangeAlert.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    });
  }

  // ───────────── Validation réactive en direct : Présidents ─────────────
  function initValidationPresident() {
    var form = document.getElementById("president-form");
    if (!form) return;

    var nom = document.getElementById("id_nom");
    var prenom = document.getElementById("id_prenom");
    var email = document.getElementById("id_email");
    var indicatif = document.getElementById("id_indicatif");
    var telNum = document.getElementById("id_telephone_numero");
    var telCache = document.getElementById("id_telephone");
    var nationalite = document.getElementById("id_nationalite");
    var dateNaissance = document.getElementById("id_date_naissance");
    var dateDebut = document.getElementById("id_date_debut_presidence");
    var pwd1 = document.getElementById("id_password1");
    var pwd2 = document.getElementById("id_password2");
    var photo = document.getElementById("id_photo");
    var preview = document.getElementById("top-media-preview");

    var nationalitesSuggestions = window.NATIONALITES_DATA || [];
    var estCreation = preview && preview.dataset.creation === "true";
    var pwd2Touche = false;

    // 1. Nom & Prénom
    function validerIdentite(champ, libelle) {
      if (!champ) return true;
      var v = champ.value.trim();
      if (!v) {
        setChampEtat(champ, false, "Le " + libelle + " est obligatoire.");
        return false;
      }
      if (v.length < 2) {
        setChampEtat(champ, false, "Le " + libelle + " doit contenir au moins 2 caractères.");
        return false;
      }
      setChampEtat(champ, true);
      return true;
    }
    if (nom) {
      nom.addEventListener("input", function () { validerIdentite(nom, "nom"); });
      nom.addEventListener("blur", function () { validerIdentite(nom, "nom"); });
    }
    if (prenom) {
      prenom.addEventListener("input", function () { validerIdentite(prenom, "prénom"); });
      prenom.addEventListener("blur", function () { validerIdentite(prenom, "prénom"); });
    }

    // 2. E-mail
    function validerEmail() {
      if (!email) return true;
      var v = email.value.trim();
      if (!v) {
        setChampEtat(email, false, "L'adresse e-mail est obligatoire.");
        return false;
      }
      if (!v.match(/^[^\s@]+@[^\s@]+\.[^\s@]+$/)) {
        setChampEtat(email, false, "Veuillez saisir une adresse e-mail valide.");
        return false;
      }
      setChampEtat(email, true);
      return true;
    }
    if (email) {
      email.addEventListener("input", validerEmail);
      email.addEventListener("blur", validerEmail);
    }

    // 3. Téléphone (sélecteur indicatif avec triangle ▼ + numéro local)
    function syncEtValiderTelephone() {
      if (!telNum) return true;
      var code = indicatif ? (indicatif.value || "+216").trim() : "+216";
      var local = telNum.value.trim();

      if (!local) {
        if (telCache) telCache.value = "";
        setChampEtat(telNum, true, "", true);
        return true;
      }

      var propre = local.replace(/[\s().-]/g, "");
      var complet = propre;
      if (propre.indexOf("00") === 0) {
        complet = "+" + propre.slice(2);
      } else if (propre.charAt(0) !== "+") {
        complet = code + propre;
      }

      if (telCache) telCache.value = complet;

      if (!complet.match(/^\+\d{8,15}$/) || complet.length - code.length < 6) {
        setChampEtat(telNum, false, "Numéro invalide pour l'indicatif " + code + " (ex : 20 123 456).");
        return false;
      }
      setChampEtat(telNum, true);
      return true;
    }
    if (telNum) {
      telNum.addEventListener("input", syncEtValiderTelephone);
      telNum.addEventListener("blur", syncEtValiderTelephone);
    }
    if (indicatif) {
      indicatif.addEventListener("change", syncEtValiderTelephone);
    }

    // 4. Nationalité réelle du monde
    function validerNationalite() {
      if (!nationalite) return true;
      var v = nationalite.value.trim();
      if (!v) {
        setChampEtat(nationalite, false, "La nationalité est obligatoire.");
        return false;
      }
      var vNorm = normaliser(v);
      var trouve = false;
      for (var i = 0; i < nationalitesSuggestions.length; i++) {
        if (normaliser(nationalitesSuggestions[i]) === vNorm) {
          trouve = true;
          break;
        }
      }
      if (!trouve) {
        setChampEtat(nationalite, false, "La nationalité « " + v + " » n'existe pas ou ne correspond à aucun pays reconnu.");
        return false;
      }
      setChampEtat(nationalite, true);
      return true;
    }
    if (nationalite) {
      nationalite.addEventListener("input", validerNationalite);
      nationalite.addEventListener("change", validerNationalite);
      nationalite.addEventListener("blur", validerNationalite);
    }

    // 5. Date de naissance (contrainte >= 18 ans stricte)
    function validerDateNaissance(exigerNonVide) {
      if (!dateNaissance) return true;
      var val = dateNaissance.value;
      if (!val) {
        if (exigerNonVide) {
          setChampEtat(dateNaissance, false, "La date de naissance est obligatoire.");
          return false;
        }
        return true;
      }
      var d = parseDateYMD(val);
      if (!d) {
        setChampEtat(dateNaissance, false, "Date de naissance invalide.");
        return false;
      }
      var aujourdhui = new Date();
      aujourdhui.setHours(23, 59, 59, 999);
      if (d > aujourdhui) {
        setChampEtat(dateNaissance, false, "La date de naissance ne peut pas être dans le futur.");
        return false;
      }
      if (d.getFullYear() < 1900) {
        setChampEtat(dateNaissance, false, "La date de naissance est invalide (avant 1900).");
        return false;
      }
      var age = calculerAge(val);
      if (age === null || age < 18) {
        setChampEtat(dateNaissance, false, "Le président doit avoir au moins 18 ans (âge actuel : " + (age || 0) + " an" + (age > 1 ? "s" : "") + ").");
        return false;
      }
      setChampEtat(dateNaissance, true);
      if (dateDebut && dateDebut.value) validerDateDebut(false);
      return true;
    }
    if (dateNaissance) {
      dateNaissance.addEventListener("input", function () { validerDateNaissance(false); });
      dateNaissance.addEventListener("change", function () { validerDateNaissance(true); });
      dateNaissance.addEventListener("blur", function () { validerDateNaissance(true); });
    }

    // 6. Date de début de présidence
    function validerDateDebut(exigerNonVide) {
      if (!dateDebut) return true;
      var val = dateDebut.value;
      if (!val) {
        if (exigerNonVide) {
          setChampEtat(dateDebut, false, "La date de début de présidence est obligatoire.");
          return false;
        }
        return true;
      }
      var d = parseDateYMD(val);
      if (!d) {
        setChampEtat(dateDebut, false, "Date de début de présidence invalide.");
        return false;
      }
      var aujourdhui = new Date();
      aujourdhui.setHours(23, 59, 59, 999);
      if (d > aujourdhui) {
        setChampEtat(dateDebut, false, "La date de début de présidence ne peut pas être dans le futur.");
        return false;
      }
      if (dateNaissance && dateNaissance.value) {
        var ageAuDebut = calculerAge(dateNaissance.value, val);
        if (ageAuDebut !== null && ageAuDebut < 18) {
          setChampEtat(dateDebut, false, "Le président devait avoir au moins 18 ans au début de sa présidence.");
          return false;
        }
      }
      setChampEtat(dateDebut, true);
      return true;
    }
    if (dateDebut) {
      dateDebut.addEventListener("input", function () { validerDateDebut(false); });
      dateDebut.addEventListener("change", function () { validerDateDebut(true); });
      dateDebut.addEventListener("blur", function () { validerDateDebut(true); });
    }

    // 7. Photo obligatoire
    function validerPhoto() {
      if (!photo) return true;
      var aFichier = photo.files && photo.files.length > 0;
      var aImageDeja = preview && preview.style.backgroundImage && preview.style.backgroundImage !== "none";
      if (estCreation && !aFichier) {
        setChampEtat(photo, false, "La photo est obligatoire lors de la création d'un président.");
        return false;
      }
      if (!estCreation && !aFichier && !aImageDeja) {
        setChampEtat(photo, false, "La photo est obligatoire. Veuillez sélectionner une image.");
        return false;
      }
      setChampEtat(photo, true);
      return true;
    }

    // 8. Mots de passe : validation directe automatique sans faux messages
    function motDePasseValide(p) {
      return p.length >= 8 && /[A-Z]/.test(p) && /\d/.test(p) && /[^A-Za-z0-9\s]/.test(p);
    }

    function validerMotsDePasse(surSoumission) {
      if (!pwd1) return true;
      var p1 = pwd1.value;
      var p2 = pwd2 ? pwd2.value : "";
      var ok1 = true;
      var ok2 = true;

      if (estCreation && !p1) {
        if (surSoumission || p2.length > 0 || pwd2Touche) {
          setChampEtat(pwd1, false, "Le mot de passe est obligatoire.");
          ok1 = false;
        } else {
          setChampEtat(pwd1, true, "", true);
          ok1 = false;
        }
      } else if (p1) {
        if (!motDePasseValide(p1)) {
          setChampEtat(pwd1, false, "Requis : 8 caractères min, 1 majuscule, 1 chiffre, 1 caractère spécial.");
          ok1 = false;
        } else {
          setChampEtat(pwd1, true);
        }
      } else {
        setChampEtat(pwd1, true, "", true);
      }

      if (pwd2) {
        var doitValiderP2 = surSoumission || pwd2Touche || p2.length > 0;
        if (doitValiderP2) {
          if ((estCreation || p1.length > 0) && !p2) {
            setChampEtat(pwd2, false, "Veuillez confirmer le mot de passe.");
            ok2 = false;
          } else if (p1 !== p2) {
            setChampEtat(pwd2, false, "Les mots de passe ne correspondent pas.");
            ok2 = false;
          } else if (p1 && p1 === p2) {
            setChampEtat(pwd2, true);
          } else {
            setChampEtat(pwd2, true, "", true);
          }
        } else {
          setChampEtat(pwd2, true, "", true);
        }
      }

      return ok1 && ok2;
    }

    if (pwd1) {
      pwd1.addEventListener("input", function () { validerMotsDePasse(false); });
      pwd1.addEventListener("blur", function () {
        if (estCreation && !pwd1.value) {
          setChampEtat(pwd1, false, "Le mot de passe est obligatoire.");
        } else {
          validerMotsDePasse(false);
        }
      });
    }
    if (pwd2) {
      pwd2.addEventListener("input", function () {
        pwd2Touche = true;
        validerMotsDePasse(false);
      });
      pwd2.addEventListener("blur", function () {
        pwd2Touche = true;
        validerMotsDePasse(false);
      });
    }

    // Soumission du formulaire
    form.addEventListener("submit", function (e) {
      pwd2Touche = true;
      var v1 = validerIdentite(nom, "nom");
      var v2 = validerIdentite(prenom, "prénom");
      var v3 = validerEmail();
      var v4 = syncEtValiderTelephone();
      var v5 = validerNationalite();
      var v6 = validerDateNaissance(true);
      var v7 = validerDateDebut(true);
      var v8 = validerPhoto();
      var v9 = validerMotsDePasse(true);

      if (!(v1 && v2 && v3 && v4 && v5 && v6 && v7 && v8 && v9)) {
        e.preventDefault();
        var premierInvalide = form.querySelector(".is-invalid");
        if (premierInvalide) {
          premierInvalide.scrollIntoView({ behavior: "smooth", block: "center" });
          if (typeof premierInvalide.focus === "function") premierInvalide.focus();
        }
      }
    });

    // Boutons œil pour afficher / masquer les mots de passe
    document.querySelectorAll(".eye-btn[data-toggle]").forEach(function (btn) {
      var input = document.getElementById(btn.getAttribute("data-toggle"));
      if (!input) return;
      btn.addEventListener("click", function () {
        var cache = input.type === "password";
        input.type = cache ? "text" : "password";
        btn.style.color = cache ? "var(--coach-green)" : "var(--muted)";
      });
    });
  }

  // ───────────── Analyse IA Équipes (K-Means + Score /100 + Alertes + Modale + Web Push) ─────────────
  function echapperHtml(texte) {
    if (texte === null || texte === undefined) return "";
    return String(texte)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initAnalyseIA() {
    var btn = document.getElementById("btn-analyser-equipes");
    var panel = document.getElementById("eq-ia-panel");
    var loadingEl = document.getElementById("eq-ia-loading");
    var resultsEl = document.getElementById("eq-ia-results");
    var toolbar = document.getElementById("equipes-toolbar");
    var gridSection = document.getElementById("equipes-resultats");
    var fab = document.getElementById("eq-ia-alert-fab");
    var fabCount = document.getElementById("eq-ia-fab-count");
    var modal = document.getElementById("eq-alerte-modal");
    var pageContent = document.getElementById("eq-page-content");

    if (!btn || !panel || !resultsEl) return;

    var STORAGE_SNAP_KEY = "eq_ia_pending_alerte";
    var STORAGE_NOTIF_OFFSET_KEY = "eq_ia_notif_offset";
    var autoAlertes = btn.dataset.autoAlertes === "true";

    var toutesAlertesBrutes = [];
    var dernieresAlertes = [];
    var ongletPrioActif = "CRITIQUE";
    var doneAlertId = null;
    var doneAlertSnapshot = null;
    var unfixedAlertId = null;
    var swReg = null;

    // Enregistrer le Service Worker uniquement quand les alertes automatiques sont actives (Admin sur /equipes/)
    if (autoAlertes && "serviceWorker" in navigator && btn.dataset.swUrl) {
      try {
        navigator.serviceWorker.register(btn.dataset.swUrl, { scope: "/equipes/" })
          .then(function (reg) { swReg = reg; })
          .catch(function () {});
        if (navigator.serviceWorker.ready) {
          navigator.serviceWorker.ready
            .then(function (reg) { if (reg) swReg = reg; })
            .catch(function () {});
        }
        navigator.serviceWorker.addEventListener("message", function (ev) {
          if (ev.data && ev.data.type === "OPEN_ALERTE" && ev.data.data) {
            ouvrirModalAlertes(ev.data.data.priorite, ev.data.data.alerteId);
          }
        });
      } catch (_) {}
    }

    function viderSnapshot() {
      try {
        sessionStorage.removeItem(STORAGE_SNAP_KEY);
      } catch (_) {}
    }

    function lireSnapshot() {
      try {
        var raw = sessionStorage.getItem(STORAGE_SNAP_KEY);
        return raw ? JSON.parse(raw) : null;
      } catch (_) {
        return null;
      }
    }

    function sauverSnapshot(alerte) {
      try {
        sessionStorage.setItem(STORAGE_SNAP_KEY, JSON.stringify(alerte));
      } catch (_) {}
    }

    function synchroniserAlertesVisibles() {
      dernieresAlertes = toutesAlertesBrutes.slice();
      if (doneAlertId && !dernieresAlertes.some(function (a) { return a.id === doneAlertId; })) {
        if (doneAlertSnapshot && doneAlertSnapshot.id === doneAlertId) {
          dernieresAlertes = [doneAlertSnapshot].concat(dernieresAlertes);
        }
      }
      if (fabCount) {
        var nbSansDone = dernieresAlertes.filter(function (a) { return !(doneAlertId && a.id === doneAlertId); }).length;
        fabCount.textContent = doneAlertId ? nbSansDone : dernieresAlertes.length;
      }
    }

    function entrerModeIA() {
      if (toolbar) toolbar.hidden = true;
      if (gridSection) gridSection.hidden = true;
      panel.hidden = false;
    }

    function quitterModeIA() {
      panel.hidden = true;
      if (fab) fab.hidden = dernieresAlertes.length === 0;
      if (toolbar) toolbar.hidden = false;
      if (gridSection) gridSection.hidden = false;
      try {
        if (window.location.search.indexOf("ia=1") !== -1) {
          history.replaceState(null, "", window.location.pathname);
        }
      } catch (_) {}
    }

    function construireUrlRetour(alerte) {
      var prefix = panel && !panel.hidden ? "/equipes/?ia=1&" : "/equipes/?";
      return prefix + "alerte_tab=" + encodeURIComponent(alerte.priorite) + "&alerte_id=" + encodeURIComponent(alerte.id);
    }

    function renderAlertesDansModale(highlightId) {
      var listEl = document.getElementById("eq-alerte-modal-list");
      var critCountEl = document.getElementById("eq-tab-crit-count");
      var moyCountEl = document.getElementById("eq-tab-moy-count");
      var tabsWrap = document.getElementById("eq-ia-alert-tabs");
      if (!listEl) return;

      var critiques = dernieresAlertes.filter(function (a) { return a.priorite === "CRITIQUE"; });
      var moyennes = dernieresAlertes.filter(function (a) { return a.priorite === "MOYENNE"; });

      if (critCountEl) critCountEl.textContent = critiques.length;
      if (moyCountEl) moyCountEl.textContent = moyennes.length;

      if (tabsWrap) {
        tabsWrap.querySelectorAll("[data-prio-tab]").forEach(function (t) {
          t.classList.toggle("is-active", t.dataset.prioTab === ongletPrioActif);
        });
      }

      var filtrees = ongletPrioActif === "CRITIQUE" ? critiques : moyennes;
      if (!filtrees.length) {
        listEl.innerHTML =
          '<div style="padding: 28px 18px; text-align: center; background: var(--surface-2); border: 1px dashed var(--line-2); border-radius: 14px; color: var(--muted);">' +
            'Aucune alerte ' + (ongletPrioActif === "CRITIQUE" ? "critique (Sous-encadrée / Fragile)" : "moyenne (En progression)") + ' en attente.' +
          '</div>';
        return;
      }

      listEl.innerHTML = filtrees.map(function (a) {
        var isDone = Boolean(doneAlertId && a.id === doneAlertId);
        var isUnfixed = Boolean(!isDone && unfixedAlertId && a.id === unfixedAlertId);
        var cls = a.priorite === "CRITIQUE" ? "is-critique" : "is-moyenne";
        var isHi = highlightId && a.id === highlightId && !isUnfixed ? " is-highlighted" : "";
        var doneCls = isDone ? " is-done" : (isUnfixed ? " is-unfixed" : "");

        var recosHtml = (a.recommandations || []).map(function (r) {
          var scoreBadge = r.score !== null && r.score !== undefined
            ? '<span class="eq-alerte-reco-score">Score scouting ' + echapperHtml(r.score) + '%</span>'
            : "";
          return (
            '<li class="eq-alerte-reco-item">' +
              '<div class="eq-alerte-reco-top">' +
                '<span class="eq-alerte-reco-cat">' + echapperHtml(r.categorie) + '</span>' +
                scoreBadge +
              '</div>' +
              '<strong>' + echapperHtml(r.titre) + '</strong>' +
              '<p>' + echapperHtml(r.detail) + '</p>' +
            '</li>'
          );
        }).join("");

        var retourUrl = construireUrlRetour(a);
        var voirHref = (a.equipe_url || "#") + (a.equipe_url ? "?retour=" + encodeURIComponent(retourUrl) : "");

        var actionsHtml =
          '<div class="eq-alerte-item-actions">' +
            '<a href="' + echapperHtml(voirHref) + '" data-alerte-nav="' + echapperHtml(a.id) + '" class="btn btn-ghost" style="height: 36px; padding: 0 12px; font-size: 12.5px;">Voir l\'équipe</a>' +
          '</div>';

        var topCap = "";
        if (isDone) {
          topCap = '<div class="eq-alerte-frame-top is-done">Done ✓</div>';
        } else if (isUnfixed) {
          topCap = '<div class="eq-alerte-frame-top is-unfixed">Non corrigée · Modifiez l\'élément ciblé</div>';
        }

        return (
          '<div class="eq-alerte-slot' + doneCls + '">' +
            topCap +
            '<article class="eq-alerte-modal-item ' + cls + isHi + doneCls + '" id="alerte-item-' + echapperHtml(a.id) + '">' +
              '<div class="eq-alerte-modal-item-head">' +
                '<span class="eq-alerte-prio-pill ' + cls + '">' + echapperHtml(a.priorite_label) + '</span>' +
                '<span class="eq-alerte-equipe-tag">' + echapperHtml(a.equipe_nom) + '</span>' +
                '<span class="eq-cluster-pill is-' + echapperHtml(a.cluster_css || "progression") + '">' + echapperHtml(a.cluster_label || "") + '</span>' +
              '</div>' +
              '<h3 class="eq-alerte-item-title">' + echapperHtml(a.titre) + '</h3>' +
              '<p class="eq-alerte-modal-diag">' + echapperHtml(a.diagnostic) + '</p>' +
              '<div class="eq-alerte-recos-wrap">' +
                '<h4 class="eq-alerte-recos-heading">Recommandations prioritaires</h4>' +
                '<ul class="eq-alerte-recos-list">' + recosHtml + '</ul>' +
              '</div>' +
              actionsHtml +
            '</article>' +
          '</div>'
        );
      }).join("");

      if (highlightId) {
        var cibleEl = document.getElementById("alerte-item-" + highlightId);
        if (cibleEl) {
          cibleEl.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    }

    function ouvrirModalAlertes(priorite, highlightId) {
      if (!modal || !pageContent) return;
      synchroniserAlertesVisibles();
      var hasCrit = dernieresAlertes.some(function (a) { return a.priorite === "CRITIQUE"; });
      if (priorite === "CRITIQUE" || priorite === "MOYENNE") {
        ongletPrioActif = priorite;
      } else {
        ongletPrioActif = hasCrit ? "CRITIQUE" : "MOYENNE";
      }
      renderAlertesDansModale(highlightId || null);
      pageContent.classList.add("is-blurred");
      modal.hidden = false;
      document.body.style.overflow = "hidden";
    }

    function fermerModalAlerte() {
      if (!modal || !pageContent || modal.hidden) return;
      modal.hidden = true;
      pageContent.classList.remove("is-blurred");
      document.body.style.overflow = "";
      // Supprimer l'affichage temporaire Done / Non corrigée dès qu'on sort de la modale
      if (doneAlertId || unfixedAlertId) {
        doneAlertId = null;
        doneAlertSnapshot = null;
        unfixedAlertId = null;
        viderSnapshot();
        synchroniserAlertesVisibles();
        if (fab) fab.hidden = dernieresAlertes.length === 0;
      }
      try {
        if (window.location.search.indexOf("alerte_") !== -1 || window.location.search.indexOf("corrige") !== -1) {
          history.replaceState(null, "", panel && !panel.hidden ? "/equipes/?ia=1" : window.location.pathname);
        }
      } catch (_) {}
    }

    function afficherNotifDirecte(titre, body, al, slotIdx) {
      var targetUrl = construireUrlRetour(al);
      var slotTag = "eq-ia-notif-slot-" + (typeof slotIdx === "number" ? slotIdx : 0);
      var notifOpts = {
        body: body,
        tag: slotTag,
        renotify: true,
        data: { url: targetUrl, priorite: al.priorite, alerteId: al.id },
      };

      function viaSw() {
        if (!("serviceWorker" in navigator) || !navigator.serviceWorker.ready) return;
        navigator.serviceWorker.ready.then(function (reg) {
          if (reg && typeof reg.showNotification === "function") {
            reg.showNotification(titre, notifOpts).catch(function () {});
          }
        }).catch(function () {});
      }

      if (swReg && swReg.active && typeof swReg.showNotification === "function") {
        swReg.showNotification(titre, notifOpts).catch(function () {
          try {
            var nf = new Notification(titre, { body: body, tag: slotTag, renotify: true });
            nf.onclick = function () {
              try { window.focus(); } catch (_) {}
              ouvrirModalAlertes(al.priorite, al.id);
              nf.close();
            };
          } catch (_) {}
        });
        return;
      }

      try {
        var notif = new Notification(titre, { body: body, tag: slotTag, renotify: true });
        notif.onclick = function () {
          try { window.focus(); } catch (_) {}
          ouvrirModalAlertes(al.priorite, al.id);
          notif.close();
        };
      } catch (_) {
        viaSw();
      }
    }

    function prendreRotatif(liste, maxNb, storageKey) {
      if (!liste || !liste.length || maxNb <= 0) return [];
      var nb = Math.min(maxNb, liste.length);
      var offset = 0;
      try {
        offset = parseInt(sessionStorage.getItem(storageKey) || "0", 10) || 0;
      } catch (_) {}
      offset = ((offset % liste.length) + liste.length) % liste.length;
      var res = [];
      for (var i = 0; i < nb; i++) {
        res.push(liste[(offset + i) % liste.length]);
      }
      try {
        sessionStorage.setItem(storageKey, String((offset + nb) % liste.length));
      } catch (_) {}
      return res;
    }

    function choisirLotNotifications(alertes) {
      if (!alertes || !alertes.length) return [];
      var maxNotifs = 3;
      var fragiles = alertes.filter(function (a) {
        return a.priorite === "CRITIQUE" || a.cluster_css === "fragile";
      });
      var progressions = alertes.filter(function (a) {
        return a.priorite === "MOYENNE" || a.cluster_css === "progression";
      });

      var lotFragile = prendreRotatif(fragiles, 2, STORAGE_NOTIF_OFFSET_KEY + "_crit");
      var lotProg = prendreRotatif(progressions, 1, STORAGE_NOTIF_OFFSET_KEY + "_moy");
      var lot = lotFragile.concat(lotProg);

      // Si un groupe est insuffisant, compléter sans doublon jusqu'à 3 notifications maximum
      if (lot.length < Math.min(maxNotifs, alertes.length)) {
        var dejaIds = {};
        lot.forEach(function (x) { dejaIds[x.id] = true; });
        alertes.forEach(function (a) {
          if (lot.length < maxNotifs && !dejaIds[a.id]) {
            lot.push(a);
            dejaIds[a.id] = true;
          }
        });
      }
      return lot.slice(0, maxNotifs);
    }

    function declencherNotificationsPush(lot) {
      if (!("Notification" in window) || Notification.permission !== "granted") return;
      if (!lot || !lot.length) return;
      lot.slice(0, 3).forEach(function (al, idx) {
        var firstReco = al.recommandations && al.recommandations[0] ? " · Recommandation : " + al.recommandations[0].titre : "";
        var titre = "[" + al.priorite_label.toUpperCase() + "] " + al.equipe_nom + " — " + al.titre;
        var body = al.diagnostic + firstReco;
        setTimeout(function () {
          afficherNotifDirecte(titre, body, al, idx);
        }, idx * 350);
      });
    }

    function buildRowsHtml(liste, showCluster) {
      return (liste || []).map(function (eq) {
        var isTop1 = eq.rang === 1;
        var gapPill = isTop1
          ? '<span class="eq-gap-zero">Leader #1</span>'
          : '<span class="eq-gap-neg">-' + echapperHtml(eq.ecart_global) + ' pts</span>';
        var eqLogo = eq.logo_url
          ? '<span class="eq-team-mini-logo" style="background-color: #fff; background-image: url(\'' + echapperHtml(eq.logo_url) + '\');"></span>'
          : '<span class="eq-team-mini-logo">' + echapperHtml(eq.initiales) + '</span>';

        function cellPilier(val, max, ecart) {
          var gapStr = isTop1 ? "Réf." : (ecart > 0 ? "-" + ecart : "+" + Math.abs(ecart));
          return '<td class="eq-pillar-cell"><strong>' + val + '/' + max + '</strong><small>' + gapStr + '</small></td>';
        }

        var clusterCol = showCluster
          ? '<td><span class="eq-cluster-pill is-' + echapperHtml(eq.cluster_css) + '">' + echapperHtml(eq.cluster_label) + '</span></td>'
          : "";

        return (
          '<tr class="' + (isTop1 ? 'is-leader' : '') + '">' +
            '<td><span class="eq-rank-badge ' + (isTop1 ? 'is-top1' : '') + '">#' + eq.rang + '</span></td>' +
            '<td><a class="eq-team-cell" href="' + echapperHtml(eq.detail_url) + '">' + eqLogo + '<span>' + echapperHtml(eq.nom) + '</span></a></td>' +
            clusterCol +
            cellPilier(eq.piliers.encadrement, 25, eq.ecarts_piliers.encadrement) +
            cellPilier(eq.piliers.effectif, 25, eq.ecarts_piliers.effectif) +
            cellPilier(eq.piliers.performance, 30, eq.ecarts_piliers.performance) +
            cellPilier(eq.piliers.preparation, 20, eq.ecarts_piliers.preparation) +
            '<td><span class="eq-score-pill">' + echapperHtml(eq.score_global) + '<small>/100</small></span></td>' +
            '<td>' + gapPill + '</td>' +
          '</tr>'
        );
      }).join("");
    }

    function renderAnalyse(data) {
      toutesAlertesBrutes = autoAlertes ? (data.alertes || []) : [];
      synchroniserAlertesVisibles();

      if (!data.equipes_count || !data.meilleure_equipe) {
        if (fab) fab.hidden = true;
        resultsEl.innerHTML =
          '<div style="text-align: center; padding: 30px; color: var(--muted);">' +
            'Aucune équipe enregistrée à analyser pour le moment.' +
          '</div>';
        return;
      }

      if (fab) {
        fab.hidden = !autoAlertes;
      }

      var m = data.meilleure_equipe;
      var logoHtml = m.logo_url
        ? '<div class="eq-ia-leader-logo" style="background-image: url(\'' + echapperHtml(m.logo_url) + '\');"></div>'
        : '<div class="eq-ia-leader-logo">' + echapperHtml(m.initiales) + '</div>';

      var piliersSpecs = [
        { label: "Encadrement", val: m.piliers.encadrement, max: 25 },
        { label: "Effectif & santé", val: m.piliers.effectif, max: 25 },
        { label: "Performance en match", val: m.piliers.performance, max: 30 },
        { label: "Préparation & scouting", val: m.piliers.preparation, max: 20 }
      ];

      var barsHtml = piliersSpecs.map(function (p) {
        var pct = Math.max(0, Math.min(100, Math.round((p.val / p.max) * 100)));
        return (
          '<div class="eq-ia-pillar-row">' +
            '<div class="eq-ia-pillar-lbl"><span>' + p.label + '</span><strong>' + p.val + ' / ' + p.max + '</strong></div>' +
            '<div class="eq-ia-bar-track"><div class="eq-ia-bar-fill" style="width: ' + pct + '%;"></div></div>' +
          '</div>'
        );
      }).join("");

      var pointsHtml = (m.points_forts || []).map(function (pt) {
        return '<li>' + echapperHtml(pt) + '</li>';
      }).join("");

      // 1. Profils des équipes (sans scores)
      var clustersHtml = (data.clusters_resume || []).map(function (c) {
        var teamPills = (c.equipes || []).map(function (nomEq) {
          return '<span class="eq-cluster-team-pill">' + echapperHtml(nomEq) + '</span>';
        }).join("");
        return (
          '<div class="eq-cluster-card">' +
            '<div class="eq-cluster-card-top">' +
              '<span class="eq-cluster-pill is-' + echapperHtml(c.css) + '">' + echapperHtml(c.label) + '</span>' +
              '<span class="text-muted" style="font-size: 12px; font-weight: 700;">' + c.count + ' équipe' + (c.count > 1 ? 's' : '') + '</span>' +
            '</div>' +
            '<div class="eq-cluster-team-pills">' + (teamPills || '<span class="text-muted" style="font-size:12px;">Aucune équipe</span>') + '</div>' +
          '</div>'
        );
      }).join("");

      // 2. Classement & scores des équipes « Élite structurée »
      var eliteList = data.classement_elite || [];
      var eliteRowsHtml = buildRowsHtml(eliteList, false);

      // 3. Classifications & scores des autres équipes
      var autresList = data.classement_autres || [];
      var autresRowsHtml = buildRowsHtml(autresList, true);
      var autresSectionHtml = autresList.length
        ? '<div class="eq-ia-subhead" style="margin-top: 26px;">' +
            '<h3>3. Classifications &amp; scores des autres équipes</h3>' +
            '<span class="text-muted" style="font-size: 12.5px; font-weight: 600;">' + autresList.length + ' équipe(s) classée(s) avec leur score /100</span>' +
          '</div>' +
          '<div class="eq-ia-table-wrap">' +
            '<table class="eq-ia-table">' +
              '<thead><tr>' +
                '<th>Rang</th><th>Équipe</th><th>Classification</th>' +
                '<th>Encadr.</th><th>Effectif</th><th>Perf.</th><th>Prép.</th>' +
                '<th>Score</th><th>Écart</th>' +
              '</tr></thead>' +
              '<tbody>' + autresRowsHtml + '</tbody>' +
            '</table>' +
          '</div>'
        : "";

      resultsEl.innerHTML =
        '<div class="eq-ia-subhead" style="margin-top: 0;">' +
          '<h3>Profils des équipes</h3>' +
        '</div>' +
        '<div class="eq-ia-clusters">' + clustersHtml + '</div>' +

        '<div class="eq-ia-subhead">' +
          '<h3>2. Meilleure équipe parmi « Élite structurée » &amp; scores</h3>' +
          '<span class="text-muted" style="font-size: 12.5px; font-weight: 600;">' + eliteList.length + ' équipe(s) Élite structurée</span>' +
        '</div>' +
        '<div class="eq-ia-leader">' +
          '<div>' +
            '<span class="eq-ia-leader-badge">Meilleure Équipe #1</span>' +
            '<div class="eq-ia-leader-top">' +
              logoHtml +
              '<div>' +
                '<h3 class="eq-ia-leader-name">' + echapperHtml(m.nom) + '</h3>' +
                '<div class="eq-ia-leader-meta">' +
                  '<span>' + echapperHtml(m.ville) + (m.pays ? ' · ' + echapperHtml(m.pays) : '') + '</span>' +
                  '<span class="eq-cluster-pill is-' + echapperHtml(m.cluster_css) + '" style="background: rgba(255,255,255,.14); color: #fff; border-color: rgba(255,255,255,.28);">' + echapperHtml(m.cluster_label) + '</span>' +
                '</div>' +
              '</div>' +
            '</div>' +
            '<ul class="eq-ia-leader-points">' + pointsHtml + '</ul>' +
          '</div>' +
          '<div class="eq-ia-leader-score-box">' +
            '<div>' +
              '<div style="font-size: 11px; font-weight: 800; letter-spacing: 1px; text-transform: uppercase; color: rgba(255,255,255,.7);">Score global calculé</div>' +
              '<div class="eq-ia-big-score"><b>' + echapperHtml(m.score_global) + '</b><span>/ 100</span></div>' +
            '</div>' +
            '<div class="eq-ia-pillars-mini">' + barsHtml + '</div>' +
          '</div>' +
        '</div>' +

        '<div class="eq-ia-table-wrap">' +
          '<table class="eq-ia-table">' +
            '<thead><tr>' +
              '<th>Rang</th><th>Équipe (Élite structurée)</th>' +
              '<th>Encadr.</th><th>Effectif</th><th>Perf.</th><th>Prép.</th>' +
              '<th>Score</th><th>Écart</th>' +
            '</tr></thead>' +
            '<tbody>' + eliteRowsHtml + '</tbody>' +
          '</table>' +
        '</div>' +

        autresSectionHtml;
    }

    function lancerAnalyse(notifier, apresRendu) {
      var url = btn.dataset.analyseUrl;
      if (!url) return;

      entrerModeIA();
      if (loadingEl) loadingEl.hidden = false;
      resultsEl.innerHTML = "";
      if (fab) fab.hidden = true;
      btn.classList.add("is-loading");
      btn.disabled = true;
      var labelEl = btn.querySelector(".btn-ia-label");
      var originalLabel = labelEl ? labelEl.textContent : "";
      if (labelEl) labelEl.textContent = "Analyse IA en cours…";
      panel.scrollIntoView({ behavior: "smooth", block: "nearest" });

      var permPromise = notifier && ("Notification" in window && Notification.permission === "default")
        ? Notification.requestPermission().catch(function () { return "denied"; })
        : Promise.resolve(("Notification" in window) ? Notification.permission : "unsupported");

      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) throw new Error("Erreur HTTP " + r.status);
          return r.json();
        })
        .then(function (data) {
          if (loadingEl) loadingEl.hidden = true;
          renderAnalyse(data);
          if (typeof apresRendu === "function") apresRendu();
          if (notifier) {
            var lotNotifs = choisirLotNotifications(dernieresAlertes);
            return permPromise.then(function (perm) {
              if (perm === "granted") {
                declencherNotificationsPush(lotNotifs);
              }
            });
          }
        })
        .catch(function () {
          if (loadingEl) loadingEl.hidden = true;
          resultsEl.innerHTML =
            '<div style="padding: 18px; border-radius: 14px; background: rgba(244,63,94,.08); border: 1px solid rgba(244,63,94,.3); color: #be123c; font-weight: 600;">' +
              'Impossible de lancer l\'analyse IA pour le moment. Veuillez réessayer.' +
            '</div>';
        })
        .finally(function () {
          btn.classList.remove("is-loading");
          btn.disabled = false;
          if (labelEl && originalLabel) labelEl.textContent = originalLabel;
        });
    }

    function chargerAlertesAuto(notifier, apresRendu) {
      var url = btn.dataset.analyseUrl;
      if (!url) return;
      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) throw new Error("Erreur HTTP " + r.status);
          return r.json();
        })
        .then(function (data) {
          renderAnalyse(data);
          if (typeof apresRendu === "function") apresRendu();
          if (notifier && ("Notification" in window)) {
            if (Notification.permission === "granted") {
              declencherNotificationsPush(choisirLotNotifications(dernieresAlertes));
            } else if (Notification.permission === "default") {
              document.addEventListener("click", function onFirstNonAnalyseClick(e) {
                if (e.target && e.target.closest && e.target.closest("#btn-analyser-equipes")) return;
                document.removeEventListener("click", onFirstNonAnalyseClick);
                if (Notification.permission === "default") {
                  Notification.requestPermission().then(function (perm) {
                    if (perm === "granted") {
                      declencherNotificationsPush(choisirLotNotifications(dernieresAlertes));
                    }
                  }).catch(function () {});
                }
              });
            }
          }
        })
        .catch(function () {});
    }

    btn.addEventListener("click", function () {
      viderSnapshot();
      doneAlertId = null;
      doneAlertSnapshot = null;
      unfixedAlertId = null;
      lancerAnalyse(false);
    });

    if (fab) {
      fab.addEventListener("click", function () {
        ouvrirModalAlertes();
      });
    }

    document.addEventListener("click", function (e) {
      if (e.target.closest("[data-ia-hide]")) {
        quitterModeIA();
      }
    });

    if (modal) {
      modal.addEventListener("click", function (e) {
        var navLink = e.target.closest("[data-alerte-nav]");
        if (navLink) {
          var navId = navLink.dataset.alerteNav;
          var alObj = dernieresAlertes.find(function (x) { return x.id === navId; });
          if (alObj) sauverSnapshot(alObj);
          return;
        }
        var tabBtn = e.target.closest("[data-prio-tab]");
        if (tabBtn) {
          ongletPrioActif = tabBtn.dataset.prioTab || "CRITIQUE";
          renderAlertesDansModale(null);
          return;
        }
        if (e.target.closest("[data-alerte-close]") || e.target === modal) {
          fermerModalAlerte();
        }
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !modal.hidden) {
          fermerModalAlerte();
        }
      });
    }

    // Restauration ou chargement automatique des alertes dès l'entrée sur /equipes/
    var qsInit = new URLSearchParams(window.location.search);
    var alerteTab = qsInit.get("alerte_tab");
    var alerteId = qsInit.get("alerte_id");
    var corrigeId = qsInit.get("corrige");
    var nonCorrigeId = qsInit.get("non_corrige");
    if (corrigeId) {
      doneAlertId = corrigeId;
      doneAlertSnapshot = lireSnapshot();
      if (!alerteId) alerteId = corrigeId;
    } else if (nonCorrigeId) {
      unfixedAlertId = nonCorrigeId;
      if (!alerteId) alerteId = nonCorrigeId;
    }

    if (autoAlertes) {
      if (qsInit.get("ia") === "1") {
        lancerAnalyse(false, function () {
          if (alerteId || alerteTab) {
            ouvrirModalAlertes(alerteTab, alerteId);
          }
        });
      } else if (alerteId || alerteTab) {
        chargerAlertesAuto(false, function () {
          ouvrirModalAlertes(alerteTab, alerteId);
        });
      } else {
        chargerAlertesAuto(true);
      }
    } else if (qsInit.get("ia") === "1") {
      // Pour le rôle Président sur /equipes/ : analyse K-Means uniquement, aucune alerte ni notification
      lancerAnalyse(false);
    }
  }

  // ───────────── Alertes ciblées Président (bouton Alertes + max 3 notifications push sur son équipe uniquement) ─────────────
  function initPresidentAlertes() {
    var root = document.getElementById("eq-pres-alertes-root");
    if (!root) return;

    var analyseUrl = root.dataset.analyseUrl;
    var swUrl = root.dataset.swUrl;
    var maxNotifs = parseInt(root.dataset.maxNotifs || "3", 10) || 3;
    var allowedIds = (root.dataset.equipeIds || "")
      .split(",")
      .map(function (s) { return parseInt(s.trim(), 10); })
      .filter(function (n) { return !isNaN(n); });

    if (!analyseUrl || !allowedIds.length) return;

    var fab = document.getElementById("eq-ia-alert-fab");
    var fabCount = document.getElementById("eq-ia-fab-count");
    var btnOpen = document.getElementById("btn-open-pres-alertes");
    var modal = document.getElementById("eq-alerte-modal");
    var pageContent = document.getElementById("eq-page-content");

    var alertesPres = [];
    var ongletActif = "CRITIQUE";
    var swReg = null;

    if ("serviceWorker" in navigator && swUrl) {
      try {
        navigator.serviceWorker.register(swUrl, { scope: "/equipes/" })
          .then(function (reg) { swReg = reg; })
          .catch(function () {});
        navigator.serviceWorker.addEventListener("message", function (ev) {
          if (ev.data && ev.data.type === "OPEN_ALERTE" && ev.data.data) {
            ouvrirModal(ev.data.data.priorite);
          }
        });
      } catch (_) {}
    }

    function filtrerStrict(rawAlertes) {
      return (rawAlertes || []).filter(function (a) {
        return allowedIds.indexOf(Number(a.equipe_id)) !== -1;
      });
    }

    function renderModal() {
      var listEl = document.getElementById("eq-alerte-modal-list");
      var critCountEl = document.getElementById("eq-tab-crit-count");
      var moyCountEl = document.getElementById("eq-tab-moy-count");
      var tabsWrap = document.getElementById("eq-ia-alert-tabs");
      if (!listEl) return;

      var critiques = alertesPres.filter(function (a) { return a.priorite === "CRITIQUE"; });
      var moyennes = alertesPres.filter(function (a) { return a.priorite === "MOYENNE"; });

      if (critCountEl) critCountEl.textContent = critiques.length;
      if (moyCountEl) moyCountEl.textContent = moyennes.length;

      if (tabsWrap) {
        tabsWrap.querySelectorAll("[data-prio-tab]").forEach(function (t) {
          t.classList.toggle("is-active", t.dataset.prioTab === ongletActif);
        });
      }

      var filtrees = ongletActif === "CRITIQUE" ? critiques : moyennes;
      if (!filtrees.length) {
        listEl.innerHTML =
          '<div style="padding: 28px 18px; text-align: center; background: var(--surface-2); border: 1px dashed var(--line-2); border-radius: 14px; color: var(--muted);">' +
            'Aucune alerte ' + (ongletActif === "CRITIQUE" ? "critique" : "moyenne") + ' active sur votre équipe.' +
          '</div>';
        return;
      }

      listEl.innerHTML = filtrees.map(function (a) {
        var cls = a.priorite === "CRITIQUE" ? "is-critique" : "is-moyenne";
        var recosHtml = (a.recommandations || []).map(function (r) {
          var scoreBadge = r.score !== null && r.score !== undefined
            ? '<span class="eq-alerte-reco-score">Score scouting ' + echapperHtml(r.score) + '%</span>'
            : "";
          return (
            '<li class="eq-alerte-reco-item">' +
              '<div class="eq-alerte-reco-top">' +
                '<span class="eq-alerte-reco-cat">' + echapperHtml(r.categorie) + '</span>' +
                scoreBadge +
              '</div>' +
              '<strong>' + echapperHtml(r.titre) + '</strong>' +
              '<p>' + echapperHtml(r.detail) + '</p>' +
            '</li>'
          );
        }).join("");

        return (
          '<div class="eq-alerte-slot">' +
            '<article class="eq-alerte-modal-item ' + cls + '">' +
              '<div class="eq-alerte-modal-item-head">' +
                '<span class="eq-alerte-prio-pill ' + cls + '">' + echapperHtml(a.priorite_label) + '</span>' +
                '<span class="eq-alerte-equipe-tag">' + echapperHtml(a.equipe_nom) + '</span>' +
              '</div>' +
              '<h3 class="eq-alerte-item-title">' + echapperHtml(a.titre) + '</h3>' +
              '<p class="eq-alerte-modal-diag">' + echapperHtml(a.diagnostic) + '</p>' +
              '<div class="eq-alerte-recos-wrap">' +
                '<h4 class="eq-alerte-recos-heading">Recommandations</h4>' +
                '<ul class="eq-alerte-recos-list">' + recosHtml + '</ul>' +
              '</div>' +
            '</article>' +
          '</div>'
        );
      }).join("");
    }

    function ouvrirModal(prio) {
      if (!modal || !pageContent) return;
      var hasCrit = alertesPres.some(function (a) { return a.priorite === "CRITIQUE"; });
      ongletActif = (prio === "CRITIQUE" || prio === "MOYENNE") ? prio : (hasCrit ? "CRITIQUE" : "MOYENNE");
      renderModal();
      pageContent.classList.add("is-blurred");
      modal.hidden = false;
      document.body.style.overflow = "hidden";
    }

    function fermerModal() {
      if (!modal || !pageContent || modal.hidden) return;
      modal.hidden = true;
      pageContent.classList.remove("is-blurred");
      document.body.style.overflow = "";
    }

    function envoyerNotifsPres(lot) {
      if (!("Notification" in window) || Notification.permission !== "granted") return;
      var crits = (lot || []).filter(function (a) { return a.priorite === "CRITIQUE"; });
      var moys = (lot || []).filter(function (a) { return a.priorite !== "CRITIQUE"; });
      crits.concat(moys).slice(0, maxNotifs).forEach(function (al, idx) {
        var firstReco = al.recommandations && al.recommandations[0] ? " · " + al.recommandations[0].titre : "";
        var titre = "[" + al.priorite_label.toUpperCase() + "] " + al.equipe_nom + " — " + al.titre;
        var body = al.diagnostic + firstReco;
        var opts = {
          body: body,
          tag: "eq-pres-notif-" + idx,
          renotify: true,
          data: { url: window.location.pathname, priorite: al.priorite, alerteId: al.id },
        };
        setTimeout(function () {
          if (swReg && swReg.active && typeof swReg.showNotification === "function") {
            swReg.showNotification(titre, opts).catch(function () {});
          } else {
            try {
              var nf = new Notification(titre, opts);
              nf.onclick = function () {
                try { window.focus(); } catch (_) {}
                ouvrirModal(al.priorite);
                nf.close();
              };
            } catch (_) {}
          }
        }, idx * 350);
      });
    }

    if (fab) fab.addEventListener("click", function () { ouvrirModal(); });
    if (btnOpen) btnOpen.addEventListener("click", function () { ouvrirModal(); });

    if (modal) {
      modal.addEventListener("click", function (e) {
        var tabBtn = e.target.closest("[data-prio-tab]");
        if (tabBtn) {
          ongletActif = tabBtn.dataset.prioTab || "CRITIQUE";
          renderModal();
          return;
        }
        if (e.target.closest("[data-alerte-close]") || e.target === modal) {
          fermerModal();
        }
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && !modal.hidden) fermerModal();
      });
    }

    fetch(analyseUrl, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        alertesPres = filtrerStrict(data.alertes);
        if (fabCount) fabCount.textContent = alertesPres.length;
        if (fab) fab.hidden = alertesPres.length === 0;
        if (alertesPres.length && "Notification" in window) {
          if (Notification.permission === "granted") {
            envoyerNotifsPres(alertesPres);
          } else if (Notification.permission === "default") {
            document.addEventListener("click", function onPresFirstClick() {
              document.removeEventListener("click", onPresFirstClick);
              if (Notification.permission === "default") {
                Notification.requestPermission().then(function (perm) {
                  if (perm === "granted") envoyerNotifsPres(alertesPres);
                }).catch(function () {});
              }
            });
          }
        }
      })
      .catch(function () {});
  }

  // ───────────── Modèle ML Supervisé (Ridge + LeaveOneOut) : Meilleur Président de l'année ─────────────
  function initMeilleurPresident() {
    var btn = document.getElementById("btn-meilleur-president");
    var panel = document.getElementById("pres-ml-panel");
    var loadingEl = document.getElementById("pres-ml-loading");
    var resultsEl = document.getElementById("pres-ml-results");
    var toolbar = document.getElementById("presidents-toolbar");
    var gridSection = document.getElementById("presidents-resultats");
    var retourBtn = document.querySelector("[data-pres-ml-hide]");

    if (!btn || !panel || !resultsEl) return;

    function entrerModeML() {
      if (toolbar) toolbar.hidden = true;
      if (gridSection) gridSection.hidden = true;
      panel.hidden = false;
    }

    function quitterModeML() {
      panel.hidden = true;
      if (toolbar) toolbar.hidden = false;
      if (gridSection) gridSection.hidden = false;
    }

    if (retourBtn) {
      retourBtn.addEventListener("click", function (e) {
        if (!panel.hidden) {
          e.preventDefault();
          quitterModeML();
        }
      });
    }

    function renderML(data) {
      if (!data.presidents_count || !data.meilleur_president) {
        resultsEl.innerHTML =
          '<div style="text-align: center; padding: 30px; color: var(--muted);">' +
            'Aucun président enregistré à évaluer pour le moment.' +
          '</div>';
        return;
      }

      var m = data.meilleur_president;
      var ml = data.ml_info || {};
      var avatarHtml = m.photo_url
        ? '<div class="eq-ia-leader-logo" style="border-radius: 50%; background-image: url(\'' + echapperHtml(m.photo_url) + '\');"></div>'
        : '<div class="eq-ia-leader-logo" style="border-radius: 50%;">' + echapperHtml(m.initiales) + '</div>';

      var evo = Number(m.evolution || 0);
      var evoBadge = (evo >= 0 ? "+" : "") + evo + " pts";

      var pointsHtml = (m.points_forts || []).map(function (pt) {
        return '<li>' + echapperHtml(pt) + '</li>';
      }).join("");

      var f = m.features || {};
      var varsSpecs = [
        { label: "Encadrement", val: Math.round(f.taux_encadrement || 0), max: 100, unit: "%" },
        { label: "Disponibilité effectif", val: Math.round(f.taux_disponibilite || 0), max: 100, unit: "%" },
        { label: "Préparation & scouting", val: Math.round(f.taux_preparation || 0), max: 100, unit: "%" },
        { label: "Ancienneté", val: Math.round(f.anciennete_mois || 0), max: 120, unit: " mois" },
      ];
      var barsHtml = varsSpecs.map(function (v) {
        var pct = Math.max(0, Math.min(100, Math.round((v.val / v.max) * 100)));
        return (
          '<div class="eq-ia-pillar-row">' +
            '<div class="eq-ia-pillar-lbl"><span>' + v.label + '</span><strong>' + v.val + v.unit + '</strong></div>' +
            '<div class="eq-ia-bar-track"><div class="eq-ia-bar-fill" style="width: ' + pct + '%;"></div></div>' +
          '</div>'
        );
      }).join("");

      var rowsHtml = (data.classement || []).map(function (p) {
        var isTop1 = p.rang === 1;
        var pEvo = Number(p.evolution || 0);
        var evoCls = pEvo >= 0 ? "eq-gap-zero" : "eq-gap-neg";
        var evoStr = (pEvo >= 0 ? "+" : "") + pEvo + " pts";
        var miniAvatar = p.photo_url
          ? '<span class="eq-team-mini-logo" style="border-radius: 50%; background-image: url(\'' + echapperHtml(p.photo_url) + '\');"></span>'
          : '<span class="eq-team-mini-logo" style="border-radius: 50%;">' + echapperHtml(p.initiales) + '</span>';
        var eqTxt = p.equipes_noms && p.equipes_noms.length
          ? echapperHtml(p.equipes_noms.join(", "))
          : '<span class="text-muted">Aucune équipe</span>';

        return (
          '<tr class="' + (isTop1 ? "is-leader" : "") + '">' +
            '<td><span class="eq-rank-badge ' + (isTop1 ? "is-top1" : "") + '">#' + p.rang + '</span></td>' +
            '<td><a class="eq-team-cell" href="' + echapperHtml(p.detail_url) + '">' + miniAvatar + '<span>' + echapperHtml(p.nom_complet) + '</span></a></td>' +
            '<td>' + eqTxt + '</td>' +
            '<td><span class="eq-score-pill" style="background: rgba(15,23,42,.06); color: var(--text);">' + echapperHtml(p.score_actuel) + '<small>/100</small></span></td>' +
            '<td><span class="eq-score-pill">' + echapperHtml(p.score_predit) + '<small>/100</small></span></td>' +
            '<td><span class="' + evoCls + '">' + echapperHtml(evoStr) + '</span></td>' +
          '</tr>'
        );
      }).join("");

      var maeTxt = ml.mae !== null && ml.mae !== undefined ? ("MAE (LeaveOneOut) : " + ml.mae + " pts") : "Validation LeaveOneOut (< 2 présidents actifs)";

      resultsEl.innerHTML =
        '<div class="eq-ia-subhead" style="margin-top: 0;">' +
          '<h3>Meilleur président de l\'année</h3>' +
          '<span class="eq-cluster-pill is-elite">' + echapperHtml(maeTxt) + ' · ' + echapperHtml(ml.nb_variables || 5) + ' variables clés</span>' +
        '</div>' +

        '<div class="eq-ia-leader">' +
          '<div>' +
            '<span class="eq-ia-leader-badge">Meilleur Président #1</span>' +
            '<div class="eq-ia-leader-top">' +
              avatarHtml +
              '<div>' +
                '<h3 class="eq-ia-leader-name">' + echapperHtml(m.nom_complet) + '</h3>' +
                '<div class="eq-ia-leader-meta">' +
                  '<span>' + echapperHtml(m.nationalite) + ' · ' + echapperHtml(m.duree_presidence) + '</span>' +
                  '<span class="eq-cluster-pill" style="background: rgba(255,255,255,.14); color: #fff; border-color: rgba(255,255,255,.28);">' + echapperHtml(evoBadge) + ' projeté</span>' +
                '</div>' +
              '</div>' +
            '</div>' +
            '<ul class="eq-ia-leader-points">' + pointsHtml + '</ul>' +
          '</div>' +
          '<div class="eq-ia-leader-score-box">' +
            '<div>' +
              '<div style="font-size: 11px; font-weight: 800; letter-spacing: 1px; text-transform: uppercase; color: rgba(255,255,255,.7);">Score projeté (vs ' + echapperHtml(m.score_actuel) + '/100 actuel)</div>' +
              '<div class="eq-ia-big-score"><b>' + echapperHtml(m.score_predit) + '</b><span>/ 100</span></div>' +
            '</div>' +
            '<div class="eq-ia-pillars-mini">' + barsHtml + '</div>' +
          '</div>' +
        '</div>' +

        '<div class="eq-ia-subhead">' +
          '<h3>Classement supervisé des présidents (Score actuel vs Score prédit)</h3>' +
          '<span class="text-muted" style="font-size: 12.5px; font-weight: 600;">' + data.presidents_count + ' président(s) évalué(s)</span>' +
        '</div>' +
        '<div class="eq-ia-table-wrap">' +
          '<table class="eq-ia-table">' +
            '<thead><tr>' +
              '<th>Rang</th><th>Président</th><th>Équipe(s) dirigée(s)</th>' +
              '<th>Score actuel</th><th>Score prédit</th><th>Évolution</th>' +
            '</tr></thead>' +
            '<tbody>' + rowsHtml + '</tbody>' +
          '</table>' +
        '</div>';
    }

    btn.addEventListener("click", function () {
      var url = btn.dataset.mlUrl;
      if (!url) return;

      entrerModeML();
      if (loadingEl) loadingEl.hidden = false;
      resultsEl.innerHTML = "";
      btn.classList.add("is-loading");
      btn.disabled = true;
      var labelEl = btn.querySelector(".btn-ia-label");
      var originalLabel = labelEl ? labelEl.textContent : "";
      if (labelEl) labelEl.textContent = "Calcul ML en cours…";
      panel.scrollIntoView({ behavior: "smooth", block: "nearest" });

      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (data) {
          if (loadingEl) loadingEl.hidden = true;
          renderML(data);
        })
        .catch(function () {
          if (loadingEl) loadingEl.hidden = true;
          resultsEl.innerHTML =
            '<div style="padding: 18px; border-radius: 14px; background: rgba(244,63,94,.08); border: 1px solid rgba(244,63,94,.3); color: #be123c; font-weight: 600;">' +
              'Impossible de lancer le modèle de prédiction pour le moment. Veuillez réessayer.' +
            '</div>';
        })
        .finally(function () {
          btn.classList.remove("is-loading");
          btn.disabled = false;
          if (labelEl && originalLabel) labelEl.textContent = originalLabel;
        });
    });
  }

  // ───────────── Formulaire Corriger ciblé (aucune modification -> message rouge) ─────────────
  function initCorrigerForm() {
    var form = document.getElementById("eq-corriger-form");
    if (!form) return;
    var alertBox = document.getElementById("eq-nochange-alert");
    var pickerJoueurs = document.getElementById("picker-corriger-joueurs");

    function snapshotCorriger() {
      var entries = [];
      new FormData(form).forEach(function (val, key) {
        if (key !== "csrfmiddlewaretoken") {
          entries.push(key + "=" + String(val));
        }
      });
      entries.sort();
      return entries.join("&");
    }

    var initialSnap = snapshotCorriger();
    function masquer() {
      if (alertBox) alertBox.hidden = true;
    }

    form.addEventListener("input", masquer);
    form.addEventListener("change", masquer);
    form.addEventListener("dropdown:change", masquer);
    form.addEventListener("multipicker:change", masquer);

    form.addEventListener("submit", function (e) {
      var msgErreur = null;
      if (pickerJoueurs) {
        var exactNb = parseInt(pickerJoueurs.dataset.exactSelect || pickerJoueurs.dataset.maxSelect || "1", 10) || 1;
        var checkedNb = pickerJoueurs.querySelectorAll("input[type='radio']:checked, input[type='checkbox']:checked").length;
        if (checkedNb === 0) {
          msgErreur = exactNb === 1
            ? "Aucune modification détectée. Sélectionnez un remplaçant disponible ou cliquez sur Annuler."
            : "Aucune modification détectée. Sélectionnez exactement " + exactNb + " remplaçants disponibles ou cliquez sur Annuler.";
        } else if (checkedNb !== exactNb) {
          msgErreur = "Veuillez sélectionner exactement " + exactNb + " joueur(s) remplaçant(s) (même nombre que les indisponibles — actuellement " + checkedNb + "/" + exactNb + ").";
        }
      } else if (snapshotCorriger() === initialSnap) {
        msgErreur = "Aucune modification détectée. Modifiez l'élément ciblé avant de valider ou cliquez sur Annuler.";
      }

      if (msgErreur) {
        e.preventDefault();
        if (alertBox) {
          var spanMsg = alertBox.querySelector("span");
          if (spanMsg) spanMsg.textContent = msgErreur;
          alertBox.hidden = false;
          alertBox.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    });
  }

  // ───────────── Menu déroulant Export CSV (Excel) / PDF ─────────────
  function initExportDropdown() {
    var wraps = document.querySelectorAll("[data-export-dropdown]");
    if (!wraps.length) return;

    function fermerTous(sauf) {
      wraps.forEach(function (w) {
        if (w === sauf) return;
        w.classList.remove("is-open");
        var menu = w.querySelector(".pres-export-menu");
        var btn = w.querySelector("[data-export-toggle]");
        if (menu) menu.hidden = true;
        if (btn) btn.setAttribute("aria-expanded", "false");
      });
    }

    wraps.forEach(function (wrap) {
      var btn = wrap.querySelector("[data-export-toggle]");
      var menu = wrap.querySelector(".pres-export-menu");
      if (!btn || !menu) return;

      btn.addEventListener("click", function (e) {
        e.preventDefault();
        e.stopPropagation();
        var ouvrir = menu.hidden;
        fermerTous(wrap);
        menu.hidden = !ouvrir;
        wrap.classList.toggle("is-open", ouvrir);
        btn.setAttribute("aria-expanded", ouvrir ? "true" : "false");
      });

      menu.addEventListener("click", function () {
        fermerTous(null);
      });
    });

    document.addEventListener("click", function (e) {
      if (!e.target.closest("[data-export-dropdown]")) {
        fermerTous(null);
      }
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") fermerTous(null);
    });
  }

  // ───────────── Initialisation au chargement ─────────────
  document.addEventListener("DOMContentLoaded", function () {
    initDeleteModal();
    initRecherche();
    initExportDropdown();
    initAnalyseIA();
    initPresidentAlertes();
    initMeilleurPresident();
    initTopMediaUploader();
    initDropdownPickers();
    initMultiPickers();
    initValidationEquipe();
    initCorrigerForm();
    initValidationPresident();
  });
})();
