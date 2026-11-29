# Sahayak — voice-first scheme helper

**Talk. Match. Fill. Submit it yourself.**

Sahayak is a hackathon prototype for a low-bandwidth PWA that helps low-literacy users in India discover government schemes and fill forms by speaking. It defaults to English and also supports Hindi/Hinglish, Marathi, Bengali, Tamil and Telugu. The assistant detects the language you speak and replies in it; you can also switch explicitly with “speak Hindi” / “हिंदी में बोलो”.

The assistant never guesses eligibility, amounts or “latest” news. Eligibility is decided by a deterministic rules engine over reviewed JSON. No API key is needed to start.

---

## Quick start

### Local (Python 3.11+)

```bash
cd sahayak
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m app.main
```

Open **http://localhost:3000** and tap the big mic button. Say **“demo”** for the preloaded Sunita persona.

### Docker

```bash
docker compose up --build
```

Open **http://localhost:3000**. The container includes Tesseract, but the app works without it (it falls back to the reviewed form guide).

### Chrome blocks the microphone — use HTTPS

Browsers only expose the microphone and Web Speech recognition in a **secure context**. `http://localhost` normally qualifies, but Chrome can still block speech recognition on port 3000 depending on flags, profiles or how you reach the app (e.g. a LAN IP). Use a locally generated certificate:

```bash
# 1. create a localhost certificate (valid 365 days, no keys or accounts)
.venv/bin/python tools/make_cert.py

# 2a. local Python
HTTPS_ENABLED=true .venv/bin/python -m app.main

# 2b. or Docker Compose (overlay supplies the cert volume)
docker compose -f docker-compose.yml -f docker-compose.https.yml up --build
```

Now open **https://localhost:3000**. Chrome will warn about a self-signed certificate — choose **Advanced → Proceed to localhost (unsafe)**. Then click the mic and **Allow** when prompted. Nothing leaves your machine except the browser's own speech service request.

Quick checks if it still fails:

- Use `localhost`, not a LAN IP, or put the LAN IP in the certificate SAN and regenerate.
- Click the 🔒/🎤 icon in the address bar and set Microphone to **Allow**.
- Remove any Chrome flag/policy forcing insecure origins; `--unsafely-treat-insecure-origin-as-secure=http://localhost:3000` is only a temporary demo workaround.
- Chrome's Web Speech service needs internet access; if it returns `network`, use the text box (always available) or configure Sarvam STT.
- If the mic is unavailable at all, the app shows a clear banner and focuses the text input so the demo can continue.

### Run tests

```bash
.venv/bin/python -m pytest -q
```

---

## What the demo shows

1. **One big mic.** Tap to talk; speech stops after ~1.2 s of silence. Captions are large. Speech is read at **0.85×** by default.
2. **Eight questions, one at a time.** Each question is short and includes an example. Numeric questions show a keypad.
3. **Top 3 schemes.** For the demo profile (Sunita, 38, domestic helper, Pune, ₹8,000 income) the matches are Ayushman Bharat, e-Shram and PM-SYM.
4. **Explain → checklist → scan → fill → review.** One scheme at a time; max 4 documents; where to go; free warning; photo checks; voice fill; masked review.
5. **Commands anytime:** `dobara bolo`, `dheere`, `matlab kya`, `peeche jao`, `ruko`.
6. **Updates on request:** “नई योजना बताओ” reads the dated bundled catalog, or a validated live feed if configured.
7. **Privacy:** Aadhaar, bank account, mobile and ration numbers are masked on screen. No OTP/PIN is requested. **The app never submits a form.** Delete data ends the session.

A scripted 2-minute recording guide is in [`docs/demo-video-script.md`](docs/demo-video-script.md). A ready-to-upload 2.5-minute explainer video is in [`docs/demo-video.mp4`](docs/demo-video.mp4); regenerate it with `tools/make_demo_video.py`.

---

## Architecture

```
web/                  Plain HTML/CSS/JS PWA, service worker, icons, sample form
app/main.py           FastAPI routes, rate limits, static hosting, startup refresh
app/dialogue.py       State machine GREET→PROFILE→MATCH→EXPLAIN→CHECKLIST→SCAN→FILL→REVIEW
app/rules.py          Deterministic eligibility + scoring (no LLM decisions)
app/nlu.py            Commands, language detection, yes/no, field parsers, redaction
app/numbers.py        Unicode digits, number words, grouping, masking, validation
app/content.py        Loads + validates all authored JSON; catalog views; feed apply
app/updates.py        Dated catalog, optional validated feed, stale warnings
app/scan.py           PIL blur/glare/dark/crop checks + optional Tesseract OCR
app/sessions.py       TTL/LRU in-memory sessions; no disk writes
app/data/             12 schemes, 19 form fields, 6 language packs, catalog
tools/make_assets.py  Regenerates icons, sample form and pitch deck PDF
tools/make_cert.py    Generates a localhost TLS certificate for mic access
tools/make_demo_video.py  Regenerates the silent demo explainer MP4
docs/                 Pitch deck PDF, demo script, sample feed
```

### Design rules

