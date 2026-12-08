"""Inserts text into a native Windows text box with both methods. Only types if that box owns the foreground."""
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

out = HERE / "native_result.txt"
out.unlink(missing_ok=True)
proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "target_form.ps1"),
                         "-Out", str(out), "-Seconds", "17"])

v.user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]


def foreground_pid():
    pid = ctypes.c_ulong()
    v.user32.GetWindowThreadProcessId(v.user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


ok = False
for _ in range(80):
    if foreground_pid() == proc.pid:
        ok = True
        break
    time.sleep(0.1)
print("native text box owns the foreground:", ok)

parts = []
if ok:
    time.sleep(0.5)
    app = v.App()
    app.cfg["trailing_space"] = False
    for mode in ("paste", "type"):
        app.cfg["insert_method"] = mode
        for text in (f"[{mode}] Open Claude Code, run the dashboard. ", f"[{mode}] مرحباً، هذا اختبار بالعربية: ١٢٣. "):
            if foreground_pid() != proc.pid:
                print("focus lost, stopping")
                break
            app.insert(text)
            parts.append(text)
            time.sleep(1.3)
proc.wait(timeout=40)
got = out.read_text(encoding="utf-8") if out.exists() else None
expected = "".join(parts)
print("expected:", repr(expected))
print("got     :", repr(got))
print("MATCH" if got == expected and ok else "MISMATCH / skipped")
