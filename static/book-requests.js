import { localDate } from './accounts.js';
import { emptyState, icon, readerLink, safe } from './ui.js';

const statuses = { all: 'All statuses', pending: 'Pending', published: 'Published', declined: 'Declined' };

function requestCard(item, moderator) {
  const id = safe(item.id);
  return '<article class="request-card"><div class="request-card-heading"><h3>' + safe(item.title) + '</h3>'
    + '<span class="request-status request-' + safe(item.status) + '">' + statuses[item.status] + '</span></div>'
    + '<p class="request-meta">' + (item.author ? safe(item.author) + ' · ' : '')
    + (moderator ? 'Requested by ' + safe(item.requester) + ' · ' : '') + safe(localDate(item.created_at)) + '</p>'
    + (item.note ? '<p class="request-note">' + safe(item.note) + '</p>' : '')
    + '<div class="request-actions">'
    + (item.document_id ? '<a class="secondary" href="' + readerLink(item.document_id) + '">Read book ' + icon('arrow', 16) + '</a>' : '')
    + (moderator && item.status === 'pending'
      ? '<button type="button" class="primary" data-import="shared" data-book-request="' + id
        + '" data-request-title="' + safe(item.title) + '">' + icon('upload', 16) + ' Publish book</button>'
        + '<button type="button" class="secondary" data-request-status="declined" data-request-id="' + id + '">Decline</button>'
      : '')
    + (moderator && item.status === 'declined'
      ? '<button type="button" class="secondary" data-request-status="pending" data-request-id="' + id + '">Reopen</button>' : '')
    + '</div></article>';
}

export function requestContent(items, user, status) {
  const moderator = user.role === 'owner' || user.role === 'moderator';
  const form = '<section class="account-panel"><h2>New book request</h2>'
    + '<form id="book-request-form" class="account-fields">'
    + '<label class="form-field">Book title<input name="title" required maxlength="180"></label>'
    + '<label class="form-field">Author <span class="field-optional">(optional)</span><input name="author" maxlength="120"></label>'
    + '<label class="form-field">Notes <span class="field-optional">(optional)</span>'
    + '<textarea name="note" maxlength="1000" rows="3" placeholder="Edition, publisher, or a link"></textarea></label>'
    + '<p class="form-error" role="alert" hidden></p><button type="submit" class="primary">'
    + icon('plus', 17) + ' Submit request</button></form></section>';
  return '<div class="request-layout' + (moderator ? ' request-queue' : '') + '">' + (moderator ? '' : form)
    + '<section aria-labelledby="request-list-title"><div class="request-list-heading"><h2 id="request-list-title">'
    + (moderator ? 'Request queue' : 'My requests') + '</h2>'
    + '<select id="request-filter" aria-label="Filter requests by status">'
    + Object.entries(statuses).map(([value, label]) => '<option value="' + value + '"'
      + (value === status ? ' selected' : '') + '>' + label + '</option>').join('')
    + '</select></div>'
    + (items.length ? '<div class="request-list">' + items.map(item => requestCard(item, moderator)).join('') + '</div>'
      : emptyState('book', status === 'all' ? 'No book requests yet' : 'No requests with this status',
        status === 'all' ? (moderator ? 'New reader requests will appear here.' : 'Send a title to the moderators to get started.')
          : 'Choose another status to see more requests.'))
    + '</section></div>';
}
