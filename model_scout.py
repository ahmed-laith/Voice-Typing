"""Looks on Hugging Face for Arabic / Iraqi Whisper models, measures them on YOUR checked recordings and
switches the app to one only when it is clearly better. Also keeps faster-whisper / ctranslate2 current.

    .venv\\Scripts\\python model_scout.py                 # full run: new models + library updates
    .venv\\Scripts\\python model_scout.py --try REPO_ID   # measure one model (e.g. otozz/whisper-small-dialect_iraqi_seed42)
    .venv\\Scripts\\python model_scout.py --models-only / --libs-only
    .venv\\Scripts\\python model_scout.py --dry-run       # measure and report, change nothing
    .venv\\Scripts\\python model_scout.py --rollback      # go back to the model used before the last switch

Rules (agreed with Ahmed, 2026-11-12):
- a model is adopted only if it gets >= 2 points fewer words wrong than the model in use, on at least 25 checked
  recordings, and is not much slower (<= 1.5x the time per recording + 0.3 s).
- the old model is never deleted: config keeps "previous_model" and --rollback restores it.
- a library update is installed only 3+ days after its release, then tested; any failure puts the old version back.
- downloads that lose are removed from the staging folder (they were only fetched to be measured).
Converting a non-faster-whisper model needs .venv-tools (CPU torch + transformers; never CUDA torch here).
Report: scout_report.md (newest run on top). State: model_scout_state.json (models already tried).
"""
import argparse
import datetime as dt
import gc
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # the xet CDN failed here on 2026-11-12; plain HTTP works

import benchmark as b  # noqa: E402
import voice_typing as vt  # noqa: E402

ROOT = vt.APP_DIR
MODELS = ROOT / "models"
STAGE = MODELS / "_staging"
STATE = ROOT / "model_scout_state.json"
REPORT = ROOT / "scout_report.md"
TOOLS_PY = ROOT / ".venv-tools" / "Scripts" / "python.exe"
MIN_RECORDINGS = 25
MIN_GAIN = 0.02          # 2 points fewer words wrong
MAX_WEIGHTS_GB = 3.5     # bigger models do not fit a 4 GB laptop GPU next to everything else
SEARCHES = ["iraqi", "whisper arabic", "whisper-large-v3-turbo arabic", "faster-whisper arabic",
            "whisper arabic dialect", "ct2 arabic"]
LIBS = ["faster-whisper", "ctranslate2"]
LIB_MIN_AGE_DAYS = 3

lines: list[str] = []


def say(msg: str = ""):
    if sys.stdout:  # None when run by pythonw (the monthly scheduled task)
        print(msg, flush=True)
    lines.append(msg)


def notify(title: str, body: str):
    """A Windows notification, so a monthly change does not go unnoticed. Best effort only."""
    ps = ("[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null;"
          "$x=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1);"
          "$t=$x.GetElementsByTagName('text');"
          f"$t.Item(0).AppendChild($x.CreateTextNode('{title}'))>$null;"
          f"$t.Item(1).AppendChild($x.CreateTextNode('{body}'))>$null;"
          "$id='{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe';"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show("
          "[Windows.UI.Notifications.ToastNotification]::new($x))")
    try:
        subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                       capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"tried": {}}


def save_state(state: dict):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def folder_name(repo: str) -> str:
    return repo.replace("/", "__")


# ---------------------------------------------------------------- finding candidates
def find_candidates(state: dict, limit: int) -> list[dict]:
    from huggingface_hub import HfApi
    api, found = HfApi(), {}
    for q in SEARCHES:
        try:
            for m in api.list_models(search=q, sort="downloads", limit=30):
                tags = set(m.tags or [])
                if "whisper" not in m.id.lower() and "whisper" not in tags:
                    continue
                found.setdefault(m.id, m.downloads or 0)
        except Exception as e:
            say(f"- search '{q}' failed: {e}")
    picks = []
    for repo, downloads in sorted(found.items(), key=lambda x: -x[1]):
        done = state["tried"].get(repo, {})
        if ("verdict" in done or "skipped" in done) or "lora" in repo.lower() or "gguf" in repo.lower():
            continue
        info = describe(repo)
        if not info:
            continue
        if info["gb"] > MAX_WEIGHTS_GB or info["gb"] < 0.2:
            state["tried"][repo] = {"date": today(), "skipped": f"weights {info['gb']:.2f} GB"}
            continue
        picks.append(info | {"downloads": downloads})
        if len(picks) >= limit:
            break
    return picks


