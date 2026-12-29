const paths = {
  book: '<path d="M12 7c-2.5-2.5-6-3.3-10-2v14c4-1.3 7.5-.5 10 2m0-14c2.5-2.5 6-3.3 10-2v14c-4-1.3-7.5-.5-10 2m0-14v14"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5"/>',
  moon: '<path d="M20.9 13.4A9 9 0 0 1 10.6 3.1 9 9 0 1 0 20.9 13.4Z"/>',
  library: '<rect x="3" y="4" width="4" height="16" rx="1"/><rect x="9" y="4" width="4" height="16" rx="1"/><path d="m15.2 5.1 3.8-.9L22.5 19l-3.8.9z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  bookmark: '<path d="M6 4h12v16l-6-4-6 4z"/>',
  highlight: '<path d="m12.8 4.1 4.9 4.8a1.5 1.5 0 0 1 0 2.1l-7.1 7.1H6v-4.5l6.8-9.5Z"/><path d="m10 8 6.2 6.2M3 21h11"/>',
  search: '<circle cx="10.8" cy="10.8" r="6.3"/><path d="m16 16 4 4"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  back: '<path d="M20 12H5m6 6-6-6 6-6"/>',
  next: '<path d="m9 5 7 7-7 7"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  link: '<path d="M10 13.5a4 4 0 0 0 5.7 0l4-4a4 4 0 1 0-5.7-5.7l-2 2"/><path d="M14 10.5a4 4 0 0 0-5.7 0l-4 4a4 4 0 1 0 5.7 5.7l2-2"/>',
  upload: '<path d="M12 16V4m-5 5 5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v5h4M9 12h6m-6 4h6"/>',
  dots: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h.1M4 12h.1M4 18h.1"/>',
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16m3-11h.1m0 3h.1"/>',
  external: '<path d="M13 5h6v6m0-6-9 9M10 5H5v14h14v-5"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 10v6m4-6v6"/>',
};

export function icon(name, size = 20) {
  return '<svg aria-hidden="true" width="' + size + '" height="' + size
    + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"'
    + ' stroke-linecap="round" stroke-linejoin="round">' + paths[name] + '</svg>';
}

const escaping = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export function safe(value) {
  return String(value ?? '').replace(/[&<>"']/g, character => escaping[character]);
}

export const kinds = { sample: 'Sample', pdf: 'PDF', epub: 'EPUB', web: 'Article', text: 'Text', markdown: 'Markdown' };
export const colors = ['yellow', 'green', 'pink', 'lilac'];

export async function api(path, { method = 'GET', body, keepalive = false, signal } = {}) {
  const headers = {};
  if (method !== 'GET') headers['X-Folio-Request'] = '1';
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch('/api' + path, { method, headers, body, keepalive, signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error('Could not connect to Folio. Check your connection and try again.');
  }
  if (response.status === 204) return null;
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    const error = new Error(result?.error || 'Folio could not finish that request. Try again.');
    error.status = response.status;
    if (response.status === 401 && path !== '/login') window.dispatchEvent(new Event('folio-session-ended'));
    throw error;
  }
  return result;
}

let toastTimer;
export function toast(message) {
  const element = document.querySelector('#toast');
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 4800);
}

export function cover(doc, extra = '') {
  const art = ['moon', 'arch', 'river', 'sun'].includes(doc.cover) ? doc.cover : 'generic';
  return '<div class="cover cover-' + art + ' ' + extra + '" aria-hidden="true">'
    + (art === 'generic' ? '<span class="cover-file">' + icon('file', 22) + ' ' + kinds[doc.kind] + '</span>' : '')
    + '<div class="cover-words"><span class="cover-title">' + safe(doc.title) + '</span>'
    + (doc.author ? '<span class="cover-author">' + safe(doc.author) + '</span>' : '') + '</div></div>';
}

export function progressBar(value) {
  return '<progress class="progress" max="100" value="' + value + '" aria-label="Reading progress">'
    + value + '%</progress>';
}

export function readerLink(documentId, markId) {
  return '#read/' + encodeURIComponent(documentId) + (markId ? '/' + encodeURIComponent(markId) : '');
}

export function emptyState(symbol, title, detail, action = '') {
  return '<div class="empty"><span class="empty-icon">' + icon(symbol, 24) + '</span><h2>' + title
    + '</h2><p>' + detail + '</p>' + action + '</div>';
}

export function iconButton(symbol, label, attrs = '') {
  return '<button class="icon-button" type="button" aria-label="' + label + '" title="' + label + '" '
    + attrs + '>' + icon(symbol) + '</button>';
}
