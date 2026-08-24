"""Publish the episode and rebuild the feed.

Media lives on GitHub Releases, one release per episode, so MP3s never enter
git history and never bloat the Pages artifact. Only text is committed:
episodes.json (the feed's memory) and transcripts/. Pages serves feed.xml,
the cover art, and the transcripts.

Retention is five episodes. Older releases, and their assets, are deleted.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")
SITE = os.path.join(ROOT, "site")
TRANSCRIPTS = os.path.join(ROOT, "transcripts")
EPISODES = os.path.join(ROOT, "episodes.json")

KEEP = 5
REPO = os.environ.get("GITHUB_REPOSITORY", "").strip() or "skillion98/daily-brief"
OWNER, _, NAME = REPO.partition("/")
BASE = os.environ.get("SITE_URL", "").strip() or "https://%s.github.io/%s" % (OWNER, NAME)

SHOW = {
    "title": os.environ.get("SHOW_TITLE", "").strip() or "The Morning Brief",
    "author": os.environ.get("SHOW_AUTHOR", "").strip() or "SK",
    # Apple requires a contact address in the feed, and the feed is public.
    # Set PODCAST_EMAIL as a repo secret rather than committing an address.
    "email": os.environ.get("PODCAST_EMAIL", "").strip() or "set-PODCAST_EMAIL@example.com",
    "category": os.environ.get("SHOW_CATEGORY", "").strip() or "News",
    "subcategory": os.environ.get("SHOW_SUBCATEGORY", "").strip() or "Daily News",
    "description": os.environ.get("SHOW_DESCRIPTION", "").strip() or (
        "A personal weekday news brief. World and national headlines, the lawn "
        "and garden trade, and the teams worth caring about, in about fifteen "
        "minutes. Written and read by machine, for an audience of one."
    ),
}


def gh(*args, check=True):
    """Run the GitHub CLI and return stdout. Returns None when gh is absent."""
    try:
        out = subprocess.run(("gh",) + args, capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
    except FileNotFoundError:
        if check:
            raise SystemExit("the GitHub CLI (gh) is not installed")
        return None
    if out.returncode != 0:
        if check:
            raise SystemExit("gh %s failed:\n%s" % (" ".join(args), out.stderr.strip()))
        return None
    return out.stdout


def load_episodes():
    if not os.path.exists(EPISODES):
        return []
    with open(EPISODES, encoding="utf-8") as fh:
        return json.load(fh)


def upload(title, date):
    """Create today's release and return the enclosure URL."""
    tag = "ep-" + date
    asset = os.path.join(BUILD, "daily-brief-%s.mp3" % date)
    shutil.copyfile(os.path.join(BUILD, "episode.mp3"), asset)

    # A rerun on the same day replaces the release rather than colliding.
    gh("release", "delete", tag, "--cleanup-tag", "--yes", check=False)
    gh("release", "create", tag, asset, "--title", title, "--notes", "Audio for " + date)
    return "https://github.com/%s/releases/download/%s/daily-brief-%s.mp3" % (REPO, tag, date)


def prune(keep_days):
    """Delete every ep-* release outside the retention window."""
    raw = gh("release", "list", "--limit", "100", "--json", "tagName", check=False)
    if not raw:
        return
    for rel in json.loads(raw):
        tag = rel["tagName"]
        if tag.startswith("ep-") and tag[3:] not in keep_days:
            print("  pruning " + tag)
            gh("release", "delete", tag, "--cleanup-tag", "--yes", check=False)


def summarize(script):
    """A few sentences of show notes, taken from the top of the script."""
    body = re.sub(r"^Good morning[^.]*\.\s*", "", script.strip())
    body = re.sub(r"\s+", " ", body)
    out = ""
    for sentence in re.split(r"(?<=[.!?]) ", body):
        if len(out) + len(sentence) > 400:
            break
        out += sentence + " "
    return out.strip() or body[:400]


def item_xml(ep, number):
    pub = datetime.fromisoformat(ep["date"]).astimezone(timezone.utc)
    mins, secs = divmod(int(ep["seconds"]), 60)
    notes = ep["summary"]
    if ep.get("transcript"):
        notes += "\n\nFull transcript: %s/%s" % (BASE, ep["transcript"])
    return """    <item>
      <title>%s</title>
      <description>%s</description>
      <itunes:summary>%s</itunes:summary>
      <pubDate>%s</pubDate>
      <guid isPermaLink="false">%s</guid>
      <link>%s/</link>
      <enclosure url="%s" length="%d" type="audio/mpeg"/>
      <itunes:duration>%d:%02d</itunes:duration>
      <itunes:episode>%d</itunes:episode>
      <itunes:episodeType>full</itunes:episodeType>
      <itunes:explicit>false</itunes:explicit>
    </item>""" % (
        escape(ep["title"]), escape(notes), escape(notes), format_datetime(pub),
        escape(ep["guid"]), BASE, escape(ep["url"]), ep["bytes"],
        mins, secs, number,
    )


