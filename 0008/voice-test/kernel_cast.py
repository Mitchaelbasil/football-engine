# Kaggle GPU job (generated per run by kaggle_voices.py --cast): 0008 narrator casting with VoxCPM2.
# __CFG__ = cast.json. For each voice description: design a reference clip (up to 3 tries until Whisper reads it right),
# then read the sample text through "ultimate cloning" of that reference, which is exactly how an episode is voiced.
import json
import os
import subprocess
import sys
import time
import traceback

CFG = __CFG__
OUT = "/kaggle/working/out"
TMP = "/tmp/vt"
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)
json.dump(CFG, open(f"{TMP}/cfg.json", "w"))
t0 = time.time()


def log(*a):
    print(*a, flush=True)


def pip(args):
    r = subprocess.run(f"{sys.executable} -m pip install -q {args} 2>&1 | tail -6", shell=True,
                       capture_output=True, text=True)
    log("pip", args[:90], "->", r.stdout[-500:])


WORKER = r'''
import difflib, json, os, re, sys, time, unicodedata, torch, numpy as np, soundfile as sf
from num2words import num2words
from scipy.signal import resample_poly
from huggingface_hub import snapshot_download
from transformers import pipeline
TMP = "/tmp/vt"; cfg = json.load(open(TMP + "/cfg.json"))
def _num(m):
    n = int(m.group()); return " " + (num2words(n, to="year") if 1900 <= n <= 2099 else num2words(n)) + " "
def words(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"(\d),(\d)", r"\1\2", s); s = re.sub(r"(\d+)(st|nd|rd|th|s)\b", r"\1", s)
    s = re.sub(r"\d+", _num, s)
    return re.findall(r"[a-z']+", s.replace("-", " "))
def match(a, b):
    return round(difflib.SequenceMatcher(None, words(a), words(b)).ratio(), 3)
src = snapshot_download("openbmb/VoxCPM2")
local = TMP + "/voxcpm2"
if not os.path.isdir(local):
    os.makedirs(local)
    for f in os.listdir(src):
        if f != "config.json":
            os.symlink(os.path.join(src, f), os.path.join(local, f))
    c = json.load(open(os.path.join(src, "config.json")))
    if torch.cuda.get_device_capability(0)[0] < 8:
        c["dtype"] = "float32"
    json.dump(c, open(os.path.join(local, "config.json"), "w"))
from voxcpm import VoxCPM
m = VoxCPM(voxcpm_model_path=local, zipenhancer_model_path=None, enable_denoiser=False, optimize=False, device="cuda")
sr = m.tts_model.sample_rate
asr = pipeline("automatic-speech-recognition", model="openai/whisper-small.en", device=0, torch_dtype=torch.float16)
def hear(w):
    return asr({"raw": resample_poly(w, 16000, sr).astype(np.float32), "sampling_rate": 16000})["text"].strip()
report = []
for v in cfg["voices"]:
    k = v["id"]; rec = {"id": k, "desc": v["desc"]}
    best = None
    for t in range(3):
        torch.manual_seed(500 + t); np.random.seed(500 + t)
        w = np.asarray(m.generate(text="(" + v["desc"] + ")" + cfg["ref_text"], cfg_value=2.0, inference_timesteps=10), dtype=np.float32)
        h = hear(w); sc = match(cfg["ref_text"], h)
        if best is None or sc > best[0]:
            best = (sc, w, h)
        print(k, "design", t, sc, flush=True)
        if sc >= 0.9:
            break
    rec["ref_match"], rec["ref_heard"] = best[0], best[2]
    ref = f"{TMP}/cast_ref_{k}.wav"; sf.write(ref, best[1], sr)
    parts = []
    for p, text in enumerate(cfg["sample"]):
        bw = None
        for t in range(2):
            torch.manual_seed(900 + p * 10 + t); np.random.seed(900 + p * 10 + t)
            w = np.asarray(m.generate(text=text, prompt_wav_path=ref, prompt_text=cfg["ref_text"], reference_wav_path=ref,
                                      cfg_value=2.0, inference_timesteps=10), dtype=np.float32)
            sc = match(text, hear(w))
            if bw is None or sc > bw[0]:
                bw = (sc, w)
            if sc >= 0.85:
                break
        parts.append(bw)
    rec["sample_match_min"] = min(x[0] for x in parts)
    np.save(f"{TMP}/cast_{k}.npy", np.array([x[1] for x in parts], dtype=object), allow_pickle=True)
    report.append(rec)
    json.dump({"sr": sr, "voices": report}, open(TMP + "/worker.json", "w"))
    print(k, "done", rec["ref_match"], rec["sample_match_min"], flush=True)
'''

summary = {}
try:
    pip("--no-deps voxcpm==2.0.3")
    pip("transformers==4.57.3 accelerate==1.12.0 einops inflect wetext regex pydantic safetensors librosa soundfile num2words")
    import numpy as np
    import soundfile as sf
    import torch
    from scipy.signal import resample_poly

    summary["device"] = torch.cuda.get_device_name(0)
    log("device", summary["device"])
    open(f"{TMP}/w_cast.py", "w").write(WORKER)
    w0 = time.time()
    try:
        r = subprocess.run([sys.executable, f"{TMP}/w_cast.py"], capture_output=True, text=True, timeout=5400)
        log(f"--- worker rc={r.returncode} ({time.time() - w0:.0f}s)\n{r.stdout[-5000:]}\n{r.stderr[-3000:]}")
    except subprocess.TimeoutExpired as e:
        summary["worker_timeout"] = True
        log(f"--- worker TIMEOUT\n{str(e.stdout or '')[-5000:]}")
    summary["worker_wall_s"] = round(time.time() - w0)
    wk = json.load(open(f"{TMP}/worker.json"))
    sr, sr_out = wk["sr"], 48000

    def trim(a):
        thr = max(1e-3, 0.02 * float(np.max(np.abs(a)) + 1e-9))
        nz = np.flatnonzero(np.abs(a) > thr)
        return a if not len(nz) else a[max(0, nz[0] - int(0.03 * sr)): min(len(a), nz[-1] + int(0.12 * sr))]

    gap = np.zeros(int(CFG["gap_s"] * sr_out), dtype=np.float32)
    for rec in wk["voices"]:
        k = rec["id"]
        parts = []
        for i, a in enumerate(np.load(f"{TMP}/cast_{k}.npy", allow_pickle=True)):
            a = resample_poly(trim(np.asarray(a, dtype=np.float32)), sr_out, sr).astype(np.float32)
            parts += ([gap] if i else []) + [a]
        y = np.concatenate(parts)
        y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.89
        sf.write(f"{OUT}/cast_{k}.wav", y, sr_out, subtype="PCM_16")
        ref, _ = sf.read(f"{TMP}/cast_ref_{k}.wav", dtype="float32")
        sf.write(f"{OUT}/cast_ref_{k}.wav", ref, sr)
        rec["seconds"] = round(len(y) / sr_out, 1)
    summary["voices"] = wk["voices"]
    log("done", json.dumps([(v["id"], v["ref_match"], v["sample_match_min"], v.get("seconds")) for v in wk["voices"]]))
except Exception:
    summary["fatal"] = traceback.format_exc()[-3000:]
    log("FATAL", summary["fatal"])

summary["seconds_total"] = round(time.time() - t0)
json.dump(summary, open(f"{OUT}/summary_cast.json", "w"), indent=1)
if "fatal" in summary:
    open(f"{OUT}/error.txt", "w").write(summary["fatal"])
    sys.exit(1)
