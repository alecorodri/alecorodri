#!/usr/bin/env python3
"""Collect the contribution calendar of one year for the profile owner.

The pixel-art animation in ``assets/bird-bugs.svg`` uses the same calendar
graph the GitHub profile shows: one cell per day of the year, grouped by
week (columns) and weekday (rows).  Every day with contributions gets a bug
and the header of the scene shows the year total, so the number has to match
the profile - ``N contributions in 2026`` - which includes the entries on
private repositories that the public commit search does not report.

Two sources, in order:

1. The GraphQL ``contributionsCollection`` when a token is available.
   It gives the public commit contributions, the restricted
   (private) contributions and the per-day calendar.
2. The public contribution calendar HTML
   (``https://github.com/users/<user>/contributions``), parsed without
   any token.  It exposes the same aggregate days and total that the
   profile page renders.

Environment
-----------
GITHUB_TOKEN
    Optional.  Without it the HTML calendar is used.
PROFILE_USER
    Optional.  GitHub login to query.  Defaults to ``alecorodri``.

Usage
-----
    python3 scripts/fetch_contributions.py [--year 2026] [--out data/contributions-2026.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

API = "https://api.github.com"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_USER = os.environ.get("PROFILE_USER", "alecorodri")
RETRIES = 4

GRAPHQL_QUERY = """
query($user: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $user) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def log(message: str) -> None:
    print(message, flush=True)


def http_get(url: str, token: str | None, accept: str) -> bytes:
    headers = {
        "Accept": accept,
        "User-Agent": "alecorodri-profile-readme",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    last_error: Exception | None = None
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            last_error = error
            retry_after = error.headers.get("Retry-After") if error.headers else None
            if error.code in (403, 429) and attempt < RETRIES - 1:
                delay = int(retry_after) if retry_after and retry_after.isdigit() else 20 * (attempt + 1)
                log(f"  rate limited ({error.code}), waiting {delay}s...")
                time.sleep(delay)
                continue
            if 500 <= error.code < 600 and attempt < RETRIES - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = error
            if attempt < RETRIES - 1:
                time.sleep(3 * (attempt + 1))
                continue
            raise
    raise RuntimeError(f"request failed: {url}") from last_error


def http_post_json(url: str, token: str | None, payload: dict) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "alecorodri-profile-readme",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def summarise(days: dict[str, int]) -> dict[str, int]:
    by_month: Counter[str] = Counter()
    for date in sorted(days):
        by_month[date[:7]] += days[date]
    return dict(sorted(by_month.items()))


def from_graphql(user: str, year: int, token: str | None) -> dict | None:
    """Return the calendar from the GraphQL API, or ``None`` when unavailable."""
    if not token:
        return None
    payload = {
        "query": GRAPHQL_QUERY,
        "variables": {
            "user": user,
            "from": f"{year}-01-01T00:00:00Z",
            "to": f"{year}-12-31T23:59:59Z",
        },
    }
    try:
        data = http_post_json(f"{API}/graphql", token, payload)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as error:
        log(f"  graphql unavailable ({error}); falling back to the HTML calendar")
        return None
    collection = ((data.get("data") or {}).get("user") or {}).get("contributionsCollection")
    if not data.get("data") or not collection:
        log(f"  graphql returned no collection ({str(data.get('errors'))[:120]}); falling back")
        return None

    calendar = collection.get("contributionCalendar") or {}
    days: dict[str, int] = {}
    for week in calendar.get("weeks", []):
        for day in week.get("contributionDays", []):
            if day.get("date", "")[:4] == str(year):
                days[day["date"]] = int(day.get("contributionCount") or 0)
    restricted = int(collection.get("restrictedContributionsCount") or 0)
    public_commits = int(collection.get("totalCommitContributions") or 0)
    total = int(calendar.get("totalContributions") or sum(days.values()))
    return {
        "source": "graphql",
        "total_contributions": total,
        "commit_contributions": public_commits + restricted,
        "public_commit_contributions": public_commits,
        "restricted_contributions": restricted,
        "pull_request_contributions": int(collection.get("totalPullRequestContributions") or 0),
        "issue_contributions": int(collection.get("totalIssueContributions") or 0),
        "by_day": dict(sorted(days.items())),
        "by_month": summarise(days),
    }


DAY_ID = re.compile(r'id="contribution-day-component-\d+-\d+"')
DAY_DATE = re.compile(r'data-date="(\d{4}-\d{2}-\d{2})"')
TOOLTIP = re.compile(
    r'<tool-tip[^>]*for="(contribution-day-component-\d+-\d+)"[^>]*>([^<]+)</tool-tip>'
)
COUNT = re.compile(r"^\s*([\d,]+)\s+contribution")
TOTAL = re.compile(r">\s*([\d,]+)\s*\n\s*contribution")


def from_html(user: str, year: int) -> dict:
    """Parse the public contribution calendar HTML (no token required)."""
    url = (
        f"https://github.com/users/{user}/contributions"
        f"?from={year}-01-01&to={year}-12-31"
    )
    html = http_get(url, None, "text/html").decode("utf-8", "replace")

    tooltips: dict[str, int] = {}
    for element_id, text in TOOLTIP.findall(html):
        match = COUNT.match(text.replace("No contributions", "0 contributions"))
        tooltips[element_id] = int(match.group(1).replace(",", "")) if match else 0

    days: dict[str, int] = {}
    for tag in re.finditer(r"<td\b[^>]*>", html):
        chunk = tag.group(0)
        if "ContributionCalendar-day" not in chunk:
            continue
        date_match = DAY_DATE.search(chunk)
        id_match = DAY_ID.search(chunk)
        if not date_match or not id_match:
            continue
        date = date_match.group(1)
        if date[:4] != str(year):
            continue
        days[date] = tooltips.get(id_match.group(0)[4:-1], 0)

    totals = [int(value.replace(",", "")) for value in TOTAL.findall(html)]
    total = totals[0] if totals else sum(days.values())
    return {
        "source": "html",
        "total_contributions": total,
        "commit_contributions": total,
        "public_commit_contributions": None,
        "restricted_contributions": None,
        "pull_request_contributions": None,
        "issue_contributions": None,
        "by_day": dict(sorted(days.items())),
        "by_month": summarise(days),
    }


def main(argv: list[str] | None = None) -> int:
    now = datetime.now(timezone.utc)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--user", default=DEFAULT_USER)
    parser.add_argument("--year", type=int, default=now.year)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN") or None
    log(f"Fetching {args.year} contribution calendar of {args.user}")

    result = from_graphql(args.user, args.year, token)
    if result is None:
        result = from_html(args.user, args.year)
    log(
        f"  source={result['source']} total={result['total_contributions']} "
        f"commits={result['commit_contributions']} days={len(result['by_day'])}"
    )

    document = {
        "user": args.user,
        "year": args.year,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        **result,
    }
    out = Path(args.out) if args.out else ROOT / "data" / f"contributions-{args.year}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    log(f"Wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
