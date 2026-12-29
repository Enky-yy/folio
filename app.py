"""Folio's shared library server."""

import argparse
import json
import os
import socket
import sqlite3
from contextlib import closing
from getpass import getpass
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from uuid import uuid4

from flask import Flask, abort, g, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from auth import (
    account_record,
    can_moderate,
    owner_account,
    register_auth,
    require_moderator,
    require_owner,
)
from book_requests import (
    pending_request,
    publish_request,
    register_book_requests,
)
from documents import (
    MAX_BYTES,
    DownloadHTTPError,
    fetch_document,
    import_document,
    pdf_image,
)
from documents import ImportError as DocumentImportError
from github import (
    GITHUB_DOWNLOAD_OPTIONS,
    GITHUB_MAX_BYTES,
    github_file_after_error,
    github_target,
    is_github_download,
    repository_files,
)
from google_signin import google_configuration
from request_inputs import MAX_SQLITE_ID, json_body, query_args
from storage import (
    DOCUMENT_VISIBLE,
    BlobReader,
    connect,
    document_access,
    initialize,
    read_documents,
    read_section,
    section_outline,
    write_document,
)

ROOT = Path(__file__).resolve().parent
COLORS = {"yellow", "green", "pink", "lilac"}
READER_BLOCKS = 32


def document_record(row):
    result = dict(row)
    result["position"] = json.loads(result["position"]) if result["position"] else None
    result["shared"] = bool(result["shared"])
    if result["shared"] and g.account["role"] != "owner":
        result["source"] = ""
    return result


def mark_record(row):
    result = dict(row)
    result.pop("user_id", None)
    result["start"] = json.loads(result["start"])
    result["end"] = json.loads(result["end"]) if result["end"] else None
    return result


def document_row(db, identifier):
    row = read_documents(db, g.account, identifier)
    if row is None:
        abort(404, "This document is unavailable or has expired.")
    return row


def section_anchor(value, section, blocks):
    if not isinstance(value, dict):
        abort(400, "This reading location could not be saved.")
    sec, index, offset = (value.get(key) for key in ("section", "block", "offset"))
    if (type(sec) is not int or sec != section
            or type(index) is not int or type(offset) is not int):
        abort(400, "This reading location could not be saved.")
    if not blocks and (index == 0 and offset == 0):
        return {"section": sec, "block": 0, "offset": 0}
    if not 0 <= index < len(blocks) or offset < 0:
        abort(400, "This reading location could not be saved.")
    # Browser Range offsets count UTF-16 code units.
    if offset > len(blocks[index]["text"].encode("utf-16-le")) // 2:
        abort(400, "This reading location could not be saved.")
    return {"section": sec, "block": index, "offset": offset}


def read_anchor(db, value, document, *, include_text=True):
    index = value.get("section") if isinstance(value, dict) else None
    if type(index) is not int or not 0 <= index < document["section_count"]:
        abort(400, "This reading location could not be saved.")
    if not include_text and value.get("block") == 0 and value.get("offset") == 0:
        return section_anchor(value, index, []), None
    section = read_section(db, document["id"], index)
    if section is None:
        abort(404, "This section is unavailable.")
    return section_anchor(value, index, section["blocks"]), section


def reading_window(section, block=0):
    start = block // READER_BLOCKS * READER_BLOCKS
    count = len(section["blocks"])
    if block >= max(1, count):
        abort(404, "This part of the section is unavailable.")
    return {"title": section["title"], "blocks": section["blocks"][start:start + READER_BLOCKS],
            "block_start": start, "block_count": count}


def selection_text(start, end, blocks):
    if (start["section"] != end["section"]
            or (start["block"], start["offset"]) >= (end["block"], end["offset"])):
        abort(400, "Select some text within one section.")
    selected = []
    for index in range(start["block"], end["block"] + 1):
        content = blocks[index]["text"].encode("utf-16-le")
        left = start["offset"] * 2 if index == start["block"] else 0
        right = end["offset"] * 2 if index == end["block"] else len(content)
        selected.append(content[left:right].decode("utf-16-le", errors="replace"))
    return "\n".join(selected).strip()


