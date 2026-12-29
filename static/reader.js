import { api, colors, icon, iconButton, progressBar, safe, toast } from './ui.js';
import { appearanceControl } from './appearance.js';
import { sectionSkeleton } from './skeletons.js';

const pdfPreference = 'folio-pdf-mode';
const viewPreference = 'folio-reading-preferences';

function preference(key, fallback) {
  try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; }
}

export function pdfViewPreference() {
  return preference(pdfPreference, 'original') === 'text' ? 'text' : 'original';
}

function store(key, value) {
  try { localStorage.setItem(key, value); } catch { /* Reading still works without local preferences. */ }
}

function formatting() {
  try { return JSON.parse(preference(viewPreference, '{}')) || {}; } catch { return {}; }
}

function position(section, block = 0, offset = 0) {
  return { section, block, offset };
}

function textNodes(element) {
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  return nodes;
}

function anchorOffset(element, node, offset) {
  const range = document.createRange();
  range.selectNodeContents(element);
  range.setEnd(node, offset);
  return range.toString().length;
}

function charRange(block, offset) {
  const range = document.createRange();
  const nodes = textNodes(block);
  if (!nodes.length) return range;
  for (const node of nodes) {
    if (offset < node.length) {
      range.setStart(node, offset);
      range.setEnd(node, offset + 1);
      return range;
    }
    offset -= node.length;
  }
  range.selectNodeContents(nodes.at(-1));
  range.collapse(false);
  return range;
}

function markedText(text, index, marks) {
  const ranges = marks.filter(mark => mark.start.block <= index && mark.end.block >= index).map(mark => ({
    left: mark.start.block === index ? mark.start.offset : 0,
    right: mark.end.block === index ? mark.end.offset : text.length,
    color: mark.color,
  }));
  if (!ranges.length) return safe(text);
  const points = [...new Set([0, text.length, ...ranges.flatMap(range => [range.left, range.right])])]
    .sort((a, b) => a - b);
  return points.slice(0, -1).map((start, i) => {
    const range = ranges.find(item => item.left <= start && item.right > start);
    const slice = safe(text.slice(start, points[i + 1]));
    return range ? '<mark class="mark-' + range.color + '">' + slice + '</mark>' : slice;
  }).join('');
}

