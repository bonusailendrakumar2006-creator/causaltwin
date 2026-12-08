"""Narration for the demo video: free, offline Kokoro voice -> demo/out/vo/<id>.wav + durations.json."""
import json, subprocess
from pathlib import Path
import numpy as np, soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).parent; OUT = HERE / "out" / "vo"; OUT.mkdir(parents=True, exist_ok=True)
M = Path.home() / "Video-Studio/models/kokoro"
k = Kokoro(str(M / "kokoro-v1.0.onnx"), str(M / "voices-v1.0.bin"))
dur = {}
for sid, text in json.loads((HERE / "narration.json").read_text(encoding="utf-8")):
    s, sr = k.create(text, voice="am_michael", speed=1.06, lang="en-us")
    idx = np.where(np.abs(s) > 10 ** (-48 / 20))[0]; s = s[max(0, idx[0] - 800): idx[-1] + 2000]
    raw = OUT / f"{sid}.raw.wav"; sf.write(raw, s, sr)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", "aresample=48000,highpass=f=70", "-ac", "1", str(OUT / f"{sid}.wav")], check=True)
    raw.unlink(); dur[sid] = round(len(s) / sr, 2); print(f"{sid:11s} {dur[sid]:6.2f}s")
(HERE / "out" / "durations.json").write_text(json.dumps(dur, indent=1))
print("total", round(sum(dur.values()), 1))
