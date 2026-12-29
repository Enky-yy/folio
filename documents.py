"""Import documents as inert text and, for PDFs, a fixed-layout source."""

import http.client
import io
import ipaddress
import posixpath
import re
import socket
import ssl
import threading
import time
import zipfile
from contextlib import closing
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

import pypdfium2 as pdfium
from bs4 import BeautifulSoup
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from markdown import markdown

MIB = 1024 * 1024
MAX_BYTES = 25 * MIB
MAX_TEXT = 2_000_000
MARKDOWN_SUFFIXES = {".md", ".markdown"}
DOCUMENT_SUFFIXES = {".pdf", ".epub", ".txt", ".html", ".htm", ".xhtml"} | MARKDOWN_SUFFIXES
PDF_LOCK = threading.Lock()
BRIDGE_NETWORKS = tuple(ipaddress.ip_network(network) for network in (
    "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32",
))


class ImportError(ValueError):
    """A failure the reader can act on."""


class DownloadHTTPError(ImportError):
    def __init__(self, status, *, rate_limited=False):
        super().__init__(f"The website returned HTTP {status}. Try a public document link.")
        self.status = status
        self.rate_limited = rate_limited


class PublicHostConnection(http.client.HTTPConnection):
    def __init__(self, host, port, address, secure, timeout):
        super().__init__(host, port=port, timeout=timeout)
        self.address = address
        self.secure = secure

    def connect(self):
        self.sock = socket.create_connection((self.address, self.port), self.timeout)
        if self.secure:
            try:
                self.sock = ssl.create_default_context().wrap_socket(
                    self.sock, server_hostname=self.host
                )
            except Exception:
                self.sock.close()
                self.sock = None
                raise


def public_address(address):
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_multicast or not ip.is_global:
        return False
    return ip.version == 4 or not any(ip in network for network in BRIDGE_NETWORKS)


def fetch_document(url, *, accept="text/html, application/pdf, application/epub+zip, text/plain, */*;q=0.5",
                   authorization=None, max_bytes=MAX_BYTES, timeout=25):
    """Resolve, validate and pin each destination. Follow only validated redirects."""
    deadline = time.monotonic() + timeout
    credential_origin = None
    for hop in range(6):
        if len(url) > 4096 or re.search(r"[\x00-\x20\x7f\\]", url):
            raise ImportError("Enter a valid public web address.")
        try:
            parsed = urlsplit(url)
            secure = parsed.scheme == "https"
            expected_port = 443 if secure else 80
            port = parsed.port if parsed.port is not None else expected_port
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None
                    or port != expected_port or "%" in parsed.hostname):
                raise ImportError("Use a public HTTP or HTTPS link.")
            host = parsed.hostname.encode("idna").decode("ascii")
            addresses = [entry[4][0] for entry in socket.getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )]
        except ImportError:
            raise
        except (OSError, ValueError, UnicodeError) as exc:
            raise ImportError("Could not find that website. Check the address and try again.") from exc
        if not addresses or not all(public_address(address) for address in addresses):
            raise ImportError("That link must point to a publicly accessible website.")
        path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=~")
        query = quote(parsed.query, safe="/?%:@!$&'()*+,;=~")
        target = urlunsplit(("", "", path, query, ""))
        url = urlunsplit((parsed.scheme, parsed.netloc, path, query, ""))
        if hop == 0 and secure:
            credential_origin = (host, port)
        if not secure or (host, port) != credential_origin:
            authorization = None
        headers = {"User-Agent": "FolioReader/1.0", "Accept": accept, "Accept-Encoding": "identity"}
        if authorization:
            headers["Authorization"] = authorization
        seen = set()
        for address in addresses:
            if address in seen or time.monotonic() >= deadline:
                continue
            seen.add(address)
            conn = PublicHostConnection(host, port, address, secure, min(7, deadline - time.monotonic()))
            try:
                conn.request("GET", target, headers=headers)
                response = conn.getresponse()
                if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                    url = urljoin(url, response.getheader("Location"))
                    break
                if response.status != 200:
                    rate_limited = response.status == 429 or response.status == 403 and (
                        response.getheader("X-RateLimit-Remaining") == "0" or bool(response.getheader("Retry-After"))
                    )
                    raise DownloadHTTPError(response.status, rate_limited=rate_limited)
                if response.getheader("Content-Encoding", "identity").lower() not in {"", "identity"}:
                    raise ImportError("The website sent an unsupported compression format.")
                declared_length = response.getheader("Content-Length", "")
                if declared_length.isdecimal() and int(declared_length) > max_bytes:
                    raise ImportError(f"This document exceeds the {max_bytes // MIB} MB limit.")
                data = io.BytesIO()
                while True:
                    if time.monotonic() >= deadline:
                        raise ImportError("The download timed out. Try again.")
                    chunk = response.read1(65_536)
                    if not chunk:
                        break
                    if data.tell() + len(chunk) > max_bytes:
                        raise ImportError(f"This document exceeds the {max_bytes // MIB} MB limit.")
                    data.write(chunk)
                return data.getvalue(), response.headers.get_content_type(), response.headers.get_content_charset(), url
            except ssl.SSLCertVerificationError as exc:
                raise ImportError("The website's certificate could not be verified.") from exc
            except (OSError, http.client.HTTPException):
                continue
            finally:
                conn.close()
        else:
            raise ImportError("Could not download that document. Check the link and try again.")
    raise ImportError("That link redirects too many times.")


