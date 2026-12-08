"""Samples the foreground window every 50 ms around a real click on the panel's record button."""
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
u.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
u.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
sys.stdout.reconfigure(encoding="utf-8")


def describe(h):
    t, c = ctypes.create_unicode_buffer(120), ctypes.create_unicode_buffer(80)
    u.GetWindowTextW(h, t, 120)
    u.GetClassNameW(h, c, 80)
    return f"{c.value} | {t.value[:50]!r}"


def wait_log(pattern, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        m = re.search(pattern, LOG.read_text(encoding="utf-8") if LOG.exists() else "")
        if m:
            return m
        time.sleep(0.2)


def f1():
    u.keybd_event(0x70, 0x3B, 0, 0)
    time.sleep(0.06)
    u.keybd_event(0x70, 0x3B, 2, 0)


LOG.unlink(missing_ok=True)
app = subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "voice_typing.py")], cwd=ROOT,
                       env=dict(os.environ, VT_DEBUG="1"))
try:
    wait_log(r"ready: press F1")
    fg0 = u.GetForegroundWindow()
    print("before:", describe(fg0))
    f1()
    m = wait_log(r"panel geometry (\d+)x(\d+)\+(-?\d+)\+(-?\d+)", 8)
    w, h, x, y = map(int, m.groups())
    s = w / 68
    time.sleep(1.0)
    seen = {}
    pt = wintypes.POINT()
    u.GetCursorPos(ctypes.byref(pt))
    u.SetCursorPos(int(x + 34 * s), int(y + 30 * s))
    time.sleep(0.2)
    t_end = time.time() + 1.6
    clicked = False
    t0 = time.time()
    while time.time() < t_end:
        if not clicked and time.time() - t0 > 0.3:
            u.mouse_event(0x2, 0, 0, 0, 0)
            time.sleep(0.04)
            u.mouse_event(0x4, 0, 0, 0, 0)
            clicked = True
        fg = u.GetForegroundWindow()
        seen.setdefault(fg, describe(fg))
        time.sleep(0.05)
    u.SetCursorPos(pt.x, pt.y)
    print("foreground windows seen during the click:")
    for h_, d in seen.items():
        print("  ", "(same as before)" if h_ == fg0 else "(DIFFERENT)", d)
    print("recording started:", bool(wait_log(r"recording started", 5)))
    f1()  # stop recording (no transcription needed here)
    time.sleep(0.5)
    f1()
finally:
    app.kill()
