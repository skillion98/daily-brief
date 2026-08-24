# daily-brief

A weekday news brief, written and read by machine, published as a podcast.

Every weekday at 5:00am Eastern a GitHub Actions run pulls the feeds, picks the
stories, writes a spoken script, reads it aloud, and publishes an episode. By
the time the phone is picked up, there is a new episode in Apple Podcasts.

## The pipeline

Five scripts, run in order. Each one reads what the last one wrote, out of
`build/`, which is disposable and gitignored.

| Step | Script | Reads | Writes |
| --- | --- | --- | --- |
| Gather | `scripts/gather.py` | `feeds.yaml` | `build/raw.json` |
| Trim | `scripts/trim.py` | `build/raw.json` | `build/bundle.json` |
| Write | `scripts/write.py` | `build/bundle.json` | `build/script.txt` |
| Speak | `scripts/speak.py` | `build/script.txt` | `build/episode.mp3`, `build/episode.json` |
| Publish | `scripts/publish.py` | the build outputs | `episodes.json`, `transcripts/`, `site/` |

**Gather** fetches 27 feeds across 9 topics in parallel and keeps anything from
the last 26 hours.

**Trim** clusters near-duplicate stories (Jaccard similarity at 0.55, so five
wire copies of the same story become one), truncates each summary to about 60
words, and caps each topic by weight. This exists to keep the writer's prompt
around 9K tokens instead of 50K.

**Write** hands the bundle to Claude Opus 5 with a system prompt describing the
show, the running order, and the editorial rules, and gets back a plain-text
script meant to be spoken. No markdown, no headers, no bullet points.

**Speak** runs the script through `edge-tts` in paragraph-sized batches, with
retries, then concatenates and tags the result. Voice is `en-GB-LibbyNeural`.
Output is mono 24 kHz 48 kbps MP3, which is what the service returns and is not
adjustable. A fifteen-minute episode lands around 5 MB.

**Publish** uploads the MP3 to a GitHub Release, appends the episode to
`episodes.json`, and regenerates `site/feed.xml`, `site/index.html`, and the
transcripts.

## Hosting

Audio lives on GitHub Releases, one release per episode, tagged `ep-YYYY-MM-DD`.
This keeps MP3s out of git history and out of the Pages artifact. Release
download URLs are permanent and public on a public repo, which is all a podcast
enclosure needs.

GitHub Pages serves the small stuff: `feed.xml`, `cover.jpg`, `index.html`, and
the transcripts. The Pages deploy replaces the whole site each run, which is why
the audio cannot live there.

Retention is five episodes. `publish.py` deletes older releases, their assets,
and their transcripts. To change it, edit `KEEP` in `scripts/publish.py`.

A rerun on the same day replaces that day's release and its `episodes.json`
entry rather than colliding with it.

## Scheduling

GitHub cron is UTC only, so 5:00am Eastern is 09:00 UTC in summer and 10:00 UTC
in winter. The workflow registers both, every weekday, and a `gate` job asks
what time it actually is in New York:

```
hour=$(TZ=America/New_York date +%H)
```

Only `05` proceeds. The other cron exits in about five seconds. This is exactly
right on both sides of every DST transition, including the two odd weeks in
March and November, and costs one trivial job per weekday.

`workflow_dispatch` skips the gate, so a manual run always runs.

## Setup

1. **Create the repo.** It must be **public**. Release-asset URLs and Pages both
   require it on a free plan, and a podcast enclosure has to be reachable
   without auth anyway.

2. **Add the secrets** under Settings, Secrets and variables, Actions:

   | Secret | What it is |
   | --- | --- |
   | `ANTHROPIC_API_KEY` | From console.anthropic.com. Used only by the Write step. |
   | `PODCAST_EMAIL` | A real, reachable address. Apple requires one in the feed, and the feed is public, so it is a secret rather than a committed string. |

   `GITHUB_TOKEN` is provided automatically. Nothing else is needed.

3. **Enable Pages.** Settings, Pages, Source: **GitHub Actions**. Not "Deploy
   from a branch."

4. **Add cover art** at `assets/cover.jpg`. Apple requires 3000x3000 JPG or PNG,
   RGB. Without it the run still succeeds but prints a warning and Apple will
   reject the feed at submission. It should be legible at 55 pixels.

5. **Run it once** from the Actions tab, "daily brief", "Run workflow". Confirm
   the episode appears at `https://<user>.github.io/<repo>/feed.xml`.

6. **Submit to Apple.** podcastsconnect.apple.com, add a show, paste the feed
   URL. Review usually takes a few days. Apple polls the feed for new episodes
   after that, roughly hourly.

## Show metadata

Defaults live in the `SHOW` dict at the top of `scripts/publish.py`. Each one
can be overridden with a repo variable of the same name: `SHOW_TITLE`,
`SHOW_AUTHOR`, `SHOW_CATEGORY`, `SHOW_SUBCATEGORY`, `SHOW_DESCRIPTION`.

## Running locally

```
pip install -r requirements.txt
python scripts/gather.py && python scripts/trim.py
python scripts/write.py && python scripts/speak.py
```

`ANTHROPIC_API_KEY` needs to be in the environment for the write step. Stop
before `publish.py` unless you actually want to cut a release: it needs the
GitHub CLI authenticated, and it will create and delete real releases.

## Cost

About $0.20 per episode at roughly 9K tokens in and 6K out, so a little over $4
a month across 22 weekdays. `edge-tts`, GitHub Actions, Pages, Releases, and
Apple Podcasts are all free at this volume.

## Things that will bite

- **Scheduled workflows auto-disable after 60 days without repository
  activity.** The daily commit of `episodes.json` counts as activity, so this
  only matters if the pipeline is already broken. GitHub emails a warning first.
- **A dead feed does not fail the run.** `gather.py` logs the error and moves
  on. Check the run log if a section goes quiet.
- **`siteone: 0 items` is usually normal.** That feed is slow, and anything
  older than 26 hours is dropped.
- **No em dashes in source files.** Bulk-editing on Windows through PowerShell
  mangles them.
