"""Run: python3 -m unittest discover -s claude/skills/watch-prs/scripts"""
import contextlib
import importlib.util
import io
import json
import pathlib
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("wp", pathlib.Path(__file__).with_name("watch-prs.py"))
wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)

ME = {"login": "me", "type": "User"}
ANN = {"login": "ann", "type": "User"}
BOT = {"login": "bot", "type": "Bot"}


def note(id, user, body, at="", state=None):
    return {"id": id, "user": user, "body": body, "created_at": at, "submitted_at": at, "state": state}


def run(id, name="test", conclusion="success", status="completed", suite=1, app=1):
    return {"id": id, "name": name, "conclusion": conclusion, "status": status, "check_suite": {"id": suite}, "app": {"id": app}, "html_url": "u"}


def workflow(suite, id, event="pull_request"):
    return {"check_suite_id": suite, "workflow_id": id, "event": event}


def status(id, state, context="deploy"):
    return {"id": id, "state": state, "context": context, "target_url": None}


def keys(events):
    return [k for k, _ in events]


class Threads(unittest.TestCase):
    def events(self, *comments, resolved=False):
        return wp.thread_events([(resolved, "a.ts", 5, [c["id"] for c in comments])], list(comments), "me")

    def test_text(self):
        self.assertEqual(self.events(note(1, ANN, "why?")), [("T1", "thread: a.ts:5 (ann) why?")])

    def test_only_what_came_after_the_author(self):
        thread = [note(1, ANN, "why?"), note(2, ME, "because"), note(3, ANN, "??"), note(4, BOT, "still broken"), note(5, ANN, "Thanks!")]
        self.assertEqual(keys(self.events(*thread)), ["T3", "T4"])
        self.assertEqual(self.events(*thread[:2]), [])

    def test_same_text_twice_is_two_events(self):
        self.assertEqual(keys(self.events(note(1, ANN, "ditto"), note(2, ANN, "ditto"))), ["T1", "T2"])

    def test_resolved(self):
        self.assertEqual(self.events(note(1, ANN, "why?"), resolved=True), [])
        self.assertEqual(self.events(note(1, ANN, "why?"), note(2, ME, "x"), note(3, BOT, "ok"), resolved=True), [])
        self.assertEqual(keys(self.events(note(1, ANN, "why?"), note(2, ME, "x"), note(3, ANN, "still"), resolved=True)), ["T3"])


class Conversation(unittest.TestCase):
    def test_people_after_the_author(self):
        comments = [note(1, ANN, "old", "1"), note(2, ME, "reply", "2"), note(3, ANN, "new", "3"), note(4, ANN, "LGTM!", "4")]
        reviews = [note(5, ANN, "body", "5", "COMMENTED"), note(6, ANN, "", "6", "COMMENTED"), note(7, ANN, "nice", "7", "APPROVED")]
        self.assertEqual(wp.conversation_events(comments, reviews, "me", False), [("C3", "comment: (ann) new"), ("R5", "comment: (ann) body")])

    def test_an_empty_review_of_the_author_answers_nothing(self):
        self.assertEqual(keys(wp.conversation_events([note(1, ANN, "q", "1")], [note(2, ME, "", "2", "COMMENTED")], "me", False)), ["C1"])

    def test_a_dismissed_review_still_asks(self):
        reviews = [note(1, ANN, "LGTM, but rename foo", "1", "DISMISSED"), note(2, ANN, "LGTM", "2", "DISMISSED")]
        self.assertEqual(keys(wp.conversation_events([], reviews, "me", False)), ["R1"])

    def summaries(self, *comments, summary_open=True):
        return wp.conversation_events(list(comments), [], "me", summary_open)

    def test_latest_bot_summary_of_each_kind(self):
        old, new = note(1, BOT, "2 findings", "1"), note(2, BOT, "1 findings", "2")
        labels, chatter = note(3, BOT, "1 ask, 0 IMO, 0 nit", "3"), note(4, BOT, "deployed", "4")
        self.assertEqual([t for _, t in self.summaries(old, new, labels, chatter)], ["bot summary: (bot) 1 findings", "bot summary: (bot) 1 ask, 0 IMO, 0 nit"])
        self.assertEqual(self.summaries(old, note(2, BOT, "0 findings", "2")), [])
        self.assertEqual(self.summaries(old, summary_open=False), [])

    def test_an_edited_bot_summary_is_new(self):
        self.assertNotEqual(keys(self.summaries(note(1, BOT, "1 findings", "1"))), keys(self.summaries(note(1, BOT, "3 findings", "1"))))


