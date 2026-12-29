#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tortilla generator: rutor listing -> releases/<feed>_id.json

Schema is ONE-TO-ONE with the live feed (movies_id.json / tv_id.json /
cartoons_id.json / cartoons_tv_id.json) as read by NumHome's ReleasesFeed:

  item: id, media_type, torrent, genre_ids, vote_average, vote_count,
        countries, release_date
  torrent[]: name, date, magnet, size, upload, download, source, link,
             quality (optional), voice (optional)

There is NO second key set (torrs.ru search shape title/createTime/sid/pir/
trackerName/url/voices/seasons is a different API — the app's search, not the
feed). quality/voice are OMITTED when the name carries no quality/voice segment
(the live feed does the same).

Known-live facts this skeleton is built on (wayback snapshot 2026-12-24 of
rutor.info root listing + the live movies_id.json):
  * listing rows carry everything: date, full name, size, seeders/leechers
    ("Пиры"), and the magnet href with xt=urn:btih: + dn=rutor.info +
    tr=udp://opentor.net:6969 + tr=http://retracker.local/announce — detail
    pages (/torrent/<id>/<slug>) are NOT needed;
  * item.id is the TMDB id (e.g. 1457866), NOT the rutor torrent id;
  * release_date in the feed is "dd.MM.yyyy", NOT TMDB ISO;
  * countries comes from TMDB /movie|tv/{id} production_countries (search/multi
    does NOT return it — verified). TMDB_KEY is required for a useful feed:
    without it id=0 and countries=[] (shape valid, "Новинки" RU-filter matches
    nothing).

Step 1 of the plan (rutor reachability FROM THE RUNNER, not from the RU
network) lives in .github/workflows/rutor-check.yml — run it before trusting
this script's fetch stage.

