// Keep explicit feedback locally; the server validates every source fingerprint
// and fits only on submitted choices. No click tracking or automatic requests.
const recommendationForm = document.getElementById('recommendation-form');
if (recommendationForm) {
  const key = `sgo-recommendations:${recommendationForm.dataset.storageScope}`;
  const status = document.getElementById('recommendation-memory-status');
  const historyField = recommendationForm.querySelector('[name="history"]');
  const stateNames = ['diet', 'preferred_ingredients', 'favorite_country', 'favorite_category'];
  let choices = JSON.parse(document.getElementById('recommendation-history').textContent);
  const readPreferences = () => ({
    fields: Object.fromEntries(stateNames.map(name => [name, recommendationForm.elements[name].value])),
    avoid: [...recommendationForm.querySelectorAll('[name="avoid"]:checked')].map(input => input.value)
  });
  const save = () => {
    historyField.value = JSON.stringify(choices);
    try { localStorage.setItem(key, JSON.stringify({version: 1, choices, preferences: readPreferences()})); }
    catch { status.textContent = 'Browser remembering is unavailable. Feedback still works across submitted pages, but may be lost on reload.'; }
  };
  const changed = () => {
    // Never display old results beside newly selected dietary restrictions.
    const results = document.getElementById('recommendation-results');
    if (results) results.hidden = true;
    document.getElementById('recommendation-change-status').hidden = false;
  };
  if (recommendationForm.dataset.submitted === 'yes') {
    save(); // Replace remembered data only with a successful validated response.
  } else {
    try {
      const raw = localStorage.getItem(key);
      if (raw && raw.length > 131072) throw new Error('Oversized history');
      const saved = JSON.parse(raw || 'null');
      if (saved) {
        if (saved.version !== 1 || !Array.isArray(saved.choices) || saved.choices.length > 200) throw new Error('Invalid history');
        if (!saved.preferences || !Array.isArray(saved.preferences.avoid)) throw new Error('Invalid preferences');
        const allowedAvoid = new Set([...recommendationForm.querySelectorAll('[name="avoid"]')].map(input => input.value));
        if (saved.preferences.avoid.some(value => !allowedAvoid.has(value))) throw new Error('Unsupported restriction');
        // Validate the WHOLE saved preference set before restoring it. An
        // unsupported stored restriction must not be silently dropped.
        stateNames.forEach(name => {
          const input = recommendationForm.elements[name];
          const value = saved.preferences?.fields?.[name];
          if (typeof value !== 'string' || value.length > 240 ||
              (input.tagName === 'SELECT' && ![...input.options].some(option => option.value === value))) throw new Error('Invalid saved field');
        });
        choices = saved.choices;
        stateNames.forEach(name => { recommendationForm.elements[name].value = saved.preferences.fields[name]; });
        recommendationForm.querySelectorAll('[name="avoid"]').forEach(input => {
          input.checked = Array.isArray(saved.preferences?.avoid) && saved.preferences.avoid.includes(input.value);
        });
        historyField.value = JSON.stringify(choices);
        status.textContent = `${choices.length} remembered choice(s) ready. Update recommendations to validate them and apply your remembered restrictions.`;
      }
    } catch { status.textContent = 'Remembered feedback could not be loaded. Clear choice history to restart; restrictions must be reviewed before updating.'; }
  }
  recommendationForm.addEventListener('input', changed);
  recommendationForm.addEventListener('change', changed);
  // Preferences are persisted only after the server accepts the request.
  recommendationForm.addEventListener('submit', () => { historyField.value = JSON.stringify(choices); });
  document.getElementById('clear-recommendation-history').addEventListener('click', () => {
    choices = []; save(); changed();
    status.textContent = 'Choice history cleared. Update recommendations to return to the preference baseline.';
  });
  document.getElementById('download-recommendation-report')?.addEventListener('click', () => {
    const report = JSON.parse(document.getElementById('recommendation-report').textContent);
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a'); link.href = url; link.download = 'recipe-recommendation-report.json';
    link.click(); setTimeout(() => URL.revokeObjectURL(url), 0);
  });
}
