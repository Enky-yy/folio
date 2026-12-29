"""Resolve public GitHub file links and list readable files in a repository."""

import json
import re
from pathlib import PurePosixPath
from urllib.parse import quote, unquote, urlsplit

from documents import DOCUMENT_SUFFIXES, MAX_BYTES, fetch_document
from documents import ImportError as DocumentImportError

RAW_HOST = "https://raw.githubusercontent.com/"
GITHUB_MEDIA_TYPE = "application/vnd.github+json"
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


def github_json(path):
    data, _, _, _ = fetch_document("https://api.github.com" + path, accept=GITHUB_MEDIA_TYPE)
    try:
        return json.loads(data)
    except (UnicodeError, ValueError) as exc:
        raise DocumentImportError("GitHub returned a response Folio could not read.") from exc


def repository_files(repository):
    repo_path = f"/repos/{repository}"
    try:
        latest = github_json(f"{repo_path}/commits?per_page=1")
        if latest == []:
            raise DocumentImportError("This GitHub repository is empty.")
        commit = latest[0]["sha"]
        tree_sha = latest[0]["commit"]["tree"]["sha"]
        if not all(isinstance(ref, str) and re.fullmatch(r"[a-fA-F0-9]{40}", ref) for ref in (commit, tree_sha)):
            raise ValueError("Invalid GitHub object identifier")
        tree = github_json(f"{repo_path}/git/trees/{tree_sha}?recursive=1")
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
                or type(size) is not int or not 0 < size <= MAX_BYTES):
            continue
        url = prefix + quote(path)
        if len(url) <= 4096:
            files.append({"path": path, "url": url})
    files.sort(key=lambda file: file["path"].casefold())
    return {"repository": repository, "files": files[:MAX_LIST_FILES],
            "truncated": bool(tree.get("truncated")) or len(files) > MAX_LIST_FILES}
