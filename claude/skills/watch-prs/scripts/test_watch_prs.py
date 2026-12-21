"""Run: python3 -m unittest discover -s claude/skills/watch-prs/scripts"""
import importlib.util
import pathlib
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("wp", pathlib.Path(__file__).with_name("watch-prs.py"))
wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)

ME = {"login": "me", "type": "User"}
ANN = {"login": "ann", "type": "User"}
BOT = {"login": "bot", "type": "Bot"}


def comment(id, user, body, reply_to=None):
    return {"id": id, "user": user, "body": body, "path": "a.ts", "in_reply_to_id": reply_to}


class OpenFeedback(unittest.TestCase):
    def test_no_items(self):
        self.assertEqual(wp.open_feedback("https://x/pull/1: no open review feedback\n"), [])

    def test_same_key_when_only_the_line_or_answered_count_moves(self):
        out = "u: 2 open\n  - inline a.ts:{} (ann) why?\n  - bot summary (bot) reports 3 finding(s) in all, {} answered inline: x\n"
        first, second = wp.open_feedback(out.format(5, 0)), wp.open_feedback(out.format("None", 2))
        self.assertEqual([k for k, _ in first], [k for k, _ in second])
        self.assertEqual(first[0][1], "open: inline a.ts:5 (ann) why?")

    def test_other_text_or_file_is_another_key(self):
        out = "u\n  - inline a.ts:5 (ann) why?\n  - inline a.ts:5 (ann) how?\n  - inline b.ts:5 (ann) why?\n"
        self.assertEqual(len({k for k, _ in wp.open_feedback(out)}), 3)


class AnsweredAgain(unittest.TestCase):
    def test_person_has_the_last_word(self):
        thread = [comment(1, ANN, "why?"), comment(2, ME, "because", 1), comment(3, ANN, "not sure", 1)]
        self.assertEqual(wp.answered_again(thread, "me"), [("T3", "reply: ann on a.ts: not sure")])

    def test_quiet_when_nothing_is_asked(self):
        for name, thread in {
            "author last": [comment(1, ANN, "why?"), comment(2, ME, "because", 1)],
            "never answered": [comment(1, ANN, "why?"), comment(2, ANN, "hello?", 1)],
            "bot last": [comment(1, ME, "note"), comment(2, BOT, "ok", 1)],
            "thanks": [comment(1, ANN, "why?"), comment(2, ME, "because", 1), comment(3, ANN, "Thanks! 🙏", 1)],
        }.items():
            with self.subTest(name):
                self.assertEqual(wp.answered_again(thread, "me"), [])


class Others(unittest.TestCase):
    def test_only_approvals(self):
        reviews = [{"id": 1, "user": ANN, "state": "APPROVED"}, {"id": 2, "user": ANN, "state": "DISMISSED"}]
        self.assertEqual(wp.approvals(reviews), [("A1", "approved by ann")])

    def test_only_failed_checks(self):
        runs = [{"name": "t", "conclusion": c} for c in ("success", "skipped", "cancelled", None)]
        self.assertEqual(wp.ci_failures(runs + [{"name": "bad", "conclusion": "failure"}], "abcdef1234"), [("Fabcdef1:bad", "ci failed: bad")])

    def test_an_event_is_printed_once(self):
        seen = set()
        self.assertEqual(wp.new_events("7", [("A1", "approved by ann")], seen), ["7 approved by ann"])
        self.assertEqual(wp.new_events("7", [("A1", "approved by ann")], seen), [])
        self.assertEqual(wp.new_events("8", [("A1", "approved by ann")], seen), ["8 approved by ann"])


class CheckPr(unittest.TestCase):
    def check(self, seen, **pull):
        pull = {"state": "open", "merged": False, "draft": False, "mergeable": True, "user": ME,
                "head": {"sha": "abcdef1234"}, "base": {"ref": "main"}, **pull}
        with mock.patch.object(wp, "gh", return_value=pull), mock.patch.object(wp, "gh_pages", return_value=[]), \
                mock.patch.object(wp, "run", return_value=""):
            return wp.check_pr("o/r", "7", seen)

    def test_closed(self):
        self.assertEqual(self.check(set(), state="closed", merged=True), ([("merged", "merged")], False))
        self.assertEqual(self.check(set(), state="closed"), ([("closed", "closed")], False))

    def test_draft_is_quiet_and_then_ready(self):
        seen = set()
        self.assertEqual(self.check(seen, draft=True, mergeable=False), ([], True))
        self.assertEqual(self.check(seen), ([("ready", "ready")], True))
        self.assertEqual(self.check(set()), ([], True))

    def test_conflict_only_when_github_says_so(self):
        self.assertEqual(self.check(set(), mergeable=False), ([("Xabcdef1", "conflict with main")], True))
        self.assertEqual(self.check(set(), mergeable=None), ([], True))


if __name__ == "__main__":
    unittest.main()
