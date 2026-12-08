"""Exercises recorder.py end to end in a temporary folder: HTTP API, token check, a 1.5 s microphone take,
manifest contents, custom sentence. Then runs benchmark.py's scoring on that folder."""
import json
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import benchmark  # noqa: E402
import recorder  # noqa: E402

tmp = Path(tempfile.mkdtemp())
recorder.SAMPLES, recorder.MANIFEST, recorder.CUSTOM = tmp, tmp / "manifest.json", tmp / "custom_sentences.txt"
recorder.REC = recorder.Recorder()
srv = ThreadingHTTPServer(("127.0.0.1", 0), recorder.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"


def post(path, body, token=recorder.TOKEN):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json", "X-Token": token})
    try:
        return json.loads(urllib.request.urlopen(req).read())
    except urllib.error.HTTPError as e:
        return {"http": e.code}


page = urllib.request.urlopen(base + "/").read().decode()
print("page served, Arabic title present:", "تسجيل عينات صوتك" in page, "| token embedded:", recorder.TOKEN in page)
state = json.loads(urllib.request.urlopen(base + "/api/state").read())
print("sentences loaded:", len(state["items"]), "| first:", state["items"][0]["text"])
print("request without token rejected:", post("/api/start", {"id": "s001"}, token="x") == {"http": 403})

print("start:", post("/api/start", {"id": "s001"}))
time.sleep(1.5)
print("stop:", post("/api/stop", {"said": "ها حبيبي شلونك؟ إن شاء الله زين"}))
print("edit text:", post("/api/said", {"id": "s001", "said": "ها حبيبي شلونك، إن شاء الله زين"}))
m = json.loads(recorder.MANIFEST.read_text(encoding="utf-8"))
print("manifest entry:", m["s001"]["text"], "|", m["s001"]["secs"], "s | wav exists:", (tmp / "s001.wav").exists())
wav = urllib.request.urlopen(base + "/samples/s001.wav").read()
print("playback served:", wav[:4] == b"RIFF", len(wav), "bytes")
print("custom:", post("/api/custom", {"text": "حبيبي شوفلي هذا الملف"}), "->",
      json.loads(urllib.request.urlopen(base + "/api/state").read())["items"][-1]["text"])
srv.shutdown()

print("\nscoring checks:")
for ref, hyp in [("ها حبيبي شلونك؟ إن شاء الله زين", "ها حبيبي شلونك ان شاء الله زين"),
                 ("هلا والله، شكوماكو اليوم؟", "هلا والله شكو ماكو اليوم"),
                 ("افتح Claude Code وشوف الـ error", "افتح claude code وشوف ال error"),
                 ("ها حبيبي شلونك", "ها حبي بشانك")]:
    w, c = benchmark.scores(ref, hyp)
    print(f"  WER {w:.0%}  CER {c:.0%}   {ref}  |  {hyp}")
shutil.rmtree(tmp)