def clean(text):
    return " ".join(text.split())


def block(kind, text):
    return {"kind": kind, "text": text}


def section(title, blocks):
    return {"title": title, "blocks": blocks}


def text_blocks(text, pdf=False):
    paragraphs = re.split(r"\n[ \t]*\n+", text.replace("\r\n", "\n").replace("\r", "\n"))
    if pdf:
        paragraphs = [part for para in paragraphs for part in re.findall(
            r"(?:[^\n]*\n){1,6}|[^\n]+", para
        )]
    # Split long unbroken paragraphs so reading anchors stay useful when zooming.
    result = []
    for para in paragraphs:
        remaining = clean(para)
        while len(remaining) > 2800:
            end = remaining.rfind(" ", 1500, 2800)
            end = 2800 if end == -1 else end
            result.append(block("p", remaining[:end]))
            remaining = remaining[end:].lstrip()
        if remaining:
            result.append(block("p", remaining))
    return result


def title_from_name(name):
    stem = PurePosixPath(unquote(name or "")).stem
    return clean(stem.replace("_", " ").replace("-", " "))[:180] or "Untitled document"


def html_blocks(root):
    supported = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre",
                 "figcaption", "dt", "dd", "tr"}
    blocks = []
    for node in root.find_all(supported):
        if any(parent.name in supported for parent in node.parents if parent is not root):
            continue
        text = node.get_text(" ", strip=True)
        if node.name == "pre" and text:
            blocks.append(block("code", node.get_text().strip()))
        elif text:
            kind = "h" if node.name.startswith("h") else {
                "li": "li", "blockquote": "quote"
            }.get(node.name, "p")
            blocks.append(block(kind, clean(text)))
    return blocks or text_blocks(root.get_text("\n\n", strip=True))


def html_document(data, name, charset=None):
    soup = BeautifulSoup(data, "html.parser", from_encoding=charset)
    title_tag = soup.select_one('meta[property="og:title"]')
    author_tag = soup.select_one('meta[name="author"]') or soup.select_one('meta[property="article:author"]')
    for node in soup.select(
        'script, style, nav, footer, aside, form, template, noscript, iframe, svg, '
        '[hidden], [aria-hidden="true"], [role="navigation"]'
    ):
        node.decompose()
    candidates = soup.select('article, main, [role="main"]')
    root = max(candidates, key=lambda item: len(item.get_text(strip=True))) if candidates else (soup.body or soup)
    heading = root.find("h1")
    title = (title_tag and title_tag.get("content")) or (heading and heading.get_text(" ", strip=True))
    title = title or (soup.title and soup.title.get_text(" ", strip=True)) or title_from_name(name)
    title = clean(title)[:180] or title_from_name(name)
    if heading is not None and clean(heading.get_text(" ", strip=True)) == title:
        heading.decompose()
    sections = []
    active_title = title
    active = []
    for item in html_blocks(root):
        if item["kind"] == "h" and len(active) >= 3 and len(sections) < 79:
            sections.append(section(active_title, active))
            active_title, active = item["text"][:180], []
        else:
            active.append(item)
    if active:
        sections.append(section(active_title, active))
    author = author_tag.get("content", "") if author_tag else ""
    return title, clean(author)[:120], sections


