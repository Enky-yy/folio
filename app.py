"""Folio's personal library server."""

import argparse
import json
import os
import socket
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath
from secrets import compare_digest
from urllib.parse import urlsplit
from uuid import uuid4

from flask import Flask, abort, jsonify, request, send_file
from werkzeug.datastructures import WWWAuthenticate
from werkzeug.exceptions import HTTPException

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
    github_file_after_error,
    github_target,
    is_github_download,
    repository_files,
)
from samples import SAMPLES

ROOT = Path(__file__).resolve().parent
COLORS = {"yellow", "green", "pink", "lilac"}
LIST_FIELDS = """id, title, author, kind, source, cover, section_count, added_at, read_at,
                 position, progress"""


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def write_document(db, document):
    identifier = document.get("id") or uuid4().hex
    sections = document["sections"]
    db.execute(
        """INSERT INTO documents (id, title, author, kind, source, cover, sections, section_count, binary)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (identifier, document["title"], document["author"], document["kind"], document["source"],
         document.get("cover", ""), json.dumps(sections, ensure_ascii=False), len(sections), document["binary"]),
    )
    return identifier


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL,
                kind TEXT NOT NULL, source TEXT NOT NULL, cover TEXT NOT NULL,
                sections TEXT NOT NULL, section_count INTEGER NOT NULL, binary BLOB,
                added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, read_at TEXT,
                position TEXT, progress INTEGER NOT NULL DEFAULT 0,
                position_session TEXT, position_sequence INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS marks (
                id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                kind TEXT NOT NULL, start TEXT NOT NULL, end TEXT, quote TEXT NOT NULL,
                color TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY);
        """)
        seeded = db.execute("INSERT OR IGNORE INTO metadata VALUES ('samples')").rowcount
        if seeded:
            for document in SAMPLES:
                write_document(db, document)
            db.execute(
                """UPDATE documents SET position = ?, progress = 25, read_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (json.dumps({"section": 1, "block": 0, "offset": 0}), SAMPLES[0]["id"]),
            )


def document_record(row):
    result = dict(row)
    result["position"] = json.loads(result["position"]) if result["position"] else None
    if "sections" in result:
        result["sections"] = json.loads(result["sections"])
    return result


def mark_record(row):
    result = dict(row)
    result["start"] = json.loads(result["start"])
    result["end"] = json.loads(result["end"]) if result["end"] else None
    return result


def document_row(db, identifier, include_sections=False):
    fields = LIST_FIELDS + (", sections" if include_sections else "")
    row = db.execute(f"SELECT {fields} FROM documents WHERE id = ?", (identifier,)).fetchone()
    if row is None:
        abort(404, "This document is no longer in the library.")
    return row


def json_body():
    value = request.get_json()
    if not isinstance(value, dict):
        abort(400, "Send a valid JSON object.")
    return value


def anchor(value, sections):
    if not isinstance(value, dict):
        abort(400, "This reading location could not be saved.")
    sec, index, offset = (value.get(key) for key in ("section", "block", "offset"))
    if (type(sec) is not int or not 0 <= sec < len(sections)
            or type(index) is not int or type(offset) is not int):
        abort(400, "This reading location could not be saved.")
    blocks = sections[sec]["blocks"]
    if not blocks and (index == 0 and offset == 0):
        return {"section": sec, "block": 0, "offset": 0}
    if not 0 <= index < len(blocks) or offset < 0:
        abort(400, "This reading location could not be saved.")
    # Browser Range offsets count UTF-16 code units.
    if offset > len(blocks[index]["text"].encode("utf-16-le")) // 2:
        abort(400, "This reading location could not be saved.")
    return {"section": sec, "block": index, "offset": offset}


def selection_text(start, end, sections):
    if (start["section"] != end["section"]
            or (start["block"], start["offset"]) >= (end["block"], end["offset"])):
        abort(400, "Select some text within one section.")
    selected = []
    for index in range(start["block"], end["block"] + 1):
        content = sections[start["section"]]["blocks"][index]["text"].encode("utf-16-le")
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
    password = os.environ.get("FOLIO_PASSWORD", "").encode()
    github_token = os.environ.get("FOLIO_GITHUB_TOKEN", "").strip()
    if render_host and not password:
        raise RuntimeError("Set FOLIO_PASSWORD before running Folio on Render.")
    extra_hosts = {host.strip() for host in os.environ.get("FOLIO_ALLOWED_HOSTS", "").split(",") if host.strip()}
    if render_host:
        extra_hosts.add(render_host)
    initialize(path)
    read_db = path.resolve().as_uri() + "?mode=ro"
    app.config.update(
        MAX_CONTENT_LENGTH=MAX_BYTES + 1024 * 1024,
        TRUSTED_HOSTS=list(trusted_hosts().union(allowed_hosts, extra_hosts)),
    )

    @app.before_request
    def protect_library():
        if password and request.endpoint not in {None, "health"}:
            auth = request.authorization
            if (auth is None or auth.type != "basic" or auth.username != "folio"
                    or not compare_digest((auth.password or "").encode(), password)):
                response = jsonify(error="Sign in to your Folio library.")
                response.status_code = 401
                response.headers["WWW-Authenticate"] = str(WWWAuthenticate("basic", {"realm": "Folio", "charset": "UTF-8"}))
                response.headers["Cache-Control"] = "no-store"
                return response
        if request.method in {"POST", "PATCH", "DELETE"} and request.headers.get("X-Folio-Request") != "1":
            abort(403, "Open Folio in your browser to change your library.")

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.path.startswith("/api/") or request.endpoint == "health":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith("/api/"):
            message = "This file exceeds the 25 MB limit." if error.code == 413 else error.description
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
        with connect(path) as db:
            docs = db.execute(
                f"SELECT {LIST_FIELDS} FROM documents ORDER BY added_at DESC, rowid ASC"
            ).fetchall()
            marks = db.execute("SELECT * FROM marks ORDER BY created_at DESC, rowid DESC").fetchall()
        return jsonify(documents=[document_record(row) for row in docs], marks=[mark_record(row) for row in marks])

    @app.post("/api/import")
    def add_document():
        if request.is_json:
            url = json_body().get("url")
            if not isinstance(url, str) or not url.strip():
                abort(400, "Enter a public web address.")
            url, repository = github_target(url.strip())
            if repository:
                return jsonify(repository_files(repository, github_token))
            download_options = GITHUB_DOWNLOAD_OPTIONS if is_github_download(url) else {}
            try:
                download = fetch_document(url, **download_options)
            except DownloadHTTPError as error:
                download = github_file_after_error(url, github_token, error)
                if download is None:
                    raise
            data, mime, charset, final_url = download
            name = PurePosixPath(urlsplit(final_url).path).name or urlsplit(final_url).hostname
            document = import_document(data, name, mime, charset, final_url,
                                       max_bytes=download_options.get("max_bytes", MAX_BYTES))
        else:
            upload = request.files.get("file")
            if upload is None or not upload.filename:
                abort(400, "Choose a file to add.")
            document = import_document(upload.stream.read(MAX_BYTES + 1), upload.filename, upload.mimetype)
        with connect(path) as db:
            if document["source"]:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute(
                    "SELECT id FROM documents WHERE source = ?", (document["source"],)
                ).fetchone()
                if existing:
                    return jsonify(id=existing["id"], existing=True)
            identifier = write_document(db, document)
        return jsonify(id=identifier), 201

    @app.get("/api/documents/<identifier>")
    def get_document(identifier):
        with connect(path) as db:
            document = document_record(document_row(db, identifier, include_sections=True))
            rows = db.execute(
                "SELECT * FROM marks WHERE document_id = ? ORDER BY created_at DESC, rowid DESC",
                (identifier,),
            ).fetchall()
        return jsonify(document=document, marks=[mark_record(row) for row in rows])

    @app.get("/api/documents/<identifier>/page/<int:index>")
    def render_page(identifier, index):
        with connect(path) as db:
            document = document_row(db, identifier)
            if document["kind"] != "pdf" or index >= document["section_count"]:
                abort(404, "That PDF page could not be found.")
            data = db.execute("SELECT binary FROM documents WHERE id = ?", (identifier,)).fetchone()[0]
        return send_file(pdf_image(data, index), mimetype="image/png")

    @app.patch("/api/documents/<identifier>/position")
    def update_position(identifier):
        value = json_body()
        progress, session, sequence = (value.get(key) for key in ("progress", "session", "sequence"))
        if (type(progress) is not int or not 0 <= progress <= 100
                or not isinstance(session, str) or not 1 <= len(session) <= 80
                or type(sequence) is not int or not 0 < sequence < 2**53):
            abort(400, "This reading location could not be saved.")
        with connect(path) as db:
            document = document_row(db, identifier, include_sections=True)
            position = anchor(value.get("position"), json.loads(document["sections"]))
            db.execute(
                """UPDATE documents SET position = ?, progress = ?, read_at = strftime('%Y-%m-%d %H:%M:%f', 'now'),
                                          position_session = ?, position_sequence = ?
                   WHERE id = ? AND (position_session IS NOT ? OR position_sequence < ?)""",
                (json.dumps(position), progress, session, sequence, identifier, session, sequence),
            )
        return "", 204

    @app.post("/api/documents/<identifier>/marks")
    def add_mark(identifier):
        value = json_body()
        kind = value.get("kind")
        if kind not in ("bookmark", "highlight"):
            abort(400, "Choose a bookmark or highlight.")
        with connect(path) as db:
            document = document_row(db, identifier, include_sections=True)
            sections = json.loads(document["sections"])
            start = anchor(value.get("start"), sections)
            if kind == "highlight":
                end = anchor(value.get("end"), sections)
                color = value.get("color")
                if not isinstance(color, str) or color not in COLORS:
                    abort(400, "Choose a highlight color.")
                quote = selection_text(start, end, sections)
                if not 0 < len(quote) <= 4000:
                    abort(400, "Select between 1 and 4,000 characters to highlight.")
            else:
                end, color = None, None
                sec = sections[start["section"]]
                quote = sec["blocks"][start["block"]]["text"][:180] if sec["blocks"] else sec["title"]
            mark_id = uuid4().hex
            db.execute(
                "INSERT INTO marks (id, document_id, kind, start, end, quote, color) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mark_id, identifier, kind, json.dumps(start), json.dumps(end) if end else None, quote, color),
            )
            row = db.execute("SELECT * FROM marks WHERE id = ?", (mark_id,)).fetchone()
        return jsonify(mark_record(row)), 201

    @app.delete("/api/marks/<identifier>")
    def delete_mark(identifier):
        with connect(path) as db:
            db.execute("DELETE FROM marks WHERE id = ?", (identifier,))
        return "", 204

    @app.delete("/api/documents/<identifier>")
    def delete_document(identifier):
        with connect(path) as db:
            db.execute("DELETE FROM documents WHERE id = ?", (identifier,))
        return "", 204

    return app


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Run your personal Folio library.")
    cli.add_argument("--host", default="127.0.0.1")
    cli.add_argument("--port", default=8000, type=int)
    cli.add_argument("--allow-host", action="append", default=[], help="Additional hostname or IP for this server.")
    cli.add_argument("--database", type=Path, help="Path to the SQLite library.")
    args = cli.parse_args()
    app = create_app(args.database, allowed_hosts=[args.host, *args.allow_host])
    app.run(host=args.host, port=args.port)
