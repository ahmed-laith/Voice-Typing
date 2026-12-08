"""Verifies the Wispr-inspired upgrades: Push-to-Talk hold/release, quick-tap hands-free,
minimal Pill UI, no live-preview bar, numbered-list polish guard, app context privacy,
editable focus detection, and Copy popup rendering."""
import ctypes
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

import pyperclip
import voice_typing as v
import win_context as wc

ok_all = True


def check(name: str, cond: bool, extra: str = ""):
    global ok_all
    ok_all &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name + (f"   {extra}" if extra else ""))


# 1. Config & live_preview off
app = v.App()
check("live_preview disabled by default", app.cfg["live_preview"] is False)
check("ptt_enabled true by default", app.cfg["ptt_enabled"] is True)
check("pill_idle_visible true by default", app.cfg["pill_idle_visible"] is True)
check("copy_popup_on_uneditable true by default", app.cfg["copy_popup_on_uneditable"] is True)

# 2. accept_polish allows numbered lists without false rejection
src_list = "عندي اربع نقاط اولا التصميم ثانيا البرمجة ثالثا الاختبار رابعا النشر"
out_list = "عندي أربع نقاط:\n1. التصميم\n2. البرمجة\n3. الاختبار\n4. النشر"
check("accept_polish accepts numbered list", v.accept_polish(src_list, out_list))

# 3. Context formatting & privacy guard
app._active_ctx = ("Code.exe", "voice_typing.py - Visual Studio Code")
msg_ctx = app._format_user_msg("اختبار سريع")
check("normal app context included", '<context app="Code.exe"' in msg_ctx and "<dictation>اختبار سريع</dictation>" in msg_ctx)

app._active_ctx = ("private_app", "")
app._textbox_tail = "secret line"
msg_priv = app._format_user_msg("اختبار خاص")
check("private app context & textbox_tail omitted", "<context" not in msg_priv and "<textbox_tail" not in msg_priv and msg_priv == "<dictation>اختبار خاص</dictation>")

# 3b. Phase 2 textbox tail helper & normal textbox_tail formatting
check("tail_lines keeps last 2 non-empty lines", wc.tail_lines("line 1\n\nline 2\nline 3\nline 4\n", 2, 300) == "line 3\nline 4")
check("tail_lines caps to max_chars cleanly", len(wc.tail_lines("abcdefghij klmnopqrst uvwxyz", 2, 16)) <= 16)
check("get_textbox_tail(0) is safe empty string", wc.get_textbox_tail(0) == "")
app._active_ctx = ("Telegram.exe", "Telegram")
app._textbox_tail = "سأرسل لك ملف Antigravity\nباسم المهندس سيف الدين"
msg_tail = app._format_user_msg("اكتبه صح")
check("textbox_tail included for normal app", "<textbox_tail>\nسأرسل لك ملف Antigravity\nباسم المهندس سيف الدين\n</textbox_tail>" in msg_tail)
app._textbox_tail = ""

check("is_editable_focus(0) is False", wc.is_editable_focus(0) is False)
check("sensitive title regex catches Incognito", bool(wc.SENSITIVE_TITLE_RE.search("New Tab - Google Chrome (Incognito)")))
check("sensitive title regex ignores Telegram", not wc.SENSITIVE_TITLE_RE.search("Telegram - Ahmed"))

# 3c. Async textbox_tail loading does not block _start(), _beep(880), or _stop()
import threading
import numpy as np
import sounddevice as sd

class _DummyStream:
    def start(self): pass
    def stop(self): pass
    def close(self): pass

class _User32Proxy:
    def __init__(self, real, fg_hwnd=12345):
        self._real = real
        self._fg_hwnd = fg_hwnd
    def GetForegroundWindow(self):
        return self._fg_hwnd
    def __getattr__(self, name):
        return getattr(self._real, name)

ctx_app = v.App()
ctx_app.cfg["language_mode"] = "ar"
ctx_app.cfg["beep"] = True
ctx_app.cfg["chunked_long_dictation"] = False
ctx_app.cfg["stop_tail_ms"] = 0
ctx_app.cfg["save_last_recording"] = False
ctx_app.cfg["app_context"] = True
ctx_app.cfg["textbox_context"] = True
ctx_app.preload_async = lambda: None

timeline = []
ctx_app._beep = lambda freq: timeline.append(("beep", freq, time.monotonic()))

tail_started = threading.Event()
tail_gate = threading.Event()

def _slow_textbox_tail(hwnd, max_lines=2, max_chars=300):
    tail_started.set()
    tail_gate.wait(2.0)
    timeline.append(("tail_done", time.monotonic()))
    return "السطر السابق في المحرر"

