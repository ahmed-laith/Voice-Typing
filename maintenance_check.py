"""Is models/large-v3 still worth keeping next to the model in use (large-v3-turbo)?

Re-measures both models on every recording whose right text is known (samples/ and samples/auto/),
with the settings the app uses today, then decides by a fixed rule:

  fewer than --min-recordings usable recordings  -> postpone, delete nothing
  turbo no worse than large-v3 (within 1 point)  -> large-v3 brings nothing: delete it (only with --apply)
  large-v3 better by more than 1 point           -> keep it, report; switching models is your decision

The app is stopped while measuring (the GPU cannot hold the app and both models) and started again after.
Writes maintenance_report.txt. Exit code: 0 decided, 2 postponed (too little data).
"""
from __future__ import annotations

import argparse
import gc
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import benchmark as b
import voice_typing as vt

REPORT = vt.APP_DIR / "maintenance_report.txt"
TOLERANCE = 0.01  # one percentage point of word error rate


def decide(turbo_wer: float, large_wer: float, n: int, min_n: int) -> tuple[str, str]:
    """Pure decision rule: returns (verdict, reason). verdicts: postpone | delete | keep"""
    if n < min_n:
        return "postpone", f"only {n} usable recordings, {min_n} needed for a trustworthy comparison"
    if turbo_wer <= large_wer + TOLERANCE:
        return "delete", f"turbo {turbo_wer:.1%} vs large-v3 {large_wer:.1%} words wrong: large-v3 is not better"
    return "keep", f"large-v3 is better: {large_wer:.1%} vs turbo {turbo_wer:.1%} words wrong"


def load_samples() -> list:
    samples = []
    for folder in (vt.APP_DIR / "samples", vt.APP_DIR / "samples" / "auto"):
        mf = folder / "manifest.json"
        if mf.exists():
            for k, meta in sorted(json.loads(mf.read_text(encoding="utf-8")).items()):
                if meta.get("text") and b.normalize(meta["text"]):
                    samples.append((f"{folder.name}/{k}", meta, vt.read_wav(folder / meta["file"])))
    return samples


def app_running() -> bool:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                          "Where-Object { $_.CommandLine -like '*voice_typing*' } | Measure-Object).Count"],
                         capture_output=True, text=True).stdout.strip()
    return out not in ("", "0")


def stop_app():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                    "Where-Object { $_.CommandLine -like '*voice_typing*' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)
    time.sleep(2)


def start_app():
    """Starts the app exactly like run.bat does, detached from this script so it outlives it."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pythonw), str(vt.APP_DIR / "voice_typing.py")], cwd=vt.APP_DIR,
                     creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def measure(app, model: str, samples: list) -> dict:
    app.model = None
    gc.collect()
    app.cfg["model"] = model
    app.ensure_model()
    we = wn = ce = cn = 0
    t0 = time.time()
    for _sid, meta, audio in samples:
        hyp = app.transcribe(audio, meta.get("lang", "ar"))
        a, bb, c, d = b.counts(meta["text"], hyp)
        we, wn, ce, cn = we + a, wn + bb, ce + c, cn + d
    return {"wer": we / max(1, wn), "cer": ce / max(1, cn), "per_sentence": (time.time() - t0) / max(1, len(samples))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="really delete models/large-v3 when the rule says so")
    ap.add_argument("--min-recordings", type=int, default=25)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    vt.setup_logging()

    target = vt.APP_DIR / "models" / "large-v3"
    lines = [f"check run {time.strftime('%Y-%m-%d %H:%M')}"]
    samples = load_samples()
    lines.append(f"usable recordings with a known text: {len(samples)} (need {args.min_recordings})")
    if not target.exists():
        lines.append("models/large-v3 is already gone: nothing to do")
        verdict = "gone"
    elif len(samples) < args.min_recordings:
        verdict, reason = decide(0, 0, len(samples), args.min_recordings)
        lines.append(f"verdict: {verdict} - {reason}")
    else:
        was_running = app_running()
        stop_app()
        try:
            app = vt.App()
            app.cfg["llm_cleanup"] = False  # measuring the recognizer, never spend API calls here
            current = vt.load_config()["model"]
            res = {name: measure(app, name, samples) for name in dict.fromkeys([current, "large-v3"])}
        finally:
            if was_running:
                start_app()
        turbo, large = res[current], res["large-v3"]
        for name, r in res.items():
            lines.append(f"{name:18} words wrong {r['wer']:.1%}  letters wrong {r['cer']:.1%}  {r['per_sentence']:.2f}s per recording")
        verdict, reason = decide(turbo["wer"], large["wer"], len(samples), args.min_recordings)
        lines.append(f"verdict: {verdict} - {reason}")
        if verdict == "delete":
            safe = (target.resolve() == (vt.APP_DIR / "models" / "large-v3").resolve() and current != "large-v3"
                    and (vt.APP_DIR / "models" / current / "model.bin").exists())
            if args.apply and safe:
                size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file()) / 1e9
                shutil.rmtree(target)
                lines.append(f"DELETED models/large-v3 ({size:.1f} GB freed)")
            else:
                lines.append("not deleted: " + ("dry run (no --apply)" if not args.apply else "safety check failed"))
    text = "\n".join(lines)
    REPORT.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 2 if verdict == "postpone" else 0


if __name__ == "__main__":
    sys.exit(main())