- **Rules, not vibes.** `rules.py` is the only component that decides eligibility. `benefit`, `amount`, `docs` and `official_url` come from scheme JSON.
- **No invented freshness.** Without `SCHEME_FEED_URL`, replies say “verified as of YYYY-MM-DD” and point to the official portal. With a feed, the whole payload is validated before being applied; a bad feed rolls back.
- **Speech is browser-first.** Web Speech API is used when available; a text box always works. Sarvam keys are optional and reported as `key_not_set` when absent.
- **Memory only.** Sessions live in a TTL/LRU map. Aadhaar is never logged. Responses are `Cache-Control: no-store`.
- **Single worker.** The in-memory store is intentionally process-local; Docker runs one uvicorn worker.

---

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness, counts, catalog version |
| `GET` | `/api/capabilities` | Optional integrations and their `configured` / `key_not_set` status |
| `GET` | `/api/bootstrap?lang=hi` | Strings, languages, schemes, catalog, updates, capabilities |
| `GET` | `/api/offline` | Public content for service-worker caching |
| `GET` | `/api/catalog?lang=hi` | Dated catalog status + latest entries |
| `POST` | `/api/catalog/refresh` | Force a validated feed refresh (if configured) |
| `POST` | `/api/sessions` | Create a session; body `{lang, demo}` |
| `POST` | `/api/sessions/{id}/turn` | Text/action/silence/stuck turn |
| `POST` | `/api/sessions/{id}/scan` | Multipart image upload + quality/OCR verdict |
| `DELETE` | `/api/sessions/{id}` | Drop session data immediately |

Example turn:

```bash
curl -X POST http://localhost:3000/api/sessions \
  -H 'Content-Type: application/json' -d '{"lang":"hi","demo":true}'
```

No raw OCR text, full Aadhaar, account number, phone number or utterance is returned in a UI caption.

---

## Fresh schemes and latest information

The requirement “schemes should be updated regularly or when the user asks” is handled in three layers:

1. **Bundled verified catalog** — `app/data/catalog.json` has `version`, `last_verified`, `source_url` and a changelog. This always works offline.
2. **On-request refresh** — “नई योजनाएँ बताओ” or the **New schemes** button calls `CatalogUpdates.latest(refresh=True)`. If no feed is configured, the reply says so and shows the bundled date. It never fabricates news.
3. **Background refresh** — when `SCHEME_FEED_URL` is set, the app fetches on startup and every `CATALOG_REFRESH_HOURS`.

A feed must be JSON shaped like [`docs/feed-example.json`](docs/feed-example.json). It is validated in full (scheme IDs, localized fields, rule ops, document keys, changelog dates). One bad entry rejects the whole feed and the previous catalog stays in memory.

Local Hindi OCR is often unavailable; in that case the photo-quality check still runs and the app says it is using the form guide rather than pretending it read the form.

---

## Configuration

Copy `.env.example` to `.env` or pass variables to Docker Compose. **Everything is optional.**

| Variable | Default | Notes |
| --- | --- | --- |
| `SESSION_TTL_SECONDS` | `1800` | In-memory session expiry |
| `MAX_SESSIONS` | `3000` | LRU cap |
| `MAX_UPLOAD_BYTES` | `6291456` | Photo size cap |
| `LOG_UTTERANCES` | `false` | Keep false for privacy |
| `OCR_ENABLED` / `OCR_LANGUAGES` | `true` / `eng+hin` | Tesseract is optional |
| `LLM_API_KEY`, `SARVAM_API_KEY` | empty | Optional; capabilities report `key_not_set` |
| `SCHEME_FEED_URL` | empty | Enables validated live catalog updates |
| `CATALOG_REFRESH_HOURS` | `24` | Background refresh cadence |

---

## Privacy and safety notes

- The app is a **prototype**, not an official government service.
- Forms are never submitted. The final screen tells the user to submit at the counter.
- Sensitive answers are masked on screen; speech may read Aadhaar/account/phone in groups of four only.
- No OTP, PIN or password is ever requested.
- Deleting a session or saying `bye` removes the in-memory record. No database or analytics is configured.
- For real deployment, add HTTPS, audited scheme content, consent copy and a reviewed accessibility pass.

---

## Publishing the repo

```bash
git init
git add .
git commit -m "Sahayak: voice-first scheme helper prototype"
git branch -M main
gh repo create <your-org>/sahayak --public --source=. --remote=origin --push
```

If GitHub CLI is unavailable, create the repository on github.com and use the printed `git remote add origin …` / `git push` commands.

---

## Deliverables in this folder

- `README.md` — this handoff
- `docs/pitch-deck.pdf` — 6-slide pitch deck (regenerate with `tools/make_assets.py`)
- `docs/demo-video-script.md` — under-3-minute recording script
- `docs/demo-video.mp4` — 2.5-minute silent explainer video artifact
- `docs/feed-example.json` — sample validated catalog feed
- `web/` — installable PWA with offline shell
- `app/` — Python backend and all authored content
- `tests/` — pytest suite for rules, dialogue, privacy, scan, feed and API