orig_user32 = v.user32
orig_get_ctx = v.get_active_context
orig_get_tail = v.get_textbox_tail
orig_input_stream = sd.InputStream

try:
    v.user32 = _User32Proxy(orig_user32, 12345)
    v.get_active_context = lambda hwnd: ("Notepad.exe", "Untitled")
    v.get_textbox_tail = _slow_textbox_tail
    sd.InputStream = lambda **kw: _DummyStream()

    t_start = time.monotonic()
    ctx_app._start()
    start_elapsed = time.monotonic() - t_start

    check("_start returns immediately while get_textbox_tail is blocked", start_elapsed < 0.25 and ctx_app.recording, f"elapsed={start_elapsed:.3f}s")
    check("_beep(880) fires before slow get_textbox_tail completes",
          any(ev[0] == "beep" and ev[1] == 880 for ev in timeline) and not any(ev[0] == "tail_done" for ev in timeline),
          str(timeline))
    check("background _load_tail thread started", tail_started.wait(1.0) and not ctx_app._ctx_ev.is_set())

    tail_gate.set()
    check("_ctx_ev resolves and populates _textbox_tail", ctx_app._ctx_ev.wait(1.0) and ctx_app._textbox_tail == "السطر السابق في المحرر")

    # Verify _stop() does not hang when get_textbox_tail is still slow (waits at most ~0.08s)
    ctx_app.recording = False
    ctx_app.stream = None
    tail_started2 = threading.Event()
    tail_gate2 = threading.Event()

    def _very_slow_tail(hwnd, max_lines=2, max_chars=300):
        tail_started2.set()
        tail_gate2.wait(2.0)
        return "نص متأخر جدا"

    v.get_textbox_tail = _very_slow_tail
    ctx_app._start()
    tail_started2.wait(1.0)
    ctx_app.frames = [np.zeros(v.SAMPLE_RATE, dtype=np.float32)]
    ctx_app.rec_samples = v.SAMPLE_RATE

    t_stop = time.monotonic()
    ctx_app._stop(cancel=False)
    stop_elapsed = time.monotonic() - t_stop
    check("_stop bounds wait via _ctx_ev.wait(0.08) without blocking on slow tail",
          stop_elapsed < 0.30 and ctx_app.job_q.qsize() == 1, f"elapsed={stop_elapsed:.3f}s")
    tail_gate2.set()
    time.sleep(0.05)
finally:
    tail_gate.set()
    v.user32 = orig_user32
    v.get_active_context = orig_get_ctx
    v.get_textbox_tail = orig_get_tail
    sd.InputStream = orig_input_stream

# 4. PTT vs quick tap state machine
app.cmd_q.queue.clear()
started = app.on_hotkey()
check("on_hotkey starts recording and returns True", started is True and app._want and app.ptt_active)
app.on_hotkey_release(450.0)
check("hold release (>=300ms) stops recording", (not app._want) and (not app.ptt_active) and list(app.cmd_q.queue) == ["start", "stop"])

app.cmd_q.queue.clear()
app.on_hotkey()
app.on_hotkey_release(70.0)
check("quick tap (<300ms) keeps recording in hands-free mode", app._want and app.hands_free and not app.ptt_active and list(app.cmd_q.queue) == ["start"])
app.on_hotkey()
check("second tap stops hands-free recording", (not app._want) and (not app.hands_free) and list(app.cmd_q.queue) == ["start", "stop"])

# 5. Copy popup state & rendering
app.popup_text = "هذا نص تجريبي لاختبار نافذة النسخ في حالة عدم وجود حقل كتابة."
app.popup_until = time.monotonic() + 20.0
app.copy_popup()
check("copy_popup puts full text on clipboard", pyperclip.paste() == app.popup_text)
check("copy_popup marks copied timestamp", app.popup_copied_until > time.monotonic())
app.dismiss_popup()
check("dismiss_popup clears popup_text", app.popup_text is None)

# 5b. Hybrid multimodal audio helpers & private_app bypass
import numpy as np
wav_data = v.App._wav_bytes(np.zeros(1600, dtype=np.float32))
check("_wav_bytes produces valid RIFF WAV header", wav_data[:4] == b"RIFF" and wav_data[8:12] == b"WAVE")
app._active_ctx = ("private_app", "")
check("_gemini_transcribe skips private_app and returns None for local fallback",
      app._gemini_transcribe(np.ones(1600, dtype=np.float32) * 0.2, "ar") is None)
check("_prompt includes vocabulary.txt terms", "Wispr Flow" in (app._prompt("ar") or ""))

