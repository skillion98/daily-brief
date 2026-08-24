"""Count last month's episodes and open a reminder issue.

Runs on the 1st of each month from .github/workflows/cost-check.yml.
The point is a nudge: the API bill is small but easy to forget about.

Episodes are counted from git history, not from episodes.json, because
publish.py prunes that file (and the transcripts) down to KEEP entries.
Every published episode leaves exactly one commit titled "episode <date>",
and those commits are never rewritten, so the log is the durable ledger.
"""

import json
import os
import subprocess
import sys
from datetime import date, timedelta

RATE = float(os.environ.get("COST_PER_EPISODE", "").strip() or "0.20")
REPO = os.environ.get("GITHUB_REPOSITORY", "").strip()


def run(*args):
    out = subprocess.run(args, capture_output=True, text=True)
    if out.returncode != 0:
        sys.stderr.write(out.stderr)
        raise SystemExit("command failed: %s" % " ".join(args))
    return out.stdout


def last_month(today):
    """Start of the month before today, and the exclusive end (this month)."""
    end = today.replace(day=1)
    start = (end - timedelta(days=1)).replace(day=1)
    return start, end


def main():
    today = date.today()
    start, end = last_month(today)
    label = start.strftime("%B %Y")

    log = run("git", "log",
              "--since", start.isoformat(),
              "--until", end.isoformat(),
              "--grep", "^episode ",
              "--format=%s")
    episodes = [ln for ln in log.splitlines() if ln.startswith("episode ")]
    count = len(episodes)
    est = count * RATE

    title = "Cost check: %s" % label
    body = [
        "%d episode%s published in %s." % (count, "" if count == 1 else "s", label),
        "",
        "Estimated Anthropic spend: about $%.2f at $%.2f per episode." % (est, RATE),
        "That is an estimate from the episode count, not a bill.",
        "",
        "Actual usage: https://console.anthropic.com/settings/usage",
        "",
        "If this is more than you want to spend, disable the schedule in",
        ".github/workflows/daily-brief.yml or turn off Actions for the repo.",
        "Close this issue to acknowledge it. A new one opens next month.",
    ]
    if count == 0:
        body.insert(1, "")
        body.insert(2, "Nothing published. Either the schedule is off or the "
                       "workflow is failing - worth a look at the Actions tab.")

    # Do not stack duplicates if a month gets re-run.
    found = run("gh", "issue", "list", "--state", "all", "--search", title,
                "--json", "title,number", "--limit", "20")
    for issue in json.loads(found or "[]"):
        if issue.get("title") == title:
            print("issue already exists: #%s" % issue.get("number"))
            return

    url = run("gh", "issue", "create",
              "--title", title,
              "--body", "\n".join(body))
    print("opened %s" % url.strip())
    print("%s: %d episodes, est $%.2f" % (label, count, est))


if __name__ == "__main__":
    main()
