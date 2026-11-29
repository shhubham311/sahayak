/* Sahayak PWA: no framework, no CDN, low-bandwidth by design. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LANG_BCP = { en: "en-IN", hi: "hi-IN", mr: "mr-IN", bn: "bn-IN", ta: "ta-IN", te: "te-IN" };
  const ICONS = {
    shield: "🛡️", heart: "❤️", life: "🚑", piggy: "🐷", bank: "🏦",
    flame: "🔥", grain: "🌾", shovel: "🪏", tools: "🛠️", tractor: "🚜", umbrella: "☂️",
  };

  const state = {
    sid: null,
    lang: localStorage.getItem("sahayak.lang.v2") || "en",
    strings: {},
    bootstrap: null,
    offline: null,
    result: null,
    muted: false,
    listening: false,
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
    stream: null,
    keypadValue: "",
    keypadField: null,
    lastCatalogLang: null,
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

  async function loadBootstrap(lang = state.lang, quiet = false) {
    try {
      const data = await api(`/api/bootstrap?lang=${encodeURIComponent(lang)}`);
      state.bootstrap = data;
      state.strings = { ...data.strings, ...(data.capabilities ? {} : {}) };
      state.lang = data.lang || lang;
      localStorage.setItem("sahayak.lang.v2", state.lang);
      localStorage.setItem("sahayak.bootstrap", JSON.stringify(data));
      applyTranslations();
      renderCatalog(data.updates_status || {});
      return data;
    } catch (error) {
      if (!quiet) {
        const cached = localStorage.getItem("sahayak.bootstrap");
        if (cached) {
          state.bootstrap = JSON.parse(cached);
          state.strings = state.bootstrap.strings || {};
          state.lang = state.bootstrap.lang || state.lang;
          applyTranslations();
          showBanner(t("network_offline", "Offline — using saved schemes."), "error");
          return state.bootstrap;
        }
      }
      throw error;
    }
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
  async function createSession() {
    const data = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ lang: state.lang, demo: false }),
    });
    state.sid = data.session_id;
    render(data.turn);
    return data.turn;
  }

  async function send(payload, retry = true) {
    if (!state.sid) {
      await createSession();
      if (!state.sid) return null;
    }
    try {
      const data = await api(`/api/sessions/${encodeURIComponent(state.sid)}/turn`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      render(data);
      if (data.deleted || data.ended) state.sid = null;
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
  function render(turn) {
    if (!turn) return;
    state.result = turn;
    const ui = turn.ui || {};
    stopSpeaking();
    if (ui.lang && ui.lang !== state.lang) {
      state.lang = ui.lang;
      localStorage.setItem("sahayak.lang.v2", state.lang);
      loadBootstrap(ui.lang, true).catch(() => {});
    }

    $("caption").textContent = turn.say || ui.caption || "";
    $("prompt").textContent = ui.prompt || "";
    $("stateBadge").textContent = ui.state || "";
    $("demoBadge").classList.toggle("hidden", !ui.demo);
    const progress = $("progress");
    if (ui.progress && ui.progress.total) {
      progress.textContent = `${ui.progress.n} / ${ui.progress.total}`;
      progress.classList.remove("hidden");
    } else {
      progress.classList.add("hidden");
    }

    speak(turn.speech || turn.say, turn.rate || 0.85);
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
    const panel = $("scanPanel");
    const mode = (ui.input && ui.input.mode) || "";
    if (mode !== "scan") {
      panel.classList.add("hidden");
      stopCamera();
      return;
    }
    panel.classList.remove("hidden");
    $("scanStatus").textContent = ui.scan && ui.scan.attempts
      ? `${t("retry", "Retry")}: ${ui.scan.attempts}`
      : "";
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
    $("formExplain").textContent = current
      ? `${current.question} ${current.explain || ""}`
      : "";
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
  function speak(text, rate) {
    if (state.muted || !window.speechSynthesis || !text) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = LANG_BCP[state.lang] || "hi-IN";
    utterance.rate = Number(rate) || 0.85;
    utterance.pitch = 1;
    const voices = window.speechSynthesis.getVoices();
    const voice = voices.find((item) => item.lang && item.lang.toLowerCase().startsWith(state.lang));
    if (voice) utterance.voice = voice;
    window.speechSynthesis.speak(utterance);
  }

  function stopSpeaking() {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
  }

  function updateMic(listening) {
    state.listening = listening;
    $("micBtn").classList.toggle("listening", listening);
    $("micText").textContent = listening ? t("listening", "सुन रही हूँ…") : t("tap_to_talk", "बोलने के लिए दबाएँ");
  }

  function clearSpeechTimers() {
    [state.autoStopTimer, state.silenceTimer, state.stuckTimer].forEach((timer) => {
      if (timer) clearTimeout(timer);
    });
    state.autoStopTimer = state.silenceTimer = state.stuckTimer = null;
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

  function setupRecognition() {
    if (!supportsSpeech) {
      $("micBtn").disabled = true;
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
      updateMic(true);
      state.silenceTimer = setTimeout(() => {
        if (!state.gotSpeech) {
          state.finished = true;
          state.sendOnEnd = false;
          try { rec.stop(); } catch (_) { /* already stopped */ }
          sendInputType("silence").catch(() => {});
          resetRecognition();
        }
      }, 5000);
      state.stuckTimer = setTimeout(() => {
        if (!state.finished) {
          state.finished = true;
          state.sendOnEnd = false;
          try { rec.stop(); } catch (_) { /* already stopped */ }
          sendInputType("stuck").catch(() => {});
          resetRecognition();
        }
      }, 8000);
    };

    rec.onresult = (event) => {
      let finalChunk = "";
      let interimChunk = "";
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (result.isFinal) finalChunk += result[0].transcript;
        else interimChunk += result[0].transcript;
      }
      if (finalChunk || interimChunk) {
        state.gotSpeech = true;
        state.finalText += finalChunk;
        state.interimText = interimChunk;
        $("draft").textContent = `${state.finalText} ${state.interimText}`.trim();
        if (state.silenceTimer) clearTimeout(state.silenceTimer);
        if (state.stuckTimer) clearTimeout(state.stuckTimer);
        state.silenceTimer = state.stuckTimer = null;
        if (state.autoStopTimer) clearTimeout(state.autoStopTimer);
        state.autoStopTimer = setTimeout(() => finishListening(), 1200);
      }
    };

    rec.onspeechend = () => {
      if (!state.finished && !state.autoStopTimer) {
        state.autoStopTimer = setTimeout(() => finishListening(), 1200);
      }
    };

    rec.onerror = (event) => {
      const retry = { label: t("type_instead", "Type instead"), run: focusText };
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        showBanner(`${t("mic_denied", "Microphone permission denied.")} ${micHint()}`, "error", retry);
      } else if (event.error === "audio-capture") {
        showBanner(`${t("camera_denied", "Audio input unavailable.")} ${micHint()}`, "error", retry);
      } else if (event.error === "network") {
        // Chrome's Web Speech recognition runs in the cloud.  When it cannot
        // reach that service there is no local STT fallback, so route the
        // speaker to the text box instead of leaving a dead mic button.
        state.micUnavailable = true;
        showBanner(t("mic_network_hint", "Could not reach the voice service. Check the network or type here."), "error", retry);
      }
      resetRecognition();
      focusText();
    };

    rec.onend = () => {
      if (state.finished && state.sendOnEnd) {
        const text = `${state.finalText} ${state.interimText}`.trim();
        resetRecognition();
        if (text) sendSay(text).catch(() => {});
        return;
      }
      if (!state.finished && state.gotSpeech) {
        const text = `${state.finalText} ${state.interimText}`.trim();
        resetRecognition();
        if (text) sendSay(text).catch(() => {});
        return;
      }
      if (!state.finished && Date.now() - state.startedAt >= 8000) {
        resetRecognition();
        sendInputType("stuck").catch(() => {});
        return;
      }
      resetRecognition();
    };

    state.rec = rec;
  }

  function startListening() {
    if (!state.rec) return;
    stopSpeaking();
    if (state.micUnavailable) {
      showBanner(t("mic_network_hint", "Could not reach the voice service. Check the network or type here."), "error", {
        label: t("retry", "Retry"),
        run: () => {
          state.micUnavailable = false;
          startListening();
        },
      });
      focusText();
      return;
    }
    if (state.listening) {
      finishListening();
      return;
    }
    resetRecognition();
    state.startedAt = Date.now();
    state.rec.lang = LANG_BCP[state.lang] || "hi-IN";
    try {
      state.rec.start();
      updateMic(true);
    } catch (error) {
      showBanner(`${t("mic_denied", "Mic could not start.")} ${micHint()}`, "error", {
        label: t("type_instead", "Type instead"),
        run: focusText,
      });
      resetRecognition();
      focusText();
    }
  }

  function finishListening() {
    if (!state.listening || state.finished || !state.rec) return;
    state.finished = true;
    state.sendOnEnd = Boolean(`${state.finalText} ${state.interimText}`.trim());
    clearSpeechTimers();
    try { state.rec.stop(); } catch (_) { /* browser may already be stopping */ }
    if (!state.sendOnEnd) resetRecognition();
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
  async function startCamera() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      showBanner(t("camera_denied", "Camera unavailable. Use upload or guide."), "error");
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
      showBanner(t("camera_denied", "Camera permission denied. Use upload or guide."), "error");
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
      if (verdictMessage) $("scanStatus").textContent = verdictMessage;
    } catch (error) {
      showBanner(`${t("network_retry", "Network slow. Retrying.")} (${error.message})`, "error");
      $("scanStatus").textContent = t("scan_upload_tip", "Or choose a photo from gallery");
    }
  }

  // ------------------------------------------------------------------- setup
  function setupEvents() {
    $("micBtn").addEventListener("click", startListening);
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
      $("speedBtn").textContent = state.muted ? "🔇" : "0.85×";
      if (state.muted) stopSpeaking();
      else if (state.result) speak(state.result.speech || state.result.say, state.result.rate);
    });
    $("langSelect").addEventListener("change", async (event) => {
      state.lang = event.target.value;
      localStorage.setItem("sahayak.lang.v2", state.lang);
      await loadBootstrap(state.lang, true).catch(() => {});
      if (state.sid) {
        await sendAction({ type: "language", lang: state.lang }).catch(() => {});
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
    $("guideBtn").addEventListener("click", () => sendAction({ type: "guide" }).catch(() => {}));
  }

  async function init() {
    applyTranslations();
    setupRecognition();
    setupKeypad();
    setupEvents();
    await loadBootstrap(state.lang, false).catch(() => {});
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
