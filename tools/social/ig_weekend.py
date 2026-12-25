#!/usr/bin/env python3
"""Build this week's Thursday Instagram posts (carousel + Reel) for posting through Meta's API.

    python3 tools/social/ig_weekend.py [YYYY-MM-DD]

Runs on GitHub (no Claude) late Wednesday night. Uses weekend_carousel.py to pick the shows and draw the
slides, then:
  * drops shows that don't fit by keyword (owner's choice, Dec 15, 2026: word filters instead of a Claude check),
  * turns the slides into JPEGs (Instagram's API only takes JPEG photos),
  * makes the Reel (a 9:16 slideshow of the same slides, silent track),
  * adds tags only for accounts in tools/social/ig_handles.json (Meta's API can't search Instagram),
  * writes ig/weekend/<friday>/ plus ig/weekend/latest-carousel.json and latest-reel.json.
The Cloudflare timer (allf1news-hourly-timer) posts them on Thursday: carousel in the morning, Reel in the evening.
"""
import datetime, json, os, re, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import weekend_carousel as wc  # noqa: E402

DOMAIN = open(os.path.join(ROOT, "CNAME")).read().strip()
SITES = {
    "laughslive.com": {
        "exclude": r"\bmagic|magician|illusion|hypno|mentalis|open mic|drag brunch|drag show|\bconcert\b|tribute|"
                   r"\bband\b|orchestra|symphony|karaoke|trivia|bingo|class\b|workshop|burlesque|psychic|medium",
        "per_slide": 4, "closing": True, "durations": (3, 5, 3),
        # where each show's row sits on a list slide (fractions of the 1080x1350 slide): name line, venue line
        "row": lambda i: ((150 + 256 * i + 105) / 1350, (150 + 256 * i + 180) / 1350),
    },
    "livereggaemusic.com": {
        "exclude": r"\bedm\b|techno|\bhouse music\b|dubstep|drum (and|&) bass|latin|salsa|bachata|reggaeton|cumbia|"
                   r"ska[- ]punk|punk|metal|tribute|holiday|christmas show|jingle|karaoke|trivia|bingo",
        "per_slide": 6, "closing": False, "durations": (3, 5, 5),
        "row": lambda i: ((180 + 130 * i + 40) / 1350, (180 + 130 * i + 85) / 1350),
    },
}
CFG = SITES[DOMAIN]
EXCLUDE = re.compile(CFG["exclude"], re.I)
OUT_BASE = os.path.join(ROOT, "ig", "weekend")


