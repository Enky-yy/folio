"""Account authentication and owner access management."""

import re
import sqlite3
from hashlib import sha256
from secrets import token_urlsafe
from threading import Lock
from time import monotonic, time

from flask import abort, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from request_inputs import MAX_SQLITE_ID, json_body
from storage import connect, migrate_owner_library, purge_expired

SESSION_LIFETIME = 7 * 24 * 60 * 60
LOGIN_WINDOW = 10 * 60
MIN_PASSWORD_LENGTH = 12
OWNER_USERNAME = "folio"
USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")
DUMMY_PASSWORD_HASH = generate_password_hash(token_urlsafe(32))


def owner_account(path, password=None, *, reset=False):
    if reset and not valid_password(password):
        raise ValueError(f"Choose a password with {MIN_PASSWORD_LENGTH} to 128 characters.")
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        owner = db.execute("SELECT id FROM users WHERE role = 'owner'").fetchone()
        if owner is None and password:
            db.execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'owner')",
                       (OWNER_USERNAME, generate_password_hash(password)))
            owner = db.execute("SELECT id FROM users WHERE role = 'owner'").fetchone()
        elif owner is not None and reset:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                       (generate_password_hash(password), owner["id"]))
            db.execute("DELETE FROM sessions WHERE user_id = ?", (owner["id"],))
        if owner is not None:
            migrate_owner_library(db, owner["id"])
    return owner is not None


def valid_password(value):
    return password_input(value) and len(value) >= MIN_PASSWORD_LENGTH


def password_input(value):
    return isinstance(value, str) and 1 <= len(value) <= 128 and not re.search(r"[\ud800-\udfff]", value)


def clean_username(value):
    return value.strip().lower() if isinstance(value, str) and len(value) <= 64 else ""


def account_record(row):
    role = "moderator" if row["role"] == "reader" and row["moderator"] else row["role"]
    return {"id": row["id"], "username": row["username"], "role": role}


def secret_hash(value):
    return sha256(value.encode()).hexdigest()


def session_key(cookie_name):
    token = request.cookies.get(cookie_name, "")
    return secret_hash(token) if len(token) == 43 and token.isascii() else None


def reserve_login(db, username):
    now = int(time())
    buckets = [(f"ip:{request.remote_addr}", 60), (f"account:{username}", 10)]
    db.execute("BEGIN IMMEDIATE")
    for key, limit in buckets:
        result = db.execute(
            """INSERT INTO login_limits (key, attempts, expires_at) VALUES (?, 1, ?)
               ON CONFLICT(key) DO UPDATE SET
                   attempts = CASE WHEN expires_at <= ? THEN 1 ELSE attempts + 1 END,
                   expires_at = CASE WHEN expires_at <= ? THEN excluded.expires_at ELSE expires_at END
               WHERE expires_at <= ? OR attempts < ?""",
            (key, now + LOGIN_WINDOW, now, now, now, limit),
        )
        if not result.rowcount:
            abort(429, "Too many sign-in attempts. Try again in a few minutes.")


def require_owner():
    if g.account["role"] != "owner":
        abort(403, "This action requires owner access.")


def can_moderate(account):
    return account["role"] == "owner" or bool(account["moderator"])


def require_moderator():
    if not can_moderate(g.account):
        abort(403, "This action requires moderator access.")