# 5c. Snippets expansion & Command Mode state
rules_snip = ["ايميلي | إيميلي | my email => ahmed@example.com", "توقيعي => تحياتي،\\nأحمد"]
check("snippet exact Arabic trigger expands", v.expand_snippets("إيميلي.", rules_snip) == "ahmed@example.com")
check("snippet multi-line expands", v.expand_snippets("اختصار توقيعي", rules_snip) == "تحياتي،\nأحمد")
check("normal sentence untouched by snippets", v.expand_snippets("ارسل ايميلي باچر", rules_snip) == "ارسل ايميلي باچر")

app.cmd_q.queue.clear()
check("on_command_hotkey sets command_mode", app.on_command_hotkey() is True and app.command_mode is True)
app.on_escape()
check("on_escape clears command_mode", app.command_mode is False)
check("get_uia_selected_text safe when headless", isinstance(wc.get_uia_selected_text(), str))

# 5d. Phase 3: Silent post-paste edit learning & correction rule extraction
import tempfile
import threading

span_hit = v.find_edited_span("شركة انتي غرافيتي اليوم", "أرسلت الملف إلى شركة Antigravity اليوم وغدا")
check("find_edited_span locates edited span in context", span_hit is not None and "Antigravity" in span_hit, str(span_hit))

extracted = v.extract_correction_rules("تطبيق ويسبر جيد", "تطبيق Wispr جيد")
check("extract_correction_rules captures cross-script substitution", any(r.get("wrong") == "ويسبر" and r.get("right") == "Wispr" for r in extracted), str(extracted))
extracted2 = v.extract_correction_rules("شركة انتي غرافيتي اليوم", "شركة Antigravity اليوم")
check("extract_correction_rules captures 2-word Arabic-to-Latin brand", any(r.get("wrong") == "انتي غرافيتي" and r.get("right") == "Antigravity" for r in extracted2), str(extracted2))

with tempfile.TemporaryDirectory() as td:
    td_path = Path(td)
    orig_cand, orig_corr = v.CANDIDATES_PATH, v.CORR_PATH
    v.CANDIDATES_PATH = td_path / "candidates.json"
    v.CORR_PATH = td_path / "corrections.txt"
    v.CORR_PATH.write_text("# existing\n", encoding="utf-8")
    try:
        first_promote = app.record_edit_candidate("انتيقرافيتي", "Antigravity")
        second_promote = app.record_edit_candidate("انتيقرافيتي", "Antigravity")
        corr_txt = v.CORR_PATH.read_text(encoding="utf-8")
        check("record_edit_candidate waits on first occurrence", first_promote is False)
        check("record_edit_candidate promotes on repeat", second_promote is True and "انتيقرافيتي => Antigravity" in corr_txt, corr_txt)
    finally:
        v.CANDIDATES_PATH = orig_cand
        v.CORR_PATH = orig_corr

# 5e. Phase 4: Chunked long dictation config, assembly & fallback
check("chunked_long_dictation enabled by default", app.cfg["chunked_long_dictation"] is True)
check("chunk_min_seconds configured", app.cfg["chunk_min_seconds"] >= 5.0)
check("chunk_silence_ms configured", app.cfg["chunk_silence_ms"] >= 300)

w_app = v.App()
w_app.cfg["asr_mode"] = "hybrid"
w_app.cfg["llm_cleanup"] = False
w_app.cfg["keep_history"] = False
w_app.cfg["save_dictations"] = False
w_app.cfg["auto_learn_edits"] = False
w_app.cfg["copy_popup_on_uneditable"] = False
w_inserted = []
def _fake_transcribe(aud, lang, **kw):
    return "النص الكامل بعد الرجوع" if len(aud) >= 40000 else "الجزء الثاني"
def _fake_insert(txt):
    w_inserted.append(txt)
    if len(w_inserted) >= 2:
        w_app.stop_event.set()
w_app._gemini_transcribe = _fake_transcribe
w_app.insert = _fake_insert

ev1 = threading.Event()
ev1.set()
ev2 = threading.Event()
ev2.set()
w_app.job_q.put((np.ones(32000, dtype=np.float32) * 0.1, "ar", 10.0, False, False, "", "", [(16000, ev1, ["الجزء الأول"])], np.ones(16000, dtype=np.float32) * 0.1))
w_app.job_q.put((np.ones(48000, dtype=np.float32) * 0.1, "ar", 10.0, False, False, "", "", [(16000, ev2, [None])], np.ones(16000, dtype=np.float32) * 0.1))
wt = threading.Thread(target=w_app.worker, daemon=True)
wt.start()
wt.join(timeout=6)
w_app.stop_event.set()
check("worker merges successful chunks into final text", len(w_inserted) >= 1 and w_inserted[0] == "الجزء الأول الجزء الثاني", str(w_inserted))
check("worker falls back to full audio when any chunk fails", len(w_inserted) >= 2 and w_inserted[1] == "النص الكامل بعد الرجوع", str(w_inserted))

