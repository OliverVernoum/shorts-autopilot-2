"""What's popular right now, for the script writers: channels/<slug>/feedback/trends.json.

  python -m shorts.trends

Runs once a day from tick.sh (no Claude usage). Sources, all free and keyless except YouTube,
which uses the channel's own token (1 quota unit per chart):
  gaming: YouTube most-popular Gaming videos (GB + US), Steam top sellers + new releases,
          r/gaming + r/Games top of the day, Google Trends daily searches (GB + US)
  cyber : YouTube most-popular Science & Tech (GB + US), The Hacker News + BleepingComputer
          headlines, r/cybersecurity + r/netsec top of the day, Google Trends daily searches
Any source that fails is skipped. The writers model topics on these; they never copy titles.
"""
import datetime as dt
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

from . import render

ROOT = render.ROOT
UA = "Mozilla/5.0 (shorts-autopilot trends; +https://github.com/OliverVernoum/shorts-autopilot-2)"
CATEGORY = {"gaming": "20", "cyber": "28", "tech": "28"}
SUBS = {"gaming": ["gaming", "Games"], "cyber": ["cybersecurity", "netsec"], "tech": ["technology"]}
NEWS = {"cyber": ["https://feeds.feedburner.com/TheHackersNews", "https://www.bleepingcomputer.com/feed/"],
        "tech": ["https://www.theverge.com/rss/index.xml"]}


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def youtube(slug):
    from . import upload
    yt = upload.client(slug)
    out = []
    for region in ("GB", "US"):
        r = yt.videos().list(part="snippet,statistics", chart="mostPopular", regionCode=region,
                             videoCategoryId=CATEGORY.get(slug, "20"), maxResults=25).execute()
        for v in r.get("items", []):
            out.append({"source": f"YouTube trending {region}", "title": v["snippet"]["title"],
                        "channel": v["snippet"]["channelTitle"],
                        "views": int(v.get("statistics", {}).get("viewCount", 0)),
                        "url": f"https://youtube.com/watch?v={v['id']}"})
    return out


def reddit(slug):
    out = []
    for sub in SUBS.get(slug, []):
        d = json.loads(_get(f"https://www.reddit.com/r/{sub}/top.json?t=day&limit=15"))
        for c in d["data"]["children"]:
            p = c["data"]
            out.append({"source": f"r/{sub}", "title": p["title"], "score": p.get("score", 0),
                        "url": "https://reddit.com" + p.get("permalink", "")})
    return out


def steam(_slug):
    d = json.loads(_get("https://store.steampowered.com/api/featuredcategories?cc=gb&l=en"))
    out = []
    for key in ("top_sellers", "new_releases"):
        for it in d.get(key, {}).get("items", [])[:15]:
            out.append({"source": f"Steam {key.replace('_', ' ')}", "title": it.get("name", "")})
    return out


def rss(url, source, limit=15):
    root = ET.fromstring(_get(url))
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    out = []
    for it in items[:limit]:
        t = it.findtext("title") or it.findtext("{http://www.w3.org/2005/Atom}title") or ""
        traffic = it.findtext("{https://trends.google.com/trending/rss}approx_traffic")
        out.append({"source": source, "title": re.sub(r"\s+", " ", t).strip(),
                    **({"traffic": traffic} if traffic else {})})
    return out


def google_trends(_slug):
    return rss("https://trends.google.com/trending/rss?geo=GB", "Google Trends GB", 20) + \
        rss("https://trends.google.com/trending/rss?geo=US", "Google Trends US", 20)


def news(slug):
    out = []
    for url in NEWS.get(slug, []):
        out += rss(url, url.split("/")[2])
    return out


def main():
    for slug in sorted(os.listdir(os.path.join(ROOT, "channels"))):
        if not os.environ.get(f"YT_REFRESH_TOKEN_{slug.upper()}"):
            continue
        finders = [youtube, reddit, google_trends] + ([steam] if slug == "gaming" else [news])
        items, errors = [], []
        for f in finders:
            try:
                items += f(slug)
            except Exception as e:
                errors.append(f"{f.__name__}: {str(e)[:120]}")
        d = os.path.join(ROOT, "channels", slug, "feedback")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "trends.json"), "w") as fh:
            json.dump({"fetched": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                       "errors": errors, "items": items}, fh, indent=1, ensure_ascii=False)
        print(f"[{slug}] trends: {len(items)} items" + (f" (skipped: {'; '.join(errors)})" if errors else ""))


if __name__ == "__main__":
    main()
