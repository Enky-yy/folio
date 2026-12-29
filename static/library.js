import { cover, emptyState, icon, iconButton, kinds, progressBar, readerLink, safe } from './ui.js';
import { localDate } from './accounts.js';
import { appearanceControl } from './appearance.js';

export const nav = {
  library: ['Library', 'library'],
  shared: ['Shared', 'book'],
  requests: ['Request a book', 'plus'],
  personal: ['Personal', 'file'],
  reading: ['In progress', 'clock'],
  bookmarks: ['Bookmarks', 'bookmark'],
  highlights: ['Highlights', 'highlight'],
};

export function libraryLayout(view, library, user) {
  const isOwner = user.role === 'owner';
  const moderator = isOwner || user.role === 'moderator';
  const counts = {
    library: library.documents.length,
    shared: library.documents.filter(doc => doc.shared).length,
    personal: library.documents.filter(doc => !doc.shared).length,
    reading: library.documents.filter(doc => doc.position && doc.progress < 100).length,
    bookmarks: library.marks.filter(mark => mark.kind === 'bookmark').length,
    highlights: library.marks.filter(mark => mark.kind === 'highlight').length,
  };
  const titles = { library: 'My library', shared: 'Shared library', personal: 'Personal documents',
    owner: 'Owner dashboard', account: 'My account', requests: moderator ? 'Book requests' : 'Request a book' };
  const title = titles[view] || nav[view][0];
  const descriptions = {
    reading: 'Return to the documents you’ve started.',
    bookmarks: 'Jump back to a place you saved.',
    highlights: 'Revisit the passages you’ve marked.',
    shared: 'Books and documents available to every reader.',
    personal: 'Your private documents. New imports expire after 12 hours.',
    owner: 'Manage reader access and publish documents to the shared library.',
    account: 'Manage your sign-in.',
    requests: moderator ? 'Review reader requests and publish books to the shared library.'
      : 'Ask the moderators to add a book to the shared library.',
  };
  const sharedScope = view === 'shared' || view === 'owner';
  const canSearch = Object.hasOwn(nav, view) && view !== 'requests';
  const canAdd = sharedScope ? moderator : canSearch && isOwner;
  return '<div class="library-layout"><aside class="sidebar" aria-label="Library navigation">'
    + '<div class="sidebar-head"><a class="brand" href="#library"><img src="/static/assets/folio.svg" alt="" width="39" height="39">Folio</a>'
    + appearanceControl('mobile-appearance') + '</div>'
    + '<nav class="side-nav" aria-label="Library">' + Object.entries(nav).filter(([name]) => isOwner || name !== 'personal')
      .map(([name, [label, symbol]]) =>
      '<a href="#' + name + '"' + (name === view ? ' aria-current="page"' : '') + '>' + icon(symbol, 19)
        + '<span>' + (name === 'requests' && moderator ? 'Book requests' : label) + '</span>'
        + (counts[name] === undefined ? '' : '<span class="nav-count">' + counts[name] + '</span>') + '</a>').join('') + '</nav>'
    + '<div class="shelf-note"><span class="shelf-icon">' + icon('book', 17) + '</span>'
    + '<div><strong>' + safe(user.username) + '</strong><span>'
    + (isOwner ? 'Owner' : moderator ? 'Moderator' : 'Reader') + '</span></div></div></aside>'
    + '<div class="workspace"><header class="topbar">'
    + '<label class="search"' + (canSearch ? '' : ' hidden') + '>' + icon('search', 17) + '<input type="search" placeholder="Search library…"'
    + ' aria-label="Search library" id="library-search"><kbd>/</kbd></label>'
    + (canAdd ? '<button type="button" class="primary top-add" data-import="' + (sharedScope ? 'shared' : 'personal') + '">'
      + icon('plus', 19) + ' <span>' + (sharedScope ? 'Publish document' : 'Add document') + '</span></button>' : '')
    + (user.role === 'reader' && canSearch ? '<a class="primary top-add" href="#requests">Request a book</a>' : '')
    + appearanceControl('toolbar-appearance')
    + '<details class="account-menu"><summary aria-label="Account menu" title="' + safe(user.username) + '">'
    + safe(user.username[0].toUpperCase()) + '</summary><div class="account-links"><a href="#account">My account</a>'
    + (isOwner ? '<a href="#owner">Owner dashboard</a>' : '')
    + '<button type="button" data-sign-out>Sign out</button></div></details>'
    + '</header><main class="library-main" id="main">'
    + '<div class="page-heading"><h1>' + title + '</h1>' + (descriptions[view] ? '<p>' + descriptions[view] + '</p>' : '') + '</div>'
    + '<div id="library-content"></div></main></div></div>';
}

function featured(doc) {
  const section = doc.kind === 'pdf' ? 'Page ' : 'Section ';
  const resume = Boolean(doc.position && doc.progress < 100);
  const action = resume ? 'Resume reading' : 'Open book';
  return '<section class="featured" aria-labelledby="continue-title"><div class="featured-copy">'
    + '<div class="continue-label">' + icon(resume ? 'clock' : 'book', 17) + (resume ? 'Continue reading' : 'From your shelf') + '</div>'
    + '<h2 id="continue-title">' + safe(doc.title) + '</h2>'
    + (doc.author ? '<p class="featured-author">' + safe(doc.author) + '</p>' : '')
    + (resume ? '<div class="feature-progress"><div><span>' + section + (doc.position.section + 1) + ' of ' + doc.section_count + '</span>'
      + '<strong>' + doc.progress + '%</strong></div>' + progressBar(doc.progress) + '</div>' : '')
    + '<a class="primary feature-action" href="' + readerLink(doc.id) + '">' + action + ' ' + icon('arrow', 18) + '</a>'
    + '</div><div class="featured-art" aria-hidden="true">'
    + '<div class="feature-book">' + cover(doc) + '</div>'
    + '</div></section>';
}