def trusted_hosts():
    hosts = {"localhost", "127.0.0.1", "[::1]", socket.gethostname()}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect(("192.0.2.1", 80))
            hosts.add(route.getsockname()[0])
    except OSError:
        pass
    return hosts


def create_app(database=None, allowed_hosts=()):
    app = Flask(__name__)
    path = Path(database or os.environ.get("FOLIO_DB", ROOT / "data" / "folio.sqlite3"))
    render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
    password = os.environ.get("FOLIO_PASSWORD")
    github_token = os.environ.get("FOLIO_GITHUB_TOKEN", "").strip()
    signup_enabled = os.environ.get("FOLIO_ALLOW_SIGNUP", "1").strip().lower() not in {"0", "false", "no"}
    google = google_configuration(render_host)
    extra_hosts = {host.strip() for host in os.environ.get("FOLIO_ALLOWED_HOSTS", "").split(",") if host.strip()}
    if render_host:
        extra_hosts.add(render_host)
    initialize(path)
    if not owner_account(path, password) and render_host:
        raise RuntimeError("Set FOLIO_PASSWORD to create your Folio owner account on Render.")
    read_db = path.resolve().as_uri() + "?mode=ro"
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_BYTES + 1024 * 1024,
        TRUSTED_HOSTS=list(trusted_hosts().union(allowed_hosts, extra_hosts)),
    )

    register_auth(app, path, secure=bool(render_host or (google and google.secure)),
                  google=google, signup_enabled=signup_enabled)
    register_book_requests(app, path)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/") or request.path.startswith("/sign-in/") or request.endpoint == "health":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            message = "This file exceeds the 25 MB limit." if error.code == 413 and request.endpoint == "add_document" else error.description
            return jsonify(error=message), error.code
        return error

    @app.errorhandler(DocumentImportError)
    def import_error(error):
        return jsonify(error=str(error)), 400

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/healthz")
    def health():
        try:
            with closing(sqlite3.connect(read_db, uri=True, timeout=1)) as db:
                ready = db.execute("SELECT 1 FROM metadata WHERE key = 'samples'").fetchone() is not None
        except sqlite3.Error:
            ready = False
        return jsonify(status="ok" if ready else "unavailable"), 200 if ready else 503

    @app.get("/api/library")
    def library():
        user = g.account
        with connect(path) as db:
            docs = read_documents(db, user)
            marks = db.execute(
                f"""SELECT m.* FROM marks m JOIN documents d ON d.id = m.document_id
                    WHERE m.user_id = ? AND {DOCUMENT_VISIBLE}
                    ORDER BY m.created_at DESC, m.rowid DESC""",
                (user["id"], *document_access(user)),
            ).fetchall()
        return jsonify(documents=[document_record(row) for row in docs],
                       marks=[mark_record(row) for row in marks], user=account_record(user))

    @app.post("/api/import")
    def add_document():
        arguments = query_args("scope", "book_request")
        user = g.account
        require_moderator()
        if arguments.get("scope") != "shared":
            abort(400, "Choose the shared library explicitly to publish a document.")
        book_request_id = None
        if "book_request" in arguments:
            value = arguments["book_request"]
            if len(value) > 19 or not value.isascii() or not value.isdecimal():
                abort(400, "Choose a valid request to publish to the shared library.")
            book_request_id = int(value)
            if not 1 <= book_request_id <= MAX_SQLITE_ID:
                abort(400, "Choose a valid request to publish to the shared library.")
            with connect(path) as db:
                pending_request(db, book_request_id)
        if request.is_json:
            url = json_body().get("url")
            if not isinstance(url, str) or not url.strip():
                abort(400, "Enter a public web address.")
            url, repository = github_target(url.strip())
            token = github_token if user["role"] == "owner" else ""
            if repository:
                return jsonify(repository_files(repository, token, max_bytes=GITHUB_MAX_BYTES))
            download_options = GITHUB_DOWNLOAD_OPTIONS if is_github_download(url) else {}
            max_bytes = download_options.get("max_bytes", MAX_BYTES)
            try:
                download = fetch_document(url, **download_options)
            except DownloadHTTPError as error:
                download = github_file_after_error(url, token, error, max_bytes=max_bytes)
                if download is None:
                    raise
            data, mime, charset, final_url = download
            parsed = urlsplit(final_url)
            name = PurePosixPath(parsed.path).name or parsed.hostname
            document = import_document(data, name, mime, charset, final_url, max_bytes=max_bytes)
        else:
            upload = request.files.get("file")
            if upload is None or not upload.filename:
                abort(400, "Choose a file to add.")
            document = import_document(upload.stream.read(MAX_BYTES + 1), upload.filename, upload.mimetype)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            if user["role"] != "owner":
                publisher = db.execute("SELECT role, moderator FROM users WHERE id = ? AND active = 1",
                                       (user["id"],)).fetchone()
                if publisher is None or not can_moderate(publisher):
                    abort(403, "This action requires moderator access.")
            existing = None
            if document["source"]:
                existing = db.execute(
                    "SELECT id FROM documents WHERE source = ? AND shared = 1",
                    (document["source"],),
                ).fetchone()
            identifier = existing["id"] if existing else write_document(db, document, owner_id=user["id"], shared=True)
            if book_request_id is not None:
                publish_request(db, book_request_id, identifier)
        if existing:
            return jsonify(id=identifier, existing=True)
        return jsonify(id=identifier), 201

    def document_marks(db, identifier):
        rows = db.execute(
            "SELECT * FROM marks WHERE document_id = ? AND user_id = ? ORDER BY created_at DESC, rowid DESC",
            (identifier, g.account["id"]),
        ).fetchall()
        return [mark_record(row) for row in rows]

    @app.get("/api/documents/<identifier>")
    @app.get("/api/documents/<identifier>/reader")
    def get_reader(identifier):
        arguments = query_args("mark", "view")
        mark_id = arguments.get("mark")
        view = arguments.get("view", "original")
        if view not in {"original", "text"}:
            abort(400, "Choose Original or Text view.")
        with connect(path) as db:
            db.execute("BEGIN")
            document = document_record(document_row(db, identifier))
            marks = document_marks(db, identifier)
            target = next((mark for mark in marks if mark["id"] == mark_id), None)
            position = target["start"] if target else document["position"]
            index = position["section"] if position else 0
            document["outline"] = [] if document["kind"] == "pdf" else section_outline(db, identifier)
            document["chunk_blocks"] = READER_BLOCKS
            start_section = None
            if (document["kind"] != "pdf" or view == "text" or (target and target["kind"] == "highlight")
                    or (position and (position["block"] or position["offset"]))):
                section = read_section(db, identifier, index)
                if section is None:
                    abort(404, "This section is unavailable.")
                start_section = {"index": index, **reading_window(section, position["block"] if position else 0)}
        return jsonify(document=document, marks=marks, start_section=start_section)

    @app.get("/api/documents/<identifier>/sections/<int:index>")
    def get_document_section(identifier, index):
        value = query_args("block").get("block", "0")
        if len(value) > 19 or not value.isascii() or not value.isdecimal() or int(value) > MAX_SQLITE_ID:
            abort(400, "Choose a valid reading position.")
        with connect(path) as db:
            db.execute("BEGIN")
            document = document_row(db, identifier)
            section = read_section(db, identifier, index) if index < document["section_count"] else None
        if section is None:
            abort(404, "This section is unavailable.")
        return jsonify(reading_window(section, int(value)))

    @app.get("/api/documents/<identifier>/page/<int:index>")
    def render_page(identifier, index):
        if index > MAX_SQLITE_ID:
            abort(404, "That PDF page is unavailable or has expired.")
        with connect(path) as db:
            db.execute("BEGIN")
            row = db.execute(
                f"""SELECT d.rowid FROM documents d WHERE d.id = ? AND d.kind = 'pdf'
                    AND d.binary IS NOT NULL AND d.section_count > ? AND {DOCUMENT_VISIBLE}""",
                (identifier, index, *document_access(g.account)),
            ).fetchone()
            if row is None:
                abort(404, "That PDF page is unavailable or has expired.")
            with db.blobopen("documents", "binary", row[0], readonly=True) as blob:
                image = pdf_image(BlobReader(blob), index)
        return send_file(image, mimetype="image/png")

    @app.patch("/api/documents/<identifier>/position")
    def update_position(identifier):
        value = json_body()
        progress, session, sequence = (value.get(key) for key in ("progress", "session", "sequence"))
        if (type(progress) is not int or not 0 <= progress <= 100
                or not isinstance(session, str) or not 1 <= len(session) <= 80
                or type(sequence) is not int or not 0 < sequence < 2**53):
            abort(400, "This reading location could not be saved.")
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            document = document_row(db, identifier)
            position, _ = read_anchor(db, value.get("position"), document, include_text=False)
            db.execute(
                """INSERT INTO reading_state (user_id, document_id, position, progress, read_at,
                                               position_session, position_sequence)
                   VALUES (?, ?, ?, ?, strftime('%Y-%m-%d %H:%M:%f', 'now'), ?, ?)
                   ON CONFLICT(user_id, document_id) DO UPDATE SET
                       position = excluded.position, progress = excluded.progress,
                       read_at = excluded.read_at, position_session = excluded.position_session,
                       position_sequence = excluded.position_sequence
                   WHERE reading_state.position_session IS NOT excluded.position_session
                      OR reading_state.position_sequence < excluded.position_sequence""",
                (g.account["id"], identifier, json.dumps(position), progress, session, sequence),
            )
        return "", 204

    @app.post("/api/documents/<identifier>/marks")
    def add_mark(identifier):
        value = json_body()
        kind = value.get("kind")
        if kind not in ("bookmark", "highlight"):
            abort(400, "Choose a bookmark or highlight.")
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            document = document_row(db, identifier)
            start, section = read_anchor(db, value.get("start"), document)
            blocks = section["blocks"]
            if kind == "highlight":
                end = section_anchor(value.get("end"), start["section"], blocks)
                color = value.get("color")
                if not isinstance(color, str) or color not in COLORS:
                    abort(400, "Choose a highlight color.")
                quote = selection_text(start, end, blocks)
                if not 0 < len(quote) <= 4000:
                    abort(400, "Select between 1 and 4,000 characters to highlight.")
            else:
                end, color = None, None
                quote = blocks[start["block"]]["text"][:180] if blocks else section["title"]
            mark_id = uuid4().hex
            db.execute(
                """INSERT INTO marks (id, document_id, kind, start, end, quote, color, user_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (mark_id, identifier, kind, json.dumps(start), json.dumps(end) if end else None,
                 quote, color, g.account["id"]),
            )
            row = db.execute("SELECT * FROM marks WHERE id = ?", (mark_id,)).fetchone()
        return jsonify(mark_record(row)), 201

    @app.delete("/api/marks/<identifier>")
    def delete_mark(identifier):
        with connect(path) as db:
            db.execute(
                f"""DELETE FROM marks WHERE id = ? AND user_id = ?
                    AND document_id IN (SELECT d.id FROM documents d WHERE {DOCUMENT_VISIBLE})""",
                (identifier, g.account["id"], *document_access(g.account)),
            )
        return "", 204

    @app.delete("/api/documents/<identifier>")
    def delete_document(identifier):
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            doc = document_row(db, identifier)
            if doc["shared"]:
                require_owner()
            db.execute("DELETE FROM documents WHERE id = ?", (identifier,))
        return "", 204

    return app


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Run your Folio library.")
    cli.add_argument("--host", default="127.0.0.1")
    cli.add_argument("--port", default=8000, type=int)
    cli.add_argument("--allow-host", action="append", default=[], help="Additional hostname or IP for this server.")
    cli.add_argument("--database", type=Path, help="Path to the SQLite library.")
    cli.add_argument("--set-owner-password", action="store_true", help="Create or reset the owner password.")
    args = cli.parse_args()
    if args.set_owner_password:
        path = Path(args.database or os.environ.get("FOLIO_DB", ROOT / "data" / "folio.sqlite3"))
        password = getpass("New password for folio: ")
        if password != getpass("Confirm password: "):
            cli.error("The passwords do not match.")
        initialize(path)
        try:
            owner_account(path, password, reset=True)
        except ValueError as error:
            cli.error(str(error))
        print("The owner password is ready. Sign in as folio.")
        raise SystemExit(0)
    app = create_app(args.database, allowed_hosts=[args.host, *args.allow_host])
    app.run(host=args.host, port=args.port)
