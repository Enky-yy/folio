import { api, emptyState, icon, iconButton, readerLink, safe, toast } from './ui.js';
import { libraryContent, libraryLayout, nav } from './library.js';
import { openReader } from './reader.js';

const root = document.querySelector('#app');
const importDialog = document.querySelector('#import-dialog');
const confirmDialog = document.querySelector('#confirm-dialog');
let library = { documents: [], marks: [] };
let view = 'library';
let stopReader = null;
let renderId = 0;
let importing = false;
let lookup = '';

function filterLibrary() {
  const content = document.querySelector('#library-content');
  if (content) content.innerHTML = libraryContent(view, library, lookup);
}

async function route() {
  const id = ++renderId;
  const [requested, documentId, markId] = location.hash.slice(1).split('/');
  const stop = stopReader;
  stopReader = null;
  if (stop) await stop();
  if (id !== renderId) return;
  if (!document.querySelector('#library-content') || requested === 'read') {
    root.innerHTML = '<div class="initial-loading" role="status">Opening ' + (requested === 'read' ? 'document' : 'library') + '…</div>';
  }
  try {
    if (requested === 'read' && documentId) {
      const detail = await api('/documents/' + encodeURIComponent(decodeURIComponent(documentId)));
      if (id !== renderId) return;
      document.title = detail.document.title + ' | Folio';
      stopReader = openReader(root, detail, markId && decodeURIComponent(markId), view);
      window.scrollTo(0, 0);
      return;
    }
    const nextView = Object.hasOwn(nav, requested) ? requested : 'library';
    const data = await api('/library');
    if (id !== renderId) return;
    library = data;
    if (view !== nextView || stop) lookup = '';
    view = nextView;
    document.title = nav[view][0] + ' | Folio';
    root.innerHTML = libraryLayout(view, library);
    document.querySelector('#library-search').value = lookup;
    filterLibrary();
    if (stop) window.scrollTo(0, 0);
  } catch (error) {
    if (id !== renderId) return;
    root.innerHTML = '<main class="library-main">' + emptyState('book', 'Could not open Folio', safe(error.message),
      '<button type="button" class="primary" data-retry>Try again</button>'
      + (requested === 'read' ? '<a class="secondary" href="#library">Back to library</a>' : '')) + '</main>';
  }
}

function drawImport(method = 'url', url = '') {
  const isUrl = method === 'url';
  importDialog.innerHTML = '<div class="dialog-body"><div class="dialog-head"><h2 id="import-title">Add document</h2>'
    + iconButton('close', 'Close', 'data-close-import') + '</div><p>Paste a public document or GitHub repository link, or upload a file.</p>'
    + '<div class="dialog-tabs" role="group" aria-label="Import method"><button type="button" data-import-method="url" aria-pressed="'
    + isUrl + '">' + icon('link', 17) + ' Web link</button><button type="button" data-import-method="file" aria-pressed="'
    + !isUrl + '">' + icon('upload', 17) + ' Upload file</button></div>'
    + '<form id="import-form" data-method="' + method + '"><label class="form-field">'
    + (isUrl ? 'Web address<input name="url" type="url" maxlength="4096" placeholder="https://github.com/owner/repository" value="' + safe(url) + '" required>'
      : 'PDF, EPUB, Markdown, TXT or HTML<input name="file" type="file" accept=".pdf,.epub,.md,.markdown,.txt,.html,.htm,.xhtml" required>')
    + '</label><p class="form-error" role="alert" hidden></p><div class="dialog-actions">'
    + '<button type="button" class="secondary" data-close-import>Cancel</button>'
    + '<button type="submit" class="primary">Add document</button></div></form></div>';
}

function drawRepository(result, url) {
  const hasFiles = result.files.length > 0;
  const description = hasFiles ? safe(result.repository)
    : 'No supported documents up to 100 MB were found in ' + safe(result.repository) + '.';
  importDialog.innerHTML = '<div class="dialog-body"><div class="dialog-head"><h2 id="import-title">Choose a GitHub file</h2>'
    + iconButton('close', 'Close', 'data-close-import') + '</div><p>' + description + '</p>'
    + '<form id="import-form" data-method="url">' + (hasFiles
      ? '<label class="form-field">Document<select name="url" required><option value="" disabled selected>Choose a file</option>'
        + result.files.map(file => '<option value="' + safe(file.url) + '">' + safe(file.path) + '</option>').join('')
        + '</select></label>' : '')
    + (result.truncated ? '<p class="form-hint">This list is partial. Paste a direct link to add a file you don’t see.</p>' : '')
    + '<p class="form-error" role="alert" hidden></p><div class="dialog-actions">'
    + '<button type="button" class="secondary" data-import-method="url" data-import-url="' + safe(url) + '">Back</button>'
    + (hasFiles ? '<button type="submit" class="primary">Add document</button>' : '') + '</div></form></div>';
  importDialog.querySelector('select, [data-import-url]')?.focus();
}

