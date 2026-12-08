"""Drives the real app: Esc while recording throws the recording away and starts a new one (nothing typed);
outside recording Esc is left alone for other programs."""
import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "voice_typing.log"
u = ctypes.windll.user32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
sys.stdout.reconfigure(encoding="utf-8")


def log_text():
    return LOG.read_text(encoding="utf-8") if LOG.exists() else ""


def wait_for(pattern, timeout=40, after=0):
    end = time.time() + timeout
    while time.time() < end:
        m = re.search(pattern, log_text()[after:])
        if m:
            return m
        time.sleep(0.2)
    return None


def f1():
    u.keybd_event(0x70, 0x3B, 0, 0)
    time.sleep(0.06)
    u.keybd_event(0x70, 0x3B, 2, 0)


def click(x, y):
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    u.SetCursorPos(int(x), int(y))
    time.sleep(0.5)  # hover first, like a person
    u.mouse_event(0x2, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(0x4, 0, 0, 0, 0)
    time.sleep(0.15)
    u.SetCursorPos(pt.x, pt.y)


def check(name, ok):
    print(("PASS  " if ok else "FAIL  ") + name)
    return ok


def esc():
    u.keybd_event(0x1B, 0x01, 0, 0)
    time.sleep(0.06)
    u.keybd_event(0x1B, 0x01, 2, 0)


def esc_is_free():
    """True when no program holds Esc as a hotkey (we can grab it ourselves)."""
    if u.RegisterHotKey(None, 77, 0x4000, 0x1B):
        u.UnregisterHotKey(None, 77)
        return True
    return False


LOG.unlink(missing_ok=True)
env = dict(os.environ, VT_DEBUG="1")
app = subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "voice_typing.py")], cwd=ROOT, env=env)
results = []
try:
    results.append(check("app started", wait_for(r"ready: press F1") is not None))
    results.append(check("Esc is free before recording", esc_is_free()))
    f1()
    m = wait_for(r"panel geometry (\d+)x(\d+)\+(-?\d+)\+(-?\d+)", timeout=8)
    if m:
        w, h, x, y = map(int, m.groups())
        s = w / 68
        time.sleep(0.5)
        mark = len(log_text())
        click(x + 34 * s, y + 30 * s)
        results.append(check("recording started", wait_for(r"recording started", 10, mark) is not None))
        time.sleep(0.5)
        results.append(check("Esc is taken while recording", not esc_is_free()))
        time.sleep(1.0)
        mark = len(log_text())
        esc()
        results.append(check("Esc cancels ...", wait_for(r"command cancel", 5, mark) is not None))
        results.append(check("... and starts again", wait_for(r"recording started", 5, mark) is not None))
        time.sleep(1.0)
        results.append(check("nothing was transcribed", "lang=" not in log_text()[mark:]))
        mark = len(log_text())
        click(x + 34 * s, y + 30 * s)  # stop the new recording normally
        results.append(check("the new recording stops normally", wait_for(r"lang=\S+ audio=", 30, mark) is not None))
        time.sleep(0.5)
        results.append(check("Esc is free again after recording", esc_is_free()))
    else:
        results.append(check("panel opened", False))
finally:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(app.pid)], capture_output=True)
print("ALL PASS" if results and all(results) else "SOME FAILED")
