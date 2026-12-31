#!/usr/bin/env python3
"""Build LaughsLive's city pages, sitemap and robots.txt from index.html.

Run from the repository root after index.html has been updated:
    python3 tools/build_pages.py

It is safe to run repeatedly: blocks it inserts are wrapped in
<!--ll:NAME--> ... <!--/ll:NAME--> markers and replaced on each run.
Optional snippets (analytics, Google Search Console tag) go in
tools/head_extra.html; its contents are added to every page's <head>.
"""
import datetime, html, json, os, re, subprocess, sys, tempfile

SITE = "https://laughslive.com"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The city list lives in data/cities.json (shared with the Ticketmaster scripts).
_CFG = json.load(open(os.path.join(ROOT, "data", "cities.json"), encoding="utf-8"))
INTROS = json.load(open(os.path.join(ROOT, "data", "city_intros.json"), encoding="utf-8")) if os.path.exists(os.path.join(ROOT, "data", "city_intros.json")) else {}
CITIES = [(c["code"], c["slug"], c["name"], c["short"], c["nearby"]) for c in _CFG["cities"]]
REGIONS = [(r, sorted([c["code"] for c in _CFG["cities"] if c["region"] == r],
                      key=lambda k: next(x["name"] for x in _CFG["cities"] if x["code"] == k)))
           for r in _CFG["regions"]]
BY = {c[0]: c for c in CITIES}

def block(name, content):
    return f"<!--ll:{name}-->{content}<!--/ll:{name}-->"

def put_block(page, name, content, before):
    """Replace an existing marked block, or insert it before the `before` string."""
    pat = re.compile(r"<!--ll:%s-->.*?<!--/ll:%s-->" % (name, name), re.S)
    new = block(name, content)
    if pat.search(page):
        return pat.sub(lambda m: new, page, count=1)
    i = page.index(before)
    return page[:i] + new + "\n" + page[i:]

def strip_blocks(page):
    return re.sub(r"<!--ll:(\w+)-->.*?<!--/ll:\1-->\n?", "", page, flags=re.S)

def city_shows():
    """Run the page's own data code in node and return upcoming shows per city."""
    src = strip_blocks(open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())
    start = src.rindex("<script>") + len("<script>")
    js = src[start: src.rindex("</script>")]
    js = js[: js.index("function render")]
    days = sorted({d for st in STORIES for d in re.findall(r"\{\{DAY:(\d{4}-\d\d-\d\d)\}\}",
                   open(os.path.join(ROOT, "tools", "pages", "stories", st[0] + ".html"), encoding="utf-8").read())})
    js += r"""
const out={};
for(const c in CENTER){
  out[c]=SHOWS.filter(s=>miles(CENTER[c],[s.v.lat,s.v.lng])<=RADIUS&&s.d>=todayStr)
    .sort((a,b)=>(a.d+a.t).localeCompare(b.d+b.t)).slice(0,40)
    .map(s=>({d:s.d,t:s.t,title:s.title,who:s.who,venue:s.v.n,area:s.v.area,b:s.v.b}));
  // Venues with the most upcoming shows, for the "Comedy clubs" section.
  const vs={};
  SHOWS.filter(s=>miles(CENTER[c],[s.v.lat,s.v.lng])<=RADIUS&&s.d>=todayStr).forEach(s=>{
    const k=s.v.n+"|"+s.v.area;(vs[k]??={n:s.v.n,area:s.v.area,b:s.v.b,count:0,site:(typeof SITES!=="undefined"&&SITES[s.vk])||s.v.site||""}).count++;
  });
  out["_clubs_"+c]=Object.values(vs).sort((a,b)=>b.count-a.count).slice(0,15);
}
const cityOf=s=>{let best=null,bd=1e9;for(const c in CENTER){const m=miles(CENTER[c],[s.v.lat,s.v.lng]);if(m<=RADIUS&&m<bd){bd=m;best=c}}return best};
const row=s=>{const L=ticketLink(s);return {d:s.d,t:s.t,title:s.title,who:s.who,venue:s.v.n,area:s.v.area,b:s.v.b,city:cityOf(s),href:L.href,label:L.label}};
// Every show on the dates that stories ask for ({{DAY:YYYY-MM-DD}}).
out._days_={};for(const day of __DAYS__)out._days_[day]=SHOWS.filter(s=>s.d===day&&s.d>=todayStr).sort((x,y)=>(x.t).localeCompare(y.t)).map(row);
console.log(JSON.stringify(out));
""".replace("__DAYS__", json.dumps(days))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
        path = f.name
    try:
        return json.loads(subprocess.check_output(["node", path], text=True))
    finally:
        os.unlink(path)

