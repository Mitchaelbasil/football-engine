# Kaggle GPU job (generated per run by kaggle_voices.py): 0008 narrator blind test.
# __CFG__ is filled in with 0008/voice-test/script.json.
# For Qwen3-TTS (Apache-2.0) and VoxCPM2 (Apache-2.0):
#   1. design 3 candidate voices from the same text description (voice design),
#   2. keep the candidate Whisper reads correctly and whose pitch sits closest to a deep male voice (~110 Hz),
#   3. lock it as a clone reference and voice every paragraph in 3 takes,
#   4. keep the take Whisper reads best (the same auto-retake rule production would use), join with fixed gaps.
# Each engine runs in its own subprocess so GPU memory is freed between them. One engine failing doesn't stop the other.
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import unicodedata

CFG = __CFG__
W = "/kaggle/working"
OUT = f"{W}/out"
TMP = "/tmp/vt"  # big/intermediate files stay out of /kaggle/working (that folder is the kernel output)
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)
json.dump(CFG, open(f"{TMP}/cfg.json", "w"))
t0 = time.time()


def log(*a):
    print(*a, flush=True)


def pip(args):
    r = subprocess.run(f"{sys.executable} -m pip install -q {args} 2>&1 | tail -6", shell=True,
                       capture_output=True, text=True)
    log("pip", args[:90], "->", r.stdout[-700:])


def worker(name, code, *args, timeout=4800):
    p = f"{TMP}/{name}.py"
    open(p, "w").write(code)
    try:
        r = subprocess.run([sys.executable, p, *args], capture_output=True, text=True, timeout=timeout)
        rc, out, err = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        rc, out, err = -9, str(e.stdout or ""), f"timeout after {timeout}s"
    log(f"--- {name} {' '.join(a[-40:] for a in args)} rc={rc} ({time.time() - t0:.0f}s)\n{out[-2000:]}\n{err[-3000:]}")
    return rc == 0, (out[-1500:] + "\n" + err[-2500:])


QWEN = r'''
import json, sys, torch, numpy as np, soundfile as sf
from qwen_tts import Qwen3TTSModel
TMP = "/tmp/vt"; cfg = json.load(open(TMP + "/cfg.json")); mode = sys.argv[1]
kw = dict(device_map="cuda:0", dtype=torch.float32, attn_implementation="sdpa")  # T4: no native bf16, no flash-attn
if mode == "design":
    m = Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", **kw)
    for i, seed in enumerate(cfg["design_seeds"]):
        torch.manual_seed(seed); np.random.seed(seed)
        wavs, sr = m.generate_voice_design(text=cfg["ref_text"], instruct=cfg["desc"], language="English")
        a = np.asarray(wavs[0], dtype=np.float32)
        sf.write(f"{TMP}/qwen_design_{i}.wav", a, sr); print("design", i, round(len(a) / sr, 2), flush=True)
else:
    ref = sys.argv[2]
    m = Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-Base", **kw)
    a, sr = sf.read(ref, dtype="float32")
    prompt = m.create_voice_clone_prompt(ref_audio=(a, sr), ref_text=cfg["ref_text"])
    for p, text in enumerate(cfg["paragraphs"]):
        for t in range(cfg["takes"]):
            torch.manual_seed(1000 + p * 10 + t); np.random.seed(1000 + p * 10 + t)
            wavs, osr = m.generate_voice_clone(text=text, language="English", voice_clone_prompt=prompt)
            w = np.asarray(wavs[0], dtype=np.float32)
            sf.write(f"{TMP}/qwen_p{p}_t{t}.wav", w, osr); print("take", p, t, round(len(w) / osr, 2), flush=True)
'''

