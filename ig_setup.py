"""Add Instagram Reels cross-posting keys to shorts.env. Run on the Mac, in this folder:

  .venv/bin/python ig_setup.py

Before running, for each channel's Instagram account (must be a Professional account,
Creator or Business):
  developers.facebook.com -> My Apps -> your app -> Instagram -> API setup with Instagram login
  -> "Generate access tokens" -> Add account -> log in -> copy the token it shows.
Paste it here when asked. Then copy shorts.env to the server again:  bash server/to-server.sh
"""
import json
import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(HERE, "shorts.env")
if not os.path.exists(ENV) and os.path.exists(os.path.expanduser("~/.shorts.env")):
    ENV = os.path.expanduser("~/.shorts.env")
lines = open(ENV).read().splitlines() if os.path.exists(ENV) else []


def setvar(k, v):
    global lines
    lines = [l for l in lines if not l.startswith(k + "=")] + [f"{k}={v}"]


for slug in sorted(os.listdir(os.path.join(HERE, "channels"))):
    name = json.load(open(os.path.join(HERE, "channels", slug, "channel.json")))["name"]
    tok = input(f"\nInstagram token for {name} (Enter to skip): ").strip()
    if not tok:
        continue
    with urllib.request.urlopen(
            f"https://graph.instagram.com/v23.0/me?fields=user_id,username&access_token={tok}") as r:
        me = json.loads(r.read())
    print(f"  token is for @{me['username']}")
    if input("  use it? [Y/n] ").strip().lower() == "n":
        continue
    setvar(f"IG_USER_ID_{slug.upper()}", me["user_id"])
    setvar(f"IG_TOKEN_{slug.upper()}", re.sub(r"\s", "", tok))

with open(ENV, "w") as f:
    f.write("\n".join(lines) + "\n")
os.chmod(ENV, 0o600)
print(f"\nSaved to {ENV}. Now copy it to the server:  bash server/to-server.sh")