# 5f. Stage 2: Gemini Live WebSocket ASR & seamless local offline fallback
import asyncio
import json as _json
import socket
import websockets

check("live_ws_enabled true by default", app.cfg["live_ws_enabled"] is True)
check("live_ws_model defaults to gemini-3.5-transcribe-live", app.cfg["live_ws_model"] == "gemini-3.5-transcribe-live")

def _start_mock_ws(mode_scenario: str):
    ready_ev = threading.Event()
    port_box = [0]
    seen = {"setup": None, "audio_bytes": 0, "end_seen": False}
    stop_srv = threading.Event()

    async def _serve():
        async def handler(ws):
            import base64
            setup_msg = _json.loads(await ws.recv())
            seen["setup"] = setup_msg
            await ws.send(_json.dumps({"setupComplete": {}}))
            sent_pause_clause = False
            async for raw in ws:
                msg = _json.loads(raw)
                ri = msg.get("realtimeInput") or {}
                if ri.get("audio"):
                    seen["audio_bytes"] += len(base64.b64decode(ri["audio"]["data"]))
                    if mode_scenario == "pause_before_end" and not sent_pause_clause:
                        sent_pause_clause = True
                        await ws.send(_json.dumps({"serverContent": {"inputTranscription": {"text": "الجزء الأول قبل الوقفة"}}}))
                        await ws.send(_json.dumps({"serverContent": {"generationComplete": True}}))
                    elif mode_scenario == "normal":
                        await ws.send(_json.dumps({"serverContent": {"interimInputTranscription": {"text": "هيك"}}}))
                if ri.get("audioStreamEnd"):
                    seen["end_seen"] = True
                    if mode_scenario == "normal":
                        await ws.send(_json.dumps({"serverContent": {"inputTranscription": {"text": "هيك تمام يا Antigravity"}}}))
                        await ws.send(_json.dumps({"serverContent": {"generationComplete": True}}))
                    break

        async with websockets.serve(handler, "127.0.0.1", 0) as srv:
            port_box[0] = srv.sockets[0].getsockname()[1]
            ready_ev.set()
            while not stop_srv.is_set():
                await asyncio.sleep(0.05)

    t = threading.Thread(target=lambda: asyncio.run(_serve()), daemon=True)
    t.start()
    ready_ev.wait(3)
    return port_box[0], seen, stop_srv, t

# 5f-1. Normal live streaming through mock BidiGenerateContent + worker post-processing
port_ok, seen_ok, stop_ok, thr_ok = _start_mock_ws("normal")
live_app = v.App()
live_app.cfg.update(
    asr_mode="hybrid",
    live_ws_enabled=True,
    live_ws_url=f"ws://127.0.0.1:{port_ok}",
    live_ws_chunk_ms=40,
    live_ws_finish_timeout=1.5,
    llm_cleanup=False,
    keep_history=False,
    save_dictations=False,
    auto_learn_edits=False,
    copy_popup_on_uneditable=False,
    snippets_enabled=False,
)
live_app.frames = [np.ones(1600, dtype=np.float32) * 0.15 for _ in range(4)]
ls = v._LiveASRSession(live_app, 1, "fake-key", ["Antigravity"], "ar", False)
ls.start()
time.sleep(0.2)
ls.finish()

live_out = []
live_app.insert = lambda txt: (live_out.append(txt), live_app.stop_event.set())
live_app._gemini_transcribe = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("REST fallback should not run when Live succeeds"))
live_app.job_q.put((np.ones(16000, dtype=np.float32) * 0.15, "ar", 1.0, False, False, "", "", [], None, ls))
lwt = threading.Thread(target=live_app.worker, daemon=True)
lwt.start()
lwt.join(timeout=5)
live_app.stop_event.set()
stop_ok.set()
thr_ok.join(timeout=2)

check("live WS sends setup for gemini-3.5-transcribe-live with customVocabulary",
      seen_ok["setup"] is not None
      and seen_ok["setup"]["setup"]["model"] == "models/gemini-3.5-transcribe-live"
      and seen_ok["setup"]["setup"]["inputAudioTranscription"]["customVocabulary"] == ["Antigravity"],
      str(seen_ok["setup"]))
check("live WS streams PCM audio and sends audioStreamEnd", seen_ok["audio_bytes"] > 0 and seen_ok["end_seen"], str(seen_ok))
check("worker applies corrections to live WS result and inserts",
      len(live_out) == 1 and live_out[0] == "هيچ تمام يا Antigravity", str(live_out))

