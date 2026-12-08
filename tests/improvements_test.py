"""Checks: whole-word Arabic corrections with prefixes and *, the Arabic retry trigger, smart language
detection (English speech while the keyboard says Arabic), and saving dictations."""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
import voice_typing as v  # noqa: E402

ok_all = True


def check(name, got, want):
    global ok_all
    ok = got == want
    ok_all &= ok
    print(("PASS " if ok else "FAIL ") + f"{name}: {got!r}" + ("" if ok else f"  (wanted {want!r})"))


rules = v.WatchedFile(v.CORR_PATH).get() + ["clode code => Claude Code"]
c = lambda t: v.apply_corrections(t, rules)  # noqa: E731
check("شاي alone", c("أريد شاي"), "أريد چاي")
check("شايف untouched", c("شايف الشاي"), "شايف الچاي")
check("prefix و + ال", c("والتشاي زين"), "والچاي زين")
check("wildcard ending", c("خلي أحكيلك شي"), "خلي أحچيلك شي")
check("تشغيل untouched", c("تشغيل البرنامج"), "تشغيل البرنامج")
check("شكوماكو", c("هلا شكو ماكو اليوم"), "هلا شكوماكو اليوم")
check("letter name", c("حرف التشيم"), "حرف الچيم")
check("latin rule", c("open Clode Code now"), "open Claude Code now")

vocab = v.WatchedFile(v.VOCAB_PATH).get()
check("retry on gibberish", v.needs_arabic_retry("atau ini", vocab), True)
check("retry on 'Don't blame me'", v.needs_arabic_retry("Don't blame me", vocab), True)
check("no retry for a known term", v.needs_arabic_retry("Claude Code", vocab), False)
check("no retry for Arabic", v.needs_arabic_retry("أعطيني", vocab), False)

app = v.App()
app.cfg["language_mode"] = "smart"
app.cfg["detect_with_arabic_keyboard"] = True  # the option under test
audio = v.read_wav(ROOT / "tests" / "sample_en.wav")
text = app.transcribe(audio, "ar")  # keyboard says Arabic, the speech is English
print(f"smart mode, keyboard=ar, English speech -> used {app.last_lang!r}: {text!r}")
check("smart picks English", app.last_lang, "en")

tmp = Path(tempfile.mkdtemp())
v.AUTO_DIR = tmp
app._keep_dictation(audio, text, "en", 7.6)
m = json.loads((tmp / "manifest.json").read_text(encoding="utf-8"))
entry = next(iter(m.values()))
check("dictation saved", ((tmp / entry["file"]).exists(), entry["hyp"] == text, entry["text"]), (True, True, None))
shutil.rmtree(tmp)
print("ALL PASS" if ok_all else "SOME FAILED")
