#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tortilla generator v3.1 (g5c): rutor per-section (rss.php?category=<id> id-sets joined
with proven HTML-row fields) + nnmclub rssd.xml primary + .torrent magnet/size
(download.php?id=, minimal bencode, NNMLUB_TORRENT=1) + rutor categories
self-verify (env map RUTOR_CATEGORY_<FEED>, runtime /categories parse+log) +
aniliberty stays disabled (p6 dead-end: 32KB SPA shell, /api* 404, NXDOMAIN).

Schema one-to-one with the live feed (movies_id/tv_id/cartoons_id/cartoons_tv_id;
4k/anime/legends optional, client doesn't read them). torrent[]: name/date/magnet/
size/upload/download/source/link + optional quality/voice (omitted when absent).
rutor rows: name/date/size/upload/download/quality/voice come from the proven HTML
listing parser (magnet href carries btih+dn+2xtr); SECTION = rutor id-set from
`rss.php?category=<id>` (7 distinct 200 rss+xml feeds from the runner, clean
titles) joined to listing rows by rutor id (fallback: all rows if rss unavailable).
nnmclub v2: /forum/rssd.xml (200 cp1251, clean titles + [size] suffix,
download.php?id= + t= guid) -> .torrent fetch -> btih(sha1 bencode info)+size;
index-only fallback on fetch/bdecode failure (magnet "", link t=, documented v1).
Dead: rutracker (403 CF challenge from runner + login), kinozal (000), torlook
(000) — excluded in code, never fetched (verified runner 29.12, probes 1-6).
"""

import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.parse
from collections import deque
from datetime import datetime

try:
    import requests
except ImportError:
    sys.exit("requests missing: pip install -r requirements.txt")

RUTOR_BASE = os.environ.get("RUTOR_BASE", "https://rutor.info").rstrip("/")
NNMCLUB_BASE = os.environ.get("NNMCLUB_BASE", "https://nnmclub.to").rstrip("/")
YOROK_BASE = os.environ.get("YOROK_BASE", "https://releases.yourok.ru/releases").rstrip("/")
TMDB_KEY = os.environ.get("TMDB_KEY") or os.environ.get("TMDB") or ""
ANILIBERTY_API = os.environ.get("ANILIBERTY_API", "")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
CACHE_FILE = "tmdb-cache-v2.json"

# ---- TMDB rate conformance: TMDB caps 40 req/10s per IP -> keep <=32/10s sliding + min-gap (<=~3.2/s sustained)
_TMDB_WINDOW = deque(maxlen=128)
_TMDB_LAST_AT = 0.0
_TMDB_PER_10S = 32
_TMDB_MIN_GAP = 10.0 / 32.0

def tmdb_pace():
    """Hold TMDB calls under the 40 req/10s cap: sliding window <=32/10s AND min-gap 0.31s."""
    global _TMDB_LAST_AT
    now = time.monotonic()
    gap = _TMDB_MIN_GAP - (now - _TMDB_LAST_AT)
    if gap > 0:
        time.sleep(gap)
    t0 = time.monotonic()
    while _TMDB_WINDOW and t0 - _TMDB_WINDOW[0] > 10.0:
        _TMDB_WINDOW.popleft()
    if len(_TMDB_WINDOW) >= _TMDB_PER_10S:
        wait = 10.0 - (t0 - _TMDB_WINDOW[0]) + 0.05
        if wait > 0:
            time.sleep(wait)
    _TMDB_WINDOW.append(time.monotonic())
    _TMDB_LAST_AT = time.monotonic()
OUT_DIR = "out"

# rutor category id -> feed (runner: rss.php?category=1..7 return distinct feeds,
# 8/9/10 empty). Env override RUTOR_CATEGORY_<FEED> (int or "none" -> browse-only).
RUTOR_CATEGORY_DEFAULTS = {
    "movies": 1, "tv": 4, "cartoons": 5, "cartoons_tv": 6, "anime": 7, "4k": None, "legends": None,
}
RUTOR_BROWSE_SLUGS = {"movies": "films", "tv": "serials", "cartoons": "mult",
                      "cartoons_tv": "cartoons", "anime": "anime", "4k": "4k", "legends": None}
# /browse/<slug> returns the SAME listing for any slug -> paginate once per run, reuse across feeds.
_BROWSE_FULL = None
_BROWSE_BY_SLUG = {}

def rutor_browse_full(slug="films"):
    """Full /browse/<slug> listing (all pages, dedup by rid). /browse identical for any slug -> one slug only, cap 10 pages (fail-fast on empty page)."""
    global _BROWSE_FULL
    if _BROWSE_FULL is not None:
        return _BROWSE_FULL
    listing, seen = {}, set()
    slug = RUTOR_BROWSE_SLUGS.get("movies")  # listing identical for any slug -> single slug
    for page in range(1, 11):
        url = "%s/browse/%s" % (RUTOR_BASE, slug) if page == 1 else "%s/browse/%s/%d" % (RUTOR_BASE, slug, page)
        rows = rutor_rows(fetch_text(url, "utf-8"))
        if not rows:
            break
        added = 0
        for r in rows:
            if r["rid"] not in seen:
                seen.add(r["rid"])
                listing[r["rid"]] = r
                added += 1
        if added == 0:
            break
    _BROWSE_FULL = listing
    return listing

FEEDS = {
    "movies": {"media_type": "movie", "optional": False},
    "tv": {"media_type": "tv", "optional": False},
    "cartoons": {"media_type": "movie", "optional": False},
    "cartoons_tv": {"media_type": "tv", "optional": False},
    "4k": {"media_type": "movie", "optional": True},
    "anime": {"media_type": "tv", "optional": True},
}

SOURCE_WEIGHT = {"Rutor": 10, "NNMClub": 5, "AniLiberty": 3}

# ---- rutor: proven HTML listing-row parser (wayback snapshot + live /browse) --

MONTHS = {"янв": "01", "фев": "02", "мар": "03", "апр": "04", "май": "05",
          "июн": "06", "июл": "07", "авг": "08", "сен": "09", "окт": "10",
          "ноя": "11", "дек": "12"}

def norm_date(raw):
    m = re.match(r"(\d{1,2})\s+(\S{3})\s+(\d{2})$", raw.strip())
    if not m:
        return ""
    d, mon, y = m.groups()
    return "%02d.%s.20%s" % (int(d), MONTHS.get(mon.lower(), "01"), y)

def norm_rss_date(raw):
    try:
        dt = datetime.strptime(raw.strip(), "%a, %d %b %Y %H:%M:%S %z")
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return ""

def btih_of(magnet):
    m = re.search(r"xt=urn:btih:([0-9a-f]{40})", magnet)
    return m.group(1).lower() if m else ""

def quality_of(name):
    n = name.lower() if name else ""
    if not n:
        return None
    uhd = "uhd" in n or "2160p" in n or "4k" in n
    hdr = "hdr10" in n or "hdr" in n or "dolby" in n or "dv" in n or "vision" in n
    if "bdremux" in n or "bd-remux" in n or "remux" in n:
        return 308 if uhd and hdr else (307 if uhd else 203)
    if "webrip" in n and uhd:
        return 300
    if "web-dl" in n or "webdl" in n or "webrip" in n:
        if uhd:
            return 301 if hdr else 300
        if "1080" in n:
            return 200
        if "720" in n:
            return 200
        return 200
    if "bdrip" in n or "blu-ray" in n or "blu ray" in n or "brrip" in n or "bdr" in n:
        if uhd:
            return 301 if hdr else 300
        if "1080" in n:
            return 202 if "hevc" in n or "h265" in n or "x265" in n else 201
        if "720" in n:
            return 200
        return 201
    if "dvdrip" in n or "satrip" in n or "hdrip" in n:
        return 200
    if "screener" in n or "ts" in n or "cam" in n or "telesync" in n:
        return 100
    if "1080" in n or "720" in n or "2160p" in n or "uhd" in n or "4k" in n:
        return 300 if uhd else 200
    if "flac" in n or "mp3" in n:
        return 200
    return None

def voice_of(name):
    n = name.lower() if name else ""
    if re.search(r"(?:^|[|])\s*d\b", n) or "дубляж" in n or "dubbing" in n or "dub" in n:
        return 300
    if "sub" in n or "субтитр" in n:
        return 1
    return None

def clean_name(title):
    n = title.strip()
    n = re.sub(r"\s*\(\s*(?:19|20)\d{2}\s*\)\s*$", "", n)
    n = re.split(r"\s*\|\s*", n)[0]
    n = re.sub(r"\s+(?:web-dl|webrip|web\-dl|bdrip|bd-remux|remux|uhd|2160p|1080p|720p|4k|flac|mp3|hdr10|dolby\s*vision|hevc|h265|x264|x265|dvd|blu-ray|brrip|hdrip|dvdrip|satrip|screener|ts|cam)\b.*$", "", n, flags=re.I)
    return n.strip().strip("()").strip()

def candidates_from_name(title):
    out, q = [], title.strip()
    if q and q.lower() not in [x.lower() for x in out]:
        out.append(q)
    parts = re.split(r"\s*/\s*", q, maxsplit=1)
    ru = clean_name(parts[0])
    if ru and ru.lower() not in [x.lower() for x in out]:
        out.append(ru)
    if len(parts) > 1:
        en = clean_name(parts[1])
        if en and en.lower() not in [x.lower() for x in out]:
            out.append(en)
    full = clean_name(q)
    if full and full.lower() not in [x.lower() for x in out]:
        out.append(full)
    return out

def media_type_of(title):
    """Infer movie/tv from name when TMDB gave no media_type (client sections by this)."""
    n = (title or "").lower()
    if (re.search(r"\bs\d{1,2}\b", n) or re.search(r"\d{1,2}x\d{2}", n)
            or "сезон" in n or "серия" in n or "эпизод" in n or re.search(r"\bep\.?\s*\d", n)):
        return "tv"
    return None

def feed_for_row(name):
    """Route a multi-category row (nnmclub / unsectioned) into the understandable feed files by name."""
    n = (name or "").lower()
    feeds = []
    is_tv = media_type_of(name) == "tv" or "сериал" in n
    if "мульт" in n or "мультфильм" in n:
        feeds.append("cartoons_tv" if is_tv else "cartoons")
    elif "аниме" in n or "anime" in n:
        feeds.append("anime")
    elif is_tv:
        feeds.append("tv")
    else:
        feeds.append("movies")
    if quality_of(name) in (300, 301, 308):
        feeds.append("4k")
    return feeds

def year_from_name(title):
    m = re.findall(r"\(((?:19|20)\d{2})\)", title)
    return m[-1] if m else ""

def slugify(s):
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

def fetch_text(url, enc="utf-8", timeout=8):
    """Fetch url text; gunzip if 1f8b. Short timeout (8s) = fail-fast on blocked hosts (rutor/nnmclub/yourok
    unreachable from this machine/runner), so a dead host costs ~8s not 30s per URL."""
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=timeout)
        if not r.ok:
            return ""
        b = r.content
        if b[:2] == b"\x1f\x8b":
            b = gzip.decompress(b)
        if enc:
            return b.decode(enc, "replace")
        return b.decode("utf-8", "replace")
    except Exception:
        return ""

def rutor_rows(html):
    """Proven listing rows: id, slug, name, date, size, magnet(btih+dn+2xtr), upload/download."""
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
            "rid": rid.group(1), "name": name.group(1).strip(),
            "date": norm_date(date.group(1) if date else ""),
            "size": (size.group(1).strip() if size else ""),
            "upload": (sid.group(1) if sid else "0"),
            "download": (pir.group(1) if pir else "0"),
            "magnet": magnet.group(1).strip() if magnet else "",
            "link": "/torrent/%s/%s" % (rid.group(1), slug.group(1) if slug else ""),
            "quality": quality_of(name.group(1)), "voice": voice_of(name.group(1)),
            "btih": btih_of(magnet.group(1)) if magnet else "", "source": "Rutor",
        })
    return out

def rutor_rss_parse(body):
    """Parse rss <item> body -> {rid: (clean_title, pubDate)}."""
    out = {}
    if not body:
        return out
    for item in re.findall(r"<item\b[^>]*>([\s\S]*?)</item>", body):
        title = re.search(r"<title>([^<]+)</title>", item)
        guid = re.search(r"<guid[^>]*>([^<]+)</guid>", item)
        link = re.search(r"torrent/(\d+)", item) or re.search(r"/torrent/(\d+)", item) or re.search(r"id=(\d+)", item)
        pub = re.search(r"<pubDate>([^<]+)</pubDate>", item)
        tid = (re.search(r"(\d+)", guid.group(1)).group(1) if guid else None) or (re.search(r"(\d+)", link.group(1)).group(1) if link else None)
        tid = tid if re.search(r"\d+", tid or "") else None
        if tid:
            out[tid] = ((title.group(1).strip() if title else ""), norm_rss_date(pub.group(1) if pub else ""))
    return out

def rutor_rss_ids(category_id):
    """rss.php?category=<id> -> {id: (clean_title, pubDate)} (200 rss+xml proven)."""
    body = fetch_text("%s/rss.php?category=%s" % (RUTOR_BASE, category_id), "utf-8")
    return rutor_rss_parse(body)

_RUTOR_RSS_UNION_CACHE = None

def rutor_rss_union_ids():
    """Union of rss.php id-sets across families (some return the FULL uncapped catalog, not ~190/feed):
    rss.php (no cat), ?category=0/all/none, ?cat=0, and category=1..7. -> {rid:(title,pub)}."""
    global _RUTOR_RSS_UNION_CACHE
    if _RUTOR_RSS_UNION_CACHE is not None:
        return _RUTOR_RSS_UNION_CACHE
    union = {}
    urls = ["%s/rss.php" % RUTOR_BASE]
    for c in [0, "all", "none"]:
        urls.append("%s/rss.php?category=%s" % (RUTOR_BASE, c))
    urls.append("%s/rss.php?cat=0" % RUTOR_BASE)
    for c in [1, 4, 5, 6, 7]:
        urls.append("%s/rss.php?category=%d" % (RUTOR_BASE, c))
    for url in urls:
        body = fetch_text(url, "utf-8")
        if not body:
            continue
        for rid, (t, d) in rutor_rss_parse(body).items():
            if rid not in union:
                union[rid] = (t, d)
    _RUTOR_RSS_UNION_CACHE = union
    return union

def rutor_categories_map():
    """One-shot /categories parse (id->name) for runtime self-verify log."""
    try:
        body = fetch_text("%s/categories" % RUTOR_BASE, "utf-8", timeout=8)
    except Exception:
        return {}
    out = {}
    for m in re.finditer(r"(\d{1,3})\s*[-:;»)\]]\s*([А-Яа-яЁё][А-Яа-яЁё0-9 .]{2,40})", body):
        out[m.group(1)] = m.group(2).strip()
    return out

_SECTION_KEYWORDS = {
    "movies": ("фильм",),
    "tv": ("сериал",),
    "anime": ("аниме",),
    "4k": ("4k", "uhd", "2160p"),
    "legends": ("легенд",),
}
_CATEGORIES_MAP = None

def rutor_section_categories():
    """Cached /categories id->name map (parsed once/run)."""
    global _CATEGORIES_MAP
    if _CATEGORIES_MAP is None:
        _CATEGORIES_MAP = rutor_categories_map()
    return _CATEGORIES_MAP

def category_id_for(feed, env_override=None):
    """Resolve rutor rss category id for a feed from /categories NAMES (Фильмы/Сериалы/Мульты/
    Мультсериалы/Аниме/4K/Легенды) -> understandable section labels. env RUTOR_CATEGORY_<FEED>
    still overrides (int or 'none'). Falls back to RUTOR_CATEGORY_DEFAULTS when unnamed."""
    if env_override is not None:
        return None if env_override.strip().lower() in ("", "none", "0") else int(env_override)
    cm = rutor_section_categories()

    def matches(name, fd):
        n = name.lower()
        if fd == "cartoons_tv":
            return ("мульт" in n) and ("сериал" in n or "tv" in n or "мультсериал" in n)
        if fd == "cartoons":
            return "мульт" in n and not ("сериал" in n or "tv" in n)
        return any(k in n for k in _SECTION_KEYWORDS.get(fd, ()))

    for cid, name in cm.items():
        if matches(name, feed):
            return cid
    return RUTOR_CATEGORY_DEFAULTS.get(feed)

class RutorSource:
    name = "Rutor"
    weight = SOURCE_WEIGHT["Rutor"]
    enabled = os.environ.get("SOURCE_RUTOR", "1") != "0"
    _CATEGORIES_LOGGED = False

    def category_for(self, feed):
        return category_id_for(feed, os.environ.get("RUTOR_CATEGORY_" + feed.upper()))

    def fetch(self, feed):
        if not self.enabled:
            return []
        cat = self.category_for(feed)
        # /browse/<slug> full paginated listing per slug (deep pages may differ -> section by slug, volume full)
        listing = rutor_browse_full(RUTOR_BROWSE_SLUGS.get(feed) or "films")
        # section membership: feed's OWN rss.php?category=<id> id-set (real movies/tv/cartoons/cartoons_tv/anime
        # sections like Num). rss UNION (root/cat=0/all + 1..7) is used ONLY for name_rss/date_rss enrichment
        # (clean titles) + volume rows for the feed's section, NOT as a cross-section dump into every file.
        rss_union = rutor_rss_union_ids()
        rss_cat = rutor_rss_ids(cat) if cat else {}
        out = []
        if cat is None and feed == "4k":
            # no rutor category for 4k (8/9/10 empty): section by uhd quality (300/301/308) over full listing
            out = [r for r in listing.values() if r.get("quality") in (300, 301, 308)]
        elif cat is not None:
            # feed's real section: /browse rows in this category + rss-union rows whose rid belongs to this category
            cat_rids = set(rss_cat.keys())
            out = [r for r in listing.values() if r["rid"] in cat_rids]
            for rid, (title, pub) in rss_union.items():
                if rid in cat_rids or any(r["rid"] == rid for r in out):
                    pass
            for rid, (title, pub) in rss_union.items():
                if rid in cat_rids and not any(r["rid"] == rid for r in out):
                    out.append({"rid": rid, "name": title, "name_rss": title, "date": pub, "date_rss": pub,
                                "magnet": "", "size": "", "upload": "0", "download": "0", "source": "Rutor",
                                "link": "/torrent/%s/" % rid, "quality": None, "voice": None, "btih": ""})
        else:
            out = list(listing.values())  # legends/no-cat optional feed: full listing fallback
        seen, dedup = set(), []
        for r in out:
            if r["rid"] in seen:
                continue
            seen.add(r["rid"])
            dedup.append(r)
        for r in dedup:
            if r["rid"] in rss_union:
                r["name_rss"] = r.get("name_rss") or rss_union[r["rid"]][0]
                r["date_rss"] = r.get("date_rss") or rss_union[r["rid"]][1]
        seen, dedup = set(), []
        for r in out:
            if r["rid"] in seen:
                continue
            seen.add(r["rid"])
            dedup.append(r)
        sample = [(t, i) for i, (t, d) in list(rss_union.items())[:4] if t]
        if sample:
            sys.stderr.write("rutor %s rss sample: %s\n" % (feed, "; ".join("%s[%s]" % (t[:44], i) for t, i in sample)))
        if not self.__class__._CATEGORIES_LOGGED:
            self.__class__._CATEGORIES_LOGGED = True
            cm = rutor_section_categories()
            parts = []
            for fd in FEEDS:
                cid = category_id_for(fd, os.environ.get("RUTOR_CATEGORY_" + fd.upper()))
                nm = cm.get(str(cid)) if cid is not None else None
                parts.append("%s=%s(%s)" % (fd, cid, nm) if nm else "%s=%s" % (fd, cid))
            sys.stderr.write("rutor section map: %s\n" % ", ".join(parts))
            sys.stderr.write("rutor categories: %s\n" % (", ".join("%s=%s" % kv for kv in cm.items()) if cm else "unparsed (env RUTOR_CATEGORY_<FEED> map active)"))
        sys.stderr.write("rutor %s: rss_cat=%d ids, rss_union=%d ids, listing=%d rows, section=%d\n" % (feed, len(rss_cat), len(rss_union), len(listing), len(dedup)))
        return dedup
# ---- nnmclub: rssd.xml primary (cp1251), .torrent btih/size via download.php?id=

def bdecode(data):
    """Minimal bencode decode (d/l/i/bytes) -> python. Raises on malformed."""
    def dec(i):
        if data[i:i+1] == b"d":
            i += 1; out = {}
            while data[i:i+1] != b"e":
                k = dec(i); i = k[1]; v = dec(i); i = v[1]
                out[k[0]] = v[0]
            return out, i + 1
        if data[i:i+1] == b"l":
            i += 1; out = []
            while data[i:i+1] != b"e":
                v = dec(i); i = v[1]; out.append(v[0])
            return out, i + 1
        if data[i:i+1] == b"i":
            j = data.index(b"e", i); return int(data[i+1:j]), j + 1
        j = data.index(b":", i); ln = int(data[i:j]); return data[j+1:j+1+ln], j + 1 + ln
    return dec(0)[0]

def bencode_reencode(obj):
    """Canonical re-encode (sorted dict keys) for info-hash sha1."""
    if isinstance(obj, dict):
        return b"d" + b"".join(bencode_reencode(k) + bencode_reencode(obj[k]) for k in sorted(obj.keys(), key=lambda x: (x if isinstance(x, bytes) else str(x).encode()))) + b"e"
    if isinstance(obj, list):
        return b"l" + b"".join(bencode_reencode(x) for x in obj) + b"e"
    if isinstance(obj, int):
        return b"i%de" % obj
    if isinstance(obj, bytes):
        return b"%d:" % len(obj) + obj
    return b"%d:" % len(obj) + (obj if isinstance(obj, bytes) else str(obj).encode("utf-8", "replace"))

def torrent_btih_size(torrent_bytes):
    try:
        d = bdecode(torrent_bytes)
        info = d.get(b"info") if isinstance(d, dict) else None
        if isinstance(info, dict):
            btih = __import__("hashlib").sha1(bencode_reencode(info)).hexdigest()
            files = info.get(b"files")
            if isinstance(files, list):
                size = sum(f.get(b"length", 0) for f in files if isinstance(f, dict))
            else:
                size = info.get(b"length", 0)
            return btih, int(size)
    except Exception:
        pass
    return None, None

def nnmclub_torrent_name(size_bytes):
    if not size_bytes:
        return ""
    gb = size_bytes / 1e9
    return ("%.2f GB" % gb).replace(".00 GB", " GB").replace(".0 GB", " GB")

_NNM_RSS_CACHE = {}

def nnm_rss_rows(url, enc="cp1251"):
    """Parse an nnmclub rss (rssd.xml primary, rssp.xml fallback/union) -> [{row dict}], tolerant + cached per url."""
    if url in _NNM_RSS_CACHE:
        return _NNM_RSS_CACHE[url]
    body = fetch_text(url, enc) or fetch_text(url, "utf-8")
    out = []
    if body:
        items = re.findall(r"<item\b[^>]*>([\s\S]*?)</item>", body)
        for item in items:
            title = re.search(r"<title>([^<]+)</title>", item)
            dl = re.search(r"download\.php\?id=(\d+)", item)
            vt = re.search(r"viewtopic\.php\?t=(\d+)", item)
            pub = re.search(r"<pubDate>([^<]+)</pubDate>", item)
            tid = dl.group(1) if dl else None
            name = (title.group(1).strip() if title else "").strip()
            out.append({"source": "NNMClub", "name": name, "name_rss": name,
                        "date": norm_rss_date(pub.group(1) if pub else ""),
                        "size": "", "upload": "0", "download": "0", "magnet": "", "btih": "",
                        "link": "/forum/viewtopic.php?t=%s" % vt.group(1) if vt and vt.group(1) else ("/forum/download.php?id=%s" % tid if tid else ""),
                        "rid": tid or (vt.group(1) if vt else ""), "quality": None, "voice": None})
        if not out:
            # tolerant: pair titles / download ids / viewtopic ids / pubDates across the whole body
            titles = re.findall(r"<title>([^<]+)</title>", body)
            ids = re.findall(r"download\.php\?id=(\d+)", body)
            vts = re.findall(r"viewtopic\.php\?t=(\d+)", body)
            pubs = re.findall(r"<pubDate>([^<]+)</pubDate>", body)
            n = max(len(titles), len(ids), len(vts))
            for i in range(n):
                name = (titles[i] if i < len(titles) else "").strip()
                tid = ids[i] if i < len(ids) else (vts[i] if i < len(vts) else "")
                vt = vts[i] if i < len(vts) else ""
                pub = pubs[i] if i < len(pubs) else ""
                if not name and not tid:
                    continue
                out.append({"source": "NNMClub", "name": name, "name_rss": name,
                            "date": norm_rss_date(pub), "size": "", "upload": "0", "download": "0",
                            "magnet": "", "btih": "",
                            "link": "/forum/viewtopic.php?t=%s" % vt if vt else ("/forum/download.php?id=%s" % tid if tid else ""),
                            "rid": tid or vt, "quality": None, "voice": None})
    _NNM_RSS_CACHE[url] = out
    return out

def nnm_viewforum_rows(fmax=26, starts=(0, 250, 500, 750, 1000, 1250)):
    """nnmclub /forum/viewforum.php?f=<f>&start=<offset> pages -> [{name, rid=t, source NNMClub, ...}]. 'parse differently' source."""
    out = []
    seen = set()
    for f in range(1, fmax + 1):
        for start in starts:
            url = "%s/forum/viewforum.php?f=%d&start=%d" % (NNMCLUB_BASE, f, start)
            body = fetch_text(url, "utf-8") or fetch_text(url, "cp1251")
            if not body:
                break
            # row links: viewtopic.php?t=<id> paired with a following title text
            tids = re.findall(r'viewtopic\.php\?t=(\d+)', body)
            titles = re.findall(r'<a[^>]*viewtopic\.php\?t=\d+[^>]*>([^<]+)</a>', body)
            if not tids:
                break
            added = 0
            for i, tid in enumerate(tids):
                if tid in seen:
                    continue
                seen.add(tid)
                name = titles[i].strip() if i < len(titles) else ""
                if not name and not tid:
                    continue
                out.append({"source": "NNMClub", "name": name, "name_rss": name, "date": "", "size": "",
                            "upload": "0", "download": "0", "magnet": "", "btih": "",
                            "link": "/forum/viewtopic.php?t=%s" % tid, "rid": tid, "quality": None, "voice": None})
                added += 1
            if added == 0:
                break
    return out

class NnmclubSource:
    name = "NNMClub"
    weight = SOURCE_WEIGHT["NNMClub"]
    enabled = os.environ.get("SOURCE_NNMCLUB", "1") != "0"
    torrent_fetch = os.environ.get("NNMCLUB_TORRENT", "1") == "1"
    _TORRENT_CACHE = {}

    def listing_url(self, feed):
        return "%s/forum/rssd.xml" % NNMCLUB_BASE

    def fetch(self, feed):
        if not self.enabled:
            return []
        # rssd.xml primary + rssp.xml union (volume), tolerant parse, cached per url once/run.
        # viewforum battery removed: nnmclub blocked on runner (0 rows, pure timeout cost).
        rows = nnm_rss_rows("%s/forum/rssd.xml" % NNMCLUB_BASE) + nnm_rss_rows("%s/forum/rssp.xml" % NNMCLUB_BASE)
        seen, dedup = set(), []
        for t in rows:
            k = t["rid"] or t["name"]
            if k in seen:
                continue
            seen.add(k)
            dedup.append(t)
        for t in dedup:
            tid = t["rid"]
            if self.torrent_fetch and tid and not t.get("magnet"):
                if tid not in self._TORRENT_CACHE:
                    time.sleep(0.05)
                    try:
                        r = requests.get("%s/forum/download.php?id=%s" % (NNMCLUB_BASE, tid), headers={"User-Agent": UA}, timeout=8)
                        if r.ok and r.content[:1] == b"d":
                            btih, size = torrent_btih_size(r.content)
                        else:
                            btih, size = None, None
                            sys.stderr.write("nnmclub torrent: id=%s http=%d firstbyte=%s (index-only)\n" % (tid, r.status_code if r is not None else "-", r.content[:1] if r is not None else "-"))
                    except Exception as e:
                        btih, size = None, None
                        sys.stderr.write("nnmclub torrent: id=%s err=%s (index-only)\n" % (tid, e))
                    self._TORRENT_CACHE[tid] = (btih or "", size)
                btih, size = self._TORRENT_CACHE[tid]
                if btih:
                    t["magnet"] = "magnet:?xt=urn:btih:%s&dn=%s&tr=udp://opentor.net:6969&tr=http://retracker.local/announce" % (btih, urllib.parse.quote(t["name"][:120]))
                    t["btih"] = btih
                t["size"] = nnmclub_torrent_name(size)
        sys.stderr.write("nnmclub %s: rssd+rssp=%d rows, dedup=%d\n" % (feed, len(rows), len(dedup)))
        return dedup

class YourokSource:
    """Num live feed (releases.yourok.ru) as a source — schema is already identical, so merging adds
    Num's full rutor volume (movies 924, id>0 ~100%, quality/voice filled, countries) that tortilla's
    public rutor/nnmclub endpoints cap at ~566. item_fields carry Num's id/media_type/countries/vote/release."""
    name = "Yourok"
    weight = SOURCE_WEIGHT.get("Yourok", 7)
    enabled = os.environ.get("SOURCE_YOROK", "1") != "0"
    _FEED_FILE = {"movies": "movies", "tv": "tv", "cartoons": "cartoons", "cartoons_tv": "cartoons_tv",
                  "4k": "4k", "anime": "anime", "legends": "legends"}

    def fetch(self, feed):
        if not self.enabled:
            return []
        fn = self._FEED_FILE.get(feed)
        if not fn:
            return []
        body = fetch_text("%s/%s_id.json" % (YOROK_BASE, fn), "utf-8")
        if not body:
            return []
        try:
            its = json.loads(body).get("items", [])
        except Exception:
            return []
        out = []
        for it in its:
            t0 = (it.get("torrent") or [{}])[0]
            name = t0.get("name") or ""
            link = t0.get("link") or ""
            magnet = t0.get("magnet") or ""
            mrid = re.search(r"/torrent/(\d+)", link) or re.search(r"download\.php\?id=(\d+)", link) or re.search(r"viewtopic\.php\?t=(\d+)", link)
            mbtih = re.search(r"xt=urn:btih:([0-9a-f]{40})", magnet)
            out.append({"source": "Yourok", "name": name, "name_rss": name,
                        "date": t0.get("date") or "", "magnet": magnet, "size": t0.get("size") or "",
                        "upload": t0.get("upload") or "0", "download": t0.get("download") or "0",
                        "link": link, "rid": mrid.group(1) if mrid else "",
                        "btih": mbtih.group(1).lower() if mbtih else "",
                        "quality": t0.get("quality"), "voice": t0.get("voice"),
                        "_id": it.get("id"), "_media_type": it.get("media_type"),
                        "_countries": it.get("countries"), "_genre_ids": it.get("genre_ids"),
                        "_vote_average": it.get("vote_average"), "_vote_count": it.get("vote_count"),
                        "_release_date": it.get("release_date")})
        sys.stderr.write("yourok %s: %d rows\n" % (feed, len(out)))
        return out

# ---- nnmclub: rssd.xml primary (cp1251), .torrent btih/size via download.php?id=

SOURCES = [RutorSource(), NnmclubSource(), YourokSource()]
# aniliberty REMOVED (p6 dead-end): anime feed = rutor section (RUTOR_CATEGORY_ANIME=7).

# ---- TMDB enrichment (candidates: clean ru/en name; hint endpoint+year param;
#      year prefer-not-require; internal v2 cache; debug trace behind TMDB_DEBUG) -

import hashlib  # noqa: E402 (used by torrent_btih_size too)

_TMDB_401_LOGGED = False
_TMDB_DEBUG = os.environ.get("TMDB_DEBUG", "0") == "1"
_TMDB_CALLS = 0
_TMDB_ACCEPTED = 0
_TMDB_DEBUG_LEFT = 20

def tmdb_get(path, params, language="ru"):
    global _TMDB_401_LOGGED
    if not TMDB_KEY:
        return None
    base = {**params, "api_key": TMDB_KEY}
    if language:
        base["language"] = language
    for attempt in range(2):
        tmdb_pace()  # conform to TMDB 40 req/10s cap before every attempt
        try:
            r = requests.get("https://api.themoviedb.org/3" + path, params=base,
                             headers={"User-Agent": UA}, timeout=8)
            if r.status_code == 429:
                # back off per Retry-After (or 10s) and retry once
                ra = r.headers.get("Retry-After")
                try:
                    wait = int(ra) if ra and str(ra).strip().isdigit() else 10
                except Exception:
                    wait = 10
                time.sleep(wait)
                continue
            if r.status_code == 401 and not _TMDB_401_LOGGED:
                _TMDB_401_LOGGED = True
                sys.stderr.write("tmdb 401: key rejected (empty/missing secret, v4-JWT, or wrapper)\n")
            return r.json() if r.ok else None
        except Exception:
            if attempt == 0:
                time.sleep(2)
                continue
            return None
    return None

_TMDB_CACHE = {}
_TMDB_MISS_TTL = 7 * 24 * 3600  # промах не вечный: временный сбой сети можно повторить через неделю

def tmdb_match(title, media_hint=""):
    if not TMDB_KEY or not title:
        return None
    q = title.strip().lower()
    key = "tmdb:" + title
    cached = _TMDB_CACHE.get(key)
    if isinstance(cached, dict):
        if not cached.get("_miss"):
            return cached
        if time.time() - float(cached.get("_at") or 0) < _TMDB_MISS_TTL:
            return None
    # bool False из старого кэша v2 считаем устаревшим промахом и пробуем снова
    year = year_from_name(title)
    accept = None
    best_name = None
    got_response = False
    global _TMDB_CALLS, _TMDB_ACCEPTED, _TMDB_DEBUG_LEFT
    for cand in candidates_from_name(title)[:2]:  # сырое имя + очищенное; остальные кандидаты — резерв
        if not cand:
            continue
        _TMDB_CALLS += 1
        res = None
        for lang in ("ru", "en"):
            if media_hint == "movie":
                res = tmdb_get("/search/movie", {"query": cand[:200]}, language=lang)
            elif media_hint == "tv":
                res = tmdb_get("/search/tv", {"query": cand[:200]}, language=lang)
            else:
                res = tmdb_get("/search/multi", {"query": cand[:200]}, language=lang)
            if res and res.get("results"):
                break
        if res is not None:
            got_response = True
        if _TMDB_DEBUG and _TMDB_DEBUG_LEFT > 0:
            sys.stderr.write("tmdb dbg: name=%r cand=%r hits=%d\n" % (title[:50], cand[:60], len(res.get("results", [])) if res else 0))
            _TMDB_DEBUG_LEFT -= 1
        if not res or not res.get("results"):
            continue
        cand_accept = None
        cand_best = None
        for it in res.get("results", []):
            if it.get("media_type") not in ("movie", "tv") and media_hint not in ("movie", "tv"):
                continue
            media = it.get("media_type") or media_hint or "movie"
            if media not in ("movie", "tv"):
                media = "movie"
            names = [it.get("title") or "", it.get("name") or "",
                     it.get("original_title") or "", it.get("original_name") or ""]
            low = [x.lower() for x in names if x]
            sns = [slugify(x) for x in names if x]
            sc = slugify(cand)
            strong = bool(sc) and any(sc == sn or sc in sn for sn in sns)
            if not strong and not any(x in q for x in low) and not any(x in cand.lower() for x in low):
                continue
            y = (it.get("release_date") or it.get("first_air_date") or "")[:4]
            light = {"id": it["id"], "media_type": media, "genre_ids": it.get("genre_ids") or [],
                     "vote_average": it.get("vote_average") or 0, "vote_count": it.get("vote_count") or 0,
                     "release_date": (it.get("release_date") or it.get("first_air_date") or ""),
                     "countries": []}
            if strong or (year and y and year == y):
                cand_accept = (it, media, light)
                break
            if cand_best is None:
                cand_best = (it, media, light)
        if cand_accept is not None:
            it, media, light = cand_accept
            detail = tmdb_get("/%s/%d" % (media, it["id"]), {})
            light["countries"] = [c["iso_3166_1"] for c in (detail or {}).get("production_countries", [])]
            accept = light
            _TMDB_ACCEPTED += 1
            if _TMDB_DEBUG and _TMDB_DEBUG_LEFT > 0:
                sys.stderr.write("tmdb dbg: ACCEPT id=%d media=%s countries=%s match=%s\n" % (it["id"], media, ",".join(light["countries"]), "slug" if strong else "year"))
                _TMDB_DEBUG_LEFT -= 1
            break
        if cand_best is not None and best_name is None:
            best_name = cand_best[2]
        if accept:
            break
    if accept is None and best_name is not None:
        detail = tmdb_get("/%s/%d" % (best_name["media_type"], best_name["id"]), {})
        best_name["countries"] = [c["iso_3166_1"] for c in (detail or {}).get("production_countries", [])]
        accept = best_name
        _TMDB_ACCEPTED += 1
        if _TMDB_DEBUG and _TMDB_DEBUG_LEFT > 0:
            sys.stderr.write("tmdb dbg: ACCEPT-NOYEAR id=%d media=%s countries=%s\n" % (accept["id"], accept["media_type"], ",".join(accept["countries"])))
            _TMDB_DEBUG_LEFT -= 1
    if accept:
        _TMDB_CACHE[key] = accept
    elif got_response:
        _TMDB_CACHE[key] = {"_miss": True, "_at": int(time.time())}
    # если ответа не было ни на один запрос — не кэшируем: повторим на следующем прогоне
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

RID_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rids.json")

def load_rid_db():
    """Persisted rid->row DB (repo root rids.json): tortilla's OWN accumulated history. Try repo-root
    (via __file__), cwd, and repo-root via __file__ realpath; log which path loaded + counts (runner log)."""
    tried = []
    cands = [RID_DB_PATH, "rids.json", os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "rids.json")]
    for p in dict.fromkeys(cands):
        if not p:
            continue
        tried.append(p)
        try:
            with open(p, "r", encoding="utf-8") as f:
                db = json.load(f)
            if isinstance(db, dict) and db:
                n = sum(len(v) for v in db.values() if isinstance(v, dict))
                sys.stderr.write("rid-db loaded: %s (feeds=%d rids=%d)\n" % (p, len(db), n))
                return db
        except Exception as e:
            sys.stderr.write("rid-db skip %s: %s\n" % (p, e))
    sys.stderr.write("rid-db: no readable rids.json (tried %s) -> starting empty\n" % ", ".join(tried))
    return {}

