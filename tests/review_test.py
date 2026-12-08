"""The review page API against a temporary copy of the data: list, save a correction, suggested rules,
add a rule, delete. Your real samples and corrections.txt are never touched."""
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import recorder  # noqa: E402
import voice_typing as vt  # noqa: E402

tmp = Path(tempfile.mkdtemp())
vt.AUTO_DIR = tmp / "auto"
vt.AUTO_DIR.mkdir()
vt.CORR_PATH = tmp / "corrections.txt"
vt.CORR_PATH.write_text("# test\n", encoding="utf-8")
vt.save_wav(vt.AUTO_DIR / "a1.wav", np.zeros(8000, dtype="float32"))
recorder.save_auto({"a1": {"file": "a1.wav", "hyp": "ہاں شكو معاكو بخير اليوم", "text": None, "lang": "ar", "secs": 0.5,
                           "note": "", "recorded": "2026-10-07 00:00:01"}})
srv = ThreadingHTTPServer(("127.0.0.1", 0), recorder.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"


def post(path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json", "X-Token": recorder.TOKEN})
    return json.loads(urllib.request.urlopen(req).read())


page = urllib.request.urlopen(base + "/review").read().decode()
print("review page served:", "مراجعة إملاءاتك" in page and recorder.TOKEN in page)
items = json.loads(urllib.request.urlopen(base + "/api/review").read())
print("listed:", len(items), "| unreviewed:", items[0]["text"] is None)
print("audio served:", urllib.request.urlopen(base + "/auto/a1.wav").read()[:4] == b"RIFF")
r = post("/api/review/save", {"id": "a1", "text": "هاا شكوماكو بخير اليوم"})
print("saved:", r["ok"], "| suggestions:", r["suggestions"])
print("rule added:", post("/api/review/rule", {"wrong": "شكو معاكو", "right": "شكوماكو"}),
      "| again:", post("/api/review/rule", {"wrong": "شكو معاكو", "right": "شكوماكو"}))
print("corrections.txt:", repr(vt.CORR_PATH.read_text(encoding="utf-8")))
print("now reviewed:", json.loads(urllib.request.urlopen(base + "/api/review").read())[0]["text"])
try:
    urllib.request.urlopen(urllib.request.Request(base + "/api/review/delete", b"{}", {"X-Token": "wrong"}))
except urllib.error.HTTPError as e:
    print("delete without token rejected:", e.code == 403)
print("deleted:", post("/api/review/delete", {"id": "a1"}), "| wav gone:", not (vt.AUTO_DIR / "a1.wav").exists())
srv.shutdown()
shutil.rmtree(tmp)
