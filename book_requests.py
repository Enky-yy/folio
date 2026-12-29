"""Book requests and publication decisions for the shared library."""

from flask import abort, g, jsonify, request

from auth import can_moderate, require_moderator
from request_inputs import MAX_SQLITE_ID, json_body, query_args
from storage import connect

REQUEST_STATUSES = ("all", "pending", "published", "declined")


def validated_text(value, field, limit, *, required=False):
    text = value.get(field, "")
    if not isinstance(text, str):
        abort(400, f"Enter text for the {field}.")
    text = text.strip()
    if required and not text:
        abort(400, "Enter a book title.")
    if len(text) > limit:
        abort(400, f"Use at most {limit} characters for the {field}.")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        abort(400, f"Use valid text for the {field}.")
    return text


def pending_request(db, request_id):
    row = db.execute("SELECT status FROM book_requests WHERE id = ?", (request_id,)).fetchone()
    if row is None:
        abort(404, "That book request could not be found.")
    if row["status"] != "pending":
        abort(409, "This request has already been reviewed. Reload the request queue.")


def publish_request(db, request_id, document_id):
    if not db.execute(
        """UPDATE book_requests SET status = 'published', document_id = ?
           WHERE id = ? AND status = 'pending'""",
        (document_id, request_id),
    ).rowcount:
        abort(409, "This request has already been reviewed. Reload the request queue.")


def register_book_requests(app, path):
    @app.get("/api/book-requests")
    def list_book_requests():
        status = query_args("status").get("status", "all")
        if status not in REQUEST_STATUSES:
            abort(400, "Choose a valid request status.")
        with connect(path) as db:
            items = db.execute(
                """SELECT b.id, b.title, b.author, b.note, b.status, b.created_at,
                          b.document_id, u.username AS requester
                   FROM book_requests b JOIN users u ON u.id = b.user_id
                   WHERE (b.user_id = ? OR ?) AND (? = 'all' OR b.status = ?)
                   ORDER BY (b.status = 'pending') DESC, b.created_at DESC, b.id DESC""",
                (g.account["id"], can_moderate(g.account), status, status),
            ).fetchall()
        return jsonify(requests=[dict(item) for item in items])

    @app.post("/api/book-requests")
    def add_book_request():
        request.max_content_length = 16 * 1024
        value = json_body()
        title = validated_text(value, "title", 180, required=True)
        author = validated_text(value, "author", 120)
        note = validated_text(value, "note", 1000)
        with connect(path) as db:
            result = db.execute(
                "INSERT INTO book_requests (user_id, title, author, note) VALUES (?, ?, ?, ?)",
                (g.account["id"], title, author, note),
            )
        return jsonify(id=result.lastrowid), 201

    @app.patch("/api/book-requests/<int:request_id>")
    def update_book_request(request_id):
        require_moderator()
        if not 1 <= request_id <= MAX_SQLITE_ID:
            abort(404, "That book request could not be found.")
        request.max_content_length = 16 * 1024
        status = json_body().get("status")
        if status not in ("declined", "pending"):
            abort(400, "Choose decline or reopen.")
        current = "pending" if status == "declined" else "declined"
        with connect(path) as db:
            updated = db.execute(
                "UPDATE book_requests SET status = ? WHERE id = ? AND status = ?",
                (status, request_id, current),
            )
            if not updated.rowcount:
                if db.execute("SELECT 1 FROM book_requests WHERE id = ?", (request_id,)).fetchone() is None:
                    abort(404, "That book request could not be found.")
                abort(409, "The request status changed. Reload the request queue.")
        return "", 204