export function openReader(root, data, markId, backView) {
  const doc = data.document;
  const outline = doc.outline;
  const sectionCount = doc.section_count;
  const chunkBlocks = doc.chunk_blocks;
  const blockStart = block => Math.floor(block / chunkBlocks) * chunkBlocks;
  const sectionKey = (section, first) => section + '/' + first;
  const sections = new Map();
  if (data.start_section) {
    const { index, block_start: first } = data.start_section;
    sections.set(sectionKey(index, first), data.start_section);
  }
  const fetching = new Map();
  const sectionRequests = new AbortController();
  let marks = data.marks;
  const isPdf = doc.kind === 'pdf';
  const target = marks.find(mark => mark.id === markId);
  let current = target?.start || doc.position || position(0);
  let index = current.section;
  let mode = target?.kind === 'highlight' || current.block || current.offset ? 'text' : pdfViewPreference();
  let panel = '';
  let selected = null;
  let bookmarkBusy = false;
  let saving = null;
  let sequence = 0;
  let pending = null;
  let active = true;
  let restoring = false;
  let saveTimer;
  let scrollFrame;
  let layoutVersion = 0;
  let completed = doc.progress === 100 && !target;
  const session = Date.now().toString(36) + Math.random().toString(36).slice(2);
  const initial = formatting();
  let fontSize = Number.isInteger(initial.fontSize) ? Math.max(16, Math.min(30, initial.fontSize)) : 21;
  const label = isPdf ? 'Page' : 'Section';
  const base = '/documents/' + encodeURIComponent(doc.id);
  const backLabel = backView === 'requests' ? 'Book requests' : 'Library';
  root.innerHTML = '<div class="reader-shell">'
    + '<header class="reader-header"><a class="reader-back" href="#' + backView + '" aria-label="Back to ' + backLabel + '">'
    + icon('back', 21) + '<span>' + backLabel + '</span></a><div class="reader-identity"><strong>' + safe(doc.title)
    + '</strong>' + (doc.author ? '<span>' + safe(doc.author) + '</span>' : '') + '</div>'
    + '<div class="reader-tools">' + iconButton('list', 'Contents', 'data-panel="contents" aria-expanded="false"')
    + '<button class="icon-button type-button" type="button" aria-label="Reading settings" title="Reading settings"'
    + ' aria-expanded="false" data-panel="settings">Aa</button>'
    + iconButton('bookmark', 'Add bookmark', 'data-bookmark aria-pressed="false"')
    + iconButton('panel', 'Saved passages', 'data-panel="saved" aria-expanded="false"')
    + '</div></header><div class="reader-body"><main class="reader-scroll" tabindex="0" aria-label="Document text">'
    + '<article id="reading-page" class="reading-page"></article></main>'
    + '<aside class="reader-panel" aria-label="Reader tools" hidden></aside></div>'
    + '<div class="selection-tools" role="group" aria-label="Highlight selection" hidden><span>'
    + icon('highlight', 17) + ' Highlight</span>' + colors.map(color =>
      '<button type="button" class="swatch mark-' + color + '" aria-label="Highlight in ' + color
      + '" title="' + color[0].toUpperCase() + color.slice(1) + '" data-color="' + color + '"></button>').join('')
    + iconButton('close', 'Clear selection', 'data-clear') + '</div>'
    + '<footer class="reader-footer"><div class="reader-bar"></div><div class="reader-controls">'
    + '<button type="button" class="secondary reader-step" data-step="-1">' + icon('back', 16)
    + '<span>Previous</span></button><span class="reader-location"></span>'
    + '<button type="button" class="secondary reader-step" data-step="1"><span>Next</span>'
    + icon('arrow', 16) + '</button></div></footer></div>';

  const shell = root.querySelector('.reader-shell');
  const scroll = shell.querySelector('.reader-scroll');
  const page = shell.querySelector('.reading-page');
  const side = shell.querySelector('.reader-panel');
  const selectionTools = shell.querySelector('.selection-tools');
  const bookmarkButton = shell.querySelector('[data-bookmark]');
  const nextButton = shell.querySelector('[data-step="1"]');
  const previousButton = shell.querySelector('[data-step="-1"]');
  const bar = shell.querySelector('.reader-bar');
  const location = shell.querySelector('.reader-location');
  let renderedProgress = -1;

  function loadSection(number, first) {
    const key = sectionKey(number, first);
    if (fetching.has(key)) return fetching.get(key);
    const url = base + '/sections/' + number + (first ? '?block=' + first : '');
    const load = api(url, { signal: sectionRequests.signal }).then(section => {
      sections.set(key, section);
      if (sections.size > 6) {
        const activeKey = sectionKey(index, blockStart(current.block));
        const oldest = [...sections.keys()].find(entry => entry !== activeKey);
        sections.delete(oldest);
      }
      return section;
    }).finally(() => fetching.delete(key));
    fetching.set(key, load);
    return load;
  }

  function activeChunk() {
    if (isPdf && mode === 'original') return null;
    return sections.get(sectionKey(index, blockStart(current.block)));
  }

  function updateStyle() {
    shell.style.setProperty('--read-size', fontSize + 'px');
  }

  function getAnchor() {
    if (restoring || (isPdf && mode === 'original')) return current;
    const top = scroll.getBoundingClientRect().top + 16;
    const blocks = [...page.querySelectorAll('.reading-block')];
    const visible = blocks.find(block => block.getBoundingClientRect().bottom >= top);
    if (!visible) return position(index, Number(blocks.at(-1)?.dataset.block ?? current.block));
    const bounds = visible.getBoundingClientRect();
    let offset = 0;
    if (bounds.top < top) {
      const hit = document.caretPositionFromPoint?.(bounds.left + Math.min(20, bounds.width / 2), top)
        || document.caretRangeFromPoint?.(bounds.left + Math.min(20, bounds.width / 2), top);
      const node = hit?.offsetNode || hit?.startContainer;
      if (node && visible.contains(node)) offset = anchorOffset(visible, node, hit.offset ?? hit.startOffset);
    }
    return position(index, Number(visible.dataset.block), offset);
  }

  function jumpTo(anchor) {
    if (!anchor.offset && anchor.block === blockStart(anchor.block)) {
      scroll.scrollTop = 0;
      return;
    }
    const block = page.querySelector('[data-block="' + anchor.block + '"]');
    if (!block) return;
    const rect = anchor.offset ? charRange(block, anchor.offset).getBoundingClientRect() : block.getBoundingClientRect();
    scroll.scrollTop += rect.top - scroll.getBoundingClientRect().top - 16;
  }

  function progress() {
    if (completed) return 100;
    const max = scroll.scrollHeight - scroll.clientHeight;
    const fraction = isPdf && mode === 'original' || max < 2 ? 0 : Math.min(1, scroll.scrollTop / max);
    const chunk = activeChunk();
    const within = chunk?.block_count ? (chunk.block_start + fraction * chunk.blocks.length) / chunk.block_count : fraction;
    return Math.max(0, Math.min(99, Math.floor((index + within) * 100 / sectionCount)));
  }

  function matchingBookmark() {
    return marks.find(mark => mark.kind === 'bookmark'
      && mark.start.section === current.section && mark.start.block === current.block);
  }

  function updateControls() {
    const pct = progress();
    if (pct !== renderedProgress) {
      bar.innerHTML = progressBar(pct);
      renderedProgress = pct;
    }
    const chunk = activeChunk();
    const part = chunk?.block_count > chunkBlocks
      ? ' · Part ' + (chunk.block_start / chunkBlocks + 1) + ' of ' + Math.ceil(chunk.block_count / chunkBlocks) : '';
    location.textContent = label + ' ' + (index + 1) + ' of ' + sectionCount + part + ' · ' + pct + '%';
    const hasBookmark = Boolean(matchingBookmark());
    bookmarkButton.setAttribute('aria-pressed', String(hasBookmark));
    bookmarkButton.setAttribute('aria-label', hasBookmark ? 'Remove bookmark' : 'Add bookmark');
    bookmarkButton.title = bookmarkButton.getAttribute('aria-label');
    bookmarkButton.disabled = restoring;
    previousButton.disabled = restoring || (index === 0 && !chunk?.block_start);
    const moreText = chunk && chunk.block_start + chunk.blocks.length < chunk.block_count;
    const last = index === sectionCount - 1 && !moreText;
    nextButton.disabled = restoring || (last && completed);
    nextButton.querySelector('span').textContent = last ? (completed ? 'Finished' : 'Finish') : 'Next';
  }

  async function flush(keepalive = false) {
    clearTimeout(saveTimer);
    if (saving && !keepalive) {
      await saving;
      if (pending) return flush();
      return;
    }
    if (!pending) return;
    const body = pending;
    pending = null;
    const operation = api(base + '/position', { method: 'PATCH', body, keepalive }).catch(error => {
      if (active && !pending && body.sequence === sequence) pending = body;
      if (active && !keepalive) toast('Reading position could not be saved. ' + error.message);
    });
    if (!keepalive) saving = operation;
    await operation;
    if (saving === operation) saving = null;
  }

  function queuePosition(immediate = false) {
    if (!active || restoring) return;
    current = getAnchor();
    updateControls();
    pending = { position: current, progress: progress(), session, sequence: ++sequence };
    clearTimeout(saveTimer);
    if (immediate) void flush();
    else saveTimer = setTimeout(() => void flush(), 300);
  }

  function clearSelection() {
    selected = null;
    selectionTools.hidden = true;
    document.getSelection()?.removeAllRanges();
  }

  function renderPage(anchor, save = true) {
    const version = ++layoutVersion;
    restoring = true;
    clearSelection();
    index = anchor.section;
    current = anchor;
    scroll.scrollTop = 0;
    const first = blockStart(anchor.block);
    const key = sectionKey(index, first);
    const section = sections.get(key);
    const usingOriginal = isPdf && mode === 'original';
    page.classList.toggle('pdf-original', usingOriginal);
    const views = isPdf ? '<div class="pdf-modes" role="group" aria-label="PDF view">'
      + '<button type="button" data-mode="original" aria-pressed="' + usingOriginal + '">Original</button>'
      + '<button type="button" data-mode="text" aria-pressed="' + !usingOriginal + '">Text view</button></div>' : '';
    if (usingOriginal) {
      page.innerHTML = views + '<div class="skeleton skeleton-pdf" role="status">'
        + '<span class="loading-label">Loading PDF page…</span></div>'
        + '<img class="pdf-page" alt="PDF page ' + (index + 1) + '" hidden>'
        + '<p class="pdf-error" hidden>Could not load this page. Try Text view.</p>';
      const image = page.querySelector('img');
      const skeleton = page.querySelector('.skeleton-pdf');
      const error = page.querySelector('.pdf-error');
      image.addEventListener('load', () => {
        skeleton.hidden = true;
        image.hidden = false;
      }, { once: true });
      image.addEventListener('error', () => {
        skeleton.hidden = true;
        error.hidden = false;
      }, { once: true });
      image.src = '/api' + base + '/page/' + index;
    } else if (!section) {
      page.innerHTML = views + sectionSkeleton();
      updateControls();
      void loadSection(index, first).then(() => {
        if (active && version === layoutVersion) renderPage(anchor, save);
      }, error => {
        if (!active || version !== layoutVersion) return;
        page.innerHTML = views + '<p class="reader-note" role="alert">' + safe(error.message) + '</p>'
          + '<button type="button" class="secondary section-retry" data-retry-section>Try again</button>';
      });
      return;
    } else {
      sections.delete(key);
      sections.set(key, section);
      const highlights = marks.filter(mark => mark.kind === 'highlight' && mark.start.section === index);
      const tags = { p: 'p', h: 'h2', quote: 'blockquote', code: 'pre', li: 'p' };
      page.innerHTML = views + '<div class="page-kicker">' + label + ' ' + (index + 1) + '</div>'
        + '<h1>' + safe(section.title) + '</h1>' + (section.blocks.length
          ? section.blocks.map((item, i) => {
            const tag = tags[item.kind] || 'p';
            const block = section.block_start + i;
            return '<' + tag + ' class="reading-block block-' + item.kind + '" data-block="' + block + '">'
              + markedText(item.text, block, highlights) + '</' + tag + '>';
          }).join('')
          : '<p class="reader-note">This page has no selectable text. You can read it in Original view.</p>');
    }
    updateControls();
    requestAnimationFrame(() => {
      if (!active || version !== layoutVersion) return;
      if (!usingOriginal) jumpTo(anchor);
      requestAnimationFrame(() => {
        if (!active || version !== layoutVersion) return;
        restoring = false;
        if (save) queuePosition(true);
        else updateControls();
      });
    });
  }

  function showPanel(next) {
    const anchor = getAnchor();
    panel = next;
    shell.querySelectorAll('.reader-tools [data-panel]').forEach(button => {
      button.setAttribute('aria-expanded', String(button.dataset.panel === panel));
    });
    side.hidden = !panel;
    if (!panel) {
      side.innerHTML = '';
      if (mode !== 'original' || !isPdf) jumpTo(anchor);
      return;
    }
    const titles = { contents: 'Contents', saved: 'Saved passages', settings: 'Reading settings' };
    let content;
    if (panel === 'contents') {
      const start = Math.max(0, Math.min(index - 12, sectionCount - 25));
      const entries = Array.from({ length: Math.min(25, sectionCount - start) }, (_, offset) => {
        const i = start + offset;
        return '<li><button type="button" data-section="' + i + '"' + (index === i ? ' aria-current="location"' : '')
          + '><span>' + (i + 1) + '</span>' + safe(outline[i] || label + ' ' + (i + 1)) + '</button></li>';
      });
      content = '<form class="reader-jump" data-section-jump><label for="section-number">Go to ' + label.toLowerCase()
        + '</label><div><input id="section-number" name="section" type="number" min="1" max="' + sectionCount
        + '" placeholder="' + (index + 1) + '" required><button type="submit" class="secondary">Go</button></div></form>'
        + '<ol class="contents-list">' + entries.join('') + '</ol>';
    } else if (panel === 'settings') {
      content = '<div class="reading-preferences"><div><strong>Text size</strong><div class="size-controls">'
        + '<button class="secondary" type="button" aria-label="Smaller text" data-size="-1"' + (fontSize <= 16 ? ' disabled' : '') + '>A−</button>'
        + '<output>' + fontSize + '</output><button class="secondary" type="button" aria-label="Larger text" data-size="1"'
        + (fontSize >= 30 ? ' disabled' : '') + '>A+</button></div></div><div><strong>Appearance</strong>'
        + appearanceControl() + '</div>'
        + (isPdf ? '<p>Use Text view to apply the chosen appearance and text size to the document itself.</p>' : '') + '</div>';
    } else {
      content = marks.length ? '<div class="panel-marks">' + marks.map(mark =>
        '<div class="panel-mark"><button type="button" data-jump="' + mark.id + '"><span>'
        + icon(mark.kind, 16) + label + ' ' + (mark.start.section + 1)
        + '</span><strong class="' + (mark.color ? 'mark-' + mark.color : '') + '">'
        + safe(mark.quote) + '</strong></button>'
        + iconButton('trash', 'Remove ' + mark.kind, 'data-delete="' + mark.id + '"') + '</div>').join('') + '</div>'
        : '<p class="panel-empty">Bookmark your place or select text to save a highlight.</p>';
    }
    side.innerHTML = '<div class="panel-heading"><h2>' + titles[panel] + '</h2>'
      + iconButton('close', 'Close panel', 'data-panel=""') + '</div>' + content;
    if (mode !== 'original' || !isPdf) jumpTo(anchor);
  }

  function navigateTo(anchor, text = false) {
    completed = false;
    if (text) mode = 'text';
    renderPage(anchor);
    if (panel) showPanel(panel);
  }

  function step(direction) {
    if (restoring || (direction > 0 && completed)) return;
    const chunk = activeChunk();
    if (chunk) {
      const first = chunk.block_start + direction * chunkBlocks;
      if (first >= 0 && first < chunk.block_count) {
        navigateTo(position(index, first));
        return;
      }
    }
    const next = index + direction;
    if (next < 0) return;
    if (next >= sectionCount) {
      completed = true;
      queuePosition(true);
      toast('Marked as finished.');
      return;
    }
    navigateTo(position(next));
  }

  function observeSelection() {
    const selection = document.getSelection();
    if (!active || !selection || selection.isCollapsed || !selection.rangeCount) {
      if (!selectionTools.matches(':focus-within')) {
        selected = null;
        selectionTools.hidden = true;
      }
      return;
    }
    const range = selection.getRangeAt(0);
    const blockOf = node => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement)?.closest('.reading-block');
    const start = blockOf(range.startContainer);
    const end = blockOf(range.endContainer);
    if (!page.contains(start) || !page.contains(end) || !selection.toString().trim()) {
      selected = null;
      selectionTools.hidden = true;
      return;
    }
    selected = {
      start: position(index, Number(start.dataset.block), anchorOffset(start, range.startContainer, range.startOffset)),
      end: position(index, Number(end.dataset.block), anchorOffset(end, range.endContainer, range.endOffset)),
    };
    selectionTools.hidden = false;
  }

  async function toggleBookmark() {
    if (bookmarkBusy) return;
    bookmarkBusy = true;
    try {
      current = getAnchor();
      const existing = matchingBookmark();
      if (existing) {
        await api('/marks/' + existing.id, { method: 'DELETE' });
        marks = marks.filter(mark => mark.id !== existing.id);
        toast('Bookmark removed.');
      } else {
        const mark = await api(base + '/marks', { method: 'POST', body: { kind: 'bookmark', start: current } });
        marks.unshift(mark);
        toast('Bookmark saved.');
      }
      if (active) {
        updateControls();
        if (panel === 'saved') showPanel(panel);
      }
    } catch (error) {
      toast(error.message);
    } finally {
      bookmarkBusy = false;
    }
  }

  selectionTools.addEventListener('pointerdown', event => {
    if (event.pointerType === 'mouse' && event.target.closest('button')) event.preventDefault();
  });
  shell.addEventListener('submit', event => {
    if (!event.target.matches('[data-section-jump]')) return;
    event.preventDefault();
    const number = event.target.elements.section.valueAsNumber;
    if (!Number.isInteger(number) || number < 1 || number > sectionCount) return;
    navigateTo(position(number - 1));
    if (matchMedia('(max-width: 720px)').matches) showPanel('');
  });
  shell.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    const settings = button.dataset;
    if ('panel' in settings) {
      const next = settings.panel === panel ? '' : settings.panel;
      showPanel(next);
      if (next && matchMedia('(max-width: 720px)').matches) side.querySelector('button')?.focus();
    } else if ('step' in settings) {
      step(Number(settings.step));
    } else if ('retrySection' in settings) {
      renderPage(current);
    } else if ('section' in settings) {
      const anchor = position(Number(settings.section));
      navigateTo(anchor);
      if (matchMedia('(max-width: 720px)').matches) showPanel('');
    } else if ('mode' in settings && mode !== settings.mode) {
      mode = settings.mode;
      store(pdfPreference, mode);
      renderPage(position(index));
    } else if ('bookmark' in settings) {
      void toggleBookmark();
    } else if ('jump' in settings) {
      const mark = marks.find(item => item.id === settings.jump);
      if (!mark) return;
      navigateTo(mark.start, mark.kind === 'highlight' || mark.start.block > 0 || mark.start.offset > 0);
      if (matchMedia('(max-width: 720px)').matches) showPanel('');
    } else if ('size' in settings) {
      const anchor = getAnchor();
      fontSize += Number(settings.size);
      store(viewPreference, JSON.stringify({ fontSize }));
      updateStyle();
      showPanel(panel);
      jumpTo(anchor);
    } else if ('clear' in settings) {
      clearSelection();
    } else if ('color' in settings && selected) {
      const chosen = { ...selected, color: settings.color, kind: 'highlight' };
      clearSelection();
      try {
        const mark = await api(base + '/marks', { method: 'POST', body: chosen });
        marks.unshift(mark);
        if (active && index === chosen.start.section && (!isPdf || mode === 'text')) renderPage(getAnchor(), false);
        if (active && panel === 'saved') showPanel(panel);
        toast('Highlight saved.');
      } catch (error) {
        toast(error.message);
      }
    } else if ('delete' in settings) {
      try {
        await api('/marks/' + settings.delete, { method: 'DELETE' });
        marks = marks.filter(mark => mark.id !== settings.delete);
        if (active) {
          renderPage(getAnchor(), false);
          showPanel(panel);
        }
        toast('Saved passage removed.');
      } catch (error) {
        toast(error.message);
      }
    }
  });

  function keyboard(event) {
    if (event.key === 'Escape' && panel) showPanel('');
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey
        || event.target.closest?.('button, input, a, textarea, select') || selected) return;
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    step(event.key === 'ArrowLeft' ? -1 : 1);
  }

  function onScroll() {
    if (restoring || scrollFrame) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = null;
      queuePosition();
    });
  }
  function onExit() {
    if (scrollFrame) queuePosition();
    void flush(true);
  }
  updateStyle();
  renderPage(current);
  scroll.addEventListener('scroll', onScroll, { passive: true });
  document.addEventListener('selectionchange', observeSelection);
  document.addEventListener('keydown', keyboard);
  window.addEventListener('pagehide', onExit);
  return async () => {
    active = false;
    sectionRequests.abort();
    document.removeEventListener('selectionchange', observeSelection);
    document.removeEventListener('keydown', keyboard);
    window.removeEventListener('pagehide', onExit);
    scroll.removeEventListener('scroll', onScroll);
    cancelAnimationFrame(scrollFrame);
    await flush();
  };
}
