const line = (variant = '') => '<div class="skeleton ske-line ' + variant + '"></div>';

function status(message, content) {
  return '<div class="loading-skeleton" role="status"><span class="loading-label">' + message
    + '</span><div aria-hidden="true">' + content + '</div></div>';
}

export function readerSkeleton() {
  return status('Opening document…', '<div class="reader-skeleton"><div class="reader-skeleton-header">'
    + line('ske-short') + line('ske-mid') + line('ske-short') + '</div><div class="reader-skeleton-page">'
    + line('ske-short') + line('ske-title') + (line() + line() + line('ske-mid')).repeat(4) + '</div></div>');
}

export function sectionSkeleton() {
  return status('Loading section…', '<div class="section-placeholder">'
    + line('ske-title') + (line() + line() + line('ske-mid')).repeat(3) + '</div>');
}

export function librarySkeleton(view) {
  if (['requests', 'bookmarks', 'highlights', 'account', 'owner'].includes(view)) {
    return status(view === 'requests' ? 'Loading book requests…' : 'Loading your library…', '<div class="skeleton-rows">'
      + ('<div class="skeleton-row">' + line('ske-mid') + line() + line('ske-short') + '</div>').repeat(3) + '</div>');
  }
  const hero = view === 'library' ? '<div class="featured feature-placeholder"><div class="featured-copy">'
    + line('ske-short') + line('ske-title') + line('ske-mid') + '</div><div class="skeleton"></div></div>' : '';
  return status('Loading documents…', hero + '<div class="documents skeleton-documents">'
    + ('<div class="skeleton-card"><div class="skeleton skeleton-cover"></div><div class="skeleton-card-copy">'
      + line('ske-mid') + line('ske-short') + '</div></div>').repeat(4) + '</div>');
}
