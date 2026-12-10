#!/usr/bin/env python3
"""Make the weekly Instagram "This weekend" carousel for LaughsLive.

  python3 tools/social/weekend_carousel.py [YYYY-MM-DD]

Picks up to 12 big comedy shows for the coming Friday–Sunday (the weekend on or after the
given date, default today) from index.html, then writes 1080x1350 PNG slides and a caption
to social/out/<friday>/ (not committed). Slide 1 is the cover, then list slides (4 shows
each), then a closing "laughslive.com" slide. Reads index.html with node, like
build_pages.py does. Fonts (Bungee + Figtree, SIL OFL) live in tools/social/fonts/.
"""
import datetime, json, os, re, subprocess, sys, tempfile
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from build_pages import strip_blocks  # noqa: E402

W, H = 1080, 1350
BG, BG_HI = (10, 14, 34), (30, 36, 88)
INK, MUTED, PINK, CYAN, CARD, CARD_LINE = (238, 240, 255), (154, 163, 201), (255, 62, 165), (60, 200, 255), (12, 17, 42), (122, 42, 102)
PER_SLIDE = 4
FONTS = os.path.join(HERE, "fonts")


def bungee(size):
    return ImageFont.truetype(os.path.join(FONTS, "Bungee-Regular.ttf"), size)


def figtree(size, weight="Medium"):
    f = ImageFont.truetype(os.path.join(FONTS, "Figtree-Variable.ttf"), size)
    f.set_variation_by_name(weight)
    return f


def all_shows():
    src = strip_blocks(open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())
    js = src[src.rindex("<script>") + 8: src.rindex("</script>")]
    js = js[: js.index("function render")] + r"""
console.log(JSON.stringify({names: CITY_NAME, shows: SHOWS.filter(s=>s.d>=todayStr).map(s=>({
  d:s.d, t:s.t, title:s.title, who:s.who||"", vk:s.vk, venue:s.v.n, area:s.v.area||"", b:s.v.b||"", lng:s.v.lng,
  city:s.city, type:s.type, headliner:!!s.headliner, flags:s.flags||[]}))}));
"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
    try:
        return json.loads(subprocess.check_output(["node", f.name], text=True))
    finally:
        os.unlink(f.name)


def fold(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def tracked_comedians():
    """The tour-pass list in tools/update/east.md ("Check at least: A, B, ... plus any other")."""
    try:
        txt = open(os.path.join(ROOT, "tools", "update", "east.md"), encoding="utf-8").read()
        m = re.search(r"Check at least:(.*?)plus any other", txt, re.S)
        names = re.sub(r"\([^)]*\)", "", m.group(1)).split(",")
        out = []
        for n in names:
            out += [fold(x) for x in n.split("/")]
        return [n for n in out if len(n) > 3]
    except Exception:
        return []


def display_name(s):
    """What goes in big letters: the comic's name when there is one, else the show title."""
    who = s["who"].strip()
    if who and "," not in who and len(who) <= 28 and s["headliner"] and fold(s["venue"]) not in fold(who):
        return who
    t = re.sub(r"\s*\((?:18|21)\+?\s*\)|\s*-\s*(?:18|21)\+.*$", "", s["title"]).strip()
    if len(t) > 30:
        parts = [p for p in re.split(r"\s*[:|–—]\s*|\s+-\s+", t) if len(p) > 3]
        short = [p for p in parts if len(p) <= 30]
        t = max(short, key=len) if short else (parts[0] if parts else t)
    return t


def pick(data, fri):
    sun = fri + datetime.timedelta(days=2)
    tracked = tracked_comedians()
    cands = []
    for s in data["shows"]:
        if not (fri.isoformat() <= s["d"] <= sun.isoformat()):
            continue
        k = " " + fold(s["title"] + " " + s["who"]).replace(fold(s["venue"]), " ") + " "
        score = (4 if any(" " + n + " " in k for n in tracked) else 0) + (2 if s["headliner"] else 0) \
            + (1 if s["vk"].startswith("tm_") else 0) + (1 if "fest" in s["flags"] else 0) + (1 if s["t"] else 0)
        if score >= 2:
            cands.append((score, s))
    cands.sort(key=lambda x: (-x[0], x[1]["d"], x[1]["t"] or "99"))
    out, per_city, seen = [], {}, set()
    for _, s in cands:
        sig = fold(display_name(s))
        if sig in seen or per_city.get(s["city"], 0) >= 2:
            continue
        seen.add(sig); per_city[s["city"]] = per_city.get(s["city"], 0) + 1; out.append(s)
        if len(out) == 12:
            break
    return sorted(out, key=lambda s: (s["d"], s["t"] or "99"))


