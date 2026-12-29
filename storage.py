"""SQLite storage and migration for Folio libraries."""

import json
import sqlite3
from contextlib import contextmanager
from io import RawIOBase
from uuid import uuid4

from documents import MAX_BYTES, epub_section, pdf_section
from samples import SAMPLES

PERSONAL_LIFETIME = 12 * 60 * 60
DOCUMENT_VISIBLE = """(d.shared = 1 OR (d.owner_id = ? AND ?))
                      AND (d.expires_at IS NULL OR d.expires_at > unixepoch())"""
DOCUMENT_FIELDS = """d.id, d.title, d.author, d.kind, d.source, d.cover, d.section_count,
                     d.added_at, d.shared, d.expires_at, p.read_at, p.position,
                     coalesce(p.progress, 0) AS progress"""


class BlobReader(RawIOBase):
    """Expose an SQLite BLOB as a seekable document stream."""

    def __init__(self, blob):
        self.blob = blob

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.blob.tell()

    def seek(self, offset, whence=0):
        self.blob.seek(offset, whence)
        return self.tell()

    def readinto(self, buffer):
        view = memoryview(buffer).cast("B")
        data = self.blob.read(len(view))
        view[:len(data)] = data
        return len(data)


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
    page_count = document.get("page_count")
    binary = document["binary"]
    cursor = db.execute(
        """INSERT INTO documents (id, title, author, kind, source, cover, sections,
                                  section_count, owner_id, shared, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                   CASE WHEN ? = 0 THEN unixepoch() + ? END)""",
        (identifier, document["title"], document["author"], document["kind"], document["source"],
         document.get("cover", ""), "[]", page_count or 0,
         owner_id, shared, shared, PERSONAL_LIFETIME),
    )
    if binary is not None:
        rowid = cursor.lastrowid
        db.execute("UPDATE documents SET binary = zeroblob(?) WHERE rowid = ?", (len(binary), rowid))
        # Write original files without another full-size copy inside SQLite.
        with db.blobopen("documents", "binary", rowid) as target:
            data = memoryview(binary)
            chunk_size = 1024 * 1024
            for offset in range(0, len(data), chunk_size):
                target.write(data[offset:offset + chunk_size])
    if page_count is None:
        inserted = db.executemany(
            """INSERT INTO document_sections (document_id, section_index, title, blocks, entry, file_limit)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ((identifier, index, section["title"],
              json.dumps(section["blocks"], ensure_ascii=False) if "blocks" in section else None,
              section.get("entry"), document.get("file_limit", MAX_BYTES))
             for index, section in enumerate(document["sections"])),
        ).rowcount
        db.execute("UPDATE documents SET section_count = ? WHERE id = ?", (inserted, identifier))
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
            CREATE TABLE IF NOT EXISTS google_accounts (
                subject TEXT PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS google_attempts (
                state_hash TEXT PRIMARY KEY, nonce TEXT NOT NULL, verifier TEXT NOT NULL, expires_at INTEGER NOT NULL
            );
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
            CREATE TABLE IF NOT EXISTS document_sections (
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                section_index INTEGER NOT NULL, title TEXT NOT NULL,
                blocks TEXT, entry TEXT, file_limit INTEGER NOT NULL,
                PRIMARY KEY (document_id, section_index)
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
    db.execute("DELETE FROM google_attempts WHERE expires_at <= unixepoch()")


def document_access(account):
    return account["id"], account["role"] == "owner"


def read_documents(db, account, identifier=None):
    query = f"""SELECT {DOCUMENT_FIELDS} FROM documents d
                LEFT JOIN reading_state p ON p.document_id = d.id AND p.user_id = ?
                WHERE {DOCUMENT_VISIBLE}"""
    params = (account["id"], *document_access(account))
    if identifier is not None:
        return db.execute(query + " AND d.id = ?", (*params, identifier)).fetchone()
    return db.execute(query + " ORDER BY d.added_at DESC, d.rowid ASC", params).fetchall()


def section_outline(db, identifier):
    titles = [row[0] for row in db.execute(
        "SELECT title FROM document_sections WHERE document_id = ? ORDER BY section_index", (identifier,),
    )]
    if titles:
        return titles
    # Older documents keep their original sections so existing annotations retain their offsets.
    return [row[0] for row in db.execute(
        """SELECT json_extract(part.value, '$.title') FROM documents d, json_each(d.sections) AS part
           WHERE d.id = ? ORDER BY part.key""",
        (identifier,),
    )]


def read_section(db, identifier, index):
    stored = db.execute(
        """SELECT s.title, s.blocks, s.entry, s.file_limit, d.rowid AS blob_id
           FROM document_sections s JOIN documents d ON d.id = s.document_id
           WHERE s.document_id = ? AND s.section_index = ?""", (identifier, index),
    ).fetchone()
    if stored is not None:
        if stored["entry"] is None:
            return {"title": stored["title"], "blocks": json.loads(stored["blocks"])}
        with db.blobopen("documents", "binary", stored["blob_id"], readonly=True) as blob:
            return epub_section(BlobReader(blob), stored["entry"], stored["title"], stored["file_limit"])

    document = db.execute(
        """SELECT rowid, kind, json_extract(sections, ?) AS legacy FROM documents
           WHERE id = ? AND section_count > ?""", (f"$[{index}]", identifier, index),
    ).fetchone()
    if document is None:
        return None
    if document["legacy"] is not None:
        return json.loads(document["legacy"])
    if document["kind"] == "pdf":
        with db.blobopen("documents", "binary", document["rowid"], readonly=True) as blob:
            return pdf_section(BlobReader(blob), index)
    return None
