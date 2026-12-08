(function () {
  var board = document.querySelector("[data-recruitment-board]");
  var dock = document.querySelector("[data-compare-dock]");
  if (!board || !dock) return;

  var status = dock.querySelector("[data-compare-status]");
  var compareButton = dock.querySelector("[data-compare-run]");
  var clearButton = dock.querySelector("[data-compare-clear]");
  var results = dock.querySelector("[data-compare-results]");
  var selected = new Map();
  var maximumSelection = 3;

  var comparisonFields = [
    ["Poste", "position"],
    ["Âge", "age"],
    ["Club actuel", "club"],
    ["Disponibilité transfert", "transfer"],
    ["Statut sportif", "status"],
    ["Nationalité", "nationality"],
    ["Pied fort", "foot"],
    ["Taille", "height"],
    ["Rapport scout récent", "report"],
    ["Performances individuelles validées", "performance"],
    ["Score scout existant", "score"],
  ];

  function readCandidate(card) {
    return {
      id: card.dataset.candidateId,
      name: card.dataset.candidateName,
      position: card.dataset.candidatePosition,
      age: card.dataset.candidateAge || "—",
      club: card.dataset.candidateClub || "—",
      transfer: card.dataset.candidateTransfer || "—",
      status: card.dataset.candidateStatus || "—",
      nationality: card.dataset.candidateNationality || "—",
      foot: card.dataset.candidateFoot || "—",
      height: card.dataset.candidateHeight ? card.dataset.candidateHeight + " cm" : "—",
      report: card.dataset.candidateReport || "—",
      performance: card.dataset.candidatePerformance || "—",
      score: card.dataset.candidateScore || "—",
    };
  }

  function renderComparison() {
    var table = document.createElement("table");
    var head = document.createElement("thead");
    var headRow = document.createElement("tr");
    var labelHeading = document.createElement("th");
    labelHeading.scope = "col";
    labelHeading.textContent = "Critère";
    headRow.appendChild(labelHeading);

    selected.forEach(function (candidate) {
      var heading = document.createElement("th");
      heading.scope = "col";
      heading.textContent = candidate.name;
      headRow.appendChild(heading);
    });

    head.appendChild(headRow);
    table.appendChild(head);

    var body = document.createElement("tbody");
    comparisonFields.forEach(function (field) {
      var row = document.createElement("tr");
      var label = document.createElement("th");
      label.scope = "row";
      label.textContent = field[0];
      row.appendChild(label);

      selected.forEach(function (candidate) {
        var cell = document.createElement("td");
        cell.textContent = candidate[field[1]] || "—";
        row.appendChild(cell);
      });

      body.appendChild(row);
    });

    table.appendChild(body);
    var wrapper = document.createElement("div");
    wrapper.className = "scout-recruit-comparison-wrap";
    wrapper.appendChild(table);
    results.replaceChildren(wrapper);
  }

  function update(message) {
    var count = selected.size;
    dock.hidden = count === 0;
    status.textContent = message || (
      count + " profil" + (count === 1 ? "" : "s") +
      " sélectionné" + (count === 1 ? "" : "s") + " · choisissez-en 2 ou 3 pour comparer"
    );
    compareButton.disabled = count < 2;

    board.querySelectorAll("[data-compare-candidate]").forEach(function (button) {
      var card = button.closest("[data-candidate-id]");
      var isSelected = card && selected.has(card.dataset.candidateId);
      button.setAttribute("aria-pressed", isSelected ? "true" : "false");
      button.querySelector("span").textContent = isSelected
        ? "Retirer"
        : "Comparer";
    });

    if (count < 2) {
      results.hidden = true;
      results.replaceChildren();
    } else if (!results.hidden) {
      renderComparison();
    }
  }

  board.querySelectorAll("[data-compare-candidate]").forEach(function (button) {
    button.addEventListener("click", function () {
      var card = button.closest("[data-candidate-id]");
      if (!card) return;
      var id = card.dataset.candidateId;

      if (selected.has(id)) {
        selected.delete(id);
      } else if (selected.size >= maximumSelection) {
        update("Maximum de 3 profils : retirez-en un avant d'en ajouter un autre.");
        return;
      } else {
        selected.set(id, readCandidate(card));
      }

      update();
    });
  });

  compareButton.addEventListener("click", function () {
    if (selected.size < 2) return;
    results.hidden = false;
    renderComparison();
  });

  clearButton.addEventListener("click", function () {
    selected.clear();
    results.hidden = true;
    update();
  });
})();
