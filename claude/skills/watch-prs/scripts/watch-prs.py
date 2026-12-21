#!/usr/bin/env python3
"""Wait until something new needs attention on the given PRs, print it, and exit.

Usage: watch-prs.py OWNER/REPO PR [PR ...]

Meant for Bash run_in_background: the exit wakes the session, so a quiet check costs
the session nothing. Checks right away, then every INTERVAL_SECONDS.

Prints one line per new event, "<PR> <what>":
  ready                    left draft (drafts are otherwise ignored)
  open: ...                feedback pr-open-reviews.py counts as not handled
  reply: ...               a person answered again in a thread the author had replied to
  approved by ...
  ci failed: ...
  conflict with <base>
  merged | closed
then "REMAINING <numbers>", the PRs still open, or "ALL_CLOSED".

An event is printed once per session (the seen file is keyed by the session id), so
feedback left waiting for the user does not wake the session again, and a new session
sees everything that is still open.

Exit status: 0 = events printed, 2 = bad arguments, 3 = GitHub could not be read
MAX_FAILURES times in a row, 4 = the session that started it is gone.
"""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time

INTERVAL_SECONDS = 30 * 60
MAX_FAILURES = 3
GH_TIMEOUT_SECONDS = 60
OPEN_REVIEWS = pathlib.Path(__file__).resolve().parents[2] / "create-pr/scripts/pr-open-reviews.py"
FAILED = {"failure", "timed_out", "startup_failure", "action_required"}
THANKS = re.compile(r"[\W_]*((lgtm|ty|thx|thanks|thank you|ありがとう(ございます|ございました)?|了解(です)?)[\W_]*)*", re.IGNORECASE)


class LookupFailed(Exception):
    pass


def run(args, timeout, ok=(0,)):
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise LookupFailed(f"timeout: {' '.join(args)}")
    if done.returncode not in ok:
        raise LookupFailed(done.stderr.strip()[-300:])
    return done.stdout


def gh(path):
    return json.loads(run(["gh", "api", path], GH_TIMEOUT_SECONDS))


def gh_pages(path, key=None):
    rows = []
    for page in range(1, 100):
        got = gh(f"{path}?per_page=100&page={page}")
        got = got[key] if key else got
        rows += got
        if len(got) < 100:
            break
    return rows


def login(user):
    return (user or {}).get("login") or "ghost"


def is_bot(user):
    return (user or {}).get("type") == "Bot"


def short(body):
    return " ".join((body or "").split())[:120]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def open_feedback(output):
    """Events from pr-open-reviews.py output. The key leaves out what a push or a
    partial answer changes: the line number and the count of answered findings."""
    events = []
    for line in output.splitlines():
        if not line.startswith("  - "):
            continue
        item = line[4:]
        stable = re.sub(r"^(inline .+?):(\d+|None) \(", r"\1 (", item)
        stable = re.sub(r"reports \d+ finding\(s\) in all, \d+ answered inline", "", stable)
        events.append((f"O{digest(stable)}", f"open: {item}"))
    return events


def answered_again(comments, author):
    """Threads the author replied to, where a person has the last word.
    pr-open-reviews.py counts these as handled."""
    threads = {}
    for comment in sorted(comments, key=lambda c: c["id"]):
        threads.setdefault(comment.get("in_reply_to_id") or comment["id"], []).append(comment)
    events = []
    for thread in threads.values():
        last = thread[-1]
        if login(last["user"]) == author or is_bot(last["user"]):
            continue
        if not any(login(c["user"]) == author for c in thread) or THANKS.fullmatch(last["body"] or ""):
            continue
        events.append((f"T{last['id']}", f"reply: {login(last['user'])} on {last['path']}: {short(last['body'])}"))
    return events


def approvals(reviews):
    return [(f"A{r['id']}", f"approved by {login(r['user'])}") for r in reviews if r["state"] == "APPROVED"]


def ci_failures(check_runs, sha):
    return [
        (f"F{sha[:7]}:{r['name']}", f"ci failed: {r['name']} {r.get('html_url') or ''}".rstrip())
        for r in check_runs
        if r.get("conclusion") in FAILED
    ]


def check_pr(repo, number, seen):
    """(events, still open) of one PR now."""
    base = f"repos/{repo}/pulls/{number}"
    pull = gh(base)
    if pull["state"] == "closed":
        what = "merged" if pull["merged"] else "closed"
        return [(what, what)], False
    if pull["draft"]:
        # Remembered so that leaving draft shows up as an event.
        seen.add(f"{number} draft")
        return [], True
    events = [("ready", "ready")] if f"{number} draft" in seen else []
    sha = pull["head"]["sha"]
    events += open_feedback(
        run([sys.executable, "-I", str(OPEN_REVIEWS), str(number), "-R", repo], 300, ok=(0, 1))
    )
    events += answered_again(gh_pages(f"{base}/comments"), login(pull["user"]))
    events += approvals(gh_pages(f"{base}/reviews"))
    events += ci_failures(gh_pages(f"repos/{repo}/commits/{sha}/check-runs", "check_runs"), sha)
    # GitHub leaves mergeable null while it computes; the next check reads it.
    if pull["mergeable"] is False:
        events.append((f"X{sha[:7]}", f"conflict with {pull['base']['ref']}"))
    return events, True


def new_events(number, events, seen):
    """Lines not printed before; adds their keys to seen."""
    lines = []
    for key, what in events:
        full = f"{number} {key}"
        if full not in seen:
            seen.add(full)
            lines.append(f"{number} {what}")
    return lines


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def session_pid():
    """The Claude process: the Bash tool runs this script under a shell of its own."""
    out = subprocess.run(["ps", "-o", "ppid=", "-p", str(os.getppid())], capture_output=True, text=True).stdout.strip()
    return int(out) if out else os.getppid()


def main():
    args = sys.argv[1:]
    if len(args) < 2 or args[0].count("/") != 1 or not all(a.isdigit() for a in args[1:]):
        print("usage: watch-prs.py OWNER/REPO PR [PR ...]", file=sys.stderr)
        return 2
    repo, numbers = args[0], args[1:]
    owner_pid = session_pid()
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "no-session")
    state = pathlib.Path.home() / ".cache/watch-prs" / f"{session}-{repo.replace('/', '-')}"
    state.parent.mkdir(parents=True, exist_ok=True)
    seen = set(state.read_text(encoding="utf-8").splitlines()) if state.exists() else set()

    failures = 0
    while True:
        lines, remaining, errors = [], [], []
        for number in numbers:
            try:
                events, still_open = check_pr(repo, number, seen)
            except (LookupFailed, ValueError) as e:
                errors.append(f"{number} {e}")
                remaining.append(number)
                continue
            if still_open:
                remaining.append(number)
            lines += new_events(number, events, seen)
        state.write_text("".join(f"{s}\n" for s in sorted(seen)), encoding="utf-8")
        if lines or not remaining:
            print("\n".join(lines + [f"REMAINING {' '.join(remaining)}" if remaining else "ALL_CLOSED"]))
            return 0
        failures = failures + 1 if errors else 0
        if failures >= MAX_FAILURES:
            print("LOOKUP_FAILED\n" + "\n".join(errors))
            return 3
        # In short sleeps, so the watch ends soon after its session does.
        end = time.time() + INTERVAL_SECONDS
        while time.time() < end:
            time.sleep(60)
            if not alive(owner_pid):
                return 4


if __name__ == "__main__":
    sys.exit(main())
