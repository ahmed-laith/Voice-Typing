"""Contextual AI learning for Voice Typing: captures full-sentence edit context,
distinguishes context-sensitive letter/word fixes from rigid rules, maintains a concise
personal style profile (style_profile.md), and retrieves relevant examples at inference time.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import time
from pathlib import Path

log = logging.getLogger("voice_typing")

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
CONTEXT_MEMORY_PATH = DATA_DIR / "context_memory.jsonl"
STYLE_PROFILE_PATH = DATA_DIR / "style_profile.md"

AR_CHAR = r"[\u0600-\u06FF]"
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
MAX_MEMORY_LINES = 500
MAX_PROFILE_CHARS = 1600


def norm_cmp(text: str) -> str:
    """Normalize Arabic/Latin text lightly for overlap and similarity checks."""
    t = _DIACRITICS.sub("", text or "")
    t = re.sub("[إأآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه")
    t = _PUNCT_RE.sub(" ", t.lower())
    return " ".join(t.split())


def merge_live_final(prev: str, nxt: str) -> str:
    """Merge a new inputTranscription event into accumulated text without duplicating
    cumulative session prefixes emitted by gemini-3.5-transcribe-live across pauses.
    """
    prev = (prev or "").strip()
    nxt = (nxt or "").strip()
    if not prev:
        return nxt
    if not nxt:
        return prev

    pw = norm_cmp(prev).split()
    nw = norm_cmp(nxt).split()
    if not pw:
        return nxt
    if not nw:
        return prev

    # Case 1: nxt is a cumulative transcript covering prev (with minor punctuation/hamza revisions)
    if len(nw) >= len(pw):
        prefix_ratio = difflib.SequenceMatcher(None, pw, nw[:len(pw)]).ratio()
        if nw[:len(pw)] == pw or prefix_ratio >= 0.72:
            return nxt
        if len(pw) >= 4 and difflib.SequenceMatcher(None, pw[:-1], nw[:len(pw) - 1]).ratio() >= 0.75:
            return nxt

    # Case 2: nxt is a shorter duplicate/partial rollback of prev
    if len(nw) < len(pw):
        if difflib.SequenceMatcher(None, nw, pw[:len(nw)]).ratio() >= 0.85:
            return prev

    # Case 3: incremental delta clause — trim any word overlap at boundary
    raw_nxt_words = nxt.split()
    max_ov = min(6, len(pw), len(nw))
    for k in range(max_ov, 0, -1):
        if pw[-k:] == nw[:k]:
            tail = " ".join(raw_nxt_words[k:]).strip()
            return f"{prev} {tail}".strip() if tail else prev
    return f"{prev} {nxt}"


def _clean_tok(tok: str) -> str:
    return tok.strip(" \t\r\n.,،؛:?!؟\"'()[]{}«»")


def extract_context_edits(before: str, after: str) -> list[dict]:
    """Extract word/phrase edits including single-letter Arabic fixes and context neighbors."""
    bw = [_clean_tok(w) for w in (before or "").split()]
    aw = [_clean_tok(w) for w in (after or "").split()]
    bw = [w for w in bw if w]
    aw = [w for w in aw if w]
    if not bw or not aw:
        return []

    sm = difflib.SequenceMatcher(None, bw, aw)
    edits: list[dict] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "replace":
            continue
        if (i2 - i1) > 4 or (j2 - j1) > 4:
            continue
        wrong = " ".join(bw[i1:i2]).strip()
        right = " ".join(aw[j1:j2]).strip()
        if not wrong or not right or wrong == right:
            continue
        edits.append({
            "wrong": wrong,
            "right": right,
            "prev": aw[j1 - 1] if j1 > 0 else "",
            "next": aw[j2] if j2 < len(aw) else "",
        })
    return edits


def is_context_sensitive_edit(wrong: str, right: str) -> bool:
    """Return True when an edit depends on context (short words, single-letter Arabic confusions)
    so it stays in contextual AI memory rather than becoming a blind global rule in corrections.txt.
    """
    w, r = wrong.strip(), right.strip()
    if len(w) <= 3 or len(r) <= 3:
        return True
    w_has_ar = bool(re.search(AR_CHAR, w))
    r_has_ar = bool(re.search(AR_CHAR, r))
    w_has_lat = bool(re.search(r"[A-Za-z]", w))
    r_has_lat = bool(re.search(r"[A-Za-z]", r))
    # Cross-script Arabic -> Latin brand/term is generally safe as an explicit rule
    if w_has_ar and r_has_lat and not r_has_ar:
        return False
    # Arabic -> Arabic words with high character similarity are often context-sensitive
    if w_has_ar and r_has_ar:
        sim = difflib.SequenceMatcher(None, norm_cmp(w), norm_cmp(r)).ratio()
        if sim >= 0.62 or " " in w or " " in r:
            return True
    return False


def load_context_memory(mem_path: Path = CONTEXT_MEMORY_PATH) -> list[dict]:
    if not mem_path.exists():
        return []
    rows: list[dict] = []
    try:
        for line in mem_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    except OSError:
        return []
    return rows


def record_context_edit(
    before: str,
    after: str,
    app_name: str = "",
    mem_path: Path = CONTEXT_MEMORY_PATH,
) -> dict | None:
    """Persist a full-sentence contextual edit pair to context_memory.jsonl."""
    b = (before or "").strip()
    a = (after or "").strip()
    if not b or not a or b == a or len(b) > 650 or len(a) > 650:
        return None
    edits = extract_context_edits(b, a)
    if not edits:
        return None

    existing = load_context_memory(mem_path)
    for prev in existing[-10:]:
        if prev.get("before") == b and prev.get("after") == a:
            return None

    entry = {
        "t": time.strftime("%Y-%m-%d %H:%M:%S"),
        "app": app_name or "",
        "before": b,
        "after": a,
        "edits": edits,
    }
    mem_path.parent.mkdir(parents=True, exist_ok=True)
    if len(existing) >= MAX_MEMORY_LINES:
        kept = existing[-(MAX_MEMORY_LINES - 1):] + [entry]
        tmp = mem_path.with_suffix(".tmp")
        tmp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in kept) + "\n", encoding="utf-8")
        tmp.replace(mem_path)
    else:
        with mem_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def retrieve_context_examples(
    text: str,
    app_name: str = "",
    limit: int = 4,
    mem_path: Path = CONTEXT_MEMORY_PATH,
) -> list[dict]:
    """Retrieve the most relevant historical edit examples for the current sentence and app."""
    rows = load_context_memory(mem_path)
    if not rows or not text:
        return []
    norm_t = norm_cmp(text)
    t_words = set(norm_t.split())
    scored: list[tuple[int, int, dict]] = []
    for idx, row in enumerate(rows):
        score = 0
        for ed in row.get("edits", []):
            w_n = norm_cmp(ed.get("wrong", ""))
            r_n = norm_cmp(ed.get("right", ""))
            if w_n and (w_n in t_words or (len(w_n) >= 4 and w_n in norm_t)):
                score += 6
            elif r_n and r_n in t_words:
                score += 3
        if app_name and row.get("app", "").lower() == app_name.lower():
            score += 2
        b_words = set(norm_cmp(row.get("before", "")).split())
        score += min(3, len(t_words & b_words))
        if score >= 5:
            scored.append((score, idx, row))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [item[2] for item in scored[:limit]]


def has_confusable_word(text: str, mem_path: Path = CONTEXT_MEMORY_PATH) -> bool:
    """True if text contains any previously corrected wrong token from context memory."""
    return bool(retrieve_context_examples(text, limit=1, mem_path=mem_path))


def load_style_profile(profile_path: Path = STYLE_PROFILE_PATH, max_chars: int = MAX_PROFILE_CHARS) -> str:
    if not profile_path.exists():
        return ""
    try:
        txt = profile_path.read_text(encoding="utf-8").strip()
        return txt[:max_chars]
    except OSError:
        return ""


def format_context_hint_block(
    text: str,
    app_name: str = "",
    profile_path: Path = STYLE_PROFILE_PATH,
    mem_path: Path = CONTEXT_MEMORY_PATH,
) -> str:
    """Build compact personal style + contextual edit examples block for LLM cleanup prompts."""
    parts: list[str] = []
    prof = load_style_profile(profile_path, max_chars=900)
    if prof:
        parts.append(f"<user_style_profile>\n{prof}\n</user_style_profile>")
    examples = retrieve_context_examples(text, app_name=app_name, limit=4, mem_path=mem_path)
    if examples:
        lines = []
        for ex in examples:
            lines.append(f"- قبل: {ex['before']}\n  بعد: {ex['after']}")
        parts.append("<contextual_edit_examples>\n" + "\n".join(lines) + "\n</contextual_edit_examples>")
    return "\n".join(parts)


def build_live_system_instruction(
    terms: list[str],
    profile_path: Path = STYLE_PROFILE_PATH,
    mem_path: Path = CONTEXT_MEMORY_PATH,
) -> str:
    """Build concise systemInstruction for gemini-3.5-transcribe-live combining dialect, terms, and style profile."""
    prof = load_style_profile(profile_path, max_chars=900)
    rows = load_context_memory(mem_path)[-8:]
    recent_hints: list[str] = []
    for row in rows:
        for ed in row.get("edits", [])[:2]:
            pair = f"{ed.get('wrong', '')} -> {ed.get('right', '')}"
            if pair not in recent_hints:
                recent_hints.append(pair)
    parts = [
        "المتحدث مبرمج ومصمم عراقي يمزج اللهجة العراقية الطبيعية أو العربية المبسطة بمصطلحات إنجليزية بحروفها اللاتينية.",
        "حافظ على اللهجة العراقية كما ينطقها المتحدث ولا تحولها إلى فصحى متكلفة، واحذف التلعثم والتصحيح الذاتي.",
    ]
    if terms:
        parts.append("مصطلحات معتمدة: " + ", ".join(terms[:35]) + ".")
    if prof:
        parts.append("بصمة أسلوب المتحدث:\n" + prof)
    if recent_hints:
        parts.append("تعديلات سياقية سابقة للمتحدث (طبقها فقط عندما يقتضي السياق): " + " | ".join(recent_hints[:10]))
    return "\n".join(parts)


def _sample_history_lines(history_path: Path, max_lines: int = 180) -> list[str]:
    if not history_path.exists():
        return []
    seen: set[str] = set()
    picked: list[str] = []
    try:
        raw_lines = history_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in reversed(raw_lines):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        txt = (row.get("text") or "").strip()
        if len(txt.split()) < 3 or len(txt) > 320:
            continue
        key = norm_cmp(txt)
        if key in seen:
            continue
        seen.add(key)
        picked.append(txt)
        if len(picked) >= max_lines:
            break
    picked.reverse()
    return picked


def build_style_profile(
    history_path: Path,
    mem_path: Path = CONTEXT_MEMORY_PATH,
    vocab_path: Path = APP_DIR / "vocabulary.txt",
    api_key: str | None = None,
    model: str = "gemini-flash-lite-latest",
    profile_path: Path = STYLE_PROFILE_PATH,
) -> str:
    """Analyze user's real history and contextual edits with Gemini to build/update style_profile.md."""
    samples = _sample_history_lines(history_path, max_lines=160)
    edits = load_context_memory(mem_path)[-40:]
    vocab: list[str] = []
    if vocab_path.exists():
        vocab = [l.strip() for l in vocab_path.read_text(encoding="utf-8-sig").splitlines()
                 if l.strip() and not l.startswith("#")][:40]

    if not api_key:
        return _build_local_fallback_profile(samples, edits, vocab, profile_path)

    import httpx

    edits_txt = "\n".join(f"- [{e.get('app') or '-'}] {e['before']}  ==>  {e['after']}" for e in edits) or "لا توجد تعديلات بعد."
    hist_txt = "\n".join(f"- {s}" for s in samples[-100:]) or "لا يوجد سجل بعد."
    vocab_txt = ", ".join(vocab) or "none"

    prompt = (
        "أنت محلل لغوي ذكي تبني ملف بصمة أسلوب شخصية لمتحدث عراقي يستخدم تطبيق إملاء صوتي.\n"
        "حلّل عينات إملائه الحقيقية وتعديلاته اليدوية التالية واستخلص دليلاً مضغوطاً وعملياً (لا يتجاوز 1200 حرف) يساعد محرك الإملاء على فهم:\n"
        "1. مفرداته العراقية المعتادة وطريقة كتابتها (مثل هسه، شلون، چاي، أحچي، تضبيط، شكوماكو...).\n"
        "2. أخطاء السمع الحرفية والسياقية التي تقع في نطقه (مثل تبديل حرف واحد أو كلمة تتغير حسب السياق مثل عندنا/عدنا، النسخة/النسبة، ملفات/فائلات) وكيف يُحسم كل منها من السياق.\n"
        "3. أسلوبه في خلط المصطلحات التقنية الإنجليزية باللاتينية مع الجملة العربية وعلامات الترقيم.\n"
        "اكتب الدليل بالعربية الفصحى المبسطة في نقاط قصيرة جداً بدون مقدمات أو حشو.\n\n"
        f"المصطلحات المعتمدة:\n{vocab_txt}\n\n"
        f"تعديلات المتحدث السياقية:\n{edits_txt}\n\n"
        f"عينات من إملائه الفعلي:\n{hist_txt}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900},
    }
    try:
        resp = httpx.post(url, params={"key": api_key}, json=payload, timeout=20.0)
        if resp.status_code == 200:
            cands = resp.json().get("candidates", [])
            parts = cands[0].get("content", {}).get("parts", []) if cands else []
            out = "".join(p.get("text", "") for p in parts if "text" in p).strip()
            if out:
                out = out[:MAX_PROFILE_CHARS]
                profile_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = profile_path.with_suffix(".tmp")
                tmp.write_text(out + "\n", encoding="utf-8")
                tmp.replace(profile_path)
                log.info("updated style_profile.md (%d chars)", len(out))
                return out
    except Exception as e:
        log.warning("style_profile Gemini build fallback (%s: %s)", type(e).__name__, str(e)[:100])

    return _build_local_fallback_profile(samples, edits, vocab, profile_path)


def _build_local_fallback_profile(
    samples: list[str],
    edits: list[dict],
    vocab: list[str],
    profile_path: Path,
) -> str:
    lines = [
        "# بصمة أسلوب المتحدث (ملخص محلي)",
        "- اللهجة: عراقية طبيعية ممزوجة بمصطلحات تقنية إنجليزية تكتب باللاتينية.",
    ]
    if vocab:
        lines.append("- مصطلحات مفضلة: " + ", ".join(vocab[:20]))
    if edits:
        pairs = []
        for e in edits[-10:]:
            for ed in e.get("edits", [])[:2]:
                pairs.append(f"{ed['wrong']} -> {ed['right']}")
        if pairs:
            lines.append("- تصحيحات سياقية متكررة: " + " | ".join(pairs[:10]))
    if samples:
        lines.append(f"- حجم العينة المحللة: {len(samples)} جملة فعلية.")
    out = "\n".join(lines)[:MAX_PROFILE_CHARS]
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = profile_path.with_suffix(".tmp")
    tmp.write_text(out + "\n", encoding="utf-8")
    tmp.replace(profile_path)
    return out
