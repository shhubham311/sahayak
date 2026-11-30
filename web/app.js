/* Sahayak PWA: no framework, no CDN, low-bandwidth by design. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LANG_BCP = { en: "en-IN", hi: "hi-IN", mr: "mr-IN", bn: "bn-IN", ta: "ta-IN", te: "te-IN" };
  const LANG_CODES = Object.keys(LANG_BCP);
  const ICONS = {
    shield: "🛡️", heart: "❤️", life: "🚑", piggy: "🐷", bank: "🏦",
    flame: "🔥", grain: "🌾", shovel: "🪏", tools: "🛠️", tractor: "🚜", umbrella: "☂️",
  };
  // Wake words in the languages the app supports.  "sahayak" is kept in every
  // list because users often say the name in English while the UI is localized.
  const WAKE_TERMS = [
    "sahayak", "sahayak ji", "sahayakji",
    "सहायक", "सहायक जी", "सहायकजी",
    "সহায়ক", "சகாயகர்", "సహాయకుడు", "సహాయకురాలు",
  ];
  const STOP_PATTERN = /^(?:(?:please|hey|ok|okay|कृपया|जी)\s+)*(?:stop(?:\s+it)?|ruk(?:\s+jao)?|ruko|bas(?:\s+karo)?|thamba(?:\s+do)?|रुको|रुक\s+जाओ?|बस(?:\s+करो)?|थांबा|थांबवा|थामो|থামুন|থামুক|நிறுத்து(?:ங்கள்)?|ஆபு|ఆపు|ఆగు(?:ండి)?)(?:\s+(?:ji|जी|please|कृपया))*$/;

  function initialLang() {
    const stored = localStorage.getItem("sahayak.lang.v2");
    if (stored && LANG_CODES.includes(stored)) return stored;
    const browser = String((navigator.language || "en").split("-")[0]).toLowerCase();
    return LANG_CODES.includes(browser) ? browser : "en";
  }

  const state = {
    sid: null,
    lang: initialLang(),
    strings: {},
    bootstrap: null,
    bootstraps: Object.create(null),
    bootstrapSeq: 0,
    offline: null,
    result: null,
    muted: false,
    listening: false,
    speaking: false,
    listenMode: "off", // off | wake | active
    wakeBuffer: "",
    wakeTimer: null,
    keepAliveTimer: null,
    finished: false,
    sendOnEnd: false,
    gotSpeech: false,
    finalText: "",
    interimText: "",
    startedAt: 0,
    autoStopTimer: null,
    silenceTimer: null,
    stuckTimer: null,
    rec: null,
    micUnavailable: false,
    micDenied: false,
    stream: null,
    voiceStream: null,
    voiceRecorder: null,
    voiceChunks: [],
    voiceTimer: null,
    responseSequence: 0,
    keypadValue: "",
    keypadField: null,
    lastCatalogLang: null,
    naturalVoice: localStorage.getItem("sahayak.naturalVoice.v1") !== "off",
    // Hands-free is opt-in.  A long-open phone in a noisy room must not keep a
    // live microphone or repeat a prompt after an accidental wake match.
    handsFree: localStorage.getItem("sahayak.handsFree.v2") === "on",
    speechAudio: null,
    speechUrl: null,
    mediaSource: null,
    ttsSequence: 0,
    ttsCache: new Map(),
    autoListenTimer: null,
    silenceStreak: 0,
    cameraAsked: false,
    voiceFallbackTried: false,
  };

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const supportsSpeech = Boolean(SpeechRecognition && window.speechSynthesis);
  // Chrome only grants mic / Web Speech in a secure context.  localhost is
  // normally fine, but a LAN IP over plain HTTP is not.
  const secureContext = window.isSecureContext !== false;
  const micHint = () => t(
    "mic_https_hint",
    "Mic needs HTTPS. Open https://localhost:3000, allow the mic, or type here.",
  );
  const focusText = () => {
    const input = $("textInput");
    if (input) {
      input.focus();
      input.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  };

  function t(key, fallback = "") {
    return state.strings[key] || fallback || key;
  }

  function normalizeVoice(text) {
    return String(text || "")
      .toLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}\s]+/gu, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function wakeMatch(text) {
    // Ambient speech must not wake the app from the middle of a sentence.
    // Only an utterance that starts with the wake word counts, and the rest
    // must be a short command rather than an overheard conversation.
    let value = normalizeVoice(text)
      .replace(/^(?:(?:please|hey|ok|okay|कृपया|जी)\s+)*/, "");
    if (!value) return null;
    for (const term of WAKE_TERMS) {
      const word = normalizeVoice(term);
      if (!word) continue;
      if (value !== word && !value.startsWith(`${word} `)) continue;
      let remainder = value.slice(word.length)
        .replace(/^(?:(?:ji|जी|please|कृपया|bolo|बोलो|to|से)\s+)+/, "")
        .trim();
      // Repeated recognition of "Sahayak Sahayak" is still just a wake call.
      for (const extra of WAKE_TERMS) {
        const extraWord = normalizeVoice(extra);
        if (!extraWord) continue;
        if (remainder === extraWord) {
          remainder = "";
          break;
        }
        if (remainder.startsWith(`${extraWord} `)) {
          remainder = remainder.slice(extraWord.length).trim();
          break;
        }
      }
      if (remainder.length > 60) return null;
      return { remainder };
    }
    return null;
  }

  function isStopPhrase(text) {
    return STOP_PATTERN.test(normalizeVoice(text));
  }

  function applyTranslations() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach((node) => {
      const value = state.strings[node.dataset.i18n];
      if (value) node.textContent = value;
    });
    $("langSelect").value = state.lang;
  }

  function showBanner(message, kind = "info", action = null) {
    if (!message) return;
    const box = $("banners");
    const existing = Array.from(box.children).find((child) => child.dataset.message === message);
    if (existing) return;
    const el = document.createElement("div");
    el.className = `banner ${kind === "error" ? "error" : ""}`;
    el.dataset.message = message;
    el.textContent = message;
    if (action) {
      const button = document.createElement("button");
      button.className = "link-button";
      button.textContent = action.label;
      button.addEventListener("click", () => {
        el.remove();
        action.run();
      });
      el.appendChild(button);
    }
    box.appendChild(el);
  }

  async function api(path, options = {}) {
    try {
      const response = await fetch(path, {
        ...options,
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      });
      if (!response.ok) {
        let detail = `http_${response.status}`;
        try {
          const body = await response.json();
          detail = body.detail || detail;
        } catch (_) { /* keep status */ }
        throw new Error(String(detail));
      }
      return await response.json();
    } catch (error) {
      const message = String((error && error.message) || error);
      // A stale/deleted session is not a network failure.  send() recovers it
      // by creating a fresh session; do not show a misleading offline banner.
      const clientError = /^(http_4\d\d|session_expired_or_deleted|invalid_session_id)$/.test(message);
      if (!clientError) {
        const offline = t("network_offline", "Network unavailable — showing saved information.");
        showBanner(`${offline} (${message})`, "error", {
          label: t("retry", "Retry"),
          run: () => window.location.reload(),
        });
      }
      throw error;
    }
  }

  function applyBootstrap(data, requestedLang) {
    state.bootstrap = data;
    state.strings = { ...(data.strings || {}) };
    state.lang = data.lang || requestedLang;
    localStorage.setItem("sahayak.lang.v2", state.lang);
    localStorage.setItem("sahayak.bootstrap", JSON.stringify(data));
    applyTranslations();
    renderCatalog(data.updates_status || {});
    configureVoice(data.capabilities || {});
  }

  async function loadBootstrap(lang = state.lang, quiet = false) {
    const requested = LANG_CODES.includes(lang) ? lang : "en";
    const sequence = ++state.bootstrapSeq;
    // A language the user spoke may be needed again immediately.  Keep every
    // pack in memory so switching never waits for the network, and never let
    // an older request repaint a newer language.
    const cached = state.bootstraps[requested];
    if (cached) {
      if (sequence === state.bootstrapSeq) applyBootstrap(cached, requested);
      return cached;
    }
    try {
      const data = await api(`/api/bootstrap?lang=${encodeURIComponent(requested)}`);
      state.bootstraps[requested] = data;
      if (sequence !== state.bootstrapSeq) return data;
      applyBootstrap(data, requested);
      return data;
    } catch (error) {
      if (!quiet) {
        const saved = localStorage.getItem("sahayak.bootstrap");
        if (saved) {
          const data = JSON.parse(saved);
          state.bootstraps[requested] = data;
          if (sequence === state.bootstrapSeq) {
            applyBootstrap(data, requested);
            showBanner(t("network_offline", "Offline — using saved schemes."), "error");
          }
          return data;
        }
      }
      throw error;
    }
  }

  function prefetchBootstraps() {
    // Language packs are small.  Warming them means a spoken language switch
    // repaints the whole UI immediately instead of waiting for the network.
    LANG_CODES.filter((lang) => lang !== state.lang && !state.bootstraps[lang])
      .forEach((lang) => {
        api(`/api/bootstrap?lang=${encodeURIComponent(lang)}`)
          .then((data) => { state.bootstraps[lang] = data; })
          .catch(() => {});
      });
  }

  async function loadOffline() {
    try {
      state.offline = await api("/api/offline");
      localStorage.setItem("sahayak.offline", JSON.stringify(state.offline));
    } catch (_) {
      const cached = localStorage.getItem("sahayak.offline");
      if (cached) state.offline = JSON.parse(cached);
    }
  }

  // ---------------------------------------------------------------- session
  function startKeepAlive() {
    if (state.keepAliveTimer) clearInterval(state.keepAliveTimer);
    // A paused conversation must survive until the app is closed.  A touch
    // keeps the server session's idle timer from expiring; it is not a turn.
    state.keepAliveTimer = setInterval(() => {
      if (!state.sid) return;
      api(`/api/sessions/${encodeURIComponent(state.sid)}/keepalive`, { method: "POST" })
        .catch(() => {});
    }, 60000);
  }

  function stopKeepAlive() {
    if (state.keepAliveTimer) clearInterval(state.keepAliveTimer);
    state.keepAliveTimer = null;
  }

  async function createSession() {
    const data = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ lang: state.lang, demo: false }),
    });
    state.sid = data.session_id;
    startKeepAlive();
    render(data.turn);
    return data.turn;
  }

  async function send(payload, retry = true) {
    if (!state.sid) {
      await createSession();
      if (!state.sid) return null;
    }
    const responseSequence = ++state.responseSequence;
    if (payload.text) state.silenceStreak = 0;
    setVoiceStatus("thinking", t("voice_thinking", "Thinking…"));
    try {
      const data = await api(`/api/sessions/${encodeURIComponent(state.sid)}/turn`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (responseSequence !== state.responseSequence) return data;
      if (data.deleted || data.ended) state.sid = null;
      if (responseSequence === state.responseSequence) render(data);
      return data;
    } catch (error) {
      const message = String((error && error.message) || error);
      // The backend keeps sessions in memory.  After a restart or expiry the
      // browser's id is gone, so start a new session and replay the answer.
      if (retry && /http_404|session_expired_or_deleted|invalid_session_id/.test(message)) {
        state.sid = null;
        await createSession();
        return send(payload, false);
      }
      // Recovery failed (or a genuine 4xx): never swallow the error silently.
      if (/^(http_4\d\d|session_expired_or_deleted|invalid_session_id)$/.test(message)) {
        showBanner(`${t("send_failed", "Your answer was not sent. Please try again.")} (${message})`, "error", {
          label: t("retry", "Retry"),
          run: () => send(payload).catch(() => {}),
        });
      }
      throw error;
    }
  }

  const sendSay = (text) => send({ text, input_type: "text", confidence: 1 });
  const sendAction = (action) => send({ text: "", action });
  const sendInputType = (input_type) => send({ text: "", input_type });

  // ------------------------------------------------------------------ render
  function render(turn, shouldSpeak = true) {
    if (!turn) return;
    state.result = turn;
    const ui = turn.ui || {};
    stopSpeaking();
    if (ui.lang && ui.lang !== state.lang) {
      state.lang = ui.lang;
      if (state.rec) state.rec.lang = LANG_BCP[ui.lang] || "hi-IN";
      localStorage.setItem("sahayak.lang.v2", state.lang);
      loadBootstrap(ui.lang, true).catch(() => {});
    }

    $("caption").textContent = turn.say || ui.caption || "";
    $("prompt").textContent = ui.prompt || "";
    $("stateBadge").textContent = ui.state || "";
    $("stateBadge").classList.add("hidden");
    $("demoBadge").classList.toggle("hidden", !ui.demo);
    const progress = $("progress");
    if (ui.progress && ui.progress.total) {
      progress.textContent = `${ui.progress.n} / ${ui.progress.total}`;
      progress.classList.remove("hidden");
    } else {
      progress.classList.add("hidden");
    }

    if (shouldSpeak) speak(turn.speech || turn.say, turn.rate || 0.85);
    renderOptions(ui);
    renderSchemes(ui);
    renderChecklist(ui);
    renderScan(ui);
    renderKeypad(ui);
    renderForm(ui);
    renderReview(ui);
    renderCatalog(ui.catalog || {});
  }

  function renderOptions(ui) {
    const panel = $("optionsPanel");
    const box = $("options");
    const seen = new Set();
    const options = [...(ui.options || []), ...((ui.input && ui.input.options) || [])];
    const usable = options.filter((option) => {
      const key = `${option.kind}:${option.label}:${option.value || JSON.stringify(option.action || {})}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return Boolean(option.label);
    });
    box.replaceChildren();
    usable.forEach((option) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "chip";
      button.textContent = option.label;
      button.addEventListener("click", () => {
        if (option.action) sendAction(option.action);
        else if (option.kind === "language") sendSay(option.value);
        else sendSay(option.value || option.label);
      });
      box.appendChild(button);
    });
    panel.classList.toggle("hidden", usable.length === 0);
  }

  function renderSchemes(ui) {
    const panel = $("schemePanel");
    const list = $("schemes");
    list.replaceChildren();
    const schemes = ui.schemes || [];
    if (!schemes.length || !["MATCH", "EXPLAIN"].includes(ui.state)) {
      panel.classList.add("hidden");
      return;
    }
    schemes.forEach((scheme) => {
      const card = document.createElement("article");
      card.className = "scheme";
      const icon = document.createElement("span");
      icon.className = "scheme-icon";
      icon.textContent = ICONS[scheme.icon] || "★";
      const body = document.createElement("div");
      const title = document.createElement("h3");
      title.textContent = scheme.name || "";
      const status = document.createElement("span");
      status.className = "status";
      status.textContent = scheme.status_label || scheme.status || "";
      const benefit = document.createElement("p");
      benefit.textContent = scheme.benefit || "";
      const reasons = document.createElement("p");
      reasons.textContent = (scheme.reasons || []).join(" ");
      const apply = document.createElement("button");
      apply.type = "button";
      apply.className = "chip small";
      apply.textContent = t("apply", "Apply");
      apply.addEventListener("click", () => sendAction({ type: "select_scheme", scheme_id: scheme.id }));
      body.append(title, status, benefit, reasons, apply);
      card.append(icon, body);
      list.appendChild(card);
    });
    panel.classList.remove("hidden");
  }

  function renderChecklist(ui) {
    const panel = $("checklistPanel");
    const body = $("checklistBody");
    body.replaceChildren();
    const list = ui.checklist;
    if (!list || ui.state !== "CHECKLIST") {
      panel.classList.add("hidden");
      return;
    }
    const heading = document.createElement("p");
    heading.className = "hint";
    heading.textContent = `${list.name} · ${list.benefit}`;
    body.appendChild(heading);
    const docs = document.createElement("div");
    docs.className = "check-list";
    (list.docs || []).forEach((doc) => {
      const row = document.createElement("div");
      row.className = "check-item";
      const tick = document.createElement("span");
      tick.className = "tick";
      tick.textContent = "✓";
      const label = document.createElement("span");
      label.textContent = doc;
      row.append(tick, label);
      docs.appendChild(row);
    });
    const where = document.createElement("p");
    where.className = "hint";
    where.textContent = `${t("where_heading", "Where to go")}: ${list.where || ""}`;
    const free = document.createElement("p");
    free.className = "hint";
    free.textContent = t("free_warning", "This is free. Do not pay anyone.");
    body.append(docs, where, free);
    if (list.official_url) {
      const link = document.createElement("a");
      link.href = list.official_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = t("official_portal", "Official website");
      body.appendChild(link);
    }
    panel.classList.remove("hidden");
  }

  function renderScan(ui) {
    // The camera sheet is user-controlled; state changes must not close it.
    const attempts = ui.scan && ui.scan.attempts;
    if (attempts) $("scanStatus").textContent = `${t("retry", "Retry")}: ${attempts}`;
  }

  function renderOcr(ocr) {
    const panel = $("ocrPanel");
    if (!ocr || !Array.isArray(ocr.fields) || !ocr.fields.length) {
      panel.classList.add("hidden");
      return;
    }
    $("ocrSummary").textContent = ocr.summary || ocr.title || "";
    const box = $("ocrFields");
    box.replaceChildren();
    ocr.fields.forEach((field, index) => {
      const row = document.createElement("div");
      row.className = "ocr-item";
      const number = document.createElement("span");
      number.className = "ocr-number";
      number.textContent = String(index + 1);
      const label = document.createElement("span");
      label.className = "ocr-label";
      label.textContent = field.label || "";
      if (field.original && field.original !== field.label) {
        const original = document.createElement("span");
        original.className = "ocr-original";
        original.textContent = field.original;
        label.appendChild(original);
      }
      const badges = document.createElement("span");
      badges.className = "ocr-badges";
      const stateBadge = document.createElement("span");
      stateBadge.className = `ocr-badge ${field.filled ? "filled" : ""}`;
      stateBadge.textContent = field.filled ? t("ocr_filled", "Filled") : t("ocr_blank", "To fill");
      badges.appendChild(stateBadge);
      if (field.required) {
        const required = document.createElement("span");
        required.className = "ocr-badge required";
        required.textContent = t("ocr_required", "Required");
        badges.appendChild(required);
      }
      row.append(number, label, badges);
      box.appendChild(row);
    });
    panel.classList.remove("hidden");
  }

  function renderForm(ui) {
    const panel = $("formPanel");
    const form = ui.form;
    if (!form || ui.state !== "FILL") {
      panel.classList.add("hidden");
      return;
    }
    $("formTitle").textContent = form.title || t("form_guide_title", "Form guide");
    const current = form.current;
    const prefix = form.read_only ? `${t("photo_guide_ui", "You write the answer on your form.")} ` : "";
    $("formExplain").textContent = current
      ? `${prefix}${current.question} ${current.expected || current.explain || ""}`
      : prefix.trim();
    renderOcr(form.ocr);
    const saved = $("formSaved");
    saved.replaceChildren();
    (form.saved || []).forEach((entry) => saved.appendChild(savedRow(entry)));
    panel.classList.remove("hidden");
  }

  function renderReview(ui) {
    const panel = $("reviewPanel");
    const list = ui.review || [];
    if (ui.state !== "REVIEW" || !list.length) {
      panel.classList.add("hidden");
      return;
    }
    const box = $("reviewList");
    box.replaceChildren();
    list.forEach((entry) => box.appendChild(savedRow(entry)));
    panel.classList.remove("hidden");
  }

  function savedRow(entry) {
    const row = document.createElement("div");
    row.className = `saved-row ${entry.sensitive ? "sensitive" : ""}`;
    const label = document.createElement("span");
    label.textContent = entry.label || entry.key;
    const value = document.createElement("span");
    value.textContent = entry.value || "—";
    row.append(label, value);
    return row;
  }

  function renderCatalog(data) {
    const panel = $("catalogPanel");
    const meta = $("catalogMeta");
    const entries = $("catalogEntries");
    const note = $("catalogNote");
    if (!data || !data.last_verified) {
      panel.classList.add("hidden");
      return;
    }
    panel.classList.remove("hidden");
    meta.textContent = `${t("catalog_verified", "Verified")}: ${data.last_verified} · ${data.version || ""} · ${data.source || ""}`;
    entries.replaceChildren();
    (data.entries || (state.bootstrap && state.bootstrap.updates) || []).slice(0, 3).forEach((entry) => {
      const row = document.createElement("div");
      row.className = "saved-row";
      const label = document.createElement("span");
      label.textContent = `${entry.date} · ${entry.name || ""}`;
      const detail = document.createElement("span");
      detail.textContent = entry.detail || "";
      row.append(label, detail);
      entries.appendChild(row);
    });
    const stale = Number(data.stale_days || 0);
    const parts = [];
    if (stale > 60) parts.push(t("catalog_stale", "Catalog is old. Check the official site.").replace("{days}", stale));
    if (data.feed_configured === false) {
      parts.push(`${t("feed_not_configured", "Live feed not set")} — ${t("key_not_set", "key not set")}`);
    }
    note.textContent = parts.join(" ");
  }

  // ------------------------------------------------------------------- voice
  function setVoiceStatus(mode, label) {
    const pill = $("voiceStatus");
    const text = $("voiceStatusText");
    if (!pill || !text) return;
    pill.classList.remove("listening", "speaking", "thinking");
    if (mode) pill.classList.add(mode);
    text.textContent = label || t("voice_ready", "Ready");
  }

  function clearAutoListen() {
    if (state.autoListenTimer) clearTimeout(state.autoListenTimer);
    state.autoListenTimer = null;
  }

  function armActiveTimers() {
    if (state.listenMode !== "active" || !state.listening || state.gotSpeech) return;
    clearSpeechTimers();
    state.silenceTimer = setTimeout(() => {
      if (state.listenMode === "active" && !state.gotSpeech) returnToWake("silence");
    }, 5000);
    state.stuckTimer = setTimeout(() => {
      if (state.listenMode === "active" && !state.finished) returnToWake("stuck");
    }, 8000);
  }

  function scheduleAutoListen() {
    clearAutoListen();
    if (!state.handsFree || state.muted || state.speaking) return;
    if (state.listening) {
      // A wake word can leave the mic open while the resumed question is
      // spoken.  Only arm the silence timers once that speech has finished.
      armActiveTimers();
      return;
    }
    if (state.result && (state.result.ended || state.result.deleted)) return;
    const ui = (state.result && state.result.ui) || {};
    if (ui.listen === false) {
      enterWakeMode("stop");
      return;
    }
    if (ui.input && ui.input.mode === "scan") {
      enterWakeMode();
      return;
    }
    if (state.silenceStreak >= 2) {
      enterWakeMode("silence");
      return;
    }
    if (state.micDenied) {
      setVoiceStatus("ready", t("voice_tap_continue", "Tap the mic to continue"));
      return;
    }
    state.autoListenTimer = setTimeout(() => {
      state.autoListenTimer = null;
      if (state.listening || document.visibilityState !== "visible") return;
      startListening(true, "active");
    }, 550);
  }

  function releaseAudio() {
    if (state.speechAudio) {
      try { state.speechAudio.pause(); } catch (_) { /* already stopped */ }
      state.speechAudio.onended = null;
      state.speechAudio.onerror = null;
      state.speechAudio = null;
    }
    if (state.mediaSource) {
      try {
        if (state.mediaSource.readyState === "open") state.mediaSource.endOfStream();
      } catch (_) { /* already ended */ }
      state.mediaSource = null;
    }
    if (state.speechUrl) {
      URL.revokeObjectURL(state.speechUrl);
      state.speechUrl = null;
    }
  }

  function finishSpeaking(seq) {
    if (seq !== state.ttsSequence) return;
    state.speaking = false;
    setVoiceStatus("ready");
    scheduleAutoListen();
  }

  function attachAudioHandlers(audio, seq) {
    audio.onended = () => {
      if (seq !== state.ttsSequence) return;
      releaseAudio();
      finishSpeaking(seq);
    };
    audio.onerror = () => {
      if (seq !== state.ttsSequence) return;
      releaseAudio();
      finishSpeaking(seq);
    };
  }

  function browserSpeak(text, rate, seq) {
    if (!window.speechSynthesis || !text) {
      finishSpeaking(seq);
      return;
    }
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = LANG_BCP[state.lang] || "hi-IN";
    utterance.rate = Number(rate) || 0.85;
    utterance.pitch = 1;
    const voices = window.speechSynthesis.getVoices();
    const voice = voices.find((item) => item.lang && item.lang.toLowerCase().startsWith(state.lang));
    if (voice) utterance.voice = voice;
    utterance.onend = () => finishSpeaking(seq);
    utterance.onerror = utterance.onend;
    window.speechSynthesis.speak(utterance);
  }

  function playAudio(blob, seq) {
    releaseAudio();
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    state.speechAudio = audio;
    state.speechUrl = url;
    attachAudioHandlers(audio, seq);
    const playing = audio.play();
    if (playing && typeof playing.catch === "function") {
      playing.catch(() => {
        if (seq !== state.ttsSequence) return;
        releaseAudio();
        // Autoplay can be blocked before the first tap.  The text is already
        // on screen; a user gesture will start the next reply.
        setVoiceStatus("ready", t("voice_tap_continue", "Tap the mic to continue"));
      });
    }
  }

  function streamingAudioSupported() {
    return Boolean(
      window.MediaSource
      && responseStreamSupported()
      && MediaSource.isTypeSupported("audio/mpeg"),
    );
  }

  function responseStreamSupported() {
    return typeof ReadableStream !== "undefined";
  }

  async function playStreamedAudio(response, seq, key) {
    releaseAudio();
    const mediaSource = new MediaSource();
    const url = URL.createObjectURL(mediaSource);
    const audio = new Audio(url);
    state.mediaSource = mediaSource;
    state.speechAudio = audio;
    state.speechUrl = url;
    attachAudioHandlers(audio, seq);

    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("media_source_timeout")), 3000);
      mediaSource.addEventListener("sourceopen", () => {
        clearTimeout(timer);
        resolve();
      }, { once: true });
      mediaSource.addEventListener("error", () => {
        clearTimeout(timer);
        reject(new Error("media_source_error"));
      }, { once: true });
    });

    const sourceBuffer = mediaSource.addSourceBuffer("audio/mpeg");
    const reader = response.body.getReader();
    const chunks = [];
    let started = false;
    let wavFallback = false;

    const append = (chunk) => new Promise((resolve, reject) => {
      const done = () => {
        sourceBuffer.removeEventListener("updateend", done);
        sourceBuffer.removeEventListener("error", failed);
        resolve();
      };
      const failed = () => {
        sourceBuffer.removeEventListener("updateend", done);
        sourceBuffer.removeEventListener("error", failed);
        reject(new Error("audio_append_failed"));
      };
      sourceBuffer.addEventListener("updateend", done, { once: true });
      sourceBuffer.addEventListener("error", failed, { once: true });
      try {
        sourceBuffer.appendBuffer(chunk);
      } catch (error) {
        failed();
      }
    });

    try {
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        if (seq !== state.ttsSequence) {
          await reader.cancel().catch(() => {});
          return;
        }
        chunks.push(value);
        // Gemini returns WAV when Edge is unavailable.  A MediaSource opened
        // for MP3 cannot play it, so switch to a normal audio element.
        if (!started && !wavFallback && chunks.length === 1 && value.length >= 12) {
          const header = String.fromCharCode(...value.slice(0, 12));
          if (header.startsWith("RIFF") && header.slice(8, 12) === "WAVE") {
            wavFallback = true;
            releaseAudio();
            continue;
          }
        }
        if (wavFallback) continue;
        await append(value);
        if (!started) {
          started = true;
          const playing = audio.play();
          if (playing && typeof playing.catch === "function") {
            playing.catch(() => {
              if (seq !== state.ttsSequence) return;
              setVoiceStatus("ready", t("voice_tap_continue", "Tap the mic to continue"));
            });
          }
        }
      }
      if (!chunks.length) throw new Error("empty_audio_stream");
      if (state.ttsCache.size > 24) {
        state.ttsCache.delete(state.ttsCache.keys().next().value);
      }
      if (wavFallback) {
        const blob = new Blob(chunks, { type: "audio/wav" });
        state.ttsCache.set(key, blob);
        playAudio(blob, seq);
        return;
      }
      state.ttsCache.set(key, new Blob(chunks, { type: "audio/mpeg" }));
      if (mediaSource.readyState === "open" && !sourceBuffer.updating) {
        mediaSource.endOfStream();
      }
    } catch (error) {
      await reader.cancel().catch(() => {});
      releaseAudio();
      throw error;
    }
  }

  async function speak(text, rate) {
    if (state.muted || !text) {
      state.speaking = false;
      setVoiceStatus("ready");
      scheduleAutoListen();
      return;
    }
    stopSpeaking();
    state.speaking = true;
    const seq = ++state.ttsSequence;
    const numericRate = Number(rate) || 0.85;
    setVoiceStatus("speaking", t("voice_speaking", "Speaking…"));

    const caps = (state.bootstrap && state.bootstrap.capabilities) || {};
    const natural = Boolean(
      state.naturalVoice
      && caps.natural_voice
      && caps.natural_voice.configured,
    );
    if (!natural) {
      browserSpeak(text, numericRate, seq);
      return;
    }

    const key = `${state.lang}|${numericRate}|${text}`;
    const cached = state.ttsCache.get(key);
    if (cached) {
      if (seq === state.ttsSequence) playAudio(cached, seq);
      return;
    }

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 9000);
    const body = JSON.stringify({ text, lang: state.lang, rate: numericRate });
    try {
      if (streamingAudioSupported()) {
        // Start playback on the first MP3 chunk instead of waiting for the
        // whole clip.  The buffered route below stays as the fallback.
        const streamed = await fetch("/api/tts/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body,
          signal: controller.signal,
        });
        if (streamed.ok && streamed.body) {
          await playStreamedAudio(streamed, seq, key);
          return;
        }
      }
      const response = await fetch("/api/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        signal: controller.signal,
      });
      if (!response.ok) throw new Error(`http_${response.status}`);
      const blob = await response.blob();
      if (seq !== state.ttsSequence) return;
      if (!blob.size) throw new Error("empty_audio");
      if (state.ttsCache.size > 24) state.ttsCache.delete(state.ttsCache.keys().next().value);
      state.ttsCache.set(key, blob);
      playAudio(blob, seq);
    } catch (_) {
      if (seq !== state.ttsSequence) return;
      // Natural voice is a bonus, never a blocker: use the device voice.
      releaseAudio();
      browserSpeak(text, numericRate, seq);
    } finally {
      clearTimeout(timer);
    }
  }

  function stopSpeaking() {
    clearAutoListen();
    state.speaking = false;
    state.ttsSequence += 1;
    releaseAudio();
    if (window.speechSynthesis) window.speechSynthesis.cancel();
  }

  function updateMic(listening, mode = state.listenMode) {
    state.listening = listening;
    $("micBtn").classList.toggle("listening", listening);
    if (listening && mode === "wake") {
      $("micText").textContent = t("mic_wake", "Say “Sahayak”");
      setVoiceStatus("listening", t("voice_wake", "Listening for “Sahayak”…"));
      return;
    }
    $("micText").textContent = listening ? t("listening", "सुन रही हूँ…") : t("tap_to_talk", "बोलने के लिए दबाएँ");
    if (listening) {
      setVoiceStatus("listening", t("voice_listening", "Listening…"));
    } else if (!state.speaking && !state.speechAudio) {
      setVoiceStatus("ready");
    }
  }

  function configureVoice(capabilities) {
    const natural = capabilities.natural_voice || {};
    const gemini = capabilities.gemini || {};
    const configured = Boolean(natural.configured);
    const naturalToggle = $("naturalVoice");
    const handsFreeToggle = $("handsFree");
    if (naturalToggle) {
      naturalToggle.checked = Boolean(state.naturalVoice && configured);
      naturalToggle.disabled = !configured;
    }
    if (handsFreeToggle) handsFreeToggle.checked = state.handsFree;
    const hint = configured
      ? t("voice_natural_hint", "A natural Indian voice is used for replies.")
      : t("voice_unavailable_hint", "Natural voice is unavailable. The device voice will be used.");
    if ($("voiceHint")) $("voiceHint").textContent = hint;
    if (!state.speaking && !state.listening) setVoiceStatus("ready");
    if (!state.rec && !gemini.configured) {
      $("micBtn").disabled = true;
      $("micText").textContent = t("mic_unsupported", "Mic unavailable — type instead");
    } else {
      $("micBtn").disabled = false;
    }
  }

  function clearSpeechTimers() {
    [state.autoStopTimer, state.silenceTimer, state.stuckTimer, state.wakeTimer].forEach((timer) => {
      if (timer) clearTimeout(timer);
    });
    state.autoStopTimer = state.silenceTimer = state.stuckTimer = state.wakeTimer = null;
  }

  function resetRecognition() {
    clearSpeechTimers();
    state.finalText = "";
    state.interimText = "";
    state.gotSpeech = false;
    state.finished = false;
    state.sendOnEnd = false;
    $("draft").textContent = "";
    updateMic(false);
  }

  function restartWakeListening() {
    if (state.listenMode !== "wake" || !state.handsFree || state.muted) return;
    clearSpeechTimers();
    state.finished = true;
    state.sendOnEnd = false;
    if (state.rec && state.listening) {
      try { state.rec.stop(); } catch (_) { /* already stopped */ }
    } else {
      startListening(true, "wake");
    }
  }

  function resumeFromWake() {
    const last = state.result;
    // "Sahayak" on its own means "carry on": repeat only the pending prompt,
    // not the whole previous answer and its one-time safety explanation.
    const speech = (last && last.ui && last.ui.prompt) || (last && (last.speech || last.say));
    if (!speech) return;
    // Do not let the active-listening silence timer fire while the pending
    // question is being replayed; it is re-armed when the speech ends.
    clearSpeechTimers();
    $("caption").textContent = speech;
    speak(speech, last && last.rate);
  }

  function activateFromWake(match) {
    clearSpeechTimers();
    state.listenMode = "active";
    state.wakeBuffer = "";
    state.finalText = match.remainder || "";
    state.interimText = "";
    state.gotSpeech = Boolean(state.finalText);
    state.finished = false;
    state.sendOnEnd = false;
    state.silenceStreak = 0;
    $("draft").textContent = state.finalText;
    updateMic(true, "active");
    if (isStopPhrase(state.finalText)) {
      returnToWake("stop");
      return;
    }
    if (state.finalText) {
      state.autoStopTimer = setTimeout(() => finishListening(), 1200);
    } else {
      // Just the wake word: continue the paused conversation.
      resumeFromWake();
    }
  }

  function returnToWake(reason = "") {
    if (!state.handsFree || state.muted || state.micDenied || state.micUnavailable) {
      stopListening();
      return;
    }
    clearAutoListen();
    clearSpeechTimers();
    state.finalText = "";
    state.interimText = "";
    state.wakeBuffer = "";
    state.gotSpeech = false;
    state.finished = false;
    state.sendOnEnd = false;
    state.listenMode = "wake";
    $("draft").textContent = "";
    if (reason === "stop") {
      setVoiceStatus("ready", t("voice_wake", "Listening for “Sahayak”…"));
    }
    if (state.rec && state.listening) {
      try { state.rec.stop(); } catch (_) { startListening(true, "wake"); }
    } else {
      startListening(true, "wake");
    }
  }

  function enterWakeMode(reason = "") {
    if (!state.handsFree || state.muted) {
      stopListening();
      return;
    }
    // A toggle or stop request during speech must never cut the reply short.
    // speak() calls scheduleAutoListen() when the audio actually ends.
    if (state.speaking) return;
    returnToWake(reason);
  }

  function stopListening() {
    state.listenMode = "off";
    clearAutoListen();
    clearSpeechTimers();
    state.finished = true;
    state.sendOnEnd = false;
    if (state.rec && state.listening) {
      try { state.rec.abort(); } catch (_) { /* already stopped */ }
    }
    if (state.voiceRecorder && state.voiceRecorder.state === "recording") {
      stopGeminiRecording();
    }
    resetRecognition();
    if (!state.speaking) setVoiceStatus("ready");
  }

  function setupRecognition() {
    if (!supportsSpeech) {
      $("micText").textContent = t("mic_unsupported", "Mic unavailable — type instead");
      return;
    }
    if (!secureContext) {
      $("micBtn").disabled = true;
      $("micText").textContent = micHint();
      showBanner(micHint(), "error", { label: t("type_instead", "Type instead"), run: focusText });
      focusText();
      return;
    }
    const rec = new SpeechRecognition();
    rec.continuous = true;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.lang = LANG_BCP[state.lang] || "hi-IN";

    rec.onstart = () => {
      updateMic(true, state.listenMode);
      if (state.listenMode === "wake") {
        state.silenceTimer = setTimeout(() => {
          if (state.listenMode === "wake" && !state.gotSpeech) restartWakeListening();
        }, 6000);
        return;
      }
      armActiveTimers();
    };

    rec.onresult = (event) => {
      let finalChunk = "";
      let interimChunk = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (result.isFinal) finalChunk += result[0].transcript;
        else interimChunk += result[0].transcript;
      }
      if (!finalChunk && !interimChunk) return;

      state.gotSpeech = true;
      if (state.silenceTimer) clearTimeout(state.silenceTimer);
      if (state.stuckTimer) clearTimeout(state.stuckTimer);
      state.silenceTimer = state.stuckTimer = null;
      if (state.autoStopTimer) clearTimeout(state.autoStopTimer);

      if (state.listenMode === "wake") {
        // Never wake on an interim guess.  Chrome can emit a provisional
        // "Sahayak" from background noise; only a final result may activate.
        if (finalChunk) {
          state.wakeBuffer = `${state.wakeBuffer} ${finalChunk}`.trim().slice(-80);
          const match = wakeMatch(state.wakeBuffer);
          if (match) {
            activateFromWake(match);
            return;
          }
        }
        state.silenceTimer = setTimeout(() => {
          if (state.listenMode === "wake") restartWakeListening();
        }, 1800);
        return;
      }

      state.silenceStreak = 0;
      state.voiceFallbackTried = false;
      const heard = `${state.finalText} ${finalChunk} ${interimChunk}`.trim();
      const newest = `${finalChunk} ${interimChunk}`.trim();
      if (isStopPhrase(heard) || isStopPhrase(newest)) {
        returnToWake("stop");
        return;
      }
      state.finalText += finalChunk;
      state.interimText = interimChunk;
      $("draft").textContent = `${state.finalText} ${state.interimText}`.trim();
      state.autoStopTimer = setTimeout(() => finishListening(), 1200);
    };

    rec.onspeechend = () => {
      if (state.listenMode === "wake") return;
      if (!state.finished && !state.autoStopTimer) {
        state.autoStopTimer = setTimeout(() => finishListening(), 1200);
      }
    };

    rec.onerror = (event) => {
      const retry = { label: t("type_instead", "Type instead"), run: focusText };
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        state.micDenied = true;
        showBanner(`${t("mic_denied", "Microphone permission denied.")} ${micHint()}`, "error", retry);
      } else if (event.error === "audio-capture") {
        state.micDenied = true;
        showBanner(`${t("camera_denied", "Audio input unavailable.")} ${micHint()}`, "error", retry);
      } else if (event.error === "network") {
        // Chrome's Web Speech recognition runs in the cloud.  When it cannot
        // reach that service, switch to the server-side Gemini recorder
        // instead of leaving a dead mic button.
        state.micUnavailable = true;
        const geminiConfigured = Boolean(
          state.bootstrap && state.bootstrap.capabilities
          && state.bootstrap.capabilities.gemini
          && state.bootstrap.capabilities.gemini.configured,
        );
        if (geminiConfigured && !state.voiceFallbackTried) {
          state.voiceFallbackTried = true;
          showBanner(t("mic_network_fallback", "Browser voice is unavailable. Switching to the secure Gemini voice."), "info");
          resetRecognition();
          startGeminiRecording();
          return;
        }
        showBanner(t("mic_network_hint", "Could not reach the voice service. Check the network or type here."), "error", retry);
      }
      const wasWake = state.listenMode === "wake";
      resetRecognition();
      state.listenMode = "off";
      if (!wasWake) focusText();
    };

    rec.onend = () => {
      if (state.listenMode === "off") {
        resetRecognition();
        setVoiceStatus(state.speaking ? "speaking" : "ready");
        return;
      }
      if (state.listenMode === "wake" && state.handsFree && !state.muted) {
        resetRecognition();
        state.wakeTimer = setTimeout(() => {
          state.wakeTimer = null;
          if (state.listenMode === "wake" && !state.listening && !state.speaking) {
            startListening(true, "wake");
          }
        }, 350);
        return;
      }
      const text = `${state.finalText} ${state.interimText}`.trim();
      if (isStopPhrase(text)) {
        returnToWake("stop");
        return;
      }
      if (state.finished && state.sendOnEnd) {
        resetRecognition();
        if (text) sendSay(text).catch(() => {});
        else enterWakeMode("silence");
        return;
      }
      if (!state.finished && state.gotSpeech && text) {
        resetRecognition();
        sendSay(text).catch(() => {});
        return;
      }
      if (!state.finished && Date.now() - state.startedAt >= 8000) {
        enterWakeMode("stuck");
        return;
      }
      enterWakeMode("silence");
    };

    state.rec = rec;
  }

  function startListening(auto = false, mode = "active") {
    if (!auto) state.micDenied = false;
    if (state.listening) {
      if (state.listenMode !== mode) {
        // A mic tap, a reply, or a wake word can promote wake mode to an
        // active turn without restarting the microphone (and the mic prompt).
        clearSpeechTimers();
        state.listenMode = mode;
        state.wakeBuffer = "";
        resetRecognition();
        updateMic(true, mode);
        return;
      }
      finishListening();
      return;
    }
    clearAutoListen();
    // Auto listening begins only after speech has ended.  A manual mic press
    // is an explicit interruption and may stop the current reply.
    if (!auto) stopSpeaking();
    state.listenMode = mode;
    state.wakeBuffer = "";
    const geminiConfigured = Boolean(
      state.bootstrap && state.bootstrap.capabilities
      && state.bootstrap.capabilities.gemini
      && state.bootstrap.capabilities.gemini.configured,
    );
    if (!state.rec || state.micUnavailable) {
      if (geminiConfigured && mode === "active") {
        startGeminiRecording();
        return;
      }
      if (!auto) {
        showBanner(t("mic_unsupported", "Mic unavailable — type instead"), "error", {
          label: t("type_instead", "Type instead"),
          run: focusText,
        });
        focusText();
      }
      state.listenMode = "off";
      setVoiceStatus("ready", t("voice_tap_continue", "Tap the mic to continue"));
      return;
    }
    if (!secureContext) {
      state.listenMode = "off";
      if (!auto) showBanner(micHint(), "error", { label: t("type_instead", "Type instead"), run: focusText });
      focusText();
      return;
    }
    resetRecognition();
    state.startedAt = Date.now();
    state.rec.lang = LANG_BCP[state.lang] || "hi-IN";
    try {
      state.rec.start();
      updateMic(true, mode);
    } catch (error) {
      showBanner(`${t("mic_denied", "Mic could not start.")} ${micHint()}`, "error", {
        label: t("type_instead", "Type instead"),
        run: focusText,
      });
      state.listenMode = "off";
      resetRecognition();
      if (!auto) focusText();
    }
  }

  function finishListening() {
    if (state.voiceRecorder && state.voiceRecorder.state === "recording") {
      clearTimeout(state.voiceTimer);
      state.voiceTimer = null;
      state.voiceRecorder.stop();
      return;
    }
    if (!state.listening || state.finished || !state.rec) return;
    const text = `${state.finalText} ${state.interimText}`.trim();
    if (isStopPhrase(text)) {
      returnToWake("stop");
      return;
    }
    if (state.listenMode === "wake") {
      restartWakeListening();
      return;
    }
    state.finished = true;
    state.sendOnEnd = Boolean(text);
    clearSpeechTimers();
    if (!text) {
      returnToWake("silence");
      return;
    }
    setVoiceStatus("thinking", t("voice_thinking", "Thinking…"));
    try { state.rec.stop(); } catch (_) { /* browser may already be stopping */ }
  }

  async function startGeminiRecording() {
    if (state.voiceRecorder && state.voiceRecorder.state === "recording") {
      finishListening();
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      showBanner(t("gemini_voice_unsupported", "Voice recording is not supported here. Please type instead."), "error", {
        label: t("type_instead", "Type instead"),
        run: focusText,
      });
      focusText();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const preferredType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"]
        .find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, preferredType ? { mimeType: preferredType } : undefined);
      state.voiceStream = stream;
      state.voiceRecorder = recorder;
      state.voiceChunks = [];
      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size) state.voiceChunks.push(event.data);
      };
      recorder.onerror = () => {
        stopGeminiRecording();
        showBanner(t("gemini_fallback", "Gemini voice is unavailable. Turn Gemini off to use browser speech, or type instead."), "error");
      };
      recorder.onstop = async () => {
        const blob = new Blob(state.voiceChunks, { type: recorder.mimeType || "audio/webm" });
        stopGeminiRecording();
        if (!blob.size) {
          $("draft").textContent = "";
          setVoiceStatus("ready");
          showBanner(t("gemini_no_speech", "I could not hear that. Please try again or type your message."), "error");
          return;
        }
        $("micText").textContent = t("gemini_transcribing", "Listening to your recording…");
        setVoiceStatus("thinking", t("voice_thinking", "Thinking…"));
        try {
          const form = new FormData();
          form.append("file", blob, "voice.webm");
          form.append("lang", state.lang);
          const response = await fetch("/api/voice/transcribe", { method: "POST", body: form });
          if (!response.ok) {
            let detail = `http_${response.status}`;
            try { detail = (await response.json()).detail || detail; } catch (_) { /* keep status */ }
            throw new Error(String(detail));
          }
          const result = await response.json();
          const transcript = String(result.text || "").trim();
          if (!transcript) {
            setVoiceStatus("ready");
            showBanner(t("gemini_no_speech", "I could not hear that. Please try again or type your message."), "error");
            return;
          }
          $("draft").textContent = transcript;
          await sendSay(transcript);
          $("draft").textContent = "";
        } catch (error) {
          setVoiceStatus("ready");
          showBanner(`${t("gemini_fallback", "Gemini is unavailable. Turn it off to use browser speech, or type instead.")} (${error.message})`, "error", {
            label: t("type_instead", "Type instead"),
            run: focusText,
          });
          focusText();
        } finally {
          $("micText").textContent = t("tap_to_talk", "Press mic");
        }
      };
      recorder.start();
      updateMic(true);
      setVoiceStatus("listening", t("voice_listening", "Listening…"));
      $("micText").textContent = t("gemini_recording", "Listening. Tap again when you are done.");
      state.voiceTimer = setTimeout(finishListening, 30000);
    } catch (error) {
      stopGeminiRecording();
      if (error && (error.name === "NotAllowedError" || error.name === "SecurityError")) {
        state.micDenied = true;
      }
      showBanner(`${t("mic_denied", "Microphone permission denied.")} (${error.message})`, "error", {
        label: t("type_instead", "Type instead"),
        run: focusText,
      });
      focusText();
    }
  }

  function stopGeminiRecording() {
    clearTimeout(state.voiceTimer);
    state.voiceTimer = null;
    if (state.voiceStream) {
      state.voiceStream.getTracks().forEach((track) => track.stop());
      state.voiceStream = null;
    }
    state.voiceRecorder = null;
    state.voiceChunks = [];
    updateMic(false);
  }

  // ------------------------------------------------------------------ keypad
  function setupKeypad() {
    const grid = $("keypadGrid");
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "⌫", "0", "#"];
    keys.forEach((key) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = key;
      button.addEventListener("click", () => {
        if (key === "⌫") state.keypadValue = state.keypadValue.slice(0, -1);
        else if (key !== "#") state.keypadValue += key;
        grid.setAttribute("aria-label", `${t("your_answer", "Answer")}: ${state.keypadValue}`);
      });
      grid.appendChild(button);
    });
    $("keypadDone").addEventListener("click", () => {
      const value = state.keypadValue.trim();
      if (!value) return;
      state.keypadValue = "";
      sendSay(value).catch(() => {});
    });
  }

  function renderKeypad(ui) {
    const panel = $("keypadPanel");
    const show = Boolean(ui.input && ui.input.keypad && ["FILL", "PROFILE"].includes(ui.state));
    panel.classList.toggle("hidden", !show);
    const key = show
      ? `${ui.state}:${ui.progress ? ui.progress.n : 0}:${(ui.form && ui.form.current && ui.form.current.key) || ""}`
      : "";
    if (key !== state.keypadField) {
      state.keypadField = key;
      state.keypadValue = "";
    }
    if (show) $("keypadGrid").setAttribute("aria-label", `${t("your_answer", "Answer")}: ${state.keypadValue}`);
  }

  // ------------------------------------------------------------------- camera
  function openScanPanel() {
    $("scanPanel").classList.remove("hidden");
    $("scanStatus").textContent = "";
    $("scanPanel").scrollIntoView({ behavior: "smooth", block: "start" });
    startCamera(true);
  }

  function closeScanPanel() {
    stopCamera();
    $("scanPanel").classList.add("hidden");
  }

  async function startCamera(silent = false) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      if (!silent) showBanner(t("camera_denied", "Camera unavailable. Use upload or guide."), "error");
      return null;
    }
    try {
      state.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      const video = $("cameraPreview");
      video.srcObject = state.stream;
      await video.play();
      video.classList.remove("hidden");
      $("captureBtn").classList.remove("hidden");
      return state.stream;
    } catch (_) {
      if (!silent) showBanner(t("camera_denied", "Camera permission denied. Use upload or guide."), "error");
      return null;
    }
  }

  function stopCamera() {
    if (state.stream) {
      state.stream.getTracks().forEach((track) => track.stop());
      state.stream = null;
    }
    const video = $("cameraPreview");
    video.pause();
    video.srcObject = null;
    video.classList.add("hidden");
  }

  function canvasBlob() {
    const video = $("cameraPreview");
    const canvas = $("cameraCanvas");
    if (!video.videoWidth) return null;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    return new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.82));
  }

  async function postScan(blob, source) {
    if (!blob || !state.sid) return;
    $("scanStatus").textContent = t("thinking", "Thoda soch rahi hū̃…");
    setVoiceStatus("thinking", t("voice_thinking", "Thinking…"));
    const form = new FormData();
    form.append("file", blob, "form.jpg");
    form.append("source", source);
    try {
      const response = await fetch(`/api/sessions/${encodeURIComponent(state.sid)}/scan`, {
        method: "POST",
        body: form,
      });
      if (!response.ok) throw new Error(`http_${response.status}`);
      const data = await response.json();
      const verdict = data.scan || {};
      const verdictMessage = !verdict.ok && verdict.message_key
        ? t(verdict.message_key, "Photo retry")
        : "";
      render(data.turn);
      if (verdict.ok || (data.turn && ["FILL", "REVIEW"].includes(data.turn.state))) {
        closeScanPanel();
      }
      if (verdict.form && Array.isArray(verdict.form.fields) && verdict.form.fields.length) {
        $("formPanel").scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (verdictMessage) $("scanStatus").textContent = verdictMessage;
    } catch (error) {
      setVoiceStatus("ready");
      showBanner(`${t("network_retry", "Network slow. Retrying.")} (${error.message})`, "error");
      $("scanStatus").textContent = t("scan_upload_tip", "Or choose a photo from gallery");
    }
  }

  // ------------------------------------------------------------------- setup
  function setupEvents() {
    $("micBtn").addEventListener("click", () => startListening(false));
    $("scanOpenBtn").addEventListener("click", openScanPanel);
    $("scanCloseBtn").addEventListener("click", closeScanPanel);
    $("naturalVoice").addEventListener("change", (event) => {
      state.naturalVoice = event.target.checked;
      localStorage.setItem("sahayak.naturalVoice.v1", state.naturalVoice ? "on" : "off");
      // The change applies to the next reply; never cut the current one off.
    });
    $("handsFree").addEventListener("change", (event) => {
      state.handsFree = event.target.checked;
      localStorage.setItem("sahayak.handsFree.v2", state.handsFree ? "on" : "off");
      if (!state.handsFree) {
        stopListening();
      } else if (state.speaking) {
        // finishSpeaking() will continue automatically when audio ends.
        setVoiceStatus("speaking", t("voice_speaking", "Speaking…"));
      } else {
        enterWakeMode("toggle");
      }
    });
    $("sendBtn").addEventListener("click", () => {
      const value = $("textInput").value.trim();
      if (!value) return;
      $("textInput").value = "";
      sendSay(value).catch(() => {});
    });
    $("textInput").addEventListener("keydown", (event) => {
      if (event.key === "Enter") $("sendBtn").click();
    });
    document.querySelectorAll("[data-say]").forEach((button) => {
      button.addEventListener("click", () => sendSay(button.dataset.say).catch(() => {}));
    });
    $("speedBtn").addEventListener("click", () => {
      state.muted = !state.muted;
      $("speedBtn").textContent = state.muted ? "🔇" : "🔊";
      $("speedBtn").setAttribute("aria-pressed", state.muted ? "true" : "false");
      if (state.muted) {
        stopSpeaking();
        clearAutoListen();
        setVoiceStatus("ready");
      } else if (state.result) {
        speak(state.result.speech || state.result.say, state.result.rate);
      }
    });
    $("langSelect").addEventListener("change", async (event) => {
      const lang = event.target.value;
      state.lang = lang;
      if (state.rec) state.rec.lang = LANG_BCP[lang] || "hi-IN";
      localStorage.setItem("sahayak.lang.v2", lang);
      await loadBootstrap(lang, true).catch(() => {});
      if (state.sid) {
        await sendAction({ type: "language", lang }).catch(() => {});
      } else {
        await createSession().catch(() => {});
      }
    });
    $("catalogBtn").addEventListener("click", () => {
      sendSay(state.strings.latest_schemes || "नई योजनाएँ बताओ").catch(() => {});
    });
    $("refreshBtn").addEventListener("click", () => sendAction({ type: "refresh_catalog" }).catch(() => {}));
    $("deleteBtn").addEventListener("click", async () => {
      if (!state.sid) return;
      try {
        await api(`/api/sessions/${encodeURIComponent(state.sid)}`, { method: "DELETE" });
      } catch (_) { /* endpoint may be offline */ }
      stopKeepAlive();
      state.sid = null;
      showBanner(t("data_deleted", "Your data was deleted."));
      $("caption").textContent = t("greeting", "नमस्ते!");
      $("prompt").textContent = "";
      await createSession().catch(() => {});
    });
    $("captureBtn").addEventListener("click", async () => {
      if (!state.stream) {
        const stream = await startCamera();
        if (!stream) return;
      }
      const blob = await canvasBlob();
      await postScan(blob, "camera");
    });
    $("uploadBtn").addEventListener("click", () => $("fileInput").click());
    $("fileInput").addEventListener("change", async (event) => {
      const file = event.target.files && event.target.files[0];
      event.target.value = "";
      if (file) await postScan(file, "gallery");
    });
    $("sampleBtn").addEventListener("click", async () => {
      try {
        const response = await fetch("/static/sample-form.png");
        const blob = await response.blob();
        await postScan(blob, "sample");
      } catch (_) {
        showBanner(t("offline_body", "Saved information only."), "error");
      }
    });
    $("guideBtn").addEventListener("click", () => {
      closeScanPanel();
      sendAction({ type: "guide" }).catch(() => {});
    });
    window.addEventListener("pagehide", stopKeepAlive);
    window.addEventListener("pageshow", (event) => {
      if (event.persisted && state.sid) startKeepAlive();
    });
  }

  async function init() {
    applyTranslations();
    setupRecognition();
    setupKeypad();
    setupEvents();
    await loadBootstrap(state.lang, false).catch(() => {});
    prefetchBootstraps();
    await loadOffline();
    const created = await createSession().catch(() => null);
    if (!created && state.bootstrap) {
      renderSchemes({ state: "MATCH", schemes: state.bootstrap.schemes || [] });
      showBanner(t("offline_body", "Saved schemes and checklists are shown. Reconnect to talk."));
    }
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
