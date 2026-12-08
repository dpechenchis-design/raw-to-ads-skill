"""raw-to-ads render (based on simple-ad-edit): cut pauses, captions with one yellow word, hook card(s), warm grade, review labels.

usage: python render.py <project.json>
Everything is driven by project.json (see SKILL.md). Outputs land next to project.json:
  <name> - 9x16.mp4 / 4x5.mp4 / 1x1.mp4, transcript.txt, check_<format>.jpg
"""
import json, re, subprocess, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

sys.stdout.reconfigure(encoding="utf-8")
PJ = Path(sys.argv[1]).resolve(); HERE = PJ.parent
P = json.loads(PJ.read_text(encoding="utf-8"))
W, FPS = 1080, 30
FONTS = str(Path(__file__).parent / "fonts") + "/"
YELLOW, WHITE = (245, 188, 40, 255), (255, 255, 255, 255)
GRADE = "eq=contrast=1.06,colorchannelmixer=rr=1.03:bb=0.96,vignette=angle=PI/7,noise=alls=3:allf=t"

# layout per format: crop of the 1080x1920 master + where text sits (y in master coordinates)
LAYOUTS = {
    "9x16": dict(h=1920, crop_y=0,   cap_y=1180, cap_size=70, card_y=1467, card_scale=1.0,  call_y0=1335, call_pitch=95, call_size=60),
    "4x5":  dict(h=1350, crop_y=330, cap_y=1180, cap_size=70, card_y=1467, card_scale=1.0,  call_y0=1335, call_pitch=88, call_size=58),
    "1x1":  dict(h=1080, crop_y=290, cap_y=1075, cap_size=62, card_y=1225, card_scale=0.86, call_y0=1150, call_pitch=58, call_size=42),
}
for k, v in (P.get("layout") or {}).items(): LAYOUTS[k].update(v)

def run(cmd, **kw): return subprocess.run(cmd, check=True, **kw)
def norm(w): return re.sub(r"[^a-z0-9$%']", "", w.lower())
def path(p): return str((HERE / p).resolve()) if not Path(p).is_absolute() else p

SRC = path(P["src"])
# ---------- 1. segments: keep ranges, pauses tightened by the REAL sound ----------
def silences():
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", SRC, "-vn", "-af", f"silencedetect=n={P.get('sil_db', -40)}dB:d=0.25", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="ignore").stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r)]
    return list(zip(st, en))

PAUSE = float(P.get("pause", 0.22))      # what is left of every long pause
EDGE = float(P.get("edge", 0.10))        # air before the first / after the last sound of a take
SIL = silences()
segs, seg_take = [], []
TAKE_LABEL = [k[2] if len(k) > 2 else None for k in P["keep"]]
for ti, (a, b, *_) in enumerate(P["keep"]):
    n0 = len(segs)
    cuts = []
    for s, e in SIL:
        s2, e2 = max(s, a), min(e, b)
        if e2 - s2 <= 0: continue
        if s2 <= a + 0.01:   cuts.append((a, max(a, e2 - EDGE)))                 # leading silence
        elif e2 >= b - 0.01: cuts.append((min(b, s2 + EDGE), b))                 # trailing silence
        elif e2 - s2 > PAUSE + 0.08: cuts.append((s2 + PAUSE / 2, e2 - PAUSE / 2))
    t = a
    for s, e in cuts:
        if s - t > 0.05: segs.append((t, s))
        t = e
    if b - t > 0.05: segs.append((t, b))
    for j in range(n0, len(segs)): seg_take.append(ti)
segs = [(round(a * FPS), round(b * FPS)) for a, b in segs]
seg_take = [t for t, (a, b) in zip(seg_take, segs) if b > a]
segs = [(a, b) for a, b in segs if b > a]
out0, starts = 0, []
for a, b in segs: starts.append(out0); out0 += b - a
N = out0
TAKE_SPAN = {}
for (a, b), st, ti in zip(segs, starts, seg_take):
    lb = TAKE_LABEL[ti]
    if lb is None: continue
    s0, e0 = TAKE_SPAN.get(lb, (st / FPS, (st + b - a) / FPS))
    TAKE_SPAN[lb] = (min(s0, st / FPS), max(e0, (st + b - a) / FPS))
if P.get("end"): N = min(N, round(float(P["end"]) * FPS))
DUR = N / FPS

