"""0008 narrator blind test: the Kokoro baseline (the current 0007 narrator blend), on the Actions CPU.

  python 0008/voice-test/kokoro_take.py --out /tmp/raw/kokoro.wav

Same paragraphs, same gaps and the same trim/peak rules as the Kaggle engines, so only the voice differs.
"""

import argparse
import json
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

HERE = Path(__file__).resolve().parent


def trim(a, sr):
    thr = max(1e-3, 0.02 * float(np.max(np.abs(a)) + 1e-9))
    nz = np.flatnonzero(np.abs(a) > thr)
    if not len(nz):
        return a
    return a[max(0, nz[0] - int(0.03 * sr)): min(len(a), nz[-1] + int(0.12 * sr))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("/tmp/raw/kokoro.wav"))
    a = ap.parse_args()
    cfg = json.loads((HERE / "script.json").read_text())
    from kokoro import KPipeline

    pipe = KPipeline(lang_code="a")
    voice = None
    for part in cfg["kokoro_voice"].split("+"):  # "am_eric:0.7+af_heart:0.3"
        name, w = part.split(":")
        v = pipe.load_voice(name) * float(w)
        voice = v if voice is None else voice + v
    sr, sr_out = 24000, 48000
    gap = np.zeros(int(cfg["gap_s"] * sr_out), dtype=np.float32)
    parts = []
    for i, text in enumerate(cfg["paragraphs"]):
        chunks = []
        for res in pipe(text, voice=voice, speed=cfg["kokoro_speed"]):
            au = res.audio.cpu().numpy() if hasattr(res.audio, "cpu") else np.asarray(res.audio)
            chunks.append(au.astype(np.float32))
        y = trim(np.concatenate(chunks), sr)
        parts += ([gap] if i else []) + [resample_poly(y, sr_out, sr).astype(np.float32)]
        print(f"kokoro p{i}: {len(y) / sr:.2f}s", flush=True)
    y = np.concatenate(parts)
    y = y / max(1e-6, float(np.max(np.abs(y)))) * 0.89
    a.out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(a.out, y, sr_out, subtype="PCM_16")
    print(f"kokoro: {len(y) / sr_out:.2f}s -> {a.out}", flush=True)


if __name__ == "__main__":
    main()
