# Sahayak — voice-first guide to government schemes

## 1. Problem and solution

**Who has the problem.** Low-literacy and first-time welfare applicants in India cannot comfortably read scheme portals, eligibility rules, document checklists or long application forms. They often depend on a middleman, miss schemes they qualify for, or abandon a form halfway because they cannot understand a field.

**What we built.** Sahayak is a voice-first prototype in six Indian languages (English, Hindi, Marathi, Bengali, Tamil, Telugu). Users speak naturally; the assistant replies in speech and on screen. It finds schemes, explains one at a time, builds a short document checklist, guides authored forms by voice, and explains a photographed form read-only while the user writes on the paper.

**Trust boundary.** Eligibility, amounts, documents and scheme facts come from reviewed local rules JSON, never from the language model. The assistant masks Aadhaar, bank and phone numbers in review, never asks for OTP/PIN/password, and never claims a form was submitted.

**Why voice.** The interface has one big mic, an opt-in wake word ("Sahayak" in any supported language), and no fixed question script. A paused conversation resumes from the same question until the app is closed. Hands-free stays off by default so an idle screen cannot speak on its own.

**Live demo.** https://sahayak-pdme.onrender.com — permanent HTTPS deployment created from the included Render Blueprint. Brave users should turn Shields off for this site and allow microphone/camera; Chrome works with default settings.

## 2. Who it is for, and how many

**Primary users.** Rural and semi-urban adults with limited reading confidence; women applying for their first scheme; daily-wage workers, farmers, elderly people and first-generation smartphone users. They may speak Hindi or a regional language and may not type.

**Secondary users.** Anganwadi workers, Common Service Centres, NGO field staff and family members who help several applicants. They are the first distribution channel because they already sit between citizens and welfare departments.

**Market size.** India's welfare-user base is in the hundreds of millions. Jan Dhan alone has 50+ crore accounts and e-Shram has tens of crore registrations. Census literacy figures imply roughly 25–30 crore adults who need reading support. We do not need to convert everyone: a focused prototype can first serve thousands through assisted digital centres, then expand district by district.

**First target.** Three districts, three languages, ten partner centres, and 10,000 assisted sessions in the first pilot year.

## 3. What it depends on

**Voice tools.** Browser Web Speech for speech recognition, with server-side Gemini transcription as a fallback when the browser service is unreachable. Natural replies use free Edge neural Indian voices; the device voice is the final fallback. Gemini TTS is used only if Edge fails.

**AI models.** Gemini 3.5 Flash Lite is the only model provider for the tool-using agent. No local model server is needed. It can call 14 deterministic tools: update profile, find schemes, explain a scheme, choose a scheme, start/open/review a form, save an answer, read a form photo, set language or speed, load a demo, and fetch catalog updates.

**Image understanding.** Gemini Vision is used for form photos when a key is configured. It reads only printed field labels, what each line means, what kind of answer belongs there, and filled/blank status. Written Aadhaar, account and phone values are excluded from the response. The photo session never stores an answer. Tesseract OCR remains a local fallback.

**Facts and rules.** All scheme facts live in reviewed JSON and deterministic Python rules. The model is allowed to choose a tool and phrase a reply, but it is not allowed to invent an eligibility rule, amount or document.

**No local model to host.** Gemini is the only model provider. With no key, `/api/capabilities` reports `key_not_set` and the authored dialogue engine answers locally from reviewed rules and content. Nothing needs to be installed or served on the device.

## 4. What if a dependency gets costly or stops working

**No key, no problem.** The app starts with no `.env` and no secret key. Capabilities show `key_not_set`; the authored dialogue engine still answers, finds schemes and guides forms.

**Expensive or rate-limited APIs.** Keep Edge/browser voices, set `VISION_ENABLED=false` to skip Gemini Vision and use local Tesseract, or remove `GEMINI_API_KEY` to use the authored dialogue engine. The rules engine and all scheme content are local and free.

**Speech service failure.** If browser recognition returns a network error, the app offers Gemini transcription once, then falls back to typing. If natural TTS fails, browser speech takes over. The user is never left with a dead mic or a silent screen.

**Model hallucination.** Deterministic tools are the source of truth. Prompts forbid submitting claims and sensitive data. Tests cover privacy, rules, language persistence, photo-grounded read-only guides, wake safety, speech fallback and offline fallback; 245 tests pass.

## 5. Launch plan

**Phase 1 — assisted pilots (0–3 months).** Place Sahayak on low-cost tablets at ten NGO/CSC/Anganwadi points in three districts. Staff introduce it in the local language; the user speaks alone on the device. Measure time-to-match, form completion, and whether users can continue after a pause without help.

**Phase 2 — WhatsApp and shivir distribution (3–9 months).** Share a short voice demo and a QR/live link at enrolment camps. Add the top schemes requested by field workers. Run weekly "scheme saathi" sessions where users bring a paper form and leave with a completed draft.

**Phase 3 — district scale (9–18 months).** Train partner staff as trainers, add more languages, and integrate with CSC workflows as an assistive layer, not a replacement for official submission. Publish the rules and audit logs for partners.

**Growth metric.** Weekly assisted sessions, repeat users, scheme-match-to-form-start rate, and form completion without staff intervention.

**Prototype scope.** This is a simple example of a future app, not a production welfare platform. The bundled catalogue is a small reviewed sample of 12 schemes; India has many more central and state schemes, and future versions will add a much larger validated catalogue. Planned updates also include authenticated partner workflows, durable sessions, district/state rules, more languages and dialects, more form guides, better photographed-form explanations and field feedback loops.
