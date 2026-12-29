import { api, emptyState, icon, iconButton, readerLink, safe, toast } from './ui.js';
import { libraryContent, libraryLayout, nav } from './library.js';
import { openReader, pdfViewPreference } from './reader.js';
import { accountContent, loginLayout, ownerContent } from './accounts.js';
import { requestContent } from './book-requests.js';
import { librarySkeleton, readerSkeleton } from './skeletons.js';

const root = document.querySelector('#app');
const importDialog = document.querySelector('#import-dialog');
const confirmDialog = document.querySelector('#confirm-dialog');
let library = { documents: [], marks: [] };
let account = null;
let signInOptions = {};
let view = 'library';
let stopReader = null;
let renderId = 0;
let importing = false;
let importRequest = null;
let requestStatus = 'all';
let lookup = '';
let expiryTimer;

function filterLibrary() {
  const content = document.querySelector('#library-content');
  if (content && !content.hasAttribute('aria-busy')) content.innerHTML = libraryContent(view, library, lookup);
}

async function route() {
  const id = ++renderId;
  clearTimeout(expiryTimer);
  const [requested, documentId, markId] = location.hash.slice(1).split('/');
  const stop = stopReader;
  stopReader = null;
  if (stop) await stop();
  if (id !== renderId) return;
  try {
    if (!account) {
      const session = await api('/session');
      if (id !== renderId) return;
      signInOptions = session;
      if (!session.user) {
        const signingUp = requested === 'sign-up' && session.signup_enabled;
        document.title = (signingUp ? 'Sign up' : 'Sign in') + ' | Folio';
        root.innerHTML = loginLayout(session, signingUp, requested === 'sign-in' && documentId === 'google-error');
        return;
      }
      account = session.user;
    }
    if (requested === 'read' && documentId) {
      root.innerHTML = readerSkeleton();
      const mark = markId ? decodeURIComponent(markId) : '';
      const parameters = new URLSearchParams();
      if (mark) parameters.set('mark', mark);
      if (pdfViewPreference() === 'text') parameters.set('view', 'text');
      const query = parameters.size ? '?' + parameters : '';
      const detail = await api('/documents/' + encodeURIComponent(decodeURIComponent(documentId)) + '/reader' + query);
      if (id !== renderId) return;
      document.title = detail.document.title + ' | Folio';
      stopReader = openReader(root, detail, mark, view);
      if (detail.document.expires_at) {
        expiryTimer = setTimeout(() => {
          location.hash = '#library';
          toast('This document has expired.');
        }, Math.max(0, detail.document.expires_at * 1000 - Date.now()));
      }
      window.scrollTo(0, 0);
      return;
    }
    const wantsOwner = requested === 'owner' && account.role === 'owner';
    const allowedView = Object.hasOwn(nav, requested);
    const nextView = allowedView || requested === 'account' || wantsOwner ? requested : 'library';
    root.innerHTML = libraryLayout(nextView, library, account);
    const loading = document.querySelector('#library-content');
    loading.setAttribute('aria-busy', 'true');
    loading.innerHTML = librarySkeleton(nextView);
    const requestPath = '/book-requests?' + new URLSearchParams({ status: requestStatus });
    const [data, details] = await Promise.all([
      api('/library'), wantsOwner ? api('/owner') : nextView === 'requests' ? api(requestPath) : null,
    ]);
    if (id !== renderId) return;
    library = data;
    account = data.user;
    if (view !== nextView || stop) lookup = '';
    view = nextView;
    const title = view === 'requests' && account.role !== 'reader' ? 'Book requests' : nav[view]?.[0];
    document.title = (title || (wantsOwner ? 'Owner dashboard' : 'My account')) + ' | Folio';
    root.innerHTML = libraryLayout(view, library, account);
    document.querySelector('#library-search').value = lookup;
    if (wantsOwner || view === 'account') {
      document.querySelector('#library-content').innerHTML = wantsOwner ? ownerContent(details) : accountContent(account);
    } else if (view === 'requests') {
      document.querySelector('#library-content').innerHTML = requestContent(details.requests, account, requestStatus);
    } else {
      filterLibrary();
    }
    if (stop) window.scrollTo(0, 0);
  } catch (error) {
    if (id !== renderId) return;
    root.innerHTML = '<main class="library-main">' + emptyState('book', 'Could not open Folio', safe(error.message),
      '<button type="button" class="primary" data-retry>Try again</button>'
      + (requested === 'read' ? '<a class="secondary" href="#library">Back to library</a>' : '')) + '</main>';
  }
}

