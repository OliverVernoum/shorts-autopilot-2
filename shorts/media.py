"""Fetch real, licence-safe photos for `photo` scenes (Wikimedia Commons).

  fetch(query) -> (path, credit) or None   (cached in media_cache/, never raises)

Only CC0 / public domain / CC BY / CC BY-SA images are used. The credit string must go in the
video description (run.py does this) because CC BY needs attribution.
"""
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "media_cache")
API = "https://commons.wikimedia.org/w/api.php"
UA = "shorts-autopilot/1.0 (https://github.com/OliverVernoum/shorts-autopilot-2)"
OK_LICENCE = re.compile(r"^(cc0|pd|public domain|cc[ -]by(?!-nc)(?!-nd)|cc-by-sa)", re.I)
OK_MIME = {"image/jpeg", "image/png"}


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _relevant(title, query):
    """Every meaningful query word must appear in the Commons file title (stops 'Elden Ring' -> a missile video)."""
    t = re.sub(r"[^a-z0-9]+", " ", title.lower())
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", query.lower()).split() if len(w) >= 3]
    return bool(words) and all(w in t for w in words)


def _ext(url):
    return os.path.splitext(urllib.parse.urlparse(url).path)[1].lower() or ".bin"


def _strip(html):
    return re.sub(r"<[^>]+>", "", html or "").strip()