class Verdicts(unittest.TestCase):
    def test_latest_per_person(self):
        reviews = [note(3, ANN, "", "3", "CHANGES_REQUESTED"), note(1, ANN, "", "1", "APPROVED"), note(4, ANN, "", "4", "COMMENTED"),
                   note(5, BOT, "", "5", "APPROVED"), note(6, {"login": "bob", "type": "User"}, "", "2", "APPROVED"), note(7, ANN, "", None, "PENDING")]
        self.assertEqual(sorted(wp.verdict_events(wp.verdicts(reviews))), [("V3", "changes requested by ann"), ("V6", "approved by bob")])

    def test_dismissed_is_quiet(self):
        reviews = [note(1, ANN, "", "1", "APPROVED"), note(2, ANN, "", "2", "DISMISSED")]
        self.assertEqual(wp.verdict_events(wp.verdicts(reviews)), [])


class Ci(unittest.TestCase):
    def test_newest_run_per_workflow_app_and_name(self):
        workflows = [workflow(1, 10), workflow(2, 10), workflow(3, 11)]
        runs = [run(2, suite=2), run(1, conclusion="failure"), run(3, suite=3), run(4, "other"),
                run(5, suite=8, app=2), run(6, suite=9, app=2), run(7, suite=9, app=3)]
        self.assertEqual(sorted(r["id"] for r in wp.latest_runs(runs, workflows)), [2, 3, 4, 6, 7])
        self.assertEqual(len(wp.latest_runs([{**run(1), "check_suite": None, "app": None}], [])), 1)

    def test_push_and_pull_request_runs_are_both_kept(self):
        got = wp.latest_runs([run(1, conclusion="failure"), run(2, suite=2)], [workflow(1, 10, "push"), workflow(2, 10)])
        self.assertEqual(sorted(r["id"] for r in got), [1, 2])

    def test_another_pr_event_of_the_workflow_replaces(self):
        got = wp.latest_runs([run(1, conclusion="failure"), run(2, suite=2)], [workflow(1, 10), workflow(2, 10, "pull_request_review")])
        self.assertEqual([r["id"] for r in got], [2])

    def test_a_skipped_run_replaces_nothing(self):
        for real in (run(1, conclusion="failure"), run(1, conclusion=None, status="in_progress")):
            self.assertEqual(wp.latest_runs([real, run(2, conclusion="skipped")], []), [real])

    def test_workflow_runs_reads_every_page(self):
        with mock.patch.object(wp, "get", side_effect=[{"workflow_runs": [1] * 100}, {"workflow_runs": [2]}]) as get:
            self.assertEqual(len(wp.workflow_runs("o/r", "abc")), 101)
        self.assertEqual([c.args[0] for c in get.call_args_list], [f"repos/o/r/actions/runs?head_sha=abc&per_page=100&page={p}" for p in (1, 2)])

    def test_failures(self):
        runs = [run(1, conclusion=c) for c in ("success", "skipped", "cancelled", None)] + [run(9, "bad", "failure")]
        statuses = [status(1, "success"), status(2, "failure"), status(3, "error"), status(4, "pending")]
        self.assertEqual(wp.ci_events(runs, statuses), [("F9", "ci failed: bad u"), ("S2", "ci failed: deploy"), ("S3", "ci failed: deploy")])


