"""Launching the app again (Start tile) opens the panel of the running copy; a fresh launch with --show opens it too."""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
LOG = ROOT / "voice_typing.log"
env = dict(os.environ, VT_DEBUG="1")
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name)


def kill_app():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*voice_typing*' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
    time.sleep(2)


def log_text():
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""


def wait(pattern, timeout=30, after=0):
    end = time.time() + timeout
    while time.time() < end:
        if re.search(pattern, log_text()[after:]):
            return True
        time.sleep(0.2)
    return False


kill_app()
base = len(log_text())  # the log may be held open by a review page, so never delete it: read from an offset
subprocess.Popen([str(PYW), "voice_typing.py"], cwd=ROOT, env=env)  # plain start: no panel
check("app ready", wait(r"ready: press F1", 30, base))
time.sleep(1)
check("a plain start does not open the panel", "panel open" not in log_text()[base:])

mark = len(log_text())
second = subprocess.Popen([str(PYW), "voice_typing.py", "--show"], cwd=ROOT, env=env)
check("second launch exits by itself", second.wait(timeout=10) == 0)
check("running copy opens its panel", wait(r"another launch asked", 8, mark) and wait(r"panel open", 8, mark))
check("exactly one app process is still running", subprocess.run(
    ["powershell", "-NoProfile", "-Command",
     "(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -like '*voice_typing*' }).Count"],
    capture_output=True, text=True).stdout.strip() in ("1", "2"))  # 2 = venv launcher + interpreter

kill_app()
base = len(log_text())
subprocess.Popen([str(PYW), "voice_typing.py", "--show"], cwd=ROOT, env=env)  # fresh start from the tile
check("fresh start with --show opens the panel", wait(r"ready: press F1", 30, base) and wait(r"panel open", 10, base))

kill_app()
print("ALL PASS" if ok else "SOME FAILED")
