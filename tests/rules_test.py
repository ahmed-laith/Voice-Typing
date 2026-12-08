"""The corrections-rules page API on a temporary copy of corrections.txt: your real file is never touched."""
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import recorder  # noqa: E402
import voice_typing as vt  # noqa: E402

tmp = Path(tempfile.mkdtemp())
shutil.copy(vt.CORR_PATH, tmp / "corrections.txt")
real_before = vt.CORR_PATH.read_bytes()
vt.CORR_PATH = tmp / "corrections.txt"
srv = ThreadingHTTPServer(("127.0.0.1", 0), recorder.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
ok_all = True


def check(name, cond, extra=""):
    global ok_all
    ok_all &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   {extra}" if extra else ""))


def post(path, body, token=recorder.TOKEN):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json", "X-Token": token})
    try:
        return json.loads(urllib.request.urlopen(req).read())
    except urllib.error.HTTPError as e:
        return {"http": e.code}


def state():
    return json.loads(urllib.request.urlopen(base + "/api/rules").read())


page = urllib.request.urlopen(base + "/rules").read().decode()
check("page served with token", "قواعد التصحيح" in page and recorder.TOKEN in page)
s = state()
n0 = len(s["rules"])
check("rules listed", n0 > 30, f"{n0} rules, sections: {s['sections'][:4]}")
check("sections detected", "إن شاء الله: بالهمزة ومنفصلة" in s["sections"] and any("شكوماكو" in x for x in s["sections"]))
r0 = next(r for r in s["rules"] if r["wrong"] == "شاي")
check("a known rule is parsed", r0["right"] == "چاي")

t = post("/api/rules/test", {"text": "أريد شاي وشايف الشاي، ان شاء الله"})
check("test: result", t["result"] == "أريد چاي وشايف الچاي، إن شاء الله", t["result"])
check("test: names the rules that fired", {f["rule"] for f in t["fired"]} >= {"شاي => چاي", "ان شاء الله => إن شاء الله"})

check("add a rule", post("/api/rules/add", {"wrong": "تيست كلمة", "right": "test word", "section": s["sections"][0]}).get("added") is True)
check("duplicate is refused", post("/api/rules/add", {"wrong": "تيست كلمة", "right": "test word"}).get("added") is False)
check("empty rule rejected", "error" in post("/api/rules/add", {"wrong": "", "right": "x"}))
check("=> inside rejected", "error" in post("/api/rules/add", {"wrong": "a => b", "right": "x"}))
check("identical words rejected", "error" in post("/api/rules/add", {"wrong": "كلمة", "right": "كلمة"}))
check("very short rule warns", post("/api/rules/add", {"wrong": "ب", "right": "با"}).get("warning") is not None)
s = state()
mine = next(r for r in s["rules"] if r["wrong"] == "تيست كلمة")
check("added under its section", mine["section"] == s["sections"][0])

check("update", post("/api/rules/update", {"line": mine["line"], "raw": mine["raw"], "wrong": "تيست كلمه", "right": "test word 2"}).get("ok"))
s = state()
mine = next(r for r in s["rules"] if r["wrong"] == "تيست كلمه")
check("update stored", mine["right"] == "test word 2")
check("stale delete refused (file changed)", post("/api/rules/delete", {"line": mine["line"], "raw": "something else"}).get("error") == "changed")
check("delete", post("/api/rules/delete", {"line": mine["line"], "raw": mine["raw"]}).get("ok"))
post("/api/rules/delete", {"line": next(r for r in state()["rules"] if r["wrong"] == "ب")["line"], "raw": next(r for r in state()["rules"] if r["wrong"] == "ب")["raw"]})
check("back to the original rule count", len(state()["rules"]) == n0)
check("no token -> 403", post("/api/rules/delete", {"line": 0, "raw": ""}, token="x") == {"http": 403})
check("the app's own loader still reads the edited file", len(vt.WatchedFile(vt.CORR_PATH).get()) >= n0)
srv.shutdown()
vt.CORR_PATH = ROOT / "corrections.txt"
check("your real corrections.txt is untouched", vt.CORR_PATH.read_bytes() == real_before)
shutil.rmtree(tmp)
print("ALL PASS" if ok_all else "SOME FAILED")
