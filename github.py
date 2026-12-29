"""Resolve GitHub file links and list readable files in a repository."""

import json
import re
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlencode, urlsplit

from documents import DOCUMENT_SUFFIXES, MIB, DownloadHTTPError, fetch_document
from documents import ImportError as DocumentImportError

RAW_HOST = "https://raw.githubusercontent.com/"
GITHUB_MEDIA_TYPE = "application/vnd.github+json"
GITHUB_RAW_MEDIA_TYPE = "application/vnd.github.raw+json"
GITHUB_MAX_BYTES = 100 * MIB
GITHUB_DOWNLOAD_OPTIONS = {"max_bytes": GITHUB_MAX_BYTES, "timeout": 60}
MAX_LIST_FILES = 300


def github_target(url):
    """Return the download URL and, for repository roots, the owner and repository."""
    try:
        parsed = urlsplit(url)
        if (parsed.hostname not in {"github.com", "www.github.com"}
                or parsed.scheme not in {"http", "https"}
                or parsed.username is not None
                or parsed.port is not None and parsed.port != (443 if parsed.scheme == "https" else 80)
                or len(url) > 4096 or re.search(r"[\x00-\x20\x7f\\]", url)):
            return url, None
    except ValueError:
        return url, None

    owner, _, rest = parsed.path.strip("/").partition("/")
    repo, _, path = rest.partition("/")
    if not re.fullmatch(r"[A-Za-z0-9-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        return url, None
    repo = repo.removesuffix(".git")
    if repo in {"", ".", ".."}:
        return url, None
    repository = f"{owner}/{repo}"
    if not path:
        return url, repository
    route, _, file_path = path.partition("/")
    if route in {"blob", "raw"} and "/" in file_path:
        if PurePosixPath(unquote(file_path)).suffix.lower() not in DOCUMENT_SUFFIXES:
            raise DocumentImportError("Choose a PDF, EPUB, Markdown, TXT or HTML file from the repository.")
        return RAW_HOST + repository + "/" + file_path, None
    if route == "tree":
        raise DocumentImportError("Paste the repository’s main link to browse files, or paste a file link.")
    return url, None


def is_github_download(url):
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.hostname in {"raw.githubusercontent.com", "media.githubusercontent.com",
                           "release-assets.githubusercontent.com"}:
        return True
    return parsed.hostname in {"github.com", "www.github.com"} and bool(
        re.match(r"^/[^/]+/[^/]+/releases/download/", parsed.path)
    )


def github_error(error, token):
    if error.rate_limited:
        detail = "Try again later." if token else "Try again later or set FOLIO_GITHUB_TOKEN on the server."
        return DocumentImportError(f"GitHub’s API rate limit was reached. {detail}")
    if error.status == 401 and token:
        return DocumentImportError("GitHub rejected the server token. Check or replace FOLIO_GITHUB_TOKEN.")
    if error.status in {401, 403, 404}:
        detail = (
            "Check the link and give FOLIO_GITHUB_TOKEN Contents: Read-only access to this repository."
            if token else "Check the link. For private repositories or denied requests, set FOLIO_GITHUB_TOKEN on the server."
        )
        return DocumentImportError(f"GitHub returned HTTP {error.status}. {detail}")
    return error


def github_api(path, token, *, accept=GITHUB_MEDIA_TYPE, **options):
    url = "https://api.github.com" + path
    try:
        if token:
            return fetch_document(url, accept=accept, authorization=f"Bearer {token}", **options)
        return fetch_document(url, accept=accept, **options)
    except DownloadHTTPError as error:
        message = github_error(error, token)
        if message is error:
            raise
        raise message from error


def github_json(path, token):
    data, _, _, _ = github_api(path, token)
    try:
        return json.loads(data)
    except (UnicodeError, ValueError) as exc:
        raise DocumentImportError("GitHub returned a response Folio could not read.") from exc


def github_file_after_error(url, token, error, *, max_bytes=GITHUB_MAX_BYTES):
    """Use the authenticated Contents API when a GitHub raw URL denies access."""
    if not url.startswith(RAW_HOST) or error.status not in {401, 403, 404, 429}:
        return None
    relative = urlsplit(url).path.lstrip("/")
    owner, _, relative = relative.partition("/")
    repo, _, relative = relative.partition("/")
    if (not re.fullmatch(r"[A-Za-z0-9-]+", owner)
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo) or repo in {".", ".."}):
        return None
    for prefix in ("refs/heads/", "refs/tags/"):
        if relative.startswith(prefix):
            relative = relative.removeprefix(prefix)
            break
    encoded_ref, separator, encoded_path = relative.partition("/")
    ref, path = unquote(encoded_ref), unquote(encoded_path)
    if (not separator or not ref or any(part in {"", ".", ".."} for part in path.split("/"))
            or PurePosixPath(path).suffix.lower() not in DOCUMENT_SUFFIXES):
        return None
    if not token:
        raise github_error(error, token) from error
    query = urlencode({"ref": ref})
    contents = f"/repos/{owner}/{repo}/contents/{quote(path)}?{query}"
    options = {**GITHUB_DOWNLOAD_OPTIONS, "max_bytes": max_bytes}
    data, mime, charset, _ = github_api(contents, token, accept=GITHUB_RAW_MEDIA_TYPE, **options)
    return data, mime, charset, url.partition("?")[0].partition("#")[0]


def repository_files(repository, token=None, *, max_bytes=GITHUB_MAX_BYTES):
    repo_path = f"/repos/{repository}"
    try:
        latest = github_json(f"{repo_path}/commits?per_page=1", token)
        if latest == []:
            raise DocumentImportError("This GitHub repository is empty.")
        commit = latest[0]["sha"]
        tree_sha = latest[0]["commit"]["tree"]["sha"]
        if not all(isinstance(ref, str) and re.fullmatch(r"[a-fA-F0-9]{40}", ref) for ref in (commit, tree_sha)):
            raise ValueError("Invalid GitHub object identifier")
        tree = github_json(f"{repo_path}/git/trees/{tree_sha}?recursive=1", token)
        entries = tree["tree"]
        if not isinstance(entries, list):
            raise TypeError("Expected a GitHub tree listing")
    except DocumentImportError:
        raise
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise DocumentImportError("GitHub returned a repository listing Folio could not read.") from exc

    prefix = f"{RAW_HOST}{repository}/{commit}/"
    files = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "blob" or entry.get("mode") == "120000":
            continue
        path = entry.get("path")
        size = entry.get("size")
        if (not isinstance(path, str) or PurePosixPath(path).suffix.lower() not in DOCUMENT_SUFFIXES
                or type(size) is not int or not 0 < size <= max_bytes):
            continue
        url = prefix + quote(path)
        if len(url) <= 4096:
            files.append({"path": path, "url": url})
    files.sort(key=lambda file: file["path"].casefold())
    return {"repository": repository, "files": files[:MAX_LIST_FILES],
            "truncated": bool(tree.get("truncated")) or len(files) > MAX_LIST_FILES}
