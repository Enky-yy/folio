import { icon } from './ui.js';

const storageKey = 'folio-appearance';
const modes = {
  light: { label: 'Light', icon: 'sun', browserColor: '#f5f1e7' },
  dark: { label: 'Dark', icon: 'moon', browserColor: '#1c241f' },
  read: { label: 'Read', icon: 'book', browserColor: '#eee3ca' },
};

function savedAppearance() {
  try {
    const saved = localStorage.getItem(storageKey);
    if (Object.hasOwn(modes, saved)) return saved;
    const previous = JSON.parse(localStorage.getItem('folio-reading-preferences') || '{}')?.theme;
    if (previous === 'sepia') return 'read';
    if (previous === 'dark') return 'dark';
  } catch { /* The default is available without browser storage. */ }
  return 'light';
}

let current = savedAppearance();

function rememberAppearance(mode) {
  try { localStorage.setItem(storageKey, mode); } catch { /* Keep the mode for the current page. */ }
}

function applyAppearance(mode) {
  current = mode;
  document.documentElement.dataset.appearance = mode;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', modes[mode].browserColor);
  document.querySelectorAll('[data-appearance-choice]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.appearanceChoice === mode));
  });
}

export function appearanceControl(placement = '') {
  return '<div class="appearance-control ' + placement + '" role="group" aria-label="Appearance">'
    + Object.entries(modes).map(([mode, option]) => '<button type="button" data-appearance-choice="' + mode
      + '" aria-pressed="' + (mode === current) + '" aria-label="' + option.label + ' mode" title="' + option.label + ' mode">'
      + icon(option.icon, 16) + '<span>' + option.label + '</span></button>').join('') + '</div>';
}

applyAppearance(current);
rememberAppearance(current);

document.addEventListener('click', event => {
  const button = event.target.closest?.('button[data-appearance-choice]');
  const mode = button?.dataset.appearanceChoice;
  if (!Object.hasOwn(modes, mode)) return;
  applyAppearance(mode);
  rememberAppearance(mode);
});

window.addEventListener('storage', event => {
  if (event.key === storageKey || event.key === null) applyAppearance(savedAppearance());
});
