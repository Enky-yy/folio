"""SQLite storage and migration for Folio libraries."""

import json
import sqlite3
from contextlib import contextmanager
from uuid import uuid4

from samples import SAMPLES

PERSONAL_LIFETIME = 12 * 60 * 60
DOCUMENT_VISIBLE = """(d.shared = 1 OR (d.owner_id = ? AND ?))
                      AND (d.expires_at IS NULL OR d.expires_at > unixepoch())"""
DOCUMENT_FIELDS = """d.id, d.title, d.author, d.kind, d.source, d.cover, d.section_count,
                     d.added_at, d.shared, d.expires_at, p.read_at, p.position,
                     coalesce(p.progress, 0) AS progress"""


@contextmanager
def connect(path, *, timeout=10):
    db = sqlite3.connect(path, timeout=timeout)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    # Expired text and PDF data are cleared from deleted SQLite records.
    db.execute("PRAGMA secure_delete = ON")
    try:
        with db:
            yield db
    finally:
        db.close()


def write_document(db, document, *, owner_id=None, shared=False):
    identifier = document.get("id") or uuid4().hex
    sections = document["sections"]
    binary = document["binary"]
    cursor = db.execute(
        """INSERT INTO documents (id, title, author, kind, source, cover, sections,
                                  section_count, owner_id, shared, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 0 THEN unixepoch() + ? END)""",
        (identifier, document["title"], document["author"], document["kind"], document["source"],
         document.get("cover", ""), json.dumps(sections, ensure_ascii=False), len(sections),
         owner_id, shared, shared, PERSONAL_LIFETIME),
    )
    if binary is not None:
        rowid = cursor.lastrowid
        db.execute("UPDATE documents SET binary = zeroblob(?) WHERE rowid = ?", (len(binary), rowid))
        # Keep large imports from copying the entire PDF again during the SQLite write.
        with db.blobopen("documents", "binary", rowid) as target:
            data = memoryview(binary)
            chunk_size = 1024 * 1024
            for offset in range(0, len(data), chunk_size):
                target.write(data[offset:offset + chunk_size])
    return identifier


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('owner', 'reader')),
                active INTEGER NOT NULL DEFAULT 1, last_login INTEGER
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON users(role) WHERE role = 'owner';
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
            CREATE TABLE IF NOT EXISTS login_limits (
                key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires_at INTEGER NOT NULL
            );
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
            CREATE TABLE IF NOT EXISTS reading_state (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                position TEXT NOT NULL, progress INTEGER NOT NULL,
                read_at TEXT NOT NULL, position_session TEXT, position_sequence INTEGER NOT NULL,
                PRIMARY KEY (user_id, document_id)
            );
            CREATE INDEX IF NOT EXISTS reading_document ON reading_state(document_id);
            CREATE TABLE IF NOT EXISTS book_requests (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL, author TEXT NOT NULL, note TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'published', 'declined')),
                created_at INTEGER NOT NULL DEFAULT (unixepoch()),
                document_id TEXT REFERENCES documents(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS book_requests_user ON book_requests(user_id, created_at);
            CREATE INDEX IF NOT EXISTS book_requests_document ON book_requests(document_id);
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY);
        """)
        db.execute("BEGIN IMMEDIATE")
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        if "moderator" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN moderator INTEGER NOT NULL DEFAULT 0 CHECK (moderator IN (0, 1))")
        doc_columns = {row["name"] for row in db.execute("PRAGMA table_info(documents)")}
        if "owner_id" not in doc_columns:
            db.execute("ALTER TABLE documents ADD COLUMN owner_id INTEGER REFERENCES users(id)")
            db.execute("ALTER TABLE documents ADD COLUMN shared INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE documents ADD COLUMN expires_at INTEGER")
            db.execute("UPDATE documents SET shared = 1 WHERE kind = 'sample'")
        mark_columns = {row["name"] for row in db.execute("PRAGMA table_info(marks)")}
        if "user_id" not in mark_columns:
            db.execute("ALTER TABLE marks ADD COLUMN user_id INTEGER REFERENCES users(id)")
        db.execute("CREATE INDEX IF NOT EXISTS marks_user_document ON marks(user_id, document_id)")
        db.execute("CREATE INDEX IF NOT EXISTS marks_document ON marks(document_id)")
        db.execute("CREATE INDEX IF NOT EXISTS document_expiry ON documents(expires_at)")
        if db.execute("INSERT OR IGNORE INTO metadata VALUES ('samples')").rowcount:
            for document in SAMPLES:
                write_document(db, document, shared=True)


def migrate_owner_library(db, owner_id):
    if not db.execute("INSERT OR IGNORE INTO metadata VALUES ('account-reading-state')").rowcount:
        return
    db.execute("UPDATE documents SET owner_id = ? WHERE shared = 0 AND owner_id IS NULL", (owner_id,))
    db.execute("UPDATE marks SET user_id = ? WHERE user_id IS NULL", (owner_id,))
    db.execute(
        """INSERT INTO reading_state
           SELECT ?, id, position, progress, coalesce(read_at, added_at), position_session, position_sequence
           FROM documents WHERE position IS NOT NULL""",
        (owner_id,),
    )


def purge_expired(db):
    db.execute("DELETE FROM documents WHERE expires_at <= unixepoch()")
    db.execute("DELETE FROM sessions WHERE expires_at <= unixepoch()")
    db.execute("DELETE FROM login_limits WHERE expires_at <= unixepoch()")


def document_access(account):
    return account["id"], account["role"] == "owner"


def read_documents(db, account, identifier=None, include_sections=False):
    fields = DOCUMENT_FIELDS + (", d.sections" if include_sections else "")
    query = f"""SELECT {fields} FROM documents d
                LEFT JOIN reading_state p ON p.document_id = d.id AND p.user_id = ?
                WHERE {DOCUMENT_VISIBLE}"""
    params = (account["id"], *document_access(account))
    if identifier is not None:
        return db.execute(query + " AND d.id = ?", (*params, identifier)).fetchone()
    return db.execute(query + " ORDER BY d.added_at DESC, d.rowid ASC", params).fetchall()