def fmt_when(d, t):
    if not t:
        dt = datetime.datetime.strptime(d, "%Y-%m-%d")
        return dt.strftime("%a, %b ") + str(dt.day) + " · time TBA"
    dt = datetime.datetime.strptime(d + " " + t, "%Y-%m-%d %H:%M")
    return dt.strftime("%a, %b ") + str(dt.day) + " · " + dt.strftime("%I:%M %p").lstrip("0")

def static_list(code, shows):
    name = BY[code][2]
    items = "".join(
        f"<li><b>{html.escape(s['title'])}</b> — {fmt_when(s['d'], s['t'])} — "
        f"{html.escape(s['venue'])}, {html.escape(s['area'])}</li>" for s in shows)
    return (f'<section class="seo-list"><h2>Upcoming comedy shows in {html.escape(name)}</h2>'
            f"<ul>{items}</ul></section>")

def clubs_html(code, clubs):
    """'Comedy clubs in <city>': the venues with the most upcoming shows (helps 'comedy clubs <city>' searches)."""
    if not clubs:
        return ""
    name = BY[code][2]
    def item(v):
        label = html.escape(v["n"])
        if v.get("site"):
            label = f'<a href="{html.escape(v["site"])}" rel="noopener">{label}</a>'
        return f"<li>{label} <span>· {html.escape(v['area'])} · {v['count']} upcoming show{'s' if v['count'] != 1 else ''}</span></li>"
    return ('<section class="cityclubs" style="max-width:70ch;margin:28px auto 0;padding:0 16px;color:var(--muted)">'
            '<style>.cityclubs ul{margin:6px 0 0;padding-left:18px;columns:2 260px;column-gap:28px}.cityclubs li{margin:3px 0;break-inside:avoid}'
            '.cityclubs a{color:var(--ink);font-weight:600}.cityclubs span{font-size:14px}</style>'
            f'<h2 style="font-size:1.05rem;color:var(--ink);margin:0">Comedy clubs and venues in {html.escape(name)}</h2>'
            f'<ul>{"".join(item(v) for v in clubs)}</ul></section>')

def nav_html(current=None):
    groups = []
    for region, codes in REGIONS:
        links = " · ".join(
            (f"<b>{html.escape(BY[c][2])}</b>" if c == current else
             f'<a href="/{BY[c][1]}/">{html.escape(BY[c][2])}</a>') for c in codes)
        groups.append(f"<p><span>{region}:</span> {links}</p>")
    home = "" if current is None else ' · <a href="/">All cities</a>'
    sub = ("mailto:shows@laughslive.com?subject=Show%20submission&body=Comedian(s)%3A%0AVenue%3A%0ACity%3A%0A"
           "Date%20and%20time%3A%0ATicket%20link%3A%0A")
    groups.append(f'<p class="sitelinks"><a href="/stories/">Stories</a> · <a href="/guides/">Guides</a> · '
                  '<a href="/guides/comedy-festivals-2027/">2027 comedy festivals</a> · <a href="/about/">About &amp; contact</a> · <a href="{sub}">Submit a show</a>'
                  ' · <a href="/privacy/">Privacy</a></p>')
    return ('<nav class="citylinks" aria-label="Comedy shows by city"><style>'
            ".citylinks{margin-top:36px;font-size:14px;color:var(--muted)}"
            ".citylinks h2{font-size:15px;margin:0 0 6px;color:var(--ink)}"
            ".citylinks p{margin:4px 0}.citylinks span{font-weight:600}"
            ".citylinks a{color:var(--accent)}.citylinks b{color:var(--ink)}"
            ".citylinks .sitelinks{margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}"
            f"</style><h2>Comedy shows by city{home}</h2>{''.join(groups)}</nav>")

