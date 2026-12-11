#!/usr/bin/env python3
"""List the review feedback on a PR that the PR author has not handled yet.

Usage: pr-open-reviews.py [PR] [-R owner/repo] [--wait [--since ISO-TIME]]

Open feedback:
- an unresolved review thread that the PR author has not replied to
- a comment from a person (not a bot, not the author) on the PR itself with no
  author comment after it
- a bot's latest summary that reports findings (ask/IMO/nits counts, or
  "N findings") when that bot has fewer answered inline threads than findings,
  so some findings live only in the summary, and the author has not commented
  after it

--wait first waits (up to WAIT_LIMIT_SECONDS) for every check whose name contains
"review" to finish, because the review bot comments a minute or two after the PR
is created. A repo without such a check is not waited on.

--since makes --wait ignore review checks that started before that time. Pass the
time just before re-requesting a review (adding a label): only the latest run of each check
name counts, and until the new run registers, the latest is the
previous run's, already finished.

Only `gh api` REST calls are used (and GraphQL for review threads where the cloud
proxy's ccr endpoint is missing), because cloud sessions refuse `gh pr` and GraphQL.

A skipped check is not a review. When every review check was skipped, nothing
reviewed the PR, so the script says so and exits 3 instead of reporting 0 open.

Exit status: 0 = nothing open, 1 = something open (listed on stdout), 2 = lookup failed,
3 = the review checks were skipped.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime

THREADS_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100) { nodes { isResolved path line comments(first: 100) { nodes { databaseId } } } }
    }
  }
}
"""

# 待ちの後の sleep と gh の呼び出し（各60秒まで）を足しても、Bash ツールの timeout の上限（600秒）に収める。
WAIT_LIMIT_SECONDS = 360
POLL_SECONDS = 20


def gh(args):
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60, check=True).stdout


def gh_pages(path):
    """Every item of a REST list, read page by page (gh --paginate can stop after the first page)."""
    items, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = json.loads(gh(["api", f"{path}{sep}per_page=100&page={page}"]))
        if isinstance(batch, dict):
            batch = batch.get("check_runs", batch.get("statuses", []))
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def is_bot(user):
    return not user or user.get("type") == "Bot"


def finding_count(body):
    m = re.search(r"ask:?\s*(\d+)\D+IMO:?\s*(\d+)\D+nits:?\s*(\d+)", body, re.IGNORECASE)
    if not m:
        m = re.search(r"\(\s*(\d+)\s*ask,\s*(\d+)\s*IMO,\s*(\d+)\s*nits", body, re.IGNORECASE)
    if m:
        return sum(int(g) for g in m.groups())
    m = re.search(r"\b(\d+)\s+findings?\b", body, re.IGNORECASE)
    return int(m.group(1)) if m else None


def short(body):
    return " ".join((body or "").split())[:120]


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def resolve_pr(pr, repo):
    """Return (owner/repo, number). Only REST: cloud sessions refuse `gh pr view`."""
    if pr:
        m = re.match(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)", pr)
        if m:
            return m.group(1), int(m.group(2))
    if not repo:
        url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, check=True).stdout.strip()
        repo = "/".join(re.sub(r"\.git$", "", url).replace(":", "/").split("/")[-2:])
    if pr:
        return repo, int(pr)
    branch = subprocess.run(["git", "branch", "--show-current"], capture_output=True, text=True, check=True).stdout.strip()
    pulls = json.loads(gh(["api", f"repos/{repo}/pulls?head={repo.split('/')[0]}:{branch}&state=all"]))
    if not pulls:
        raise RuntimeError(f"no PR for branch {branch}")
    return repo, pulls[0]["number"]


def review_checks(repo, number):
    """The latest run of each check and commit status on the head, as (name, state, started_at)."""
    head = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))["head"]["sha"]
    latest = {}
    for c in gh_pages(f"repos/{repo}/commits/{head}/check-runs"):
        state = "SKIPPED" if c.get("conclusion") == "skipped" else ("DONE" if c["status"] == "completed" else "PENDING")
        prev = latest.get(c["name"])
        if not prev or (c.get("started_at") or "") > (prev[2] or ""):
            latest[c["name"]] = (c["name"], state, c.get("started_at"))
    for s in gh_pages(f"repos/{repo}/commits/{head}/statuses"):
        if s["context"] not in latest:  # newest first
            latest[s["context"]] = (s["context"], "PENDING" if s["state"] == "pending" else "DONE", s.get("created_at"))
    return list(latest.values())