class Mergeable(unittest.TestCase):
    def ok(self, state="clean", verdicts=("APPROVED",), runs=(run(1),), statuses=(status(1, "success"),), need_approval=True):
        latest = {str(i): {"state": v} for i, v in enumerate(verdicts)}
        return wp.looks_mergeable({"mergeable_state": state}, latest, runs, statuses, need_approval)

    def test_each_condition(self):
        for state in ("clean", "has_hooks", "behind"):
            self.assertTrue(self.ok(state))
        self.assertFalse(self.ok("blocked"))
        self.assertFalse(self.ok(verdicts=()))
        self.assertTrue(self.ok(verdicts=(), need_approval=False))
        self.assertFalse(self.ok(verdicts=("APPROVED", "CHANGES_REQUESTED")))
        self.assertFalse(self.ok(runs=[run(1, status="queued")]))
        # A failed check whose rerun was skipped on purpose: GitHub calls the PR clean.
        self.assertTrue(self.ok(runs=[run(1, conclusion="failure")]))
        self.assertTrue(self.ok("has_hooks", runs=[run(1, conclusion="failure")]))
        self.assertFalse(self.ok("behind", runs=[run(1, conclusion="failure")]))
        self.assertFalse(self.ok("behind", statuses=[status(1, "failure")]))
        self.assertFalse(self.ok(statuses=[status(1, "pending")]))


