#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tortilla generator: multi-source listing -> releases/<feed>_id.json

Schema is ONE-TO-ONE with the live feed (movies_id.json / tv_id.json /
cartoons_id.json / cartoons_tv_id.json) as read by NumHome's ReleasesFeed:

  item: id, media_type, torrent, genre_ids, vote_average, vote_count,
        countries, release_date
  torrent[]: name, date, magnet, size, upload, download, source, link,
             quality (optional), voice (optional)

No second key set (title/createTime/sid/pir/trackerName/url/voices/seasons is
the torrs.ru SEARCH API shape, not the feed). quality/voice are OMITTED when
the name carries no quality/voice segment (the live feed does the same).

Sources (verified from the GH runner 29.12.2026, probe1-4, NOT from the RU net):
  rutor.info/.is  LIVE: root 200 (0.3s), rss.php?category 200 rss+xml (real
                  release titles), /browse/<slug> 200 html utf-8 for
                  films/serials/mult/cartoons/anime/4k. Primary source, full
                  fields (name/date/size/upload/download/magnet/link) from the
                  listing row itself (magnet href carries btih+dn+2xtr).
  nnmclub.to      LIVE: root 200 (58ms) cp1251 phpBB portal, /forum/rssp.xml 200
                  (cp1251 RSS, title+t= id+pubDate), tracker.php 200, real
                  viewtopic 200. Torrent RSS candidate /forum/rssd.xml seen in
                  tracker head (NOT probed yet). v1: RSS index (title+id+date)
                  only; magnet/size/sid come from viewtopic (format uncaptured
                  -> NNMCLUB_DETAIL=1 captures first body to out/nnmclub-sample
                  and fills magnet if a btih is found; default off: index-only
                  entries with magnet "" until the format is verified).
  aniliberty.top  vitrina 200 but Nuxt SPA shell (no server list in 16KB head);
                  /api /api/v2 /api/v2/anime /anime -> 404; api.anilibria.top
                  NXDOMAIN from runner; cdn.anilibria.top 403. API host unknown
                  -> source DISABLED by default (ANILIBERTY_API env opt-in).
  rutracker.org   301 root + /forum/rss 403 "Just a moment" (CF challenge) from
                  runner + login-gated -> NOT VIABLE, excluded.
  kinozal.tv      000 from runner (and NXDOMAIN from here) -> dead, excluded.
  torlook.info    000 from runner -> dead, excluded.
  4k / anime / legends feeds: client does not read them (anime_tv_id.json was
                  404 on the operator side too). Generated as empty-allowed
                  optional feeds; 4k comes from rutor /browse/4k (200), anime
                  from AnilibertySource when enabled, legends has no rutor
                  section (operator-curated -> no own rule).

rutor section slugs (runner 200): films, serials, mult, cartoons, anime, 4k.
Ambiguity: /browse/mult vs /browse/cartoons (both 200 "Все раздачи" title) —
which is "Мультфильмы" vs "Мультсериалы" is unverified (counts/content check
on first real run). cartoons_tv currently maps to 'cartoons', movies to
'films', tv to 'serials'. Env override: RUTOR_SLUG_<FEED> per feed.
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
NNMCLUB_BASE = os.environ.get("NNMCLUB_BASE", "https://nnmclub.to").rstrip("/")
TMDB_KEY = os.environ.get("TMDB_KEY") or os.environ.get("TMDB") or ""
ANILIBERTY_API = os.environ.get("ANILIBERTY_API", "")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
CACHE_FILE = "tmdb-cache-v2.json"  # v2: keyed "tmdb:"+full name with candidate results; old v1 full-name False-cache would poison v2 (run5: 0/1679)
OUT_DIR = "out"

