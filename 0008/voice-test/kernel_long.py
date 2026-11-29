# Kaggle GPU job (generated per run by kaggle_voices.py --long): 0008 long-form voice test with VoxCPM2.
# __CFG__ = long_script.json, __REFS__ = raw GitHub URLs of the locked references (0008/voice/*_ref.flac).
# Production rule: one take per paragraph; Whisper checks it; retake (up to max_takes) only if the match < retake_below.
# Then drift checks per paragraph against the reference: speaker similarity (WavLM x-vector), median pitch, words/s.
import urllib.request
import json
import os
import subprocess
import sys
import time
import traceback

CFG = __CFG__
REFS = __REFS__  # {"narrator": raw URL, "hype": raw URL}
REF_TEXT = "Every great career has a beginning. Most of them start in small places, on quiet nights, when nobody in the stands is watching closely."
OUT = "/kaggle/working/out"
TMP = "/tmp/vt"
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)
CFG["ref_text"] = REF_TEXT
for _k, _u in REFS.items():
    urllib.request.urlretrieve(_u, f"{TMP}/ref_{_k}.flac")
CFG["refs"] = list(REFS)
json.dump(CFG, open(f"{TMP}/cfg.json", "w"))
t0 = time.time()


def log(*a):
    print(*a, flush=True)


def pip(args):
    r = subprocess.run(f"{sys.executable} -m pip install -q {args} 2>&1 | tail -6", shell=True,
                       capture_output=True, text=True)
    log("pip", args[:90], "->", r.stdout[-500:])


COMMON = r'''
import difflib, re, unicodedata
from num2words import num2words
def _num(m):
    n = int(m.group())
    return " " + (num2words(n, to="year") if 1900 <= n <= 2099 else num2words(n)) + " "
def words(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"(\d),(\d)", r"\1\2", s)
    s = re.sub(r"(\d+)\.(\d+)", lambda m: m.group(1) + " point " + " ".join(m.group(2)), s)
    s = re.sub(r"(\d+)(st|nd|rd|th)\b", lambda m: " " + num2words(int(m.group(1)), to="ordinal") + " ", s)
    s = re.sub(r"(\d+)s\b", lambda m: " " + num2words(int(m.group(1))) + "s ", s)
    s = re.sub(r"\d+", _num, s)
    return re.findall(r"[a-z']+", s.replace("-", " "))
def match(ref, hyp):
    return round(difflib.SequenceMatcher(None, words(ref), words(hyp)).ratio(), 3)
'''

WORKER = COMMON + r'''
import json, os, sys, time, torch, numpy as np, soundfile as sf
from scipy.signal import resample_poly
from huggingface_hub import snapshot_download
from transformers import pipeline
TMP = "/tmp/vt"; cfg = json.load(open(TMP + "/cfg.json"))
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
refs = {}
for k in cfg["refs"]:
    a, rsr = sf.read(f"{TMP}/ref_{k}.flac", dtype="float32"); refs[k] = f"{TMP}/ref_{k}.wav"; sf.write(refs[k], a, rsr)
hype = set(cfg.get("hype_lines", []))
gen_s, report = 0.0, []
for p, text in enumerate(cfg["paragraphs"]):
    spk = "hype" if (p in hype and "hype" in refs) else "narrator"
    ref = refs[spk]
    best = None
    for t in range(cfg["max_takes"]):
        torch.manual_seed(2000 + p * 10 + t); np.random.seed(2000 + p * 10 + t)
        g0 = time.time()
        w = m.generate(text=text, prompt_wav_path=ref, prompt_text=cfg["ref_text"], reference_wav_path=ref,
                       cfg_value=2.0, inference_timesteps=10)
        torch.cuda.synchronize(); dt = time.time() - g0; gen_s += dt
        w = np.asarray(w, dtype=np.float32)
        heard = asr({"raw": resample_poly(w, 16000, sr).astype(np.float32), "sampling_rate": 16000})["text"].strip()
        sc = match(text, heard); dur = len(w) / sr; n = len(words(text))
        if not (n / 4.5 <= dur <= n / 1.3 + 1.5):
            sc = round(sc * 0.5, 3)
        fp = f"{TMP}/long_p{p}_t{t}.wav"; sf.write(fp, w, sr)
        take = {"t": t, "match": sc, "dur": round(dur, 2), "gen_s": round(dt, 1), "heard": heard, "path": fp}
        if best is None or sc > best["match"]:
            best = take
        print("take", p, t, sc, round(dur, 2), round(dt, 1), flush=True)
        if sc >= cfg["retake_below"]:
            break
    report.append({"p": p, "speaker": spk, "takes": t + 1, **best})
    json.dump({"gen_seconds": round(gen_s, 1), "paragraphs": report}, open(TMP + "/worker.json", "w"))
'''

