import { cover, emptyState, icon, iconButton, kinds, progressBar, readerLink, safe } from './ui.js';

export const nav = {
  library: ['Library', 'library'],
  reading: ['In progress', 'clock'],
  bookmarks: ['Bookmarks', 'bookmark'],
  highlights: ['Highlights', 'highlight'],
};

export function libraryLayout(view, library) {
  const counts = {
    library: library.documents.length,
    reading: library.documents.filter(doc => doc.position && doc.progress < 100).length,
    bookmarks: library.marks.filter(mark => mark.kind === 'bookmark').length,
    highlights: library.marks.filter(mark => mark.kind === 'highlight').length,
  };
  const title = view === 'library' ? 'My library' : nav[view][0];
  const descriptions = {
    library: 'Pick up where you left off or find something new to read.',
    reading: 'Return to the documents you’ve started.',
    bookmarks: 'Jump back to a place you saved.',
    highlights: 'Revisit the passages you’ve marked.',
  };
  return '<div class="library-layout"><aside class="sidebar" aria-label="Library navigation">'
    + '<a class="brand" href="#library"><img src="/static/assets/folio.svg" alt="" width="39" height="39">Folio</a>'
    + '<nav class="side-nav" aria-label="Library">' + Object.entries(nav).map(([name, [label, symbol]]) =>
      '<a href="#' + name + '"' + (name === view ? ' aria-current="page"' : '') + '>' + icon(symbol, 19)
        + '<span>' + label + '</span><span class="nav-count">' + counts[name] + '</span></a>').join('') + '</nav>'
    + '<div class="shelf-note"><span class="shelf-icon">' + icon('book', 17) + '</span>'
    + '<div><strong>Personal library</strong><span>Saved on this server</span></div></div></aside>'
    + '<div class="workspace"><header class="topbar"><span class="breadcrumb">Your bookshelf</span>'
    + '<label class="search">' + icon('search', 17) + '<input type="search" placeholder="Search library…"'
    + ' aria-label="Search library" id="library-search"><kbd>/</kbd></label>'
    + '<button type="button" class="primary top-add" data-import>' + icon('plus', 19) + ' <span>Add document</span></button>'
    + '</header><main class="library-main" id="main">'
    + '<div class="page-heading"><h1>' + title + '</h1><p>' + descriptions[view] + '</p></div>'
    + '<div id="library-content"></div></main></div></div>';
}

function featured(doc) {
  const section = doc.kind === 'pdf' ? 'Page ' : 'Section ';
  return '<section class="featured" aria-labelledby="continue-title"><div class="featured-copy">'
    + '<div class="continue-label"><span>' + icon('clock', 17) + '</span> Continue reading</div>'
    + '<h2 id="continue-title">' + safe(doc.title) + '</h2>'
    + (doc.author ? '<p class="featured-author">' + safe(doc.author) + '</p>' : '')
    + '<div class="feature-progress"><div><span>' + section + (doc.position.section + 1) + ' of ' + doc.section_count + '</span>'
    + '<strong>' + doc.progress + '%</strong></div>' + progressBar(doc.progress) + '</div>'
    + '<a class="primary feature-action" href="' + readerLink(doc.id) + '">Resume reading ' + icon('arrow', 18) + '</a>'
    + '</div><div class="featured-art" aria-hidden="true">'
    + '<div class="orbit orbit-outer"></div><div class="orbit orbit-inner"></div>'
    + '<div class="spare-book"></div><div class="feature-book">' + cover(doc) + '</div>'
    + '</div></section>';
}

function documentCard(doc) {
  const link = readerLink(doc.id);
  return '<article class="document-card"><a class="card-art" aria-hidden="true" tabindex="-1" href="' + link + '">'
    + cover(doc) + '</a><div class="card-details"><div class="card-heading"><span class="format">' + kinds[doc.kind] + '</span>'
    + '<details class="card-menu"><summary aria-label="Options for ' + safe(doc.title) + '" title="Document options">' + icon('dots', 18) + '</summary>'
    + '<div class="card-popover"><button type="button" data-remove="' + safe(doc.id) + '">' + icon('trash', 16) + ' Remove document</button></div>'
    + '</details></div><h3><a href="' + link + '">' + safe(doc.title) + '</a></h3>'
    + '<p class="card-author">' + safe(doc.author || (doc.source ? new URL(doc.source).hostname : '')) + '</p>'
    + '<div class="card-status">' + (doc.position
      ? progressBar(doc.progress) + '<span>' + (doc.progress === 100 ? 'Finished' : doc.progress + '% read') + '</span>'
      : '<span class="unread"><span></span> Unread</span>') + '</div></div></article>';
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
    [doc.title, doc.author, doc.source, kinds[doc.kind]].some(value => value.toLowerCase().includes(filter)));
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
    return emptyState('library', 'Your library is empty', 'Add a file or a public link to get started.',
      '<button type="button" class="primary" data-import>' + icon('plus', 18) + ' Add document</button>');
  }
  const hero = !filter && view === 'library' && reading[0] ? featured(reading[0]) : '';
  const name = filter ? 'Search results' : view === 'library' ? 'All documents' : 'Currently reading';
  return hero + '<section class="shelf" aria-labelledby="shelf-heading"><div class="shelf-heading">'
    + '<h2 id="shelf-heading">' + name + '</h2><span>' + listing.length + ' '
    + (listing.length === 1 ? 'document' : 'documents') + '</span></div><div class="documents">'
    + listing.map(documentCard).join('') + '</div></section>';
}
