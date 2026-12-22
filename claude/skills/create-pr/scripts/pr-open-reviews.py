#!/usr/bin/env python3
"""List the review feedback on a PR that the PR author has not handled yet.

Usage: pr-open-reviews.py [PR] [-R owner/repo] [--wait [--since ISO-TIME]]

Open feedback:
- an unresolved review thread that the PR author has not replied to
- a comment from a person (not a bot, not the author) on the PR itself with no
  author comment after it. An approval is never counted. A PR comment, or a COMMENTED
  or dismissed review, whose whole body is thanks or approval (ACK: "LGTM!", "ty 🙏")
  is not counted either: branch protection can dismiss a stale approval on push, and
  the reviews list does not say whether a dismissed review was an approval
- a bot's latest summary of each kind that reports findings (ask/IMO/nits counts,
  or "N findings") with no author comment after it, when the bot's unanswered
  summaries report more findings than it has answered inline threads, so some
  findings live only in a summary. For a bot in RUN_SCOPED_BOTS, each push's
  summaries are compared with the threads opened within RUN_WINDOW before them

--wait first waits (up to WAIT_LIMIT_SECONDS) for every review check to finish (a
check whose name contains a word in REVIEW_WORDS), because
the review bot comments a minute or two after the PR is created. A repo without such
a check is not waited on.

--since makes --wait ignore review checks that started before that time. Pass the
time just before re-requesting a review (adding a label): only the latest run of each app
and check name counts, and until the new run registers, the latest is the
previous run's, already finished.

Only `gh api` REST calls are used (and GraphQL for review threads where the cloud
proxy's ccr endpoint is missing), because cloud sessions refuse `gh pr` and GraphQL.

A skipped or neutral check is not a review (CodeRabbit marks a rate-limited run
neutral). When every review check was skipped, nothing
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
from datetime import datetime, timedelta

# Bots seen to post each run's threads just before that run's summary, in a new comment that counts only that
# run's findings. The code and security runs of one push overlap, and the next push's runs come minutes later,
# so a thread answers the summaries posted within RUN_WINDOW after it, and each push's summaries are compared
# with their own threads: threads answered for an earlier push do not hide findings that live only in a later
# summary. A thread that opens with a code review label answers no push whose code review summary was replied
# to or replaced, so it hides no security finding there. Other bots may count findings
# cumulatively, so every thread they opened and that was answered counts.
RUN_SCOPED_BOTS = {"github-actions[bot]"}
RUN_WINDOW = timedelta(seconds=60)
LABEL_THREAD = re.compile(r"(ask|imo|nits?):", re.IGNORECASE)
_ACK_WORD = r"(lgtm|ty|thx|thanks|thank you|looks good( to me)?|ありがとう(ございます|ございました)?|了解(です|しました)?|:\+1:|:pray:|:tada:|👍|🙏|🎉)(\s*です)?"
# Skin tones and U+FE0F follow an emoji, so they pass as gap characters.
_ACK_GAP = r"[\s!.,~。、！〜～\U0001F3FB-\U0001F3FF\uFE0F]*"
ACK = re.compile(rf"{_ACK_GAP}{_ACK_WORD}({_ACK_GAP}{_ACK_WORD})*{_ACK_GAP}", re.IGNORECASE)

THREADS_QUERY = """
query($owner: String!, $repo: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes { isResolved path line comments(first: 100) { nodes { databaseId } } }
      }
    }
  }
}
"""

# The whole run, waiting and every gh call included, stays under the Bash tool's 600-second limit:
# each gh call is cut at the time left before DEADLINE_SECONDS, and waiting stops at WAIT_LIMIT_SECONDS.
DEADLINE_SECONDS = 540
WAIT_LIMIT_SECONDS = 300
POLL_SECONDS = 20
# Review bots whose check name does not say "review".
REVIEW_WORDS = ("review", "coderabbit")
STARTED = time.time()


class GhError(Exception):
    def __init__(self, message, stderr=""):
        super().__init__(message)
        self.stderr = stderr


def gh(args):
    left = STARTED + DEADLINE_SECONDS - time.time()
    if left <= 0:
        raise GhError("out of time before: gh " + " ".join(args[:2]))
    try:
        return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=min(60, left), check=True).stdout
    except subprocess.CalledProcessError as e:
        raise GhError(f"gh {' '.join(args[:2])}: {e.stderr.strip()}", e.stderr) from e
    except subprocess.TimeoutExpired as e:
        cause = "out of time" if left < 60 else "timed out"
        raise GhError(f"gh {' '.join(args[:2])}: {cause}") from e


def gh_pages(path):
    """Every item of a REST list, read page by page (gh --paginate can stop after the first page)."""
    items, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        batch = json.loads(gh(["api", f"{path}{sep}per_page=100&page={page}"]))
        if isinstance(batch, dict):  # check-runs wraps its list
            batch = batch["check_runs"]
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def is_bot(user):
    return not user or user.get("type") == "Bot"


def login(user):
    # A deleted account's comment can come back with user: null.
    return (user or {}).get("login")


LABEL_COUNTS = [
    r"ask:?\s*(\d+)\D+IMO:?\s*(\d+)\D+nits?:?\s*(\d+)",  # "ask: 1, IMO: 2, nits: 0"
    r"(\d+)\s*`?ask:?`?\W+(\d+)\s*`?IMO:?`?\W+(\d+)\s*`?nit",  # "1 `ask:`, 2 `IMO:`, 0 `nits:`", "0 ask, 0 IMO, 1 nit"
]


def finding_count(body):
    """(kind, count): a bot posts a code review (ask/IMO/nits) and a security review ("N findings") separately."""
    for pattern in LABEL_COUNTS:
        m = re.search(pattern, body, re.IGNORECASE)
        if m:
            return "labels", sum(int(g) for g in m.groups())
    m = re.search(r"\b(\d+)\s+findings?\b", body, re.IGNORECASE)
    return ("findings", int(m.group(1))) if m else None


def push_groups(summaries):
    """(count, comment) pairs split into the runs of one push: summaries within RUN_WINDOW of the previous one."""
    groups = []
    for pair in sorted(summaries, key=lambda p: p[1]["at"]):
        if groups and parse_time(pair[1]["at"]) - parse_time(groups[-1][-1][1]["at"]) <= RUN_WINDOW:
            groups[-1].append(pair)
        else:
            groups.append([pair])
    return groups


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
    if not branch:
        # GitHub ignores an empty head filter and returns every PR.
        raise RuntimeError("not on a branch: pass the PR number")
    pulls = json.loads(gh(["api", f"repos/{repo}/pulls?head={repo.split('/')[0]}:{branch}&state=all"]))
    if not pulls:
        raise RuntimeError(f"no PR for branch {branch}")
    return repo, pulls[0]["number"]


def review_checks(repo, number):
    """The latest run of each check and commit status on the head, as (name, state, started_at, app)."""
    head = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))["head"]["sha"]
    latest = {}
    for c in gh_pages(f"repos/{repo}/commits/{head}/check-runs"):
        state = "SKIPPED" if c.get("conclusion") in ("skipped", "neutral") else ("DONE" if c["status"] == "completed" else "PENDING")
        # Two apps can post checks with the same name; only a rerun by the same app replaces one.
        key = ((c.get("app") or {}).get("slug"), c["name"])
        prev = latest.get(key)
        if not prev or (c.get("started_at") or "") > (prev[2] or ""):
            latest[key] = (c["name"], state, c.get("started_at"), key[0])
    # The combined status already holds only the latest status of each context.
    for s in json.loads(gh(["api", f"repos/{repo}/commits/{head}/status?per_page=100"]))["statuses"]:
        latest.setdefault(("status", s["context"]), (s["context"], "PENDING" if s["state"] == "pending" else "DONE", s.get("created_at"), None))
    return list(latest.values())


def wait_for_review_checks(repo, number, since=None):
    """Return (message, skipped): skipped is True when every review check was skipped."""
    started = time.time()
    deadline = started + WAIT_LIMIT_SECONDS
    while True:
        review = [c for c in review_checks(repo, number) if any(w in c[0].lower() for w in REVIEW_WORDS)]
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
    except GhError as e:
        # Only the cloud proxy serves ccr/; elsewhere it is a 404 and GraphQL works.
        if "HTTP 404" not in e.stderr:
            raise
        owner, name = repo.split("/")
        threads, after = [], []
        while True:
            data = json.loads(gh(["api", "graphql", "-f", f"query={THREADS_QUERY}", "-F", f"owner={owner}", "-F", f"repo={name}", "-F", f"number={number}"] + after))
            page = data["data"]["repository"]["pullRequest"]["reviewThreads"]
            threads += [(t["isResolved"], t["path"], t["line"], [c["databaseId"] for c in t["comments"]["nodes"]]) for t in page["nodes"]]
            if not page["pageInfo"]["hasNextPage"]:
                return threads
            after = ["-f", f"after={page['pageInfo']['endCursor']}"]


def open_items(repo, number):
    pull = json.loads(gh(["api", f"repos/{repo}/pulls/{number}"]))
    author = login(pull["user"])
    inline = {c["id"]: c for c in gh_pages(f"repos/{repo}/pulls/{number}/comments")}
    items = []

    answered_threads_by = {}
    for resolved, path, line, ids in review_threads(repo, number):
        comments = [inline[i] for i in ids if i in inline]
        logins = [login(c["user"]) for c in comments]
        opener = logins[0] if logins else None
        if resolved or author in logins:
            answered_threads_by.setdefault(opener, []).append((comments[0].get("created_at"), comments[0]["body"]) if comments else (None, ""))
            continue
        items.append(f"inline {path}:{line} ({opener}) {short(comments[0]['body'] if comments else '')}")

    conversation = [
        {"login": login(c["user"]), "bot": is_bot(c["user"]), "body": c.get("body") or "", "at": c.get("created_at") or ""}
        for c in gh_pages(f"repos/{repo}/issues/{number}/comments")
    ] + [
        {"login": login(r["user"]), "bot": is_bot(r["user"]), "body": r.get("body") or "", "at": r.get("submitted_at") or "", "state": r.get("state")}
        for r in gh_pages(f"repos/{repo}/pulls/{number}/reviews")
        # An approval's body ("LGTM") asks for nothing.
        if r.get("state") not in ("APPROVED", "PENDING")
    ]
    conversation.sort(key=lambda c: c["at"])
    # A reply on a line also leaves an empty COMMENTED review; it answers nothing on the PR itself.
    author_times = [c["at"] for c in conversation if c["login"] == author and c["body"].strip()]

    latest_bot_summary = {}
    for c in conversation:
        if c["login"] == author or not c["body"].strip():
            continue
        if c["bot"]:
            found = finding_count(c["body"])
            if found:
                latest_bot_summary[(c["login"], found[0])] = (found[1], c)
            continue
        if c.get("state") != "CHANGES_REQUESTED" and ACK.fullmatch(c["body"]):
            continue
        if not any(t > c["at"] for t in author_times):
            items.append(f"comment ({c['login']}) {short(c['body'])}")

    # Answered threads are counted per bot, not per kind, so compare them with the bot's total.
    unreplied_by = {}
    for (bot, _), (count, c) in latest_bot_summary.items():
        if count and not any(t > c["at"] for t in author_times):
            unreplied_by.setdefault(bot, []).append((count, c))
    for bot, unreplied in unreplied_by.items():
        threads = answered_threads_by.get(bot, [])
        groups = push_groups(unreplied) if bot in RUN_SCOPED_BOTS else [unreplied]
        for group in groups:
            total = sum(count for count, _ in group)
            if bot in RUN_SCOPED_BOTS:
                times = [parse_time(c["at"]) for _, c in group]
                has_labels = any(finding_count(c["body"])[0] == "labels" for _, c in group)
                answered = sum(1 for t, body in threads
                               if any(timedelta(0) <= at - parse_time(t) <= RUN_WINDOW for at in times)
                               and (has_labels or not LABEL_THREAD.match(body)))
            else:
                answered = len(threads)
            for _, c in group:
                if total > answered:
                    items.append(f"bot summary ({bot}) reports {total} finding(s) in all, {answered} answered inline: {short(c['body'])}")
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
