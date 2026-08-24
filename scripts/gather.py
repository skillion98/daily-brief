"""Pull every feed in feeds.yaml and write a raw bundle to build/raw.json.

Failures are non-fatal: a dead feed is logged and skipped so one bad URL
never costs us an episode.
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import feedparser
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")
LOOKBACK_HOURS = int(os.environ.get("LOOKBACK_HOURS", "26"))
UA = "Mozilla/5.0 (compatible; daily-brief/1.0; +https://github.com/skillion98/daily-brief)"


def entry_time(entry):
    for key in ("published_parsed", "updated_parsed"):
        st = entry.get(key)
        if st:
            try:
                return datetime.fromtimestamp(time.mktime(st), tz=timezone.utc)
            except (ValueError, OverflowError):
                pass
    return None


def fetch(url):
    try:
        parsed = feedparser.parse(url, agent=UA)
    except Exception as exc:  # feedparser rarely raises, but never let it kill the run
        return url, [], f"exception: {exc}"
    if parsed.get("bozo") and not parsed.entries:
        return url, [], f"parse failed: {parsed.get('bozo_exception')}"
    status = parsed.get("status")
    if status and status >= 400:
        return url, [], f"http {status}"
    return url, parsed.entries, None


def main():
    with open(os.path.join(ROOT, "feeds.yaml"), encoding="utf-8") as fh:
        config = yaml.safe_load(fh)

    urls = []
    for topic in config["topics"]:
        for url in topic["feeds"]:
            urls.append(url)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = dict()
        for url, entries, err in pool.map(fetch, urls):
            results[url] = (entries, err)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    bundle = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_hours": LOOKBACK_HOURS,
        "topics": [],
        "feed_errors": [],
    }

    for topic in config["topics"]:
        items = []
        for url in topic["feeds"]:
            entries, err = results.get(url, ([], "missing"))
            if err:
                bundle["feed_errors"].append({"url": url, "topic": topic["id"], "error": err})
                continue
            for entry in entries:
                published = entry_time(entry)
                if published and published < cutoff:
                    continue
                items.append({
                    "title": (entry.get("title") or "").strip(),
                    "link": entry.get("link") or "",
                    "summary": entry.get("summary") or entry.get("description") or "",
                    "published": published.isoformat() if published else None,
                    "source": entry.get("source", {}).get("title") or parsed_source(url),
                })
        bundle["topics"].append({
            "id": topic["id"],
            "name": topic["name"],
            "weight": topic.get("weight", 1),
            "season": topic.get("season"),
            "notes": (topic.get("notes") or "").strip(),
            "items": items,
        })

    os.makedirs(BUILD, exist_ok=True)
    out = os.path.join(BUILD, "raw.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, ensure_ascii=False, indent=1)

    total = sum(len(t["items"]) for t in bundle["topics"])
    for t in bundle["topics"]:
        print(f"  {t['id']:>8}: {len(t['items']):>4} items")
    for e in bundle["feed_errors"]:
        print(f"  FEED ERROR [{e['topic']}] {e['url']} -> {e['error']}", file=sys.stderr)
    print(f"gathered {total} items into {out} ({len(bundle['feed_errors'])} feed errors)")

    if total == 0:
        print("no items at all - refusing to continue", file=sys.stderr)
        return 1
    return 0


def parsed_source(url):
    host = url.split("//", 1)[-1].split("/", 1)[0]
    return host.replace("www.", "").replace("feeds.", "")


if __name__ == "__main__":
    sys.exit(main())
