"""Level statistics of last_recording.wav: is the microphone actually hearing anything?"""
import sys
import wave
from pathlib import Path

import numpy as np

p = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "last_recording.wav"
with wave.open(str(p), "rb") as w:
    a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    sr = w.getframerate()
print(f"{p.name}: {len(a) / sr:.1f}s  peak={np.max(np.abs(a)):.4f}  rms={np.sqrt(np.mean(a ** 2)):.4f}")
win = sr // 10
rms = [float(np.sqrt(np.mean(a[i:i + win] ** 2))) for i in range(0, len(a) - win, win)]
print("per 0.1s rms (x1000):", " ".join(f"{r * 1000:.0f}" for r in rms))
loud = sum(r > 0.01 for r in rms)
print(f"windows above 0.01 rms: {loud}/{len(rms)}")
