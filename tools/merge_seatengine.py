#!/usr/bin/env python3
"""Put the SeatEngine clubs' shows (data/seatengine.json) into index.html.

    python3 tools/merge_seatengine.py [index.html] [data/seatengine.json]

The shows go in RAW between // <se> and // </se>, rebuilt from scratch each run.
Hand-written rows for these clubs are removed, because the club's own calendar is now
read directly every day (data/seatengine_venues.json lists the clubs). Run it before
tools/merge_ticketmaster.py, which then treats these rows like hand rows (they win).
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = r'"(?:[^"\\]|\\.)*"'
ROW = re.compile(r'^\s*\["\d{4}-\d\d-\d\d",%s,%s,%s,"(\w+)"' % (S, S, S))


def main(page_path=os.path.join(ROOT, "index.html"), data_path=os.path.join(ROOT, "data", "seatengine.json")):
    page = open(page_path, encoding="utf-8").read()
    data = json.load(open(data_path, encoding="utf-8"))
    conf = json.load(open(os.path.join(ROOT, "data", "seatengine_venues.json"), encoding="utf-8"))["venues"]
    # clubs we have shows for (from this read or the last good one)
    managed = set()
    for key, v in data["venues"].items():
        if v.get("shows") or v.get("ok"):
            managed.add(key)
            managed.update(conf.get(key, {}).get("venue_labels", {}).values())

    r_start = page.index("const RAW=[")
    r_end = page.index("\n];", r_start)
    body = page[r_start:r_end]
    body = re.sub(r"\n[ \t]*// <se>[^\n]*\n.*?\n[ \t]*// </se>[^\n]*", "", body, flags=re.S)
    out, in_tm, removed = [], False, 0
    for line in body.split("\n"):
        s = line.strip()
        if s.startswith("// <tm>"):
            in_tm = True
        elif s.startswith("// </tm>"):
            in_tm = False
        m = ROW.match(line)
        if m and not in_tm and m.group(1) in managed:
            removed += 1
            continue
        out.append(line)
    body = "\n".join(out)

    groups = {}
    for key, v in data["venues"].items():
        for sh in v.get("shows", []):
            g = groups.setdefault((sh["venue"], sh["date"], sh["title"], sh["url"]), {"times": set(), "sh": sh, "out": True})
            g["times"].add(sh["time"])
            g["out"] = g["out"] and "out" in sh.get("flags", [])
    rows = []
    for (vk, date, title, url), g in sorted(groups.items(), key=lambda x: (x[0][1], x[0][0], min(x[1]["times"]))):
        sh = g["sh"]
        times = "|".join(sorted(g["times"]))
        extra = ',["out"]' if g["out"] else ""
        rows.append(f' [{json.dumps(date)},{json.dumps(times)},{json.dumps(title, ensure_ascii=False)},'
                    f'{json.dumps(sh["who"], ensure_ascii=False)},"{vk}",{sh["type"]},{json.dumps(url)},null{extra}],')
    block = ("\n// <se>  (SeatEngine club calendars, read %s; rebuilt every day by tools/merge_seatengine.py — don't edit by hand)\n"
             % data.get("fetched", "")[:10]) + "\n".join(rows) + "\n// </se>"

    # put the block before the Ticketmaster block if there is one, else at the end of RAW
    i = body.find("\n// <tm>")
    if i < 0:
        i = len(body)
    head = body[:i].rstrip()
    last = [l for l in head.splitlines() if l.strip() and not l.strip().startswith("//")][-1].rstrip()
    if not last.endswith(",") and not last.endswith("["):
        j = head.rindex(last) + len(last)
        head = head[:j] + "," + head[j:]
    body = head + block + body[i:]
    page = page[:r_start] + body + page[r_end:]
    open(page_path, "w", encoding="utf-8").write(page)
    print(f"SeatEngine: {len(rows)} rows from {len(managed)} clubs; replaced {removed} hand-written rows for those clubs")


if __name__ == "__main__":
    main(*sys.argv[1:])
