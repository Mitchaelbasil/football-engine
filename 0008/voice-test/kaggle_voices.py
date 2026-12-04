"""0008 narrator blind test: Qwen3-TTS + VoxCPM2 voice design on Kaggle's free GPU.

  source 0004/pipeline/kaggle_auth.sh
  python 0008/voice-test/kaggle_voices.py --out /tmp/raw

Writes <out>/qwen.wav, <out>/voxcpm.wav, the design candidates and summary.json (Whisper matches per take).
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SLUG = "fe-0008-voices"


def _k(*args, check=True) -> str:
    r = subprocess.run(["kaggle", *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"kaggle {' '.join(args[:2])} failed: {(r.stderr or r.stdout)[-800:]}")
    return (r.stdout or "") + (r.stderr or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("/tmp/raw"))
    ap.add_argument("--timeout-min", type=int, default=170)
    ap.add_argument("--long", action="store_true", help="VoxCPM2 long-form test with the locked narrator reference")
    ap.add_argument("--script", type=Path, default=None, help="--long: script JSON (default long_script.json)")
    ap.add_argument("--slug", default="long", help="--long: Kaggle kernel suffix (one per pipeline, so runs never collide)")
    ap.add_argument("--cast", action="store_true", help="VoxCPM2 casting: one sample per voice description in cast.json")
    a = ap.parse_args()
    user = os.environ.get("KAGGLE_USER", "mitchaelbasil")
    work = Path(tempfile.mkdtemp(prefix="kv_"))
    if a.cast:
        kid = f"{user}/{SLUG}-cast"
        cfg = json.loads((HERE / "cast.json").read_text())
        code = (HERE / "kernel_cast.py").read_text().replace("__CFG__", json.dumps(cfg))
        want = tuple(f"cast_{v['id']}.wav" for v in cfg["voices"])
    elif a.long:
        # the kernel downloads the reference itself (a big embedded file makes Kaggle reject the push)
        kid = f"{user}/{SLUG}-{a.slug}"
        cfg = json.loads((a.script or (HERE / "long_script.json")).read_text())
        repo, sha = os.environ.get("GITHUB_REPOSITORY", "Mitchaelbasil/football-engine"), os.environ.get("GITHUB_SHA", "main")
        raw = f"https://raw.githubusercontent.com/{repo}/{sha}/0008/voice"
        refs = {"narrator": f"{raw}/{cfg.get('narrator_ref', 'narrator_ref.flac')}"}  # a script can swap the voice (e.g. taunt_ref.flac)
        if cfg.get("hype_lines"):
            refs["hype"] = f"{raw}/hype_ref.flac"
        code = (HERE / "kernel_long.py").read_text().replace("__CFG__", json.dumps(cfg)).replace("__REFS__", json.dumps(refs))
        want = ("voxcpm_long.wav",)
    else:
        kid = f"{user}/{SLUG}"
        cfg = json.loads((HERE / "script.json").read_text())
        code = (HERE / "kernel_voices.py").read_text().replace("__CFG__", json.dumps(cfg))
        want = ("qwen.wav", "voxcpm.wav")
    (work / "run.py").write_text(code)
    (work / "kernel-metadata.json").write_text(json.dumps({
        "id": kid, "title": kid.split("/")[1], "code_file": "run.py", "language": "python", "kernel_type": "script",
        "is_private": True, "enable_gpu": True, "enable_tpu": False, "enable_internet": True,
        "dataset_sources": [], "competition_sources": [], "kernel_sources": [],
    }))
    print("kaggle: pushing 0008 voice test", flush=True)
    print(_k("kernels", "push", "-p", str(work)).strip()[-300:], flush=True)
    t0, status = time.time(), ""
    time.sleep(60)
    while time.time() - t0 < a.timeout_min * 60:
        status = _k("kernels", "status", kid, check=False).lower()
        if "complete" in status or "error" in status or "cancel" in status:
            break
        time.sleep(30)
    print(f"kaggle: {status.strip()[-120:]} after {time.time() - t0:.0f}s", flush=True)
    out = work / "output"
    out.mkdir()
    dl = _k("kernels", "output", kid, "-p", str(out), check=False)
    logs = ""
    for lg in out.rglob("*.log"):
        try:
            logs += "".join(x.get("data", "") for x in json.loads(lg.read_text()))
        except Exception:
            logs += lg.read_text()
    for ln in [x for x in logs.splitlines() if x.startswith(("device", "done", "qwen", "voxcpm", "FATAL", "---", "import"))][-25:]:
        print("kaggle-log:", ln.strip()[:300], flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "kaggle.log").write_text(logs[-200000:])
    got = []
    for f in out.rglob("*"):
        if f.suffix in (".wav", ".json"):
            shutil.copy(f, a.out / f.name)
            got.append(f.name)
    print("kaggle: files", sorted(got), flush=True)
    if not any(n in got for n in want):
        err = next(out.rglob("error.txt"), None)
        detail = (err.read_text()[-3000:] if err else "") + "\n--- log ---\n" + logs[-3000:]
        if not detail.strip():
            detail = f"(no log; output cmd: {dl.strip()[-400:]})"
        raise SystemExit(f"Kaggle voice test produced no voice ({status.strip()[-80:]}). Detail:\n{detail}")


if __name__ == "__main__":
    main()