summary = {}
try:
    pip("--no-deps voxcpm==2.0.3")
    pip("transformers==4.57.3 accelerate==1.12.0 einops inflect wetext regex pydantic safetensors librosa soundfile num2words")
    import numpy as np
    import soundfile as sf
    import torch
    import librosa
    from scipy.signal import resample_poly

    summary["device"] = torch.cuda.get_device_name(0)
    log("device", summary["device"])
    open(f"{TMP}/w_long.py", "w").write(WORKER)
    w0 = time.time()
    try:
        r = subprocess.run([sys.executable, f"{TMP}/w_long.py"], capture_output=True, text=True, timeout=7200)
        log(f"--- worker rc={r.returncode} ({time.time() - w0:.0f}s)\n{r.stdout[-6000:]}\n{r.stderr[-3000:]}")
    except subprocess.TimeoutExpired as e:
        summary["worker_timeout"] = True
        log(f"--- worker TIMEOUT ({time.time() - w0:.0f}s)\n{str(e.stdout or '')[-6000:]}\n{str(e.stderr or '')[-3000:]}")
    summary["worker_wall_s"] = round(time.time() - w0)
    wk = json.load(open(f"{TMP}/worker.json"))
    summary["gen_seconds"] = wk["gen_seconds"]
    paras = wk["paragraphs"]

    # --- drift metrics ---
    from transformers import AutoFeatureExtractor, WavLMForXVector
    fe = AutoFeatureExtractor.from_pretrained("microsoft/wavlm-base-plus-sv")
    sv = WavLMForXVector.from_pretrained("microsoft/wavlm-base-plus-sv").to("cuda").eval()

    def emb(a16):
        x = fe(a16, sampling_rate=16000, return_tensors="pt", padding=True).to("cuda")
        with torch.no_grad():
            e = sv(**x).embeddings
        return torch.nn.functional.normalize(e, dim=-1)[0].cpu()

    def load16(path):
        a, sr = sf.read(path, dtype="float32")
        if a.ndim > 1:
            a = a.mean(1)
        return resample_poly(a, 16000, sr).astype(np.float32)

    def f0med(a16):
        f0 = librosa.yin(a16, fmin=60, fmax=320, sr=16000, frame_length=1024, hop_length=256)
        rms = librosa.feature.rms(y=a16, frame_length=1024, hop_length=256)[0][: len(f0)]
        v = f0[: len(rms)][rms > 0.3 * np.median(rms[rms > 0]) * 1.5] if (rms > 0).any() else f0
        return float(np.median(v)) if len(v) else 0.0

    e_ref, summary["ref_f0"] = {}, {}
    for k in CFG["refs"]:
        r16 = load16(f"{TMP}/ref_{k}.flac")
        e_ref[k] = emb(r16)
        summary["ref_f0"][k] = round(f0med(r16), 1)
    for p in paras:
        a16 = load16(p["path"])
        p["sim"] = round(float(torch.dot(emb(a16), e_ref[p["speaker"]])), 3)
        p["f0"] = round(f0med(a16), 1)
        p["wps"] = round(len(CFG["paragraphs"][p["p"]].split()) / max(p["dur"], 0.1), 2)

    # --- assemble ---
    def trim(a, sr):
        thr = max(1e-3, 0.02 * float(np.max(np.abs(a)) + 1e-9))
        nz = np.flatnonzero(np.abs(a) > thr)
        return a if not len(nz) else a[max(0, nz[0] - int(0.03 * sr)): min(len(a), nz[-1] + int(0.12 * sr))]

    def act_rms(a):
        fr = 1024
        e = np.array([np.sqrt(np.mean(a[i:i + fr] ** 2)) for i in range(0, len(a) - fr, fr)])
        e = e[e > 0.1 * e.max()] if len(e) else e
        return float(np.median(e)) if len(e) else 1.0

    lv = {}
    for p in paras:
        a, _ = sf.read(p["path"], dtype="float32")
        lv.setdefault(p["speaker"], []).append(act_rms(a))
    base = float(np.median(lv.get("narrator") or next(iter(lv.values()))))
    gain = {k: base / float(np.median(v)) for k, v in lv.items()}
    summary["speaker_gain"] = {k: round(g, 3) for k, g in gain.items()}

    sr_out = 48000
    gap = np.zeros(int(CFG["gap_s"] * sr_out), dtype=np.float32)
    parts, t = [], 0.0
    for i, p in enumerate(paras):
        a, sr = sf.read(p["path"], dtype="float32")
        a = trim(a, sr) * gain[p["speaker"]]
        if sr != sr_out:
            a = resample_poly(a, sr_out, sr).astype(np.float32)
        if i:
            parts.append(gap); t += len(gap) / sr_out
        p["start"] = round(t, 2)
        parts.append(a); t += len(a) / sr_out
    y = np.concatenate(parts)
    y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.89
    sf.write(f"{OUT}/voxcpm_long.wav", y, sr_out, subtype="PCM_16")
    summary["seconds"] = round(len(y) / sr_out, 1)
    for p in paras:
        p.pop("path", None)
    summary["paragraphs"] = paras
    for k in CFG["refs"]:
        q = [p for p in paras if p["speaker"] == k]
        if q:
            summary.setdefault("by_speaker", {})[k] = {"n": len(q), "sim_min": min(x["sim"] for x in q),
                                                     "sim_median": float(np.median([x["sim"] for x in q])),
                                                     "f0_median": float(np.median([x["f0"] for x in q if x["f0"]] or [0]))}
    sims = [p["sim"] for p in paras]
    f0s = [p["f0"] for p in paras if p["f0"]]
    wps = [p["wps"] for p in paras]
    summary["stats"] = {
        "sim_min": min(sims), "sim_median": float(np.median(sims)),
        "f0_median": float(np.median(f0s)), "f0_range": [min(f0s), max(f0s)],
        "wps_median": float(np.median(wps)), "wps_range": [min(wps), max(wps)],
        "match_min": min(p["match"] for p in paras),
        "retakes": sum(p["takes"] - 1 for p in paras),
        "rtf": round(summary["gen_seconds"] / summary["seconds"], 2),
    }
    log("done", json.dumps(summary["stats"]), summary["seconds"], "s")
except Exception:
    summary["fatal"] = traceback.format_exc()[-3000:]
    log("FATAL", summary["fatal"])

summary["seconds_total"] = round(time.time() - t0)
json.dump(summary, open(f"{OUT}/summary_long.json", "w"), indent=1)
if "fatal" in summary:
    open(f"{OUT}/error.txt", "w").write(summary["fatal"])
    sys.exit(1)