def head_html(title, desc, url):
    extra = ""
    p = os.path.join(ROOT, "tools", "head_extra.html")
    if os.path.exists(p):
        extra = open(p, encoding="utf-8").read().strip()
    e = html.escape
    return (f'<link rel="canonical" href="{url}">'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="LaughsLive">'
            f'<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">'
            f'<meta property="og:url" content="{url}"><meta name="twitter:card" content="summary">'
            '<meta property="og:image" content="https://laughslive.com/icons/icon-512.png">'
            '<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#0A0E22">'
            '<link rel="icon" href="/favicon.ico" sizes="48x48">'
            '<link rel="icon" type="image/png" sizes="96x96" href="/icons/favicon-96.png">'
            '<link rel="icon" type="image/png" sizes="32x32" href="/icons/favicon-32.png">'
            '<link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png">'
            '<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">'
            '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-title" content="LaughsLive">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
            '<script>window.LL_SITE=1;if("serviceWorker"in navigator)addEventListener("load",()=>navigator.serviceWorker.register("/sw.js").catch(()=>{}))</script>'
            '<script defer src="/install.js"></script>'
            f"{extra}")

# Pages with too few listings are kept out of Google's index (and the sitemap) until they fill up.
MIN_CITY_SHOWS = 3
NOINDEX = '<meta name="robots" content="noindex,follow">'

# Guides: hand-written articles in tools/pages/guides/<slug>.html, published at /guides/<slug>/.
# (slug, title, description, city code or None). A city guide is linked from that city's page.
# {{UPCOMING:NYC}} in a guide or story becomes that city's next 10 shows.
GUIDES = [
    ("comedy-festivals-2027", "Comedy Festivals 2027: U.S. Dates, Lineups & Tickets | LaughsLive",
     "The big U.S. comedy festivals of 2027: confirmed dates for SF Sketchfest, SXSW Comedy and the New York Comedy Festival, "
     "which festivals are taking 2027 off, and when the others usually happen.", None),
    ("comedy-clubs-new-york-city", "New York City Comedy Clubs: A Guide to Live Stand-Up in NYC | LaughsLive",
     "A guide to stand-up in New York City: the famous Manhattan clubs, Brooklyn's alt-comedy rooms, the big theaters, "
     "New Jersey and Long Island clubs, plus tips on drink minimums, phones and getting in.", "NYC"),
    ("comedy-clubs-los-angeles", "Los Angeles Comedy Clubs: A Guide to Live Comedy in L.A. | LaughsLive",
     "A guide to live comedy in Los Angeles: the Sunset Strip clubs, the Hollywood Improv, Largo and the Groundlings, "
     "the Improv clubs around Southern California, and tips for getting the most out of a night.", "LA"),
    ("comedy-clubs-chicago", "Chicago Comedy Clubs: Stand-Up, Improv & Sketch Guide | LaughsLive",
     "A guide to comedy in Chicago: the improv and sketch theaters that made the city famous, the stand-up clubs, "
     "the big theaters and the suburban clubs, with tips for planning a night out.", "CHI"),
]