def register_auth(app, path, *, secure=False):
    cookie_name = "__Host-folio_session" if secure else "folio_session"
    sweep_lock = Lock()
    next_sweep = 0

    @app.before_request
    def authenticate():
        nonlocal next_sweep
        g.account = None
        if request.endpoint is None:
            return
        if request.method in {"POST", "PATCH", "DELETE", "PUT"} and (
            request.headers.get("X-Folio-Request") != "1"
            or request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            abort(403, "Open Folio in your browser to make this change.")
        # Render probes /healthz when the library has no readers connected.
        if ((request.endpoint == "health" or request.path.startswith("/api/"))
                and path.is_file() and monotonic() >= next_sweep and sweep_lock.acquire(blocking=False)):
            try:
                next_sweep = monotonic() + 60
                with connect(path, timeout=0.5) as db:
                    purge_expired(db)
            except sqlite3.Error:
                app.logger.exception("Folio could not remove expired records.")
            finally:
                sweep_lock.release()
        if not request.path.startswith("/api/") or request.endpoint == "login":
            return
        g.session_key = session_key(cookie_name)
        if g.session_key:
            with connect(path) as db:
                g.account = db.execute(
                    """SELECT u.id, u.username, u.role, u.moderator FROM sessions s JOIN users u ON u.id = s.user_id
                       WHERE s.token_hash = ? AND s.expires_at > unixepoch() AND u.active = 1""",
                    (g.session_key,),
                ).fetchone()
        if g.account is None and request.endpoint not in {"get_session", "logout"}:
            abort(401, "Sign in to open your Folio library.")

    def delete_cookie(response):
        response.delete_cookie(cookie_name, path="/", secure=secure or request.is_secure,
                               httponly=True, samesite="Lax")
        return response

    @app.get("/api/session")
    def get_session():
        if g.account is not None:
            return jsonify(user=account_record(g.account), setup_required=False)
        with connect(path) as db:
            owner = db.execute("SELECT 1 FROM users WHERE role = 'owner'").fetchone()
        return jsonify(user=None, setup_required=owner is None)

    @app.post("/api/login")
    def login():
        request.max_content_length = 16 * 1024
        value = json_body()
        username = clean_username(value.get("username"))
        password = value.get("password")
        if not USERNAME_PATTERN.fullmatch(username) or not password_input(password):
            abort(401, "The username or password is incorrect.")
        with connect(path) as db:
            reserve_login(db, username)
            row = db.execute("SELECT id, username, role, moderator, active, password_hash FROM users WHERE username = ?",
                             (username,)).fetchone()
        password_hash = row["password_hash"] if row else DUMMY_PASSWORD_HASH
        if not check_password_hash(password_hash, password) or row is None or not row["active"]:
            abort(401, "The username or password is incorrect.")
        token = token_urlsafe(32)
        with connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            still_active = db.execute("SELECT 1 FROM users WHERE id = ? AND active = 1 AND password_hash = ?",
                                      (row["id"], password_hash)).fetchone()
            if still_active is None:
                abort(401, "Sign in again to open your Folio library.")
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (session_key(cookie_name),))
            db.execute("INSERT INTO sessions VALUES (?, ?, unixepoch() + ?)",
                       (secret_hash(token), row["id"], SESSION_LIFETIME))
            db.execute("UPDATE users SET last_login = unixepoch() WHERE id = ?", (row["id"],))
            db.execute("DELETE FROM login_limits WHERE key = ?", (f"account:{username}",))
        response = jsonify(user=account_record(row))
        response.set_cookie(cookie_name, token, max_age=SESSION_LIFETIME, path="/",
                            secure=secure or request.is_secure, httponly=True, samesite="Lax")
        return response

    @app.post("/api/logout")
    def logout():
        if g.session_key:
            with connect(path) as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (g.session_key,))
        return delete_cookie(app.response_class(status=204))

    @app.post("/api/account/password")
    def change_password():
        value = json_body()
        current, new = value.get("current"), value.get("password")
        if not password_input(current) or not valid_password(new):
            abort(400, f"Enter your current password and a new password with {MIN_PASSWORD_LENGTH} to 128 characters.")
        with connect(path) as db:
            reserve_login(db, g.account["username"])
            row = db.execute("SELECT password_hash FROM users WHERE id = ?", (g.account["id"],)).fetchone()
        if not check_password_hash(row["password_hash"], current):
            abort(400, "The current password is incorrect.")
        new_hash = generate_password_hash(new)
        with connect(path) as db:
            updated = db.execute("UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ? AND active = 1",
                                 (new_hash, g.account["id"], row["password_hash"]))
            if not updated.rowcount:
                abort(409, "Your account changed. Sign in again.")
            db.execute("DELETE FROM sessions WHERE user_id = ?", (g.account["id"],))
            db.execute("DELETE FROM login_limits WHERE key = ?", (f"account:{g.account['username']}",))
        return delete_cookie(app.response_class(status=204))

    @app.get("/api/owner")
    def owner_overview():
        require_owner()
        with connect(path) as db:
            readers = db.execute(
                "SELECT id, username, active, moderator, last_login FROM users WHERE role = 'reader' ORDER BY username"
            ).fetchall()
            shared, temporary = db.execute(
                """SELECT count(*) FILTER (WHERE shared = 1),
                          count(*) FILTER (WHERE expires_at > unixepoch()) FROM documents"""
            ).fetchone()
        return jsonify(readers=[dict(reader) for reader in readers], shared_count=shared, temporary_count=temporary)

    @app.post("/api/owner/users")
    def create_reader():
        require_owner()
        value = json_body()
        username = clean_username(value.get("username"))
        password = value.get("password")
        if not USERNAME_PATTERN.fullmatch(username):
            abort(400, "Use 3 to 32 letters, numbers, periods, underscores, or hyphens for the username.")
        if not valid_password(password):
            abort(400, f"Choose a password with {MIN_PASSWORD_LENGTH} to 128 characters.")
        password_hash = generate_password_hash(password)
        with connect(path) as db:
            result = db.execute(
                """INSERT OR IGNORE INTO users (username, password_hash, role) VALUES (?, ?, 'reader')""",
                (username, password_hash),
            )
            if not result.rowcount:
                abort(409, "That username is already taken.")
        return jsonify(username=username), 201

    @app.patch("/api/owner/users/<int:user_id>")
    def update_reader(user_id):
        require_owner()
        if not 1 <= user_id <= MAX_SQLITE_ID:
            abort(404, "That reader account could not be found.")
        value = json_body()
        if set(value) == {"active"} and type(value["active"]) is bool:
            statement = "UPDATE users SET active = ? WHERE id = ? AND role = 'reader'"
            new_value, revoke_sessions = value["active"], True
        elif set(value) == {"moderator"} and type(value["moderator"]) is bool:
            statement = "UPDATE users SET moderator = ? WHERE id = ? AND role = 'reader'"
            new_value, revoke_sessions = value["moderator"], False
        elif set(value) == {"password"} and valid_password(value["password"]):
            statement = "UPDATE users SET password_hash = ? WHERE id = ? AND role = 'reader'"
            new_value, revoke_sessions = generate_password_hash(value["password"]), True
        else:
            abort(400, f"Choose account access or enter a password with {MIN_PASSWORD_LENGTH} to 128 characters.")
        with connect(path) as db:
            if not db.execute(statement, (new_value, user_id)).rowcount:
                abort(404, "That reader account could not be found.")
            if revoke_sessions:
                db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return "", 204
