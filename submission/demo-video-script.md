# Demo video — upload notes

**File:** `submission/sahayak-demo.mp4`  
**Length:** 1:14 (requirement: 3 minutes or less)  
**Resolution:** 1280×820, H.264 + AAC

Suggested YouTube title:

> Sahayak — Voice-first guide to government schemes (prototype demo)

Suggested visibility: **Unlisted** (or Public if you prefer).

Suggested description:

> Sahayak is a voice-first prototype that helps low-literacy users discover government schemes and understand forms by speaking. It supports six Indian languages, uses deterministic rules for eligibility and documents, explains photographed forms as a read-only Gemini Vision guide while the user fills the paper, and resumes from the same question when the user says the opt-in wake word after a pause. Gemini is the only model provider; no local model server is needed.
>
> Public code: https://github.com/shhubham311/sahayak
> Live demo: https://sahayak-pdme.onrender.com
>
> No secret key is required to start. If Gemini is not configured, the app shows `key_not_set` and the authored dialogue engine still works.

Tags: `sahayak`, `voice first`, `government schemes`, `hackathon`, `accessibility`, `low literacy`, `hindi`, `ai voice`, `fastapi`

## Narration / scene script

| Time | Scene | Narration |
| --- | --- | --- |
| 0:00 | Title | Sahayak. A voice-first guide to government schemes. Six Indian languages, no secret key required. |
| 0:05 | Home screen | One big mic, an always-available camera button, and six Indian languages. The app starts with no key. |
| 0:13 | Hindi | The user speaks Hindi; the whole interface shifts to Hindi and stays there. |
| 0:18 | Opt-in wake mode | Hands-free is off by default. Switch it on only when you want the phone to call Sahayak. |
| 0:23 | Wake starts turn | Sahayak plus a question starts the turn. A bare wake word only repeats the pending question. |
| 0:29 | Gemini agent | Gemini is the only model provider. Every scheme fact still comes from reviewed local rules. |
| 0:35 | Schemes | Ask for schemes and the assistant explains one at a time, with a short document checklist. |
| 0:41 | Gemini Vision | A photographed form is read for printed labels only; written Aadhaar or account numbers are never returned. |
| 0:48 | Form guide | The photographed form is authoritative. Sahayak explains each line while the user writes on paper. |
| 0:54 | Voice fill | Authored forms are guided one field at a time, and the session remembers earlier answers. |
| 1:00 | Resume | Saying Sahayak after a pause repeats only the pending prompt, not the whole previous answer. |
| 1:06 | End | Live at sahayak-pdme dot onrender dot com. Code on GitHub. Thank you. |

The MP4 was built from real browser screenshots captured while the local app and its Gemini agent were running. To regenerate it, run `python submission/record_demo.py` and then `python submission/build_demo_video.py`.