# ---------- 2. base: cut + scale to 1080x1920 + grade, audio levelled ----------
grade = "," + GRADE if P.get("grade", True) else ""
ins = []
for a_, b_ in segs: ins += ["-ss", f"{a_ / FPS:.4f}", "-t", f"{(b_ - a_) / FPS:.4f}", "-i", SRC]
n_ = len(segs)
fc = ("".join(f"[{i}:v]fps={FPS},trim=end_frame={b_ - a_},setpts=PTS-STARTPTS[v{i}];[{i}:a]atrim=0:{(b_ - a_) / FPS:.4f},asetpts=PTS-STARTPTS[a{i}];" for i, (a_, b_) in enumerate(segs))
      + "".join(f"[v{i}][a{i}]" for i in range(n_)) + f"concat=n={n_}:v=1:a=1[vc][ac];"
      f"[vc]scale={W}:1920:force_original_aspect_ratio=increase,crop={W}:1920{grade}[v];"
      f"[ac]loudnorm=I=-14:TP=-1.5:LRA=11,atrim=0:{DUR},afade=t=out:st={DUR - 0.12}:d=0.12,aresample=48000[a]")
run(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-frames:v", str(N),
     "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(HERE / "_base.mkv")])

# ---------- 2b. words: transcribe the CUT (timings on raw takes with long pauses drift, on clean speech they are exact) ----------
CW = HERE / "_cut_words.json"
sig = json.dumps([segs, N])
if CW.exists() and json.loads(CW.read_text(encoding="utf-8")).get("sig") == sig and not P.get("retranscribe"):
    cut = json.loads(CW.read_text(encoding="utf-8"))["words"]
else:
    from faster_whisper import WhisperModel
    m = WhisperModel(P.get("model", "small"), device="cpu", compute_type="int8")
    sg, _ = m.transcribe(str(HERE / "_base.mkv"), word_timestamps=True, vad_filter=False, language=P.get("language"))
    cut = [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)} for x in sg for w in x.words]
    CW.write_text(json.dumps({"sig": sig, "words": cut}, ensure_ascii=False), encoding="utf-8")
words = [dict(w) for w in cut if w["w"] and w["s"] < DUR]
for k, v in (P.get("fix") or {}).items():          # "heard": "should be" (word or phrase; timing is spread over the span)
    ks, vs = [norm(x) for x in k.split()], v.split()
    i = 0
    while i <= len(words) - len(ks):
        if [norm(x["w"]) for x in words[i:i + len(ks)]] == ks:
            s0, e0 = words[i]["s"], words[i + len(ks) - 1]["e"]
            tail = re.search(r"[,.!?:;]*$", words[i + len(ks) - 1]["w"]).group()
            step = (e0 - s0) / len(vs)
            rep = [{"w": nv, "s": round(s0 + step * j, 3), "e": round(s0 + step * (j + 1), 3)} for j, nv in enumerate(vs)]
            if len(ks) == len(vs):
                for r, x in zip(rep, words[i:i + len(ks)]): r["s"], r["e"] = x["s"], x["e"]
            if not re.search(r"[,.!?:;]$", rep[-1]["w"]): rep[-1]["w"] += tail
            words[i:i + len(ks)] = rep; i += len(vs)
        else: i += 1
(HERE / "transcript.txt").write_text(" ".join(w["w"] for w in words) + "\n\n" +
    "\n".join(f"{w['s']:6.2f} {w['w']}" for w in words), encoding="utf-8")
print("OUT TEXT:", " ".join(w["w"] for w in words))
print(f"duration {DUR:.2f}s, {len(segs)} pieces")

def when(at, after=0.0):
    """seconds, or the start of a spoken word / phrase (first match at or after `after`)"""
    if isinstance(at, (int, float)): return float(at)
    keys = [norm(x) for x in at.split()]
    for i, w in enumerate(words):
        if w["s"] >= after - 1e-6 and [norm(x["w"]) for x in words[i:i + len(keys)]] == keys: return w["s"]
    sys.exit(f"word not found in the cut: {at!r} (after {after:.2f}s) - see transcript.txt")

# ---------- 3. captions: 1-3 words, break on punctuation and pauses ----------
HL = {norm(x) for x in P.get("highlight", [])}
caps, cur = [], []
def flush():
    if cur: caps.append(list(cur)); cur.clear()
for i, w in enumerate(words):
    cur.append(w)
    nxt = words[i + 1] if i + 1 < len(words) else None
    chars = sum(len(x["w"]) for x in cur) + len(cur) - 1
    if (not nxt or len(cur) == 3 or re.search(r"[,.!?:;]$", w["w"]) or nxt["s"] - w["e"] > 0.22
            or chars + 1 + len(nxt["w"]) > 17):
        flush()