def describe(repo: str) -> dict | None:
    from huggingface_hub import HfApi
    try:
        i = HfApi().model_info(repo, files_metadata=True)
    except Exception:
        return None
    files = {s.rfilename: (s.size or 0) for s in i.siblings}
    if "model.bin" in files and "tokenizer.json" in files:
        kind, weights = "ct2", files["model.bin"]
    elif "model.safetensors" in files and "config.json" in files:
        kind, weights = "hf", files["model.safetensors"]
    else:
        return None
    lic = (i.card_data or {}).get("license") if i.card_data else None
    return {"repo": repo, "kind": kind, "gb": weights / 1e9, "license": lic or "not stated"}


# ---------------------------------------------------------------- download + convert
def fetch(info: dict) -> Path:
    from huggingface_hub import snapshot_download
    STAGE.mkdir(parents=True, exist_ok=True)
    raw = STAGE / (folder_name(info["repo"]) + "__src")
    patterns = ["*.json", "*.txt", "model.bin"] if info["kind"] == "ct2" else ["*.json", "*.txt", "model.safetensors"]
    for attempt in range(4):  # the connection here drops now and then; a rerun resumes the partial file
        try:
            snapshot_download(info["repo"], local_dir=str(raw), allow_patterns=patterns)
            break
        except Exception as e:
            if attempt == 3:
                raise
            say(f"  - download interrupted ({str(e)[:60]}), retrying in {30 * (attempt + 1)}s")
            time.sleep(30 * (attempt + 1))
    if info["kind"] == "ct2":
        return raw
    if not TOOLS_PY.exists():
        raise RuntimeError(".venv-tools is missing: it converts models (CPU torch + transformers)")
    out = STAGE / folder_name(info["repo"])
    if out.exists():
        shutil.rmtree(out)
    if not (raw / "tokenizer.json").exists():
        # many fine-tunes ship only the weights: the tokenizer is the base model's, unchanged by fine-tuning
        from huggingface_hub import hf_hub_download
        base = base_model(raw)
        for f in ("tokenizer.json", "preprocessor_config.json"):
            if not (raw / f).exists():
                shutil.copy(hf_hub_download(base, f), raw / f)
        say(f"  - tokenizer taken from {base}")
    copy = [f for f in ("tokenizer.json", "preprocessor_config.json") if (raw / f).exists()]
    conv = TOOLS_PY.parent / "ct2-transformers-converter.exe"
    subprocess.run([str(conv), "--model", str(raw), "--output_dir", str(out), "--quantization", "float16",
                    "--copy_files", *copy], check=True, capture_output=True, text=True)
    shutil.rmtree(raw, ignore_errors=True)
    return out


def base_model(raw: Path) -> str:
    """The OpenAI Whisper a fine-tune started from, read from its size (the tokenizer comes from there)."""
    c = json.loads((raw / "config.json").read_text(encoding="utf-8"))
    name = str(c.get("_name_or_path", ""))
    if name.startswith("openai/whisper-"):
        return name
    d, mels, dec = c.get("d_model"), c.get("num_mel_bins", 80), c.get("decoder_layers")
    if d == 1280:
        if mels == 128:
            return "openai/whisper-large-v3-turbo" if dec == 4 else "openai/whisper-large-v3"
        return "openai/whisper-large-v2"
    return {384: "openai/whisper-tiny", 512: "openai/whisper-base", 768: "openai/whisper-small",
            1024: "openai/whisper-medium"}.get(d, "openai/whisper-small")


# ---------------------------------------------------------------- measuring
def measure(app, model_dir_or_name: str, samples, prompts=("iraqi", "terms")) -> dict:
    """Best of the prompt styles: a new model may like a different hint than turbo does."""
    app.model = None
    gc.collect()
    app.cfg["model"] = model_dir_or_name
    app.ensure_model()
    best = None
    for prompt in prompts:
        app.cfg["arabic_prompt"] = prompt
        we = wn = ce = cn = 0
        t_total, rows = 0.0, []
        for sid, meta, audio in samples:
            t0 = time.time()
            hyp = app.transcribe(audio, meta.get("lang", "ar"))
            t_total += time.time() - t0
            a, bb, c, d = b.counts(meta["text"], hyp)
            we, wn, ce, cn = we + a, wn + bb, ce + c, cn + d
            rows.append({"id": sid, "ref": meta["text"], "hyp": hyp})
        res = {"prompt": prompt, "wer": we / max(1, wn), "cer": ce / max(1, cn),
               "took": t_total / max(1, len(samples)), "rows": rows}
        if best is None or res["wer"] < best["wer"]:
            best = res
    app.model = None
    gc.collect()
    return best


