import { icon, safe } from './ui.js';
import { appearanceControl } from './appearance.js';

export function loginLayout(options = {}, signingUp = false, googleError = false) {
  const setupRequired = Boolean(options.setup_required);
  const heading = signingUp ? 'Create an account' : 'Sign in';
  const alternate = signingUp ? '<a href="#sign-in">Sign in</a>' : '<a href="#sign-up">Create an account</a>';
  const google = options.google_signin
    ? '<a href="/sign-in/google" class="secondary google-signin">Continue with Google</a>' : '';
  const setup = '<p class="account-help">Run <code>python app.py --set-owner-password</code> on the server to create the owner account.</p>';
  return '<main class="signin"><div class="signin-frame"><div class="signin-art" aria-hidden="true"></div>'
    + '<section class="signin-card" aria-labelledby="signin-title">'
    + '<div class="signin-brand"><div class="brand"><img src="/static/assets/folio.svg" alt="" width="39" height="39">Folio</div>'
    + appearanceControl() + '</div><h1 id="signin-title">' + heading + '</h1>'
    + (setupRequired ? setup : '<form id="' + (signingUp ? 'signup-form' : 'signin-form') + '" class="account-fields">'
      + '<label class="form-field">Username<input name="username" required autocomplete="username" maxlength="32" autocapitalize="none"></label>'
      + '<label class="form-field">Password<input name="password" type="password" required maxlength="128"'
      + (signingUp ? ' minlength="12" autocomplete="new-password"' : ' autocomplete="current-password"') + '></label>'
      + (signingUp ? '<p class="form-hint">Use at least 12 characters.</p>' : '')
      + '<p class="form-error" role="alert"' + (googleError ? '>Google sign-in couldn’t be completed. Try again.' : ' hidden>')
      + '</p><button type="submit" class="primary">' + (signingUp ? 'Sign up' : 'Sign in') + '</button></form>'
      + google + (options.signup_enabled ? '<p class="signin-alternate">' + alternate + '</p>' : ''))
    + '</section></div></main>';
}

export function accountContent(user) {
  if (user.has_password === false) {
    return '<section class="account-panel"><h2>Google sign-in</h2><p>Signed in as ' + safe(user.username) + '.</p></section>';
  }
  return '<section class="account-panel"><h2>Change password</h2><p>Signed in as ' + safe(user.username) + '.</p>'
    + '<form id="password-form" class="account-fields">'
    + '<label class="form-field">Current password<input name="current" type="password" required autocomplete="current-password" maxlength="128"></label>'
    + '<label class="form-field">New password<input name="password" type="password" required minlength="12" maxlength="128" autocomplete="new-password"></label>'
    + '<p class="form-hint">Use at least 12 characters.</p><p class="form-error" role="alert" hidden></p>'
    + '<button type="submit" class="primary">Save password</button></form></section>';
}

export function localDate(seconds) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(seconds * 1000));
}

export function ownerContent(overview) {
  const list = overview.readers.map(reader => '<article class="reader-account"><div class="reader-account-info"><strong>'
    + safe(reader.username) + '</strong><span>' + (reader.moderator ? 'Moderator' : 'Reader')
    + ' · ' + (reader.active ? 'Active' : 'Disabled')
    + ' · ' + (reader.last_login ? 'Last signed in ' + localDate(reader.last_login) : 'No sign-ins yet') + '</span></div>'
    + '<div class="reader-account-actions"><button type="button" class="secondary" data-reader-access="' + reader.id + '" data-active="'
    + !reader.active + '">' + (reader.active ? 'Disable' : 'Enable') + '</button>'
    + '<button type="button" class="secondary" data-reader-access="' + reader.id + '" data-moderator="'
    + !reader.moderator + '">' + (reader.moderator ? 'Remove moderator' : 'Make moderator') + '</button></div>'
    + '<details class="reset-reader"><summary>Reset password</summary>'
    + '<form class="account-fields" data-reset-reader="' + reader.id + '"><label class="form-field">New password'
    + '<input name="password" type="password" required minlength="12" maxlength="128" autocomplete="new-password"></label>'
    + '<p class="form-error" role="alert" hidden></p><button type="submit" class="secondary">Save password</button>'
    + '</form></details></article>').join('');
  return '<div class="owner-overview"><div class="overview-stat"><strong>' + overview.shared_count
    + '</strong><span>Shared documents</span></div><div class="overview-stat"><strong>' + overview.readers.length
    + '</strong><span>Reader accounts</span></div></div>'
    + '<div class="owner-columns"><section class="account-panel"><h2>Create reader account</h2>'
    + '<form id="new-reader-form" class="account-fields">'
    + '<label class="form-field">Username<input name="username" required minlength="3" maxlength="32" autocapitalize="none" autocomplete="off"></label>'
    + '<label class="form-field">Password<input name="password" type="password" required minlength="12" maxlength="128" autocomplete="new-password"></label>'
    + '<p class="form-hint">Use at least 12 characters. Share the credentials privately with this reader.</p>'
    + '<p class="form-error" role="alert" hidden></p><button type="submit" class="primary">'
    + icon('plus', 17) + ' Create account</button></form></section>'
    + '<section class="account-panel"><h2>Reader accounts</h2>'
    + (list ? '<div class="reader-accounts">' + list + '</div>' : '<p>No reader accounts yet.</p>')
    + '</section></div>';
}