Category mapping (rss.php?category value / browse path per section) is the one
piece NOT verified from the snapshot — the main-page RSS link was
/rss.php?category with no value (all-categories feed). Until the live mirror
confirms per-section URLs, every feed reads the all-categories RSS and the
section is assigned by feed name (approximation, documented in README todo #1).
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

try:
    import requests
except ImportError:
    sys.exit("requests missing: pip install -r requirements.txt")

RUTOR_BASE = os.environ.get("RUTOR_BASE", "https://rutor.info").rstrip("/")
TMDB_KEY = os.environ.get("TMDB_KEY", "")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
CACHE_FILE = "tmdb-cache.json"      # gitignored; kept by actions/cache, not history
OUT_DIR = "out"

# feed -> (media_type, optional-flag). 4 feeds NumHome reads + 3 it does not.
FEEDS = {
    "movies":        {"media_type": "movie", "optional": False},
    "tv":            {"media_type": "tv",    "optional": False},
    "cartoons":      {"media_type": "movie", "optional": False},
    "cartoons_tv":   {"media_type": "tv",    "optional": False},
    "4k":            {"media_type": "movie", "optional": True},
    "anime":         {"media_type": "tv",    "optional": True},
    "legends":       {"media_type": "movie", "optional": True},
}

# ---- rutor listing parser (proven on wayback snapshot 2026-12-24 root HTML) --

MONTHS = {"янв": "01", "фев": "02", "мар": "03", "апр": "04", "май": "05",
          "июн": "06", "июл": "07", "авг": "08", "сен": "09", "окт": "10",
          "ноя": "11", "дек": "12"}

def norm_date(raw):
    """'24 Дек 26' -> '24.12.2026' (feed format, verified)."""
    m = re.match(r"(\d{1,2})\s+(\S{3})\s+(\d{2})$", raw.strip())
    if not m:
        return ""
    d, mon, y = m.groups()
    mon = MONTHS.get(mon.lower(), "01")
    return f"{int(d):02d}.{mon}.20{y}"

def quality_of(name):
    """Return feed quality code or None (omit). Order matters: 4K/DV before SDR."""
    n = name.lower()
    uhd = "uhd" in n or "2160p" in n or "4k" in n
    if "bdremux" in n or "bd-remux" in n or "remux" in n:
        if uhd:
            if "dolby" in n or "dv" in n or "vision" in n:
                return 308 if "profile-7" in n or "p7" in n else 302
            return 307
        return 203
    if "webrip" in n and uhd:
        return 300
    if "web-dl" in n or "webdl" in n:
        if uhd:
            return 301 if "hdr10" in n or "hdr" in n else 300
        if "1080" in n:
            return 200
    if "bdrip" in n or "blu-ray" in n or "brrip" in n:
        if "hevc" in n or "h265" in n or "x265" in n:
            return 202
        if "1080" in n:
            return 201
    return None

def voice_of(name):
    """Return feed voice code or None (omit). Map is intentionally minimal:
    only what was verified in live feed names (D -> 300 дубляж). Codes come from
    the client's assets/ico/<code>.png set — extend after checking the icons."""
    n = name.lower()
    if re.search(r"(?:^|\|)\s*d\b", n) or "дубляж" in n or "dubbing" in n:
        return 300
    if "sub" in n or "субтитр" in n:
        return 1
    return None

def btih_of(magnet):
    m = re.search(r"xt=urn:btih:([0-9a-f]{40})", magnet)
    return m.group(1).lower() if m else ""

def parse_rows(html):
    """Listing rows -> list of dict(name/date/size/magnet/link/upload/download)."""
    h = html.replace("&nbsp;", " ").replace("&amp;", "&")
    rows = re.findall(r'<tr class="(?:gai|tum)">([\s\S]+?)</tr>', h)
    out = []
    for row in rows:
        rid = re.search(r"/torrent/(\d+)/", row)
        slug = re.search(r'/torrent/\d+/([^"]+)', row)
        name = re.search(r'href="[^"]*/torrent/\d+/[^"]*"[^>]*>([^<]+)</a>', row)
        size = re.search(r'<td align="right">([\d.,]+\s*(?:GB|MB|TB))</td>', row)
        date = re.search(r"<td>(\d{1,2}\s+\S{3}\s+\d{2})</td>", row)
        magnet = re.search(r'href="(magnet:[^"]+)"', row)
        green = re.search(r'class="green"[^>]*>([\s\S]*?)</span>', row)
        red = re.search(r'class="red"[^>]*>([\s\S]*?)</span>', row)
        sid = re.search(r"(\d+)", green.group(1)) if green else None
        pir = re.search(r"(\d+)", red.group(1)) if red else None
        if not (rid and name):
            continue
        out.append({
            "name": name.group(1).strip(),
            "date": norm_date(date.group(1) if date else ""),
            "size": (size.group(1).strip() if size else ""),
            "magnet": magnet.group(1).strip() if magnet else
                      ("magnet:?xt=urn:btih:" + btih_of("") + "&dn=rutor.info"
                       "&tr=udp://opentor.net:6969&tr=http://retracker.local/announce"),
            "link": "/torrent/%s/%s" % (rid.group(1), slug.group(1) if slug else ""),
            "upload": (sid.group(1) if sid else "0"),
            "download": (pir.group(1) if pir else "0"),
        })
    return out

# ---- TMDB enrichment (strict match; countries via DETAIL, not search/multi) --

def tmdb_get(path, params):
    if not TMDB_KEY:
        return None
    try:
        r = requests.get("https://api.themoviedb.org/3" + path,
                         params={**params, "api_key": TMDB_KEY, "language": "ru"},
                         headers={"User-Agent": UA}, timeout=20)
        time.sleep(0.3)  # 40 req/10s free limit; detail doubles the calls
        if r.status_code == 429:
            time.sleep(2)
            return None
        return r.json() if r.ok else None
    except Exception:
        return None

def tmdb_match(title, year, media_hint):
    """Strict: ru title contains query AND year matches AND original matches.
    Returns (tmdb_id, media_type, genre_ids, vote_average, vote_count,
    release_date_iso, countries_iso) or None. countries need a detail call."""
    if not TMDB_KEY or not title:
        return None
    q = title.strip().lower()
    res = tmdb_get("/search/multi", {"query": q[:200]})
    if not res:
        return None
    for it in res.get("results", []):
        if it.get("media_type") not in ("movie", "tv"):
            continue
        names = [it.get("title") or "", it.get("name") or "",
                 it.get("original_title") or "", it.get("original_name") or ""]
        low = [x.lower() for x in names if x]
        if not any(q in x for x in low):
            continue
        y = (it.get("release_date") or it.get("first_air_date") or "")[:4]
        if year and y and year != y:
            continue
        # original cross-check: query must appear in original too, or title==orig
        orig = (it.get("original_title") or it.get("original_name") or "").lower()
        if q and orig and q not in orig and names[0].lower() != orig:
            continue
        media = it.get("media_type")
        detail = tmdb_get("/%s/%d" % (media, it["id"]), {})
        countries = [c["iso_3166_1"] for c in (detail or {}).get("production_countries", [])]
        return {
            "id": it["id"],
            "media_type": media,
            "genre_ids": it.get("genre_ids") or [],
            "vote_average": it.get("vote_average") or 0,
            "vote_count": it.get("vote_count") or 0,
            "release_date": (it.get("release_date") or it.get("first_air_date") or ""),
            "countries": countries,
        }
    return None

def load_cache():
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_cache(cache):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception:
        pass

# ---- feed assembly -----------------------------------------------------------

def build_item(row, tmdb, feed_media):
    item = {
        "id": (tmdb or {}).get("id", 0),
        "media_type": (tmdb or {}).get("media_type", feed_media),
        "torrent": [{
            "name": row["name"], "date": row["date"], "magnet": row["magnet"],
            "size": row["size"], "upload": row["upload"], "download": row["download"],
            "source": "Rutor", "link": row["link"],
        }],
        "genre_ids": (tmdb or {}).get("genre_ids", []),
        "vote_average": (tmdb or {}).get("vote_average", 0),
        "vote_count": (tmdb or {}).get("vote_count", 0),
        "countries": (tmdb or {}).get("countries", []),
        "release_date": "",
    }
    if tmdb and tmdb.get("release_date"):
        # feed format dd.MM.yyyy (verified), TMDB gives ISO yyyy-MM-dd
        iso = tmdb["release_date"]
        try:
            item["release_date"] = datetime.strptime(iso, "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            item["release_date"] = iso
    q = quality_of(row["name"])
    v = voice_of(row["name"])
    if q is not None:
        item["torrent"][0]["quality"] = q
    if v is not None:
        item["torrent"][0]["voice"] = v
    return item

def fetch_rss(url):
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
        r.encoding = "utf-8"
        return r.text if r.ok else ""
    except Exception:
        return ""

def write_feed(feed, items):
    os.makedirs(OUT_DIR, exist_ok=True)
    now = datetime.utcnow()
    payload = {
        "date": now.strftime("%d.%m.%Y"),
        "time": now.strftime("%H:%M:%S"),
        "items": items,
    }
    path = os.path.join(OUT_DIR, "%s_id.json" % feed)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return path, len(items)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default="all",
                    choices=["all"] + list(FEEDS) + ["optional"])
    ap.add_argument("--dry-run", action="store_true",
                    help="parse only: no TMDB, no files written (id=0, countries=[])")
    ap.add_argument("--limit", type=int, default=0,
                    help="cap rows per feed (0 = all); speeds the smoke test")
    args = ap.parse_args()

    cache = {} if args.dry_run else load_cache()
    produced, failed = [], []
    rss_url = os.environ.get("RUTOR_RSS", "%s/rss.php?category" % RUTOR_BASE)

    feeds = list(FEEDS)
    if args.feed == "optional":
        feeds = [f for f in FEEDS if FEEDS[f]["optional"]]
    elif args.feed != "all":
        feeds = [args.feed] if args.feed in FEEDS else []

    html = fetch_rss(rss_url) if feeds else ""
    if not html and feeds:
        sys.stderr.write("rutor rss unreachable: %s (run rutor-check.yml from the runner first)\n" % rss_url)
        return 2
    rows = parse_rows(html)[: (args.limit or None)]

    for feed in feeds:
        media = FEEDS[feed]["media_type"]
        items = []
        for row in rows:
            key = "tmdb:%s" % row["name"]
            tmdb = cache.get(key)
            if tmdb is None and not args.dry_run:
                tmdb = tmdb_match(row["name"], "", media) or False
                cache[key] = tmdb
            items.append(build_item(row, tmdb if tmdb else None, media))
            if args.limit and len(items) >= args.limit:
                break
        path, n = write_feed(feed, items)
        produced.append((path, n))
        print("wrote %s (%d items)" % (path, n))

    if not args.dry_run:
        save_cache(cache)
    if failed:
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())