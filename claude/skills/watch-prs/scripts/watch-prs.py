#!/usr/bin/env python3
"""Wait until something new needs attention on the given PRs, print it, and exit.

Usage: watch-prs.py [--fresh] [--no-approval] OWNER/REPO PR [PR ...]

Meant for Bash run_in_background: the exit wakes the session, so a quiet check costs
the session nothing. Checks right away, then every INTERVAL_SECONDS.

Prints one line per new event, "<PR> <what>":
  ready                      left draft (drafts are otherwise ignored)
  thread: / comment: ...     written after the PR author's last word there
  bot summary: ...           a bot summary with findings that inline replies do not cover
  approved by / changes requested by ...   a person's latest verdict
  ci failed: ...
  conflict with <base>
  looks mergeable            GitHub would let it merge; told again when the open comments or the CI results change
  merged | closed
  LOOKUP_ERROR ...           this PR could not be read
then "REMAINING <numbers>", the PRs still open, or "ALL_CLOSED".

An event is printed once per session (the seen file is keyed by the session id), so
feedback left waiting for the user does not wake the session again. A CI failure that
cleared and came back is printed again. --fresh forgets
what was printed: a session that was closed before it handled an event sees it again.
--no-approval is for a repository that merges without an approval.

In a Rex terminal the tab's name starts with TAB_MARK while the watch runs.

Exit status: 0 = events printed, 2 = bad arguments, 3 = GitHub could not be read
(at once for a login or address problem, else after RETRY_SECONDS ran out),
4 = the session that started it is gone.
"""
import hashlib
import importlib.util
import json
import os
import pathlib
import signal
import subprocess
import sys
import time

INTERVAL_SECONDS = 30 * 60
RETRY_SECONDS = (60, 5 * 60, 30 * 60)
MERGEABLE_READS = 4
MERGEABLE_WAIT_SECONDS = 5
NAP_SECONDS = 60
TAB_MARK = "👀 "
FAILED_RUN = {"failure", "timed_out", "startup_failure", "action_required"}
FAILED_STATUS = {"failure", "error"}
HOPELESS = ("HTTP 401", "HTTP 404", "gh auth login")

# The reading of threads, thanks and bot summaries is shared with create-pr and pr-to-merge.
_path = pathlib.Path(__file__).resolve().parents[2] / "create-pr/scripts/pr-open-reviews.py"
_spec = importlib.util.spec_from_file_location("pr_open_reviews", _path)
por = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(por)


def short(body):
    return " ".join((body or "").split())[:120]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def is_thanks(body):
    return por.ACK.fullmatch(body or "") is not None


def thread_events(threads, comments, author):
    """Comments after the author's last word in each thread. In a resolved thread only a
    person answering the author again counts: closing the thread settled the rest."""
    by_id = {c["id"]: c for c in comments}
    events = []
    for resolved, path, line, ids in threads:
        thread = [by_id[i] for i in ids if i in by_id]
        mine = [i for i, c in enumerate(thread) if por.login(c["user"]) == author]
        for c in thread[mine[-1] + 1 if mine else 0:]:
            if is_thanks(c["body"]) or (resolved and (not mine or por.is_bot(c["user"]))):
                continue
            events.append((f"T{c['id']}", f"thread: {path}:{line} ({por.login(c['user'])}) {short(c['body'])}"))
    return events


def conversation_events(comments, reviews, author, summary_open):
    """Comments and review bodies on the PR itself after the author's last one there."""
    rows = [("C", c, c["created_at"]) for c in comments]
    rows += [("R", r, r["submitted_at"]) for r in reviews if r["state"] in ("COMMENTED", "CHANGES_REQUESTED", "DISMISSED")]
    rows = sorted((r for r in rows if (r[1]["body"] or "").strip()), key=lambda r: r[2])
    mine = [i for i, (_, row, _) in enumerate(rows) if por.login(row["user"]) == author]
    events, summaries = [], {}
    for kind, row, _ in rows[mine[-1] + 1 if mine else 0:]:
        who, body = por.login(row["user"]), row["body"]
        if por.is_bot(row["user"]):
            found = por.finding_count(body)
            if summary_open and found:
                # Some bots edit one summary in place, so the text is part of the key.
                key = f"{kind}{row['id']}:{digest(body)}"
                summaries[who, found[0]] = (found[1], (key, f"bot summary: ({who}) {short(body)}"))
        elif not is_thanks(body):
            events.append((f"{kind}{row['id']}", f"comment: ({who}) {short(body)}"))
    return events + [event for count, event in summaries.values() if count]