# 5f-2. Mid-speech pause already finalized before audioStreamEnd
port_p, seen_p, stop_p, thr_p = _start_mock_ws("pause_before_end")
p_app = v.App()
p_app.cfg.update(live_ws_url=f"ws://127.0.0.1:{port_p}", live_ws_chunk_ms=40, live_ws_finish_timeout=1.5)
p_app.frames = [np.ones(1600, dtype=np.float32) * 0.15]
ps = v._LiveASRSession(p_app, 1, "fake-key", [], "ar", False)
ps.start()
time.sleep(0.25)
t_pf = time.monotonic()
ps.finish()
p_res = ps.result()
p_dt = time.monotonic() - t_pf
stop_p.set()
thr_p.join(timeout=2)
check("live WS handles pause finalized before audioStreamEnd quickly",
      p_res == "الجزء الأول قبل الوقفة" and p_dt < 1.0, f"res={p_res!r} dt={p_dt:.2f}s")

# 5f-3. Offline / unreachable WS skips REST and falls back straight to local transcribe()
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_free:
    s_free.bind(("127.0.0.1", 0))
    dead_port = s_free.getsockname()[1]

off_app = v.App()
off_app.cfg.update(
    asr_mode="hybrid",
    live_ws_enabled=True,
    live_ws_url=f"ws://127.0.0.1:{dead_port}",
    llm_cleanup=True,
    keep_history=False,
    save_dictations=False,
    auto_learn_edits=False,
    copy_popup_on_uneditable=False,
    snippets_enabled=False,
)
off_app.frames = [np.ones(8000, dtype=np.float32) * 0.15]
offs = v._LiveASRSession(off_app, 1, "fake-key", [], "ar", False)
offs.start()
offs.finish()

off_out = []
off_app._gemini_transcribe = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("REST should be skipped when WS network fails"))
off_app.polish = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("polish should be skipped when offline"))
off_app.transcribe = lambda aud, lang, **kw: "نص محلي أوفلاين"
off_app.insert = lambda txt: (off_out.append(txt), off_app.stop_event.set())
off_app.job_q.put((np.ones(16000, dtype=np.float32) * 0.15, "ar", 1.0, False, False, "", "", [], None, offs))
owt = threading.Thread(target=off_app.worker, daemon=True)
owt.start()
owt.join(timeout=5)
off_app.stop_event.set()
check("offline WS failure skips cloud REST/polish and uses local fallback",
      offs.network_failed and len(off_out) == 1 and off_out[0] == "نص محلي أوفلاين", str(off_out))

# 5f-4. Privacy & Command Mode never start _LiveASRSession
iso_app = v.App()
iso_app.cfg.update(language_mode="ar", beep=False, stop_tail_ms=0, save_last_recording=False,
                   live_ws_enabled=True, asr_mode="hybrid")
iso_app.preload_async = lambda: None
iso_app._gemini_key = lambda: "fake-key"
iso_orig_u32, iso_orig_ctx, iso_orig_tail, iso_orig_is = v.user32, v.get_active_context, v.get_textbox_tail, sd.InputStream
try:
    v.user32 = _User32Proxy(iso_orig_u32, 12345)
    v.get_textbox_tail = lambda *a, **kw: ""
    sd.InputStream = lambda **kw: _DummyStream()

    v.get_active_context = lambda hwnd: ("private_app", "")
    iso_app.command_mode = False
    iso_app._start()
    priv_no_ws = iso_app._live_session is None
    iso_app.recording = False
    iso_app.stream = None

    v.get_active_context = lambda hwnd: ("Notepad.exe", "Untitled")
    iso_app.command_mode = True
    iso_app._start()
    cmd_no_ws = iso_app._live_session is None
    iso_app.recording = False
    iso_app.stream = None
    iso_app.command_mode = False
    check("private_app and command_mode never open _LiveASRSession", priv_no_ws and cmd_no_ws)
finally:
    v.user32, v.get_active_context, v.get_textbox_tail, sd.InputStream = iso_orig_u32, iso_orig_ctx, iso_orig_tail, iso_orig_is

# 5g. Live cumulative deduplication & Contextual AI Learning (style_profile + context_memory)
import context_learner as cl

merged = cl.merge_live_final("حتى هذا الشيء يساعدنا على المستقبل، نقلل أخطاء.", "حتى هذا الشيء يساعدنا على المستقبل، نقلل أخطاء. ولا داعي أن نكتب دائما قواعد جديدة.")
merged = cl.merge_live_final(merged, "حتى هذا الشيء يساعدنا على المستقبل، نقلل أخطاء. ولا داعي أن نكتب دائما قواعد جديدة. لأن بعض الأحيان تتغير الكلمة بسبب السياق.")
check("merge_live_final deduplicates cumulative session prefixes",
      merged.count("حتى هذا الشيء") == 1 and "بسبب السياق." in merged, merged)
