"""Drives the real app: F1 opens the panel, a real mouse click starts recording, F1 stops, F1 closes.
Checks the foreground window never changes (the panel must not steal focus)."""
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
u.GetForegroundWindow.restype = ctypes.c_void_p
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


LOG.unlink(missing_ok=True)
env = dict(os.environ, VT_DEBUG="1")
app = subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "voice_typing.py")], cwd=ROOT, env=env)
results = []
try:
    results.append(check("app started and hotkey registered", wait_for(r"ready: press F1") is not None))
    fg0 = u.GetForegroundWindow()

    f1()
    m = wait_for(r"panel geometry (\d+)x(\d+)\+(-?\d+)\+(-?\d+)", timeout=8)
    results.append(check("F1 opens the panel (and does NOT start recording)", m is not None and "recording started" not in log_text()))
    if m:
        w, h, x, y = map(int, m.groups())
        s = w / 68
        time.sleep(0.5)
        mark = len(log_text())
        click(x + 34 * s, y + 30 * s)  # the record button
        results.append(check("clicking the button starts recording", wait_for(r"recording started", 10, mark) is not None))
        results.append(check("panel did not steal the foreground", u.GetForegroundWindow() == fg0))
        time.sleep(2.5)
        mark = len(log_text())
        click(x + 34 * s, y + 30 * s)  # click again = stop
        results.append(check("clicking again stops and transcribes", wait_for(r"lang=\S+ audio=", 20, mark) is not None))
        time.sleep(0.5)
        mark = len(log_text())
        f1()
        results.append(check("F1 closes the panel", wait_for(r"panel closed", 6, mark) is not None))
        f1()
        time.sleep(1.0)
        mark = len(log_text())
        click(x + 56 * s, y + 9 * s)  # the x button
        results.append(check("x button closes the panel", wait_for(r"panel closed", 6, mark) is not None))
        results.append(check("foreground still unchanged", u.GetForegroundWindow() == fg0))
finally:
    app.kill()
print("\n--- log ---")
print(log_text())
print("ALL PASS" if results and all(results) else "SOME FAILED")
