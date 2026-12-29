"""Regression checks for public signup and Google reader accounts."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from app import create_app

HEADERS = {"X-Folio-Request": "1"}
PASSWORD = "test-only-passphrase"
CALLBACK = "/sign-in/google/callback"


class SignInTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "FOLIO_PASSWORD": PASSWORD, "RENDER_EXTERNAL_HOSTNAME": "", "FOLIO_ALLOW_SIGNUP": "1",
            "GOOGLE_CLIENT_ID": "test-client-id", "GOOGLE_CLIENT_SECRET": "test-client-secret",
            "FOLIO_GOOGLE_REDIRECT_URI": "http://localhost" + CALLBACK,
        }))
        self.database = Path(folder) / "test.sqlite3"
        self.app = create_app(self.database)
        self.client = self.app.test_client()

    def test_signup_starts_a_reader_session(self):
        response = self.client.post("/api/signup", headers=HEADERS, json={
            "username": "new-reader", "password": PASSWORD, "role": "owner",
        })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["user"]["role"], "reader")
        self.assertEqual(self.client.get("/api/library").status_code, 200)
        self.assertEqual(self.client.get("/api/owner").status_code, 403)
        self.assertEqual(self.client.post("/api/import", headers=HEADERS, json={
            "url": "https://example.com/document.pdf",
        }).status_code, 403)

    def test_google_state_is_required_and_account_stays_separate(self):
        start = self.client.get("/sign-in/google")
        authorization = urlsplit(start.location)
        self.assertEqual(authorization.hostname, "accounts.google.com")
        query = parse_qs(authorization.query)
        state = query["state"][0]
        self.assertEqual(query["redirect_uri"], ["http://localhost" + CALLBACK])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertNotIn("client_secret", query)
        with patch("auth.exchange_google_code") as exchange:
            callback = self.app.test_client().get(CALLBACK, query_string={"code": "fake", "state": state})
            self.assertEqual(callback.location, "/#sign-in/google-error")
            exchange.assert_not_called()

        with patch("auth.exchange_google_code", return_value={
            "sub": "google-subject-1", "email": "folio@example.com", "email_verified": True,
        }) as exchange:
            callback = self.client.get(CALLBACK, query_string={"code": "fake", "state": state})
            self.assertEqual(callback.location, "/#library")
            user = self.client.get("/api/session").json["user"]
            self.assertEqual(user["role"], "reader")
            self.assertFalse(user["has_password"])
            self.assertNotEqual(user["username"], "folio")
            self.client.get(CALLBACK, query_string={"code": "fake", "state": state})
            exchange.assert_called_once()

        self.client.post("/api/logout", headers=HEADERS)
        second = self.client.get("/sign-in/google")
        state = parse_qs(urlsplit(second.location).query)["state"][0]
        with patch("auth.exchange_google_code", return_value={"sub": "google-subject-1"}):
            self.assertEqual(self.client.get(CALLBACK, query_string={"state": state, "code": "fake"}).location, "/#library")
        self.assertEqual(self.client.get("/api/session").json["user"]["id"], user["id"])

    def test_owner_can_leave_signups_closed(self):
        with patch.dict(os.environ, {"FOLIO_ALLOW_SIGNUP": "0"}):
            client = create_app(self.database).test_client()
        self.assertFalse(client.get("/api/session").json["signup_enabled"])
        self.assertEqual(client.post("/api/signup", headers=HEADERS, json={
            "username": "new-reader", "password": PASSWORD,
        }).status_code, 403)
        start = client.get("/sign-in/google")
        state = parse_qs(urlsplit(start.location).query)["state"][0]
        with patch("auth.exchange_google_code", return_value={"sub": "new-google-subject"}):
            denied = client.get(CALLBACK, query_string={"state": state, "code": "fake"})
        self.assertEqual(denied.location, "/#sign-in/google-error")
        self.assertIsNone(client.get("/api/session").json["user"])