function documentCard(doc, canRemove) {
  const link = readerLink(doc.id);
  return '<article class="document-card"><a class="card-art" aria-hidden="true" tabindex="-1" href="' + link + '">'
    + cover(doc) + '</a><div class="card-details"><div class="card-heading"><span class="format">' + kinds[doc.kind] + '</span>'
    + (canRemove ? '<details class="card-menu"><summary aria-label="Options for ' + safe(doc.title) + '" title="Document options">' + icon('dots', 18) + '</summary>'
    + '<div class="card-popover"><button type="button" data-remove="' + safe(doc.id) + '">' + icon('trash', 16) + ' Remove document</button></div>'
    + '</details>' : '') + '</div><h3><a href="' + link + '">' + safe(doc.title) + '</a></h3>'
    + '<p class="card-author">' + safe(doc.author || (doc.source ? new URL(doc.source).hostname : '')) + '</p>'
    + '<div class="card-status">' + (doc.position
      ? progressBar(doc.progress) + '<span>' + (doc.progress === 100 ? 'Finished' : doc.progress + '% read') + '</span>'
      : '<span class="unread"><span></span> Unread</span>') + '</div>'
    + (doc.expires_at ? '<span class="expiry-note">Expires ' + safe(localDate(doc.expires_at)) + '</span>' : '')
    + '</div></article>';
}

function annotationList(marks, docs) {
  return '<div class="saved-list">' + marks.map(mark => {
    const doc = docs.get(mark.document_id);
    const symbol = mark.kind === 'bookmark' ? 'bookmark' : 'highlight';
    const color = mark.color ? ' mark-' + mark.color : '';
    return '<article class="saved-card"><span class="saved-symbol' + color + '">' + icon(symbol, 19) + '</span>'
      + '<a class="saved-content" href="' + readerLink(doc.id, mark.id) + '"><strong>' + safe(doc.title) + '</strong>'
      + '<span>' + safe(mark.quote) + '</span><small>' + (doc.kind === 'pdf' ? 'Page ' : 'Section ')
      + (mark.start.section + 1) + '</small></a>'
      + iconButton('trash', 'Remove ' + mark.kind, 'data-remove-mark="' + safe(mark.id) + '"') + '</article>';
  }).join('') + '</div>';
}

export function libraryContent(view, library, query = '') {
  const filter = query.trim().toLowerCase();
  const visible = library.documents.filter(doc =>
    (view !== 'shared' || doc.shared) && (view !== 'personal' || !doc.shared)
    && [doc.title, doc.author, doc.source, kinds[doc.kind]].some(value => value.toLowerCase().includes(filter)));
  const docs = new Map(library.documents.map(doc => [doc.id, doc]));
  if (view === 'bookmarks' || view === 'highlights') {
    const kind = view === 'bookmarks' ? 'bookmark' : 'highlight';
    const matches = new Set(visible.map(doc => doc.id));
    const marks = library.marks.filter(mark => docs.has(mark.document_id) && mark.kind === kind
      && (matches.has(mark.document_id) || mark.quote.toLowerCase().includes(filter)));
    if (marks.length) return annotationList(marks, docs);
    return filter ? emptyState('search', 'No matches', 'Try another search.')
      : emptyState(kind, 'No ' + view + ' yet', kind === 'bookmark'
        ? 'Open a document and tap the bookmark icon to save your place.'
        : 'Select text in the reader to save a highlight.');
  }
  const reading = library.documents.filter(doc => doc.position && doc.progress < 100)
    .sort((a, b) => b.read_at.localeCompare(a.read_at));
  const listing = view === 'reading' ? reading.filter(doc => visible.includes(doc)) : visible;
  if (!listing.length) {
    if (filter) return emptyState('search', 'No matches', 'Try another search.');
    if (view === 'reading') return emptyState('clock', 'Nothing in progress', 'Open a document in your library to start reading.');
    if (view === 'shared') return emptyState('book', 'No shared documents yet', 'Published books and documents appear here.',
      library.user.role === 'reader' ? '<a class="primary" href="#requests">Request a book</a>' : '');
    return library.user.role === 'owner'
      ? emptyState('library', 'Your library is empty', 'Add a file or a public link to get started.',
        '<button type="button" class="primary" data-import="personal">' + icon('plus', 18) + ' Add document</button>')
      : emptyState('library', 'Your library is empty', 'Find a book you’d like the moderators to add.',
        '<a class="primary" href="#requests">Request a book</a>');
  }
  const hero = !filter && view === 'library' ? featured(reading[0] || listing[0]) : '';
  const name = filter ? 'Search results' : { library: 'All documents', shared: 'Shared documents',
    personal: 'My documents', reading: 'Currently reading' }[view];
  return hero + '<section class="shelf" aria-labelledby="shelf-heading"><div class="shelf-heading">'
    + '<h2 id="shelf-heading">' + name + '</h2><span>' + listing.length + ' '
    + (listing.length === 1 ? 'document' : 'documents') + '</span></div><div class="documents">'
    + listing.map(doc => documentCard(doc, !doc.shared || library.user.role === 'owner')).join('') + '</div></section>';
}
