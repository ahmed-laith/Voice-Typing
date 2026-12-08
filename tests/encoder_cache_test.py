"""The encoder cache must make smart mode faster WITHOUT changing a single transcription."""
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402

app = v.App()
app.cfg["llm_cleanup"] = False
app.cfg["language_mode"] = "smart"
model = app.ensure_model()

clips = []
for folder in (ROOT / "samples", ROOT / "samples" / "auto"):
    mf = folder / "manifest.json"
    if mf.exists():
        for k, e in sorted(json.loads(mf.read_text(encoding="utf-8")).items()):
            if 3 < e["secs"] < 28:
                a = v.read_wav(folder / e["file"])
                if v.loudest_seconds_rms(a) >= 0.006:
                    clips.append((e, a))
clips = clips[:14]
print(len(clips), "clips")

calls = {"n": 0}
real_encode = model.encode.__closure__[0].cell_contents if model.encode.__closure__ else None  # the un-cached original
cached_encode = model.encode


def run():
    t0 = time.time()
    out = [app.transcribe(a, e.get("lang", "ar")) for e, a in clips]
    return out, (time.time() - t0) / len(clips)


run()  # warm-up
with_cache, t_cache = run()

# switch the cache off: use the library's own encode
orig = [c.cell_contents for c in model.encode.__closure__ if callable(c.cell_contents)][0]
model.encode = orig
without, t_plain = run()
model.encode = cached_encode

same = sum(1 for a, b in zip(with_cache, without) if a == b)
print(f"smart mode WITHOUT cache: {t_plain:.2f}s per clip")
print(f"smart mode WITH cache:    {t_cache:.2f}s per clip   ({(1 - t_cache / t_plain):.0%} faster)")
print(f"identical transcriptions: {same}/{len(clips)}")
ok = same == len(clips) and t_cache < t_plain * 0.85
print("ALL PASS" if ok else "SOME FAILED")
