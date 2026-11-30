"""Capture real app screens for the demo video using Chrome DevTools Protocol.

Run while `python -m app.main` is serving http://localhost:3000.
Requires: `websockets` (system Python), Google Chrome, and network access for
the app's optional Gemini features.
"""

from __future__ import annotations

import asyncio
import base64
import json
import urllib.request
from pathlib import Path

import websockets

DEBUG_PORT = 9225
OUT = Path(__file__).resolve().parent / "demo-shots"
OUT.mkdir(parents=True, exist_ok=True)

FAKE_VOICE = r"""
class FakeRecognition {
  constructor() {
    this.handlers = {};
    this.continuous = false;
    this.interimResults = false;
    this.maxAlternatives = 1;
    this.lang = '';
    this.running = false;
    window.__fakeRec = this;
  }
  start() { this.running = true; this.onstart && this.onstart(); }
  stop() { if (!this.running) return; this.running = false; this.onend && this.onend(); }
  abort() { this.running = false; }
  emit(text, isFinal = true) {
    const item = [{ transcript: text }];
    item.isFinal = isFinal;
    this.onresult && this.onresult({ resultIndex: 0, results: [item] });
  }
}
Object.defineProperty(window, 'SpeechRecognition', { configurable: true, value: FakeRecognition });
Object.defineProperty(window, 'webkitSpeechRecognition', { configurable: true, value: FakeRecognition });
Object.defineProperty(window, 'SpeechSynthesisUtterance', {
  configurable: true,
  value: function (text) { this.text = text; },
});
Object.defineProperty(window, 'speechSynthesis', {
  configurable: true,
  value: {
    cancel() {},
    getVoices() { return []; },
    speak(utterance) {
      window.__spoken = utterance.text;
      setTimeout(() => utterance.onend && utterance.onend(), 1800);
    },
  },
});
"""


async def main() -> None:
    await asyncio.sleep(1)
    pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json/list"))
    page = next(p for p in pages if p["type"] == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=8_000_000) as ws:
        seq = 0

        async def send(method, params=None):
            nonlocal seq
            seq += 1
            ident = seq
            await ws.send(json.dumps({"id": ident, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == ident:
                    if "error" in msg:
                        raise RuntimeError(msg["error"])
                    return msg.get("result", {})

        async def js(expression: str):
            result = await send("Runtime.evaluate", {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            })
            return result.get("result", {}).get("value")

        async def shot(name: str) -> None:
            result = await send("Page.captureScreenshot", {
                "format": "png",
                "captureBeyondViewport": False,
            })
            path = OUT / f"{name}.png"
            path.write_bytes(base64.b64decode(result["data"]))
            print("shot", path.name, flush=True)

        async def wait_for(expression: str, timeout: float = 20.0) -> None:
            loop = asyncio.get_event_loop()
            deadline = loop.time() + timeout
            while loop.time() < deadline:
                if await js(expression):
                    return
                await asyncio.sleep(0.25)
            print("WARN timeout:", expression, flush=True)

        await send("Runtime.enable")
        await send("Page.enable")
        await send("Emulation.setDeviceMetricsOverride", {
            "width": 1280,
            "height": 820,
            "deviceScaleFactor": 1,
            "mobile": False,
        })
        await send("Page.addScriptToEvaluateOnNewDocument", {"source": FAKE_VOICE})
        await send("Page.navigate", {"url": "http://localhost:3000"})
        await asyncio.sleep(2)
        await js("localStorage.setItem('sahayak.naturalVoice.v1','off'); localStorage.setItem('sahayak.handsFree.v2','on'); true")
        await send("Page.reload")
        await asyncio.sleep(3)

        await shot("01-home")

        await js("(() => { const s=document.getElementById('langSelect'); s.value='hi'; s.dispatchEvent(new Event('change',{bubbles:true})); return true; })()")
        await asyncio.sleep(2)
        await wait_for("!document.getElementById('voiceStatusText').textContent.includes('Speaking')", 12)
        await shot("02-hindi")

        await js("(() => { const el=document.getElementById('handsFree'); el.checked=false; el.dispatchEvent(new Event('change',{bubbles:true})); el.checked=true; el.dispatchEvent(new Event('change',{bubbles:true})); return true; })()")
        await wait_for("document.getElementById('micText').textContent.includes('सहायक') || document.getElementById('micText').textContent.includes('Sahayak')", 8)
        await shot("03-wake")

        await js("window.__fakeRec.emit('सहायक, मुझे पीएम किसान के बारे में बताओ', true); true")
        await asyncio.sleep(0.6)
        await shot("04-listening")

        await wait_for("document.getElementById('caption').textContent.length > 45", 25)
        await wait_for("!document.getElementById('voiceStatusText').textContent.includes('Thinking')", 25)
        await shot("05-agent-reply")

        await js("(() => { const i=document.getElementById('textInput'); i.value='मुझे योजनाएँ दिखाओ'; document.getElementById('sendBtn').click(); return true; })()")
        await asyncio.sleep(3)
        await wait_for("!document.getElementById('voiceStatusText').textContent.includes('Thinking')", 25)
        await shot("06-schemes")

        await js("document.getElementById('scanOpenBtn').click(); true")
        await asyncio.sleep(0.5)
        await js("document.getElementById('sampleBtn').click(); true")
        await wait_for("(document.getElementById('scanStatus').textContent || '').length > 8", 30)
        await asyncio.sleep(1)
        await shot("07-form-scan")

        await js("document.getElementById('scanCloseBtn').click(); true")
        await asyncio.sleep(1)
        await shot("08-form-question")

        # Show the answer before sending so this frame is visibly different
        # from the wake-resume frame below.
        await js("(() => { const i=document.getElementById('textInput'); i.value='सुनिता देवी'; i.focus(); return true; })()")
        await asyncio.sleep(0.5)
        await shot("09-voice-fill")

        await js("document.getElementById('sendBtn').click(); true")
        await wait_for("!document.getElementById('voiceStatusText').textContent.includes('Thinking')", 25)
        await wait_for("!document.getElementById('voiceStatusText').textContent.includes('Speaking')", 12)
        # Wait for the hands-free pause: only a wake-mode utterance can resume
        # the pending question instead of being sent as its answer.
        await wait_for("document.getElementById('micText').textContent.includes('सहायक') || document.getElementById('micText').textContent.includes('Sahayak')", 12)
        await js("window.__fakeRec.emit('सहायक', true); true")
        await wait_for("document.getElementById('voiceStatusText').textContent.includes('बोल') || document.getElementById('voiceStatusText').textContent.includes('Speaking')", 5)
        await shot("10-wake-resume")

        print("caption:", await js("document.getElementById('caption').textContent"), flush=True)
        print("mic:", await js("document.getElementById('micText').textContent"), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
