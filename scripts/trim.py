"""Collapse duplicate stories and shrink descriptions.

Reads build/raw.json, writes build/bundle.json. Roughly a 3x token cut:
cross-outlet duplicates become one item carrying an "outlets" count, which
doubles as an importance signal for the writer.
"""
import html
import json
import os
import re
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")

SUMMARY_WORDS = 60
MAX_ITEMS = {2: 45, 1: 30}          # per topic, keyed by weight
SIMILARITY = 0.55                   # Jaccard on significant title tokens

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
NONWORD_RE = re.compile(r"[^a-z0-9 ]+")
# Trailing " - Publisher" that Google News appends to every headline
GNEWS_SUFFIX_RE = re.compile(r"\s+-\s+[^-]{2,40}$")

# Publisher identity. A story reaching us through both a site's own feed and a
# Google News echo is ONE outlet, not two - the count is an importance signal,
# so double-counting one publisher would lie to the writer.
SOURCE_ALIASES = {
    "bbc": "BBC", "bbci": "BBC", "bbccouk": "BBC",
    "npr": "NPR",
    "aljazeera": "Al Jazeera",
    "espn": "ESPN",
    "thisisanfield": "This Is Anfield",
    "readliverpoolfc": "Read Liverpool FC",
    "theguardian": "The Guardian", "guardian": "The Guardian",
    "apnews": "AP", "ap": "AP",
    "reuters": "Reuters",
    "cbssports": "CBS Sports",
    "yahoo": "Yahoo", "sports": "Yahoo Sports",
    "simplywall": "Simply Wall St",
    "marketbeat": "MarketBeat",
    "retaildive": "Retail Dive",
    "grocerydive": "Grocery Dive",
    "cincyjungle": "Cincy Jungle",
    "landgrantholyland": "Land-Grant Holy Land",
    "aseaofblue": "A Sea of Blue",
    "news": "Google News",
}
TLD_RE = re.compile(r"\.(com|org|net|co\.uk|us|st|io|tv|news|info|biz)$")


def canon_source(name):
    """Collapse 'This Is Anfield' and 'thisisanfield.com' to one publisher."""
    raw = (name or "").strip()
    if not raw:
        return None, None
    key = TLD_RE.sub("", raw.lower())
    key = NONWORD_RE.sub("", key.replace(" ", ""))
    if not key:
        return None, None
    return key, SOURCE_ALIASES.get(key, raw)


STOP = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "for", "with",
    "at", "by", "from", "as", "is", "are", "was", "were", "be", "been", "it",
    "its", "this", "that", "he", "she", "they", "his", "her", "their", "after",
    "over", "into", "than", "then", "new", "says", "say", "said", "will",
}


def clean_text(raw):
    text = TAG_RE.sub(" ", raw or "")
    text = html.unescape(text)
    return WS_RE.sub(" ", text).strip()


def truncate_words(text, limit):
    words = text.split()
    if len(words) <= limit:
        return text
    return " ".join(words[:limit]).rstrip(" ,;:.") + "..."


def tokens(title):
    base = GNEWS_SUFFIX_RE.sub("", title or "").lower()
    base = NONWORD_RE.sub(" ", base)
    return {w for w in base.split() if len(w) > 2 and w not in STOP}


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def sort_key(item):
    return (-item["outlets"], item["published"] or "")


def cluster(items):
    """Greedy single-pass clustering. O(n*k) with k clusters, fine at n<200."""
    clusters = []
    for item in items:
        toks = tokens(item["title"])
        if not toks:
            continue
        for group in clusters:
            if jaccard(toks, group["tokens"]) >= SIMILARITY:
                group["members"].append(item)
                group["tokens"] |= toks
                break
        else:
            clusters.append({"tokens": toks, "members": [item]})
    return clusters


def pick_representative(members):
    """Prefer the member with the most usable description, then the earliest."""
    def score(m):
        return (len(clean_text(m.get("summary"))), m.get("published") or "")
    return max(members, key=score)


def main():
    with open(os.path.join(BUILD, "raw.json"), encoding="utf-8") as fh:
        raw = json.load(fh)

    month = datetime.fromisoformat(raw["generated_at"]).month
    out = {
        "generated_at": raw["generated_at"],
        "lookback_hours": raw["lookback_hours"],
        "topics": [],
    }

    for topic in raw["topics"]:
        groups = cluster(topic["items"])
        items = []
        for group in groups:
            rep = pick_representative(group["members"])
            # Identity is the display name: 'bbc' and 'bbci' are both the BBC.
            publishers = set()
            for m in group["members"]:
                key, display = canon_source(m.get("source"))
                if key:
                    publishers.add(display)
            sources = sorted(publishers)
            title = GNEWS_SUFFIX_RE.sub("", rep["title"]).strip()
            summary = truncate_words(clean_text(rep.get("summary")), SUMMARY_WORDS)
            if summary.lower().startswith(title.lower()[:40]):
                summary = ""          # Google News summaries often just echo the headline
            items.append({
                "title": title,
                "summary": summary,
                "outlets": max(1, len(publishers)),
                "sources": sources[:3],
                "published": rep.get("published"),
            })

        items.sort(key=sort_key)
        cap = MAX_ITEMS.get(topic.get("weight", 1), 30)
        dropped = max(0, len(items) - cap)
        items = items[:cap]

        season = topic.get("season")
        out["topics"].append({
            "id": topic["id"],
            "name": topic["name"],
            "weight": topic.get("weight", 1),
            "in_season": (month in season) if season else None,
            "notes": topic.get("notes", ""),
            "items": items,
        })
        print(f"  {topic['id']:>8}: {len(topic['items']):>4} -> {len(items):<4}"
              f"({dropped} over cap)")

    path = os.path.join(BUILD, "bundle.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)

    chars = sum(len(json.dumps(t, ensure_ascii=False)) for t in out["topics"])
    print(f"bundle: {sum(len(t['items']) for t in out['topics'])} items, "
          f"~{chars // 4} tokens -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
