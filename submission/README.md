# Submission pack

## 1 · Code on GitHub

- Repository: **https://github.com/shhubham311/sahayak** (public)
- Start with one command:

  ```bash
  docker compose up --build
  ```

- Open: **http://localhost:3000**
- `docker-compose.yml` publishes `3000:3000`.
- No `.env` is required. Optional keys go in `.env.example`; without keys the app shows `key_not_set` and uses the authored dialogue engine, browser voice, and local rules. Gemini is the only model provider; no local model server is needed.
- Gemini Vision provides form-photo image understanding when `GEMINI_API_KEY` is set. Without a key it is not called, and the local Tesseract/authored guide fallback is used.
- Prototype scope: the bundled catalogue is a small reviewed sample of 12 schemes, not the full set of Indian government schemes. The future app will add many more schemes, regular validated updates, more languages and dialects, more form guides and better photographed-form explanations.

Verified locally from a copy with **no `.env` and no key environment variables**:

- `GET /health` → 200
- Main screen renders with the title **Sahayak**
- `Gemini` reports `key_not_set`
- App still starts and serves the full UI

## 2 · Demo video

- File: `sahayak-demo.mp4` (1:08)
- Upload notes, title, description and narration script: `demo-video-script.md`
- Screenshots used for the video: `demo-shots/`
- Regeneration scripts: `record_demo.py`, `build_demo_video.py`

The MP4 is ready to upload as Public or Unlisted. I could not upload it to YouTube from this environment because no YouTube/Google OAuth credentials are available here.

## 3 · Pitch deck

- PDF: `pitch-deck.pdf`
- Text source: `pitch-deck.md`
- Generator: `build_pitch_deck.py`

The deck is text-first: problem/solution, target users and numbers, dependencies and fallbacks, and launch plan.

## 4 · Live link

**https://cursor-resistance-meet-daily.trycloudflare.com**

This is a free Cloudflare quick tunnel to the app running on this machine at `localhost:3000`. It provides HTTPS, so microphone and camera permissions work on a phone. It stays alive while this machine and the tunnel process remain running; a quick-tunnel URL changes if the tunnel is restarted.

For a permanent public URL, the repo includes `render.yaml`. On Render, choose **New + → Blueprint**, connect `shhubham311/sahayak`, and deploy the `sahayak` web service. No keys are required; add `GEMINI_API_KEY` in the Render dashboard later to enable Gemini agent/Vision features. Render provides HTTPS and injects `PORT`, which the app now reads. Replace the temporary link above with the Render URL once deployed.

Fallback live link (ngrok): not currently running.

## Checks

- `pytest`: 243 passed
- `node --check web/app.js`: OK
- `docker compose config`: OK
- Public GitHub repo: confirmed
- Live HTTPS health check: 200
