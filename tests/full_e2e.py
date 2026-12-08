"""Whole chain with real devices: F1 -> click Record -> speakers play a sentence -> real microphone hears it ->
click Stop -> Whisper on the GPU -> text pasted into a native text box that kept the focus."""
import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOG = ROOT / "voice_typing.log"
u = ctypes.windll.user32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
u.GetForegroundWindow.restype = ctypes.c_void_p
u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
sys.stdout.reconfigure(encoding="utf-8")


def fg_pid():
    pid = ctypes.c_ulong()
    u.GetWindowThreadProcessId(u.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def wait_log(pattern, timeout=30, after=0):
    end = time.time() + timeout
    while time.time() < end:
        txt = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
        m = re.search(pattern, txt[after:])
        if m:
            return m
        time.sleep(0.2)


def f1():
    u.keybd_event(0x70, 0x3B, 0, 0)
    time.sleep(0.06)
    u.keybd_event(0x70, 0x3B, 2, 0)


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


out = HERE / "full_e2e_result.txt"
out.unlink(missing_ok=True)
LOG.unlink(missing_ok=True)
# the sentence is English but the keyboard here is Arabic, so pin English for this run and restore afterwards
CONFIG = ROOT / "config.json"
saved_config = CONFIG.read_text(encoding="utf-8") if CONFIG.exists() else None
import json  # noqa: E402
CONFIG.write_text(json.dumps({**(json.loads(saved_config) if saved_config else {}), "language_mode": sys.argv[1] if len(sys.argv) > 1 else "en", "save_last_recording": True}), encoding="utf-8")
form = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "target_form.ps1"),
                         "-Out", str(out), "-Seconds", "50"])
app = None
try:
    for _ in range(80):
        if fg_pid() == form.pid:
            break
        time.sleep(0.1)
    else:
        sys.exit("the text box never got the foreground; aborting before sending anything")
    app = subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "pythonw.exe"), str(ROOT / "voice_typing.py")], cwd=ROOT,
                           env=dict(os.environ, VT_DEBUG="1"))
    wait_log(r"ready: press F1")
    # the model loads in the background; wait for it so timing below reflects normal use
    print("model ready:", bool(wait_log(r"model large-v3-turbo on cuda", 60)))
    u.SetForegroundWindow  # (no focus tricks: the form must simply still be in front)
    f1()
    g = wait_log(r"panel geometry (\d+)x(\d+)\+(-?\d+)\+(-?\d+)", 8)
    w, h, x, y = map(int, g.groups())
    s = w / 68
    time.sleep(0.8)
    print("form still has focus after F1:", fg_pid() == form.pid)
    mark = len(LOG.read_text(encoding="utf-8"))
    click(x + 34 * s, y + 30 * s)
    print("recording started:", bool(wait_log(r"recording started", 10, mark)))
    print("form still has focus after click:", fg_pid() == form.pid)
    time.sleep(0.6)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"(New-Object Media.SoundPlayer '{HERE / 'sample_en.wav'}').PlaySync()"], check=True)
    time.sleep(0.8)
    mark = len(LOG.read_text(encoding="utf-8"))
    click(x + 34 * s, y + 30 * s)
    m = wait_log(r"lang=(\S+) audio=([\d.]+)s took=([\d.]+)s on (\S+) -> (.*)", 30, mark)
    print("pipeline log:", m.group(0) if m else "NOTHING")
    time.sleep(1.5)
    f1()  # close the panel
finally:
    if app:
        app.kill()
    if saved_config is not None:
        CONFIG.write_text(saved_config, encoding="utf-8")
form.wait(timeout=70)
print("TEXT BOX GOT:", repr(out.read_text(encoding="utf-8")) if out.exists() else None)
