"""Voice commands in a real Windows text box: "سطر جديد" starts a new line, "امسح" takes back the last
dictation, "أرسل" presses Enter. Only types if that box owns the foreground."""
import ctypes
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402

out = HERE / "native_result.txt"
out.unlink(missing_ok=True)
proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "target_form.ps1"),
                         "-Out", str(out), "-Seconds", "14"])
v.user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]


def foreground_pid():
    pid = ctypes.c_ulong()
    v.user32.GetWindowThreadProcessId(v.user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def say(app, spoken):
    """What the worker does with a finished dictation."""
    text = v.spoken_punctuation(v.clean_text(spoken, "ar"))
    action = v.voice_action(text)
    app.run_action(action) if action else app.insert(text)
    time.sleep(0.9)


ok = any(foreground_pid() == proc.pid or time.sleep(0.1) for _ in range(80))
print("native text box owns the foreground:", ok)
if ok:
    time.sleep(0.5)
    app = v.App()
    say(app, "هلا شلونك")
    say(app, "سطر جديد")
    say(app, "هذا السطر الثاني")
    say(app, "هذي جملة غلط")
    say(app, "امسح")
    say(app, "أرسل")  # Enter in a multi-line box = a new line
    say(app, "تمام")
proc.wait(timeout=40)
got = open(out, encoding="utf-8", newline="").read() if out.exists() else None
expected = "هلا شلونك\r\nهذا السطر الثاني \r\nتمام "
print("expected:", repr(expected))
print("got     :", repr(got))
print("ALL PASS" if ok and got == expected else "SOME FAILED")
