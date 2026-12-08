"""Title card + screencast frames (on their own timestamps) + narration -> demo/out/CausalTwin_demo.mp4"""
import json, subprocess
from pathlib import Path
import numpy as np, soundfile as sf

HERE = Path(__file__).parent; OUT = HERE / "out"; FR = OUT / "frames"
DUR = json.loads((OUT / "durations.json").read_text())
M = json.loads((OUT / "marks.json").read_text())
marks = {m["id"]: m["t"] for m in M["marks"]}; frames = M["frames"]
LEAD, GAP, SR = 0.6, 0.45, 48000
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(HERE.parent / "deck/render/slide-01.png"), "-vf", "scale=1600:900", "-q:v", "2", str(OUT / "title.jpg")], check=True)
TITLE = LEAD + DUR["title"] + GAP + 0.4
t_start, t_end = marks["graph"], marks["end"]

# video: title card, then each frame held until the next one arrives
lines = ["ffconcat version 1.0", f"file '{(OUT / 'title.jpg').as_posix()}'", f"duration {TITLE:.3f}"]
first = max(i for i, f in enumerate(frames) if f["t"] <= t_start) if frames[0]["t"] <= t_start else 0
seq = frames[first:]
for i, f in enumerate(seq):
    a = max(f["t"], t_start); b = seq[i + 1]["t"] if i + 1 < len(seq) else t_end
    b = min(b, t_end)
    if b <= a: continue
    lines += [f"file '{(FR / f['file']).as_posix()}'", f"duration {b - a:.3f}"]
lines.append(lines[-2])  # concat demuxer needs the last file repeated
(OUT / "frames.ffconcat").write_text("\n".join(lines) + "\n")
total = TITLE + (t_end - t_start)

# audio: each narration line at its segment's start
mix = np.zeros(int((total + 1) * SR), dtype=np.float32)
def place(sid, at):
    x, sr = sf.read(OUT / "vo" / f"{sid}.wav", dtype="float32"); assert sr == SR
    i = int(at * SR); mix[i:i + len(x)] += x[: len(mix) - i]
place("title", LEAD)
for sid in DUR:
    if sid != "title": place(sid, TITLE + marks[sid] - t_start)
sf.write(OUT / "narration.wav", mix, SR)

dst = OUT / "CausalTwin_SNH26_demo.mp4"   # 20 fps, CRF 27: sharp UI text and under 10 MB
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(OUT / "frames.ffconcat"),
    "-i", str(OUT / "narration.wav"),
    "-vf", "scale=1600:900:flags=lanczos,fps=20,format=yuv420p,fade=t=in:st=0:d=0.6",
    "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st=%.2f:d=1" % (total - 1.2),
    "-c:v", "libx264", "-preset", "veryslow", "-crf", "27", "-tune", "stillimage", "-g", "200",
    "-c:a", "aac", "-b:a", "80k", "-ac", "1", "-t", f"{total:.2f}", "-movflags", "+faststart", str(dst)], check=True)
print(f"{dst}  {total:.1f} s  {dst.stat().st_size / 1e6:.1f} MB")