def _search_all(query):
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": query, "gsrlimit": 12, "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 1200,
    }
    data = json.loads(_get(API + "?" + urllib.parse.urlencode(params)))
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    hits = []
    for pg in pages:
        info = (pg.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not _relevant(pg.get("title", ""), query):
            continue
        if info.get("mime") not in OK_MIME or not OK_LICENCE.match(lic):
            continue
        if info.get("width", 0) < 800 or info.get("height", 0) < 500:
            continue
        who = _strip(meta.get("Artist", {}).get("value", "")) or "Wikimedia Commons"
        credit = f"{who[:60]} / {lic} / Wikimedia Commons"
        hits.append((info.get("thumburl") or info["url"], credit))
    return hits


def _search(query):
    hits = _search_all(query)
    return hits[0] if hits else None


def fetch(query):
    try:
        os.makedirs(CACHE, exist_ok=True)
        key = hashlib.md5(query.lower().encode()).hexdigest()[:16]
        img, meta = os.path.join(CACHE, key + ".jpg"), os.path.join(CACHE, key + ".json")
        if os.path.exists(img) and os.path.exists(meta):
            return img, json.load(open(meta))["credit"]
        hit = _search(query)
        if not hit:
            return None
        url, credit = hit
        with open(img, "wb") as f:
            f.write(_get(url, 40))
        json.dump({"credit": credit, "query": query, "url": url}, open(meta, "w"))
        return img, credit
    except Exception as e:  # network or API trouble must never break a render
        print(f"[media] {query!r}: {e}")
        return None


def fetch_many(query, n=3):
    """-> up to n different licence-safe photos [(path, credit), ...] for one query. Never raises."""
    try:
        os.makedirs(CACHE, exist_ok=True)
        key = "m" + hashlib.md5(query.lower().encode()).hexdigest()[:15]
        meta = os.path.join(CACHE, key + ".json")
        if os.path.exists(meta):
            got = [tuple(x) for x in json.load(open(meta)) if os.path.exists(x[0])]
            if got:
                return got[:n]
        got = []
        for i, (url, credit) in enumerate(_search_all(query)[:n]):
            path = os.path.join(CACHE, f"{key}_{i}.jpg")
            try:
                with open(path, "wb") as f:
                    f.write(_get(url, 40))
                got.append((path, credit))
            except Exception as e:
                print(f"[media] {query!r} #{i}: {e}")
        json.dump(got, open(meta, "w"))
        return got
    except Exception as e:
        print(f"[media] {query!r}: {e}")
        return []


VIDEO_MIME = {"video/webm", "application/ogg", "video/ogg", "video/mp4", "image/gif"}


def _search_clip(query):
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"filetype:video {query}", "gsrlimit": 12, "prop": "imageinfo",
        "iiprop": "url|mime|size|extmetadata",
    }
    data = json.loads(_get(API + "?" + urllib.parse.urlencode(params)))
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    for pg in pages:
        info = (pg.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not _relevant(pg.get("title", ""), query):
            continue
        if info.get("mime") not in VIDEO_MIME or not OK_LICENCE.match(lic):
            continue
        if info.get("size", 0) > 40_000_000:
            continue
        who = _strip(meta.get("Artist", {}).get("value", "")) or "Wikimedia Commons"
        return info["url"], f"{who[:60]} / {lic} / Wikimedia Commons"
    return None


def fetch_clip(query):
    """-> (video_path, credit) or None. Licence-safe clip from Commons, cached, never raises."""
    try:
        os.makedirs(CACHE, exist_ok=True)
        key = "v" + hashlib.md5(query.lower().encode()).hexdigest()[:15]
        meta = os.path.join(CACHE, key + ".json")
        if os.path.exists(meta):
            m = json.load(open(meta))
            if os.path.exists(m["path"]):
                return m["path"], m["credit"]
        hit = _search_clip(query)
        if not hit:
            return None
        url, credit = hit
        path = os.path.join(CACHE, key + _ext(url))
        with open(path, "wb") as f:
            f.write(_get(url, 90))
        json.dump({"credit": credit, "query": query, "url": url, "path": path}, open(meta, "w"))
        return path, credit
    except Exception as e:
        print(f"[media] clip {query!r}: {e}")
        return None


# ---------- current-game footage ----------
# Order: 1) Steam store trailers (official, publisher-supplied, no key needed, PC games),
#        2) yt-dlp on the official trailer (any platform; needs `pip install yt-dlp`).
# Both are short transformative clips for commentary/education; some publishers (e.g. Nintendo)
# still issue Content ID claims, so keep clips short and always credit the publisher.
STEAM_SEARCH = "https://store.steampowered.com/api/storesearch/?cc=us&l=en&term="
STEAM_APP = "https://store.steampowered.com/api/appdetails?cc=us&l=en&appids="


def _steam(query):
    items = json.loads(_get(STEAM_SEARCH + urllib.parse.quote(query))).get("items", [])
    bad = re.compile(r"soundtrack|dlc|demo|artbook|playtest|bundle|upgrade|pack", re.I)
    q = query.lower().strip()
    items = [i for i in items if not bad.search(i.get("name", "")) or bad.search(query)]
    items.sort(key=lambda i: (i["name"].lower() != q, not i["name"].lower().startswith(q)))
    for app in items[:3]:
        data = json.loads(_get(STEAM_APP + str(app["id"]))).get(str(app["id"]), {})
        d = data.get("data") if data.get("success") else None
        if not d or not d.get("movies") or not _relevant(d.get("name", ""), query):
            continue
        mv = d["movies"][0]
        url = ((mv.get("mp4") or {}).get("max") or (mv.get("mp4") or {}).get("480") or
               (mv.get("webm") or {}).get("max") or (mv.get("webm") or {}).get("480") or
               mv.get("hls_h264") or mv.get("dash_h264"))
        if not url:
            print(f"[media] steam {d.get('name')}: movie keys {list(mv)}")
            continue
        pub = ", ".join(d.get("publishers") or []) or "the publisher"
        return url, f'Footage: {d.get("name", app["name"])} trailer, (c) {pub}, via Steam', 6
    print(f"[media] steam: no trailer found for {query!r} ({len(items)} search hits)")
    return None


def _ytdlp(query, out_base):
    import shutil
    import subprocess
    if not shutil.which("yt-dlp"):
        return None
    r = subprocess.run(
        ["yt-dlp", "-q", "--no-playlist", "--max-filesize", "80M", "-f", "mp4/bestvideo[height<=720]",
         "--match-filter", "duration < 400", "-o", out_base + ".%(ext)s",
         "--print", "after_move:%(filepath)s|||%(channel)s|||%(title)s",
         f"ytsearch1:{query} official gameplay trailer"],
        capture_output=True, text=True, timeout=180)
    line = (r.stdout or "").strip().splitlines()[-1:] or [""]
    if r.returncode != 0 or "|||" not in line[0]:
        return None
    path, chan, title = line[0].split("|||", 2)
    return path, f"Footage: {title[:50]} / {chan} (official trailer, via YouTube)", 6


def fetch_game(query):
    """-> (video_path, credit, start_seconds) for a current game, or None. Never raises."""
    try:
        os.makedirs(CACHE, exist_ok=True)
        key = "g" + hashlib.md5(query.lower().encode()).hexdigest()[:15]
        meta = os.path.join(CACHE, key + ".json")
        if os.path.exists(meta):
            m = json.load(open(meta))
            if m["path"].startswith("http") or os.path.exists(m["path"]):
                return m["path"], m["credit"], m["ss"]
        for finder in (_steam, _ytdlp):
            try:
                if finder is _steam:
                    hit = _steam(query)
                    if hit:
                        url, credit, ss = hit
                        if ".m3u8" in url or ".mpd" in url:
                            path = url  # streaming manifest: ffmpeg reads it directly
                        else:
                            path = os.path.join(CACHE, key + _ext(url))
                            with open(path, "wb") as f:
                                f.write(_get(url, 120))
                else:
                    hit = _ytdlp(query, os.path.join(CACHE, key))
                    if hit:
                        path, credit, ss = hit
            except Exception as e:
                print(f"[media] game {query!r} via {finder.__name__}: {e}")
                hit = None
            if hit:
                json.dump({"credit": credit, "query": query, "path": path, "ss": ss}, open(meta, "w"))
                return path, credit, ss
        return None
    except Exception as e:
        print(f"[media] game {query!r}: {e}")
        return None


# ---------- a specific real moment (record runs, events): short clip of a YouTube video ----------
def fetch_video(search=None, url=None, start=0, length=8):
    """-> (path, credit) for `length` s from `start` of a YouTube video (url, or the top result of
    `search`), or None. Only that section is downloaded. Used for short commentary clips of real
    moments (a record run, a reveal); the credit names the uploader. Never raises."""
    import shutil
    import subprocess
    try:
        if not shutil.which("yt-dlp") or not (search or url):
            return None
        os.makedirs(CACHE, exist_ok=True)
        key = "y" + hashlib.md5(f"{url or search}|{start}|{length}".lower().encode()).hexdigest()[:15]
        meta = os.path.join(CACHE, key + ".json")
        if os.path.exists(meta):
            m = json.load(open(meta))
            if os.path.exists(m["path"]):
                return m["path"], m["credit"]
        target = url or f"ytsearch1:{search}"
        r = subprocess.run(
            ["yt-dlp", "-q", "--no-playlist", "-f", "mp4[height<=720]/bestvideo[height<=720]/best",
             "--download-sections", f"*{start}-{start + length}", "--force-keyframes-at-cuts",
             "-o", os.path.join(CACHE, key + ".%(ext)s"),
             "--print", "after_move:%(filepath)s|||%(channel)s|||%(title)s", target],
            capture_output=True, text=True, timeout=300)
        line = (r.stdout or "").strip().splitlines()[-1:] or [""]
        if r.returncode != 0 or "|||" not in line[0]:
            print(f"[media] video {target!r}: {(r.stderr or '').strip()[-200:]}")
            return None
        path, chan, title = line[0].split("|||", 2)
        credit = f"Clip: {title[:60]} / {chan} (YouTube), short excerpt for commentary"
        json.dump({"credit": credit, "path": path}, open(meta, "w"))
        return path, credit
    except Exception as e:
        print(f"[media] video {search or url!r}: {e}")
        return None


# ---------- cinematic stock footage (Pexels; free licence, needs PEXELS_API_KEY) ----------
def fetch_stock(query, nth=0):
    """-> (path, credit) for a portrait stock video matching `query` (nth result), or None.
    Pexels licence: free to use, no attribution required (we credit anyway). Never raises."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key or not query:
        return None
    try:
        os.makedirs(CACHE, exist_ok=True)
        h = "p" + hashlib.md5(f"{query}|{nth}".lower().encode()).hexdigest()[:15]
        meta = os.path.join(CACHE, h + ".json")
        if os.path.exists(meta):
            m = json.load(open(meta))
            if os.path.exists(m["path"]):
                return m["path"], m["credit"]
        req = urllib.request.Request(
            "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
                {"query": query, "orientation": "portrait", "per_page": 8}),
            headers={"Authorization": key, "User-Agent": UA})
        vids = json.loads(urllib.request.urlopen(req, timeout=20).read()).get("videos", [])
        vids = [v for v in vids if 4 <= v.get("duration", 0) <= 60]
        if len(vids) <= nth:
            return None
        v = vids[nth]
        files = [f for f in v.get("video_files", []) if (f.get("height") or 0) >= 1280 and f.get("link")]
        files = sorted(files, key=lambda f: f["height"]) or v.get("video_files", [])
        path = os.path.join(CACHE, h + ".mp4")
        with open(path, "wb") as fh:
            fh.write(_get(files[0]["link"], 90))
        credit = f"Video by {v.get('user', {}).get('name', 'unknown')} on Pexels ({v.get('url', '')})"
        json.dump({"path": path, "credit": credit}, open(meta, "w"))
        return path, credit
    except Exception as e:
        print(f"[media] stock {query!r}: {e}")
        return None


# ---------- 3D shots: a real-object model (Sketchfab) rendered in Blender on the Mac ----------
SET_HDRI = {"studio": "studio", "living room": "indoor", "desk": "indoor", "dark": "night",
            "outdoor": "outdoor"}


def _blender():
    import shutil
    for b in (os.environ.get("BLENDER"), shutil.which("blender"),
              "/Applications/Blender.app/Contents/MacOS/Blender"):
        if b and os.path.exists(b):
            return b
    return None


def _sketchfab(query):
    """-> (glb path, credit) for the most-liked downloadable CC BY / CC0 model matching `query`."""
    token = os.environ.get("SKETCHFAB_TOKEN")
    if not token:
        return None
    key = "k" + hashlib.md5(query.lower().encode()).hexdigest()[:15]
    meta = os.path.join(CACHE, key + ".json")
    if os.path.exists(meta):
        m = json.load(open(meta))
        if os.path.exists(m["path"]):
            return m["path"], m["credit"]
    q = urllib.parse.urlencode({"type": "models", "q": query, "downloadable": "true",
                                "sort_by": "-likeCount", "count": 24, "max_face_count": 400000})
    res = json.loads(_get("https://api.sketchfab.com/v3/search?" + q)).get("results", [])
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", query.lower()).split() if len(w) >= 3]
    for m in res:
        lic = ((m.get("license") or {}).get("slug") or "").lower()
        name = re.sub(r"[^a-z0-9]+", " ", (m.get("name") or "").lower())
        if lic not in ("by", "cc0") or sum(w in name for w in words) * 2 < len(words):
            continue  # no share-alike / non-commercial models; at least half the words in the name
        req = urllib.request.Request(f"https://api.sketchfab.com/v3/models/{m['uid']}/download",
                                     headers={"Authorization": f"Token {token}", "User-Agent": UA})
        dl = json.loads(urllib.request.urlopen(req, timeout=30).read())
        glb = dl.get("glb") or {}
        if not glb.get("url") or glb.get("size", 0) > 120e6:
            continue
        path = os.path.join(CACHE, key + ".glb")
        with open(path, "wb") as fh:
            fh.write(_get(glb["url"], 180))
        user = (m.get("user") or {}).get("displayName", "unknown")
        credit = (f"3D model: \"{m.get('name')}\" by {user}, {'CC BY 4.0' if lic == 'by' else 'CC0'}, "
                  f"https://sketchfab.com/3d-models/{m['uid']}")
        json.dump({"path": path, "credit": credit}, open(meta, "w"))
        return path, credit
    return None


def _hdri(setname, pick=0):
    """A CC0 Poly Haven HDRI that suits the set (indoor/studio/night/outdoor), 1k resolution."""
    cat = SET_HDRI.get(setname, "studio")
    path = os.path.join(CACHE, f"hdri_{cat}_{pick}.hdr")
    if os.path.exists(path):
        return path
    assets = json.loads(_get(f"https://api.polyhaven.com/assets?t=hdris&c={cat}"))
    names = sorted(assets, key=lambda n: -assets[n].get("download_count", 0))[:8]
    if not names:
        return None
    files = json.loads(_get(f"https://api.polyhaven.com/files/{names[pick % len(names)]}"))
    with open(path, "wb") as fh:
        fh.write(_get(files["hdri"]["1k"]["hdr"]["url"], 120))
    return path


def fetch_3d(sc, seconds=6, landscape=False):
    """-> (mp4 path, credit) for a "3d" scene, rendered with Blender, or None (no Blender here,
    no SKETCHFAB_TOKEN, no suitable model, or the render failed). Cached by the shot spec."""
    import subprocess
    blender = _blender()
    if not blender or not sc.get("model"):
        return None
    try:
        os.makedirs(CACHE, exist_ok=True)
        spec = {k: sc.get(k, d) for k, d in (("model", ""), ("set", "studio"), ("move", "push_in"),
                                              ("spin", False))}
        spec["landscape"] = landscape
        h = "b" + hashlib.md5(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:15]
        out, meta = os.path.join(CACHE, h + ".mp4"), os.path.join(CACHE, h + ".json")
        if os.path.exists(out) and os.path.exists(meta):
            return out, json.load(open(meta))["credit"]
        model = _sketchfab(sc["model"])
        if not model:
            return None
        try:
            hdri = _hdri(spec["set"], int(h[1:3], 16))
        except Exception as e:
            print(f"[media] hdri: {e}")
            hdri = None
        w, hgt = (1920, 1080) if landscape else (1080, 1920)
        job = dict(spec, model=model[0], hdri=hdri, seconds=seconds, fps=30, width=w, height=hgt,
                   out=out, engine=os.environ.get("BLENDER_ENGINE", "EEVEE"), samples=32)
        jpath = os.path.join(CACHE, h + ".job.json")
        json.dump(job, open(jpath, "w"))
        script = os.path.join(ROOT, "shorts", "blender_shot.py")
        if os.path.exists(out):
            os.remove(out)  # a half-written file from a killed render
        r = subprocess.run([blender, "-b", "--factory-startup", "-P", script, "--", jpath],
                           capture_output=True, text=True, timeout=1800)
        # judge by the file, not the exit code: Blender's exit code doesn't reflect script errors
        if not os.path.exists(out) or os.path.getsize(out) < 1000:
            print(f"[media] 3d {sc['model']!r}: blender failed: {(r.stderr or r.stdout)[-300:]}")
            return None
        credit = model[1] + "; HDRI: Poly Haven (CC0)" if hdri else model[1]
        json.dump({"credit": credit}, open(meta, "w"))
        return out, credit
    except Exception as e:
        print(f"[media] 3d {sc.get('model')!r}: {e}")
        return None
