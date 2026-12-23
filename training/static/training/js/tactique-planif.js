/* Tactique en 3D → planning : ouvre « Planifier un entraînement » déjà rempli avec la tactique testée. */
(function () {
  const brut = sessionStorage.getItem("tactique3d");
  const bouton = document.querySelector("[data-planifier]"), form = document.getElementById("form-planif");
  if (!brut || !bouton || !form) return;
  sessionStorage.removeItem("tactique3d");
  const { titre, description } = JSON.parse(brut);
  bouton.click();
  form.elements["titre"].value = titre;
  form.elements["description"].value = description;
})();
