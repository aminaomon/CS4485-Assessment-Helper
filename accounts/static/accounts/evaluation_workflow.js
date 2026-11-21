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

// Keep unsaved answers in this tab's sessionStorage, so text typed before an expired session or a failed submit
// is restored when the page is opened again (for example after signing back in). A form that has a text area also
// keeps its text inputs and dropdowns (subject and category on Contact the committee). Drafts are cleared after a
// successful save, on sign-out, and after 24 hours. sessionStorage is per tab and never sent to the server.
(() => {
  const PREFIX = 'ah-draft:';
  const MAX_AGE = 24 * 60 * 60 * 1000;
  const TEXT_TYPES = ['text', 'search', 'email', 'tel', 'url', ''];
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

  const draftable = form => [...form.querySelectorAll('textarea[name], select[name], input[name]')].filter(field => {
    if (field.disabled || field.readOnly) return false;
    if (field.tagName === 'INPUT' && !TEXT_TYPES.includes((field.type || '').toLowerCase())) return false;
    return true;
  });
  [...document.querySelectorAll('form[method="post" i]')].filter(form => form.querySelector('textarea[name]')).forEach(form => {
    let restored = false;
    draftable(form).forEach(field => {
      const key = keyFor(field);
      const draft = read(key);
      const empty = field.tagName === 'SELECT' ? !field.value : !field.value.trim();
      if (draft && draft.text && empty) {
        field.value = draft.text;
        restored = true;
      }
      const remember = () => {
        const value = field.tagName === 'SELECT' ? field.value : field.value.trim();
        if (value) storage.setItem(key, JSON.stringify({ text: field.value, savedAt: Date.now(), submitted: false }));
        else storage.removeItem(key);
      };
      field.addEventListener('input', remember);
      field.addEventListener('change', remember);
    });
    if (restored) {
      const note = document.createElement('p');
      note.className = 'draft-restored-note';
      note.setAttribute('role', 'status');
      note.textContent = 'We restored text you typed earlier that was not saved. Review it, then submit again.';
      const anchor = form.querySelector('textarea[name]');
      anchor.insertAdjacentElement('afterend', note);
    }
  });
  document.addEventListener('submit', event => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (/logout/.test(form.getAttribute('action') || '')) { drafts().forEach(key => storage.removeItem(key)); return; }
    if (!form.querySelector('textarea[name]')) return;
    draftable(form).forEach(field => {
      const key = keyFor(field);
      const draft = read(key);
      if (draft) storage.setItem(key, JSON.stringify({ ...draft, submitted: true }));
    });
  }, true);
})();

// The signature line redraws the typed profile name in script. The posted value stays the name.
(() => {
  document.querySelectorAll("[data-ink-for]").forEach(line => {
    const field = document.getElementById(line.dataset.inkFor);
    if (!field) return;
    const paint = () => {
      const name = field.value.trim();
      line.textContent = name;
      line.classList.toggle("is-blank", name.length === 0);
    };
    paint();
    field.addEventListener("input", paint);
  });
})();
