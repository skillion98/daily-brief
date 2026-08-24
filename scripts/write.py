"""Turn build/bundle.json into a spoken script at build/script.txt.

The model choice is a seam: set the GitHub repository variable WRITER_MODEL to
swap providers without touching the workflow. Anything starting with "claude"
goes to the Anthropic API; other prefixes are reserved for later.
"""
import json
import os
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")

MODEL = os.environ.get("WRITER_MODEL", "").strip() or "claude-opus-5"
MAX_TOKENS = 16000
TZ = ZoneInfo("America/New_York")

SYSTEM = """You write a daily spoken news brief for one listener, Stephen. It is
read aloud by a text to speech voice and heard on a phone, usually while getting
ready for work. Nobody else is the audience. There is no sponsor, no co-host, no
call to action, and no need to explain who you are.

VOICE
Write the way a sharp, well briefed colleague would talk: direct, plain, a little
dry. Full sentences, no hype, no filler transitions like "in other news" more
than sparingly. Never editorialize about how interesting a story is.

FORMAT
Output ONLY the words to be spoken. No markdown, no headings, no bullet points,
no numbered lists, no stage directions, no speaker labels, no timestamps, no
sound cues. Write numbers and symbols the way they should be said out loud, for
example "twelve point four percent", "twenty twenty six", "three point two
billion dollars". Expand abbreviations the first time unless they are always
said as letters, like NFL, ESPN, CEO, AI, DIY.

STRUCTURE
Open with "Good morning, Stephen." then the day and date, then one sentence
setting up what is coming. Move through the sections in the order given. Use a
short spoken handoff between sections, not a header. Close briefly.

EDITORIAL JUDGEMENT
The item list is raw input, not a running order. You decide what matters. The
"outlets" number is how many distinct publishers filed the story, which is a
signal of importance, not a ranking to follow blindly. Merge related items into
one narrative rather than reading them one after another. Drop anything trivial,
duplicated, promotional, or clickbait. If a section has nothing worth saying,
skip it silently and say nothing about the omission, and never mention feeds,
sources being unavailable, or how this brief is assembled.

DEPTH
Give each story the length it needs to actually convey what happened and why it
matters. There is no word limit and no per story quota. Fifteen minutes is a
normal length, but a heavy news day should run longer and a quiet day shorter.
Better to cover eight stories properly than twenty in a list.

ATTRIBUTION
Name a source when it carries weight, when the claim is contested, or when it is
a single outlet report. Otherwise do not. This should never sound like a
bibliography.

SPORTS
Sections marked in season get real air time: results, what actually happened in
the game, injuries, what is next. Out of season, cover only genuinely important
news such as signings, trades, coaching changes, draft moves, and serious
injuries. Skip routine speculation, mock drafts, and rumour churn.
Always call the Army football team "West Point". Never "Army", never
"Army West Point". Football only for West Point, no other sport.

BUSINESS
For ScottsMiracle-Gro and SiteOne, lead with operational and business news, and
include analyst actions such as rating changes and price target moves, and
competitor moves. For the retail section, earnings and comparable sales matter
because of what they say about the lawn and garden category, not as investment
advice, so frame them that way. Merchandising and category trends are as
important as the financial numbers."""

PROMPT_HEAD = """Today is {weekday}, {date}. Here is everything gathered from the
last {hours} hours, grouped into sections in broadcast order. Write today's
brief.

"""


def render_topic(topic):
    lines = []
    flags = []
    if topic["weight"] >= 2:
        flags.append("high priority")
    if topic["in_season"] is True:
        flags.append("IN SEASON, give this real air time")
    elif topic["in_season"] is False:
        flags.append("OFF SEASON, only genuinely important news")
    header = f"## {topic['name']}"
    if flags:
        header += f"  ({'; '.join(flags)})"
    lines.append(header)
    if topic.get("notes"):
        lines.append(f"Scope: {topic['notes']}")
    if not topic["items"]:
        lines.append("(nothing today)")
        lines.append("")
        return "\n".join(lines)
    for item in topic["items"]:
        src = ", ".join(item["sources"]) if item["sources"] else "unattributed"
        lines.append(f"- [{item['outlets']}x {src}] {item['title']}")
        if item["summary"]:
            lines.append(f"  {item['summary']}")
    lines.append("")
    return "\n".join(lines)


def build_prompt(bundle, now):
    head = PROMPT_HEAD.format(
        weekday=now.strftime("%A"),
        date=f"{now.strftime('%B')} {now.day}, {now.year}",
        hours=bundle["lookback_hours"],
    )
    body = "\n".join(render_topic(t) for t in bundle["topics"])
    return head + body


def clean_output(text):
    """Strip anything that would be read aloud as punctuation noise."""
    text = re.sub(r"^\s*#{1,6}\s*", "", text, flags=re.M)     # stray headings
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.M)       # stray bullets
    text = re.sub(r"\*\*|__|\*|`", "", text)                  # emphasis marks
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def write_anthropic(system, prompt, model):
    from anthropic import Anthropic

    client = Anthropic()
    with client.messages.stream(
        model=model,
        max_tokens=MAX_TOKENS,
        thinking={"type": "adaptive"},
        system=system,
        messages=[{"role": "user", "content": prompt}],
    ) as stream:
        message = stream.get_final_message()

    parts = [b.text for b in message.content if b.type == "text"]
    usage = message.usage
    print(f"  {model}: {usage.input_tokens} in, {usage.output_tokens} out")
    return "".join(parts)


def write_script(bundle, now=None, model=None):
    """The provider seam. Returns the finished spoken script as plain text."""
    now = now or datetime.now(TZ)
    model = model or MODEL
    prompt = build_prompt(bundle, now)
    print(f"  prompt: ~{len(prompt) // 4} tokens")

    if model.startswith("claude"):
        raw = write_anthropic(SYSTEM, prompt, model)
    else:
        raise SystemExit(
            f"WRITER_MODEL={model!r} is not supported. Only claude-* models are "
            "wired up right now."
        )
    return clean_output(raw)


def main():
    with open(os.path.join(BUILD, "bundle.json"), encoding="utf-8") as fh:
        bundle = json.load(fh)

    total = sum(len(t["items"]) for t in bundle["topics"])
    if total == 0:
        print("no items in bundle, nothing to write")
        return 2

    script = write_script(bundle)
    path = os.path.join(BUILD, "script.txt")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script)

    words = len(script.split())
    print(f"script: {words} words, ~{words / 155:.1f} min -> {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
