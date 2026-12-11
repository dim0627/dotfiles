"""Run: python3 -m unittest discover -s claude/skills/create-pr/scripts"""
import importlib.util
import json
import pathlib
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location("por", pathlib.Path(__file__).with_name("pr-open-reviews.py"))
por = importlib.util.module_from_spec(spec)
spec.loader.exec_module(por)


def fake_gh(routes):
    """gh() stand-in: the first route whose key starts the joined args answers; an Exception value is raised."""
    calls = []

    def run(args):
        joined = " ".join(args)
        calls.append(joined)
        for key, value in routes.items():
            if joined.startswith(key):
                if isinstance(value, Exception):
                    raise value
                return json.dumps(value)
        raise AssertionError("unexpected gh call: " + joined)

    return run, calls


def user(name, bot=False):
    return {"login": name, "type": "Bot" if bot else "User"}


class FindingCount(unittest.TestCase):
    def test_label_counts_after_the_label(self):
        self.assertEqual(por.finding_count("ask: 1, IMO: 2, nits: 3"), ("labels", 6))

    def test_label_counts_before_the_label(self):
        self.assertEqual(por.finding_count("2 `ask:`, 0 `IMO:`, 1 `nits:`"), ("labels", 3))

    def test_findings(self):
        self.assertEqual(por.finding_count("Security review: 4 findings"), ("findings", 4))

    def test_no_count(self):
        self.assertIsNone(por.finding_count("LGTM"))


class GhPages(unittest.TestCase):
    def test_reads_until_a_short_page(self):
        pages = {1: list(range(100)), 2: [100]}
        with mock.patch.object(por, "gh", side_effect=lambda a: json.dumps(pages[int(a[1].rsplit("=", 1)[1])])):
            self.assertEqual(por.gh_pages("repos/o/r/x"), list(range(101)))

    def test_stops_on_a_page_of_99(self):
        with mock.patch.object(por, "gh", return_value=json.dumps(list(range(99)))) as g:
            self.assertEqual(len(por.gh_pages("repos/o/r/x")), 99)
        self.assertEqual(g.call_count, 1)

    def test_unwraps_check_runs(self):
        with mock.patch.object(por, "gh", return_value=json.dumps({"check_runs": [{"name": "a"}]})):
            self.assertEqual(por.gh_pages("repos/o/r/commits/s/check-runs"), [{"name": "a"}])


class ReviewChecks(unittest.TestCase):
    def test_latest_run_per_name_and_status_states(self):
        run, _ = fake_gh({
            "api repos/o/r/pulls/1": {"head": {"sha": "s"}},
            "api repos/o/r/commits/s/check-runs": {"check_runs": [
                {"name": "review", "status": "completed", "conclusion": "success", "started_at": "2026-01-01T00:00:00Z"},
                {"name": "review", "status": "in_progress", "conclusion": None, "started_at": "2026-01-01T00:05:00Z"},
                {"name": "lint", "status": "completed", "conclusion": "skipped", "started_at": "2026-01-01T00:01:00Z"},
                {"name": "lint", "app": {"slug": "other"}, "status": "completed", "conclusion": "failure", "started_at": "2026-01-01T00:00:30Z"},
            ]},
            "api repos/o/r/commits/s/status": {"statuses": [
                {"context": "coderabbit", "state": "pending", "created_at": "2026-01-01T00:02:00Z"},
                {"context": "ci", "state": "success", "created_at": "2026-01-01T00:03:00Z"},
            ]},
        })
        with mock.patch.object(por, "gh", side_effect=run):
            got = sorted(por.review_checks("o/r", 1))
        self.assertEqual(got, [
            ("ci", "DONE", "2026-01-01T00:03:00Z"),
            ("coderabbit", "PENDING", "2026-01-01T00:02:00Z"),
            ("lint", "DONE", "2026-01-01T00:00:30Z"),
            ("lint", "SKIPPED", "2026-01-01T00:01:00Z"),
            ("review", "PENDING", "2026-01-01T00:05:00Z"),
        ])


class ReviewThreads(unittest.TestCase):
    def test_falls_back_to_graphql_on_404(self):
        run, calls = fake_gh({
            "api repos/o/r/pulls/1/ccr": por.GhError("gh api repos/o/r/pulls/1/ccr/review_threads: HTTP 404: Not Found"),
            "api graphql": {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [
                {"isResolved": True, "path": "a.py", "line": 3, "comments": {"nodes": [{"databaseId": 7}]}},
            ]}}}}},
        })
        with mock.patch.object(por, "gh", side_effect=run):
            self.assertEqual(por.review_threads("o/r", 1), [(True, "a.py", 3, [7])])
        self.assertTrue(calls[1].startswith("api graphql"))

    def test_other_errors_are_raised(self):
        run, _ = fake_gh({"api repos/o/r/pulls/1/ccr": por.GhError("HTTP 502: Bad Gateway")})
        with mock.patch.object(por, "gh", side_effect=run), self.assertRaises(por.GhError):
            por.review_threads("o/r", 1)


