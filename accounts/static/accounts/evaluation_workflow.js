(() => {
  document.querySelectorAll('[data-dialog-open]').forEach(button => {
    button.addEventListener('click', () => {
      const dialog = document.getElementById(button.dataset.dialogOpen);
      if (dialog && !dialog.open) dialog.showModal();
    });
  });
  document.querySelectorAll('[data-dialog-close]').forEach(button => {
    button.addEventListener('click', () => button.closest('dialog').close());
  });
  document.querySelectorAll('dialog.workflow-dialog').forEach(dialog => {
    dialog.addEventListener('click', event => {
      const bounds = dialog.getBoundingClientRect();
      if (event.target === dialog && (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom)) dialog.close();
    });
  });
})();

// Ignore repeat submits of the same form (double clicks, rapid taps). Buttons are not disabled, so the clicked
// button's name/value is still sent; the guard resets when the page is shown again (back/forward cache).
(() => {
  document.addEventListener('submit', event => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || (form.method || '').toLowerCase() !== 'post' || event.defaultPrevented) return;
    if (form.dataset.submitting === 'true') { event.preventDefault(); return; }
    form.dataset.submitting = 'true';
    form.classList.add('is-submitting');
  });
  window.addEventListener('pageshow', () => {
    document.querySelectorAll('form[data-submitting]').forEach(form => {
      delete form.dataset.submitting;
      form.classList.remove('is-submitting');
    });
  });
})();

// Keep unsaved long answers (textareas) in this tab's sessionStorage, so text typed before an expired session or a
// failed submit is restored when the page is opened again (for example after signing back in). Drafts are cleared
// after a successful save, on sign-out, and after 24 hours. sessionStorage is per tab and never sent to the server.
(() => {
  const PREFIX = 'ah-draft:';
  const MAX_AGE = 24 * 60 * 60 * 1000;
  let storage;
  try { storage = window.sessionStorage; storage.setItem(PREFIX + 'probe', '1'); storage.removeItem(PREFIX + 'probe'); } catch (error) { return; }
  const keyFor = field => {
    const form = field.form;
    const action = form ? new URL(form.getAttribute('action') || window.location.pathname, window.location.href).pathname : '';
    return `${PREFIX}${window.location.pathname}|${action}|${field.name}`;
  };
  const read = key => { try { return JSON.parse(storage.getItem(key) || 'null'); } catch (error) { return null; } };
  const drafts = () => Object.keys(storage).filter(key => key.startsWith(PREFIX));
  drafts().forEach(key => { const draft = read(key); if (!draft || Date.now() - draft.savedAt > MAX_AGE) storage.removeItem(key); });

  const saved = document.querySelector('.workflow-message.success, .confirmation-overlay');
  if (saved) drafts().forEach(key => { const draft = read(key); if (draft && draft.submitted) storage.removeItem(key); });

  const fields = [...document.querySelectorAll('form[method="post" i] textarea[name]')];
  fields.forEach(field => {
    const key = keyFor(field);
    const draft = read(key);
    if (draft && draft.text && !field.value.trim() && !field.disabled && !field.readOnly) {
      field.value = draft.text;
      const note = document.createElement('p');
      note.className = 'draft-restored-note';
      note.setAttribute('role', 'status');
      note.textContent = 'We restored text you typed earlier that was not saved. Review it, then submit again.';
      field.insertAdjacentElement('afterend', note);
    }
    field.addEventListener('input', () => {
      if (field.value.trim()) storage.setItem(key, JSON.stringify({ text: field.value, savedAt: Date.now(), submitted: false }));
      else storage.removeItem(key);
    });
  });
  document.addEventListener('submit', event => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (/logout/.test(form.getAttribute('action') || '')) { drafts().forEach(key => storage.removeItem(key)); return; }
    form.querySelectorAll('textarea[name]').forEach(field => {
      const key = keyFor(field);
      const draft = read(key);
      if (draft) storage.setItem(key, JSON.stringify({ ...draft, submitted: true }));
    });
  }, true);
})();
