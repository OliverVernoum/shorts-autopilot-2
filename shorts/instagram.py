"""Cross-post Shorts to Instagram Reels (Instagram API with Instagram Login).

  python -m shorts.instagram            post every Short whose YouTube slot has arrived
  python -m shorts.instagram --dry-run  list what would be posted

Runs after `tick.sh batch`. YouTube Shorts are uploaded days ahead with scheduled publishing,
but Instagram can't schedule through the API, so each Short is posted here once its YouTube
slot ("scheduled_for") has passed, using the video file this machine rendered (out/<slug>-<id>.mp4).
Only slots from the last 48 hours are posted, so old videos are never dumped onto Instagram.
Long-form (16:9) videos are not cross-posted.

shorts.env, per channel (made by ig_setup.py):
  IG_USER_ID_<CHANNEL>   Instagram professional account id
  IG_TOKEN_<CHANNEL>     long-lived Instagram user token (60 days; refreshed here weekly and
                         kept in .state/ig-<slug>.json)
A channel without both is skipped. The post id is saved in the published script as "instagram_id".
"""
import argparse
import datetime as dt
import glob
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from . import render

ROOT = render.ROOT
API = "https://graph.instagram.com/v23.0"
UPLOAD = "https://rupload.facebook.com/ig-api-upload/v23.0"
WINDOW = dt.timedelta(hours=48)
UTC = dt.timezone.utc


def _call(method, url, params=None, headers=None, body=None, timeout=120):
    if params:
        data = urllib.parse.urlencode(params)
        if method == "GET":
            url += ("&" if "?" in url else "?") + data
        else:
            body = data.encode()
            headers = {**(headers or {}), "Content-Type": "application/x-www-form-urlencoded"}
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{e.code} {e.read()[:400].decode(errors='replace')}") from None


def token(slug):
    """Env token, or the refreshed one in .state; refreshes it if it's over a week old."""
    state = os.path.join(ROOT, ".state", f"ig-{slug}.json")
    st = {}
    if os.path.exists(state):
        st = json.load(open(state))
    env_tok = os.environ.get(f"IG_TOKEN_{slug.upper()}")
    if not env_tok:
        return None
    if st.get("env") != env_tok[-12:]:  # a new token was pasted into shorts.env
        st = {"env": env_tok[-12:], "token": env_tok, "refreshed": "1970-01-01T00:00:00+00:00"}
    tok = st["token"]
    if dt.datetime.now(UTC) - dt.datetime.fromisoformat(st["refreshed"]) > dt.timedelta(days=7):
        try:
            r = _call("GET", "https://graph.instagram.com/refresh_access_token",
                      {"grant_type": "ig_refresh_token", "access_token": tok})
            tok = r["access_token"]
            st.update(token=tok, refreshed=dt.datetime.now(UTC).isoformat(timespec="seconds"))
        except Exception as e:  # keep using the old one; it's valid for 60 days
            print(f"[{slug}] instagram token refresh failed: {e}")
        os.makedirs(os.path.dirname(state), exist_ok=True)
        with open(state, "w") as f:
            json.dump(st, f)
        os.chmod(state, 0o600)
    return tok


def caption(script, channel):
    tags = " ".join(channel.get("hashtags", []) + ["#reels", "#shorts"])
    return f"{script['title']}\n\n{script['description']}\n\n{tags}"[:2200]


def post_reel(ig_id, tok, video, text):
    size = os.path.getsize(video)
    c = _call("POST", f"{API}/{ig_id}/media", {
        "media_type": "REELS", "upload_type": "resumable", "caption": text,
        "share_to_feed": "true", "access_token": tok})
    cid = c["id"]
    with open(video, "rb") as f:
        _call("POST", f"{UPLOAD}/{cid}", headers={
            "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)},
            body=f.read(), timeout=600)
    for _ in range(60):  # Instagram processes the video before it can be published
        s = _call("GET", f"{API}/{cid}", {"fields": "status_code,status", "access_token": tok})
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"processing failed: {s.get('status')}")
        time.sleep(10)
    else:
        raise RuntimeError("still processing after 10 minutes")
    return _call("POST", f"{API}/{ig_id}/media_publish",
                 {"creation_id": cid, "access_token": tok})["id"]


def due(slug, now):
    """Published Short scripts whose YouTube slot is in the last 48h and not yet on Instagram."""
    for path in sorted(glob.glob(os.path.join(ROOT, "channels", slug, "published", "*.json"))):
        js = json.load(open(path))
        at = js.get("scheduled_for") or js.get("published_at")
        if not at or js.get("instagram_id") or js.get("instagram_error_count", 0) >= 3:
            continue
        t = dt.datetime.fromisoformat(at)
        if now - WINDOW <= t <= now:
            yield path, js


def main(dry_run=False):
    now = dt.datetime.now(UTC)
    for slug in sorted(os.listdir(os.path.join(ROOT, "channels"))):
        ig_id = os.environ.get(f"IG_USER_ID_{slug.upper()}")
        if not ig_id or not os.environ.get(f"IG_TOKEN_{slug.upper()}"):
            continue
        channel = json.load(open(os.path.join(ROOT, "channels", slug, "channel.json")))
        for path, js in due(slug, now):
            video = os.path.join(ROOT, "out", f"{slug}-{js['id']}.mp4")
            if not os.path.exists(video):
                print(f"[{slug}] {js['id']}: no rendered file on this machine, not cross-posting")
                js["instagram_error_count"] = 3
            elif dry_run:
                print(f"[{slug}] would post {js['id']} to Instagram")
                continue
            else:
                try:
                    js["instagram_id"] = post_reel(ig_id, token(slug), video, caption(js, channel))
                    js["instagram_at"] = dt.datetime.now(UTC).isoformat(timespec="seconds")
                    print(f"[{slug}] Instagram Reel posted: {js['title']} ({js['instagram_id']})")
                except Exception as e:
                    js["instagram_error_count"] = js.get("instagram_error_count", 0) + 1
                    print(f"::error::[{slug}] Instagram post failed for {js['id']}: {str(e)[:300]}")
            with open(path, "w") as f:
                json.dump(js, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args().dry_run)