def pr_routes(threads, inline, issue_comments, reviews):
    return {
        "api repos/o/r/pulls/1/ccr/review_threads": threads,
        "api repos/o/r/pulls/1/comments": inline,
        "api repos/o/r/pulls/1/reviews": reviews,
        "api repos/o/r/issues/1/comments": issue_comments,
        "api repos/o/r/pulls/1": {"user": user("me"), "html_url": "https://github.com/o/r/pull/1"},
    }


class OpenItems(unittest.TestCase):
    def items(self, **kw):
        routes = pr_routes(kw.get("threads", []), kw.get("inline", []), kw.get("issue_comments", []), kw.get("reviews", []))
        run, _ = fake_gh(routes)
        with mock.patch.object(por, "gh", side_effect=run):
            return por.open_items("o/r", 1)[1]

    def test_unanswered_thread_is_open_and_answered_or_resolved_are_not(self):
        inline = [
            {"id": 1, "user": user("rev"), "body": "fix this"},
            {"id": 2, "user": user("rev"), "body": "and this"},
            {"id": 3, "user": user("me"), "body": "done"},
            {"id": 4, "user": user("rev"), "body": "nit"},
        ]
        threads = [
            {"resolved": False, "path": "a.py", "line": 1, "comment_ids": [1]},
            {"resolved": False, "path": "b.py", "line": 2, "comment_ids": [2, 3]},
            {"resolved": True, "path": "c.py", "line": 3, "comment_ids": [4]},
        ]
        self.assertEqual(self.items(threads=threads, inline=inline), ["inline a.py:1 (rev) fix this"])

    def test_person_comment_is_open_until_the_author_comments_after_it(self):
        comments = [{"user": user("rev"), "body": "why?", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(self.items(issue_comments=comments), ["comment (rev) why?"])
        comments.append({"user": user("me"), "body": "because", "created_at": "2026-01-01T00:00:02Z"})
        self.assertEqual(self.items(issue_comments=comments), [])

    def test_deleted_user_does_not_crash(self):
        comments = [{"user": None, "body": "old", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(self.items(issue_comments=comments), [])

    def test_approval_and_pending_reviews_ask_nothing(self):
        reviews = [
            {"user": user("rev"), "state": "APPROVED", "body": "LGTM", "submitted_at": "2026-01-01T00:00:01Z"},
            {"user": user("me"), "state": "PENDING", "body": "draft", "submitted_at": None},
            {"user": user("rev2"), "state": "CHANGES_REQUESTED", "body": "please fix", "submitted_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(reviews=reviews), ["comment (rev2) please fix"])

    def test_security_summary_does_not_hide_the_code_review_summary(self):
        bot = user("github-actions[bot]", bot=True)
        comments = [
            {"user": bot, "body": "1 `ask:`, 0 `IMO:`, 1 `nits:`", "created_at": "2026-01-01T00:00:01Z"},
            {"user": bot, "body": "Security review: 0 findings", "created_at": "2026-01-01T00:00:02Z"},
        ]
        got = self.items(issue_comments=comments)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("bot summary (github-actions[bot]) reports 2 finding(s), 0 answered inline"))

    def test_bot_summary_counted_against_answered_threads(self):
        bot = user("rabbit[bot]", bot=True)
        inline = [{"id": 1, "user": bot, "body": "x"}, {"id": 2, "user": user("me"), "body": "fixed"}]
        threads = [{"resolved": False, "path": "a.py", "line": 1, "comment_ids": [1, 2]}]
        one = [{"user": bot, "body": "Found 1 findings", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(self.items(threads=threads, inline=inline, issue_comments=one), [])
        two = [{"user": bot, "body": "Found 2 findings", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(len(self.items(threads=threads, inline=inline, issue_comments=two)), 1)


class ResolvePr(unittest.TestCase):
    def test_url(self):
        self.assertEqual(por.resolve_pr("https://github.com/o/r/pull/12", None), ("o/r", 12))

    def test_number_with_repo(self):
        self.assertEqual(por.resolve_pr("7", "o/r"), ("o/r", 7))

    def test_not_on_a_branch(self):
        done = mock.Mock(stdout="\n")
        with mock.patch.object(por.subprocess, "run", return_value=done), self.assertRaises(RuntimeError):
            por.resolve_pr(None, "o/r")

    def test_branch_lookup_uses_owner_and_branch(self):
        done = mock.Mock(stdout="feat\n")
        with mock.patch.object(por.subprocess, "run", return_value=done), \
                mock.patch.object(por, "gh", return_value=json.dumps([{"number": 5}])) as g:
            self.assertEqual(por.resolve_pr(None, "o/r"), ("o/r", 5))
        self.assertEqual(g.call_args[0][0], ["api", "repos/o/r/pulls?head=o:feat&state=all"])


class Gh(unittest.TestCase):
    def test_error_carries_stderr(self):
        err = por.subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404: Not Found\n")
        with mock.patch.object(por.subprocess, "run", side_effect=err), self.assertRaises(por.GhError) as e:
            por.gh(["api", "repos/o/r"])
        self.assertIn("HTTP 404: Not Found", str(e.exception))

    def test_refuses_after_the_deadline(self):
        with mock.patch.object(por, "STARTED", 0), mock.patch.object(por.subprocess, "run") as r, self.assertRaises(por.GhError):
            por.gh(["api", "repos/o/r"])
        r.assert_not_called()


if __name__ == "__main__":
    unittest.main()