CAPS = []
for i, c in enumerate(caps):
    end = caps[i + 1][0]["s"] if i + 1 < len(caps) and caps[i + 1][0]["s"] - c[-1]["e"] < 0.4 else c[-1]["e"] + 0.15
    CAPS.append((c[0]["s"], end, [(re.sub(r"[,.!?:;]+$", "", x["w"]), norm(x["w"]) in HL) for x in c]))
if P.get("captions") is False: CAPS = []

# ---------- 4. hook card + callouts ----------
CARD = P.get("card")
if CARD:
    u = CARD.get("until", 10)
    CARD_END = when(u) + (0.35 if isinstance(u, str) else 0)
CALLS, last = [], 0.0
for c in P.get("callouts", []):
    t = when(c.get("at", c["label"]), last); last = t
    CALLS.append((t, c["label"]))

def font(name, size): return ImageFont.truetype(FONTS + name, int(size))

def shadowed(H, draw_fn, blur=7, off=(0, 4), alpha=170):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0)); draw_fn(ImageDraw.Draw(layer))
    a = layer.split()[3].filter(ImageFilter.GaussianBlur(blur)).point(lambda v: min(255, int(v * alpha / 110)))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sh.putalpha(a)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0)); out.alpha_composite(sh, off); out.alpha_composite(layer)
    return out

def fade(im, k):
    if k >= 1: return im
    r, g, b, a = im.split(); return Image.merge("RGBA", (r, g, b, a.point(lambda v: int(v * k))))

def pop(im, k, cx, cy):
    if k >= 1: return im
    s = 0.8 + 0.2 * k; w, h = im.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(im.resize((int(w * s), int(h * s)), Image.LANCZOS), (int(cx - cx * s), int(cy - cy * s)))
    return fade(out, k)

