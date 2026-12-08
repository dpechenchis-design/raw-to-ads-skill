"""Stage 0: prepare a raw recording.

usage: python prep.py <raw video> <workdir> [--chunk 60]
Writes into <workdir>:
  proxy.mkv          1080x1920 30fps intermediate (renders ~4x faster than from a 4K .MOV; same timeline as raw)
  sil40.txt          "start end" silences at -40 dB (lower thresholds eat quiet word endings)
  raw_words.json     word timestamps of the whole recording
  raw_transcript.txt one line per Whisper segment "[mm:ss.s - mm:ss.s] text", transcribed in chunks
                     so every repeated take shows up as its own line (whole-file Whisper merges/skips repeats)
"""
import json, re, subprocess, sys
from pathlib import Path

raw, work = sys.argv[1], Path(sys.argv[2]); work.mkdir(parents=True, exist_ok=True)
CH = float(sys.argv[sys.argv.index("--chunk") + 1]) if "--chunk" in sys.argv else 60.0
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", raw]))

px = work / "proxy.mkv"
if not px.exists():
    print("proxy ...", flush=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-g", "30", "-pix_fmt", "yuv420p",
        "-c:a", "pcm_s16le", "-ar", "48000", str(px)], check=True)

r = subprocess.run(["ffmpeg", "-v", "info", "-i", raw, "-vn", "-af", "silencedetect=n=-40dB:d=0.25", "-f", "null", "-"],
                   capture_output=True, text=True, errors="ignore").stderr
st = re.findall(r"silence_start: ([\d.]+)", r); en = re.findall(r"silence_end: ([\d.]+)", r)
(work / "sil40.txt").write_text("".join(f"{a} {b}\n" for a, b in zip(st, en)))

wav = work / "_raw16k.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", raw, "-vn", "-ac", "1", "-ar", "16000", str(wav)], check=True)
from faster_whisper import WhisperModel
m = WhisperModel("small", device="cpu", compute_type="int8")
words, lines, t = [], [], 0.0
fmt = lambda s: f"{int(s // 60):02d}:{s % 60:04.1f}"
while t < dur:
    c = work / "_chunk.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-t", str(CH + 1), "-i", str(wav), str(c)], check=True)
    segs, _ = m.transcribe(str(c), word_timestamps=True, vad_filter=False, language="en", condition_on_previous_text=False)
    for s in segs:
        if s.start >= CH: continue                       # 1 s overlap belongs to the next chunk
        lines.append(f"[{fmt(t + s.start)} - {fmt(t + s.end)}] ({t + s.start:.2f}-{t + s.end:.2f}) {s.text.strip()}")
        words += [{"s": round(t + w.start, 2), "e": round(t + w.end, 2), "w": w.word} for w in (s.words or [])]
    print(f"{fmt(min(dur, t + CH))} / {fmt(dur)}", flush=True); t += CH
c.unlink(missing_ok=True); wav.unlink(missing_ok=True)
json.dump({"words": words}, open(work / "raw_words.json", "w"), ensure_ascii=False)
(work / "raw_transcript.txt").write_text("\n".join(lines) + "\n")
print("done:", px, work / "sil40.txt", work / "raw_transcript.txt")
