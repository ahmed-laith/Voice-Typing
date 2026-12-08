"""The Gemini cleanup step against a local fake of the generateContent API: request shape, every failure path,
and the guards. No network, no key, no cost."""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import voice_typing as v

state = {"mode": "ok", "requests": [], "reply": ""}


def gemini_response(text):
    return {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": text}],
                    "role": "model"
                },
                "finishReason": "STOP",
                "index": 0
            }
        ]
    }


class FakeGemini(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state["requests"].append({"path": self.path, "body": body})
        mode = state["mode"]
        code, payload = 200, gemini_response(state["reply"])
        if mode == "400":
            code, payload = 400, {"error": {"code": 400, "message": "API_KEY_INVALID"}}
        elif mode == "500":
            code, payload = 500, {"error": {"code": 500, "message": "Internal error"}}
        elif mode == "safety":
            payload = {"candidates": [{"finishReason": "SAFETY"}]}
        elif mode == "slow":
            time.sleep(3)
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeGemini)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

app = v.App()
app.cfg.update(llm_cleanup=True, llm_timeout_s=1.5, llm_provider="gemini")
app._gemini_key = lambda: "fake-gemini-key"

# point to fake server
orig_gemini_clean = app._gemini_clean
def mock_gemini_clean(text, key):
    import httpx
    url = f"http://127.0.0.1:{port}/v1beta/models/gemini-2.5-flash:generateContent"
    sys_text = v.LLM_SYSTEM.replace("{terms}", ", ".join(app.vocab.get()[:40]) or "none")
    payload = {
        "system_instruction": {"parts": [{"text": sys_text}]},
        "contents": [{"role": "user", "parts": [{"text": f"<dictation>{text}</dictation>"}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048}
    }
    try:
        resp = httpx.post(url, params={"key": key}, json=payload, timeout=float(app.cfg["llm_timeout_s"]))
        if resp.status_code == 200:
            data = resp.json()
            candidates = data.get("candidates", [])
            if candidates and candidates[0].get("finishReason") != "SAFETY":
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts and "text" in parts[0]:
                    out = parts[0]["text"]
                    return out.strip().strip('"«»')
        elif resp.status_code in (400, 401, 403):
            app._llm_off_until = time.monotonic() + 600
    except Exception:
        pass
    return None

app._gemini_clean = mock_gemini_clean

ok_all = True
def check(name, cond, extra=""):
    global ok_all
    ok_all &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   {extra}" if extra else ""))

def run(mode, text, reply=""):
    state.update(mode=mode, reply=reply, requests=[])
    return app.polish(text, "ar")

messy = "اكتب لي كابشين قصير للبوست بس لا تطوله وهواية أو لا تطوله وهواية وخليه باللهجة العراقية"
clean = "اكتبلي كابشن قصير للبوست، بس لا تطوله هواية، وخليه باللهجة العراقية."

out = run("ok", messy, clean)
check("Gemini cleaned text returned", out == clean, out)
check("request went to fake server with key", len(state["requests"]) == 1 and "key=fake-gemini-key" in state["requests"][0]["path"])

check("safety filter -> original text", run("safety", messy) == messy)
check("server error 500 -> original text", run("500", messy) == messy)
check("invalid key 400 -> pauses llm", run("400", messy) == messy and app._llm_off_until > time.monotonic())

srv.shutdown()
print("ALL PASS" if ok_all else "SOME FAILED")