function clearAccount() {
  ++renderId;
  clearTimeout(expiryTimer);
  const stop = stopReader;
  stopReader = null;
  account = null;
  library = { documents: [], marks: [] };
  lookup = '';
  requestStatus = 'all';
  view = 'library';
  if (importDialog.open) importDialog.close();
  if (confirmDialog.open) confirmDialog.close();
  if (stop) void stop();
  document.title = 'Sign in | Folio';
  root.innerHTML = loginLayout(signInOptions);
}

function drawImport(method = 'file', url = '') {
  const isUrl = method === 'url';
  const detail = importRequest ? 'Publish a book for “' + safe(importRequest.title) + '”.'
    : 'Readers can open published documents in the shared library.';
  importDialog.innerHTML = '<div class="dialog-body"><div class="dialog-head"><h2 id="import-title">Publish document</h2>'
    + iconButton('close', 'Close', 'data-close-import') + '</div><p>' + detail + '</p>'
    + '<div class="dialog-tabs" role="group" aria-label="Import method"><button type="button" data-import-method="url" aria-pressed="'
    + isUrl + '">' + icon('link', 17) + ' Web link</button><button type="button" data-import-method="file" aria-pressed="'
    + !isUrl + '">' + icon('upload', 17) + ' Upload file</button></div>'
    + '<form id="import-form" data-method="' + method + '"><label class="form-field">'
    + (isUrl ? 'Web address<input name="url" type="url" maxlength="4096" placeholder="https://github.com/owner/repository" value="' + safe(url) + '" required>'
      : 'PDF, EPUB, Markdown, TXT or HTML<input name="file" type="file" accept=".pdf,.epub,.md,.markdown,.txt,.html,.htm,.xhtml" required>')
    + '</label><p class="form-error" role="alert" hidden></p><div class="dialog-actions">'
    + '<button type="button" class="secondary" data-close-import>Cancel</button>'
    + '<button type="submit" class="primary">Publish document</button></div></form></div>';
}

function drawRepository(result, url) {
  const hasFiles = result.files.length > 0;
  const description = hasFiles ? safe(result.repository)
    : 'No supported documents up to 100 MiB were found in ' + safe(result.repository) + '.';
  importDialog.innerHTML = '<div class="dialog-body"><div class="dialog-head"><h2 id="import-title">Choose a GitHub file</h2>'
    + iconButton('close', 'Close', 'data-close-import') + '</div><p>' + description + '</p>'
    + '<form id="import-form" data-method="url">' + (hasFiles
      ? '<label class="form-field">Document<select name="url" required><option value="" disabled selected>Choose a file</option>'
        + result.files.map(file => '<option value="' + safe(file.url) + '">' + safe(file.path) + '</option>').join('')
        + '</select></label>' : '')
    + (result.truncated ? '<p class="form-hint">This list is partial. Paste a direct link to add a file you don’t see.</p>' : '')
    + '<p class="form-error" role="alert" hidden></p><div class="dialog-actions">'
    + '<button type="button" class="secondary" data-import-method="url" data-import-url="' + safe(url) + '">Back</button>'
    + (hasFiles ? '<button type="submit" class="primary">Publish document</button>' : '')
    + '</div></form></div>';
  importDialog.querySelector('select, [data-import-url]')?.focus();
}

function showImport(scope, requestId, requestTitle) {
  const allowed = account?.role === 'owner' || account?.role === 'moderator';
  if (importDialog.open || !allowed || scope !== 'shared') return;
  importRequest = requestId ? { id: requestId, title: requestTitle } : null;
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
  const label = submit.textContent;
  controls.forEach(control => { control.disabled = true; });
  submit.textContent = 'Publishing document…';
  try {
    const query = new URLSearchParams({ scope: 'shared' });
    if (importRequest) query.set('book_request', importRequest.id);
    const result = await api('/import?' + query, { method: 'POST', body });
    if (Array.isArray(result.files)) {
      drawRepository(result, body.url);
      return;
    }
    importDialog.close();
    toast(importRequest ? 'Book request fulfilled.' : result.existing ? 'This document is already in the library.'
      : 'Document published.');
    location.hash = readerLink(result.id);
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
  } finally {
    importing = false;
    controls.forEach(control => { control.disabled = false; });
    submit.textContent = label;
  }
});

