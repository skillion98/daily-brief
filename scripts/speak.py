"""Read build/script.txt aloud into build/episode.mp3 via edge-tts.

Synthesis happens in paragraph-sized batches rather than one long request:
the Edge endpoint drops connections often enough that retrying a whole
fifteen minute script is a bad trade. The resulting MP3 fragments share one
format, so concatenating the frames end to end produces a valid file.
"""
import asyncio
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build")

VOICE = os.environ.get("TTS_VOICE", "").strip() or "en-GB-LibbyNeural"
RATE = os.environ.get("TTS_RATE", "").strip() or "+0%"
BATCH_CHARS = 2000
ATTEMPTS = 4

# Applied to the text handed to the synthesiser, never to the saved script.
# Order matters: longer forms first.
PRONUNCIATION = [
    ("ScottsMiracle-Gro", "Scotts Miracle Grow"),
    ("Scotts Miracle-Gro", "Scotts Miracle Grow"),
    ("Miracle-Gro", "Miracle Grow"),
    ("SiteOne", "Site One"),
    ("Stephen", "Steven"),      # he says it with a v
    ("SMG", "S M G"),
]


def pronounce(text):
    for src, dst in PRONUNCIATION:
        text = text.replace(src, dst)
    return text


def batch(text, limit=BATCH_CHARS):
    """Group paragraphs into requests, never splitting mid-paragraph."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) + 2 > limit:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


async def synth_one(edge_tts, text, index, total):
    last = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            audio = bytearray()
            comm = edge_tts.Communicate(text, VOICE, rate=RATE)
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
            if not audio:
                raise RuntimeError("no audio returned")
            print(f"  [{index}/{total}] {len(text)} chars -> {len(audio) // 1024} KB")
            return bytes(audio)
        except Exception as exc:                      # noqa: BLE001 - retry anything
            last = exc
            wait = 2 ** attempt
            print(f"  [{index}/{total}] attempt {attempt} failed ({exc}), retrying in {wait}s")
            await asyncio.sleep(wait)
    raise SystemExit(f"batch {index} failed after {ATTEMPTS} attempts: {last}")


async def synthesize(text):
    import edge_tts

    parts = batch(text)
    print(f"speaking {len(text)} chars in {len(parts)} batches as {VOICE}")
    audio = bytearray()
    for i, part in enumerate(parts, 1):
        audio.extend(await synth_one(edge_tts, part, i, len(parts)))
    return bytes(audio)


def tag(path, title, subtitle):
    from mutagen.mp3 import MP3
    from mutagen.id3 import ID3, TIT2, TPE1, TALB, TDRC, TCON, COMM

    audio = MP3(path)
    try:
        audio.add_tags()
    except Exception:                                  # noqa: BLE001 - tags exist
        pass
    audio.tags.add(TIT2(encoding=3, text=title))
    audio.tags.add(TPE1(encoding=3, text="Daily Brief"))
    audio.tags.add(TALB(encoding=3, text="Daily Brief"))
    audio.tags.add(TDRC(encoding=3, text=title[-10:]))
    audio.tags.add(TCON(encoding=3, text="Podcast"))
    audio.tags.add(COMM(encoding=3, lang="eng", desc="", text=subtitle))
    audio.save()
    return audio.info.length


def main():
    script_path = os.path.join(BUILD, "script.txt")
    with open(script_path, encoding="utf-8") as fh:
        script = fh.read().strip()
    if not script:
        print("script.txt is empty, nothing to speak")
        return 2

    audio = asyncio.run(synthesize(pronounce(script)))

    out = os.path.join(BUILD, "episode.mp3")
    with open(out, "wb") as fh:
        fh.write(audio)

    from datetime import datetime
    from zoneinfo import ZoneInfo

    now = datetime.now(ZoneInfo("America/New_York"))
    title = f"Daily Brief - {now.strftime('%Y-%m-%d')}"
    first = script.split("\n\n")[0][:180]
    seconds = tag(out, title, first)

    meta = {
        "title": title,
        "date": now.isoformat(),
        "seconds": round(seconds, 1),
        "bytes": os.path.getsize(out),
        "words": len(script.split()),
        "voice": VOICE,
    }
    with open(os.path.join(BUILD, "episode.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(meta, fh, indent=2, ensure_ascii=False)

    mins, secs = divmod(int(seconds), 60)
    print(f"episode: {mins}m{secs:02d}s, {meta['bytes'] // 1024} KB -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