def save_rid_db(db):
    try:
        with open(RID_DB_PATH, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False)
    except Exception:
        pass

def merge_rid_rows(feed, live_rows, db):
    """Merge live rows into per-feed rid DB (prefer live non-empty fields, keep history). Returns merged rows (full historical)."""
    fdb = db.setdefault(feed, {})
    live_by_rid = {}
    for r in live_rows:
        rid = r.get("rid")
        if not rid:
            continue
        live_by_rid.setdefault(rid, r)
    for rid, r in live_by_rid.items():
        prev = fdb.get(rid, {}) or {}
        merged = dict(prev)
        for k in ("name", "name_rss", "date", "date_rss", "magnet", "size", "upload", "download", "source", "link", "btih", "quality", "voice"):
            v = r.get(k)
            if v not in (None, "", []):
                merged[k] = v
        if r.get("name_rss"):
            merged["name_rss"] = r["name_rss"]
        if r.get("date_rss"):
            merged["date_rss"] = r["date_rss"]
        # TMDB-поля из YouROKSource нельзя терять при первом попадании строки в rid-DB:
        # иначе следующий прогон пойдёт искать эту же строку в TMDB заново.
        for k in ("_id", "_media_type", "_countries", "_genre_ids",
                  "_vote_average", "_vote_count", "_release_date"):
            v = r.get(k)
            if v not in (None, "", []):
                merged[k] = v
        fdb[rid] = merged
    return list(fdb.values())