# Stories: dated articles in tools/pages/stories/<slug>.html, published at /stories/<slug>/. Newest first.
# (slug, title, description, published date, feature-until date or None). Until feature-until, a story shows in the
# "Latest stories" box on the home and city pages; it stays on /stories/ for good.
# {{DAY:2026-12-31}} in a story becomes every show on that date, grouped by city, with ticket links.
STORIES = [
    ("first-comedy-club-show-guide", "Going to a Comedy Club for the First Time? Here's What to Expect",
     "A first-timer's guide to comedy clubs: headliner shows vs. showcases, two-item minimums, phone pouches, age "
     "limits, seating and a checklist, plus shows to see on Saturday, January 9.", "2026-12-31", "2027-01-28"),
    ("sf-sketchfest-2027-guide", "SF Sketchfest 2027: What to Know Before You Go",
     "SF Sketchfest returns January 14-31, 2027, with 230+ shows: Martin Short, a Broad City tribute, Stella at 30, club "
     "shows at Cobb's and Punch Line, and tips for planning a trip.", "2026-12-24", "2027-01-31"),
    ("comedy-shows-january-2027", "January 2027 in Comedy: The Biggest Shows Coming Up Across the U.S.",
     "The biggest comedy shows of January 2027: John Mulaney's nine-venue NYC run, Dave Chappelle in Milwaukee, arena "
     "shows, big theater tours, Las Vegas headliners and SF Sketchfest.", "2026-12-24", "2027-01-31"),
    ("new-years-eve-comedy-shows-2026", "New Year's Eve 2026 Comedy Shows: Where to Laugh Into 2027",
     "Where to see stand-up on New Year's Eve 2026: club shows with a midnight toast, big-name theater sets and "
     "early shows that get you out before midnight, city by city.", "2026-12-13", "2026-12-31"),
]

GUIDE_CSS = """.upcoming{list-style:none;padding:0!important}.upcoming li{border-left:3px solid var(--accent);padding:2px 0 2px 12px;margin:10px 0!important}
.upcoming .when{color:var(--accent);font-weight:700;font-size:14px}.upcoming .where{color:var(--muted);font-size:14px}
.fest{border:1px solid var(--line);background:var(--surface);border-radius:12px;padding:14px 16px;margin:14px 0}
.fest h3{margin:0 0 4px;font-size:18px}.fest .meta{color:var(--bulb);font-weight:700;font-size:15px;margin:0 0 6px}
.fest p{margin:6px 0}.guides{padding-left:18px!important}.guides li{margin:10px 0!important}.guides span{display:block;color:var(--muted);font-size:14px}
.toplinks{margin:0;font-size:14px;font-weight:600}.toplinks a{color:var(--bulb)}"""

def toplinks_html():
    return ('<p class="toplinks" style="margin:0;font-size:14px;font-weight:600"><a href="/stories/" style="color:var(--bulb)">Stories</a>'
            ' · <a href="/guides/" style="color:var(--bulb)">Guides</a> · <a href="/guides/comedy-festivals-2027/" '
            'style="color:var(--bulb)">2027 festivals</a></p>')

def nice_date(d):
    dt = datetime.date.fromisoformat(d)
    return dt.strftime("%B ") + str(dt.day) + dt.strftime(", %Y")

def upcoming_html(code, shows, n=10):
    rows = shows.get(code, [])[:n]
    if not rows:
        return '<p class="small">No shows listed right now. Check back soon.</p>'
    e = html.escape
    items = "".join(f'<li><div class="when">{fmt_when(r["d"], r["t"].split("|")[0])}</div><div><b>{e(r["title"])}</b></div>'
                    f'<div class="where">{e(r["venue"])}{" · " + e(r["area"]) if r["area"] else ""}</div></li>' for r in rows)
    return f'<ul class="upcoming">{items}</ul><p><a href="/{BY[code][1]}/">See every upcoming comedy show in {e(BY[code][2])} →</a></p>'