check("merge_live_final joins independent incremental clauses cleanly",
      cl.merge_live_final("الجملة الأولى انتهت.", "الجملة الثانية بدأت.") == "الجملة الأولى انتهت. الجملة الثانية بدأت.")

# Mock WS emitting 3 cumulative revisions across pauses
def _start_cumul_mock_ws():
    ready_ev = threading.Event()
    port_box = [0]
    stop_srv = threading.Event()
    async def _serve():
        async def handler(ws):
            await ws.recv()
            await ws.send(_json.dumps({"setupComplete": {}}))
            async for raw in ws:
                msg = _json.loads(raw)
                ri = msg.get("realtimeInput") or {}
                if ri.get("audioStreamEnd"):
                    await ws.send(_json.dumps({"serverContent": {"inputTranscription": {"text": "أولا السلام عليكم."}}}))
                    await ws.send(_json.dumps({"serverContent": {"generationComplete": True}}))
                    break
                elif ri.get("audio"):
                    await ws.send(_json.dumps({"serverContent": {"inputTranscription": {"text": "أولا السلام عليكم."}}}))
                    await ws.send(_json.dumps({"serverContent": {"generationComplete": True}}))
        async with websockets.serve(handler, "127.0.0.1", 0) as srv:
            port_box[0] = srv.sockets[0].getsockname()[1]
            ready_ev.set()
            while not stop_srv.is_set():
                await asyncio.sleep(0.05)
    t = threading.Thread(target=lambda: asyncio.run(_serve()), daemon=True)
    t.start()
    ready_ev.wait(3)
    return port_box[0], stop_srv, t

c_port, c_stop, c_thr = _start_cumul_mock_ws()
c_app = v.App()
c_app.cfg.update(live_ws_url=f"ws://127.0.0.1:{c_port}", live_ws_chunk_ms=30, live_ws_finish_timeout=1.5)
c_app.frames = [np.ones(1600, dtype=np.float32) * 0.15 for _ in range(4)]
cs = v._LiveASRSession(c_app, 1, "fake-key", [], "ar", False)
cs.start()
time.sleep(0.2)
cs.finish()
c_res = cs.result()
c_stop.set()
c_thr.join(timeout=2)
check("_LiveASRSession deduplicates repeated cumulative transcripts", c_res == "أولا السلام عليكم.", repr(c_res))

