"""Scores model + setting combinations on your own recordings (samples/, made with recorder.py).

For every recording it knows the exact text you said, so it can count how many words (WER) and
letters (CER) each combination gets wrong. Spelling variants that don't change meaning (hamza forms,
ة/ه, ى/ي, diacritics, punctuation) are not counted as mistakes.

    .venv\\Scripts\\python benchmark.py                 all combinations whose model is downloaded
    .venv\\Scripts\\python benchmark.py --samples DIR   another samples folder
"""
from __future__ import annotations

import argparse
import gc
import json
import re
import sys
import time
from pathlib import Path

import voice_typing as vt

COMBOS = [  # (label, model, arabic_prompt)
    ("turbo", "large-v3-turbo", "terms"),
    ("turbo + Iraqi hint", "large-v3-turbo", "iraqi"),
    ("large-v3", "large-v3", "terms"),
    ("large-v3 + Iraqi hint", "large-v3", "iraqi"),
]

_DIACRITICS = re.compile(r"[ً-ْٰـ]")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_ARTICLE_ONLY = {"ال", "بال", "وال", "لل", "فال", "كال"}  # "الـ" left alone in front of an English word


def normalize(text: str) -> str:
    t = _DIACRITICS.sub("", text)
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    t = _PUNCT.sub(" ", t.lower()).replace("_", " ")
    return " ".join(w for w in t.split() if w not in _ARTICLE_ONLY)


def edit_distance(a: list, b: list) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def counts(ref: str, hyp: str) -> tuple[int, int, int, int]:
    """(word errors, reference words, letter errors, reference letters)"""
    r, h = normalize(ref), normalize(hyp)
    rc, hc = r.replace(" ", ""), h.replace(" ", "")  # letters only: "شكو ماكو" vs "شكوماكو" costs nothing here
    return edit_distance(r.split(), h.split()), len(r.split()), edit_distance(list(rc), list(hc)), len(rc)


def scores(ref: str, hyp: str) -> tuple[float, float]:
    we, wn, ce, cn = counts(ref, hyp)
    return we / max(1, wn), ce / max(1, cn)


def model_available(name: str) -> bool:
    local = vt.APP_DIR / "models" / name
    return (local / "model.bin").exists() and (local / "tokenizer.json").exists() and _complete(local)


def _complete(folder: Path) -> bool:
    """A model.bin that is still downloading keeps growing; treat it as ready once it has been still for a minute."""
    st = (folder / "model.bin").stat()
    return st.st_size > 1_000_000_000 and time.time() - st.st_mtime > 60


SWEEP = [  # (label, config overrides) on top of the base model, one change at a time
    ("baseline (as installed)", {}),
    ("repetition penalty off (1.0)", {"repetition_penalty": 1.0}),
    ("beam 1 (greedy)", {"beam_size": 1}),
    ("beam 10", {"beam_size": 10}),
    ("remember previous text", {"condition_on_previous_text": True}),
    ("shorter pause split (300ms)", {"vad_min_silence_ms": 300}),
    ("no temperature retries", {"temperature_fallback": False}),
    ("no prompt at all", {"arabic_prompt": "none"}),
    ("Iraqi words as hotwords", {"arabic_prompt": "iraqi", "prompt_mode": "hotwords"}),
    ("terms as hotwords", {"prompt_mode": "hotwords"}),
]