FEEDS = {
    "movies": {"media_type": "movie", "slug": "films", "optional": False},
    "tv": {"media_type": "tv", "slug": "serials", "optional": False},
    "cartoons": {"media_type": "movie", "slug": "mult", "optional": False},
    "cartoons_tv": {"media_type": "tv", "slug": "cartoons", "optional": False},
    "4k": {"media_type": "movie", "slug": "4k", "optional": True},
    "anime": {"media_type": "tv", "slug": "anime", "optional": True},
    "legends": {"media_type": "movie", "slug": None, "optional": True},
}

SOURCE_WEIGHT = {"Rutor": 10, "NNMClub": 5, "AniLiberty": 3}
DEAD_SOURCES = ["Rutracker (403 CF challenge from runner + login)", "Kinozal (000 from runner)", "Torlook (000 from runner)"]

# ---- rutor (proven on wayback snapshot 2026-12-24 root HTML; runner /browse/
#      is the same jquery-1.4 table markup, utf-8) ---------------------------

MONTHS = {"янв": "01", "фев": "02", "мар": "03", "апр": "04", "май": "05",
          "июн": "06", "июл": "07", "авг": "08", "сен": "09", "окт": "10",
          "ноя": "11", "дек": "12"}

def norm_date(raw):
    """'24 Дек 26' -> '24.12.2026' (feed format, verified)."""
    m = re.match(r"(\d{1,2})\s+(\S{3})\s+(\d{2})$", raw.strip())
    if not m:
        return ""
    d, mon, y = m.groups()
    return "%02d.%s.20%s" % (int(d), MONTHS.get(mon.lower(), "01"), y)

def norm_rss_date(raw):
    """'Thu, 31 Dec 2026 07:41:27 +0300' -> '31.12.2026'."""
    try:
        dt = datetime.strptime(raw.strip(), "%a, %d %b %Y %H:%M:%S %z")
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return ""

def btih_of(magnet):
    m = re.search(r"xt=urn:btih:([0-9a-f]{40})", magnet)
    return m.group(1).lower() if m else ""

def quality_of(name):
    """Return feed quality code or None (omit). Order: 4K/DV before SDR/1080."""
    if not name:
        return None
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
    """Return feed voice code or None (omit). Minimal map (D->300 dubbing,
    SUB->1); codes live in client assets/ico/<code>.png — extend after icon
    check, not by guessing."""
    if not name:
        return None
    n = name.lower()
    if re.search(r"(?:^|\|)\s*d\b", n) or "дубляж" in n or "dubbing" in n:
        return 300
    if "sub" in n or "субтитр" in n:
        return 1
    return None

