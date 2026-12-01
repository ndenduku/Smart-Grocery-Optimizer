// Remember only barcode/count selections locally; prices always come from the server.
const listForm = document.getElementById('simple-list-form');
if (listForm) {
  const rows = [...listForm.querySelectorAll('[data-product-row]')];
  const storageKey = `sgo-simple-list:${listForm.dataset.storageScope}`;
  const status = document.getElementById('list-memory-status');
  const markChanged = () => {
    const summary = document.getElementById('simple-summary-state');
    if (summary) {
      summary.textContent = 'Selections or age policy changed. Recalculate before relying on or printing this summary.';
      document.getElementById('print-simple-list').disabled = true;
    }
  };
  const save = () => {
    const selected = {};
    rows.forEach(row => {
      const box = row.querySelector('[name="product_id"]');
      const quantity = row.querySelector('input[type="number"]');
      if (box.checked && !box.disabled) selected[box.value] = quantity.value;
    });
    try { localStorage.setItem(storageKey, JSON.stringify(selected)); }
    catch { status.textContent = 'Browser remembering is unavailable. You can still calculate the current list.'; }
  };
  if (listForm.dataset.submitted !== 'yes') {
    try {
      const remembered = JSON.parse(localStorage.getItem(storageKey) || '{}');
      const available = new Set();
      rows.forEach(row => {
        const box = row.querySelector('[name="product_id"]');
        const quantity = row.querySelector('input[type="number"]');
        if (!box.disabled) available.add(box.value);
        if (!box.disabled && /^[1-9][0-9]?$/.test(String(remembered[box.value] || ''))) {
          box.checked = true; quantity.value = remembered[box.value];
        }
      });
      const missing = Object.keys(remembered).filter(code => !available.has(code)).length;
      if (missing) status.textContent = `${missing} remembered product(s) are unavailable under the current catalog/age policy and are excluded. Review before relying on a total.`;
    } catch { status.textContent = 'Remembered selections could not be loaded. Choose products below.'; }
  }
  listForm.addEventListener('change', () => { save(); markChanged(); });
  listForm.addEventListener('submit', save);
  document.getElementById('clear-simple-list').addEventListener('click', () => {
    rows.forEach(row => { row.querySelector('[name="product_id"]').checked = false; });
    save(); markChanged(); status.textContent = 'Product selections cleared. Recalculate to replace any previous summary.';
  });
  document.getElementById('product-search').addEventListener('input', event => {
    const term = event.target.value.toLocaleLowerCase().trim();
    rows.forEach(row => { row.hidden = !row.dataset.search.includes(term); });
  });
}
document.getElementById('print-simple-list')?.addEventListener('click', () => window.print());