def render(fmt):
    L = LAYOUTS[fmt]; H = L["h"]; dy = L["crop_y"]
    fcap = font("Montserrat-Bold.ttf", L["cap_size"])
    def cap_img(ws):
        f = fcap; sp = f.getlength(" ")
        total = sum(f.getlength(w) for w, _ in ws) + sp * (len(ws) - 1)
        if total > W - 80:
            f = font("Montserrat-Bold.ttf", L["cap_size"] * (W - 80) / total); sp = f.getlength(" ")
            total = sum(f.getlength(w) for w, _ in ws) + sp * (len(ws) - 1)
        def d(dr):
            x = (W - total) / 2
            for w, hl in ws:
                dr.text((x, L["cap_y"] - dy), w, font=f, fill=YELLOW if hl else WHITE, anchor="lm"); x += f.getlength(w) + sp
        return shadowed(H, d)
    caps_i = [(a, b, cap_img(ws)) for a, b, ws in CAPS]

    def make_card(lines_spec):
        s = L["card_scale"]; f = font("Montserrat-ExtraBold.ttf", 47 * s)
        lines = [[(t, i % 2 == 1) for i, t in enumerate(ln.split("*")) if t] for ln in lines_spec]
        widths = [sum(f.getlength(t) for t, _ in ln) for ln in lines]
        if max(widths) > W - 170:
            f = font("Montserrat-ExtraBold.ttf", 47 * s * (W - 170) / max(widths))
            widths = [sum(f.getlength(t) for t, _ in ln) for ln in lines]
        lh = f.size * 1.78; bh = lh * len(lines) + 44 * s; bw = max(widths) + 76
        cy = L["card_y"] - dy
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
        dr.rounded_rectangle(((W - bw) / 2, cy - bh / 2, (W + bw) / 2, cy + bh / 2), 26, fill=(12, 12, 12, 238))
        for i, (ln, wd) in enumerate(zip(lines, widths)):
            x = (W - wd) / 2; y = cy - lh * (len(lines) - 1) / 2 + lh * i
            for t, hl in ln:
                dr.text((x, y), t, font=f, fill=YELLOW if hl else WHITE, anchor="lm"); x += f.getlength(t)
        return im
    card = make_card(CARD["lines"]) if CARD else None
    cards_i = []   # review mode: one card per labelled hook take
    for c in P.get("cards", []):
        s0, e0 = TAKE_SPAN[c["take"]]; cards_i.append((s0, e0, make_card(c["lines"])))
    labels_i = []  # review mode: small "n/N TAKE" tag at the top
    if P.get("labels"):
        fl = font("Montserrat-ExtraBold.ttf", 40); names = list(TAKE_SPAN)
        for i, nm in enumerate(names, 1):
            im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); dr = ImageDraw.Draw(im); t = f"{i}/{len(names)}  {nm.upper()}"
            w = fl.getlength(t); dr.rounded_rectangle((50, 90, 50 + w + 40, 160), 16, fill=(0, 0, 0, 160))
            dr.text((70, 125), t, font=fl, fill=YELLOW, anchor="lm"); labels_i.append((*TAKE_SPAN[nm], im))

    fcall = font("georgiai.ttf", L["call_size"]) if CALLS else None; box = L["call_size"] * 0.97
    n = len(CALLS); rows = n if n <= 4 else (n + 1) // 2
    calls_i = []
    for i, (t, label) in enumerate(CALLS):
        col, row = divmod(i, rows)
        x = 70 if col == 0 else 640; y = L["call_y0"] - dy + row * L["call_pitch"]
        if n > 4 and col == 0 and fcall.getlength(label) > 640 - 70 - box - 30:
            print(f"WARNING [{fmt}]: callout {label!r} is too wide for its column - shorten it")
        def d(dr, x=x, y=y, label=label):
            k = box / 58
            dr.rounded_rectangle((x, y - box / 2, x + box, y + box / 2), 8 * k, fill=(22, 196, 40, 255), outline=(0, 0, 0, 255), width=max(3, round(4 * k)))
            dr.line([(x + 13 * k, y + k), (x + 25 * k, y + 13 * k), (x + 46 * k, y - 13 * k)], fill=WHITE, width=round(8 * k), joint="curve")
            dr.text((x + box + 20 * k, y - 2), label, font=fcall, fill=WHITE, anchor="lm")
        calls_i.append((t, shadowed(H, d, blur=6, alpha=200), x + 150, y))
    call_end = P.get("callouts_until")
    call_end = when(call_end, CALLS[-1][0]) if (call_end is not None and CALLS) else None

    out = HERE / f"{P.get('name', PJ.stem)} - {fmt}.mp4"
    fc = (f"[0:v]crop={W}:{H}:0:{dy}[base];[base][1:v]overlay=format=auto,format=yuv420p[v]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(HERE / "_base.mkv"),
           "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-filter_complex", fc, "-map", "[v]", "-map", "0:a", "-frames:v", str(N),
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-maxrate", "14M", "-bufsize", "28M",
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    key0, buf = None, None
    for f in range(N):
        t = f / FPS
        ck = min(1, (CARD_END - t) / 0.2) if card is not None and t < CARD_END else 0
        ci = next((i for i, (a, b, _) in enumerate(caps_i) if a <= t < b), -1)
        ks = []
        for a, im, x, y in calls_i:
            k = 0 if t < a else min(1, (t - a) / 0.17 + 0.2)
            if call_end is not None and t >= call_end: k = max(0, 1 - (t - call_end) / 0.2) if k else 0
            ks.append(round(k, 3))
        cki = next((j for j, (a, b, _) in enumerate(cards_i) if a <= t < b), -1)
        ckk = min(1, (cards_i[cki][1] - t) / 0.2) if cki >= 0 else 0
        li = next((j for j, (a, b, _) in enumerate(labels_i) if a <= t < b), -1)
        key = (round(ck, 3), ci, tuple(ks), cki, round(ckk, 3), li)
        if key != key0:
            fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            if ck > 0: fr.alpha_composite(fade(card, ck))
            if cki >= 0 and ckk > 0: fr.alpha_composite(fade(cards_i[cki][2], ckk))
            if li >= 0: fr.alpha_composite(labels_i[li][2])
            for (a, im, x, y), k in zip(calls_i, ks):
                if k > 0: fr.alpha_composite(pop(im, k, x, y) if t < a + 0.3 else fade(im, k))
            if ci >= 0: fr.alpha_composite(caps_i[ci][2])
            buf, key0 = fr.tobytes(), key
        p.stdin.write(buf)
    p.stdin.close()
    if p.wait(): sys.exit("ffmpeg failed")
    # check sheet: 8 frames across the video
    ts = [DUR * (i + 0.5) / 8 for i in range(8)]
    sel = "+".join(f"eq(n,{int(t * FPS)})" for t in ts)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", f"select='{sel}',scale=360:-1,tile=8x1", "-frames:v", "1",
         "-vsync", "0", str(HERE / f"check_{fmt}.jpg")])
    print("done", out)

for fmt in P.get("formats", ["9x16"]): render(fmt)