def epub_document(data, name):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            toc = ElementTree.fromstring(read_epub_entry(book, "META-INF/container.xml"))
            rootfile = next(node for node in toc.iter() if node.tag.split("}")[-1] == "rootfile")
            package_path = rootfile.attrib["full-path"]
            package = ElementTree.fromstring(read_epub_entry(book, package_path))
            manifest = {node.attrib["id"]: node.attrib["href"] for node in package.findall(".//{*}manifest/{*}item")}
            title = clean(package.findtext(".//{*}metadata/{*}title", "")) or title_from_name(name)
            author = clean(package.findtext(".//{*}metadata/{*}creator", ""))
            sections = []
            expanded = 0
            for chapter in package.findall(".//{*}spine/{*}itemref"):
                href = manifest.get(chapter.get("idref"))
                if not href:
                    continue
                path = posixpath.normpath(posixpath.join(
                    posixpath.dirname(package_path), unquote(urlsplit(href).path)
                ))
                source = read_epub_entry(book, path)
                expanded += len(source)
                if expanded > 16 * 1024 * 1024 or len(sections) >= 800:
                    raise ImportError("This EPUB is too large to open.")
                soup = BeautifulSoup(source, "html.parser")
                for node in soup.select("script, style, nav, template, svg"):
                    node.decompose()
                root = soup.body or soup
                heading = root.find(["h1", "h2", "h3"])
                heading_text = clean(heading.get_text(" ", strip=True))[:180] if heading else ""
                if heading:
                    heading.decompose()
                blocks = html_blocks(root)
                if blocks:
                    sections.append(section(heading_text or f"Section {len(sections) + 1}", blocks))
            return title[:180], author[:120], sections
    except (zipfile.BadZipFile, ElementTree.ParseError, DefusedXmlException,
            StopIteration, KeyError, RuntimeError, NotImplementedError) as exc:
        raise ImportError("Could not open this EPUB. Try an unencrypted EPUB file.") from exc


def read_epub_entry(book, path):
    info = book.getinfo(path)
    if info.file_size > 4 * 1024 * 1024:
        raise ImportError("A section in this EPUB is too large to open.")
    return book.read(info)


def pdf_document(data, name):
    try:
        with PDF_LOCK, pdfium.PdfDocument(data) as document:
            if len(document) > 800:
                raise ImportError("This PDF exceeds the 800-page limit.")
            meta = document.get_metadata_dict(skip_empty=True)
            title = clean(meta.get("Title", ""))[:180] or title_from_name(name)
            author = clean(meta.get("Author", ""))[:120]
            pages = []
            for index in range(len(document)):
                with closing(document[index]) as page, closing(page.get_textpage()) as textpage:
                    pages.append(section(f"Page {index + 1}", text_blocks(textpage.get_text_bounded(), pdf=True)))
            return title, author, pages
    except pdfium.PdfiumError as exc:
        raise ImportError("Could not open this PDF. Try an unencrypted PDF file.") from exc


def pdf_image(data, index):
    with PDF_LOCK, pdfium.PdfDocument(data) as document, closing(document[index]) as page:
        width, height = page.get_size()
        scale = min(2.5, 1750 / max(width, height, 1))
        with closing(page.render(scale=scale)) as bitmap:
            buffer = io.BytesIO()
            bitmap.to_pil().save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def import_document(data, name, mime="", charset=None, source="", *, max_bytes=MAX_BYTES):
    if not data:
        raise ImportError("This file is empty.")
    if len(data) > max_bytes:
        raise ImportError(f"This document exceeds the {max_bytes // MIB} MB limit.")
    name = name or "document"
    suffix = PurePosixPath(unquote(name)).suffix.lower()
    if b"%PDF-" in data[:1024] or mime == "application/pdf" or suffix == ".pdf":
        kind = "pdf"
        title, author, sections = pdf_document(data, name)
    elif data.startswith(b"PK") or mime == "application/epub+zip" or suffix == ".epub":
        kind = "epub"
        title, author, sections = epub_document(data, name)
    elif suffix in MARKDOWN_SUFFIXES or mime == "text/markdown":
        kind = "markdown"
        try:
            source_text = data.decode(charset or "utf-8-sig")
        except (UnicodeError, LookupError) as exc:
            raise ImportError("Could not read this Markdown file. Save it as UTF-8 and try again.") from exc
        title, author, sections = html_document(markdown(source_text, extensions=["fenced_code", "tables"]), name)
    elif mime in {"text/html", "application/xhtml+xml"} or suffix in {".html", ".htm", ".xhtml"}:
        kind = "web"
        title, author, sections = html_document(data, name, charset)
    elif mime == "text/plain" or suffix == ".txt":
        kind = "text"
        try:
            encoding = charset or ("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
            decoded = data.decode(encoding)
        except (UnicodeError, LookupError) as exc:
            raise ImportError("Could not read this text file. Save it as UTF-8 and try again.") from exc
        if "\x00" in decoded:
            raise ImportError("This file does not contain plain text.")
        title, author = title_from_name(name), ""
        blocks = text_blocks(decoded)
        sections = [section(title if i == 0 else f"Section {i // 16 + 1}", blocks[i:i + 16])
                    for i in range(0, len(blocks), 16)]
    else:
        raise ImportError("Use a PDF, EPUB, Markdown, TXT or HTML file, or a public article link.")
    if not sections:
        raise ImportError("No readable content was found in this document.")
    if sum(len(item["text"]) for sec in sections for item in sec["blocks"]) > MAX_TEXT:
        raise ImportError("This document contains too much text to import.")
    return {
        "title": title, "author": author, "kind": kind, "source": source,
        "sections": sections, "binary": data if kind == "pdf" else None,
    }