def slugify(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

def fetch_text(url, enc="utf-8", timeout=30):
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        if enc:
            r.encoding = enc
        return r.text if r.ok else ""
    except Exception:
        return ""

def rutor_rows(html):
    """Listing rows -> torrent dicts (rutor table markup, proven on real HTML)."""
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
        magnet = magnet.group(1).strip() if magnet else ""
        if not magnet:
            continue  # rutor rows always carry magnet; defensive
        out.append({
            "source": "Rutor", "name": name.group(1).strip(),
            "date": norm_date(date.group(1) if date else ""),
            "size": (size.group(1).strip() if size else ""),
            "upload": (sid.group(1) if sid else "0"),
            "download": (pir.group(1) if pir else "0"),
            "magnet": magnet, "link": "/torrent/%s/%s" % (rid.group(1), slug.group(1) if slug else ""),
            "quality": quality_of(name.group(1)), "voice": voice_of(name.group(1)),
            "btih": btih_of(magnet),
        })
    return out

class RutorSource:
    name = "Rutor"
    weight = SOURCE_WEIGHT["Rutor"]
    enabled = os.environ.get("SOURCE_RUTOR", "1") != "0"

    def listing_url(self, feed):
        slug = os.environ.get("RUTOR_SLUG_" + feed.upper(), FEEDS[feed]["slug"])
        if not slug:
            return None
        return "%s/browse/%s" % (RUTOR_BASE, slug)

    def fetch(self, feed):
        url = self.listing_url(feed)
        if not url or not self.enabled:
            return []
        html = fetch_text(url, "utf-8")
        return rutor_rows(html) if html else []

class NnmclubSource:
    name = "NNMClub"
    weight = SOURCE_WEIGHT["NNMClub"]
    enabled = os.environ.get("SOURCE_NNMCLUB", "1") != "0"
    detail = os.environ.get("NNMCLUB_DETAIL", "0") == "1"

    def listing_url(self, feed):
        return "%s/forum/rssd.xml" % NNMCLUB_BASE  # torrents RSS (tracker head link; rssp.xml = portal news fallback)

    def fetch(self, feed):
        if not self.enabled:
            return []
        body = fetch_text(self.listing_url(feed), "cp1251") or fetch_text("%s/forum/rssp.xml" % NNMCLUB_BASE, "cp1251")
        if not body:
            return []
        out = []
        for item in re.findall(r"<item>([\s\S]*?)</item>", body):
            title = re.search(r"<title>([\s\S]*?)</title>", item)
            link = re.search(r"<link>([^<]+viewtopic\.php\?t=(\d+))</link>", item) or re.search(r"viewtopic\.php\?t=(\d+)", item)
            pub = re.search(r"<pubDate>([^<]+)</pubDate>", item)
            tid = link.group(2) if link and link.lastindex >= 2 else (link.group(1) if link else "")
            t = {
                "source": "NNMClub", "name": (title.group(1).strip() if title else ""),
                "date": norm_rss_date(pub.group(1) if pub else ""),
                "size": "", "upload": "0", "download": "0",
                "magnet": "", "link": "/forum/viewtopic.php?t=%s" % tid if tid else "",
                "quality": None, "voice": None, "btih": "",
            }
            if self.detail and tid:
                detail = fetch_text("%s/forum/viewtopic.php?t=%s" % (NNMCLUB_BASE, tid), "cp1251")
                if detail:
                    if not os.path.exists(OUT_DIR):
                        os.makedirs(OUT_DIR)
                    sample = os.path.join(OUT_DIR, "nnmclub-sample.html")
                    if not os.path.exists(sample):
                        open(sample, "w", encoding="utf-8").write(detail)
                    mag = re.search(r'href="(magnet:[^"]+)"', detail)
                    if mag:
                        t["magnet"] = mag.group(1).strip()
                        t["btih"] = btih_of(t["magnet"])
            out.append(t)
        return out

class AnilibertySource:
    name = "AniLiberty"
    weight = SOURCE_WEIGHT["AniLiberty"]
    enabled = bool(ANILIBERTY_API)

    def listing_url(self, feed):
        return ANILIBERTY_API if self.enabled else None

    def fetch(self, feed):
        if not self.enabled:
            return []
        body = fetch_text(ANILIBERTY_API, "utf-8")
        if not body:
            return []
        try:
            data = json.loads(body)
        except Exception:
            return []
        items = data.get("items") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        out = []
        for it in items[:500]:
            names = it.get("names") or []
            title = (names[0] if names else it.get("title") or it.get("name") or "")
            if not title:
                continue
            tors = it.get("torrents") or []
            magnet = tors[0].get("url") if tors and isinstance(tors[0], dict) else ""
            t = {"source": "AniLiberty", "name": title, "date": "", "size": "", "upload": "0",
                 "download": "0", "magnet": magnet, "link": "", "quality": None, "voice": None,
                 "btih": btih_of(magnet)}
            out.append(t)
        return out

SOURCES = [RutorSource(), NnmclubSource(), AnilibertySource()]

# ---- TMDB enrichment (strict match; countries via DETAIL, not search/multi) --

def tmdb_get(path, params):
    global _TMDB_401_LOGGED
    if not TMDB_KEY:
        return None
    try:
        r = requests.get("https://api.themoviedb.org/3" + path,
                         params={**params, "api_key": TMDB_KEY, "language": "ru"},
                         headers={"User-Agent": UA}, timeout=20)
        time.sleep(0.3)  # 40 req/10s free limit; detail doubles the calls (~6k first run)
        if r.status_code == 429:
            time.sleep(2)
            return None
        if r.status_code == 401 and not _TMDB_401_LOGGED:
            _TMDB_401_LOGGED = True
            sys.stderr.write("tmdb 401: key rejected (empty/missing secret, v4-JWT, or wrapper)\n")
        return r.json() if r.ok else None
    except Exception:
        return None

_TMDB_401_LOGGED = False
_TMDB_DEBUG = os.environ.get("TMDB_DEBUG", "0") == "1"
_TMDB_CALLS = 0
_TMDB_ACCEPTED = 0

def clean_name(title):
    """Strip trailing '(YEAR)', ' | flags' block and trailing quality tokens
    from a rutor full name -> clean search candidate ('VA - Chill Out Atmosphere,
    Vol. 2 (2026) FLAC' -> 'VA - Chill Out Atmosphere, Vol. 2')."""
    n = title.strip()
    n = re.sub(r"\s*\(\s*(?:19|20)\d{2}\s*\)\s*$", "", n)
    n = re.split(r"\s*\|\s*", n)[0]
    n = re.sub(r"\s+(?:web-dl|webrip|web\-dl|bdrip|bd-remux|remux|uhd|2160p|1080p|720p|4k|flac|mp3|hdr10|dolby\s*vision|hevc|h265|x264|x265|dvd|blu-ray|brrip|hdrip|dvdrip|satrip|screener|ts|cam)\b.*$", "", n, flags=re.I)
    return n.strip().strip("()").strip()

def candidates_from_name(title):
    """Clean search candidates from a rutor full name: cleaned RU part before
    ' / ', cleaned EN part between ' / ' and the flags, cleaned full name."""
    out = []
    q = title.strip()
    parts = re.split(r"\s*/\s*", q, maxsplit=1)
    ru = clean_name(parts[0])
    if ru:
        out.append(ru)
    if len(parts) > 1:
        en = clean_name(parts[1])
        if en and en.lower() not in [x.lower() for x in out]:
            out.append(en)
    full = clean_name(q)
    if full and full.lower() not in [x.lower() for x in out]:
        out.append(full)
    return out

def year_from_name(title):
    m = re.findall(r"\((19|20)\d{2}\)", title)
    return m[-1] if m else ""

_TMDB_CACHE = {}

def tmdb_match(title, media_hint=""):
    """Match rutor name -> TMDB id. Clean ru/en candidates searched on the
    hinted endpoint (movie|tv) WITH the rutor year param for precision; accept
    when a TMDB name sits inside the rutor full name (direction fixed) and the
    year (if present in the rutor name) equals TMDB year. Detail call supplies
    countries (search does NOT return production_countries — verified).
    Returns dict(id, media_type, genre_ids, vote_average, vote_count,
    release_date, countries) or None."""
    if not TMDB_KEY or not title:
        return None
    q = title.strip().lower()
    key = "tmdb:" + title
    if key in _TMDB_CACHE:
        return _TMDB_CACHE[key] or None
    year = year_from_name(title)
    accept = None
    global _TMDB_CALLS, _TMDB_ACCEPTED, _TMDB_DEBUG_LEFT
    debug_left = globals().setdefault("_TMDB_DEBUG_LEFT", 20)
    for cand in candidates_from_name(title):
        if not cand:
            continue
        _TMDB_CALLS += 1
        res = None
        if media_hint == "movie":
            res = tmdb_get("/search/movie", {"query": cand[:200]})
        elif media_hint == "tv":
            res = tmdb_get("/search/tv", {"query": cand[:200]})
        else:
            res = tmdb_get("/search/multi", {"query": cand[:200]})
        if _TMDB_DEBUG and debug_left > 0:
            sys.stderr.write("tmdb dbg: name=%r cand=%r hits=%d\n" % (
                title[:50], cand[:60], len(res.get("results", [])) if res else 0))
            globals()["_TMDB_DEBUG_LEFT"] = debug_left - 1
            debug_left -= 1
        if not res or not res.get("results"):
            continue
        for it in res.get("results", []):
            if it.get("media_type") not in ("movie", "tv") and media_hint not in ("movie", "tv"):
                continue
            media = it.get("media_type") or media_hint or "movie"
            if media not in ("movie", "tv"):
                media = "movie"
            names = [it.get("title") or "", it.get("name") or "",
                     it.get("original_title") or "", it.get("original_name") or ""]
            low = [x.lower() for x in names if x]
            # rutor names are LONG (title+year+quality+flags): TMDB name must be
            # inside the rutor name; for short clean candidates also reverse.
            if not any(x in q for x in low) and not any(x in cand.lower() for x in low):
                continue
            y = (it.get("release_date") or it.get("first_air_date") or "")[:4]
            if year and y and year == y:
                # exact year match: take immediately (precision)
                detail = tmdb_get("/%s/%d" % (media, it["id"]), {})
                countries = [c["iso_3166_1"] for c in (detail or {}).get("production_countries", [])]
                accept = {"id": it["id"], "media_type": media, "genre_ids": it.get("genre_ids") or [],
                          "vote_average": it.get("vote_average") or 0, "vote_count": it.get("vote_count") or 0,
                          "release_date": (it.get("release_date") or it.get("first_air_date") or ""),
                          "countries": countries}
                _TMDB_ACCEPTED += 1
                if _TMDB_DEBUG and debug_left > 0:
                    sys.stderr.write("tmdb dbg: ACCEPT id=%d media=%s countries=%s\n" % (it["id"], media, ",".join(countries)))
                    globals()["_TMDB_DEBUG_LEFT"] = debug_left - 1
                    debug_left -= 1
                break
            if best_name is None:
                detail = tmdb_get("/%s/%d" % (media, it["id"]), {})
                countries = [c["iso_3166_1"] for c in (detail or {}).get("production_countries", [])]
                best_name = {"id": it["id"], "media_type": media, "genre_ids": it.get("genre_ids") or [],
                             "vote_average": it.get("vote_average") or 0, "vote_count": it.get("vote_count") or 0,
                             "release_date": (it.get("release_date") or it.get("first_air_date") or ""),
                             "countries": countries}
        if accept is None and best_name is not None:
            # no year-exact hit: fall back to first strong name match (rutor year
            # vs TMDB release year often differ: RU release year vs premiere year)
            accept = best_name
            _TMDB_ACCEPTED += 1
            if _TMDB_DEBUG and debug_left > 0:
                sys.stderr.write("tmdb dbg: ACCEPT-NOYEAR id=%d media=%s countries=%s\n" % (accept["id"], accept["media_type"], ",".join(accept["countries"])))
                globals()["_TMDB_DEBUG_LEFT"] = debug_left - 1
                debug_left -= 1
    _TMDB_CACHE[key] = accept or False
    return accept or None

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

# ---- assembly ----------------------------------------------------------------

def build_item(tmdb, torrents, feed_media):
    item = {"id": (tmdb or {}).get("id", 0), "media_type": (tmdb or {}).get("media_type", feed_media),
            "torrent": [], "genre_ids": (tmdb or {}).get("genre_ids", []),
            "vote_average": (tmdb or {}).get("vote_average", 0),
            "vote_count": (tmdb or {}).get("vote_count", 0),
            "countries": (tmdb or {}).get("countries", []), "release_date": ""}
    if tmdb and tmdb.get("release_date"):
        try:
            item["release_date"] = datetime.strptime(tmdb["release_date"], "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            item["release_date"] = tmdb["release_date"]
    for t in torrents:
        row = {"name": t["name"], "date": t["date"], "magnet": t["magnet"], "size": t["size"],
               "upload": t["upload"], "download": t["download"], "source": t["source"], "link": t["link"]}
        if t.get("quality") is not None:
            row["quality"] = t["quality"]
        if t.get("voice") is not None:
            row["voice"] = t["voice"]
        item["torrent"].append(row)
    return item

def dedup_torrents(raws):
    """btih dedup, keep highest weight first; btih-less keep by name+size key."""
    seen, out = set(), []
    for t in sorted(raws, key=lambda x: -SOURCE_WEIGHT.get(x.get("source"), 0)):
        key = t.get("btih") or (slugify(t.get("name")) + "|" + slugify(t.get("size")))
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out

def group_key(t, tmdb):
    if tmdb and tmdb.get("id"):
        return "tmdb:%s" % tmdb["id"]
    return "name:%s" % slugify(t.get("name") or "")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", default="all", choices=["all"] + list(FEEDS) + ["optional"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    if not args.dry_run:
        _TMDB_CACHE.update(load_cache())
    feeds = list(FEEDS)
    if args.feed == "optional":
        feeds = [f for f in FEEDS if FEEDS[f]["optional"]]
    elif args.feed != "all":
        feeds = [args.feed] if args.feed in FEEDS else []

    # collect: feed -> raw torrent dicts from all enabled sources
    # (rutor live listing, nnmclub rss index, aniliberty env-gated; dead list
    # rutracker/kinozal/torlook excluded in code, never fetched)
    collected = {f: [] for f in feeds}
    for feed in feeds:
        for src in SOURCES:
            try:
                rows = src.fetch(feed)
            except Exception as e:
                sys.stderr.write("%s fetch %s failed: %s\n" % (src.name, feed, e))
                rows = []
            if rows:
                collected[feed].extend(rows)
        sys.stderr.write("feed %s: %d raw rows (sources: %s)\n" % (
            feed, len(collected[feed]), ",".join(sorted({r.get("source") for r in collected[feed]}))))

    # enrich (TMDB cache) + dedup (btih, source weight) + group (tmdb id or name)
    tmdb_hits, tmdb_rows = 0, 0
    produced, failed = [], []
    for feed in feeds:
        rows = collected[feed][: (args.limit or None)]
        groups = {}
        feed_hits = 0
        for t in rows:
            tmdb = None if args.dry_run else tmdb_match(t["name"], FEEDS[feed]["media_type"])
            tmdb_rows += 1
            if tmdb:
                tmdb_hits += 1
                feed_hits += 1
            gk = group_key(t, tmdb)
            groups.setdefault(gk, {"tmdb": tmdb, "torrents": []})
            groups[gk]["torrents"].append(t)
        sys.stderr.write("feed %s: tmdb matched %d/%d rows\n" % (feed, feed_hits, len(rows)))
        items = []
        for gk, g in groups.items():
            torrents = dedup_torrents(g["torrents"])
            if not torrents:
                continue
            items.append(build_item(g["tmdb"], torrents, FEEDS[feed]["media_type"]))
            if args.limit and len(items) >= args.limit:
                break
        path, n = write_feed(feed, items)
        produced.append((path, n))
        if n == 0 and not FEEDS[feed]["optional"]:
            failed.append(feed)
        print("wrote %s (%d items)" % (path, n))
    sys.stderr.write("tmdb: matched %d/%d rows total\n" % (tmdb_hits, tmdb_rows))
    sys.stderr.write("tmdb: calls=%d accepted=%d debug_left=%d\n" % (
        _TMDB_CALLS, _TMDB_ACCEPTED, globals().get("_TMDB_DEBUG_LEFT", 0)))

    if not args.dry_run:
        save_cache(_TMDB_CACHE)
    if failed:
        sys.stderr.write("feeds empty (no-push guard): %s\n" % ", ".join(failed))
        return 1
    return 0

def write_feed(feed, items):
    os.makedirs(OUT_DIR, exist_ok=True)
    now = datetime.utcnow()
    payload = {"date": now.strftime("%d.%m.%Y"), "time": now.strftime("%H:%M:%S"), "items": items}
    path = os.path.join(OUT_DIR, "%s_id.json" % feed)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return path, len(items)

if __name__ == "__main__":
    sys.exit(main())