def day_html(day, shows, per_city=4):
    rows = shows.get("_days_", {}).get(day, [])
    if not rows:
        return '<p class="small">These shows have passed. <a href="/">See what\'s coming up</a>.</p>'
    e = html.escape
    # The same show sometimes appears twice (club calendar + Ticketmaster, or "NYE" vs "New Year's Eve"): keep one per
    # venue, time and room.
    seen, uniq = set(), []
    for r in rows:
        room = r["title"].split(" · ", 1)[1] if " · " in r["title"] else ""
        key = (r["venue"], r["t"], room)
        if key not in seen:
            seen.add(key)
            uniq.append(r)
    groups = {}
    for r in uniq:
        groups.setdefault(r.get("city"), []).append(r)
    order = sorted(groups, key=lambda c: (c is None, BY[c][2] if c in BY else ""))
    out = []
    for c in order:
        if c is None:
            continue
        rs = groups[c]
        out.append(f'<h3 style="margin:22px 0 4px">{e(BY[c][2])} <a href="/{BY[c][1]}/" style="font-size:14px;font-weight:400">'
                   f'all shows →</a></h3><ul class="upcoming">')
        for r in rs[:per_city]:
            out.append(f'<li><div class="when">{fmt_when(r["d"], r["t"].split("|")[0])}</div><div><b>{e(r["title"])}</b></div>'
                       f'<div class="where">{e(r["venue"])}{" · " + e(r["area"]) if r["area"] else ""} · '
                       f'<a href="{e(r["href"])}" rel="noopener">{e(r["label"])} ↗</a></div></li>')
        out.append("</ul>")
        if len(rs) > per_city:
            out.append(f'<p class="small"><a href="/{BY[c][1]}/">+ {len(rs) - per_city} more in {e(BY[c][2])} →</a></p>')
    return "".join(out)

def article_body(kind, slug, shows):
    body = open(os.path.join(ROOT, "tools", "pages", kind, slug + ".html"), encoding="utf-8").read()
    body = re.sub(r"\{\{UPCOMING:([A-Z]{2,3})\}\}", lambda m: upcoming_html(m.group(1), shows), body)
    body = re.sub(r"\{\{DAY:(\d{4}-\d\d-\d\d)\}\}", lambda m: day_html(m.group(1), shows), body)
    return body

