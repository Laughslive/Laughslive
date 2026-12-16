#!/usr/bin/env python3
"""Read the show calendars of the SeatEngine comedy clubs in data/seatengine_venues.json.

    python3 tools/fetch_seatengine.py

Every SeatEngine events page carries its full show list as schema.org data (one entry per
showtime, with the exact start time and ticket link). This reads it, adds the room label
from the page (Lounge, The Cellar, ...), and writes data/seatengine.json. Runs without Claude.

If a club's page can't be read this time, its shows from the last good read are kept,
so a temporary outage never removes listings (the site's NEVER DROP rule).
"""
import datetime, html, json, os, re, sys, time, urllib.request
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(ROOT, "data", "seatengine_venues.json")
OUT = os.path.join(ROOT, "data", "seatengine.json")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

TZ = {"DC": "America/New_York", "ATL": "America/New_York", "PHL": "America/New_York", "CLE": "America/New_York",
      "DET": "America/Detroit", "MIA": "America/New_York", "IND": "America/Indiana/Indianapolis", "AUS": "America/Chicago",
      "STL": "America/Chicago", "MSP": "America/Chicago", "SEA": "America/Los_Angeles", "SAN": "America/Los_Angeles",
      "PHX": "America/Phoenix", "LA": "America/Los_Angeles", "SFO": "America/Los_Angeles", "NYC": "America/New_York"}

# Not comedy shows for the listings (owner's rules): classes, open mics, magic, private/off-site events...
SKIP = re.compile(r"open mic|\bclass(es)?\b|workshop|comedy school|graduation|gift card|private event|walking tour|"
                  r"\bmagic\b|magician|hypno|drag brunch|bingo|trivia|karaoke|auditions?\b|\bmic night\b", re.I)
SKIP_LABELS = {"comedy school", "walking tour"}
IMPROV = re.compile(r"improv|sketch|murder mystery|clue christmas|whose line", re.I)
PODCAST = re.compile(r"podcast|live taping|in conversation", re.I)
NOT_A_NAME = re.compile(r"comedy|show|night|showcase|christmas|holiday|new year|special|live|presents|festival|"
                        r"battle|roast|brunch|hour|stand|series|edition|party|tour|the |\bof\b|\band\b|&|!|\?|\d", re.I)


def venue_cities():
    page = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    out = {}
    for m in re.finditer(r'\b(\w+):\{n:"(?:[^"\\]|\\.)*"[^{}]*?\bc:"([A-Z]{2,3})"', page[page.index("const V={"):]):
        out.setdefault(m.group(1), m.group(2))
    return out


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-US"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")


def plain(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def page_items(doc):
    """show id -> (labels, event page id) from the page's event cards."""
    out = {}
    for chunk in doc.split('class="event-list-item')[1:]:
        labels = [plain(x) for x in re.findall(r'class="event-label"[^>]*>(.*?)</span>', chunk, re.S)]
        ev = re.search(r'href="(?:https?://[^"/]+)?/events/(\d+)"', chunk)
        for sid in re.findall(r'/shows/(\d+)', chunk):
            out[sid] = (labels, ev.group(1) if ev else None)
    return out


def looks_like_name(t):
    words = t.split()
    return 2 <= len(words) <= 4 and not NOT_A_NAME.search(t) and all(w[:1].isupper() for w in words if w[:1].isalpha())


def performer(title):
    """The headliner's name when the show is named after one ("Kyle Kinane", "Ania Magliano: Peach Fuzz")."""
    if ":" in title:
        before, after = (p.strip() for p in title.split(":", 1))
        return before if looks_like_name(before) else after if looks_like_name(after) else ""
    return title if looks_like_name(title) else ""


SMALL = {"and", "of", "the", "at", "in", "on", "with", "a", "an", "for", "to", "vs"}


def fix_caps(t):
    """Some clubs write every name in capitals ("DAMON DARLING"); the site uses normal case."""
    letters = [c for c in t if c.isalpha()]
    if not letters or sum(c.isupper() for c in letters) < 0.8 * len(letters):
        return t
    out = []
    for i, w in enumerate(t.split(" ")):
        lw = w.lower()
        if i and lw in SMALL:
            out.append(lw)
        elif len(w) <= 3 and w.isalpha() and w not in ("THE", "AND", "MAN", "BIG", "JAY", "LIL", "KID", "DAD", "MOM", "ONE", "TWO"):
            out.append(w)  # NYE, DJ, SNL, XL ...
        else:
            out.append("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")))
    return " ".join(out)


