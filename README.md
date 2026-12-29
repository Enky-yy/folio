# Folio

Folio is a document reader for phones and laptops with shared and private libraries. Each account has its own reading position, bookmarks, and highlights.

## Run on your laptop

Use Python 3.11 or newer.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py --set-owner-password
.venv/bin/python app.py
```

Sign in as `folio` with the password you just set. Open [Folio on your laptop](http://127.0.0.1:8000).

## Open the same library on your phone

On a trusted home network, run the same server with `python app.py --host 0.0.0.0` using the virtual environment. Connect your phone to the same network and open port 8000 at your laptop’s local IP address. The server prints the address at startup. If your device uses another hostname or IP, add it with `--allow-host`.

Your laptop must be running the server while you read on your phone. Use a trusted network for local HTTP access.

## Readers and shared documents

- In **Owner dashboard**, create reader accounts, grant or remove moderator access, reset passwords, and enable or disable accounts. Readers can change their own password under **My account**.
- Readers use **Request a book** to submit a title and track its status. The owner and moderators use **Book requests** to publish a book for a request or decline it. Publishing links the document to the request so the reader can open it directly.
- The owner and moderators can add permanent documents to **Shared**. The owner can remove shared documents. Each reader has their own reading progress, bookmarks, and highlights.
- Previously saved owner documents are accessible from **Library** with their existing expiry schedule. New uploads are published to **Shared**.
- The bundled sample books appear in the shared library.

## Reader signup and Google sign-in

**Create an account** on the sign-in page makes a reader account with access to the shared library. The owner can manage these accounts from the dashboard. Set `FOLIO_ALLOW_SIGNUP=0` to keep account creation owner-managed.

For Google sign-in, create a **Web application** OAuth client in Google Cloud and register the following authorized redirect URI. Replace the example host with your Render service’s hostname. See [Google OpenID Connect setup](https://developers.google.com/identity/openid-connect/openid-connect).

```text
https://your-service.onrender.com/sign-in/google/callback
```

Add the client ID and secret to your Render service’s **Environment** as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. If you use a custom domain, set `FOLIO_GOOGLE_REDIRECT_URI` to its full callback URL and add its hostname to `FOLIO_ALLOWED_HOSTS`. For local testing, register `http://localhost:8000/sign-in/google/callback` and open Folio at `http://localhost:8000`.

The first Google sign-in creates a reader account for that Google identity. Existing username and password accounts continue to use their own sign-in. Turning off self-signup also prevents new Google accounts from joining.

## Import from GitHub

Open **Publish document → Web link** and paste a GitHub URL.

The owner and moderators can publish GitHub files up to 100 MiB (104,857,600 bytes) to the shared library.

- Paste a repository’s main URL, such as `https://github.com/owner/repository`, to choose a readable file from its default branch. The picker shows up to 300 matches. For a file outside that list, paste its file link directly.
- Paste a file’s GitHub page or raw URL to import that file directly. Folio fetches the file contents and saves a copy in your library.

For a private repository or GitHub API rate limits, add `FOLIO_GITHUB_TOKEN` in your Render service’s **Environment** page. Use a fine-grained GitHub personal access token scoped to the repositories you want to read, with **Contents: Read-only** permission. The token is used for server-side GitHub requests initiated by the owner. See [GitHub token setup](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens).

## Deploy on Render

Put this project in a Git repository with `render.yaml` at its root and connect it as a Render Blueprint. The Blueprint defines a paid web service and a 1 GB persistent disk mounted at `/var/data`. Your documents, progress, bookmarks, and highlights are stored there. See [Render Blueprint setup](https://render.com/docs/infrastructure-as-code).

Render calls `GET /healthz` to check the app and its SQLite database. For an existing Render web service, set its **Health Check Path** to `/healthz`. For a custom domain, add its hostname to `FOLIO_ALLOWED_HOSTS` in the service's environment. Use a comma between multiple hostnames. See [Render health checks](https://render.com/docs/health-checks).

On first launch, Folio uses `FOLIO_PASSWORD` from the Render service’s Environment page to create the owner account `folio`. The Blueprint generates this initial password. Once the account exists, change its password under **My account**, or reset it from the server with `python app.py --set-owner-password`. Requests to `/healthz` can run without signing in.

Paid compute stays running while idle. Render's free web services sleep and their local filesystem is temporary. See [free service limits](https://render.com/docs/free) and [persistent disks](https://render.com/docs/disks).

## Supported documents

- Add public HTTP or HTTPS links to articles, PDFs, EPUBs, Markdown, or plain text.
- Upload PDF, EPUB, Markdown, TXT, and HTML files up to 25 MiB. The same limit applies to ordinary web links. GitHub files can be up to 100 MiB.
- Books have no page or chapter count limit. Folio loads the current PDF page or text section on demand and divides long chapters into smaller reading parts. Use **Contents** to jump to any page or section.
- Switch a PDF between **Original** and **Text view**. Select and highlight in Text view. Scanned pages without an embedded text layer can be viewed and bookmarked in Original.
- EPUBs and articles use a reflowable text view. Their images, scripts, and interactive elements are omitted. EPUB files must be unencrypted.

Folio stores your library, position, bookmarks, and highlights in `data/folio.sqlite3`. Use `--database` or `FOLIO_DB` to set another location. Back up the database using SQLite’s backup command, or copy it while the server is stopped. Theme and text size are browser preferences.

The included sample texts and cover artwork are original to Folio.