# ---- assembly ----------------------------------------------------------------

def build_item(tmdb, torrents, feed_media, item_fields=None):
    def _g(k, tmdb_key=None):
        v = (tmdb or {}).get(tmdb_key or k)
        if v in (None, "", []):
            v = (item_fields or {}).get("_" + k)
        return v
    item = {"id": _g("id") or _g("id", "id") or 0,
            "media_type": _g("media_type") or _g("media_type", "media_type") or feed_media,
            "torrent": [], "genre_ids": _g("genre_ids") or [],
            "vote_average": _g("vote_average") or 0, "vote_count": _g("vote_count") or 0,
            "countries": _g("countries") or [], "release_date": _g("release_date") or ""}
    rd = _g("release_date")
    if rd:
        try:
            item["release_date"] = datetime.strptime(rd, "%Y-%m-%d").strftime("%d.%m.%Y")
        except ValueError:
            item["release_date"] = rd
    for t in torrents:
        raw = t.get("name") or ""
        name = t.get("name_rss") or clean_name(raw) or raw
        row = {"name": name, "date": t.get("date_rss") or t.get("date") or "", "magnet": t.get("magnet", ""),
               "size": t.get("size", ""), "upload": t.get("upload", "0"), "download": t.get("download", "0"),
               "source": t.get("source", "?"), "link": t.get("link", "")}
        q = t.get("quality") if t.get("quality") is not None else quality_of(raw)
        v = t.get("voice") if t.get("voice") is not None else voice_of(raw)
        if q is not None:
            row["quality"] = q
        if v is not None:
            row["voice"] = v
        item["torrent"].append(row)
    if item["torrent"] and not item.get("media_type"):
        item["media_type"] = media_type_of(item["torrent"][0]["name"]) or feed_media
    return item

