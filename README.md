# WordAI – AI-Powered Intelligent Word Processor

A web-based word processor in the style of Microsoft Word and Google Docs, with real-time writing
assistance (spelling, grammar, style, next-word and sentence prediction) and an AI assistant panel.

**Built for offline servers.** Nothing in the application calls the internet: every library, font,
icon and AI model is bundled or runs on your own network. The built-in AI engines work with no model
download at all; a local LLM (Ollama, llama.cpp, vLLM, LocalAI, LM Studio) can be added for rewriting,
expanding and translating text.

---

## Contents

1. [Features](#features)
2. [Architecture](#architecture)
3. [Quick start with Docker](#quick-start-with-docker)
4. [Installing on an offline (air-gapped) server](#installing-on-an-offline-air-gapped-server)
5. [Adding a local language model](#adding-a-local-language-model)
   - [Deploying next to other services on a shared AI server](#deploying-next-to-other-services-on-a-shared-ai-server)
   - [Dictation and Read Aloud](#dictation-and-read-aloud)
6. [Configuration](#configuration)
7. [Backup and restore](#backup-and-restore)
8. [Development](#development)
9. [Testing](#testing)
10. [Keyboard shortcuts](#keyboard-shortcuts)
11. [Word (DOCX) compatibility](#word-docx-compatibility)
12. [Security](#security)
13. [Extending the system](#extending-the-system)
14. [Troubleshooting](#troubleshooting)

---

## Features

**Editor**
- A4 (and A3, A5, Letter, Legal, Executive, B5) pages with visible boundaries, margins, automatic
  pagination and manual page breaks (`Ctrl+Enter`), portrait/landscape, 1–3 columns.
- Headers and footers with page numbers (`{PAGE}` of `{PAGES}`), different first page.
- Ribbon with **File, Home, Insert, Layout, Review and AI Assistant** tabs: fonts, sizes, colours,
  highlight, bold/italic/underline/strike, sub/superscript, alignment, line spacing, indents, lists,
  styles (Normal, Headings, Quote, Code), tables (insert, add/remove rows/columns, merge/split, header
  row), images (upload, paste, resize, align), links, symbols, horizontal lines, find & replace,
  word count, track changes (accept/reject), zoom, print.
- Top bar with document name (click to rename), save status (*Saving… / Saved / Unsaved Changes /
  Save Failed*), save, download, undo, redo, print, AI assistant, settings and profile.
- Status bar with page count, word and character counts, page size, AI status and zoom.
- Dark and light themes.

**Real-time AI writing assistance** (runs while you type, without blocking typing)
- Red wavy underline: spelling, including context-aware spelling
  (“I am going to the *ofice tommorow*.” → office, tomorrow). British/Indian spellings are accepted.
- Blue underline: grammar (subject–verb agreement, articles, tense, prepositions, commonly confused
  words such as their/there/they’re, repeated words, fragments, punctuation).
- Green dotted underline: style and clarity (wordiness, redundancy, passive voice, informal words,
  long sentences).
- Click an underline to see a card with the **original sentence, the mistake, the recommended
  correction (and corrected sentence), an explanation**, and **Accept / Ignore / Add to dictionary**.
- **Grammarly-style proofreading with the local LLM.** When a local model is configured (and the
  grammar provider is *Automatic* or *Local LLM*, the default), every finished sentence is also
  proofread by the model, which catches what rules miss (missing articles, wrong verb forms,
  confused words, punctuation, capitalization). The corrections are turned into cards such as
  *Add an article*, *Correct the spelling*, *Change the verb form*, plus *Improve your text* rewrites
  for wordy sentences. Results are cached per sentence, so only new or edited sentences go to the
  model; the instant built-in checks keep working while it runs or if the AI server is down.
- **Proofread panel**: writing-quality score, All / Spelling / Grammar / Clarity filters, one card per
  suggestion with **Accept / Dismiss**, *Accept all corrections*, and a **Performance** report
  (word count, reading and speaking time, readability score, vocabulary) under Review › Performance.
- **Ghost text prediction**: grey sentence completion at the cursor. `Tab` accepts, `Esc` dismisses,
  keep typing to ignore, `Alt+]` / `Alt+[` cycle alternatives.
  “All departments are requested to submit” → “their respective reports before the stipulated deadline.”
- **Next-word suggestions** (IntelliSense style): “Please find” → attached / below / enclosed.
  `Alt+1…5` inserts a suggestion.
- Predictions are context-aware: they learn from the current document and from each user’s own
  documents (a personal language model is updated in the background).

**AI assistant panel** – Correct Grammar, Improve Writing, Rewrite, Professional Tone, Simplify,
Expand, Summarize, Continue Writing, Translate, Change Tone, Explain; applied to the selection, the
current paragraph or the whole document. Results are never applied automatically: choose **Replace
Selected Text, Insert Below, Copy, Reject** or **As tracked change**. Operations that need a language
model are marked with a lock until an administrator configures one.

**Documents** – create (blank or from templates), open, edit, save, save as, rename, delete (trash with
restore), duplicate, upload `.docx`, download `.docx`, export PDF, HTML and plain text, recent
documents, search, sharing with view/edit permission, metadata (owner, dates, size, version),
configurable autosave, version history with preview and restore, conflict detection when two people
edit the same document.

**Administration** – AI provider/model/endpoint/local server URL/API key/temperature/context size/
timeouts, feature toggles, debounce intervals, upload size, autosave interval, version retention,
user management (roles Administrator and Normal User), audit log browser and AI usage statistics.

## Architecture

```
Browser ── Nginx (edge, :80) ─┬─ /            → frontend   (React SPA served by Nginx)
                              ├─ /api/        → backend    (Django REST Framework, ASGI/uvicorn)
                              ├─ /ws/         → backend    (Django Channels WebSocket: real-time AI)
                              └─ /django-admin/            (Django admin)
backend ── PostgreSQL (documents, users, versions, audit logs)
        ── Redis (cache, WebSocket channel layer, Celery broker)
        ── Celery worker + beat (personal language models, version and log pruning)
        ── optional: Ollama / OpenAI-compatible LLM server, LanguageTool, LibreTranslate (all local)
```

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tiptap 3 / ProseMirror, Bootstrap 5, Bootstrap Icons, Axios, React Context |
| Backend | Python 3.13, Django 5.2, Django REST Framework, Django Channels, Celery |
| Data | PostgreSQL 17, Redis 7 |
| Documents | python-docx (DOCX import/export), WeasyPrint (PDF), nh3 (HTML sanitising) |
| AI (built in) | 4-gram language model with stupid back-off (base + personal + document models), contextual spell checker (pyspellchecker dictionary + language-model ranking), rule-based grammar and style engine, TextRank summariser |
| AI (optional) | Ollama, any OpenAI-compatible local server, LanguageTool server, LibreTranslate |
| Deployment | Docker, Docker Compose, Nginx |

```
backend/
  config/            settings, ASGI/WSGI, Celery, URLs
  apps/accounts/     users (UserMaster), roles, settings (UserSettings), sessions, auth API
  apps/documents/    DocumentMaster, DocumentContent, DocumentVersion, DocumentSharing, assets, API
  apps/docio/        DOCX import/export, PDF export
  apps/ai/           engines (n-gram, spelling, grammar, assistant), providers, WebSocket consumer, AIRequestLog
  apps/audit/        AuditLog and API
  apps/common/       ApplicationSettings (admin settings), health checks, encryption
  samples/           sample documents loaded by `manage.py seed_demo`
  tests/             pytest suite
frontend/src/
  editor/            editor page, ribbon, dialogs, AI panel, Tiptap extensions, hooks
  pages/             login, documents dashboard, profile, administration
  api/, ai/          REST client and WebSocket AI client
nginx/               edge reverse proxy
scripts/             backup, restore, offline image bundle, load test
samples/             sample .docx files for upload tests
```

## Quick start with Docker

Requirements: Docker Engine 24+ with the Compose plugin, 2 CPU cores and 4 GB RAM (more for a local LLM).

```bash
cp .env.example .env
# Edit .env: set DJANGO_SECRET_KEY, POSTGRES_PASSWORD, ADMIN_PASSWORD,
# DJANGO_ALLOWED_HOSTS and DJANGO_CSRF_TRUSTED_ORIGINS (the address users type in the browser).
docker compose up -d --build
```

Open `http://<server>/` and sign in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.
Set `LOAD_DEMO_DATA=true` to also create `demo_admin` and `demo_user` (password `Demo-Passw0rd!`)
with sample documents.

Containers: `nginx`, `frontend`, `backend`, `celery-worker`, `celery-beat`, `db`, `redis`
(plus optional `ollama`, `languagetool`, `libretranslate`). All have health checks and restart
automatically. Data lives in the named volumes `pgdata`, `redisdata`, `documents` (and `ollama`,
`libretranslate`).

```bash
docker compose ps                 # health status
docker compose logs -f backend    # logs
curl http://localhost/api/health/ready/
```

## Installing on an offline (air-gapped) server

The server never needs internet access. Everything is packed into **one file** on a machine that has
internet access (Linux or WSL with Docker and the compose plugin), then installed with one command.

**1. On the connected machine**

```bash
git clone <this repository> && cd AI-Powered-Intelligent-Word-Processor-Application
./scripts/offline-build.sh                          # application only
./scripts/offline-build.sh --model qwen2.5:14b      # optional: also pack an Ollama model
```

This writes `dist/wordai-offline-<version>.tar.gz` and its `.sha256`. Other options:
`--with-ollama` (Ollama container, for servers without Ollama), `--with-languagetool`,
`--with-libretranslate`.

**2. Copy** both files to the offline server (USB drive, internal file share or `scp` inside the LAN).

**3. On the offline server** (needs Docker Engine and the compose plugin, installed from offline packages)

```bash
sha256sum -c wordai-offline-1.0.0.tar.gz.sha256
tar -xzf wordai-offline-1.0.0.tar.gz
cd wordai-offline-1.0.0
sudo ./install.sh --port 8088
```

`install.sh` checks the copy, loads the images, creates `.env` with generated secrets and an
administrator password, adds the server's host name and IP addresses to the allowed hosts, refuses a
port that is already taken, starts the stack, waits until it is healthy and prints the address and the
administrator sign-in. Useful options:

| Option | Meaning |
|---|---|
| `--port 8088` | Host port for the web site |
| `--host wordai.intranet` | Extra host name users type in the browser (repeatable) |
| `--ollama-url http://host.docker.internal:11434 --model qwen2.5:14b` | Use the Ollama service already running on this server |
| `--ollama-url http://ollama:11434 --model llama3.1:8b` | Use the Ollama container from a `--with-ollama` package |
| `--demo` | Load demo users and sample documents |
| `--no-start` | Load images and write `.env` only |

**Upgrading:** unpack the new package next to the old one and run `sudo ./install.sh` in the new folder.
It finds the `.env` of the earlier install in a sibling folder and reuses it (the database password must
stay the same); if it cannot find one it stops and asks you to copy it, rather than creating new passwords. Documents stay in the Docker volumes (project name `wordai`). Take a
backup first with `./scripts/backup.sh`.

The older two-step scripts still work: `./scripts/offline-bundle.sh` (images only) on the connected
machine and `./scripts/offline-load.sh dist/wordai-images-<tag>.tar.gz` next to a copy of the
repository on the server.

Everything the browser needs (JavaScript, CSS, fonts, icons) is served by the server itself, and the
Content-Security-Policy set by Nginx blocks any external resource. AI endpoints are validated to be on
the local network (loopback, private addresses or Docker service names); public addresses are rejected
unless `AI_ALLOW_EXTERNAL_ENDPOINTS=true`.

## Adding a local language model

The built-in engines handle spelling, grammar, style, predictions, summarising, simplifying and
professional tone without any model. A local LLM adds Expand, Explain, Translate and higher-quality
rewriting and continuation.

### Option A: an Ollama server that already runs on the host (recommended when you have one)

If Ollama is installed directly on the server (for example as the `ollama` systemd service on port
11434), reuse it; there is no need for a second copy. The backend containers reach the host as
`host.docker.internal`:

```bash
ollama list                                   # on the host: models that are already installed
docker compose exec backend python manage.py configure_ai \
    --provider ollama --url http://host.docker.internal:11434 --model <name from ollama list> --check
```

**Faster live checks with a second, smaller model.** Live grammar checking and sentence predictions
run on every pause in typing, so they benefit from a smaller model, while the AI Assistant keeps the
larger one:

```bash
docker compose exec backend python manage.py configure_ai --fast-model qwen3:8b   # "" = use the main model
```

(also under Administration › AI providers › *Fast model*, or `install.sh --fast-model qwen3:8b`). With two
GPUs, let Ollama keep both models loaded so they never unload each other: add
`Environment="OLLAMA_MAX_LOADED_MODELS=2"` (and optionally `Environment="OLLAMA_NUM_PARALLEL=2"`) with
`sudo systemctl edit ollama`, then restart Ollama. Assistant answers are streamed into the panel as the
model writes them, and long documents are processed in paragraph chunks so answers are never cut off.

Notes:
- Ollama must listen on more than `127.0.0.1`. If `ss -tlnp | grep 11434` shows `127.0.0.1:11434`, add
  `Environment="OLLAMA_HOST=0.0.0.0:11434"` with `sudo systemctl edit ollama` and restart it. If a
  firewall (ufw) is active, allow the Docker networks: `sudo ufw allow from 172.16.0.0/12 to any port 11434`.
- To add a model to the host Ollama offline, copy a `.gguf` file to the server and run
  `ollama create <name> -f Modelfile` with a Modelfile containing `FROM /path/to/model.gguf`.
- Several applications can share one Ollama. `OLLAMA_KEEP_ALIVE` in `.env` controls how long this app
  keeps its model loaded.

### Option B: Ollama inside this Docker Compose stack

On a machine with internet access, download the model(s) and pack them:

```bash
./scripts/offline-bundle.sh --with-ollama           # includes the ollama/ollama image in the bundle
./scripts/ollama-export-model.sh llama3.2:3b        # writes dist/ollama-models-llama3.2_3b.tar.gz
```

Copy both files to the offline server, then:

```bash
./scripts/offline-load.sh dist/wordai-images-1.0.0.tar.gz
./scripts/ollama-import-model.sh dist/ollama-models-llama3.2_3b.tar.gz   # loads it and configures the app
echo "COMPOSE_PROFILES=ollama" >> .env                                   # start Ollama with the stack from now on
```

A `.gguf` file (from a USB drive, say) can be registered directly:
`./scripts/ollama-import-gguf.sh /media/usb/model.gguf my-model` (add `--template chatml` or
`--template llama3` if the file has no chat template).

### Choosing a model

| Hardware | Suggested models |
|---|---|
| CPU only, 16 GB RAM | `llama3.2:3b`, `qwen2.5:3b` (a few seconds per answer) |
| GPU with 8 GB+ VRAM, or 32 GB RAM | `llama3.1:8b`, `qwen2.5:7b`, `mistral:7b` |
| GPU with 24 GB+ VRAM | `qwen2.5:14b`, `gemma3:27b` |
| 2× Quadro P6000 (24 GB each, Pascal), shared with other services | `qwen2.5:14b` (about 10 GB at Q4); `llama3.1:8b` (about 6 GB) if other services leave less than 12 GB free |

Pascal cards (P6000, P40, P100) have no tensor cores and run models at Q4 quantisation well; avoid
models above 14B on a GPU that is shared, because a 27B/32B model needs 18–20 GB and will push the
other services' models off the GPU. Check free memory with `nvidia-smi` before choosing.

On CPU-only servers raise the timeout: `configure_ai --timeout 180`. The context window sent to Ollama
follows *Max context (characters)* in Administration, so long documents are not cut off.

### Deploying next to other services on a shared AI server

Typical case: a GPU server that already runs other applications on ports 80, 443/4443, 8000, 8008,
and an Ollama systemd service on port 11434. This application only needs **one free host port**
(the example uses **8088**) and reuses the existing Ollama.

1. **Check the port is free and Ollama is running**

   ```bash
   ss -tlnp | grep -E ':8088 |:11434 '     # 8088 must not be listed; 11434 should be
   ollama list                              # models already on the server
   nvidia-smi                               # free GPU memory (see "Choosing a model")
   ```

2. **Let containers reach Ollama.** If `ss` shows `127.0.0.1:11434`, make Ollama listen on all
   interfaces (if it shows `*:11434` or `0.0.0.0:11434`, skip this):

   ```bash
   sudo systemctl edit ollama      # add:  [Service]  Environment="OLLAMA_HOST=0.0.0.0:11434"
   sudo systemctl restart ollama
   sudo ufw allow from 172.16.0.0/12 to any port 11434 proto tcp   # only if ufw is active
   ```

3. **Load the images** (built on a connected machine with `./scripts/offline-bundle.sh`, see
   [Installing on an offline server](#installing-on-an-offline-air-gapped-server)), then edit `.env`:

   ```ini
   HTTP_PORT=8088
   DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,backend,<server-ip>
   DJANGO_CSRF_TRUSTED_ORIGINS=http://<server-ip>:8088
   AI_LOCAL_SERVER_URL=http://host.docker.internal:11434
   ```

   The stack uses its own Postgres, Redis and Docker network, so it does not touch the other
   applications' databases or ports.

4. **Start it and point the AI at the host Ollama**

   ```bash
   docker compose up -d --no-build --pull never
   docker compose exec backend python manage.py configure_ai \
       --provider ollama --url http://host.docker.internal:11434 --model qwen2.5:14b --check
   ```

   If the model is not on the server yet, copy it from a connected machine:
   `./scripts/ollama-export-model.sh qwen2.5:14b` there, then on the server unpack it into the host
   Ollama's folder and restart it (or import a `.gguf` file with `ollama create`):

   ```bash
   sudo tar -C /usr/share/ollama/.ollama -xzf dist/ollama-models-qwen2.5_14b.tar.gz
   sudo chown -R ollama:ollama /usr/share/ollama/.ollama/models && sudo systemctl restart ollama
   ollama list
   ```

5. Open `http://<server-ip>:8088`. A vLLM server that already runs on the host can be used instead with
   `--provider openai_compatible --url http://host.docker.internal:8001/v1 --model <served model name>`.

### Managing the AI settings

Administrators can change everything in **Administration → AI providers** (provider, URL, **List
models**, **Test connection**). The same is available on the server without a browser:

```bash
docker compose exec backend python manage.py configure_ai            # show current settings
docker compose exec backend python manage.py configure_ai --check    # test the connection
docker compose exec backend python manage.py configure_ai --provider builtin   # back to offline engines only
```

### llama.cpp, vLLM, LocalAI, LM Studio

Choose *OpenAI-compatible local server* and set the API base URL, e.g. `http://llm-server:8080/v1`
(any host on your network; a vLLM server on this host's port 8001 is `http://host.docker.internal:8001/v1`). An API key is optional; it is stored encrypted and never sent to browsers.

### LanguageTool and LibreTranslate (optional)

`docker compose --profile languagetool up -d` and select *Self-hosted LanguageTool* as the grammar
provider (`http://languagetool:8010`). For translation without an LLM, start
`--profile libretranslate` (download its language models on a connected machine first, as with Ollama)
and select *Self-hosted LibreTranslate*.

### Dictation and Read Aloud

**Dictate** (Home and Review tabs, `` Alt+` ``) types what you say. Speech is recognised on this server, never
online: the browser's built-in speech recognition is not used because Chrome and Edge send that audio to
cloud services.

* Engine `vosk` (default): a Vosk model inside the backend container recognises speech on the CPU and
  words appear while you speak. The model is downloaded into the backend image **when it is built** (on a
  machine with internet); choose it with `VOSK_MODEL` in `.env` or `./scripts/offline-build.sh --speech-model NAME`.
  The default `vosk-model-small-en-in-0.4` (Indian English, 36 MB, ~300 MB RAM per backend worker) is fast
  but makes more mistakes; `vosk-model-en-in-0.5` (1 GB, ~2–3 GB RAM per worker, slower first start) is much
  more accurate. Other languages: https://alphacephei.com/vosk/models.
* Engine `whisper`: set `SPEECH_ENGINE=whisper` and `SPEECH_WHISPER_URL` to a Whisper server on your network
  with an OpenAI-compatible `/v1/audio/transcriptions` endpoint (faster-whisper-server/speaches,
  whisper.cpp `server`, or vLLM serving `openai/whisper-large-v3` on the GPU). Most accurate (accents,
  names, numbers) and it adds punctuation itself, but text appears after each pause instead of while you speak.
* `SPEECH_ENGINE=off` hides dictation.

Spoken commands (both engines): “comma”, “full stop”, “question mark”, “exclamation mark”, “colon”,
“semicolon”, “pipe symbol”, “hyphen”, “dash”, “open/close bracket”, “open/close quote”, “add period”,
“end this sentence and start a new sentence” (or “new sentence”), “new line”, “new paragraph”,
“delete last word”, “scratch that” (removes the last thing you said), “literal comma” (types the word) and
“stop dictation”. “add”/“insert” in front is optional (“add comma”). The next word after a full stop gets a
capital letter, and punctuation attaches to the previous word even after a pause.

**HTTPS is required for the microphone.** Browsers allow it only on `https://` pages (or `localhost`). The
bundled Nginx therefore also listens on `HTTPS_PORT` (default 8443, `install.sh --https-port N`) with a
self-signed certificate made on first start for `TLS_HOSTS`. Users open `https://<server>:8443`, accept the
certificate warning once (or the administrator distributes `server.crt` from the `certs` volume, or replaces
it with a company certificate: copy `server.crt` and `server.key` into the volume and restart nginx). On the
plain `http://` address the Dictate button explains this and links to the HTTPS address.

**Read Aloud** (Home and Review tabs, `Ctrl+Alt+Space`) reads from the cursor, or the selection, highlighting
the sentence and word being read, with pause, skip, speed and voice controls. It uses the voices installed
on the user's computer (Windows and macOS include several; Linux needs `espeak-ng` and `speech-dispatcher`).
Only offline voices are offered: network voices such as Chrome's “Google …” voices would send the text online.

## Configuration

Server-level settings come from `.env` (see `.env.example` for every option):

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required. Long random string. |
| `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` | Host names / origins users browse to. |
| `SECURE_COOKIES` | `true` when served over HTTPS. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | First administrator, created once. |
| `POSTGRES_*`, `POSTGRES_POOL_MAX_SIZE` | Database and connection pool. |
| `WEB_CONCURRENCY`, `CELERY_CONCURRENCY` | Backend and worker processes. |
| `AI_PROVIDER`, `AI_MODEL`, `AI_LOCAL_SERVER_URL`, `AI_API_ENDPOINT`, `AI_API_KEY` | Initial AI settings. |
| `MAX_UPLOAD_MB`, `NGINX_MAX_BODY_SIZE` | Upload limits. |
| `AI_ALLOW_EXTERNAL_ENDPOINTS` | Keep `false` on offline servers. |
| `THROTTLE_USER`, `THROTTLE_AI`, `THROTTLE_LOGIN`, `THROTTLE_UPLOAD` | Rate limits (e.g. `30000/hour`). |
| `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, `SESSION_COOKIE_AGE` | Sign-in protection. |

Everything else is changed at runtime in **Administration** (stored in the `ApplicationSettings`
table): AI provider and model, endpoint, temperature, context size, output tokens, timeout, feature
toggles, debounce intervals, autosave interval, snapshot interval, upload size, versions kept and
translation languages. Users can turn individual assistance features off and set their own autosave
interval (0 = off) under **Profile & preferences**.

## Backup and restore

```bash
./scripts/backup.sh /srv/backups          # database dump + document files + .env copy
./scripts/restore.sh /srv/backups/wordai-20261216-101500
```

Schedule the backup with cron, e.g. `0 2 * * * /opt/wordai/scripts/backup.sh /srv/backups`, and copy
backups off the server. Restoring replaces the current data (you are asked to confirm).

## Development

Backend (Python 3.12+):

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
export DJANGO_DEBUG=1 DB_ENGINE=sqlite          # SQLite and in-memory cache/channels; no Redis needed
python manage.py migrate
python manage.py build_language_model
python manage.py seed_demo                       # demo_admin / demo_user, password Demo-Passw0rd!
uvicorn config.asgi:application --reload --port 8000
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173, proxies /api and /ws to http://127.0.0.1:8000
```

## Testing

```bash
cd backend && python -m pytest          # API, permissions, documents, DOCX/PDF, AI engines, performance
cd frontend && npm test                 # editor, formatting, shortcuts, suggestions, predictions, saving, downloads
cd frontend && npm run build            # type check + production build
```

Load test against a running server (simulates people typing: analysis, prediction and saving):

```bash
python scripts/perf_test.py --url http://localhost --username demo_user --password 'Demo-Passw0rd!' --users 20 --duration 60
```

Reference result on a 4-core VM with PostgreSQL and Redis, 20 simultaneous writers, built-in engines:
analysis p95 ≈ 140 ms, prediction p95 ≈ 120 ms, save p95 ≈ 190 ms, no errors.

Sample `.docx` files for upload tests are in `samples/`; the same documents (including one full of
deliberate mistakes) are created by `seed_demo`.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | Bold / italic / underline |
| `Ctrl+Z` / `Ctrl+Y` (or `Ctrl+Shift+Z`) | Undo / redo |
| `Ctrl+S` | Save (creates a version) |
| `Ctrl+P` | Print |
| `Ctrl+F` | Find and replace |
| `Ctrl+K` | Insert link |
| `Ctrl+A`, `Ctrl+C`, `Ctrl+X`, `Ctrl+V` | Select all, copy, cut, paste |
| `Ctrl+Enter` | Page break |
| `Ctrl+]` / `Ctrl+[` | Increase / decrease indent |
| `Tab` / `Esc` | Accept / dismiss ghost-text prediction |
| `Alt+]` / `Alt+[` | Next / previous prediction |
| `Alt+1` … `Alt+5` | Insert next-word suggestion |
| `` Alt+` `` | Start / stop dictation |
| `Ctrl+Alt+Space` | Read aloud from the cursor (or the selection) / stop |

On macOS use `Cmd` instead of `Ctrl`.

## Word (DOCX) compatibility

Imported and exported: paragraphs and headings, fonts, sizes, colours, highlight, bold/italic/
underline/strike, sub/superscript, alignment, indents, spacing, bulleted and numbered lists (nested),
tables (merged cells, shading, header rows), images, hyperlinks, page breaks, page size, orientation,
margins, headers and footers with page numbers, tracked insertions and deletions.

Not supported (reported after upload, with a visible placeholder in the document where content would
otherwise disappear): comments, footnotes/endnotes, text boxes and shapes, charts and SmartArt,
equations, embedded objects, form fields, section-specific layouts (the first section’s layout is
used), macros (macro-enabled files are rejected).

Known limitations: a single block taller than a page (e.g. a very long table) is not split across
pages on screen (it is in PDF/print); multi-column page breaks on screen are approximate; printing
uses the generated PDF so the printout matches the export exactly.

## Security

- Session authentication with CSRF protection; optional personal API tokens; sign-in lockout after
  repeated failures; password policy; password change signs out other sessions; session list with
  remote sign-out.
- Roles: **Administrator** (settings, users, audit logs) and **Normal User**. Documents are visible
  only to their owner and the people they are shared with (view or edit); other users get *404*.
- All HTML is sanitised on save; uploads are size-limited, type-checked by content (not extension),
  checked for zip bombs and macros; images are sniffed and served with `nosniff`.
- AI API keys are encrypted at rest and never returned by the API.
- Audit log of sign-ins, failures, document create/open/save/share/delete/restore/download, user and
  settings changes, with IP address and user agent.
- Nginx sets CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy` and rate-limits sign-in.

## Extending the system

- **AI providers**: implement `apps/ai/providers/base.py:LLMProvider` (complete, chat, health,
  list_models) and register it in `apps/ai/service.py:build_llm`.
- **Assistant operations**: add a prompt in `apps/ai/prompts.py` and an entry in the operation list of
  `frontend/src/editor/AIPanel.tsx`; optionally a built-in fallback in `engines/assistant_builtin.py`.
- **Grammar rules**: add a function decorated with `@rule("grammar" | "style")` in
  `apps/ai/engines/grammar.py`.
- **Prediction domain vocabulary**: add text files to `apps/ai/data/corpus/` and run
  `manage.py build_language_model` (done automatically on container start).
- **Languages**: spelling uses the offline pyspellchecker English dictionary (other bundled
  pyspellchecker languages can be wired into `engines/spelling.py`); translation languages are
  configured by administrators.
- **Document formats**: converters live in `apps/docio/`; the download view dispatches on `format`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Sign-in returns 403 / “Origin checking failed” | Make sure you run the current `nginx` image (it forwards the port in the Host header). If another proxy sits in front of Nginx, add the exact browser origin (scheme, host, port), e.g. `http://192.168.1.247:8080`, to `DJANGO_CSRF_TRUSTED_ORIGINS`. |
| “Bad Request (400)” | Add the server’s host name or IP (without port) to `DJANGO_ALLOWED_HOSTS`. |
| Status bar shows “AI (HTTP mode)” | The WebSocket is blocked: check that `/ws/` reaches the backend through any proxy in front of Nginx. The editor keeps working over HTTP meanwhile. |
| “AI endpoints must be on the local network” | Use a private IP, `localhost` or a Docker service name for the LLM URL. |
| Expand/Translate are locked | Configure a local LLM (or LibreTranslate for translation) in Administration. |
| Upload rejected as too large | Raise *Max upload size* in Administration and `NGINX_MAX_BODY_SIZE`. |
| PDF fonts look different | The backend image includes Carlito/Caladea/Liberation fonts (metric-compatible with Calibri, Cambria, Arial, Times New Roman); add other fonts to the image if needed. |
