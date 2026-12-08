"""raw-to-ads driver. Everything is driven by <workdir>/spec.json (see SKILL.md / assets/spec.example.json).

usage: python ads.py <spec.json> <command> [options]
  edges                 snap every block range to -40 dB silence and print warnings (cut-off words, tight edges)
  review [--render]     build review/project.json: ALL blocks in one video, "n/N BLOCK" label on top, hook card per hook
  combos [--only H1,B2] build combos/<H# + B# + CTA>/project.json for every hook x body x cta (no labels)
  render <dir...> [--jobs 2]   render project folders in parallel (review, combos/*, ...)
  check [dirs...]       compare each rendered transcript.txt with the expected block texts -> "bad: N"
  blockfiles            export each clean block as its own mp4 (blocks_clean/) - only if asked for loose parts
"""
import difflib, glob, json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
SPEC = Path(sys.argv[1]).resolve(); WORK = SPEC.parent
P = json.loads(SPEC.read_text()); CMD = sys.argv[2] if len(sys.argv) > 2 else "edges"; ARGS = sys.argv[3:]
LEAD, TAIL, EXT = P.get("lead", 0.08), P.get("tail", 0.15), P.get("ext", 0.7)
SIL = [tuple(map(float, l.split())) for l in open(WORK / "sil40.txt") if len(l.split()) == 2]
PROXY = str(WORK / "proxy.mkv") if (WORK / "proxy.mkv").exists() else P["raw"]
BL = P["blocks"]
kind = lambda n: n.split()[0].lower()          # hook / body / cta
def short(n):
    k, rest = n.split()[0], " ".join(n.split()[1:])
    return {"hook": "H", "body": "B"}.get(k.lower(), k + " ") + rest

def in_sil(t):
    return next(((s, e) for s, e in SIL if s <= t <= e), None)

def snap(a, b):
    """start -> just before the first word; end -> just after the last word (never mid-word)."""
    warn = []
    z = in_sil(a)
    if z: a = z[1] - LEAD
    else: warn.append(f"start {a:.2f} is inside speech - move it into the silence before the first word")
    z = in_sil(b)
    if z: b = min(z[0] + TAIL, z[1])
    else:
        nxt = [s for s, e in SIL if s > b]
        if nxt and nxt[0] - b <= EXT: b = nxt[0] + TAIL
        else: warn.append(f"end {b:.2f} is inside speech and no silence within {EXT}s - word will be cut")
    return round(a, 3), round(b, 3), warn

def pieces(name):
    out = []
    for a, b, *flag in BL[name]["ranges"]:
        if flag and flag[0] == "exact":             # hand-trimmed edge (e.g. cut a glance at the screen) - keep as is
            out.append([a, b]); continue
        a2, b2, w = snap(a, b)
        for x in w: print(f"  WARNING {name}: {x}")
        out.append([a2, b2])
    return out

def base_project(name, keep):
    return {"name": name, "src": PROXY, "sil_db": -40, "keep": keep, "pause": P.get("pause", 0.22),
            "fix": P.get("fix", {}), "highlight": P.get("highlight", []), "formats": P.get("formats", ["9x16"])}

def write(d, proj):
    d.mkdir(parents=True, exist_ok=True)
    (d / "project.json").write_text(json.dumps(proj, indent=1, ensure_ascii=False))
    return d

def render(dirs, jobs=2):
    def one(d):
        with open(Path(d) / "log.txt", "w") as lg:
            r = subprocess.run([sys.executable, str(HERE / "render.py"), str(Path(d) / "project.json")], stdout=lg, stderr=subprocess.STDOUT)
        tail = (Path(d) / "log.txt").read_text().strip().splitlines()[-1:] or [""]
        print(("OK   " if r.returncode == 0 else "FAIL ") + Path(d).name + ("" if r.returncode == 0 else f": {tail[0]}"), flush=True)
    with ThreadPoolExecutor(jobs) as ex: list(ex.map(one, dirs))