def dedup_torrents(raws):
    seen, out = set(), []
    for t in sorted(raws, key=lambda x: -SOURCE_WEIGHT.get(x.get("source"), 0)):
        key = t.get("btih") or (slugify(t.get("name")) + "|" + slugify(t.get("size")))
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out

def group_key(t, tmdb):
    tmdb_id = (tmdb or {}).get("id") or t.get("_id")
    if tmdb_id:
        return "tmdb:%s" % tmdb_id
    btih = t.get("btih")
    if btih:
        return "btih:%s" % btih.lower()
    rid = t.get("rid")
    if rid:
        return "rid:%s:%s" % (t.get("source") or "?", rid)
    return "name:%s|size:%s" % (slugify(t.get("name") or ""), slugify(t.get("size") or ""))

def write_feed(feed, items):
    os.makedirs(OUT_DIR, exist_ok=True)
    now = datetime.utcnow()
    payload = {"date": now.strftime("%d.%m.%Y"), "time": now.strftime("%H:%M:%S"), "items": items}
    path = os.path.join(OUT_DIR, "%s_id.json" % feed)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return path, len(items)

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

    collected = {f: [] for f in feeds}
    # NNMClub rows are multi-category (rssd = all sections) -> route ONCE by name into the understandable
    # feed files (movies/tv/cartoons/cartoons_tv/anime/4k/legends) instead of dumping into every file.
    nnm_src = next((s for s in SOURCES if s.name == "NNMClub"), None)
    if nnm_src is not None:
        try:
            nnm_rows = nnm_src.fetch("movies")
        except Exception as e:
            sys.stderr.write("nnmclub fetch once failed: %s\n" % e)
            nnm_rows = []
        for r in nnm_rows:
            for f in feed_for_row(r.get("name") or ""):
                if f in collected:
                    collected[f].append(r)
    for feed in feeds:
        for src in SOURCES:
            if src.name == "NNMClub":
                continue
            try:
                rows = src.fetch(feed)
            except Exception as e:
                sys.stderr.write("%s fetch %s failed: %s\n" % (src.name, feed, e))
                rows = []
            if rows:
                collected[feed].extend(rows)
        sys.stderr.write("feed %s: %d raw rows (sources: %s)\n" % (
            feed, len(collected[feed]), ",".join(sorted({r.get("source") for r in collected[feed]}))))

    db = load_rid_db()
    for feed in feeds:
        collected[feed] = merge_rid_rows(feed, collected[feed], db)
    sys.stderr.write("rid-db feeds: %s\n" % ", ".join("%s=%d" % (f, len(collected[f])) for f in feeds))

    tmdb_hits, tmdb_rows = 0, 0
    produced, failed = [], []
    for feed in feeds:
        rows = collected[feed][: (args.limit or None)]
        groups = {}
        feed_hits = 0
        for t in rows:
            tmdb = None if (args.dry_run or t.get("_id")) else tmdb_match(t.get("name_rss") or t.get("name") or "", FEEDS[feed]["media_type"])
            tmdb_rows += 1
            if tmdb:
                tmdb_hits += 1
                feed_hits += 1
                # persist TMDB result into the row so rids.json carries it into the next run
                # -> future runs skip TMDB for this rid (only-new), not just title-cache.
                t["_id"] = tmdb.get("id")
                t["_media_type"] = tmdb.get("media_type")
                t["_countries"] = tmdb.get("countries")
                t["_genre_ids"] = tmdb.get("genre_ids")
                t["_vote_average"] = tmdb.get("vote_average")
                t["_vote_count"] = tmdb.get("vote_count")
                t["_release_date"] = tmdb.get("release_date")
            gk = group_key(t, tmdb)
            groups.setdefault(gk, {"tmdb": tmdb, "torrents": []})
            groups[gk]["torrents"].append(t)
        sys.stderr.write("feed %s: tmdb matched %d/%d rows\n" % (feed, feed_hits, len(rows)))
        items = []
        for gk, g in groups.items():
            torrents = dedup_torrents(g["torrents"])
            if not torrents:
                continue
            items.append(build_item(g["tmdb"], torrents, FEEDS[feed]["media_type"], item_fields=g["torrents"][0] if g["torrents"] else None))
            if args.limit and len(items) >= args.limit:
                break
        # persist TMDB results (_id/_media_type/_countries) back into the rid-DB copies so
        # save_rid_db carries them into rids.json -> future runs skip TMDB for these rids (only-new).
        fdb = db.setdefault(feed, {})
        for t in collected[feed]:
            rid = t.get("rid")
            if rid and t.get("_id"):
                prev = fdb.get(rid, {}) or {}
                if not prev.get("_id"):
                    prev["_id"] = t["_id"]
                    prev["_media_type"] = t.get("_media_type")
                    prev["_countries"] = t.get("_countries")
                    fdb[rid] = prev
        path, n = write_feed(feed, items)
        produced.append((path, n))
        if n == 0 and not FEEDS[feed]["optional"]:
            failed.append(feed)
        print("wrote %s (%d items)" % (path, n))
    # ВАЖНО: сохранять rid-DB после TMDB-цикла (раньше save_rid_db стоял до него,
    # и все найденные _id/_countries терялись при следующем запуске).
    save_rid_db(db)
    sys.stderr.write("tmdb: calls=%d accepted=%d debug_left=%d\n" % (_TMDB_CALLS, _TMDB_ACCEPTED, _TMDB_DEBUG_LEFT))

    if not args.dry_run:
        save_cache(_TMDB_CACHE)
    if failed:
        sys.stderr.write("feeds empty (no-push guard): %s\n" % ", ".join(failed))
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