with tempfile.TemporaryDirectory() as td_ctx:
    td_p = Path(td_ctx)
    mem_p = td_p / "context_memory.jsonl"
    prof_p = td_p / "style_profile.md"
    prof_p.write_text("- يخلط العربية مع المصطلحات الإنجليزية.\n", encoding="utf-8")

    eds = cl.extract_context_edits("شنو عدنا من فائلات", "شنو عندنا من files")
    check("extract_context_edits captures single-letter Arabic & cross-script edits",
          any(e["wrong"] == "عدنا" and e["right"] == "عندنا" for e in eds)
          and any(e["wrong"] == "فائلات" and e["right"] == "files" for e in eds), str(eds))
    check("is_context_sensitive_edit protects 1-letter Arabic edit from blind rules",
          cl.is_context_sensitive_edit("عدنا", "عندنا") is True and cl.is_context_sensitive_edit("انتي غرافيتي", "Antigravity") is False)

    cl.record_context_edit("شنو عدنا من فائلات", "شنو عندنا من files", app_name="Antigravity.exe", mem_path=mem_p)
    cl.record_context_edit("النسقة القديمة بطيئة", "النسخة القديمة بطيئة", app_name="Code.exe", mem_path=mem_p)

    hits = cl.retrieve_context_examples("افحص شنو عدنا بالمجلد", app_name="Antigravity.exe", mem_path=mem_p)
    check("retrieve_context_examples retrieves relevant prior edit", len(hits) == 1 and "عندنا" in hits[0]["after"], str(hits))

    ctx_app2 = v.App()
    ctx_app2.cfg["_style_profile_path"] = prof_p
    ctx_app2.cfg["_context_memory_path"] = mem_p
    ctx_app2._active_ctx = ("Antigravity.exe", "VoiceTyping")
    umsg = ctx_app2._format_user_msg("شنو عدنا جديد")
    check("_format_user_msg injects style profile and contextual edit examples",
          "<user_style_profile>" in umsg and "<contextual_edit_examples>" in umsg and "عندنا" in umsg, umsg)
    ctx_app2._active_ctx = ("private_app", "")
    check("_format_user_msg omits style profile and examples in private_app",
          ctx_app2._format_user_msg("شنو عدنا جديد") == "<dictation>شنو عدنا جديد</dictation>")

    # Smart live_context_polish: skipped when normal, triggered when confusable word appears
    pol_calls = []
    pol_app = v.App()
    pol_app.cfg.update(
        asr_mode="hybrid",
        live_ws_enabled=True,
        live_context_polish="smart",
        _style_profile_path=prof_p,
        _context_memory_path=mem_p,
        keep_history=False,
        save_dictations=False,
        auto_learn_edits=False,
        copy_popup_on_uneditable=False,
        snippets_enabled=False,
    )
    class _FakeLive:
        def __init__(self, txt):
            self._txt = txt
            self.network_failed = False
        def abort(self): pass
        def result(self): return self._txt
    pol_out = []
    pol_app.polish = lambda txt, lang: (pol_calls.append(txt), txt.replace("عدنا", "عندنا"))[1]
    pol_app.insert = lambda txt: (pol_out.append(txt), pol_app.stop_event.set() if len(pol_out) >= 2 else None)
    pol_app.job_q.put((np.ones(16000, dtype=np.float32) * 0.15, "ar", 1.0, False, False, "", "", [], None, _FakeLive("مرحبا الجو جميل اليوم")))
    pol_app.job_q.put((np.ones(16000, dtype=np.float32) * 0.15, "ar", 1.0, False, False, "", "", [], None, _FakeLive("شنو عدنا بالمشروع")))
    pwt = threading.Thread(target=pol_app.worker, daemon=True)
    pwt.start()
    pwt.join(timeout=5)
    pol_app.stop_event.set()
    check("smart live_context_polish skips clean sentences and polishes confusable ones",
          len(pol_calls) == 1 and pol_calls[0] == "شنو عدنا بالمشروع" and pol_out == ["مرحبا الجو جميل اليوم", "شنو عندنا بالمشروع"],
          f"calls={pol_calls} out={pol_out}")

# 6. HotkeyThread WH_KEYBOARD_LL: repeat suppression, hold release, quick tap, and hook lifecycle
events_ht = []
orig_mods = v.HotkeyThread._current_mods
v.HotkeyThread._current_mods = staticmethod(lambda: 0)
ht = v.HotkeyThread(
    "f1",
    lambda: (events_ht.append("press"), True)[1],
    on_escape=lambda: events_ht.append("esc"),
    on_release=lambda ms: events_ht.append(("release", round(ms, 1))),
    ptt_enabled=True,
)
ht.start()
ht.ready.wait(3)
check("HotkeyThread installed WH_KEYBOARD_LL hook cleanly", ht.error is None and ht._hook is not None, str(ht.error or ""))
if ht._hook:
    # Simulate initial F1 down + 10 OS auto-repeats while held for ~700ms (past old 450ms bug!) -> release
    assert ht._handle_key_event(0x0100, 0x70) is True  # initial WM_KEYDOWN consumed
    for _ in range(10):
        time.sleep(0.07)
        assert ht._handle_key_event(0x0100, 0x70) is True  # auto-repeat consumed, no extra press!
    assert ht._handle_key_event(0x0101, 0x70) is True  # WM_KEYUP consumed
    check(
        "WH_KEYBOARD_LL suppresses auto-repeats over 700ms hold and fires release once",
        len(events_ht) == 2 and events_ht[0] == "press" and events_ht[1][0] == "release" and events_ht[1][1] >= 650,
        str(events_ht),
    )
    # Ctrl+F1 must NOT be consumed when hotkey is plain F1
    v.HotkeyThread._current_mods = staticmethod(lambda: 0x2)
    check("Ctrl+F1 passed through to foreground app", ht._handle_key_event(0x0100, 0x70) is False)
    ht.stop()
    ht.join(timeout=2)

# 6b. Multi-hotkey routing: F1 vs Alt+F1 (Command Mode)
cmd_events = []
v.HotkeyThread._current_mods = staticmethod(lambda: 0x1)  # Alt held
ht2 = v.HotkeyThread(
    "f1",
    lambda: (cmd_events.append("dictate"), True)[1],
    on_release=lambda ms: cmd_events.append(("rel_dict", round(ms, 1))),
    ptt_enabled=True,
    extra_hotkeys=[{
        "spec": "alt+f1",
        "callback": lambda: (cmd_events.append("cmd"), True)[1],
        "on_release": lambda ms: cmd_events.append(("rel_cmd", round(ms, 1))),
    }],
)
ht2._init_bindings()
assert ht2._handle_key_event(0x0104, 0x70) is True  # WM_SYSKEYDOWN F1 with Alt held
time.sleep(0.05)
assert ht2._handle_key_event(0x0105, 0x70) is True  # WM_SYSKEYUP F1
check("Alt+F1 routes cleanly to Command Mode without triggering F1",
      len(cmd_events) == 2 and cmd_events[0] == "cmd" and cmd_events[1][0] == "rel_cmd", str(cmd_events))