def load_samples():
    import maintenance_check as m
    return m.load_samples()


# ---------------------------------------------------------------- the model part
def run_models(args, state) -> None:
    samples = load_samples()
    say(f"## Models ({len(samples)} checked recordings)")
    if len(samples) < MIN_RECORDINGS:
        say(f"- only {len(samples)} checked recordings, {MIN_RECORDINGS} needed: nothing measured. "
            "Correct more dictations in review_dictations.bat.")
        return
    if args.try_repo:
        cands = [describe(r) for r in args.try_repo]
        cands = [c for c in cands if c]
    else:
        cands = find_candidates(state, args.limit)
    save_state(state)
    if not cands:
        say("- no new candidate models on Hugging Face")
        return
    app = vt.App()
    app.cfg["llm_cleanup"] = False  # measure the recognizer, never spend API calls here
    current = app.cfg["model"]
    cur = measure(app, current, samples)
    say(f"- in use: **{current}** ({cur['prompt']} hint): {cur['wer']:.1%} words wrong, "
        f"{cur['cer']:.1%} letters, {cur['took']:.2f}s per recording")
    winner = None
    for info in cands:
        repo = info["repo"]
        say(f"- trying **{repo}** ({info['gb']:.2f} GB, licence {info['license']})")
        try:
            folder = fetch(info)
            res = measure(app, str(folder), samples)
        except Exception as e:
            say(f"  - failed: {str(e).strip()[:200]}")
            state["tried"][repo] = {"date": today(), "failed": str(e)[:200]}
            save_state(state)
            continue
        gain = cur["wer"] - res["wer"]
        fast_enough = res["took"] <= cur["took"] * 1.5 + 0.3
        verdict = "better" if gain >= MIN_GAIN and fast_enough else "not better"
        say(f"  - {res['wer']:.1%} words wrong ({gain * 100:+.1f} points vs in use), {res['cer']:.1%} letters, "
            f"{res['took']:.2f}s, {res['prompt']} hint: {verdict}")
        state["tried"][repo] = {"date": today(), "wer": round(res["wer"], 4), "cur_wer": round(cur["wer"], 4),
                                "took": round(res["took"], 2), "verdict": verdict}
        save_state(state)
        if verdict == "better" and (winner is None or res["wer"] < winner[1]["wer"]):
            if winner:
                shutil.rmtree(winner[2], ignore_errors=True)
            winner = (info, res, folder)
        else:
            shutil.rmtree(folder, ignore_errors=True)
    if winner and not args.dry_run:
        adopt(winner, current)
    elif winner:
        say(f"- dry run: would switch to {winner[0]['repo']}")
    shutil.rmtree(STAGE, ignore_errors=True) if STAGE.exists() and not any(STAGE.iterdir()) else None


def adopt(winner, current):
    info, res, folder = winner
    target = MODELS / folder_name(info["repo"])
    if target.exists():
        shutil.rmtree(target)
    shutil.move(str(folder), str(target))
    cfg = json.loads(vt.CONFIG_PATH.read_text(encoding="utf-8-sig"))
    shutil.copy2(vt.CONFIG_PATH, ROOT / "config.before_scout.json")
    cfg["previous_model"] = current
    cfg["previous_arabic_prompt"] = cfg.get("arabic_prompt", "iraqi")
    cfg["model"] = target.name
    cfg["arabic_prompt"] = res["prompt"]
    vt.CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    say(f"- **switched to {info['repo']}** (folder models/{target.name}). Takes effect when Voice Typing next "
        f"starts. Undo: `.venv\\Scripts\\python model_scout.py --rollback`")


def rollback():
    cfg = json.loads(vt.CONFIG_PATH.read_text(encoding="utf-8-sig"))
    prev = cfg.get("previous_model")
    if not prev:
        sys.exit("nothing to roll back to")
    cfg["model"], cfg["previous_model"] = prev, cfg["model"]
    cfg["arabic_prompt"] = cfg.get("previous_arabic_prompt", "iraqi")
    vt.CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"back to {prev}; takes effect when Voice Typing next starts")


