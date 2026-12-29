# Folio

Folio is a personal document library and reader for phones and laptops. Add a public URL or upload a document, then reopen it at your last reading position. Use the bookmark button to save a place and select text to highlight it. The library has separate views for your bookmarks and highlights.

## Run on your laptop

Use Python 3.11 or newer.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open [Folio on your laptop](http://127.0.0.1:8000).

## Open the same library on your phone

On a trusted home network, run the same server with `python app.py --host 0.0.0.0` using the virtual environment. Connect your phone to the same network and open port 8000 at your laptop’s local IP address. The server prints the address at startup. If your device uses another hostname or IP, add it with `--allow-host`.

Folio is a single-user server. Your laptop must be running the server while you read on your phone. Keep a password-free local instance on a trusted network.

## Import from GitHub

Open **Add document → Web link** and paste a GitHub URL.

Folio accepts GitHub files up to 100 MiB (104,857,600 bytes).

- Paste a repository’s main URL, such as `https://github.com/owner/repository`, to choose a readable file from its default branch. The picker shows up to 300 matches. For a file outside that list, paste its file link directly.
- Paste a file’s GitHub page or raw URL to import that file directly. Folio fetches the file contents and saves a copy in your library.

For a private repository or GitHub API rate limits, add `FOLIO_GITHUB_TOKEN` in your Render service’s **Environment** page. Use a fine-grained GitHub personal access token scoped to the repositories you want to read, with **Contents: Read-only** permission. The token is used for server-side GitHub API requests. See [GitHub token setup](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).

## Deploy on Render

Put this project in a Git repository with `render.yaml` at its root and connect it as a Render Blueprint. The Blueprint defines a paid web service and a 1 GB persistent disk mounted at `/var/data`. Your documents, progress, bookmarks, and highlights are stored there. See [Render Blueprint setup](https://render.com/docs/infrastructure-as-code).

Render calls `GET /healthz` to check the app and its SQLite database. For an existing Render web service, set its **Health Check Path** to `/healthz`. For a custom domain, add its hostname to `FOLIO_ALLOWED_HOSTS` in the service's environment. Use a comma between multiple hostnames. See [Render health checks](https://render.com/docs/health-checks).

To sign in on each device, use the username `folio` and the value of `FOLIO_PASSWORD` from your Render service's Environment page. The Blueprint generates this password. Requests to `/healthz` can run without signing in.

Paid compute stays running while idle. Render's free web services sleep and their local filesystem is temporary. See [free service limits](https://render.com/docs/free) and [persistent disks](https://render.com/docs/disks).

## Supported documents

- Add public HTTP or HTTPS links to articles, PDFs, EPUBs, Markdown, or plain text.
- Upload PDF, EPUB, Markdown, TXT, and HTML files up to 25 MB.
- Switch a PDF between **Original** and **Text view**. Select and highlight in Text view. Scanned pages without an embedded text layer can be viewed and bookmarked in Original.
- EPUBs and articles use a reflowable text view. Their images, scripts, and interactive elements are omitted. EPUB files must be unencrypted.

Folio stores your library, position, bookmarks, and highlights in `data/folio.sqlite3`. Use `--database` or `FOLIO_DB` to set another location. Back up the database using SQLite’s backup command, or copy it while the server is stopped. Theme and text size are browser preferences.

The included sample texts and cover artwork are original to Folio.
