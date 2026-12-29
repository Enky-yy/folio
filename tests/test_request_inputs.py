"""Regression checks for database-bound request inputs."""

import io
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from app import create_app
from documents import DownloadHTTPError
from github import github_file_after_error

HEADERS = {"X-Folio-Request": "1"}
PASSWORD = "test-only-passphrase"


class RequestInputTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "FOLIO_PASSWORD": PASSWORD,
            "RENDER_EXTERNAL_HOSTNAME": "",
        }))
        self.app = create_app(Path(directory) / "test.sqlite3")
        self.client = self.app.test_client()
        response = self.client.post("/api/login", headers=HEADERS, json={
            "username": "folio", "password": PASSWORD,
        })
        self.assertEqual(response.status_code, 200)

    def test_book_request_text_round_trips_as_data(self):
        entry = {
            "title": "O'Brien's travel guide",
            "author": "João D’Angelo",
            "note": "Volume 2; maps & illustrations.",
        }
        response = self.client.post("/api/book-requests", headers=HEADERS, json=entry)
        self.assertEqual(response.status_code, 201)

        response = self.client.get("/api/book-requests", query_string={"status": "pending"})
        self.assertEqual(response.status_code, 200)
        request = response.json["requests"][0]
        for key, value in entry.items():
            self.assertEqual(request[key], value)

    def test_rejects_ambiguous_or_unlisted_query_parameters(self):
        response = self.client.get("/api/book-requests", query_string=[
            ("status", "pending"), ("status", "published"),
        ])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/book-requests?sort=title").status_code, 400)
        self.assertEqual(self.client.get("/api/book-requests?status=unknown").status_code, 400)
        self.assertEqual(self.client.get("/api/book-requests?status=all").status_code, 200)

        response = self.client.post("/api/import", headers=HEADERS, query_string=[
            ("scope", "personal"), ("scope", "shared"),
        ], data={"file": (io.BytesIO(b"A private file."), "notes.txt")})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(all(item["kind"] == "sample" for item in self.client.get("/api/library").json["documents"]))

    def test_duplicate_json_fields_are_rejected(self):
        response = self.client.post(
            "/api/book-requests", headers=HEADERS, content_type="application/json",
            data='{"title":"First edition","title":"Second edition"}',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get("/api/book-requests").json["requests"], [])

        response = self.client.patch(
            "/api/documents/the-quiet-between/position", headers=HEADERS, content_type="application/json",
            data='{"position":{"section":0,"section":1,"block":0,"offset":0},'
                 '"progress":20,"session":"session-test","sequence":1}',
        )
        self.assertEqual(response.status_code, 400)

    def test_database_integer_limits_are_checked_before_queries(self):
        huge = 2**63
        response = self.client.post("/api/import", headers=HEADERS, query_string={
            "scope": "shared", "book_request": str(huge),
        }, json={"url": "https://example.org/document.pdf"})
        self.assertEqual(response.status_code, 400)

        response = self.client.patch(f"/api/owner/users/{huge}", headers=HEADERS, json={"active": False})
        self.assertEqual(response.status_code, 404)
        response = self.client.get(f"/api/documents/the-quiet-between/page/{huge}")
        self.assertEqual(response.status_code, 404)

    def test_account_update_only_accepts_supported_fields(self):
        self.assertEqual(self.client.post("/api/owner/users", headers=HEADERS, json={
            "username": "testreader", "password": PASSWORD,
        }).status_code, 201)
        reader_id = self.client.get("/api/owner").json["readers"][0]["id"]
        path = f"/api/owner/users/{reader_id}"
        self.assertEqual(self.client.patch(path, headers=HEADERS, json={"role": "owner"}).status_code, 400)
        self.assertEqual(self.client.patch(path, headers=HEADERS, json={"moderator": True}).status_code, 204)

        reader = self.app.test_client()
        session = reader.post("/api/login", headers=HEADERS, json={
            "username": "testreader", "password": PASSWORD,
        })
        self.assertEqual(session.json["user"]["role"], "moderator")

    def test_github_ref_is_one_query_value(self):
        with patch("github.fetch_document", return_value=(b"Chapter text", "text/plain", "utf-8", "")) as download:
            github_file_after_error(
                "https://raw.githubusercontent.com/example/books/draft%26edition%3Dsecond/chapter.md",
                "test-token", DownloadHTTPError(404),
            )
        api_url = download.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(api_url).query), {"ref": ["draft&edition=second"]})