def background():
    """Dark navy with a soft lighter glow up top, like the site."""
    base = Image.new("RGB", (W, H), BG)
    mask = Image.radial_gradient("L").resize((W * 2, H * 2)).crop((W // 2, H // 2 - 500, W // 2 + W, H // 2 - 500 + H))
    mask = mask.point(lambda v: int((255 - v) * 0.85))
    base.paste(Image.new("RGB", (W, H), BG_HI), (0, 0), mask)
    return base


def glow(im, draw_fn, color, radius=12, strength=0.75):
    layer = Image.new("L", im.size, 0)
    draw_fn(ImageDraw.Draw(layer))
    layer = layer.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: int(v * strength))
    im.paste(Image.new("RGB", im.size, color), (0, 0), layer)


def bulbs(im):
    xs = list(range(36, W, 48))
    for color, sel in ((CYAN, xs[0::2]), (PINK, xs[1::2])):
        glow(im, lambda d: [d.ellipse((x - 10, 44, x + 10, 64), fill=255) for x in sel], color, 9, 0.9)
    d = ImageDraw.Draw(im)
    for i, x in enumerate(xs):
        d.ellipse((x - 9, 45, x + 9, 63), fill=CYAN if i % 2 == 0 else PINK)


def text_glow(im, xy, text, font, color, radius=12, strength=0.55, anchor="la"):
    glow(im, lambda d: d.text(xy, text, font=font, fill=255, anchor=anchor), color, radius, strength)
    ImageDraw.Draw(im).text(xy, text, font=font, fill=color, anchor=anchor)


def footer(im, idx, total):
    d = ImageDraw.Draw(im)
    f = bungee(36)
    d.text((98, 1236), "LAUGHS", font=f, fill=INK)
    d.text((98 + d.textlength("LAUGHS", font=f), 1236), "LIVE", font=f, fill=PINK)
    d.text((982, 1238), f"{idx} / {total}" + (" →" if idx < total else ""), font=figtree(34, "SemiBold"), fill=MUTED, anchor="ra")


def wrap(d, text, font, maxw):
    lines, line = [], ""
    for w_ in text.split():
        if line and d.textlength(line + " " + w_, font=font) > maxw:
            lines.append(line); line = w_
        else:
            line = (line + " " + w_).strip()
    return lines + [line]


def fit(d, text, mk, size, maxw, minsize):
    while size > minsize and d.textlength(text, font=mk(size)) > maxw:
        size -= 2
    f = mk(size)
    if d.textlength(text, font=f) > maxw:
        while text and d.textlength(text + "…", font=f) > maxw:
            text = text[:-1]
        text = text.rstrip() + "…"
    return text, f


def headline(im, lines, y, maxsize=112, maxw=884):
    """Big Bungee lines; (text, color) pairs, all at one size that fits the widest line."""
    d = ImageDraw.Draw(im)
    size = maxsize
    while size > 60 and max(d.textlength(t, font=bungee(size)) for t, _ in lines) > maxw:
        size -= 2
    f = bungee(size)
    for t, c in lines:
        text_glow(im, (98, y), t, f, c, 14, 0.5)
        y += int(size * 1.08)
    return y


def cover(datestr, shows, cities, total):
    im = background(); bulbs(im)
    text_glow(im, (98, 190), f"FRI–SUN · {datestr}", bungee(44), CYAN, 10, 0.6)
    y = headline(im, [("THIS", INK), ("WEEKEND'S", INK), ("BIG COMEDY", PINK), ("SHOWS", PINK)], 272)
    d = ImageDraw.Draw(im)
    names = [display_name(s) for s in shows if s["headliner"] and s["who"]][:3] or [display_name(s) for s in shows[:3]]
    sub = ", ".join(names) + f" & more in {cities} cities. Swipe for the big shows →"
    f = figtree(46, "Medium")
    y += 48
    for line in wrap(d, sub, f, 884):
        d.text((98, y), line, font=f, fill=MUTED); y += 66
    footer(im, 1, total)
    return im


def fmt_day(s):
    day = datetime.date.fromisoformat(s["d"])
    out = f"{day:%a} {day:%b} {day.day}".upper()
    if s["t"]:
        h, m = map(int, s["t"].split(":"))
        out += f" · {h % 12 or 12}{':%02d' % m if m else ''} {'PM' if h >= 12 else 'AM'}"
    else:
        out += " · TIME TBA"
    return out


def place(s, names):
    """The venue's town (e.g. "Manhattan", "Bridgeport", "Las Vegas"), without the state."""
    town = re.sub(r",\s*[A-Z]{2}$", "", s["b"] or "").strip()
    return town if len(town) > 2 else (s["area"] or names.get(s["city"], ""))


def listing(shows, names, idx, total):
    im = background(); bulbs(im)
    d = ImageDraw.Draw(im)
    y = 150
    for s in shows:
        box = (98, y, 982, y + 232)
        glow(im, lambda dd: dd.rounded_rectangle(box, radius=26, outline=255, width=6), PINK, 12, 0.35)
        d.rounded_rectangle(box, radius=26, fill=CARD, outline=CARD_LINE, width=3)
        d.text((140, y + 34), fmt_day(s), font=bungee(30), fill=PINK)
        t, f = fit(d, display_name(s).upper(), bungee, 50, 800, 30)
        d.text((140, y + 80), t, font=f, fill=INK)
        v, f2 = fit(d, f"{s['venue']} · {place(s, names)}", lambda z: figtree(z, "Medium"), 34, 800, 24)
        d.text((140, y + 160), v, font=f2, fill=MUTED)
        y += 256
    footer(im, idx, total)
    return im


def closing(n_all, total):
    im = background(); bulbs(im)
    y = headline(im, [("EVERY SHOW", INK), ("THIS WEEKEND,", INK), ("ONE LIST", PINK)], 270, 88)
    d = ImageDraw.Draw(im)
    f = figtree(46, "Medium")
    y += 40
    for line in wrap(d, f"{n_all} comedy shows in 34 U.S. cities this weekend, with times and tickets straight from the venues.", f, 884):
        d.text((98, y), line, font=f, fill=MUTED); y += 66
    y += 50
    pf = bungee(56)
    pw = d.textlength("LAUGHSLIVE.COM", font=pf) + 112
    pill = (98, y, 98 + pw, y + 140)
    glow(im, lambda dd: dd.rounded_rectangle(pill, radius=70, fill=255), PINK, 16, 0.6)
    d.rounded_rectangle(pill, radius=70, fill=PINK)
    d.text((98 + pw / 2, y + 72), "LAUGHSLIVE.COM", font=pf, fill=INK, anchor="mm")
    d.text((98, y + 186), "Link in bio", font=figtree(42, "Medium"), fill=MUTED)
    footer(im, total, total)
    return im


def main():
    today = datetime.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else datetime.date.today()
    fri = today + datetime.timedelta(days=(4 - today.weekday()) % 7)
    sun = fri + datetime.timedelta(days=2)
    data = all_shows()
    shows = pick(data, fri)
    if len(shows) < 3:
        sys.exit(f"Only {len(shows)} shows for the weekend of {fri}; not making a carousel.")
    n_all = sum(1 for s in data["shows"] if fri.isoformat() <= s["d"] <= sun.isoformat())
    datestr = (f"{fri:%b} {fri.day}–{sun.day}" if fri.month == sun.month else f"{fri:%b} {fri.day}–{sun:%b} {sun.day}").upper()
    names = data["names"]
    cities = len({s["city"] for s in shows})
    chunks = [shows[i:i + PER_SLIDE] for i in range(0, len(shows), PER_SLIDE)]
    total = len(chunks) + 2
    out = os.path.join(ROOT, "social", "out", fri.isoformat())
    os.makedirs(out, exist_ok=True)
    for f_ in os.listdir(out):
        if re.fullmatch(r"slide\d+\.png", f_):
            os.unlink(os.path.join(out, f_))
    files = [os.path.join(out, "slide1.png")]
    cover(datestr, shows, cities, total).save(files[0])
    for i, ch in enumerate(chunks):
        p = os.path.join(out, f"slide{i + 2}.png")
        listing(ch, names, i + 2, total).save(p); files.append(p)
    p = os.path.join(out, f"slide{total}.png")
    closing(n_all, total).save(p); files.append(p)
    by_lng = sorted(shows, key=lambda s: s["lng"])
    frm, to = names.get(by_lng[-1]["city"], ""), names.get(by_lng[0]["city"], "")
    heads = [display_name(s) for s in shows if s["headliner"] and s["who"]][:3]
    pretty = (f"{fri:%b} {fri.day} – {sun.day}" if fri.month == sun.month else f"{fri:%b} {fri.day} – {sun:%b} {sun.day}")
    caption = (f"This weekend in comedy ({pretty}): {', '.join(heads)} and more, in {cities} cities"
               f"{' from ' + frm + ' to ' + to if frm != to else ''} 🎤 Swipe for the big shows, then find every show near you "
               f"at the link in bio (laughslive.com). Tag who you're bringing 👇\n\n"
               "#comedy #standupcomedy #standup #comedyshow #livecomedy #comedian #weekendplans #thingstodo")
    open(os.path.join(out, "caption.txt"), "w").write(caption + "\n")
    print(json.dumps({"weekend": fri.isoformat(), "files": files, "caption": caption, "weekend_total": n_all,
                      "shows": [f"{s['d']} {s['t'] or 'TBA'} {display_name(s)} | {s['title']} @ {s['venue']}, {place(s, names)}" for s in shows]},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
