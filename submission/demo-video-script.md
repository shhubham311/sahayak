# Demo video — upload notes

**File:** `submission/sahayak-demo.mp4`  
**Length:** 1:08 (requirement: 3 minutes or less)  
**Resolution:** 1280×820, H.264 + AAC

Suggested YouTube title:

> Sahayak — Voice-first guide to government schemes (prototype demo)

Suggested visibility: **Unlisted** (or Public if you prefer).

Suggested description:

> Sahayak is a voice-first prototype that helps low-literacy users discover government schemes and understand forms by speaking. It supports six Indian languages, uses deterministic rules for eligibility and documents, explains photographed forms as a read-only guide while the user fills the paper, and resumes from the same question when the user says the wake word after a pause.
>
> Public code: https://github.com/shhubham311/sahayak
> Live demo: https://cursor-resistance-meet-daily.trycloudflare.com
>
> No secret key is required to start. If Gemini is not configured, the app shows `key_not_set` and the authored dialogue engine still works.

Tags: `sahayak`, `voice first`, `government schemes`, `hackathon`, `accessibility`, `low literacy`, `hindi`, `ai voice`, `fastapi`

## Narration / scene script

| Time | Scene | Narration |
| --- | --- | --- |
| 0:00 | Title | Sahayak. A voice-first guide to government schemes. Working prototype, no secret keys required. |
| 0:05 | Home screen | One big mic, a camera button, and six Indian languages. No key is needed to start. |
| 0:11 | Hindi | The user speaks Hindi; the whole interface shifts to Hindi and stays there. |
| 0:16 | Wake mode | Hands-free listens for the wake word, Sahayak, even after a pause. |
| 0:21 | Wake starts turn | Sahayak plus a question starts the turn. The wake word itself is not sent to the backend. |
| 0:26 | Agent reply | A tool-using agent answers in natural speech, but every scheme fact comes from reviewed local rules. |
| 0:33 | Schemes | Ask for schemes and the assistant explains one at a time, with a short document checklist. |
| 0:39 | Form photo | The camera is always available. A form photo is read for field labels only; written numbers are never returned. |
| 0:47 | Form question | Sahayak opens the right form and asks the first question in plain language. |
| 0:52 | Voice fill | Answers are spoken one field at a time, and the session remembers earlier answers. |
| 0:57 | Resume | If the user pauses, saying Sahayak again replays the pending question and continues from the same place. |
| 1:04 | End | Public code on GitHub. Docker Compose starts it on port 3000. Thank you. |

The MP4 was built from real browser screenshots captured while the local app and its Gemini agent were running. To regenerate it, run `python submission/record_demo.py` and then `python submission/build_demo_video.py`.
