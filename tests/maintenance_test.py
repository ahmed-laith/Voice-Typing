"""The decision rule of maintenance_check.py, and that a dry run deletes nothing."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import maintenance_check as m  # noqa: E402

ok = True


def check(name, got, want):
    global ok
    good = got == want
    ok &= good
    print(("PASS " if good else "FAIL ") + f"{name}: {got}" + ("" if good else f" (wanted {want})"))


check("too little data -> postpone", m.decide(0.2, 0.3, 12, 25)[0], "postpone")
check("turbo better -> delete", m.decide(0.24, 0.26, 40, 25)[0], "delete")
check("turbo equal -> delete", m.decide(0.25, 0.25, 40, 25)[0], "delete")
check("turbo worse by <1 point -> delete", m.decide(0.255, 0.25, 40, 25)[0], "delete")
check("turbo worse by 2 points -> keep", m.decide(0.27, 0.25, 40, 25)[0], "keep")
check("exactly the minimum -> decides", m.decide(0.2, 0.3, 25, 25)[0], "delete")

target = ROOT / "models" / "large-v3"
before = target.exists()
r = subprocess.run([sys.executable, str(ROOT / "maintenance_check.py")], capture_output=True, text=True, cwd=ROOT)
print(r.stdout.strip())
# exit code 2 = postponed, 0 = decided (or large-v3 already gone, deleted 2026-11-12); never a crash
check("the dry run finishes (exit code 0 or 2)", r.returncode in (0, 2), True)
check("and deletes nothing", target.exists(), before)
print("ALL PASS" if ok else "SOME FAILED")