def fold(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def handles():
    try:
        h = json.load(open(os.path.join(HERE, "ig_handles.json"), encoding="utf-8"))
    except FileNotFoundError:
        return {}, {}
    return ({fold(k): v for k, v in h.get("people", {}).items()}, {fold(k): v for k, v in h.get("venues", {}).items()})


GENERIC = re.compile(r"\b(comedy|comedians?|show|night|nights|stars?|live|improv|holiday|jam|all|open|mic|presents|tour|special|guests?|friends|and|the|of|with|ft|featuring|tbd|tba)\b", re.I)


def lookup_ok(kind, name):
    """Only real-looking names are looked up: a person's 2-3 word name, or a venue name."""
    name = (name or "").strip()
    if not name or len(name) > 40 or re.search(r"\d|[&/:!?+@]", name):
        return False
    words = name.split()
    if kind == "person":
        return 2 <= len(words) <= 3 and all(re.fullmatch(r"[A-Z][\w.'-]*", w) for w in words) and not GENERIC.search(name)
    return 2 <= len(words) <= 5


def find(text, table):
    t = " " + fold(text) + " "
    for name, handle in table.items():
        if " " + name + " " in t:
            return handle
    return None


def main():
    picked = {}
    real_pick = wc.pick

    def pick(data, fri):
        keep = [s for s in data["shows"] if not EXCLUDE.search(" ".join([s.get("title", ""), s.get("who", ""), s.get("venue", "")]))]
        dropped = len(data["shows"]) - len(keep)
        out = real_pick({**data, "shows": keep}, fri)
        picked.update(shows=out, dropped=dropped)
        return out

    wc.pick = pick
    sys.argv = [sys.argv[0]] + sys.argv[1:]
    from io import StringIO
    buf, old = StringIO(), sys.stdout
    sys.stdout = buf
    try:
        wc.main()
    except SystemExit as e:
        sys.stdout = old
        print(f"SKIP: {e}")
        return
    finally:
        sys.stdout = old
    info = json.loads(buf.getvalue())
    fri = info["weekend"]
    src = os.path.join(ROOT, "social", "out", fri)
    out = os.path.join(OUT_BASE, fri)
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)

    # slides -> JPEG
    pngs = sorted((f for f in os.listdir(src) if re.fullmatch(r"slide\d+\.png", f)), key=lambda f: int(re.findall(r"\d+", f)[0]))
    from PIL import Image
    jpgs = []
    for f in pngs:
        p = os.path.join(out, f.replace(".png", ".jpg"))
        Image.open(os.path.join(src, f)).convert("RGB").save(p, quality=92)
        jpgs.append(p)

    # tags from the saved handle list only
    people, venues = handles()
    shows, per = picked["shows"], CFG["per_slide"]
    tags = [[] for _ in jpgs]
    candidates = [[] for _ in jpgs]  # names with no saved handle: the Cloudflare timer looks these up before posting
    used, n = set(), 0
    for i, s in enumerate(shows):
        slide, row = 1 + i // per, i % per
        if slide >= len(tags):
            continue
        y_name, y_venue = CFG["row"](row)
        for kind, name, handle, y in (("person", s["who"], find(s["who"] + " " + s["title"], people), y_name),
                                      ("venue", re.sub(r"\s*\(.*?\)", "", s["venue"]).strip(), find(s["venue"], venues), y_venue)):
            if handle:
                if handle not in used and n < 20:
                    tags[slide].append({"username": handle, "x": 0.5, "y": round(y, 3)})
                    used.add(handle); n += 1
            elif lookup_ok(kind, name):
                candidates[slide].append({"kind": kind, "name": name, "x": 0.5, "y": round(y, 3)})

    # Reel: each slide centred on a 1080x1920 canvas in its own background colour, crossfaded
    d_cover, d_list, d_close = CFG["durations"]
    durs = [d_cover] + [d_list] * (len(jpgs) - 1)
    if CFG["closing"]:
        durs[-1] = d_close
    X = 0.4
    inputs, filt, labels = [], [], []
    for i, (p, d) in enumerate(zip(jpgs, durs)):
        r, g, b = Image.open(p).convert("RGB").getpixel((4, 4))
        inputs += ["-loop", "1", "-framerate", "30", "-t", str(d), "-i", p]
        filt.append(f"[{i}:v]scale=1080:1350,pad=1080:1920:0:285:color=0x{r:02x}{g:02x}{b:02x},setsar=1,format=yuv420p,fps=30[s{i}]")
    prev, offset = "s0", 0.0
    for i in range(1, len(jpgs)):
        offset += durs[i - 1] - X
        filt.append(f"[{prev}][s{i}]xfade=transition=fade:duration={X}:offset={offset:.2f}[x{i}]")
        prev = f"x{i}"
    total = sum(durs) - X * (len(durs) - 1)
    mp4 = os.path.join(out, "reel.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs,
                    "-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-filter_complex", ";".join(filt), "-map", f"[{prev}]", "-map", f"{len(jpgs)}:a",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
                    "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", mp4], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", mp4, "-frames:v", "1", "-q:v", "3",
                    os.path.join(out, "cover.jpg")], check=True)

    base = f"https://{DOMAIN}/ig/weekend/{fri}"
    created = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    caption = info["caption"]
    car = {"id": f"carousel-{fri}", "created": created, "type": "carousel", "weekend": fri,
           "images": [f"{base}/{os.path.basename(p)}" for p in jpgs], "tags": tags, "candidates": candidates,
           "lookup_rules": {"min_followers": 5000, "min_posts": 100}, "caption": caption, "shows": info["shows"]}
    reel = {"id": f"reel-{fri}", "created": created, "type": "reel", "weekend": fri,
            "video": f"{base}/reel.mp4", "cover": f"{base}/cover.jpg", "images": [], "caption": caption}
    json.dump(car, open(os.path.join(out, "carousel.json"), "w"), ensure_ascii=False, indent=1)
    json.dump(reel, open(os.path.join(out, "reel.json"), "w"), ensure_ascii=False, indent=1)
    for kind, m in (("carousel", car), ("reel", reel)):
        json.dump({"id": m["id"], "created": created, "manifest": f"{base}/{kind}.json"},
                  open(os.path.join(OUT_BASE, f"latest-{kind}.json"), "w"))

    # keep the two newest weekends only
    weeks = sorted(d for d in os.listdir(OUT_BASE) if re.fullmatch(r"\d{4}-\d\d-\d\d", d))
    for d in weeks[:-2]:
        shutil.rmtree(os.path.join(OUT_BASE, d))

    print(json.dumps({"weekend": fri, "slides": len(jpgs), "reel_seconds": round(total, 1), "shows": info["shows"],
                      "dropped_by_word_filter": picked.get("dropped", 0), "tags": [t["username"] for s in tags for t in s],
                      "to_look_up": [c["name"] for s in candidates for c in s]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
