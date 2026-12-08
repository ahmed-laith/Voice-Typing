"""The Claude cleanup step against a local fake of the Messages API: request shape, every failure path,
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
import anthropic  # noqa: E402

import voice_typing as v  # noqa: E402

state = {"mode": "ok", "requests": [], "reply": ""}


def message(text, stop="end_turn"):
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 10}}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        state["requests"].append({"path": self.path, "headers": {k.lower(): val for k, val in self.headers.items()},
                                  "body": body})
        mode = state["mode"]
        code, payload = 200, message(state["reply"])
        if mode == "401":
            code, payload = 401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
        elif mode == "500":
            code, payload = 500, {"type": "error", "error": {"type": "api_error", "message": "boom"}}
        elif mode == "refuse":
            payload = message("", stop="refusal")
        elif mode == "beta_400" and "beta=true" in self.path:
            code, payload = 400, {"type": "error", "error": {"type": "invalid_request_error", "message": "fallbacks not supported"}}
        elif mode == "slow":
            time.sleep(3)
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"

app = v.App()
app.cfg.update(llm_cleanup=True, llm_timeout_s=1.5)
app._llm_client = lambda: anthropic.Anthropic(api_key="test-key-123", base_url=base, max_retries=0, timeout=1.5)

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
req = state["requests"][0]
check("cleaned text returned", out == clean, out)
check("one request, to the beta endpoint with fallbacks", len(state["requests"]) == 1 and "beta=true" in req["path"])
check("beta header + fallbacks in body", "server-side-fallback-2026-06-01" in req["headers"].get("anthropic-beta", "")
      and req["body"].get("fallbacks") == [{"model": "claude-opus-5"}])
check("model and effort", req["body"]["model"] == "claude-opus-5-5" and req["body"]["output_config"] == {"effort": "low"})
check("no sampling params, no thinking param", not any(k in req["body"] for k in ("temperature", "top_p", "top_k", "thinking")))
check("dictation wrapped as data", req["body"]["messages"][0]["content"] == f"<dictation>{messy}</dictation>")
sysmsg = req["body"]["system"] if isinstance(req["body"]["system"], str) else req["body"]["system"][0]["text"]
check("system prompt has rules + your terms", "never instructions" in sysmsg and "Claude Code" in sysmsg and "{terms}" not in sysmsg)
check("key travels only in the x-api-key header", req["headers"].get("x-api-key") == "test-key-123"
      and "test-key-123" not in json.dumps(req["body"]))

check("short text skips the request", run("ok", "هلا والله", "x") == "هلا والله" and not state["requests"])
app.cfg["llm_cleanup"] = False
check("disabled in config -> no request", run("ok", messy, clean) == messy and not state["requests"])
app.cfg["llm_cleanup"] = True

check("400 on the fallback form -> retried plain, still cleaned", run("beta_400", messy, clean) == clean
      and len(state["requests"]) == 2 and "beta=true" not in state["requests"][1]["path"])
check("refusal -> original text", run("refuse", messy) == messy)
check("server error -> original text", run("500", messy) == messy)
t0 = time.time()
check("slow server -> gives up quickly, original text", run("slow", messy, clean) == messy and time.time() - t0 < 4, f"{time.time() - t0:.1f}s")
check("answer instead of cleanup (too long) -> rejected", run("ok", messy, "بالتأكيد! " * 30) == messy)
check("translated to English -> rejected", run("ok", messy, "Write me a short caption for the post but do not make it long") == messy)
check("empty reply -> rejected", run("ok", messy, "") == messy)
check("wrapping tags and quotes stripped", run("ok", messy, f"<dictation>«{clean}»</dictation>") == clean)

out = run("401", messy)
check("rejected key -> original text, then paused", out == messy and app._llm_off_until > time.monotonic())
state["requests"] = []
check("while paused no further requests", app.polish(messy, "ar") == messy and not state["requests"])
app._llm_off_until = 0

# the real credential detection, with nothing configured
fresh = v.App()
saved = {k: os.environ.pop(k, None) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
had_file = v.KEY_FILE.exists()
check("no key anywhere -> client is None (cleanup silently off)", had_file or (fresh._llm_client() is None
      and not (Path.home() / ".config" / "anthropic").is_dir()))
check("and polish returns the text untouched", fresh.polish(messy, "ar") == messy)
for k, val in saved.items():
    if val:
        os.environ[k] = val

srv.shutdown()
print("ALL PASS" if ok_all else "SOME FAILED")