def story_body(st, shows):
    slug, title, desc, pub, until = st
    ld = {"@context": "https://schema.org", "@type": "Article", "headline": title, "description": desc,
          "datePublished": pub, "author": {"@type": "Organization", "name": "LaughsLive"},
          "publisher": {"@type": "Organization", "name": "LaughsLive"}}
    return (f'<p class="small" style="margin:18px 0 0"><a href="/stories/">Stories</a> · {nice_date(pub)}</p>'
            + article_body("stories", slug, shows)
            + f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")}</script>')

def guides_index_body():
    e = html.escape
    li = "".join(f'<li><a href="/guides/{g[0]}/">{e(g[1].split(" | ")[0])}</a><span>{e(g[2])}</span></li>' for g in GUIDES)
    return ('<h1>Comedy guides</h1><p class="lead">The 2027 comedy festival calendar and city guides to live stand-up, improv '
            f'and sketch in the U.S., written by LaughsLive.</p><ul class="guides">{li}</ul>')

def stories_index_body():
    e = html.escape
    li = "".join(f'<li><a href="/stories/{st[0]}/">{e(st[1])}</a><span>{nice_date(st[3])} · {e(st[2])}</span></li>' for st in STORIES)
    return ('<h1>Stories</h1><p class="lead">Roundups, seasonal picks and news from the live comedy calendar, built from the '
            f'shows LaughsLive lists.</p><ul class="guides">{li}</ul>'
            '<p class="small">Looking for festival dates or city guides? See <a href="/guides/">Guides</a>.</p>')

def latest_stories_html():
    today = datetime.date.today().isoformat()
    live = [st for st in STORIES if st[3] <= today and (not st[4] or st[4] >= today)][:3]
    if not live:
        return ""
    e = html.escape
    li = "".join(f'<li><a href="/stories/{st[0]}/">{e(st[1])}</a></li>' for st in live)
    return ('<section class="latest" style="max-width:70ch;margin:28px auto 0;padding:14px 16px;border:1px solid var(--line);'
            'border-radius:12px;background:var(--surface)"><style>.latest ul{margin:6px 0 0;padding-left:18px}.latest li{margin:4px 0}'
            '.latest a{color:var(--ink);font-weight:600}</style>'
            '<h2 style="font-size:1.05rem;color:var(--ink);margin:0">Latest stories <a href="/stories/" '
            f'style="font-size:14px;font-weight:400;color:var(--accent)">all stories →</a></h2><ul>{li}</ul></section>')

def guide_link_html(code):
    g = next((g for g in GUIDES if g[3] == code), None)
    if not g:
        return ""
    return (f'<p style="max-width:70ch;margin:14px auto 0;padding:0 16px"><a href="/guides/{g[0]}/" style="color:var(--accent);font-weight:600">'
            f'Read our guide: {html.escape(g[1].split(" | ")[0])} →</a></p>')

STATIC_PAGES = [
    ("about", "About LaughsLive: Where Our Comedy Listings Come From",
     "LaughsLive lists stand-up, improv and live podcast shows in 29 cities, from venues' own calendars, comedians' tour pages and Ticketmaster. Submit a missing show or get in touch."),
    ("privacy", "Privacy | LaughsLive",
     "What LaughsLive stores on your device, the analytics and advertising services it uses (Google Analytics, Google AdSense, Cloudflare), your choices, and how to contact us."),
]
STATIC_CSS = """:root{--bg:#0A0E22;--surface:#121834;--ink:#EEF0FF;--muted:#9AA3C9;--line:#252D57;--accent:#FF3EA5;--bulb:#3CC8FF;
--display:"Bungee","Arial Black",Impact,sans-serif;--body:"Figtree",system-ui,-apple-system,"Segoe UI",sans-serif;color-scheme:dark}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;background:var(--bg) radial-gradient(60rem 28rem at 15% -10%,color-mix(in srgb,var(--accent) 16%,transparent),transparent 70%) no-repeat;
color:var(--ink);font:16px/1.6 var(--body);padding:0 max(16px,env(safe-area-inset-left,0px)) 48px}
.wrap{max-width:720px;margin:0 auto}header{padding:28px 0 8px;display:grid;gap:12px}
.bulbs{display:flex;gap:9px}.bulbs i{width:9px;height:9px;border-radius:50%;background:var(--bulb);box-shadow:0 0 8px var(--bulb)}
.bulbs i:nth-child(2n){background:var(--accent);box-shadow:0 0 8px var(--accent)}
.logo{font-family:var(--display);font-size:clamp(26px,6vw,38px);line-height:1;margin:0;color:var(--ink);text-decoration:none;
text-shadow:0 0 .3em color-mix(in srgb,var(--bulb) 55%,transparent)}
.logo .onair{display:inline-block;margin-left:.12em;padding:.04em .22em .02em;border:.07em solid var(--accent);border-radius:.14em;font-size:.82em;
color:var(--accent);text-shadow:0 0 .35em color-mix(in srgb,var(--accent) 70%,transparent)}
main h1{font-family:var(--display);font-weight:400;font-size:clamp(24px,5vw,32px);line-height:1.15;margin:22px 0 8px}
main h2{font-size:19px;margin:28px 0 6px}main p,main li{color:var(--ink)}main .lead{font-size:18px}
main .small{color:var(--muted);font-size:14px}main ul{padding-left:22px}main li{margin:6px 0}
a{color:var(--accent)}a:focus-visible{outline:3px solid var(--bulb);outline-offset:2px}
footer{margin-top:28px;color:var(--muted);font-size:13px}"""

def static_page(title, desc, url, body, noindex=False):
    e = html.escape
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
            f'<title>{e(title)}</title>\n<meta name="description" content="{e(desc)}">\n'
            '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bungee&family=Figtree:wght@400;500;600;700&display=swap">\n'
            f"<style>{STATIC_CSS}{GUIDE_CSS}</style>\n" + block("head", (NOINDEX if noindex else "") + head_html(title, desc, url)) + "\n</head>\n<body>\n<div class=\"wrap\">\n"
            '<header><div class="bulbs" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i></div>'
            '<a class="logo" href="/">Laughs<span class="onair">Live</span></a>' + toplinks_html() + '</header>\n'
            f"<main>\n{body}\n</main>\n" + block("nav", nav_html("_static")) +
            "\n<footer>LaughsLive · comedy shows near you</footer>\n</div>\n</body>\n</html>\n")

