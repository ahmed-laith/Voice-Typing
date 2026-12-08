import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice_typing as v

v.stub_av()
from faster_whisper.utils import download_model  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else "large-v3-turbo"
t0 = time.time()
path = download_model(name)
print(f"{name} ready at {path} ({time.time() - t0:.0f}s)")