def verdicts(reviews):
    """Each person's latest verdict: {login: review}."""
    latest = {}
    for r in sorted((r for r in reviews if r["submitted_at"]), key=lambda r: r["submitted_at"]):
        if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED") and not por.is_bot(r["user"]):
            latest[por.login(r["user"])] = r
    return latest


def verdict_events(latest):
    words = {"APPROVED": "approved by", "CHANGES_REQUESTED": "changes requested by"}
    return [(f"V{r['id']}", f"{words[r['state']]} {who}") for who, r in latest.items() if r["state"] in words]


def latest_runs(runs, workflow_runs):
    """A rerun or a relabel leaves the old run in the list; only the newest counts. Two workflows
    can have a job of the same name, and one workflow can run for both a push and its PR, so
    both are part of the key. A skipped run replaces nothing: adding any label makes one."""
    workflow_of = {w["check_suite_id"]: (w["workflow_id"], w["event"] == "push") for w in workflow_runs}
    latest = {}
    for r in sorted(runs, key=lambda r: (r["conclusion"] != "skipped", r["id"])):
        workflow = workflow_of.get((r["check_suite"] or {}).get("id"))
        latest[workflow, (r["app"] or {}).get("id"), r["name"]] = r
    return list(latest.values())


def ci_events(runs, statuses):
    events = [(f"F{r['id']}", f"ci failed: {r['name']} {r['html_url']}") for r in runs if r["conclusion"] in FAILED_RUN]
    return events + [
        (f"S{s['id']}", f"ci failed: {s['context']} {s['target_url'] or ''}".rstrip())
        for s in statuses
        if s["state"] in FAILED_STATUS
    ]


def looks_mergeable(pull, latest, runs, statuses, need_approval):
    """A hint to run pr-to-merge, which makes the real decision. Open comments do not stop it:
    pr-to-merge tells an acknowledgement from a question."""
    states = {r["state"] for r in latest.values()}
    return (
        ("APPROVED" in states or not need_approval)
        and "CHANGES_REQUESTED" not in states
        and all(r["status"] == "completed" for r in runs)
        and all(s["state"] != "pending" for s in statuses)
        # clean already means no failed check. behind says nothing about the checks.
        and (pull["mergeable_state"] in ("clean", "has_hooks") or (pull["mergeable_state"] == "behind" and not ci_events(runs, statuses)))
    )


def get(path):
    return json.loads(por.gh(["api", path]))


def workflow_runs(repo, sha):
    rows, page = [], 1
    while True:
        got = get(f"repos/{repo}/actions/runs?head_sha={sha}&per_page=100&page={page}")["workflow_runs"]
        rows += got
        if len(got) < 100:
            return rows
        page += 1


def read_pull(repo, number):
    """GitHub computes mergeable after the first read, and again each time the base moves."""
    for attempt in range(MERGEABLE_READS):
        if attempt:
            time.sleep(MERGEABLE_WAIT_SECONDS)
        pull = get(f"repos/{repo}/pulls/{number}")
        if pull["state"] == "closed" or pull["draft"] or pull["mergeable"] is not None:
            break
    return pull


def check_pr(repo, number, seen, need_approval):
    """(events, still open) of one PR now."""
    por.STARTED = time.time()  # Its time limit is per process; here each PR gets one.
    pull = read_pull(repo, number)
    if pull["state"] == "closed":
        what = "merged" if pull["merged"] else "closed"
        return [(what, what)], False
    if pull["draft"]:
        # Remembered so that leaving draft shows up as an event, each time.
        seen.add(f"{number} draft")
        seen.discard(f"{number} ready")
        return [], True

    base = f"repos/{repo}/pulls/{number}"
    author, sha = por.login(pull["user"]), pull["head"]["sha"]
    reviews = por.gh_pages(f"{base}/reviews")
    latest = verdicts(reviews)
    runs = latest_runs(por.gh_pages(f"repos/{repo}/commits/{sha}/check-runs"), workflow_runs(repo, sha))
    statuses = get(f"repos/{repo}/commits/{sha}/status?per_page=100")["statuses"]
    summary_open = any(item.startswith("bot summary (") for item in por.open_items(repo, number)[1])

    talk = thread_events(por.review_threads(repo, number), por.gh_pages(f"{base}/comments"), author)
    talk += conversation_events(por.gh_pages(f"repos/{repo}/issues/{number}/comments"), reviews, author, summary_open)
    events = [("ready", "ready")] if f"{number} draft" in seen else []
    events += talk + ci_events(runs, statuses) + verdict_events(latest)
    conflict = f"X{sha[:7]}:{pull['base']['ref']}"
    if pull["mergeable"] is False:
        events.append((conflict, f"conflict with {pull['base']['ref']}"))
    elif pull["mergeable"]:
        seen.discard(f"{number} {conflict}")
    # Some CI apps update one check run in place, so a failure that is gone can come back with its id.
    failing = {f"{number} {key}" for key, _ in ci_events(runs, statuses)}
    seen -= {s for s in seen if s.startswith(f"{number} F")} - failing
    told = {s for s in seen if s.startswith(f"{number} M")}
    if looks_mergeable(pull, latest, runs, statuses, need_approval):
        # Told again when a comment comes or is answered, and when more of CI has finished.
        # The base is left out: on a busy base it would wake the session at every check.
        parts = [key for key, _ in talk] + [f"{r['name']}:{r['conclusion']}" for r in runs if r["conclusion"] != "skipped"]
        parts += [f"{s['context']}:{s['state']}" for s in statuses]
        key = f"M{sha[:7]}:{digest(' '.join(sorted(parts)))}"
        # Only the last situation is remembered, so coming back to an earlier one is news.
        seen -= told - {f"{number} {key}"}
        events.append((key, "looks mergeable"))
    elif failing - seen:
        # Green again after a new failure is news too. An old failure can stay listed on a
        # mergeable PR, so it does not count.
        seen -= told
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


