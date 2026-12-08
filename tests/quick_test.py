import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import sounddevice as sd

import voice_typing as v

print("layout now:", v.active_layout_lang())
print(repr(v.clean_text("افتح الملف ,  وشغله ?", "ar")))
print(repr(v.apply_corrections("open clode code now كلود كود", ["clode code => Claude Code", "كلود كود => Claude Code"])))
print("halluc:", v.is_hallucination("ترجمة نانسي قنقر"), v.is_hallucination("Thank you."))
d = sd.query_devices(kind="input")
print("mic:", d["name"], d["default_samplerate"])