v.HotkeyThread._current_mods = orig_mods

# 7. UI Pill + Copy Popup rendering across all states
ui = v.UI(app)
ui.s = 1.25
ui.w, ui.h = int(ui.W * ui.s), int(ui.H * ui.s)
for st in ("ready", "recording", "hands_free", "command", "busy", "done", "note", "loading"):
    frame = ui._render((st, "Too short" if st == "note" else ""), 1.0)
    assert len(frame[2]) == ui.w * ui.h * 4
pop_frame = ui._render_popup("أولا تجربة اختبار قائمة:\n1. التصميم\n2. البرمجة\n3. الاختبار", False)
assert len(pop_frame[2]) == pop_frame[0] * pop_frame[1] * 4
pop_done = ui._render_popup("Short test", True)
assert len(pop_done[2]) == pop_done[0] * pop_done[1] * 4
check("UI Pill & Copy Popup render cleanly in all states", True)

# 8. Live app process + optional interactive desktop checks
LOG = ROOT / "voice_typing.log"
u = ctypes.windll.user32
ctypes.windll.shcore.SetProcessDpiAwareness(2)
u.GetForegroundWindow.restype = ctypes.c_void_p


def log_text() -> str:
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""


def wait_for(pat: str, timeout: float = 35.0, after: int = 0):
    end = time.time() + timeout
    while time.time() < end:
        m = re.search(pat, log_text()[after:])
        if m:
            return m
        time.sleep(0.15)
    return None


def f1_hold(secs: float):
    u.keybd_event(0x70, 0x3B, 0, 0)
    time.sleep(secs)
    u.keybd_event(0x70, 0x3B, 2, 0)


def esc():
    u.keybd_event(0x1B, 0x01, 0, 0)
    time.sleep(0.05)
    u.keybd_event(0x1B, 0x01, 2, 0)


interactive_desktop = bool(u.GetForegroundWindow())
if interactive_desktop:
    out_txt = ROOT / "tests" / "native_result.txt"
    out_txt.unlink(missing_ok=True)
    form = subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests" / "target_form.ps1"),
         "-Out", str(out_txt), "-Seconds", "6"]
    )
    v.user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    pid = ctypes.c_ulong()
    editable_seen = False
    for _ in range(40):
        fg = v.user32.GetForegroundWindow()
        if fg:
            v.user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
            if pid.value == form.pid:
                editable_seen = wc.is_editable_focus(fg)
                break
        time.sleep(0.15)
    form.wait(timeout=15)
    check("is_editable_focus True on real WinForms TextBox", editable_seen)
else:
    print("SKIP editable WinForms check (desktop session has no active foreground window)")

LOG.unlink(missing_ok=True)
_pyw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
if not _pyw.exists():
    _cand = Path(sys.executable).with_name("pythonw.exe")
    _pyw = _cand if _cand.exists() else Path(sys.executable)
proc = subprocess.Popen(
    [str(_pyw), str(ROOT / "voice_typing.py")],
    cwd=ROOT,
    env=dict(os.environ, VT_DEBUG="1"),
)
try:
    check("live app ready", wait_for(r"ready: hold or press F1") is not None)
    check("pill shown at startup", wait_for(r"pill geometry ", timeout=8) is not None)
    if interactive_desktop:
        fg0 = u.GetForegroundWindow()
        mark = len(log_text())
        f1_hold(0.45)
        check("PTT hold starts recording", wait_for(r"recording started", 8, mark) is not None)
        check("PTT release stops recording automatically", wait_for(r"PTT release after", 8, mark) is not None)
        time.sleep(0.4)

        mark = len(log_text())
        f1_hold(0.06)
        check("quick tap enters hands-free", wait_for(r"hands-free mode", 8, mark) is not None)
        esc()
        check("Esc discards hands-free recording", wait_for(r"Esc: recording discarded", 6, mark) is not None)
        check("pill never stole foreground focus", u.GetForegroundWindow() == fg0)
    else:
        print("SKIP synthetic keybd_event PTT test (desktop session locked/inactive)")
finally:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)

print("ALL PASS" if ok_all else "SOME FAILED")
sys.exit(0 if ok_all else 1)
