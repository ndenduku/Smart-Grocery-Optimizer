// Keep ingredient rows ordered; the server independently validates every row.
const recipeForm = document.querySelector("[data-recipe-form]");
if (recipeForm) {
  const lines = recipeForm.querySelector("[data-ingredient-lines]");
  const addButton = recipeForm.querySelector("[data-add-line]");
  const renumber = () => {
    [...lines.children].forEach((row, index) => {
      row.querySelector("legend").textContent = `Ingredient ${index + 1}`;
    });
    addButton.disabled = lines.children.length >= 100;
  };
  addButton.addEventListener("click", () => {
    if (lines.children.length >= 100) return;
    const row = lines.firstElementChild.cloneNode(true);
    row.querySelectorAll("input, select").forEach(control => { control.value = ""; });
    lines.append(row);
    renumber();
    row.querySelector("select").focus();
  });
  lines.addEventListener("click", event => {
    const button = event.target.closest("[data-remove-line]");
    if (!button) return;
    const row = button.closest("[data-ingredient-row]");
    // Stay near the removed row instead of sending keyboard users to the top.
    const focusRow = row.nextElementSibling || row.previousElementSibling || row;
    if (lines.children.length > 1) {
      row.remove();
    } else {
      // Keep one blank required row so an empty recipe cannot be submitted.
      row.querySelectorAll("input, select").forEach(control => { control.value = ""; });
    }
    renumber();
    focusRow.querySelector("select").focus();
  });
  renumber();
}
