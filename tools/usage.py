#!/usr/bin/env python3
"""How many people use Natter Den, from GitHub's download counts (needs `gh`, signed in):

    python3 tools/usage.py

Each copy's daily update check downloads the latest release's latest.json, and get.sh downloads
the release's install.json once it has installed it (tools/release-files.sh attaches both). GitHub
counts each file's downloads and nothing else: no one is identified. So:

- installs: get.sh runs that finished (a re-run to update counts again),
- copies a day: the latest.json downloads while that release was the latest, divided by its days
  as the latest. A copy checks at most once a day, and only on days it runs, so this is about how
  many copies are opened each day. Copies with Check for Updates off, packaged builds with checks
  off, and versions before 0.1.21 aren't counted.

Git checkouts download neither file: GitHub's traffic page counts clones (last 14 days).
"""

import json
import subprocess
import sys
from datetime import datetime, timezone

REPO = "Officialbabs/natter"


def gh(path, *more):
    done = subprocess.run(["gh", "api", *more, path], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"gh api {path} failed: {done.stderr.strip()}")
    return done.stdout


def releases():
    """Every release, one JSON object a line (--jq), across pages: older gh has no --slurp."""
    lines = gh(f"repos/{REPO}/releases?per_page=100", "--paginate", "--jq", ".[]").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def main():
    found = sorted((r for r in releases() if not r["draft"] and not r["prerelease"]),
                   key=lambda r: when(r["published_at"]))
    now = datetime.now(timezone.utc)
    rows, installs = [], 0
    for i, release in enumerate(found):
        counts = {a["name"]: a["download_count"] for a in release.get("assets", [])}
        if "latest.json" not in counts and "install.json" not in counts:
            continue
        start = when(release["published_at"])
        end = when(found[i + 1]["published_at"]) if i + 1 < len(found) else now
        days = max((end - start).total_seconds() / 86400, 1 / 24)
        checks = counts.get("latest.json", 0)
        installs += counts.get("install.json", 0)
        rows.append((release["tag_name"], start, days, checks, checks / days, counts.get("install.json", 0),
                     i + 1 == len(found)))
    if not rows:
        print("No release has the counted files yet (tools/release-files.sh attaches them).")
    else:
        table(rows, installs)
    try:
        clones = json.loads(gh(f"repos/{REPO}/traffic/clones"))
        print(f"Git clones, last 14 days: {clones['count']} ({clones['uniques']} different people)")
    except SystemExit:
        pass  # traffic needs push access


def table(rows, installs):
    print(f"{'release':<10} {'out since':<12} {'days latest':>11} {'checks':>7} {'copies a day':>13} {'installs':>9}")
    for tag, start, days, checks, per_day, got, latest in rows:
        print(f"{tag:<10} {start:%d %b %Y}  {days:>11.1f} {checks:>7} {per_day:>13.1f} {got:>9}"
              + ("   (latest)" if latest else ""))
    print(f"\nInstalls through get.sh, all counted releases: {installs}")


if __name__ == "__main__":
    main()
