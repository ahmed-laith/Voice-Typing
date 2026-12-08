"""Hand-picked language (the AR/EN badge): logic checks, then a real mouse click on the badge in the real panel."""
import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402

ok = True


def check(name, cond, extra=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   {extra}" if extra else ""))


# ---- logic
app = v.App()
app.cfg["llm_cleanup"] = False
check("no override at start", app.lang_override is None)
app.toggle_lang()
first = app.lang_override
check("first click picks a language", first in ("ar", "en"), first)
app.toggle_lang()
check("second click switches to the other one", app.lang_override == ("ar" if first == "en" else "en"))
app.lang_override = "en"
check("override wins over the keyboard layout", app._target_lang() == "en")
app.lang_override = "ar"
check("and works both ways", app._target_lang() == "ar")
app.panel_open = True
app.set_panel(False)
check("closing the panel clears it", app.lang_override is None)

# a forced language must skip the automatic detection
app.cfg["language_mode"] = "smart"
called = []
app._smart_lang = lambda *a, **k: called.append(1) or "ar"
audio = v.read_wav(ROOT / "tests" / "sample_en.wav")
app.transcribe(audio, "en", forced=True)
check("forced: automatic detection is not consulted", not called)
app.transcribe(audio, "en", forced=False)
check("not forced: smart mode still detects", called)

# ---- the real panel with a real click
app_proc = None
u = ctypes.windll.user32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
u.GetForegroundWindow.restype = ctypes.c_void_p
LOG = ROOT / "voice_typing.log"


def log_text():
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""


def wait(pattern, timeout, after):
    end = time.time() + timeout
    while time.time() < end:
        m = re.search(pattern, log_text()[after:])
        if m:
            return m
        time.sleep(0.2)


def kill_app():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*voice_typing*' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
    time.sleep(2)


def click(x, y):
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.2)
    u.mouse_event(0x2, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(0x4, 0, 0, 0, 0)
    time.sleep(0.2)
    u.SetCursorPos(pt.x, pt.y)


def f1():
    u.keybd_event(0x70, 0x3B, 0, 0)
    time.sleep(0.06)
    u.keybd_event(0x70, 0x3B, 2, 0)


kill_app()
base = len(log_text())
subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), "voice_typing.py"], cwd=ROOT, env=dict(os.environ, VT_DEBUG="1"))
try:
    check("app ready", wait(r"ready: press F1", 40, base))
    fg0 = u.GetForegroundWindow()
    f1()
    g = wait(r"panel geometry (\d+)x(\d+)\+(-?\d+)\+(-?\d+)", 8, base)
    w, h, x, y = map(int, g.groups())
    s = w / 68
    time.sleep(float(os.environ.get("SETTLE", "1.5")))  # let the freshly shown panel settle
    mark = len(log_text())
    click(x + 34 * s, y + 66 * s)  # the badge
    m1 = wait(r"language switched by hand to (\w+)", 6, mark)
    check("clicking the badge switches the language", bool(m1), m1.group(0) if m1 else "")
    mark = len(log_text())
    click(x + 34 * s, y + 66 * s)
    m2 = wait(r"language switched by hand to (\w+)", 6, mark)
    check("clicking again switches back", bool(m2) and m1 and m2.group(1) != m1.group(1), m2.group(0) if m2 else "")
    check("the panel did not steal the focus", u.GetForegroundWindow() == fg0)
    f1()  # close the panel
    time.sleep(0.6)
finally:
    kill_app()
print("ALL PASS" if ok else "SOME FAILED")