def set_title_desc(page, title, desc):
    page = re.sub(r"<title>.*?</title>", lambda m: f"<title>{html.escape(title)}</title>", page, count=1, flags=re.S)
    page = re.sub(r'<meta name="description" content="[^"]*">',
                  lambda m: f'<meta name="description" content="{html.escape(desc)}">', page, count=1)
    return page

def check_page(page):
    """Make sure the page's own code knows every city in data/cities.json (and no others)."""
    problems = []
    js = page[page.rindex("<script>"):]
    centers = set(re.findall(r"\b([A-Z]{2,3}):\[-?\d", js[js.index("const CENTER="):]))
    names = re.search(r"const CITY_NAME=\{(.*?)\};", js, re.S)
    slugs = re.search(r"const CITY_SLUG=\{(.*?)\};", js, re.S)
    opts = set(re.findall(r'<option value="([A-Z]{2,3})"', page))
    for code, slug, name, short, nearby in CITIES:
        if code not in centers: problems.append(f"{code}: missing from CENTER")
        if not names or not re.search(r"\b%s:\"" % code, names.group(1)): problems.append(f"{code}: missing from CITY_NAME")
        if not slugs or f'{code}:"{slug}"' not in slugs.group(1): problems.append(f"{code}: CITY_SLUG should be \"{slug}\"")
        if code not in opts: problems.append(f"{code}: missing from the city dropdown")
        if not re.search(r"\[%s_PLACES,\"%s\"\]" % (code, code), js) and code not in ("NYC", "PHL"):
            problems.append(f"{code}: no {code}_PLACES place-name table in TABLES")
    extra = opts - {c[0] for c in CITIES}
    if extra: problems.append(f"dropdown has cities not in data/cities.json: {sorted(extra)}")
    if problems:
        sys.exit("City list mismatch between data/cities.json and index.html:\n  " + "\n  ".join(problems) +
                 "\nSee tools/ADDING_A_CITY.md.")