norm = lambda t: re.sub(r"[^a-z0-9' -]", " ", t.lower().replace("i'll", "i will").replace("-", " ")).split()

def check(d, names):
    t = Path(d) / "transcript.txt"
    if not t.exists(): print("MISSING", Path(d).name); return 1
    got = norm(t.read_text().splitlines()[0]); exp = norm(" ".join(BL[n].get("text", "") for n in names))
    if got == exp: return 0
    sm = difflib.SequenceMatcher(None, exp, got)
    print(Path(d).name, "|", " ; ".join(f"{' '.join(exp[i1:i2])!r}->{' '.join(got[j1:j2])!r}"
          for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"))
    return 1

def combos_list():
    C = P.get("combos", {})
    pick = lambda k, key: [n for n in BL if kind(n) == k] if C.get(key, "all") == "all" else C[key]
    return [(h, b, c) for h in pick("hook", "hooks") for b in pick("body", "bodies") for c in pick("cta", "ctas")]

if CMD == "edges":
    for n in BL:
        print(n, pieces(n))

elif CMD == "review":
    keep, cards = [], []
    for n in BL:
        keep += [k + [n] for k in pieces(n)]
        if kind(n) == "hook" and BL[n].get("card"): cards.append({"take": n, "lines": BL[n]["card"]["lines"]})
    proj = base_project(f"{P['name']} - ALL PARTS review", keep) | {"labels": True, "cards": cards}
    d = write(WORK / "review", proj); print("wrote", d / "project.json")
    if "--render" in ARGS: render([d], 1); check(d, list(BL))

elif CMD == "combos":
    only = set(ARGS[ARGS.index("--only") + 1].split(",")) if "--only" in ARGS else None
    for h, b, c in combos_list():
        nm = f"{short(h)} + {short(b)} + {short(c)}"
        if only and not ({short(h), short(b)} & only or nm in only): continue
        proj = base_project(nm, pieces(h) + pieces(b) + pieces(c))
        if BL[h].get("card"): proj["card"] = BL[h]["card"]
        write(WORK / "combos" / nm, proj)
    print(len(glob.glob(str(WORK / "combos" / "*" / "project.json"))), "combo projects in", WORK / "combos")

elif CMD == "render":
    jobs = int(ARGS[ARGS.index("--jobs") + 1]) if "--jobs" in ARGS else 2
    dirs = [a for i, a in enumerate(ARGS) if not a.startswith("--") and (i == 0 or ARGS[i - 1] != "--jobs")]
    dirs = [d for a in dirs for d in sorted(glob.glob(a)) if Path(d, "project.json").exists()]
    render(dirs, jobs)

elif CMD == "check":
    dirs = [d for d in (ARGS or sorted(glob.glob(str(WORK / "combos" / "*")))) if Path(d).is_dir()]
    names = {f"{short(h)} + {short(b)} + {short(c)}": [h, b, c] for h, b, c in combos_list()}
    bad = 0
    for d in dirs:
        nm = Path(d).name
        bad += check(d, list(BL) if nm == "review" else names.get(nm, []))
    print("bad:", bad)

elif CMD == "blockfiles":
    out = WORK / "blocks_clean"; out.mkdir(exist_ok=True)
    for n in BL:
        iv = pieces(n); fc = []
        for i, (a, b) in enumerate(iv):
            d = b - a
            fc.append(f"[0:v]trim={a}:{b},setpts=PTS-STARTPTS[v{i}]")
            fc.append(f"[0:a]atrim={a}:{b},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,afade=t=out:st={d - 0.03:.3f}:d=0.03[a{i}]")
        fc.append("".join(f"[v{i}][a{i}]" for i in range(len(iv))) + f"concat=n={len(iv)}:v=1:a=1[v][a]")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", PROXY, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(out / f"{n}.mp4")], check=True)
        print("ok", n)
else:
    sys.exit(__doc__)