def read_venue(key, conf, city):
    doc = get(conf["url"])
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)
    if not m:
        raise RuntimeError("no show data on the page")
    data = json.loads(m.group(1))
    events = data.get("Events") or []
    if not events:
        raise RuntimeError("show list is empty")
    base = re.match(r"https?://[^/]+", conf["url"]).group(0)
    cards = page_items(doc)
    tz = ZoneInfo(TZ.get(city, "America/New_York"))
    today = datetime.datetime.now(tz).date().isoformat()
    shows = []
    for e in events:
        name = plain(e.get("name"))
        desc = e.get("description") or ""
        if not name or SKIP.search(name) or "These events are at" in desc[:400]:
            continue
        try:
            start = datetime.datetime.fromisoformat(e["startDate"].replace("Z", "+00:00")).astimezone(tz)
        except Exception:
            continue
        date = start.date().isoformat()
        if date < today:
            continue
        sid = (re.search(r"/shows/(\d+)", e.get("url") or "") or [None, None])[1]
        labels, ev_id = cards.get(sid, ([], None))
        if any(l.lower() in SKIP_LABELS for l in labels):
            continue
        vkey, suffix = key, ""
        for lab in labels:
            if lab in conf.get("venue_labels", {}):
                vkey = conf["venue_labels"][lab]
            if lab in conf.get("rooms", {}):
                suffix = conf["rooms"][lab]
        title = fix_caps(re.sub(r"^\s*special event\s*[:\-–]\s*", "", name, flags=re.I))
        for pre, suf in conf.get("prefixes", {}).items():
            mm = re.match(r"\s*" + re.escape(pre) + r"\s*[:\-–]\s*", title, re.I)
            if mm:
                title, suffix = title[mm.end():].strip(), suf
                break
        who = performer(title)
        typ = "P" if PODCAST.search(title) else "I" if IMPROV.search(title) else "S"
        url = f"{base}/events/{ev_id}" if ev_id else (e.get("url") or conf["url"])
        flags = ["out"] if any("sold out" in l.lower() for l in labels) else []
        shows.append({"venue": vkey, "date": date, "time": start.strftime("%H:%M"), "title": title + suffix,
                      "who": who, "type": typ, "url": url, "flags": flags})
    return shows


def main():
    conf = json.load(open(CONF, encoding="utf-8"))["venues"]
    old = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {"venues": {}}
    cities = venue_cities()
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    result = {"fetched": now, "venues": {}}
    report = []
    for key, c in conf.items():
        try:
            shows = read_venue(key, c, cities.get(key, ""))
            result["venues"][key] = {"ok": True, "read": now, "shows": shows}
            report.append(f"{key}: {len(shows)} showtimes")
        except Exception as e:
            prev = old.get("venues", {}).get(key, {})
            today = datetime.date.today().isoformat()
            kept = [s for s in prev.get("shows", []) if s["date"] >= today]
            result["venues"][key] = {"ok": False, "read": prev.get("read"), "error": str(e)[:200], "shows": kept}
            report.append(f"{key}: COULD NOT READ ({str(e)[:80]}); kept {len(kept)} from {prev.get('read') or 'never'}")
        time.sleep(1.5)
    json.dump(result, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("\n".join(report))
    bad = [k for k, v in result["venues"].items() if not v["ok"]]
    if len(bad) == len(conf):
        sys.exit("No SeatEngine page could be read.")


if __name__ == "__main__":
    main()