VOX = r'''
import json, os, sys, torch, numpy as np, soundfile as sf
from huggingface_hub import snapshot_download
TMP = "/tmp/vt"; cfg = json.load(open(TMP + "/cfg.json")); mode = sys.argv[1]
src = snapshot_download("openbmb/VoxCPM2")
local = TMP + "/voxcpm2"
if not os.path.isdir(local):
    os.makedirs(local)
    for f in os.listdir(src):
        if f != "config.json":
            os.symlink(os.path.join(src, f), os.path.join(local, f))
    c = json.load(open(os.path.join(src, "config.json")))
    if torch.cuda.get_device_capability(0)[0] < 8:  # T4: bf16 isn't native, run in float32
        c["dtype"] = "float32"
    json.dump(c, open(os.path.join(local, "config.json"), "w"))
from voxcpm import VoxCPM
m = VoxCPM(voxcpm_model_path=local, zipenhancer_model_path=None, enable_denoiser=False, optimize=False, device="cuda")
sr = m.tts_model.sample_rate
if mode == "design":
    for i, seed in enumerate(cfg["design_seeds"]):
        torch.manual_seed(seed); np.random.seed(seed)
        a = m.generate(text="(" + cfg["desc"] + ")" + cfg["ref_text"], cfg_value=2.0, inference_timesteps=10)
        sf.write(f"{TMP}/voxcpm_design_{i}.wav", np.asarray(a, dtype=np.float32), sr)
        print("design", i, round(len(a) / sr, 2), flush=True)
else:
    ref = sys.argv[2]
    for p, text in enumerate(cfg["paragraphs"]):
        for t in range(cfg["takes"]):
            torch.manual_seed(1000 + p * 10 + t); np.random.seed(1000 + p * 10 + t)
            # "ultimate cloning": the locked reference as both prompt (with its transcript) and reference
            a = m.generate(text=text, prompt_wav_path=ref, prompt_text=cfg["ref_text"], reference_wav_path=ref,
                           cfg_value=2.0, inference_timesteps=10)
            sf.write(f"{TMP}/voxcpm_p{p}_t{t}.wav", np.asarray(a, dtype=np.float32), sr)
            print("take", p, t, round(len(a) / sr, 2), flush=True)
'''