# ---------------------------------------------------------------- the library part
def run_libs(args) -> None:
    say("## Libraries")
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    out = subprocess.run([py, "-m", "pip", "list", "--outdated", "--format=json"], capture_output=True, text=True)
    try:
        outdated = {p["name"].lower(): p for p in json.loads(out.stdout or "[]")}
    except json.JSONDecodeError:
        say("- could not read pip's list")
        return
    todo = []
    for lib in LIBS:
        p = outdated.get(lib)
        if not p:
            say(f"- {lib}: up to date")
            continue
        age = release_age_days(lib, p["latest_version"])
        if age is not None and age < LIB_MIN_AGE_DAYS:
            say(f"- {lib} {p['latest_version']}: released {age} days ago, waiting until it is {LIB_MIN_AGE_DAYS} days old")
            continue
        todo.append((lib, p["version"], p["latest_version"]))
    if not todo:
        return
    if args.dry_run:
        for lib, old, new in todo:
            say(f"- dry run: would update {lib} {old} -> {new}")
        return
    samples = load_samples()[:8]  # a quick accuracy check, same recordings before and after
    before = quick_wer(samples)
    for lib, old, new in todo:
        r = subprocess.run([py, "-m", "pip", "install", "-q", f"{lib}=={new}"], capture_output=True, text=True)
        ok = r.returncode == 0 and tests_pass()
        after = quick_wer(samples) if ok else None
        if ok and after is not None and before is not None and after > before + 0.01:
            ok = False
        if ok:
            say(f"- {lib}: {old} -> {new}, tests pass" + (f", accuracy {before:.1%} -> {after:.1%}" if before is not None else ""))
            before = after
        else:
            subprocess.run([py, "-m", "pip", "install", "-q", f"{lib}=={old}"], capture_output=True, text=True)
            say(f"- {lib} {new}: failed a test or got less accurate, **back to {old}**")


def release_age_days(lib: str, version: str):
    import urllib.request
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{lib}/{version}/json", timeout=20) as r:
            info = json.load(r)
        t = min(f["upload_time_iso_8601"] for f in info["urls"])
        return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(t.replace("Z", "+00:00"))).days
    except Exception:
        return None


def tests_pass() -> bool:
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    for t in ("import_check.py", "rules_test.py", "punct_attach_test.py"):
        r = subprocess.run([py, str(ROOT / "tests" / t)], capture_output=True, text=True, cwd=ROOT, timeout=300)
        if r.returncode != 0 or "FAIL" in r.stdout:
            return False
    return True


def quick_wer(samples):
    """Accuracy of the model in use on a few recordings, measured in a fresh process (new library versions)."""
    if not samples:
        return None
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    code = ("import model_scout as s, voice_typing as vt;"
            "a=vt.App();a.cfg['llm_cleanup']=False;smp=s.load_samples()[:8];"
            "print(s.measure(a,a.cfg['model'],smp,prompts=(a.cfg['arabic_prompt'],))['wer'])")
    r = subprocess.run([py, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=900)
    try:
        return float(r.stdout.strip().splitlines()[-1])
    except Exception:
        return None


# ----------------------------------------------------------------
def today() -> str:
    return dt.date.today().isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--try", dest="try_repo", nargs="+", help="measure these Hugging Face models")
    ap.add_argument("--limit", type=int, default=3, help="new models to try per run")
    ap.add_argument("--models-only", action="store_true")
    ap.add_argument("--libs-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--notify", action="store_true", help="show a Windows notification at the end (monthly task)")
    args = ap.parse_args()
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    vt.setup_logging()
    if args.rollback:
        return rollback()
    say(f"# Model scout {dt.datetime.now():%Y-%m-%d %H:%M}" + (" (dry run)" if args.dry_run else ""))
    state = load_state()
    if not args.libs_only:
        run_models(args, state)
    if not args.models_only:
        run_libs(args)
    old = REPORT.read_text(encoding="utf-8") if REPORT.exists() else ""
    REPORT.write_text("\n".join(lines) + "\n\n" + old, encoding="utf-8")
    changed = [l for l in lines if "switched to" in l or "->" in l and "tests pass" in l or "back to" in l]
    if args.notify:
        notify("Voice Typing", "تغيّر شي: افتح scout_report.md" if changed else "الفحص الشهري خلص، ماكو أحسن من الحالي")


if __name__ == "__main__":
    main()
