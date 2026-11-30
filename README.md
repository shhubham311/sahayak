# Sahayak — voice-first scheme helper

**Talk. Match. Fill. Submit it yourself.**

Sahayak is a hackathon prototype for a low-bandwidth PWA that helps low-literacy users in India discover government schemes and understand forms by speaking. It defaults to English and also supports Hindi/Hinglish, Marathi, Bengali, Tamil and Telugu. The assistant detects the language you speak and replies in it; you can also switch explicitly with “speak Hindi” / “हिंदी में बोलो”. It can optionally listen hands-free, answer in a natural Indian voice, guide an authored form field by field, and read a photographed form aloud as a guide while the user fills the paper themselves.

The conversation is run by a tool-using agent, so the user can talk naturally instead of following a fixed script. The agent can call the eligibility rules, read a named scheme, open a checklist, guide an authored form answer by answer, or explain a photographed form read-only at any time. Gemini is the only model provider; without a key the deterministic dialogue engine handles the conversation locally. The rules engine remains the only source of eligibility, amounts, documents and scheme facts. Gemini Vision powers form-photo image understanding, and Gemini speech/reply features are optional and require a server-side API key; natural speech uses free Edge neural voices and always falls back to the device voice.

The assistant never guesses eligibility, amounts or “latest” news. Eligibility is decided by a deterministic rules engine over reviewed JSON. No API key is needed to start.

## Prototype scope — a simple example of the future app

This repository is a **working prototype, not a complete welfare platform**. The bundled catalogue is a deliberately small, reviewed sample of schemes so the voice flow can be demonstrated end to end. India has many more central and state schemes, and their rules, amounts, documents and dates change often. The “top 3 schemes” shown in the demo are the best matches from that sample, not a claim that only three schemes exist.

Many changes and updates are planned for the full product:

- a much larger, versioned scheme catalogue with an official, validated feed and district/state rules;
- more Indian languages and dialects, with field feedback to improve wording;
- durable sessions, authenticated CSC/Anganwadi partner workflows and audit trails;
- more form templates and better photographed-form explanations, still with user-written answers;
- offline-first rules and browser/device voices, lower-cost speech pipelines and stronger privacy controls, with no local model server to host.

The prototype keeps all facts and rules in reviewed JSON and deterministic Python, so new schemes and features can be added without retraining the agent.

**Live demo (HTTPS):** https://sahayak-pdme.onrender.com — deployed with the included [Render Blueprint](#deploy-to-render). On the free plan, the first request after inactivity can briefly return 502 while the service wakes; reload after a few seconds.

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

### Deploy to Render

The repository includes a `render.yaml` Blueprint, so Render can build the same Dockerfile and give the app a permanent HTTPS URL (needed for microphone and camera access).