def main():
    today = datetime.date.today().isoformat()
    index_path = os.path.join(ROOT, "index.html")
    base = strip_blocks(open(index_path, encoding="utf-8").read())
    check_page(base)
    shows = city_shows()

    # Home page
    title = "LaughsLive: Comedy Shows Near You"
    desc = ("Find upcoming stand-up comedy, improv and live podcast shows near you, in cities including New York, "
            "Chicago, Las Vegas, Austin, Dallas, Boston, Philadelphia, Washington D.C., Atlanta, Denver and Miami.")
    home = set_title_desc(base, title, desc)
    home = put_block(home, "head", head_html(title, desc, SITE + "/"), "</head>")
    home = put_block(home, "stories", latest_stories_html(), "<footer>")
    home = put_block(home, "nav", nav_html(), "<footer>")
    home = put_block(home, "toplinks", toplinks_html(), '<div class="citypick">')
    open(index_path, "w", encoding="utf-8").write(home)

    # City pages
    thin_cities = []
    for code, slug, name, short, nearby in CITIES:
        url = f"{SITE}/{slug}/"
        n = len(shows.get(code, []))
        title = f"Comedy Shows & Comedy Clubs in {short}: Tonight & This Week | LaughsLive"
        desc = (f"Every upcoming comedy show in {name} and within 50 miles, including {nearby}: "
                "comedy clubs, stand-up, improv and touring headliners, with links to each venue's own tickets.")
        pg = set_title_desc(base, title, desc)
        thin = n < MIN_CITY_SHOWS
        if thin:
            thin_cities.append(slug)
        pg = put_block(pg, "head", (NOINDEX if thin else "") + head_html(title, desc, url) + f"<script>window.LL_CITY={json.dumps(code)}</script>", "</head>")
        pg = pg.replace('<option value="NYC" selected>', '<option value="NYC">', 1)
        pg = pg.replace(f'<option value="{code}">', f'<option value="{code}" selected>', 1)
        pg = re.sub(r'(<input id="loc"[^>]*?) value="[^"]*"', r'\1 value=""', pg, count=1)
        pg = re.sub(r'<p class="tag">.*?</p>',
                    lambda m: f'<p class="tag">Comedy shows in {html.escape(name)} and up to 50 miles around it, '
                              f'from club showcases to arena headliners. Enter where you are to see what\'s closest.</p>',
                    pg, count=1, flags=re.S)
        intro = INTROS.get(code)
        if intro:
            pg = pg.replace("<footer>", f'<section class="cityintro" style="max-width:70ch;margin:28px auto 0;padding:0 16px;color:var(--muted)">'
                            f'<h2 style="font-size:1.05rem;color:var(--ink);margin:0 0 6px">Comedy in {html.escape(name)}</h2>'
                            f'<p style="margin:0">{html.escape(intro)}</p></section>\n<footer>', 1)
        pg = pg.replace("<footer>", clubs_html(code, shows.get("_clubs_" + code, [])) + "\n<footer>", 1)
        pg = pg.replace('<main id="results"></main>',
                        f'<main id="results">{static_list(code, shows.get(code, []))}</main>', 1)
        pg = put_block(pg, "stories", latest_stories_html(), "<footer>")
        pg = put_block(pg, "guide", guide_link_html(code), "<footer>")
        pg = put_block(pg, "nav", nav_html(code), "<footer>")
        pg = put_block(pg, "toplinks", toplinks_html(), '<div class="citypick">')
        os.makedirs(os.path.join(ROOT, slug), exist_ok=True)
        open(os.path.join(ROOT, slug, "index.html"), "w", encoding="utf-8").write(pg)
        print(f"{slug}: {n} shows in static list")

    # About / Privacy pages, from tools/pages/<slug>.html
    for slug, title, desc in STATIC_PAGES:
        body = open(os.path.join(ROOT, "tools", "pages", slug + ".html"), encoding="utf-8").read()
        os.makedirs(os.path.join(ROOT, slug), exist_ok=True)
        open(os.path.join(ROOT, slug, "index.html"), "w", encoding="utf-8").write(static_page(title, desc, f"{SITE}/{slug}/", body))
        print(f"{slug}: static page")

    if thin_cities:
        print(f"noindex (under {MIN_CITY_SHOWS} shows): {', '.join(thin_cities)}")

    # Guides and stories
    extra_urls = []
    def write(path, title, desc, body):
        url = f"{SITE}/{path}/"
        os.makedirs(os.path.join(ROOT, path), exist_ok=True)
        open(os.path.join(ROOT, path, "index.html"), "w", encoding="utf-8").write(static_page(title, desc, url, body))
        extra_urls.append(url)
    write("guides", "Comedy Guides: Festivals & City Comedy Club Guides | LaughsLive",
          "The 2027 U.S. comedy festival calendar and guides to the comedy clubs of New York, Los Angeles and Chicago.", guides_index_body())
    for slug, title, desc, code in GUIDES:
        write(f"guides/{slug}", title, desc, article_body("guides", slug, shows))
    write("stories", "Stories: Comedy Roundups and Seasonal Picks | LaughsLive",
          "Roundups, seasonal picks and news from the U.S. live comedy calendar.", stories_index_body())
    for st in STORIES:
        write(f"stories/{st[0]}", f"{st[1]} | LaughsLive", st[2], story_body(st, shows))
    print(f"guides: {len(GUIDES)}, stories: {len(STORIES)}")

    urls = ([SITE + "/"] + [f"{SITE}/{c[1]}/" for c in CITIES if c[1] not in thin_cities]
            + [f"{SITE}/{p[0]}/" for p in STATIC_PAGES] + extra_urls)
    sm = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"  <url><loc>{u}</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq></url>\n" for u in urls)
          + "</urlset>\n")
    open(os.path.join(ROOT, "sitemap.xml"), "w").write(sm)
    open(os.path.join(ROOT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")
    print("wrote sitemap.xml and robots.txt")

if __name__ == "__main__":
    main()