def wait(seconds, owner_pid):
    """In short naps, so the watch ends soon after its session does. False = the session is gone."""
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(NAP_SECONDS)
        if not alive(owner_pid):
            return False
    return True


def rex(*args):
    return subprocess.run(["rex", *args], capture_output=True, text=True, timeout=5, check=True).stdout


def mark_tab(on, tab=None):
    """Returns the tab, to unmark the same one if the pane moves. Only the mark is added or
    removed, so a name the user changes meanwhile is kept. The watch must work without Rex, so
    a failure here is ignored."""
    if not os.environ.get("REX_BLOCK"):
        return None
    try:
        tab = tab or json.loads(rex("whoami", "--json"))["window_id"]
        label = json.loads(rex("window", "inspect", tab, "--json"))["label"]
        wanted = (TAB_MARK if on else "") + label.removeprefix(TAB_MARK)
        if wanted != label:
            rex("window", "rename", tab, wanted)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return tab


def run():
    stops = (signal.SIGTERM, signal.SIGHUP)
    for s in stops:
        signal.signal(s, lambda number, _: sys.exit(128 + number))
    tab = None
    try:
        tab = mark_tab(True)
        return main()
    finally:
        for s in stops:
            signal.signal(s, signal.SIG_IGN)
        # The events are already saved as told, so they must be out before a kill can come.
        try:
            sys.stdout.flush()
        finally:
            mark_tab(False, tab)


def main():
    args = sys.argv[1:]
    flags = {a for a in args if a.startswith("--")}
    args = [a for a in args if a not in flags]
    if flags - {"--fresh", "--no-approval"} or len(args) < 2 or args[0].count("/") != 1 or not all(a.isdigit() for a in args[1:]):
        print("usage: watch-prs.py [--fresh] [--no-approval] OWNER/REPO PR [PR ...]", file=sys.stderr)
        return 2
    repo, numbers = args[0], args[1:]
    owner_pid = session_pid()
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "no-session")
    state = pathlib.Path.home() / ".cache/watch-prs" / f"{session}-{repo.replace('/', '-')}"
    state.parent.mkdir(parents=True, exist_ok=True)
    seen = set(state.read_text(encoding="utf-8").splitlines()) if state.exists() and "--fresh" not in flags else set()

    failures = 0
    while True:
        lines, remaining, errors = [], [], []
        for number in numbers:
            try:
                events, still_open = check_pr(repo, number, seen, "--no-approval" not in flags)
            except (por.GhError, ValueError) as e:
                errors.append(f"{number} LOOKUP_ERROR {e}")
                remaining.append(number)
                continue
            if still_open:
                remaining.append(number)
            lines += new_events(number, events, seen)
        state.write_text("".join(f"{s}\n" for s in sorted(seen)), encoding="utf-8")
        ending = f"REMAINING {' '.join(remaining)}" if remaining else "ALL_CLOSED"
        if lines or not remaining:
            print("\n".join(lines + errors + [ending]))
            return 0
        if errors and (failures == len(RETRY_SECONDS) or any(h in e for h in HOPELESS for e in errors)):
            print("\n".join(errors + [ending]))
            return 3
        pause = RETRY_SECONDS[failures] if errors else INTERVAL_SECONDS
        failures = failures + 1 if errors else 0
        if not wait(pause, owner_pid):
            return 4


if __name__ == "__main__":
    sys.exit(run())