function showImport() {
  if (importDialog.open) return;
  drawImport();
  importDialog.showModal();
  importDialog.querySelector('input').focus();
}

importDialog.addEventListener('submit', async event => {
  event.preventDefault();
  if (importing) return;
  const form = event.target;
  const values = new FormData(form);
  if (!form.checkValidity()) return;
  const body = form.dataset.method === 'url' ? { url: values.get('url') } : values;
  const error = form.querySelector('.form-error');
  if (values.get('file')?.size > 25 * 1024 * 1024) {
    error.textContent = 'This file exceeds the 25 MB limit.';
    error.hidden = false;
    return;
  }
  importing = true;
  error.hidden = true;
  const controls = importDialog.querySelectorAll('button, input, select');
  const submit = form.querySelector('button[type="submit"]');
  if (!submit) {
    importing = false;
    return;
  }
  controls.forEach(control => { control.disabled = true; });
  submit.textContent = 'Adding document…';
  try {
    const result = await api('/import', { method: 'POST', body });
    if (Array.isArray(result.files)) {
      drawRepository(result, body.url);
      return;
    }
    importDialog.close();
    toast(result.existing ? 'This document is already in your library.' : 'Document added.');
    location.hash = readerLink(result.id);
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
  } finally {
    importing = false;
    controls.forEach(control => { control.disabled = false; });
    submit.textContent = 'Add document';
  }
});

importDialog.addEventListener('cancel', event => {
  if (importing) event.preventDefault();
});

function confirmRemoval(doc) {
  confirmDialog.innerHTML = '<form method="dialog" class="dialog-body"><div class="dialog-head">'
    + '<h2 id="confirm-title">Remove document?</h2></div><p>“' + safe(doc.title)
    + '” and its reading progress, bookmarks, and highlights will be removed.</p>'
    + '<div class="dialog-actions"><button class="secondary" value="cancel" autofocus>Cancel</button>'
    + '<button class="danger" value="remove">Remove document</button></div></form>';
  confirmDialog.returnValue = '';
  confirmDialog.showModal();
  confirmDialog.addEventListener('close', async () => {
    if (confirmDialog.returnValue !== 'remove') return;
    try {
      await api('/documents/' + encodeURIComponent(doc.id), { method: 'DELETE' });
      await route();
      toast('Document removed.');
    } catch (error) {
      toast(error.message);
    }
  }, { once: true });
}

document.addEventListener('click', async event => {
  const button = event.target.closest('button');
  const options = event.target.closest('.card-menu');
  document.querySelectorAll('.card-menu[open]').forEach(menu => {
    if (menu !== options) menu.open = false;
  });
  if (!button) return;
  const settings = button.dataset;
  if ('import' in settings) showImport();
  if ('closeImport' in settings && !importing) importDialog.close();
  if ('importMethod' in settings && !importing) {
    drawImport(settings.importMethod, settings.importUrl);
    importDialog.querySelector('input').focus();
  }
  if ('retry' in settings) void route();
  if ('remove' in settings) {
    const doc = library.documents.find(item => item.id === settings.remove);
    if (doc) confirmRemoval(doc);
  }
  if ('removeMark' in settings) {
    button.disabled = true;
    try {
      await api('/marks/' + encodeURIComponent(settings.removeMark), { method: 'DELETE' });
      await route();
      toast('Saved passage removed.');
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }
});

document.addEventListener('input', event => {
  if (event.target.id !== 'library-search') return;
  lookup = event.target.value;
  filterLibrary();
});

document.addEventListener('keydown', event => {
  const field = document.querySelector('#library-search');
  if (event.key === '/' && field && !document.querySelector('dialog[open]')
      && !event.ctrlKey && !event.metaKey && !event.target.closest?.('input, textarea, select, [contenteditable]')) {
    event.preventDefault();
    field.focus();
  }
});
window.addEventListener('hashchange', route);
void route();