1. Sign in at [render.com](https://render.com/) and choose **New + → Blueprint**.
2. Connect the public GitHub repo `shhubham311/sahayak`.
3. Select the detected `render.yaml` and create the **sahayak** web service.
4. Leave all secrets unset. The app starts with `key_not_set` and uses the authored dialogue engine, browser/Edge voice and local rules.
5. Optional: add `GEMINI_API_KEY` in the Render dashboard to enable the tool-using agent, Gemini Vision image understanding and Gemini TTS fallback.
6. Open the Render URL and check `/health`. Auto-deploy is enabled, so future pushes to `main` redeploy automatically.

Render injects `PORT`; the app reads it (`3000` locally) and binds to `0.0.0.0`. On the free plan the service may sleep after inactivity, so the first request after a pause can take a few seconds.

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

Now open **https://localhost:3000**. Chrome will warn about a self-signed certificate — choose **Advanced → Proceed to localhost (unsafe)**. Then click the mic and **Allow** when prompted. Browser speech may use the browser's speech service. Gemini is off by default; enabling it sends recordings and chat messages to Google's Gemini API.

Quick checks if it still fails:

- Use `localhost`, not a LAN IP, or put the LAN IP in the certificate SAN and regenerate.
- Click the 🔒/🎤 icon in the address bar and set Microphone to **Allow**.
- Remove any Chrome flag/policy forcing insecure origins; `--unsafely-treat-insecure-origin-as-secure=http://localhost:3000` is only a temporary demo workaround.
- Chrome's Web Speech service needs internet access; if it returns `network`, use the text box (always available) or configure Sarvam STT.
- If the mic is unavailable at all, the app shows a clear banner and focuses the text input so the demo can continue.

### Brave browser — turn Shields off for this site

Brave Shields can block browser Web Speech recognition and microphone requests even on HTTPS. If voice works in Chrome but not in Brave, this is a browser privacy setting, not an app fault.

1. Click the **Brave Shields** icon to the left of the address bar.
2. Turn **Shields off for this site** (`localhost:3000` or your Render hostname).
3. Click the **lock icon → Site settings** and set **Microphone** and **Camera** to **Allow**.
4. Hard reload with **Cmd/Ctrl + Shift + R**, then try the mic again.

If you prefer not to change Shields, use Chrome for the voice demo or type in the text box, which is always available.

### Run tests

```bash
.venv/bin/python -m pytest -q
```

---

## What the demo shows

1. **One big mic, opt-in hands-free.** Tap once and keep talking. Hands-free is off by default so a phone left open in a noisy room cannot start a turn on its own; switch it on only when you want the mic to reopen after each reply. In hands-free mode, pausing or saying “stop” / “रुको” / “थांबा” / “நிறுத்து” / “ఆపు” returns to wake mode and waits for **“Sahayak”** (or **“सहायक”**) at the start of an utterance. The wake word alone re-speaks only the pending question; it does not replay the previous explanation. Profile, scheme and form state stay put. Toggling Hands-free or Natural voice during a reply never cuts that reply off.
2. **A conversation, not a script.** Say what you need in your own words. The agent asks one short question at a time, remembers earlier answers, and can switch between finding schemes, explaining a scheme and guiding an authored form. Photographed forms are different: they are explained read-only while the user writes on the paper. The same session can handle “I am a farmer from Bihar”, “what is PM Kisan?”, “fill this form”, or “what does this paper say?”.
3. **Top 3 matches from a sample catalogue.** For the demo profile (Sunita, 38, domestic helper, Pune, ₹8,000 income) the matches are Ayushman Bharat, e-Shram and PM-SYM. This illustrates ranking; the future app will cover many more schemes and locations.
4. **Explain → checklist → scan → guide → review.** One scheme at a time; max 4 documents; where to go; free warning; photo checks; voice guidance for authored forms; masked review. A photographed form stays read-only: say “next”, “meaning”, “repeat” or “back” while you fill the physical paper.
5. **Camera is always available.** The **📷 Form photo** button sits under the mic in every state, so the user can photograph any form at any time, not only when the script reaches a scan step. Gemini Vision returns the printed title, form type, service/department, field labels, a one-line summary, what each line means, what kind of answer belongs in it and which fields are already filled. The photographed form is authoritative: Sahayak becomes a read-only guide. It explains what the form is for and each line in order, then waits for “next”; the user writes the answers on the paper themselves. It does not collect answers, rename the form to a bundled scheme, or ask for Aadhaar/bank details that are not printed there. Written Aadhaar, account and phone values are never returned to the app.
6. **Commands anytime:** `dobara bolo`, `dheere`, `matlab kya`, `peeche jao`, `ruko`.
7. **Updates on request:** “नई योजना बताओ” reads the dated bundled catalog, or a validated live feed if configured.
8. **Privacy:** Aadhaar, bank account, mobile and ration numbers are masked on screen. No OTP/PIN is requested. **The app never submits a form.** Delete data ends the session.

A scripted 2-minute recording guide is in [`docs/demo-video-script.md`](docs/demo-video-script.md). A ready-to-upload 2.5-minute explainer video is in [`docs/demo-video.mp4`](docs/demo-video.mp4); regenerate it with `tools/make_demo_video.py`.

---

## Architecture

```
web/                  Plain HTML/CSS/JS PWA, service worker, icons, sample form
app/main.py           FastAPI routes, rate limits, static hosting, startup refresh
app/agent.py          Conversational tool loop; never decides eligibility itself
app/agent_providers.py Gemini function calling (only model provider)
app/dialogue.py       Deterministic fallback and the GREET→…→REVIEW state machine
app/rules.py          Deterministic eligibility + scoring (no LLM decisions)
app/nlu.py            Commands, language detection, yes/no, field parsers, redaction
app/numbers.py        Unicode digits, number words, grouping, masking, validation
app/content.py        Loads + validates all authored JSON; catalog views; feed apply
app/updates.py        Dated catalog, optional validated feed, stale warnings
app/scan.py           PIL blur/glare/dark/crop checks + optional Tesseract OCR
app/voice.py          Edge/Gemini neural speech with an in-memory audio cache
app/vision.py         Gemini Vision form reader (labels, meanings, expected answers + filled/blank only)
app/gemini.py         Optional speech transcription and reply simplification
app/sessions.py       TTL/LRU in-memory sessions; no disk writes
app/data/             12 sample schemes, 19 form fields, 6 language packs, catalog
tools/make_assets.py  Regenerates icons, sample form and pitch deck PDF
tools/make_cert.py    Generates a localhost TLS certificate for mic access
tools/make_demo_video.py  Regenerates the silent demo explainer MP4
docs/                 Pitch deck PDF, demo script, sample feed
```

### Design rules

- **Rules, not vibes.** `rules.py` is the only component that decides eligibility. `benefit`, `amount`, `docs` and `official_url` come from scheme JSON. The agent can only read these through tools.
- **Agent for language, rules for facts.** The model decides how to talk and which tool to call. If the model is unavailable, the authored `DialogueEngine` still runs the whole flow.
- **No invented freshness.** Without `SCHEME_FEED_URL`, replies say “verified as of YYYY-MM-DD” and point to the official portal. With a feed, the whole payload is validated before being applied; a bad feed rolls back.
- **Natural voice, graceful fallback.** Replies are spoken by Edge neural voices when the server can reach them, then Gemini TTS, then the browser voice. MP3 chunks are streamed so the first words play as soon as they arrive; repeated lines come from a small in-memory cache. The browser voice always works offline. Speech is never required to use the app.
- **Spoken language is the interface language.** When the agent hears a different language, `ui.lang` changes the selector, all labels and the listening language together, and stays there until the user speaks or selects another language. Language packs are warmed in the background so this switch is immediate.
- **The photo is read, not the numbers.** Gemini Vision returns only the printed title, form type, service/department, labels, meanings, expected answer kinds, summary and filled/blank flags. Written Aadhaar, account or phone values are excluded by the prompt and never returned by the API. The read-only guide explains the photographed form line by line while the user writes on the paper; it never stores an answer or switches to a predetermined scheme form. Tesseract remains a local quality/OCR fallback.
- **Deterministic decisions.** Gemini can transcribe, read a form and simplify wording, but cannot select schemes, decide eligibility, or create amounts/documents.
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
| `POST` | `/api/sessions/{id}/turn` | Agent conversation; UI actions and silence stay on the deterministic engine |
| `POST` | `/api/sessions/{id}/keepalive` | Touch an open session so a paused conversation survives until the app closes |
| `POST` | `/api/sessions/{id}/scan` | Multipart form photo from any state + quality/OCR/vision analysis |
| `POST` | `/api/tts` | `{text, lang, rate}` → natural MP3/WAV speech |
| `POST` | `/api/tts/stream` | Same body; streams MP3 chunks so speech starts sooner |
| `DELETE` | `/api/sessions/{id}` | Drop session data immediately |

Example turn:

```bash
curl -X POST http://localhost:3000/api/sessions \
  -H 'Content-Type: application/json' -d '{"lang":"hi","demo":true}'
```

Natural speech:

```bash
curl -X POST http://localhost:3000/api/tts \
  -H 'Content-Type: application/json' \
  -d '{"text":"नमस्ते, मैं सहायक हूँ।","lang":"hi","rate":0.9}' \
  --output reply.mp3
```

No raw OCR text, full Aadhaar, account number, phone number or utterance is returned in a UI caption. The scan response includes a read-only `form` object with printed labels, meanings, expected answer kinds and filled/blank flags only; it never includes the written values.

---

## Fresh schemes and latest information

The requirement “schemes should be updated regularly or when the user asks” is handled in three layers:

1. **Bundled verified catalog** — `app/data/catalog.json` has `version`, `last_verified`, `source_url` and a changelog. This always works offline.
2. **On-request refresh** — “नई योजनाएँ बताओ” or the **New schemes** button calls `CatalogUpdates.latest(refresh=True)`. If no feed is configured, the reply says so and shows the bundled date. It never fabricates news.
3. **Background refresh** — when `SCHEME_FEED_URL` is set, the app fetches on startup and every `CATALOG_REFRESH_HOURS`.

A feed must be JSON shaped like [`docs/feed-example.json`](docs/feed-example.json). It is validated in full (scheme IDs, localized fields, rule ops, document keys, changelog dates). One bad entry rejects the whole feed and the previous catalog stays in memory.

Local Hindi OCR is often unavailable; in that case the photo-quality check still runs and the app says it is using the form guide rather than pretending it read the form.

---

## Agent and fallback

The tool-using agent uses **Gemini only** and has the same 14 tools. It cannot decide eligibility, amounts or documents; it can only read them through `find_schemes`, `get_scheme`, `start_form`, `read_form_photo` and the other tools.

**Gemini.** With `GEMINI_API_KEY` set, the agent uses `gemini-3.5-flash-lite` by default. Each turn takes roughly 2–5 seconds including one or two tool rounds. No local model server is needed or supported.

**No key, no server.** Without `GEMINI_API_KEY`, the agent is simply not configured and the authored `DialogueEngine` answers locally from reviewed content and deterministic rules. If Gemini errors or times out mid-session, the same local engine takes over. This keeps the prototype runnable with no secret keys and nothing to host.

The agent's system prompt is in `app/agent.py`; tool declarations are the `TOOLS` list in the same file. The browser shows an always-available **📷 Form photo** button, so a photo can be uploaded in any state and the agent will explain it as a read-only guide.

---

## Image understanding

**Gemini Vision is the image-understanding service for form photos.** It is used only when `GEMINI_API_KEY` is set and `VISION_ENABLED=true`; `/api/capabilities` reports `form_vision` as `key_not_set` otherwise. Gemini Vision returns the printed title, field labels, what each line means, the kind of answer expected, a one-line summary and filled/blank flags. It never returns written Aadhaar, account or phone values, and the photo guide never stores what the user writes on paper.

If the key is absent, Gemini Vision is not called. The app still runs the local photo-quality check and Tesseract OCR when installed, and falls back to the authored form guide. The screenshot image itself is processed in memory and is not saved to disk.

---

## Configuration

Copy `.env.example` to `.env` or pass variables to Docker Compose. **Everything is optional.**

| Variable | Default | Notes |
| --- | --- | --- |
| `PORT` | `3000` | HTTP listen port; platform hosts such as Render inject their own value |
| `SESSION_TTL_SECONDS` | `1800` | In-memory session expiry |
| `MAX_SESSIONS` | `3000` | LRU cap |
| `MAX_UPLOAD_BYTES` | `6291456` | Photo size cap |
| `LOG_UTTERANCES` | `false` | Keep false for privacy |
| `OCR_ENABLED` / `OCR_LANGUAGES` | `true` / `eng+hin` | Local Tesseract quality/OCR fallback |
| `GEMINI_API_KEY` | empty | Enables speech transcription, Gemini Vision image understanding, the agent and Gemini TTS fallback |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model for transcription, the agent and reply simplification |
| `GEMINI_TIMEOUT_SECONDS` | `20` | Gemini request timeout |
| `GEMINI_REPLY_TIMEOUT_SECONDS` | `8` | Shorter timeout for optional reply simplification |
| `AGENT_ENABLED` | `true` | Use the Gemini agent when a key is set; otherwise use the authored engine |
| `AGENT_MODEL` | empty | Override the Gemini model used by the agent |
| `AGENT_TIMEOUT_SECONDS` | `30` | Gemini agent request timeout |
| `AGENT_MAX_TOOL_ROUNDS` | `4` | Tool-call rounds before forcing a spoken answer |
| `AGENT_MAX_HISTORY` | `12` | Conversation turns kept in memory per session |
| `VISION_ENABLED` | `true` | Read form photos with Gemini Vision when a key is set |
| `GEMINI_VISION_MODEL` | `gemini-3.5-flash-lite` | Vision model; returns labels, meanings, expected answers and filled/blank flags only |
| `GEMINI_VISION_TIMEOUT_SECONDS` | `30` | Form-reading timeout |
| `TTS_ENABLED` | `true` | Use server neural speech; browser voice is the fallback |
| `TTS_TIMEOUT_SECONDS` | `12` | Edge/Gemini speech timeout |
| `TTS_LIMIT_PER_MINUTE` | `60` | Per-client speech request cap |
| `TTS_CACHE_ENTRIES` | `64` | In-memory audio cache size |
| `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE` | `gemini-3.8-flash-tts` / `Kore` | Used only if Edge TTS fails |
| `LLM_API_KEY`, `SARVAM_API_KEY` | empty | Optional; capabilities report `key_not_set` |
| `SCHEME_FEED_URL` | empty | Enables validated live catalog updates |
| `CATALOG_REFRESH_HOURS` | `24` | Background refresh cadence |

---

## Privacy and safety notes

- The app is a **prototype**, not an official government service.
- Forms are never submitted. The final screen tells the user to submit at the counter.
- Sensitive answers are masked on screen; speech may read Aadhaar/account/phone in groups of four only.
- No OTP, PIN or password is ever requested.
- Natural speech uses Microsoft Edge's neural voice service when available. The text of the reply is sent there for synthesis; it is not stored by Sahayak. If Edge is unreachable, Gemini TTS is tried, then the device voice.
- A form photo is sent to Gemini Vision only after the user takes/uploads it, and only for image understanding of the printed fields. The vision prompt forbids returning written Aadhaar, account or phone values; only labels, meanings, expected answer kinds and filled/blank flags come back. The image is processed in memory and not written to disk.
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

## Submission pack

- **Code:** public GitHub repo `shhubham311/sahayak`; start with `docker compose up --build` and open `http://localhost:3000`.
- **Live demo:** https://sahayak-pdme.onrender.com (Render Blueprint; HTTPS, mic and camera work). On the free plan the first request after inactivity can briefly return 502 while the service wakes — reload once.
- **Demo video:** `submission/sahayak-demo.mp4` — 1:08 narrated recording with YouTube title, description and script in `submission/demo-video-script.md`.
- **Pitch deck:** `submission/pitch-deck.pdf` — text-first 6-slide deck; source in `submission/pitch-deck.md`.
- **Full submission notes:** `submission/README.md`.
- `app/` — Python backend, agent, rules, voice, vision and authored content
- `web/` — voice-first PWA with offline shell
- `tests/` — 245 pytest checks for rules, dialogue, privacy, scan, agent, feed and API