class CheckPr(unittest.TestCase):
    def check(self, seen, reviews=(), items=(), comments=(), runs=(run(1),), statuses=(), workflows=(), need_approval=True, **pull):
        pull = {"state": "open", "merged": False, "draft": False, "mergeable": True, "mergeable_state": "clean", "user": ME,
                "head": {"sha": "abcdef1234"}, "base": {"ref": "main"}, **pull}
        pages = {"repos/o/r/pulls/7/reviews": reviews, "repos/o/r/issues/7/comments": comments,
                 "repos/o/r/commits/abcdef1234/check-runs": runs, "repos/o/r/pulls/7/comments": []}
        with mock.patch.object(wp, "read_pull", return_value=pull), mock.patch.object(wp, "get", return_value={"statuses": list(statuses), "workflow_runs": list(workflows)}), \
                mock.patch.object(wp.por, "gh_pages", side_effect=lambda p: list(pages[p])), \
                mock.patch.object(wp.por, "open_items", return_value=("url", list(items))), \
                mock.patch.object(wp.por, "review_threads", return_value=[]):
            return wp.check_pr("o/r", "7", seen, need_approval)

    def test_closed(self):
        self.assertEqual(self.check(set(), state="closed", merged=True), ([("merged", "merged")], False))
        self.assertEqual(self.check(set(), state="closed"), ([("closed", "closed")], False))

    def test_each_time_it_leaves_draft(self):
        seen = {"7 ready"}
        self.assertEqual(self.check(seen, draft=True, mergeable=False), ([], True))
        self.assertEqual(seen, {"7 draft"})
        self.assertEqual(self.check(seen), ([("ready", "ready")], True))
        self.assertEqual(self.check(set()), ([], True))

    def test_conflict_is_forgotten_only_once_it_clears(self):
        seen = {"7 Xabcdef1:main"}
        self.assertEqual(self.check(seen, mergeable=False), ([("Xabcdef1:main", "conflict with main")], True))
        self.check(seen, mergeable=None)
        self.assertEqual(seen, {"7 Xabcdef1:main"})
        self.check(seen)
        self.assertEqual(seen, set())

    def mergeable_key(self, **kwargs):
        got = [k for k, what in self.check(set(), [note(1, ANN, "", "1", "APPROVED")], **kwargs)[0] if what == "looks mergeable"]
        self.assertEqual(len(got), 1)
        return got[0]

    def test_mergeable_is_told_again_when_the_situation_changes(self):
        plain = self.mergeable_key()
        self.assertEqual(plain, self.mergeable_key(mergeable_state="behind"))
        self.assertNotEqual(plain, self.mergeable_key(comments=[note(2, ANN, "wait", "2")]))
        self.assertNotEqual(plain, self.mergeable_key(runs=[run(1), run(2, "slow")]))
        self.assertEqual(plain, self.mergeable_key(runs=[run(7), run(8, "labeled", "skipped")]))
        self.assertNotEqual(plain, self.mergeable_key(runs=[run(1, conclusion="cancelled")]))
        self.assertEqual(self.mergeable_key(statuses=[status(5, "success")]), self.mergeable_key(statuses=[status(6, "success")]))
        self.assertNotEqual(plain, self.mergeable_key(statuses=[status(5, "success")]))

    def test_mergeable_is_told_again_after_a_comment_is_answered(self):
        seen, approved, told = set(), [note(1, ANN, "", "1", "APPROVED")], []
        for comments in ([], [], [note(2, ANN, "wait", "2")], [note(2, ANN, "wait", "2"), note(3, ME, "answer", "3")], []):
            told.append("7 looks mergeable" in wp.new_events("7", self.check(seen, approved, comments=comments)[0], seen))
        self.assertEqual(told, [True, False, True, True, False])

    def test_mergeable_is_told_again_after_ci_turns_green(self):
        seen, approved, told = {"77 Mx"}, [note(1, ANN, "", "1", "APPROVED")], []
        steps = [("success", "clean"), ("failure", "unstable"), ("success", "clean"), ("failure", "behind"), ("success", "behind"),
                 ("failure", "unknown"), ("success", "clean"), ("success", "blocked"), ("success", "clean")]
        for id, (conclusion, state) in enumerate(steps):
            events = self.check(seen, approved, runs=[run(id, conclusion=conclusion)], mergeable_state=state)[0]
            told.append("7 looks mergeable" in wp.new_events("7", events, seen))
        self.assertEqual(told, [True, False, True, False, True, False, True, False, False])
        self.assertIn("77 Mx", seen)

    def test_a_check_run_updated_in_place(self):
        seen, approved, told = {"77 F1"}, [note(1, ANN, "", "1", "APPROVED")], []
        for conclusion, state in (("failure", "unstable"), ("success", "clean"), ("failure", "unstable"), ("success", "clean")):
            events = self.check(seen, approved, runs=[run(1, conclusion=conclusion)], mergeable_state=state)[0]
            told += [line for line in wp.new_events("7", events, seen) if "approved" not in line]
        self.assertEqual(told, ["7 ci failed: test u", "7 looks mergeable"] * 2)
        self.assertIn("77 F1", seen)

    def test_a_status_that_fails_while_the_pr_reads_as_clean(self):
        seen, approved, told = set(), [note(1, ANN, "", "1", "APPROVED")], []
        for id, state, pr_state in ((1, "success", "clean"), (2, "failure", "clean"), (2, "failure", "unstable"), (3, "success", "clean")):
            events = self.check(seen, approved, statuses=[status(id, state)], mergeable_state=pr_state)[0]
            told.append("7 looks mergeable" in wp.new_events("7", events, seen))
        self.assertEqual(told, [True, True, False, True])

    def test_a_state_that_is_briefly_unknown_is_not_news(self):
        seen, approved, told = set(), [note(1, ANN, "", "1", "APPROVED")], []
        for state in ("clean", "unknown", "clean"):
            events = self.check(seen, approved, runs=[run(1, conclusion="failure")], mergeable_state=state)[0]
            told.append("7 looks mergeable" in wp.new_events("7", events, seen))
        self.assertEqual(told, [True, False, False])

    def test_approval_rule_is_passed_on(self):
        self.assertEqual(self.check(set())[0], [])
        self.assertEqual([w for _, w in self.check(set(), need_approval=False)[0]], ["looks mergeable"])

    def test_failure_and_verdict_are_reported(self):
        got = self.check(set(), [note(1, ANN, "", "1", "CHANGES_REQUESTED")], runs=[run(4, conclusion="failure")])[0]
        self.assertEqual(keys(got), ["F4", "V1"])

    def test_a_replaced_failure_is_quiet(self):
        runs = [run(1, conclusion="failure"), run(2, suite=2)]
        self.assertEqual(self.check(set(), runs=runs, workflows=[workflow(1, 10), workflow(2, 10)])[0], [])

    def test_bot_summary_needs_an_open_item(self):
        summary = [note(2, BOT, "1 findings", "2")]
        self.assertEqual(self.check(set(), comments=summary, items=["inline a.ts:1 (bot) x"])[0], [])
        self.assertEqual(len(self.check(set(), comments=summary, items=["bot summary (bot) reports 1"])[0]), 1)

    def test_each_pr_gets_its_own_time_limit(self):
        with mock.patch.object(wp.por, "STARTED", 0):
            self.check(set())
            self.assertGreater(wp.por.STARTED, 0)


