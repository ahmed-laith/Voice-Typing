import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402


def load(p):
    with wave.open(str(p), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768


print("degenerate detector:", v.looks_degenerate("Cone, " * 40), v.looks_degenerate("Open Claude Code and run the dashboard now"))

app = v.App()
clean = load(ROOT / "tests" / "sample_en.wav")
print(f"clean sample: loudest-rms={v.loudest_seconds_rms(clean):.4f} (threshold {v.MIN_SPEECH_RMS})")
for lang in ("en", None):
    print(f"  clean [{lang}] ->", repr(app.transcribe(clean, lang)), "| reason:", app.reason)

quiet = ROOT / "last_recording.wav"
if quiet.exists():
    q = load(quiet)
    print(f"recorded ambient: loudest-rms={v.loudest_seconds_rms(q):.4f}")
    print("  ambient ->", repr(app.transcribe(q, "en")), "| reason:", app.reason)

noise = (np.random.randn(v.SAMPLE_RATE * 6) * 0.004).astype(np.float32)
print("synthetic room noise ->", repr(app.transcribe(noise, "ar")), "| reason:", app.reason)
