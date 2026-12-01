// Rows describe explicit meal slots. The server rejects duplicates and invalid dates.
const planForm = document.querySelector("[data-meal-plan-form]");
if (planForm) {
  const rows = planForm.querySelector("[data-meal-entries]");
  const add = planForm.querySelector("[data-add-meal]");
  const refresh = () => {
    [...rows.children].forEach((row, index) => {
      row.querySelector("legend").textContent = `Meal ${index + 1}`;
    });
    add.disabled = rows.children.length >= 28;
  };
  const clear = row => {
    row.querySelector('[name="day"]').value = "0";
    row.querySelector('[name="slot"]').value = "dinner";
    row.querySelector('[name="recipe_id"]').value = "";
    row.querySelector('[name="servings"]').value = "1";
  };
  add.addEventListener("click", () => {
    if (rows.children.length >= 28) return;
    const row = rows.firstElementChild.cloneNode(true);
    clear(row);
    rows.append(row);
    refresh();
    row.querySelector("select").focus();
  });
  rows.addEventListener("click", event => {
    const button = event.target.closest("[data-remove-meal]");
    if (!button) return;
    const row = button.closest("[data-meal-row]");
    // Prefer the next surviving meal, then the previous or retained blank row.
    const focusRow = row.nextElementSibling || row.previousElementSibling || row;
    if (rows.children.length > 1) row.remove();
    else clear(row);
    refresh();
    focusRow.querySelector("select").focus();
  });
  refresh();
}