summary = {"device": None, "engines": {}}
try:
    pip("qwen-tts")
    pip("--no-deps voxcpm==2.0.3")
    pip("einops inflect wetext regex pydantic safetensors librosa soundfile num2words")
    for mod in ("qwen_tts", "voxcpm"):
        r = subprocess.run([sys.executable, "-c", f"import {mod}"], capture_output=True, text=True)
        log("import", mod, "ok" if r.returncode == 0 else r.stderr[-1500:])

    import numpy as np
    import soundfile as sf
    import torch
    import librosa
    from num2words import num2words
    from scipy.signal import resample_poly
    from transformers import pipeline

    summary["device"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    log("device", summary["device"])

    asr = pipeline("automatic-speech-recognition", model="openai/whisper-small.en", device=0,
                   torch_dtype=torch.float16)

    def words(s):
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
        s = re.sub(r"(\d),(\d)", r"\1\2", s)
        s = re.sub(r"\d+", lambda m: " " + num2words(int(m.group())) + " ", s)
        return re.findall(r"[a-z']+", s.replace("-", " "))

    def hear(path):
        a, sr = sf.read(path, dtype="float32")
        if a.ndim > 1:
            a = a.mean(1)
        a16 = resample_poly(a, 16000, sr).astype(np.float32)
        return asr({"raw": a16, "sampling_rate": 16000})["text"].strip(), len(a) / sr

    def score(path, text):
        heard, dur = hear(path)
        m = difflib.SequenceMatcher(None, words(text), words(heard)).ratio()
        n = len(words(text))
        if not (n / 4.5 <= dur <= n / 1.3 + 1.5):  # far too fast/slow = a broken take (skips, babble, long silence)
            m *= 0.5
        return round(m, 3), round(dur, 2), heard

    def f0_median(path):
        a, sr = librosa.load(path, sr=16000)
        f0, vf, _ = librosa.pyin(a, fmin=60, fmax=320, sr=16000)
        v = f0[vf] if vf is not None else f0[~np.isnan(f0)]
        return float(np.nanmedian(v)) if len(v) else 0.0

    def trim(a, sr):
        thr = max(1e-3, 0.02 * float(np.max(np.abs(a)) + 1e-9))
        nz = np.flatnonzero(np.abs(a) > thr)
        if not len(nz):
            return a
        return a[max(0, nz[0] - int(0.03 * sr)): min(len(a), nz[-1] + int(0.12 * sr))]

    def assemble(paths, out_path, sr_out=48000):
        gap = np.zeros(int(CFG["gap_s"] * sr_out), dtype=np.float32)
        parts = []
        for i, p in enumerate(paths):
            a, sr = sf.read(p, dtype="float32")
            if a.ndim > 1:
                a = a.mean(1)
            a = trim(a, sr)
            if sr != sr_out:
                a = resample_poly(a, sr_out, sr).astype(np.float32)
            parts += ([gap] if i else []) + [a]
        y = np.concatenate(parts)
        y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.89
        sf.write(out_path, y, sr_out, subtype="PCM_16")
        return len(y) / sr_out

    for eng, code in (("qwen", QWEN), ("voxcpm", VOX)):
        info = {"ok": False}
        summary["engines"][eng] = info
        try:
            ok, tail = worker(f"w_{eng}", code, "design")
            cands = []
            for i in range(len(CFG["design_seeds"])):
                p = f"{TMP}/{eng}_design_{i}.wav"
                if os.path.exists(p):
                    m, dur, heard = score(p, CFG["ref_text"])
                    f0 = f0_median(p)
                    cands.append({"i": i, "match": m, "dur": dur, "f0": round(f0, 1), "heard": heard})
                    shutil.copy(p, f"{OUT}/{eng}_design_{i}.wav")
            info["designs"] = cands
            log(eng, "designs", json.dumps(cands))
            if not cands:
                info["error"] = "voice design failed: " + tail[-1200:]
                continue
            good = [c for c in cands if c["match"] >= 0.85 and c["f0"] > 0] or cands
            pick = min(good, key=lambda c: abs(c["f0"] - 110)) if good is not cands else max(cands, key=lambda c: c["match"])
            info["design_pick"] = pick["i"]
            ref = f"{TMP}/{eng}_design_{pick['i']}.wav"

            ok, tail = worker(f"w_{eng}", code, "gen", ref)
            chosen, paras = [], []
            for p, text in enumerate(CFG["paragraphs"]):
                takes = []
                for t in range(CFG["takes"]):
                    fp = f"{TMP}/{eng}_p{p}_t{t}.wav"
                    if os.path.exists(fp):
                        m, dur, heard = score(fp, text)
                        takes.append({"t": t, "match": m, "dur": dur, "heard": heard, "path": fp})
                if not takes:
                    raise RuntimeError(f"no takes for paragraph {p}: " + tail[-1200:])
                best = max(takes, key=lambda x: x["match"])
                chosen.append(best["path"])
                paras.append({"p": p, "best_take": best["t"], "match": best["match"], "heard": best["heard"],
                              "all": [{k: v for k, v in x.items() if k != "path"} for x in takes]})
            info["paragraphs"] = paras
            info["seconds"] = round(assemble(chosen, f"{OUT}/{eng}.wav"), 2)
            info["min_match"] = min(x["match"] for x in paras)
            info["ok"] = True
            log(eng, "done", info["seconds"], "s, worst paragraph match", info["min_match"])
        except Exception:
            info["error"] = traceback.format_exc()[-2500:]
            log(eng, "FAILED", info["error"])
except Exception:
    summary["fatal"] = traceback.format_exc()[-3000:]
    log("FATAL", summary["fatal"])

summary["seconds_total"] = round(time.time() - t0)
json.dump(summary, open(f"{OUT}/summary.json", "w"), indent=1)
log("done", json.dumps({k: {"ok": v.get("ok"), "s": v.get("seconds"), "min": v.get("min_match")}
                         for k, v in summary["engines"].items()}))
if not any(v.get("ok") for v in summary["engines"].values()):
    open(f"{OUT}/error.txt", "w").write(json.dumps(summary, indent=1)[-6000:])
    sys.exit(1)