class ReadPull(unittest.TestCase):
    def test_waits_for_mergeable(self):
        def pulls(*values):
            return [{"state": "open", "draft": False, "mergeable": v} for v in values]
        with mock.patch.object(wp.time, "sleep"), mock.patch.object(wp, "get", side_effect=pulls(None, None, False)):
            self.assertIs(wp.read_pull("o/r", "7")["mergeable"], False)
        with mock.patch.object(wp.time, "sleep"), mock.patch.object(wp, "get", side_effect=pulls(*[None] * 4)) as get:
            self.assertIsNone(wp.read_pull("o/r", "7")["mergeable"])
            self.assertEqual(get.call_count, 4)


class Main(unittest.TestCase):
    def main(self, checks, *args, waits=True, home=None):
        """(exit code, printed lines, the pauses)."""
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(wp.pathlib.Path, "home", return_value=pathlib.Path(home or tmp)), \
                mock.patch.dict(wp.os.environ, {"CLAUDE_CODE_SESSION_ID": "s"}), mock.patch.object(wp, "session_pid", return_value=42), \
                mock.patch.object(wp, "check_pr", side_effect=checks) as self.check_pr, mock.patch.object(wp, "wait", return_value=waits) as wait, \
                mock.patch.object(sys, "argv", ["x", *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = wp.main()
        self.assertTrue(all(c.args[1] == 42 for c in wait.call_args_list))
        return code, out.getvalue().splitlines(), [c.args[0] for c in wait.call_args_list]

    def test_waits_until_something_new(self):
        quiet, event = ([], True), ([("V1", "approved by ann")], True)
        self.assertEqual(self.main([quiet, quiet, event, quiet], "o/r", "7", "8"), (0, ["7 approved by ann", "REMAINING 7 8"], [1800]))

    def test_all_closed(self):
        self.assertEqual(self.main([([("merged", "merged")], False)], "o/r", "7"), (0, ["7 merged", "ALL_CLOSED"], []))

    def test_printed_once_unless_fresh(self):
        event = ([("V1", "approved by ann")], True)
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.main([event], "o/r", "7", home=home)[0], 0)
            self.assertEqual(self.main([event], "o/r", "7", home=home, waits=False), (4, [], [1800]))
            self.assertEqual(self.main([event], "--fresh", "o/r", "7", home=home)[1], ["7 approved by ann", "REMAINING 7"])

    def test_retries_then_gives_up(self):
        boom = wp.por.GhError("HTTP 502")
        self.assertEqual(self.main([boom] * 4, "o/r", "7"), (3, ["7 LOOKUP_ERROR HTTP 502", "REMAINING 7"], [60, 300, 1800]))
        self.assertEqual(self.main([boom, ([], True), boom, ([("a", "b")], True)], "o/r", "7")[2], [60, 1800, 60])

    def test_login_problem_is_told_at_once(self):
        self.assertEqual(self.main([wp.por.GhError("gh api: HTTP 401")], "o/r", "7")[::2], (3, []))

    def test_an_error_is_told_with_the_events(self):
        got = self.main([wp.por.GhError("x"), ([("a", "b")], True)], "o/r", "7", "8")
        self.assertEqual(got, (0, ["8 b", "7 LOOKUP_ERROR x", "REMAINING 7 8"], []))

    def test_approval_flag(self):
        for args, need in ((["o/r", "7"], True), (["--no-approval", "o/r", "7"], False)):
            self.main([([("a", "b")], True)], *args)
            self.assertEqual(self.check_pr.call_args.args[3], need)

    def test_bad_arguments(self):
        for args in (["--typo", "o/r", "7"], ["o/r"], ["r", "7"], ["o/r", "x"], []):
            self.assertEqual(self.main([], *args)[0], 2)


class Tab(unittest.TestCase):
    def mark(self, on, label, env=None):
        """The rename call, or None."""
        def rex(*args):
            return {"whoami": json.dumps({"window_id": "w1"}), "inspect": json.dumps({"label": label}), "rename": ""}[args[args[0] == "window"]]
        with mock.patch.dict(wp.os.environ, {"REX_BLOCK": "b"} if env is None else env, clear=True), mock.patch.object(wp, "rex", side_effect=rex) as calls:
            self.assertEqual(wp.mark_tab(on), "w1")
        self.assertIn(calls.call_count, (0, 2, 3))
        if calls.call_count:
            self.assertEqual([c.args for c in calls.call_args_list[:2]], [("whoami", "--json"), ("window", "inspect", "w1", "--json")])
        return calls.call_args.args if calls.call_count == 3 else None

    def test_only_the_mark_changes(self):
        self.assertEqual(self.mark(True, "badge"), ("window", "rename", "w1", "👀 badge"))
        self.assertEqual(self.mark(False, "👀 badge"), ("window", "rename", "w1", "badge"))
        self.assertIsNone(self.mark(True, "👀 badge"))
        self.assertIsNone(self.mark(False, "badge"))

    def test_outside_rex(self):
        with mock.patch.object(wp, "rex") as rex, mock.patch.dict(wp.os.environ, {}, clear=True):
            self.assertIsNone(wp.mark_tab(True))
        rex.assert_not_called()

    def test_a_rex_failure_does_not_stop_the_watch(self):
        for error in (FileNotFoundError(), subprocess.CalledProcessError(1, "rex"), subprocess.TimeoutExpired("rex", 5), lambda *_: "[]",
                      ['{"window_id": "w1"}', '{"label": null}']):
            with mock.patch.dict(wp.os.environ, {"REX_BLOCK": "b"}), mock.patch.object(wp, "rex", side_effect=error):
                wp.mark_tab(True)

    def test_the_marked_tab_is_unmarked_after_the_pane_moved(self):
        with mock.patch.dict(wp.os.environ, {"REX_BLOCK": "b"}), mock.patch.object(wp, "rex", return_value='{"label": "👀 a"}') as rex:
            self.assertEqual(wp.mark_tab(False, "w1"), "w1")
        self.assertEqual([c.args for c in rex.call_args_list], [("window", "inspect", "w1", "--json"), ("window", "rename", "w1", "a")])

    def test_the_command(self):
        with mock.patch.object(wp.subprocess, "run") as run:
            self.assertIs(wp.rex("whoami", "--json"), run.return_value.stdout)
        run.assert_called_once_with(["rex", "whoami", "--json"], capture_output=True, text=True, timeout=5, check=True)

    def marks(self, main, flush=None):
        order = mock.Mock()
        order.mark.return_value = "w1"
        order.stdout.flush.side_effect = flush
        with mock.patch.object(wp, "mark_tab", order.mark), mock.patch.object(wp.sys, "stdout", order.stdout), mock.patch.object(wp, "main", side_effect=main):
            old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGHUP)}
            try:
                result = wp.run()
            except SystemExit as e:
                result = f"exit {e.code}"
            finally:
                for s, handler in old.items():
                    signal.signal(s, handler)
                self.assertEqual(order.mock_calls, [mock.call.mark(True), mock.call.stdout.flush(), mock.call.mark(False, "w1")])
        return result

    def test_the_mark_goes_when_the_output_cannot_be_written(self):
        with self.assertRaises(BrokenPipeError):
            self.marks([0], flush=BrokenPipeError())

    def test_the_mark_goes_however_the_watch_ends(self):
        self.assertEqual(self.marks([3]), 3)
        self.assertEqual(self.marks(lambda: signal.raise_signal(signal.SIGTERM)), "exit 143")
        self.assertEqual(self.marks(lambda: signal.raise_signal(signal.SIGHUP)), "exit 129")


class Wait(unittest.TestCase):
    def test_ends_with_the_session(self):
        with mock.patch.object(wp.time, "sleep"), mock.patch.object(wp, "alive", return_value=False):
            self.assertFalse(wp.wait(60, 1))
        with mock.patch.object(wp.time, "sleep"), mock.patch.object(wp, "alive", return_value=True), mock.patch.object(wp.time, "time", side_effect=[0, 0, 59, 60]):
            self.assertTrue(wp.wait(60, 1))


if __name__ == "__main__":
    unittest.main()
