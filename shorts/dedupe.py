"""Stop re-uploads: compare scripts with what is already on each YouTube channel.

  python -m shorts.dedupe            check every channel with a token
  python -m shorts.dedupe --dry-run  report only, move nothing

Runs before every batch upload (tick.sh batch). The old repo's publish history was lost when
GitHub blocked it, so scripts that were already uploaded from there can still sit in queue/.
For each channel this:
  * lists every video on the channel (scheduled/private ones included) and writes their titles
    to channels/<slug>/youtube_titles.txt, which the script writers read so topics never repeat;
  * moves a queued script to rejected/ when a video with the same series tag (#G004) or a very
    similar title is already on the channel;
  * reports videos uploaded by this repo that repeat an older video on the channel, so they
    can be deleted in YouTube Studio (the upload token can't delete videos).
"""
import argparse
import difflib
import glob
import json
import os
import re
import shutil

from . import render, upload

ROOT = render.ROOT


def norm(t):
    return re.sub(r"[^a-z0-9 ]", "", t.lower()).strip()


def same(script, video):
    tag = (script.get("series_tag") or "").strip()
    if tag and re.search(re.escape(tag) + r"\b", video["description"] + " " + video["title"], re.I):
        return True
    return difflib.SequenceMatcher(None, norm(script["title"]), norm(video["title"])).ratio() >= 0.72


def channel_videos(slug):
    yt = upload.client(slug)
    up = yt.channels().list(part="contentDetails", mine=True).execute()
    pl = up["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    vids, token = [], None
    while True:
        r = yt.playlistItems().list(part="snippet", playlistId=pl, maxResults=50, pageToken=token).execute()
        for it in r["items"]:
            sn = it["snippet"]
            vids.append({"id": sn["resourceId"]["videoId"], "title": sn["title"],
                         "description": sn.get("description", ""), "at": sn.get("publishedAt", "")})
        token = r.get("nextPageToken")
        if not token:
            return vids


def main(dry_run=False):
    for slug in sorted(os.listdir(os.path.join(ROOT, "channels"))):
        if not os.environ.get(f"YT_REFRESH_TOKEN_{slug.upper()}"):
            continue
        ch = os.path.join(ROOT, "channels", slug)
        try:
            vids = channel_videos(slug)
        except Exception as e:
            print(f"::warning::[{slug}] couldn't list channel videos: {str(e)[:200]}")
            continue
        with open(os.path.join(ch, "youtube_titles.txt"), "w") as f:
            f.write("".join(f"{v['title']}\n" for v in sorted(vids, key=lambda v: v["at"])))
        ours = {}
        for p in glob.glob(os.path.join(ch, "published", "*.json")) + \
                glob.glob(os.path.join(ch, "longform", "published", "*.json")):
            js = json.load(open(p))
            if js.get("video_id"):
                ours[js["video_id"]] = js
        others = [v for v in vids if v["id"] not in ours]
        # repeats this repo already uploaded
        for vid, js in ours.items():
            dup = next((v for v in others if same(js, v)), None)
            if dup:
                print(f"::warning::[{slug}] REPEAT on YouTube: https://youtube.com/shorts/{vid} "
                      f"'{js['title']}' repeats https://youtube.com/shorts/{dup['id']} - delete it in YouTube Studio")
        # queued scripts that are already on the channel
        for qdir in (os.path.join(ch, "queue"), os.path.join(ch, "longform", "queue")):
            for p in sorted(glob.glob(os.path.join(qdir, "*.json"))):
                js = json.load(open(p))
                dup = next((v for v in vids if same(js, v)), None)
                if not dup:
                    continue
                print(f"[{slug}] {os.path.basename(p)} is already on the channel "
                      f"('{dup['title']}'){'' if dry_run else ' -> rejected/'}")
                if not dry_run:
                    rej = os.path.join(os.path.dirname(qdir), "rejected")
                    os.makedirs(rej, exist_ok=True)
                    shutil.move(p, os.path.join(rej, os.path.basename(p)))
        print(f"[{slug}] {len(vids)} videos on the channel, titles saved to youtube_titles.txt")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args().dry_run)
