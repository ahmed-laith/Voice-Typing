"""A question dictated first, then "علامة استفهام" on its own: the ؟ must land right after the last word."""
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402

out = HERE / "punct_result.txt"
out.unlink(missing_ok=True)
proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "target_form.ps1"),
                         "-Out", str(out), "-Seconds", "10"])
v.user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]


def fg_pid():
    pid = ctypes.c_ulong()
    v.user32.GetWindowThreadProcessId(v.user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


for _ in range(80):
    if fg_pid() == proc.pid:
        break
    time.sleep(0.1)
else:
    proc.kill()
    sys.exit("SKIPPED: the text box never got the foreground, nothing was typed")
time.sleep(0.5)
app = v.App()
for mode in ("paste", "type"):
    app.cfg["insert_method"] = mode
    app.insert("ها خبرني وصلك الفويس")
    time.sleep(1.2)
    app.insert(v.spoken_punctuation("علامة استفهام"))  # said on its own, as a second dictation
    time.sleep(1.2)
proc.wait(timeout=30)
got = out.read_text(encoding="utf-8")
want = "ها خبرني وصلك الفويس؟ ها خبرني وصلك الفويس؟ "
print("got :", repr(got))
print("PASS" if got == want else f"FAIL (wanted {want!r})")
out.unlink(missing_ok=True)
