# Demo video script (2:45 max)

**Format:** screen recording, 1280×720 or phone viewport, Hindi audio with English subtitles optional.
**Setup:** `docker compose up --build`, open `http://localhost:3000`, enable mic permission, use Chrome/Edge.
**Fallback:** if the browser blocks speech recognition, use the text box and type the exact lines below.

---

## 0:00–0:15 — Hook

**Screen:** App opens. Big green mic button, caption: “नमस्ते! मैं सहायक हूँ।”

**Narration:**
> “यह सहायक है। कोई ऐप समझना नहीं — बस एक बटन दबाइए और बोलिए।”

**Action:** Tap mic, say **“demo”**.

---

## 0:15–0:40 — Profile in seconds

**Screen:** Demo badge appears. Caption shows:

> “यह सुनीता का डेमो प्रोफाइल है। उम्र 38, Maharashtra, घर का काम … 3 योजनाएँ मिलीं।”

**Narration:**
> “एक डेमो प्रोफाइल से तीन योजनाएँ मिल गईं — न्यायमूर्ति नहीं, सादे नियम।”

**Action:** Tap **“और बताऊँ”** chip once. Show second scheme (e-Shram).

---

## 0:40–1:05 — Explain + commands

**Screen:** e-Shram explanation with reason and ₹2,00,000 benefit.

**Actions:**
1. Tap **“धीरे”** — speech rate drops to 0.72×, caption repeats.
2. Tap **“मतलब क्या?”** — short explanation appears.
3. Tap **“पीछे जाएँ”** — previous scheme returns.

**Narration:**
> “जो समझ न आए, तो ‘मतलब क्या’। धीरे बोलो, दोबारा बोलो, पीछे जाएँ — सब किसी भी समय。”

---

## 1:05–1:35 — Checklist and photo

**Action:** Tap **“अप्लाई करें”** → checklist with 3–4 documents, “CSC केंद्र”, free warning.

**Narration:**
> “कागज़, जगह, और सबसे ज़रूरी — यह फ्री है। किसी को पैसा मत देना।”

**Action:** Tap **“फॉर्म की फोटो लें”**, then **“डेमो स्कैन”** (uses bundled sample form).

**Screen:** “फ़ोटो ठीक है / फॉर्म गाइड” note, then first form question.

**Narration:**
> “फोटो धुंधली या कटी हुई थी तो ऐप दोबारा कहेगा। पढ़ा न जाए तो गाइड से चला जाता है।”

---

## 1:35–2:15 — Fill by voice

**Actions / exact spoken lines:**

| Field | Say / type |
| --- | --- |
| Full name | `Sunita Devi` |
| Father/husband name | `Ramesh Patil` |
| Age | `38` (or use keypad) |
| Aadhaar | `1234 5678 9012` |
| Mobile | `98765 43210` |

**Screen:** masked values `XXXX XXXX 9012`, `XXXXX 4321`; speech reads groups of four.

**Narration:**
> “आधार स्क्रीन पर छिपा है, बोलकर भी समूहों में पढ़ा जाता है। कोई OTP या PIN नहीं मांगा गया।”

---

## 2:15–2:40 — Review, updates, privacy

**Screen:** Review list with masked entries and “ऐप कुछ जमा नहीं करता”.

**Actions:**
1. Say **“नई योजना बताओ”** → dated catalog + official portal line (or validated feed if configured).
2. Tap **“डेटा मिटाएँ”** → confirmation banner, fresh session.

**Narration:**
> “आख़िर में सब जवाब दिखते हैं। क्लिक करके ऐप फॉर्म जमा नहीं करता — आप काउंटर पर जमा करते हैं। डेटा मिटाते ही सेशन चला जाता है।”

**Closing title card:**
> **Sahayak** — Voice-first, low-bandwidth, rules-driven. No secrets needed. `docker compose up`.

---

## Shot checklist

- [ ] Mic stops ~1.2 s after speech ends
- [ ] Captions readable at phone size
- [ ] 0.85× speech demonstrated, then 0.72× on “धीरे”
- [ ] Top 3 schemes shown one at a time
- [ ] Max 4 documents + where to go + free warning
- [ ] Scan retry or guide fallback demonstrated
- [ ] Sensitive values masked; no OTP/PIN asked
- [ ] Updates reply shows a date/source, never invented news
- [ ] “App never submits” visible
- [ ] Data delete shown
- [ ] Runtime under 3:00
