"""Google OpenID Connect setup and identity verification."""

import os
import re
from base64 import urlsafe_b64encode
from dataclasses import dataclass, field
from functools import partial
from hashlib import sha256
from secrets import token_hex, token_urlsafe
from urllib.parse import urlencode, urlsplit

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
CALLBACK_PATH = "/sign-in/google/callback"
OAUTH_WINDOW = 10 * 60


@dataclass(frozen=True)
class GoogleSignIn:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    host: str

    @property
    def secure(self):
        return self.redirect_uri.startswith("https://")


def google_configuration(render_host):
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id or not secret:
        return None
    origin = os.environ.get("RENDER_EXTERNAL_URL") or (f"https://{render_host}" if render_host else "http://localhost:8000")
    redirect_uri = os.environ.get("FOLIO_GOOGLE_REDIRECT_URI", "").strip() or origin.rstrip("/") + CALLBACK_PATH
    parsed = urlsplit(redirect_uri)
    loopback = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if ((parsed.scheme != "https" and not loopback) or not parsed.hostname
            or parsed.username is not None or parsed.path != CALLBACK_PATH or parsed.query or parsed.fragment):
        raise RuntimeError(f"Set FOLIO_GOOGLE_REDIRECT_URI to an HTTPS URL ending in {CALLBACK_PATH}.")
    return GoogleSignIn(client_id, secret, redirect_uri, parsed.netloc)


def begin_google(db, config):
    state = token_urlsafe(32)
    nonce = token_urlsafe(32)
    verifier = token_urlsafe(48)
    challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    db.execute(
        "INSERT INTO google_attempts VALUES (?, ?, ?, unixepoch() + ?)",
        (sha256(state.encode()).hexdigest(), nonce, verifier, OAUTH_WINDOW),
    )
    parameters = {
        "client_id": config.client_id, "redirect_uri": config.redirect_uri, "response_type": "code",
        "scope": "openid email", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256",
    }
    return GOOGLE_AUTH_URL + "?" + urlencode(parameters), state


def consume_google_attempt(db, state):
    return db.execute(
        """DELETE FROM google_attempts WHERE state_hash = ? AND expires_at > unixepoch()
           RETURNING nonce, verifier""",
        (sha256(state.encode()).hexdigest(),),
    ).fetchone()


def exchange_google_code(config, code, attempt):
    # This dependency is needed only by the optional Google sign-in flow.
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import Request
    from google.oauth2.id_token import verify_oauth2_token
    from requests import RequestException, Session

    try:
        with Session() as session:
            response = session.post(GOOGLE_TOKEN_URL, data={
                "grant_type": "authorization_code", "code": code,
                "client_id": config.client_id, "client_secret": config.client_secret,
                "redirect_uri": config.redirect_uri, "code_verifier": attempt["verifier"],
            }, timeout=10, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError("Google did not accept the authorization code.")
            token = response.json().get("id_token")
            if not isinstance(token, str) or not token:
                raise ValueError("Google did not provide an ID token.")
            transport = partial(Request(session=session), timeout=10)
            claims = verify_oauth2_token(token, transport, audience=config.client_id)
    except (RequestException, GoogleAuthError, ValueError, AttributeError) as error:
        raise ValueError("Google sign-in could not be verified.") from error
    if claims.get("nonce") != attempt["nonce"] or claims.get("azp", config.client_id) != config.client_id:
        raise ValueError("Google sign-in did not match this request.")
    return claims


def google_username(claims):
    email = claims.get("email")
    hint = email.split("@", 1)[0].lower() if claims.get("email_verified") is True and isinstance(email, str) else ""
    stem = re.sub(r"[^a-z0-9_.-]", "-", hint[:18]).strip("._-") or "reader"
    return stem + "-" + token_hex(6)