def sweep(samples, model_name, out):
    """Same model, one decoding setting changed at a time."""
    app = vt.App()
    app.cfg["llm_cleanup"] = False  # measuring the recognizer itself; never spend API calls here
    app.cfg["model"] = model_name
    app.ensure_model()
    base_cfg = dict(app.cfg)
    results = {}
    for label, over in SWEEP:
        app.cfg.clear()
        app.cfg.update(base_cfg)
        app.cfg.update(over)
        rows, t_total = [], 0.0
        for sid, meta, audio in samples:
            t0 = time.time()
            hyp = app.transcribe(audio, meta.get("lang", "ar"))
            t_total += time.time() - t0
            we, wn, ce, cn = counts(meta["text"], hyp)
            rows.append({"id": sid, "ref": meta["text"], "hyp": hyp, "word_errors": we, "words": wn,
                         "letter_errors": ce, "letters": cn})
        res = summarize(rows, t_total)
        results[label] = {"overrides": over, "summary": res, "rows": rows}
        print(f"{label:34} words wrong {res['wer']:6.1%}  letters wrong {res['cer']:6.1%}  "
              f"per-sentence avg {res['macro_wer']:6.1%}  {res['avg_took']:.2f}s", flush=True)
    Path(out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


def summarize(rows, t_total):
    n = len(rows)
    scored = [r for r in rows if r["words"]]
    return {
        # weighted by length: a 3-minute recording counts for more than a 2-second one
        "wer": sum(r["word_errors"] for r in rows) / max(1, sum(r["words"] for r in rows)),
        "cer": sum(r["letter_errors"] for r in rows) / max(1, sum(r["letters"] for r in rows)),
        # every recording counts the same, so short everyday dictations are not drowned by the long one
        "macro_wer": sum(r["word_errors"] / r["words"] for r in scored) / max(1, len(scored)),
        "avg_took": t_total / max(1, n),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", default=str(vt.APP_DIR / "samples"))
    ap.add_argument("--out", default=str(vt.APP_DIR / "benchmark_results.json"))
    ap.add_argument("--sweep", action="store_true", help="vary one decoding setting at a time (turbo model)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    vt.setup_logging()

    folder = Path(args.samples)
    samples = []
    if (folder / "manifest.json").exists():  # sentences read aloud with recorder.py
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        samples += [(k, v, vt.read_wav(folder / v["file"])) for k, v in sorted(manifest.items())]
    auto = folder / "auto"
    if (auto / "manifest.json").exists():  # real dictations, once their right text has been filled in
        manifest = json.loads((auto / "manifest.json").read_text(encoding="utf-8"))
        samples += [(f"auto/{k}", v, vt.read_wav(auto / v["file"])) for k, v in sorted(manifest.items()) if v.get("text")]
    if not samples:
        sys.exit("no recordings with known text yet: run record_samples.bat first")
    print(f"{len(samples)} recordings, {sum(v['secs'] for _, v, _ in samples):.0f}s of speech\n")
    if args.sweep:
        return sweep(samples, "large-v3-turbo", args.out.replace(".json", "_sweep.json"))

    app = vt.App()
    results, loaded = {}, None
    for label, model, prompt_style in COMBOS:
        if not model_available(model):
            print(f"skip  {label:24} (model {model} not downloaded yet)")
            continue
        if loaded != model:
            app.model = None
            gc.collect()
            app.cfg["model"] = model
            app.ensure_model()
            loaded = model
        app.cfg["arabic_prompt"] = prompt_style
        rows, t_total = [], 0.0
        for sid, meta, audio in samples:
            t0 = time.time()
            hyp = app.transcribe(audio, meta.get("lang", "ar"))
            took = time.time() - t0
            t_total += took
            we, wn, ce, cn = counts(meta["text"], hyp)
            rows.append({"id": sid, "ref": meta["text"], "hyp": hyp, "wer": round(we / max(1, wn), 3),
                         "cer": round(ce / max(1, cn), 3), "words": wn, "word_errors": we, "letters": cn,
                         "letter_errors": ce, "took": round(took, 2), "secs": meta["secs"]})
        n = len(rows)
        # weighted by length: a 3-minute recording counts for more than a 2-second one
        summary = {"wer": sum(r["word_errors"] for r in rows) / max(1, sum(r["words"] for r in rows)),
                   "cer": sum(r["letter_errors"] for r in rows) / max(1, sum(r["letters"] for r in rows)),
                   "perfect": sum(r["wer"] == 0 for r in rows), "avg_took": t_total / n}
        results[label] = {"model": model, "arabic_prompt": prompt_style, "summary": summary, "rows": rows}
        print(f"done  {label:24} words wrong {summary['wer']:6.1%}   letters wrong {summary['cer']:6.1%}   "
              f"perfect {summary['perfect']}/{n}   {summary['avg_took']:.2f}s per sentence")

    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    if results:
        best = min(results, key=lambda k: results[k]["summary"]["wer"])
        print(f"\nbest: {best}\n\nsentences it still gets wrong:")
        for r in results[best]["rows"]:
            if r["wer"] > 0:
                print(f"  [{r['id']}] said : {r['ref']}\n         wrote: {r['hyp']}\n")
    print(f"full results: {args.out}")


if __name__ == "__main__":
    main()
