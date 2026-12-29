"""Reader payload, annotation, and PDF delivery regression checks."""

import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from app import create_app
from documents import MAX_BYTES
from storage import connect, write_document

HEADERS = {"X-Folio-Request": "1"}
PASSWORD = "test-only-passphrase"


def sample_pdf(page_count=1):
    content_id = page_count + 3
    font_id = content_id + 1
    pages = " ".join(f"{index} 0 R" for index in range(3, content_id))
    content = b"BT /F1 14 Tf 25 50 Td (Sample text) Tj ET"
    page = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>").encode()
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{pages}] /Count {page_count} >>".encode(),
               *([page] * page_count), f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    pdf = BytesIO(b"%PDF-1.4\n")
    pdf.seek(0, 2)
    offsets = []
    for index, body in enumerate(objects, 1):
        offsets.append(pdf.tell())
        pdf.write(f"{index} 0 obj\n".encode() + body + b"\nendobj\n")
    xref, size = pdf.tell(), len(objects) + 1
    pdf.write(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    pdf.write(b"".join(f"{offset:010} 00000 n \n".encode() for offset in offsets))
    pdf.write(f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return pdf.getvalue()


def sample_epub(chapter_count=1, paragraphs=1):
    paths = [f"chapter-{index}.xhtml" for index in range(chapter_count)]
    manifest = "".join(f'<item id="c{i}" href="{path}" media-type="application/xhtml+xml"/>'
                       for i, path in enumerate(paths))
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(chapter_count))
    epub = BytesIO()
    with ZipFile(epub, "w", ZIP_DEFLATED) as book:
        book.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="book.opf"/>'
                     '</rootfiles></container>')
        book.writestr("book.opf", f"<package><metadata><title>Long book</title></metadata>"
                     f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>")
        for index, path in enumerate(paths):
            body = "".join(f"<p>Chapter {index + 1} paragraph {n + 1}</p>" for n in range(paragraphs))
            book.writestr(path, f"<html><body><h1>Chapter {index + 1}</h1>{body}</body></html>")
    return epub.getvalue()


class ReaderDeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "FOLIO_PASSWORD": PASSWORD, "RENDER_EXTERNAL_HOSTNAME": "", "FOLIO_ALLOW_SIGNUP": "1",
            "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "",
        }))
        self.database = Path(folder) / "test.sqlite3"
        self.app = create_app(self.database)
        self.client = self.app.test_client()
        response = self.client.post("/api/login", headers=HEADERS, json={"username": "folio", "password": PASSWORD})
        self.owner_id = response.json["user"]["id"]

    def create_document(self, sections, *, kind="epub", binary=None, shared=True):
        with connect(self.database) as db:
            return write_document(db, {
                "title": "Test document", "author": "", "source": "", "kind": kind,
                "sections": sections, "binary": binary,
            }, owner_id=self.owner_id, shared=shared)

    def upload(self, data, name):
        response = self.client.post("/api/import?scope=shared", headers=HEADERS, data={"file": (BytesIO(data), name)})
        response.request.input_stream.close()
        return response

    def publish(self, data, name):
        response = self.upload(data, name)
        self.assertEqual(response.status_code, 201, response.json)
        return f"/api/documents/{response.json['id']}"

    def test_reader_sends_outline_and_start_section(self):
        sections = [{"title": f"Chapter {index}", "blocks": [{"kind": "p", "text": ("words " * 1100) + str(index)}]}
                    for index in range(35)]
        identifier = self.create_document(sections)
        path = f"/api/documents/{identifier}"
        complete = self.client.get(path)
        first = self.client.get(path + "/reader")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json["document"]["outline"], [section["title"] for section in sections])
        self.assertNotIn("sections", first.json["document"])
        self.assertEqual(first.json["start_section"], {"index": 0, "block_start": 0, "block_count": 1, **sections[0]})
        self.assertEqual(complete.json, first.json)
        self.assertLess(len(first.data), len(json.dumps(sections)) / 10)
        self.assertEqual(self.client.get(path + "/sections/10").json, {
            "block_start": 0, "block_count": 1, **sections[10],
        })
        self.assertEqual(self.client.get(path + "/sections/35").status_code, 404)

        mark = self.client.post(path + "/marks", headers=HEADERS, json={
            "kind": "bookmark", "start": {"section": 10, "block": 0, "offset": 4},
        })
        self.assertEqual(mark.status_code, 201)
        marked = self.client.get(path + "/reader", query_string={"mark": mark.json["id"]})
        self.assertEqual(marked.json["start_section"]["index"], 10)

        moved = self.client.patch(path + "/position", headers=HEADERS, json={
            "position": {"section": 22, "block": 0, "offset": 3}, "progress": 64, "session": "test", "sequence": 1,
        })
        self.assertEqual(moved.status_code, 204)
        self.assertEqual(self.client.get(path + "/reader").json["start_section"]["index"], 22)

    def test_large_pdf_only_extracts_requested_page(self):
        with patch("storage.pdf_section", side_effect=AssertionError("Unexpected PDF text extraction")):
            path = self.publish(sample_pdf(805), "long.pdf")
            detail = self.client.get(path + "/reader").json
            self.assertEqual(detail["document"]["section_count"], 805)
            self.assertEqual(detail["document"]["outline"], [])
            self.assertIsNone(detail["start_section"])
            self.assertTrue(self.client.get(path + "/page/804").data.startswith(b"\x89PNG"))
            position = self.client.patch(path + "/position", headers=HEADERS, json={
                "position": {"section": 804, "block": 0, "offset": 0},
                "progress": 99, "session": "test", "sequence": 1,
            })
            self.assertEqual(position.status_code, 204)
        self.assertEqual(self.client.get(path + "/page/805").status_code, 404)
        page = self.client.get(path + "/reader?view=text").json["start_section"]
        self.assertEqual(page["index"], 804)
        self.assertEqual(page["blocks"], [{"kind": "p", "text": "Sample text"}])

    def test_large_epub_can_open_late_chapter(self):
        with patch("storage.epub_section", side_effect=AssertionError("Unexpected EPUB chapter extraction")):
            path = self.publish(sample_epub(chapter_count=805), "long.epub")
        first = self.client.get(path + "/reader").json
        self.assertEqual(first["document"]["section_count"], 805)
        self.assertEqual(first["start_section"]["blocks"][0]["text"], "Chapter 1 paragraph 1")
        late = self.client.get(path + "/sections/804").json
        self.assertEqual(late["blocks"][0]["text"], "Chapter 805 paragraph 1")

    def test_chapter_parts_preserve_absolute_mark_offsets(self):
        path = self.publish(sample_epub(paragraphs=65), "one-chapter.epub")
        first = self.client.get(path + "/reader").json["start_section"]
        self.assertEqual(first["block_start"], 0)
        self.assertEqual(first["block_count"], 65)
        self.assertEqual(len(first["blocks"]), 32)
        last = self.client.get(path + "/sections/0?block=64").json
        self.assertEqual(last["block_start"], 64)
        self.assertEqual(last["blocks"], [{"kind": "p", "text": "Chapter 1 paragraph 65"}])
        self.assertEqual(self.client.get(path + "/sections/0?block=65").status_code, 404)
        mark = self.client.post(path + "/marks", headers=HEADERS, json={
            "kind": "highlight", "color": "yellow", "start": {"section": 0, "block": 40, "offset": 10},
            "end": {"section": 0, "block": 40, "offset": 19},
        })
        self.assertEqual(mark.status_code, 201)
        self.assertEqual(mark.json["quote"], "paragraph")
        reopened = self.client.get(path + "/reader", query_string={"mark": mark.json["id"]}).json["start_section"]
        self.assertEqual(reopened["block_start"], 32)
        self.assertEqual(reopened["blocks"][8]["text"], "Chapter 1 paragraph 41")

    def test_long_text_is_split_and_file_size_is_enforced(self):
        path = self.publish(b"a" * 2_100_000 + b"Last paragraph", "long.txt")
        first = self.client.get(path + "/reader")
        count = first.json["document"]["section_count"]
        self.assertGreater(count, 40)
        self.assertLess(len(first.data), 52_000)
        late = self.client.get(f"{path}/sections/{count - 1}").json
        self.assertTrue(late["blocks"][-1]["text"].endswith("Last paragraph"))
        too_large = self.upload(b"a" * (MAX_BYTES + 1), "oversize.txt")
        self.assertEqual(too_large.status_code, 400)
        self.assertIn("25 MB limit", too_large.json["error"])

    def test_existing_document_keeps_its_highlight_anchors(self):
        sections = [{"title": "Old chapter", "blocks": [{"kind": "p", "text": "Existing highlight"}]}]
        identifier = self.create_document(sections)
        path = f"/api/documents/{identifier}"
        saved = self.client.post(path + "/marks", headers=HEADERS, json={
            "kind": "highlight", "color": "yellow", "start": {"section": 0, "block": 0, "offset": 9},
            "end": {"section": 0, "block": 0, "offset": 18},
        }).json
        with connect(self.database) as db:
            db.execute("DELETE FROM document_sections WHERE document_id = ?", (identifier,))
            db.execute("UPDATE documents SET sections = ? WHERE id = ?", (json.dumps(sections), identifier))
        reopened = self.client.get(path + "/reader", query_string={"mark": saved["id"]}).json
        self.assertEqual(reopened["document"]["outline"], ["Old chapter"])
        self.assertEqual(reopened["start_section"]["blocks"], sections[0]["blocks"])
        self.assertEqual(reopened["marks"], [saved])

    def test_pdf_page_streaming_enforces_access(self):
        identifier = self.create_document([{"title": "Page 1", "blocks": []}], kind="pdf", binary=sample_pdf(), shared=False)
        path = f"/api/documents/{identifier}"
        page = self.client.get(path + "/page/0")
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.data.startswith(b"\x89PNG"))
        reader = self.app.test_client()
        response = reader.post("/api/signup", headers=HEADERS, json={"username": "testreader", "password": PASSWORD})
        self.assertEqual(response.status_code, 201)
        for suffix in ("/reader", "/sections/0", "/page/0"):
            self.assertEqual(reader.get(path + suffix).status_code, 404)
        # Existing owner documents are readable and new personal uploads are retired.
        self.assertEqual(self.client.post("/api/import?scope=personal", headers=HEADERS).status_code, 400)
        self.assertEqual(self.client.post("/api/import", headers=HEADERS).status_code, 400)