def feed_xml(episodes):
    items = "\n".join(item_xml(ep, len(episodes) - i) for i, ep in enumerate(episodes))
    return """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
     xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
     xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>%s</title>
    <link>%s/</link>
    <description>%s</description>
    <language>en-us</language>
    <lastBuildDate>%s</lastBuildDate>
    <generator>daily-brief</generator>
    <itunes:author>%s</itunes:author>
    <itunes:summary>%s</itunes:summary>
    <itunes:type>episodic</itunes:type>
    <itunes:explicit>false</itunes:explicit>
    <itunes:image href="%s/cover.jpg"/>
    <itunes:category text="%s">
      <itunes:category text="%s"/>
    </itunes:category>
    <itunes:owner>
      <itunes:name>%s</itunes:name>
      <itunes:email>%s</itunes:email>
    </itunes:owner>
%s
  </channel>
</rss>
""" % (
        escape(SHOW["title"]), BASE, escape(SHOW["description"]),
        format_datetime(datetime.now(timezone.utc)),
        escape(SHOW["author"]), escape(SHOW["description"]), BASE,
        escape(SHOW["category"]), escape(SHOW["subcategory"]),
        escape(SHOW["author"]), escape(SHOW["email"]), items,
    )


def index_html(episodes):
    rows = "\n".join(
        '      <li><a href="%s">%s</a> &middot; %d min &middot; '
        '<a href="%s">transcript</a></li>'
        % (escape(ep["url"]), escape(ep["title"]), int(ep["seconds"]) // 60,
           escape(ep["transcript"]))
        for ep in episodes
    )
    return """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<style>
  body { font: 16px/1.6 system-ui, sans-serif; max-width: 34rem;
         margin: 4rem auto; padding: 0 1rem; }
  li { margin: .4rem 0; }
</style>
<h1>%s</h1>
<p>%s</p>
<p><a href="feed.xml">RSS feed</a></p>
<ul>
%s
</ul>
""" % (escape(SHOW["title"]), escape(SHOW["title"]),
       escape(SHOW["description"]), rows)


def main():
    with open(os.path.join(BUILD, "episode.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    with open(os.path.join(BUILD, "script.txt"), encoding="utf-8") as fh:
        script = fh.read()

    stamp = datetime.fromisoformat(meta["date"])
    date = stamp.strftime("%Y-%m-%d")
    title = stamp.strftime("%A, %B ") + "%d, %d" % (stamp.day, stamp.year)

    os.makedirs(TRANSCRIPTS, exist_ok=True)
    transcript = "transcripts/%s.txt" % date
    with open(os.path.join(ROOT, transcript), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)

    episode = {
        "date": meta["date"],
        "day": date,
        "title": title,
        "guid": "daily-brief-" + date,
        "seconds": meta["seconds"],
        "bytes": meta["bytes"],
        "words": meta["words"],
        "summary": summarize(script),
        "transcript": transcript,
        "url": upload(title, date),
    }

    episodes = [e for e in load_episodes() if e["day"] != date]
    episodes.insert(0, episode)
    dropped, episodes = episodes[KEEP:], episodes[:KEEP]

    for old in dropped:
        stale = os.path.join(ROOT, old.get("transcript") or "")
        if old.get("transcript") and os.path.exists(stale):
            os.remove(stale)
    prune(set(e["day"] for e in episodes))

    with open(EPISODES, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(episodes, fh, indent=2, ensure_ascii=False)

    shutil.rmtree(SITE, ignore_errors=True)
    os.makedirs(os.path.join(SITE, "transcripts"), exist_ok=True)
    for ep in episodes:
        src = os.path.join(ROOT, ep["transcript"])
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(SITE, ep["transcript"]))

    cover = os.path.join(ROOT, "assets", "cover.jpg")
    if os.path.exists(cover):
        shutil.copyfile(cover, os.path.join(SITE, "cover.jpg"))
    else:
        print("  WARNING: assets/cover.jpg is missing, Apple will reject the feed")

    with open(os.path.join(SITE, "feed.xml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(feed_xml(episodes))
    with open(os.path.join(SITE, "index.html"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(index_html(episodes))

    print("published %s: %s" % (title, episode["url"]))
    print("feed: %s/feed.xml (%d episodes)" % (BASE, len(episodes)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
