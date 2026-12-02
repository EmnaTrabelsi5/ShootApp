(() => {
  "use strict";

  const dataNode = document.getElementById("composition-data");
  if (!dataNode) return;

  const data = JSON.parse(dataNode.textContent);
  const state = data.etat || {};

  // Dispositifs avec postes tactiques précis (slot 1 = GB obligatoire)
  const FORMATIONS = {
    "4-3-3": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DD", cat: "DEF", x: 83, y: 72 },
      { slot: 3, role: "DCD", cat: "DEF", x: 62, y: 75 },
      { slot: 4, role: "DCG", cat: "DEF", x: 38, y: 75 },
      { slot: 5, role: "DG", cat: "DEF", x: 17, y: 72 },
      { slot: 6, role: "MDC", cat: "MIL", x: 50, y: 56 },
      { slot: 7, role: "MCD", cat: "MIL", x: 70, y: 44 },
      { slot: 8, role: "MCG", cat: "MIL", x: 30, y: 44 },
      { slot: 9, role: "AD", cat: "ATT", x: 82, y: 23 },
      { slot: 10, role: "BU", cat: "ATT", x: 50, y: 15 },
      { slot: 11, role: "AG", cat: "ATT", x: 18, y: 23 },
    ],
    "4-4-2": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DD", cat: "DEF", x: 83, y: 72 },
      { slot: 3, role: "DCD", cat: "DEF", x: 62, y: 75 },
      { slot: 4, role: "DCG", cat: "DEF", x: 38, y: 75 },
      { slot: 5, role: "DG", cat: "DEF", x: 17, y: 72 },
      { slot: 6, role: "MD", cat: "MIL", x: 84, y: 47 },
      { slot: 7, role: "MCD", cat: "MIL", x: 61, y: 50 },
      { slot: 8, role: "MCG", cat: "MIL", x: 39, y: 50 },
      { slot: 9, role: "MG", cat: "MIL", x: 16, y: 47 },
      { slot: 10, role: "BUD", cat: "ATT", x: 61, y: 19 },
      { slot: 11, role: "BUG", cat: "ATT", x: 39, y: 19 },
    ],
    "4-2-3-1": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DD", cat: "DEF", x: 83, y: 74 },
      { slot: 3, role: "DCD", cat: "DEF", x: 62, y: 76 },
      { slot: 4, role: "DCG", cat: "DEF", x: 38, y: 76 },
      { slot: 5, role: "DG", cat: "DEF", x: 17, y: 74 },
      { slot: 6, role: "MDCD", cat: "MIL", x: 62, y: 58 },
      { slot: 7, role: "MDCG", cat: "MIL", x: 38, y: 58 },
      { slot: 8, role: "MOD", cat: "MIL", x: 79, y: 37 },
      { slot: 9, role: "MOC", cat: "MIL", x: 50, y: 35 },
      { slot: 10, role: "MOG", cat: "MIL", x: 21, y: 37 },
      { slot: 11, role: "BU", cat: "ATT", x: 50, y: 16 },
    ],
    "3-5-2": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DCD", cat: "DEF", x: 71, y: 76 },
      { slot: 3, role: "DC", cat: "DEF", x: 50, y: 78 },
      { slot: 4, role: "DCG", cat: "DEF", x: 29, y: 76 },
      { slot: 5, role: "PISD", cat: "MIL", x: 86, y: 49 },
      { slot: 6, role: "MDC", cat: "MIL", x: 50, y: 60 },
      { slot: 7, role: "MCD", cat: "MIL", x: 66, y: 47 },
      { slot: 8, role: "MCG", cat: "MIL", x: 34, y: 47 },
      { slot: 9, role: "PISG", cat: "MIL", x: 14, y: 49 },
      { slot: 10, role: "BUD", cat: "ATT", x: 61, y: 19 },
      { slot: 11, role: "BUG", cat: "ATT", x: 39, y: 19 },
    ],
    "5-3-2": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DLD", cat: "DEF", x: 86, y: 71 },
      { slot: 3, role: "DCD", cat: "DEF", x: 68, y: 77 },
      { slot: 4, role: "DC", cat: "DEF", x: 50, y: 79 },
      { slot: 5, role: "DCG", cat: "DEF", x: 32, y: 77 },
      { slot: 6, role: "DLG", cat: "DEF", x: 14, y: 71 },
      { slot: 7, role: "MCD", cat: "MIL", x: 68, y: 49 },
      { slot: 8, role: "MC", cat: "MIL", x: 50, y: 52 },
      { slot: 9, role: "MCG", cat: "MIL", x: 32, y: 49 },
      { slot: 10, role: "BUD", cat: "ATT", x: 61, y: 19 },
      { slot: 11, role: "BUG", cat: "ATT", x: 39, y: 19 },
    ],
    "3-4-3": [
      { slot: 1, role: "GB", cat: "GB", x: 50, y: 89 },
      { slot: 2, role: "DCD", cat: "DEF", x: 71, y: 76 },
      { slot: 3, role: "DC", cat: "DEF", x: 50, y: 78 },
      { slot: 4, role: "DCG", cat: "DEF", x: 29, y: 76 },
      { slot: 5, role: "MD", cat: "MIL", x: 84, y: 49 },
      { slot: 6, role: "MCD", cat: "MIL", x: 60, y: 51 },
      { slot: 7, role: "MCG", cat: "MIL", x: 40, y: 51 },
      { slot: 8, role: "MG", cat: "MIL", x: 16, y: 49 },
      { slot: 9, role: "AD", cat: "ATT", x: 80, y: 22 },
      { slot: 10, role: "BU", cat: "ATT", x: 50, y: 15 },
      { slot: 11, role: "AG", cat: "ATT", x: 20, y: 22 },
    ],
  };

  const MAX_BENCH = data.nbRemplacants || 9;
  const playersById = new Map(data.joueurs.map((p) => [Number(p.id), p]));
  const availablePlayers = data.joueurs.filter((p) => p.statut === "DISPONIBLE");
  const availableIds = new Set(availablePlayers.map((p) => Number(p.id)));

  // État des 11 titulaires (Map slot 1..11 -> playerId) et du banc (tableau ordonné d'IDs)
  const starters = new Map();
  (state.titulaires || []).forEach((item) => {
    const pid = Number(item.joueur);
    if (availableIds.has(pid)) starters.set(Number(item.slot), pid);
  });

  let benchIds = [];
  (state.remplacants || []).forEach((item) => {
    const pid = Number(item.joueur);
    if (availableIds.has(pid) && !Array.from(starters.values()).includes(pid) && !benchIds.includes(pid)) {
      benchIds.push(pid);
    }
  });

  let activeSelection = null; // { source: 'pitch'|'roster'|'bench', slot?: number, playerId: number }
  let dragPayload = null;
  let pickerTargetSlot = null;
  let rosterFilterPos = "ALL";
  let rosterSearchText = "";
  let formationTimer = null;

  // DOM
  const pitchLayer = document.getElementById("pitch-slots-layer");
  const pitchHeaderLabel = document.getElementById("pitch-header-label");
  const benchEl = document.getElementById("composition-bench");
  const benchCountEl = document.getElementById("bench-count");
  const benchEmptyEl = document.getElementById("bench-empty");
  const titulairesCountEl = document.getElementById("titulaires-count");
  const rosterGrid = document.getElementById("vestiaire-cards");
  const rosterSearchInput = document.getElementById("roster-search");
  const rosterPosTabs = document.getElementById("roster-pos-tabs");
  const rosterAvailCount = document.getElementById("roster-avail-count");
  const formationSelect = document.getElementById("composition-formation");
  const formationPills = document.getElementById("formation-pills");
  const selectionBanner = document.getElementById("selection-banner");
  const selectionBannerText = document.getElementById("selection-banner-text");
  const btnCancelSelection = document.getElementById("btn-cancel-selection");
  const btnAutoFill = document.getElementById("btn-auto-fill");
  const btnClearPitch = document.getElementById("btn-clear-pitch");
  const saveButton = document.getElementById("composition-save");
  const saveButtonTop = document.getElementById("composition-save-top");
  const statusEl = document.getElementById("composition-status");
  const captainSelect = document.getElementById("composition-captain");
  const penaltySelect = document.getElementById("composition-penalty");
  const freeKickSelect = document.getElementById("composition-free-kick");

  // Modal FIFA Card Picker
  const pickerDialog = document.getElementById("fifa-picker-dialog");
  const pickerTitle = document.getElementById("fifa-picker-title");
  const pickerKicker = document.getElementById("fifa-picker-kicker");
  const pickerGrid = document.getElementById("fifa-picker-grid");
  const pickerSearch = document.getElementById("picker-search");
  const pickerClose = document.getElementById("fifa-picker-close");
  const pickerClearSlot = document.getElementById("picker-clear-slot");

  // Modal suppression existante
  const deleteForm = document.querySelector("[data-delete-composition]");
  const deleteDialog = document.getElementById("delete-composition-dialog");
  const confirmDeleteButton = deleteDialog?.querySelector("[data-confirm-delete]");
  const cancelDeleteButton = deleteDialog?.querySelector("[data-cancel-delete]");

  if (deleteForm && deleteDialog && confirmDeleteButton && cancelDeleteButton) {
    if (typeof deleteDialog.showModal === "function") {
      deleteForm.addEventListener("submit", (event) => {
        event.preventDefault();
        deleteDialog.showModal();
      });
      cancelDeleteButton.addEventListener("click", () => deleteDialog.close());
      confirmDeleteButton.addEventListener("click", () => {
        confirmDeleteButton.disabled = true;
        confirmDeleteButton.textContent = "Suppression en cours…";
        HTMLFormElement.prototype.submit.call(deleteForm);
      });
      deleteDialog.addEventListener("click", (event) => {
        if (event.target === deleteDialog) deleteDialog.close();
      });
    } else {
      deleteForm.addEventListener("submit", (event) => {
        if (!window.confirm("Supprimer définitivement cette composition ?")) event.preventDefault();
      });
    }
  }

  // ---------- Utilitaires ----------
  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function posteCss(player) {
    if (player.poste_css) return player.poste_css;
    return { GB: "gardien", DEF: "defense", MIL: "milieu", ATT: "attaque" }[player.poste] || "milieu";
  }

  function initiales(player) {
    if (player.initiales) return player.initiales;
    return `${(player.prenom || " ")[0]}${(player.nom || " ")[0]}`.trim().toUpperCase() || "JR";
  }

  function playerLabel(player) {
    return `${player.numero ? `#${player.numero} ` : ""}${player.prenom} ${player.nom}`.trim();
  }

  function shortCardName(player) {
    const nom = (player.nom || player.prenom || "Joueur").trim();
    return nom.length > 11 ? nom.slice(0, 11) + "." : nom;
  }

  function getFormationPositions() {
    return FORMATIONS[formationSelect.value] || FORMATIONS["4-3-3"];
  }

  function setStatus(message, type) {
    statusEl.textContent = message;
    statusEl.classList.toggle("is-error", type === "error");
    statusEl.classList.toggle("is-success", type === "success");
  }

  function starterSlotOfPlayer(playerId) {
    for (const [slot, pid] of starters.entries()) {
      if (Number(pid) === Number(playerId)) return slot;
    }
    return null;
  }

  function isSlotCompatible(slotPos, player) {
    if (!player) return false;
    if (slotPos.slot === 1) return player.poste === "GB";
    if (player.poste === "GB") return false; // Le gardien est réservé au poste 1
    if (slotPos.cat === player.poste) return true;
    if ((slotPos.role === "PISD" || slotPos.role === "PISG") && player.poste === "DEF") return true;
    return false;
  }

  // ---------- Actions sur les joueurs ----------
  function assignPlayerToSlot(slotNum, playerId) {
    const slot = Number(slotNum);
    const pid = Number(playerId);
    const player = playersById.get(pid);
    if (!player || player.statut !== "DISPONIBLE") {
      setStatus("Ce joueur n'est pas disponible pour le match.", "error");
      return false;
    }

    if (slot === 1 && player.poste !== "GB") {
      setStatus("Le poste n°1 dans les buts doit être tenu par un gardien (GB).", "error");
      return false;
    }
    if (slot !== 1 && player.poste === "GB") {
      setStatus("Un gardien ne peut être placé qu'au poste n°1 (GB).", "error");
      return false;
    }

    const previousInTarget = starters.get(slot) || null;
    const oldSlotOfIncoming = starterSlotOfPlayer(pid);

    if (oldSlotOfIncoming !== null) {
      if (oldSlotOfIncoming === slot) return true;
      if (previousInTarget !== null) {
        // Échange entre deux postes du terrain (en respectant règle GB)
        const prevPlayer = playersById.get(previousInTarget);
        if (oldSlotOfIncoming === 1 && prevPlayer?.poste !== "GB") {
          setStatus("Impossible d'échanger un joueur de champ avec le gardien.", "error");
          return false;
        }
        starters.set(oldSlotOfIncoming, previousInTarget);
      } else {
        starters.delete(oldSlotOfIncoming);
      }
    } else {
      // S'il était sur le banc, on l'en retire (et s'il remplace un titulaire, ce dernier va libérer sa place ou rester au vestiaire)
      benchIds = benchIds.filter((id) => id !== pid);
    }

    starters.set(slot, pid);
    activeSelection = null;
    setStatus(`${playerLabel(player)} placé en ${getFormationPositions()[slot - 1].role}.`, "");
    renderAll(slot);
    return true;
  }

  function removePlayerFromSlot(slotNum) {
    const slot = Number(slotNum);
    if (!starters.has(slot)) return;
    starters.delete(slot);
    activeSelection = null;
    renderAll();
  }

  function toggleBenchPlayer(playerId) {
    const pid = Number(playerId);
    const player = playersById.get(pid);
    if (!player || player.statut !== "DISPONIBLE") return;

    if (starterSlotOfPlayer(pid) !== null) {
      setStatus("Ce joueur est déjà titulaire sur le terrain.", "error");
      return;
    }

    if (benchIds.includes(pid)) {
      benchIds = benchIds.filter((id) => id !== pid);
    } else {
      if (benchIds.length >= MAX_BENCH) {
        setStatus(`Vous pouvez sélectionner au maximum ${MAX_BENCH} remplaçants.`, "error");
        return;
      }
      benchIds.push(pid);
    }
    activeSelection = null;
    renderAll();
  }

  function promoteBenchToPitch(playerId) {
    const pid = Number(playerId);
    const player = playersById.get(pid);
    if (!player) return;

    const positions = getFormationPositions();
    let target = positions.find((pos) => !starters.has(pos.slot) && isSlotCompatible(pos, player));
    if (!target && player.poste !== "GB") {
      target = positions.find((pos) => pos.slot !== 1 && !starters.has(pos.slot));
    }
    if (target) {
      assignPlayerToSlot(target.slot, pid);
    } else {
      activeSelection = { source: "bench", playerId: pid };
      renderAll();
    }
  }

  function quickPlaceFromRoster(playerId) {
    const pid = Number(playerId);
    const player = playersById.get(pid);
    if (!player || player.statut !== "DISPONIBLE") {
      setStatus("Ce joueur n'est pas disponible.", "error");
      return;
    }

    if (starterSlotOfPlayer(pid) !== null) {
      // Déjà titulaire : on sélectionne pour échange rapide
      activeSelection = { source: "pitch", slot: starterSlotOfPlayer(pid), playerId: pid };
      renderAll();
      return;
    }

    const positions = getFormationPositions();
    let openPos = positions.find((pos) => !starters.has(pos.slot) && isSlotCompatible(pos, player));
    if (!openPos && player.poste !== "GB") {
      openPos = positions.find((pos) => pos.slot !== 1 && !starters.has(pos.slot));
    }

    if (openPos) {
      assignPlayerToSlot(openPos.slot, pid);
    } else if (!benchIds.includes(pid) && benchIds.length < MAX_BENCH) {
      toggleBenchPlayer(pid);
      setStatus(`${playerLabel(player)} ajouté sur le banc des remplaçants.`, "");
    } else {
      activeSelection = { source: "roster", playerId: pid };
      renderAll();
    }
  }

  // ---------- Auto-11 FIFA & Vider ----------
  function autoFillEleven() {
    if (!availablePlayers.length) {
      setStatus("Aucun joueur disponible dans votre vestiaire.", "error");
      return;
    }
    const positions = getFormationPositions();
    const used = new Set();
    starters.clear();

    // Slot 1 : obligatoirement un GB
    const gk = availablePlayers.find((p) => p.poste === "GB");
    if (gk) {
      starters.set(1, gk.id);
      used.add(gk.id);
    }

    // Passe 1 : poste exact pour slots 2..11
    positions.slice(1).forEach((pos) => {
      const match = availablePlayers.find((p) => !used.has(p.id) && p.poste !== "GB" && isSlotCompatible(pos, p));
      if (match) {
        starters.set(pos.slot, match.id);
        used.add(match.id);
      }
    });

    // Passe 2 : compléter les trous restants (joueurs de champ)
    positions.slice(1).forEach((pos) => {
      if (!starters.has(pos.slot)) {
        const fallback = availablePlayers.find((p) => !used.has(p.id) && p.poste !== "GB");
        if (fallback) {
          starters.set(pos.slot, fallback.id);
          used.add(fallback.id);
        }
      }
    });

    // Remplaçants : le reste disponible jusqu'à 9
    benchIds = availablePlayers
      .filter((p) => !used.has(p.id))
      .slice(0, MAX_BENCH)
      .map((p) => p.id);

    // Rôles par défaut si absents
    const starterList = Array.from(starters.values());
    if (starterList.length) {
      if (!starterList.includes(Number(captainSelect.value))) {
        const cap = availablePlayers.find((p) => starterList.includes(p.id) && p.poste === "MIL")
          || availablePlayers.find((p) => starterList.includes(p.id) && p.poste === "DEF");
        if (cap) state.capitaine = cap.id;
      }
      if (!starterList.includes(Number(penaltySelect.value))) {
        const pen = availablePlayers.find((p) => starterList.includes(p.id) && p.poste === "ATT");
        if (pen) state.penalty = pen.id;
      }
      if (!starterList.includes(Number(freeKickSelect.value))) {
        const fk = availablePlayers.find((p) => starterList.includes(p.id) && p.poste === "MIL");
        if (fk) state.coup_franc = fk.id;
      }
    }

    activeSelection = null;
    renderAll();
    if (window.gsap) {
      gsap.from(".fut-card", {
        scale: 0.7,
        opacity: 0,
        duration: 0.36,
        stagger: 0.03,
        ease: "back.out(1.6)",
      });
    }
    setStatus("Onze FIFA généré automatiquement selon les postes du vestiaire.", "success");
  }

  function clearPitch() {
    starters.clear();
    activeSelection = null;
    renderAll();
    setStatus("Terrain vidé. Sélectionnez vos cartes pour composer le onze.", "");
  }

  // ---------- Rendu du Terrain FIFA ----------
  function renderPitch(popSlot = null) {
    const positions = getFormationPositions();
    const capId = Number(captainSelect.value || state.capitaine || 0);
    const penId = Number(penaltySelect.value || state.penalty || 0);
    const fkId = Number(freeKickSelect.value || state.coup_franc || 0);

    pitchLayer.innerHTML = "";
    if (pitchHeaderLabel) {
      pitchHeaderLabel.textContent = `${data.equipe} · ${formationSelect.value}`;
    }

    positions.forEach((pos) => {
      const slotEl = document.createElement("div");
      slotEl.className = "fut-slot";
      slotEl.dataset.slot = String(pos.slot);
      slotEl.style.left = `${pos.x}%`;
      slotEl.style.top = `${pos.y}%`;

      const playerId = starters.get(pos.slot);
      const player = playerId ? playersById.get(playerId) : null;
      const isSelected = activeSelection && activeSelection.source === "pitch" && Number(activeSelection.slot) === pos.slot;
      if (isSelected) slotEl.classList.add("is-selected");
      if (activeSelection && !player) slotEl.classList.add("is-target-hint");

      if (player) {
        const compat = isSlotCompatible(pos, player);
        const card = document.createElement("div");
        card.className = `fut-card pos-${posteCss(player)}`;
        card.draggable = true;

        const avatarHtml = player.photo_url
          ? `<img src="${escapeHtml(player.photo_url)}" alt="${escapeHtml(playerLabel(player))}">`
          : `<span>${escapeHtml(initiales(player))}</span>`;

        const rolesHtml = [
          capId === player.id ? `<span class="fut-pip is-cap" title="Capitaine">C</span>` : "",
          penId === player.id ? `<span class="fut-pip is-pen" title="Tireur de penalty">P</span>` : "",
          fkId === player.id ? `<span class="fut-pip is-fk" title="Tireur de coup franc">CF</span>` : "",
        ].join("");

        card.innerHTML = `
          ${rolesHtml ? `<div class="fut-roles">${rolesHtml}</div>` : ""}
          <button type="button" class="fut-remove" title="Retirer du terrain">×</button>
          <div class="fut-card-head">
            <span class="fut-num">${escapeHtml(player.numero ?? "-")}</span>
            <span class="fut-pos-badge ${compat ? "" : "is-mismatch"}" title="${compat ? "Poste adapté" : "Poste naturel : " + escapeHtml(player.poste)}">${escapeHtml(pos.role)}</span>
          </div>
          <div class="fut-avatar">${avatarHtml}</div>
          <div class="fut-name" title="${escapeHtml(playerLabel(player))}">${escapeHtml(shortCardName(player))}</div>
          <div class="fut-sub">${escapeHtml(player.poste)}${player.pied ? " · " + escapeHtml(player.pied) : ""}</div>
        `;

        card.querySelector(".fut-remove").addEventListener("click", (e) => {
          e.stopPropagation();
          removePlayerFromSlot(pos.slot);
        });

        card.addEventListener("dragstart", (e) => {
          dragPayload = { source: "pitch", slot: pos.slot, playerId: player.id };
          card.classList.add("is-dragging");
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", String(player.id));
        });

        card.addEventListener("dragend", () => {
          card.classList.remove("is-dragging");
          dragPayload = null;
          document.querySelectorAll(".is-drag-over").forEach((el) => el.classList.remove("is-drag-over"));
        });

        slotEl.appendChild(card);

        if (popSlot === pos.slot && window.gsap) {
          gsap.fromTo(card, { scale: 0.72, y: -12 }, { scale: 1, y: 0, duration: 0.34, ease: "back.out(1.8)" });
        }
      } else {
        const empty = document.createElement("div");
        empty.className = "fut-empty-card";
        empty.innerHTML = `
          <span class="fut-empty-plus">+</span>
          <span class="fut-empty-role">${escapeHtml(pos.role)}</span>
          <span class="fut-empty-cta">Choisir</span>
        `;
        slotEl.appendChild(empty);
      }

      // Drop target sur le slot
      slotEl.addEventListener("dragover", (e) => {
        e.preventDefault();
        slotEl.classList.add("is-drag-over");
      });
      slotEl.addEventListener("dragleave", () => {
        slotEl.classList.remove("is-drag-over");
      });
      slotEl.addEventListener("drop", (e) => {
        e.preventDefault();
        slotEl.classList.remove("is-drag-over");
        if (!dragPayload) return;
        assignPlayerToSlot(pos.slot, dragPayload.playerId);
      });

      // Clic sur le slot : soit exécuter une sélection en cours, soit ouvrir le sélecteur de carte FIFA
      slotEl.addEventListener("click", () => {
        if (activeSelection && activeSelection.playerId) {
          if (activeSelection.source === "pitch" && Number(activeSelection.slot) === pos.slot) {
            activeSelection = null;
            renderAll();
            return;
          }
          assignPlayerToSlot(pos.slot, activeSelection.playerId);
          return;
        }
        openCardPicker(pos);
      });

      pitchLayer.appendChild(slotEl);
    });
  }

  // ---------- Sélecteur Modal de Cartes FIFA ----------
  function renderPickerGrid() {
    if (!pickerTargetSlot) return;
    const pos = pickerTargetSlot;
    const q = (pickerSearch.value || "").trim().toLowerCase();
    const currentId = starters.get(pos.slot) || null;

    const candidates = data.joueurs.slice().sort((a, b) => {
      // Dispo -> Poste compatible -> Numéro
      const avA = a.statut === "DISPONIBLE" ? 0 : 1;
      const avB = b.statut === "DISPONIBLE" ? 0 : 1;
      if (avA !== avB) return avA - avB;
      const compA = isSlotCompatible(pos, a) ? 0 : 1;
      const compB = isSlotCompatible(pos, b) ? 0 : 1;
      if (compA !== compB) return compA - compB;
      return (a.numero || 99) - (b.numero || 99);
    });

    pickerGrid.innerHTML = "";
    let count = 0;

    candidates.forEach((player) => {
      // Pour slot 1 (GB), n'afficher que les gardiens en priorité/actifs ; pour les autres, bloquer GB
      const ruleBlocked = (pos.slot === 1 && player.poste !== "GB") || (pos.slot !== 1 && player.poste === "GB");
      if (ruleBlocked) return;

      if (q) {
        const hay = `${player.prenom} ${player.nom} ${player.numero || ""} ${player.poste_label}`.toLowerCase();
        if (!hay.includes(q)) return;
      }

      count += 1;
      const onSlot = starterSlotOfPlayer(player.id);
      const isHere = Number(currentId) === player.id;
      const isAvail = player.statut === "DISPONIBLE";
      const isBench = benchIds.includes(player.id);

      const card = buildVestiaireCardElement(player, {
        onSlot,
        isHere,
        isBench,
        isAvail,
        onClick: () => {
          if (!isAvail) return;
          if (assignPlayerToSlot(pos.slot, player.id)) {
            pickerDialog.close();
          }
        },
      });
      pickerGrid.appendChild(card);
    });

    if (count === 0) {
      pickerGrid.innerHTML = `<p class="roster-empty" style="grid-column:1/-1;text-align:center;padding:20px;">Aucun joueur correspondant pour ce poste.</p>`;
    }
  }

  function openCardPicker(pos) {
    pickerTargetSlot = pos;
    const currentId = starters.get(pos.slot);
    pickerKicker.textContent = `Poste ${pos.role} · Slot #${pos.slot}`;
    pickerTitle.textContent = currentId ? `Remplacer ${shortCardName(playersById.get(currentId))}` : `Sélectionner une carte (${pos.role})`;
    pickerClearSlot.hidden = !currentId;
    pickerSearch.value = "";
    renderPickerGrid();
    if (typeof pickerDialog.showModal === "function") {
      pickerDialog.showModal();
    }
  }

  if (pickerClose) pickerClose.addEventListener("click", () => pickerDialog.close());
  if (pickerSearch) pickerSearch.addEventListener("input", renderPickerGrid);
  if (pickerClearSlot) {
    pickerClearSlot.addEventListener("click", () => {
      if (pickerTargetSlot) removePlayerFromSlot(pickerTargetSlot.slot);
      pickerDialog.close();
    });
  }
  if (pickerDialog) {
    pickerDialog.addEventListener("click", (e) => {
      if (e.target === pickerDialog) pickerDialog.close();
    });
  }

  // ---------- Construction d'une carte Vestiaire FIFA ----------
  function buildVestiaireCardElement(player, opts = {}) {
    const { onSlot = null, isHere = false, isBench = false, isAvail = true, onClick = null } = opts;
    const card = document.createElement("div");
    const isSelected = activeSelection && Number(activeSelection.playerId) === player.id;

    card.className = `roster-fut-card pos-${posteCss(player)} ${onSlot ? "is-on-pitch" : ""} ${!isAvail ? "is-unavailable" : ""} ${isSelected ? "is-selected" : ""}`;
    card.draggable = isAvail;

    const avatarHtml = player.photo_url
      ? `<img src="${escapeHtml(player.photo_url)}" alt="${escapeHtml(playerLabel(player))}">`
      : `<span>${escapeHtml(initiales(player))}</span>`;

    let tagHtml = `<span class="rfc-tag">Disponible</span>`;
    if (!isAvail) tagHtml = `<span class="rfc-tag is-out">${escapeHtml(player.statut_label)}</span>`;
    else if (isHere) tagHtml = `<span class="rfc-tag is-pitch">Poste actuel</span>`;
    else if (onSlot) {
      const slotRole = getFormationPositions()[onSlot - 1]?.role || `#${onSlot}`;
      tagHtml = `<span class="rfc-tag is-pitch">Titulaire · ${escapeHtml(slotRole)}</span>`;
    } else if (isBench) {
      tagHtml = `<span class="rfc-tag is-bench">Sur le banc</span>`;
    }

    card.innerHTML = `
      <div class="rfc-top">
        <span class="rfc-num">${escapeHtml(player.numero ?? "-")}</span>
        <span class="rfc-pos">${escapeHtml(player.poste)}</span>
      </div>
      <div class="rfc-av">${avatarHtml}</div>
      <div class="rfc-name" title="${escapeHtml(playerLabel(player))}">${escapeHtml(shortCardName(player))}</div>
      <div class="rfc-meta">${escapeHtml(player.poste_label)}${player.pied ? " · " + escapeHtml(player.pied) : ""}</div>
      ${tagHtml}
    `;

    if (isAvail) {
      card.addEventListener("dragstart", (e) => {
        dragPayload = { source: "roster", playerId: player.id };
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", String(player.id));
      });
      card.addEventListener("dragend", () => {
        dragPayload = null;
        document.querySelectorAll(".is-drag-over").forEach((el) => el.classList.remove("is-drag-over"));
      });
    }

    card.addEventListener("click", () => {
      if (!isAvail) return;
      if (onClick) onClick();
      else quickPlaceFromRoster(player.id);
    });

    return card;
  }

  // ---------- Rendu Vestiaire & Banc ----------
  function renderVestiaire() {
    rosterGrid.innerHTML = "";
    const q = rosterSearchText.trim().toLowerCase();
    const filtered = data.joueurs.filter((player) => {
      if (rosterFilterPos !== "ALL" && player.poste !== rosterFilterPos) return false;
      if (q) {
        const hay = `${player.prenom} ${player.nom} ${player.numero || ""} ${player.poste_label}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    rosterAvailCount.textContent = `${availablePlayers.length} prêts`;

    if (!filtered.length) {
      rosterGrid.innerHTML = `<p class="roster-empty" style="grid-column:1/-1;text-align:center;padding:18px;">Aucun joueur ne correspond à cette recherche.</p>`;
      return;
    }

    filtered.forEach((player) => {
      const onSlot = starterSlotOfPlayer(player.id);
      const isBench = benchIds.includes(player.id);
      const isAvail = player.statut === "DISPONIBLE";
      rosterGrid.appendChild(
        buildVestiaireCardElement(player, { onSlot, isBench, isAvail })
      );
    });
  }

  function renderBench() {
    const starterSet = new Set(Array.from(starters.values()));
    benchIds = benchIds.filter((id) => !starterSet.has(id) && availableIds.has(id));

    benchEl.replaceChildren();
    const candidates = availablePlayers.filter((p) => !starterSet.has(p.id));

    benchCountEl.textContent = `${benchIds.length} / ${MAX_BENCH} sélectionnés`;
    benchEmptyEl.hidden = candidates.length > 0;

    // Afficher d'abord les remplaçants choisis, puis les autres disponibles cliquables
    const ordered = [
      ...benchIds.map((id) => playersById.get(id)).filter(Boolean),
      ...candidates.filter((p) => !benchIds.includes(p.id)),
    ];

    ordered.forEach((player) => {
      const isSelected = benchIds.includes(player.id);
      const card = document.createElement("div");
      card.className = `bench-card pos-${posteCss(player)} ${isSelected ? "is-selected" : ""}`;
      card.draggable = true;

      const avatarHtml = player.photo_url
        ? `<img src="${escapeHtml(player.photo_url)}" alt="${escapeHtml(playerLabel(player))}">`
        : `<span>${escapeHtml(initiales(player))}</span>`;

      card.innerHTML = `
        <div class="bench-av">${avatarHtml}</div>
        <div class="bench-info">
          <div class="bench-name">${escapeHtml(playerLabel(player))}</div>
          <div class="bench-meta">${escapeHtml(player.poste_label)}${isSelected ? " · Remplaçant" : " · Cliquez pour ajouter"}</div>
        </div>
        ${isSelected ? `<button type="button" class="bench-action" data-promote title="Titulariser sur le terrain">↑</button>` : ""}
      `;

      const promoteBtn = card.querySelector("[data-promote]");
      if (promoteBtn) {
        promoteBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          promoteBenchToPitch(player.id);
        });
      }

      card.addEventListener("dragstart", (e) => {
        dragPayload = { source: "bench", playerId: player.id };
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", String(player.id));
      });
      card.addEventListener("dragend", () => {
        dragPayload = null;
      });

      card.addEventListener("click", () => toggleBenchPlayer(player.id));
      benchEl.appendChild(card);
    });
  }

  // Drop sur le banc
  benchEl.addEventListener("dragover", (e) => {
    e.preventDefault();
    benchEl.classList.add("is-drag-over");
  });
  benchEl.addEventListener("dragleave", () => {
    benchEl.classList.remove("is-drag-over");
  });
  benchEl.addEventListener("drop", (e) => {
    e.preventDefault();
    benchEl.classList.remove("is-drag-over");
    if (!dragPayload) return;
    const pid = Number(dragPayload.playerId);
    const oldSlot = starterSlotOfPlayer(pid);
    if (oldSlot !== null) starters.delete(oldSlot);
    if (!benchIds.includes(pid) && benchIds.length < MAX_BENCH) {
      benchIds.push(pid);
    }
    renderAll();
  });

  // ---------- Rôles & Compteurs ----------
  function updateRolesAndCounters() {
    const count = starters.size;
    titulairesCountEl.textContent = `${count} / 11 titulaires`;
    titulairesCountEl.className = `composition-count ${count === 11 ? "is-ready" : "is-pending"}`;

    const starterPlayers = Array.from(starters.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([, pid]) => playersById.get(pid))
      .filter(Boolean);

    const syncRoleSelect = (select, fallbackId) => {
      const prev = select.value;
      select.replaceChildren(new Option("À désigner", ""));
      const optionValues = new Set();
      starterPlayers.forEach((p) => {
        optionValues.add(String(p.id));
        select.add(new Option(playerLabel(p), p.id));
      });
      const desired = prev && optionValues.has(prev)
        ? prev
        : (fallbackId && optionValues.has(String(fallbackId)) ? String(fallbackId) : "");
      select.value = desired;
    };

    syncRoleSelect(captainSelect, state.capitaine);
    syncRoleSelect(penaltySelect, state.penalty);
    syncRoleSelect(freeKickSelect, state.coup_franc);

    // Bannière de sélection
    if (activeSelection && activeSelection.playerId) {
      const p = playersById.get(Number(activeSelection.playerId));
      selectionBanner.hidden = false;
      selectionBannerText.innerHTML = `Carte sélectionnée : <strong>${escapeHtml(playerLabel(p))}</strong> — cliquez sur un poste du terrain pour le placer ou l'échanger.`;
    } else {
      selectionBanner.hidden = true;
    }
  }

  function renderAll(popSlot = null) {
    renderPitch(popSlot);
    renderBench();
    renderVestiaire();
    updateRolesAndCounters();
  }

  // ---------- Changement de dispositif animé (GSAP) ----------
  function changeFormation(newFormation) {
    if (!FORMATIONS[newFormation]) return;
    formationSelect.value = newFormation;
    document.querySelectorAll(".formation-pill").forEach((pill) => {
      pill.classList.toggle("is-active", pill.dataset.formation === newFormation);
    });

    const slots = pitchLayer.querySelectorAll(".fut-slot");
    const positions = getFormationPositions();

    if (slots.length === 11 && window.gsap) {
      if (formationTimer) clearTimeout(formationTimer);
      positions.forEach((pos) => {
        const el = pitchLayer.querySelector(`.fut-slot[data-slot="${pos.slot}"]`);
        if (el) {
          gsap.to(el, { left: `${pos.x}%`, top: `${pos.y}%`, duration: 0.48, ease: "power3.out" });
        }
      });
      formationTimer = setTimeout(() => {
        formationTimer = null;
        renderPitch(null);
      }, 490);
      if (pitchHeaderLabel) pitchHeaderLabel.textContent = `${data.equipe} · ${newFormation}`;
    } else {
      renderAll();
    }
  }

  formationSelect.addEventListener("change", () => changeFormation(formationSelect.value));
  formationPills.addEventListener("click", (e) => {
    const pill = e.target.closest(".formation-pill");
    if (pill) changeFormation(pill.dataset.formation);
  });

  // Filtres vestiaire
  rosterPosTabs.addEventListener("click", (e) => {
    const tab = e.target.closest(".pos-tab");
    if (!tab) return;
    rosterFilterPos = tab.dataset.pos;
    rosterPosTabs.querySelectorAll(".pos-tab").forEach((t) => t.classList.toggle("is-active", t === tab));
    renderVestiaire();
  });
  rosterSearchInput.addEventListener("input", () => {
    rosterSearchText = rosterSearchInput.value;
    renderVestiaire();
  });

  // Synchroniser badges C / P / CF sur le terrain lors d'un changement de rôle
  [captainSelect, penaltySelect, freeKickSelect].forEach((sel) => {
    sel.addEventListener("change", () => {
      state.capitaine = captainSelect.value ? Number(captainSelect.value) : null;
      state.penalty = penaltySelect.value ? Number(penaltySelect.value) : null;
      state.coup_franc = freeKickSelect.value ? Number(freeKickSelect.value) : null;
      renderPitch(null);
    });
  });

  btnAutoFill.addEventListener("click", autoFillEleven);
  btnClearPitch.addEventListener("click", clearPitch);
  btnCancelSelection.addEventListener("click", () => {
    activeSelection = null;
    renderAll();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && activeSelection) {
      activeSelection = null;
      renderAll();
    }
  });

  // ---------- Enregistrement AJAX ----------
  async function saveComposition() {
    const positions = getFormationPositions();
    const titulaires = [];

    positions.forEach((pos) => {
      const pid = starters.get(pos.slot);
      if (pid) {
        titulaires.push({
          slot_index: pos.slot,
          joueur_id: pid,
          poste_tactique: pos.slot === 1 ? "GB" : pos.role,
          x: pos.x,
          y: pos.y,
        });
      }
    });

    if (titulaires.length !== 11) {
      setStatus("Sélectionnez exactement 11 titulaires sur le terrain (dont 1 gardien en poste n°1).", "error");
      return;
    }

    const gk = playersById.get(starters.get(1));
    if (!gk || gk.poste !== "GB") {
      setStatus("Le poste n°1 doit être occupé par un gardien (GB).", "error");
      return;
    }

    const remplaçants = benchIds.slice(0, MAX_BENCH).map((pid, index) => ({
      joueur_id: pid,
      slot_index: index + 1,
    }));

    const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
    const payload = {
      id: state.id || null,
      nom: document.getElementById("composition-name").value,
      dispositif: formationSelect.value,
      match_id: document.getElementById("composition-match").value || null,
      capitaine_id: captainSelect.value || null,
      penalty_id: penaltySelect.value || null,
      coup_franc_id: freeKickSelect.value || null,
      notes: document.getElementById("composition-notes").value,
      titulaires,
      remplacants: remplaçants,
    };

    saveButton.disabled = true;
    if (saveButtonTop) saveButtonTop.disabled = true;
    setStatus("Enregistrement en cours…");

    try {
      const response = await fetch(data.urlSauvegarde, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok || !result.ok) {
        setStatus(result.erreurs?.join(" ") || "L’enregistrement a échoué. Réessayez.", "error");
        return;
      }
      state.id = result.id;
      setStatus(`${result.message} · Mise à jour à ${result.maj}.`, "success");
      window.history.replaceState({}, "", result.url);
      window.setTimeout(() => window.location.reload(), 650);
    } catch (error) {
      setStatus("Impossible de joindre le serveur. Vérifiez votre connexion et réessayez.", "error");
    } finally {
      saveButton.disabled = false;
      if (saveButtonTop) saveButtonTop.disabled = false;
    }
  }

  saveButton.addEventListener("click", saveComposition);
  if (saveButtonTop) saveButtonTop.addEventListener("click", saveComposition);

  // Premier rendu
  renderAll();
})();