importDialog.addEventListener('cancel', event => {
  if (importing) event.preventDefault();
});

function confirmRemoval(doc) {
  confirmDialog.innerHTML = '<form method="dialog" class="dialog-body"><div class="dialog-head">'
    + '<h2 id="confirm-title">Remove document?</h2></div><p>“' + safe(doc.title)
    + '” and its reading progress, bookmarks, and highlights will be removed' + (doc.shared ? ' for all readers' : '') + '.</p>'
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
  document.querySelectorAll('.account-menu[open]').forEach(menu => {
    if (!menu.contains(event.target)) menu.open = false;
  });
  if (!button) return;
  const settings = button.dataset;
  if ('import' in settings) showImport(settings.import, settings.bookRequest, settings.requestTitle);
  if ('signOut' in settings) {
    button.disabled = true;
    try {
      await api('/logout', { method: 'POST' });
      clearAccount();
      if (location.hash !== '#library') location.hash = '#library';
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }
  if ('readerAccess' in settings) {
    button.disabled = true;
    const isModeratorChange = 'moderator' in settings;
    const enabled = (isModeratorChange ? settings.moderator : settings.active) === 'true';
    try {
      await api('/owner/users/' + encodeURIComponent(settings.readerAccess), {
        method: 'PATCH', body: isModeratorChange ? { moderator: enabled } : { active: enabled },
      });
      await route();
      toast(isModeratorChange ? 'Moderator access updated.' : enabled ? 'Reader enabled.' : 'Reader disabled.');
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }
  if ('requestStatus' in settings) {
    button.disabled = true;
    try {
      await api('/book-requests/' + encodeURIComponent(settings.requestId), {
        method: 'PATCH', body: { status: settings.requestStatus },
      });
      await route();
      toast(settings.requestStatus === 'pending' ? 'Book request reopened.' : 'Book request declined.');
    } catch (error) {
      button.disabled = false;
      toast(error.message);
    }
  }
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

document.addEventListener('submit', async event => {
  const form = event.target;
  const endpoints = { 'signin-form': '/login', 'signup-form': '/signup', 'new-reader-form': '/owner/users', 'password-form': '/account/password',
    'book-request-form': '/book-requests' };
  const reset = form.dataset.resetReader;
  const path = reset ? '/owner/users/' + encodeURIComponent(reset) : endpoints[form.id];
  if (!path) return;
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  if (button.disabled || !form.checkValidity()) return;
  const body = Object.fromEntries(new FormData(form));
  const message = form.querySelector('.form-error');
  message.hidden = true;
  button.disabled = true;
  try {
    const result = await api(path, { method: reset ? 'PATCH' : 'POST', body });
    if (path === '/login') {
      account = result.user;
      await route();
    } else if (path === '/signup') {
      account = result.user;
      location.hash = '#library';
    } else if (path === '/account/password') {
      clearAccount();
      toast('Password updated. Sign in with your new password.');
    } else if (path === '/book-requests') {
      requestStatus = 'all';
      await route();
      toast('Book request sent.');
    } else {
      await route();
      toast(reset ? 'Reader password reset.' : 'Reader account created.');
    }
  } catch (error) {
    message.textContent = error.message;
    message.hidden = false;
  } finally {
    button.disabled = false;
  }
});

document.addEventListener('input', event => {
  if (event.target.id !== 'library-search' || event.target.closest('[hidden]')) return;
  lookup = event.target.value;
  filterLibrary();
});

document.addEventListener('change', event => {
  if (event.target.id !== 'request-filter') return;
  requestStatus = event.target.value;
  void route();
});

document.addEventListener('keydown', event => {
  const field = document.querySelector('#library-search');
  if (event.key === '/' && field && !field.closest('[hidden]') && !document.querySelector('dialog[open]')
      && !event.ctrlKey && !event.metaKey && !event.target.closest?.('input, textarea, select, [contenteditable]')) {
    event.preventDefault();
    field.focus();
  }
});
window.addEventListener('folio-session-ended', () => {
  if (account) clearAccount();
});
window.addEventListener('hashchange', route);
void route();