def wait_for_review_checks(repo, number, since=None):
    """Return (message, skipped): skipped is True when every review check was skipped."""
    started = time.time()
    deadline = started + WAIT_LIMIT_SECONDS
    while True:
        review = [c for c in review_checks(repo, number) if "review" in c[0].lower()]
        if since:
            # A queued check has no start time yet; it counts once it starts.
            review = [c for c in review if c[2] and parse_time(c[2]) >= since]
        pending = [c[0] for c in review if c[1] == "PENDING"]
        # Checks take a moment to register, so "none" is only trusted after a minute.
        # With --since there was a review to wait for, so keep waiting until the deadline.
        if not review and not since and time.time() > started + 60:
            return "no review check on this PR", False
        if review and not pending:
            names = ", ".join(c[0] for c in review)
            if all(c[1] == "SKIPPED" for c in review):
                return "review checks skipped, so nothing reviewed the PR: " + names, True
            return "review checks finished: " + names, False
        if time.time() > deadline:
            return "gave up waiting for: " + ", ".join(pending or ["a review check to start"]), False
        time.sleep(POLL_SECONDS)


def review_threads(repo, number):
    """[(resolved, path, line, [comment id, ...])]."""
    try:
        return [(t["resolved"], t["path"], t["line"], t["comment_ids"]) for t in json.loads(gh(["api", f"repos/{repo}/pulls/{number}/ccr/review_threads"]))]
    except subprocess.CalledProcessError:
        owner, name = repo.split("/")
        data = json.loads(gh(["api", "graphql", "-f", f"query={THREADS_QUERY}", "-F", f"owner={owner}", "-F", f"repo={name}", "-F", f"number={number}"]))
        nodes = data["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
        return [(t["isResolved"], t["path"], t["line"], [c["databaseId"] for c in t["comments"]["nodes"]]) for t in nodes]


def open_items(repo, number):
    pull = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))
    author = pull["user"]["login"]
    inline = {c["id"]: c for c in gh_pages(f"repos/{repo}/pulls/{number}/comments")}
    items = []

    answered_threads_by = {}
    for resolved, path, line, ids in review_threads(repo, number):
        comments = [inline[i] for i in ids if i in inline]
        logins = [c["user"]["login"] for c in comments]
        opener = logins[0] if logins else None
        if resolved or author in logins:
            answered_threads_by[opener] = answered_threads_by.get(opener, 0) + 1
            continue
        items.append(f"inline {path}:{line} ({opener}) {short(comments[0]['body'] if comments else '')}")

    conversation = [
        {"login": c["user"]["login"], "bot": is_bot(c["user"]), "body": c.get("body") or "", "at": c.get("created_at") or ""}
        for c in gh_pages(f"repos/{repo}/issues/{number}/comments")
    ] + [
        {"login": r["user"]["login"], "bot": is_bot(r["user"]), "body": r.get("body") or "", "at": r.get("submitted_at") or ""}
        for r in gh_pages(f"repos/{repo}/pulls/{number}/reviews")
        # An approval's body ("LGTM") asks for nothing.
        if r.get("state") not in ("APPROVED", "PENDING")
    ]
    conversation.sort(key=lambda c: c["at"])
    author_times = [c["at"] for c in conversation if c["login"] == author]

    latest_bot_summary = {}
    for c in conversation:
        if c["login"] == author or not c["body"].strip():
            continue
        if c["bot"]:
            count = finding_count(c["body"])
            if count is not None:
                latest_bot_summary[c["login"]] = (count, c)
            continue
        if not any(t > c["at"] for t in author_times):
            items.append(f"comment ({c['login']}) {short(c['body'])}")

    for login, (count, c) in latest_bot_summary.items():
        replied = any(t > c["at"] for t in author_times)
        if count > answered_threads_by.get(login, 0) and not replied:
            items.append(
                f"bot summary ({login}) reports {count} finding(s), "
                f"{answered_threads_by.get(login, 0)} answered inline: {short(c['body'])}"
            )
    return pull["html_url"], items


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pr", nargs="?")
    parser.add_argument("-R", "--repo")
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--since", type=parse_time, help="with --wait: ignore review checks started before this ISO time")
    args = parser.parse_args()
    if args.since and not args.wait:
        parser.error("--since needs --wait")
    if args.since and args.since.tzinfo is None:
        parser.error("--since needs a time zone, such as 2026-12-08T11:42:30Z")
    try:
        repo, number = resolve_pr(args.pr, args.repo)
        if args.wait:
            message, skipped = wait_for_review_checks(repo, number, args.since)
            print(message, flush=True)
            if skipped:
                sys.exit(3)
        url, items = open_items(repo, number)
    except Exception as e:  # noqa: BLE001 - report any lookup failure as exit 2
        print(f"lookup failed: {e}", file=sys.stderr)
        sys.exit(2)
    if not items:
        print(f"{url}: no open review feedback")
        return
    print(f"{url}: {len(items)} open")
    for item in items:
        print(f"  - {item}")
    sys.exit(1)


if __name__ == "__main__":
    main()
