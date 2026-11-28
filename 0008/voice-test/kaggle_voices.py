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
    a = ap.parse_args()
    cfg = json.loads((HERE / "script.json").read_text())
    user = os.environ.get("KAGGLE_USER", "mitchaelbasil")
    kid = f"{user}/{SLUG}"
    work = Path(tempfile.mkdtemp(prefix="kv_"))
    (work / "run.py").write_text((HERE / "kernel_voices.py").read_text().replace("__CFG__", json.dumps(cfg)))
    (work / "kernel-metadata.json").write_text(json.dumps({
        "id": kid, "title": SLUG, "code_file": "run.py", "language": "python", "kernel_type": "script",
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
    if not any(n in got for n in ("qwen.wav", "voxcpm.wav")):
        err = next(out.rglob("error.txt"), None)
        detail = (err.read_text()[-3000:] if err else "") + "\n--- log ---\n" + logs[-3000:]
        if not detail.strip():
            detail = f"(no log; output cmd: {dl.strip()[-400:]})"
        raise SystemExit(f"Kaggle voice test produced no voice ({status.strip()[-80:]}). Detail:\n{detail}")


if __name__ == "__main__":
    main()
