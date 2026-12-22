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
        if len(calls) > 50:
            raise AssertionError("too many gh calls")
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

    def test_singular_nit(self):
        self.assertEqual(por.finding_count("Findings: 0 ask, 0 IMO, 1 nit."), ("labels", 1))
        self.assertEqual(por.finding_count("ask: 0, IMO: 0, nit: 1"), ("labels", 1))

    def test_findings(self):
        self.assertEqual(por.finding_count("Security review: 4 findings"), ("findings", 4))

    def test_no_count(self):
        self.assertIsNone(por.finding_count("LGTM"))


class GhPages(unittest.TestCase):
    def test_reads_until_a_short_page(self):
        pages = {"repos/o/r/x?per_page=100&page=1": list(range(100)), "repos/o/r/x?per_page=100&page=2": [100]}
        with mock.patch.object(por, "gh", side_effect=lambda a: json.dumps(pages[a[1]])) as g:
            self.assertEqual(por.gh_pages("repos/o/r/x"), list(range(101)))
        self.assertEqual([c[0][0][1] for c in g.call_args_list], list(pages))

    def test_stops_on_a_page_of_99(self):
        with mock.patch.object(por, "gh", return_value=json.dumps(list(range(99)))) as g:
            self.assertEqual(len(por.gh_pages("repos/o/r/x")), 99)
        self.assertEqual(g.call_count, 1)

    def test_unwraps_check_runs(self):
        with mock.patch.object(por, "gh", return_value=json.dumps({"check_runs": [{"name": "a"}]})):
            self.assertEqual(por.gh_pages("repos/o/r/commits/s/check-runs"), [{"name": "a"}])


class ReviewChecks(unittest.TestCase):
    def test_latest_run_per_app_and_name_and_status_states(self):
        run, _ = fake_gh({
            "api repos/o/r/pulls/1": {"head": {"sha": "s"}},
            "api repos/o/r/commits/s/check-runs": {"check_runs": [
                {"name": "review", "status": "completed", "conclusion": "success", "started_at": "2026-01-01T00:00:00Z"},
                {"name": "review", "status": "in_progress", "conclusion": None, "started_at": "2026-01-01T00:05:00Z"},
                {"name": "lint", "status": "completed", "conclusion": "skipped", "started_at": "2026-01-01T00:01:00Z"},
                {"name": "lint", "app": {"slug": "other"}, "status": "completed", "conclusion": "failure", "started_at": "2026-01-01T00:00:30Z"},
                {"name": "CodeRabbit", "app": {"slug": "coderabbitai"}, "status": "completed", "conclusion": "neutral", "started_at": "2026-01-01T00:04:00Z"},
            ]},
            "api repos/o/r/commits/s/status": {"statuses": [
                {"context": "coderabbit", "state": "pending", "created_at": "2026-01-01T00:02:00Z"},
                {"context": "ci", "state": "success", "created_at": "2026-01-01T00:03:00Z"},
            ]},
        })
        with mock.patch.object(por, "gh", side_effect=run):
            got = sorted(por.review_checks("o/r", 1))
        self.assertEqual(got, [
            ("CodeRabbit", "SKIPPED", "2026-01-01T00:04:00Z", "coderabbitai"),
            ("ci", "DONE", "2026-01-01T00:03:00Z", None),
            ("coderabbit", "PENDING", "2026-01-01T00:02:00Z", None),
            ("lint", "DONE", "2026-01-01T00:00:30Z", "other"),
            ("lint", "SKIPPED", "2026-01-01T00:01:00Z", None),
            ("review", "PENDING", "2026-01-01T00:05:00Z", None),
        ])


class ReviewThreads(unittest.TestCase):
    def test_falls_back_to_graphql_on_404(self):
        run, calls = fake_gh({
            "api repos/o/r/pulls/1/ccr": por.GhError("gh api ...: HTTP 404: Not Found", "gh: Not Found (HTTP 404)"),
            "api graphql": {"data": {"repository": {"pullRequest": {"reviewThreads": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                {"isResolved": True, "path": "a.py", "line": 3, "comments": {"nodes": [{"databaseId": 7}]}},
            ]}}}}},
        })
        with mock.patch.object(por, "gh", side_effect=run):
            self.assertEqual(por.review_threads("o/r", 1), [(True, "a.py", 3, [7])])
        self.assertTrue(calls[1].startswith("api graphql"))

    def test_graphql_reads_every_page_of_threads(self):
        pages = {None: (True, 7, "c1"), "c1": (True, 8, "c2"), "c2": (False, 9, "c3")}
        calls = []

        def run(args):
            joined = " ".join(args)
            calls.append(args)
            if len(calls) > 6:
                raise AssertionError("did not stop paging")
            if joined.startswith("api repos/o/r/pulls/1/ccr"):
                raise por.GhError("gh api ...: HTTP 404", "gh: Not Found (HTTP 404)")
            cursor = next((a.split("=", 1)[1] for a in args if a.startswith("after=")), None)
            has_next, cid, end = pages[cursor]
            return json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
                "pageInfo": {"hasNextPage": has_next, "endCursor": end},
                "nodes": [{"isResolved": False, "path": "a.py", "line": cid, "comments": {"nodes": [{"databaseId": cid}]}}],
            }}}}})

        with mock.patch.object(por, "gh", side_effect=run):
            self.assertEqual(por.review_threads("o/r", 1), [(False, "a.py", n, [n]) for n in (7, 8, 9)])
        graphql = [c for c in calls if c[:2] == ["api", "graphql"]]
        self.assertEqual([[c[i - 1:i + 1] for i, a in enumerate(c) if a.startswith("after=")] for c in graphql], [[], [["-f", "after=c1"]], [["-f", "after=c2"]]])
        query = next(a for a in graphql[0] if a.startswith("query="))
        for part in ("$after: String)", "after: $after", "pageInfo { hasNextPage endCursor }"):
            self.assertIn(part, query)

    def test_other_errors_are_raised(self):
        run, _ = fake_gh({"api repos/o/r/pulls/404/ccr": por.GhError("gh api repos/o/r/pulls/404/ccr/review_threads: HTTP 502", "gh: Bad Gateway (HTTP 502)")})
        with mock.patch.object(por, "gh", side_effect=run), self.assertRaises(por.GhError):
            por.review_threads("o/r", 404)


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

    def test_a_reply_on_a_line_does_not_answer_the_pr_comment(self):
        comments = [{"user": user("rev"), "body": "why?", "created_at": "2026-01-01T00:00:01Z"}]
        reviews = [{"user": user("me"), "state": "COMMENTED", "body": "", "submitted_at": "2026-01-01T00:00:02Z"}]
        self.assertEqual(self.items(issue_comments=comments, reviews=reviews), ["comment (rev) why?"])

    def test_approval_and_pending_reviews_ask_nothing(self):
        reviews = [
            {"user": user("rev"), "state": "APPROVED", "body": "LGTM, but rename x later", "submitted_at": "2026-01-01T00:00:01Z"},
            {"user": user("rev3"), "state": "PENDING", "body": "draft", "submitted_at": "2026-01-01T00:00:01Z"},
            {"user": user("rev2"), "state": "CHANGES_REQUESTED", "body": "please fix", "submitted_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(reviews=reviews), ["comment (rev2) please fix"])

    def test_thanks_or_approval_alone_asks_nothing(self):
        bodies = ["LGTM", "lgtm!", "Looks good to me.", "Looks good", "ty 🙏", "LGTM! thanks!", "ありがとうございます！", ":+1:",
                  "thx", "Thank you, LGTM~", "👍", "🎉", ":pray: :tada:", "LGTM、ありがとう〜", "ありがとうございます。", "\nLGTM",
                  "LGTMです！", "ありがとうございました～", "ありがとう", "LGTM 👍🏻", "LGTM 👍🏿", "👍\ufe0f", "LGTM です！", "LGTM\u3000です！", "ありがとう\x20\x20です", "了解です！", "了解しました、ありがとうございます"]
        reviews = [{"user": user("rev"), "state": "COMMENTED", "body": b, "submitted_at": "2026-01-01T00:00:01Z"} for b in bodies]
        comments = [{"user": user("rev2"), "body": b, "created_at": "2026-01-01T00:00:01Z"} for b in bodies]
        self.assertEqual(self.items(issue_comments=comments, reviews=reviews), [])

    def test_thanks_with_more_or_a_question_stays_open(self):
        bodies = ["LGTM, but rename x", "lgtm?", "type hints please", "thanks, one nit: y", "LGTM 🏺", "LGTM 🐀",
                  "LGTMですが x を直してください", "LGTM、ここ直してほしいです", "了解ですが x はどうなりますか",
                  # Slow to reject if a word can match in two ways.
                  "了解です" * 28 + "x"]
        reviews = [{"user": user("rev"), "state": "COMMENTED", "body": b, "submitted_at": "2026-01-01T00:00:01Z"} for b in bodies]
        comments = [{"user": user("rev2"), "body": b, "created_at": "2026-01-01T00:00:02Z"} for b in bodies]
        self.assertEqual(self.items(issue_comments=comments, reviews=reviews),
                         [f"comment (rev) {b}" for b in bodies] + [f"comment (rev2) {b}" for b in bodies])

    def test_thanks_on_a_change_request_stays_open_and_thanks_only_on_a_dismissed_review_does_not(self):
        reviews = [
            {"user": user("rev"), "state": "CHANGES_REQUESTED", "body": "Thanks!", "submitted_at": "2026-01-01T00:00:01Z"},
            {"user": user("rev2"), "state": "DISMISSED", "body": "LGTM", "submitted_at": "2026-01-01T00:00:02Z"},
            {"user": user("rev3"), "state": "DISMISSED", "body": "please rename x", "submitted_at": "2026-01-01T00:00:03Z"},
        ]
        self.assertEqual(self.items(reviews=reviews), ["comment (rev) Thanks!", "comment (rev3) please rename x"])

    def test_security_summary_does_not_hide_the_code_review_summary(self):
        bot = user("github-actions[bot]", bot=True)
        comments = [
            {"user": bot, "body": "1 `ask:`, 0 `IMO:`, 1 `nits:`", "created_at": "2026-01-01T00:00:01Z"},
            {"user": bot, "body": "Security review: 0 findings", "created_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(issue_comments=comments), [
            "bot summary (github-actions[bot]) reports 2 finding(s) in all, 0 answered inline: 1 `ask:`, 0 `IMO:`, 1 `nits:`",
        ])

    def test_threads_answered_for_one_kind_do_not_hide_the_other(self):
        bot = user("github-actions[bot]", bot=True)
        inline = [{"id": 1, "user": bot, "body": "a", "created_at": "2026-01-01T00:00:00Z"}, {"id": 2, "user": bot, "body": "b", "created_at": "2026-01-01T00:00:00Z"}, {"id": 3, "user": user("me"), "body": "ok"}]
        threads = [{"resolved": True, "path": "a.py", "line": 1, "comment_ids": [1]}, {"resolved": False, "path": "b.py", "line": 2, "comment_ids": [2, 3]}]
        comments = [
            {"user": bot, "body": "Security review: 2 findings", "created_at": "2026-01-01T00:00:01Z"},
            {"user": bot, "body": "2 `ask:`, 0 `IMO:`, 0 `nits:`", "created_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(threads=threads, inline=inline, issue_comments=comments), [
            "bot summary (github-actions[bot]) reports 4 finding(s) in all, 2 answered inline: Security review: 2 findings",
            "bot summary (github-actions[bot]) reports 4 finding(s) in all, 2 answered inline: 2 `ask:`, 0 `IMO:`, 0 `nits:`",
        ])

    def test_a_summary_answered_on_the_pr_leaves_the_total(self):
        bot = user("github-actions[bot]", bot=True)
        inline = [{"id": 1, "user": bot, "body": "a", "created_at": "2026-01-01T00:00:00Z"}]
        threads = [{"resolved": True, "path": "a.py", "line": 1, "comment_ids": [1]}]
        comments = [
            {"user": bot, "body": "Security review: 2 findings", "created_at": "2026-01-01T00:00:01Z"},
            {"user": user("me"), "body": "both are false positives", "created_at": "2026-01-01T00:00:02Z"},
            {"user": bot, "body": "1 `ask:`, 0 `IMO:`, 0 `nits:`", "created_at": "2026-01-01T00:00:03Z"},
        ]
        self.assertEqual(self.items(threads=threads, inline=inline, issue_comments=comments), [])

    def test_newer_zero_summary_replaces_the_older_one(self):
        bot = user("rabbit[bot]", bot=True)
        comments = [
            {"user": bot, "body": "Found 2 findings", "created_at": "2026-01-01T00:00:01Z"},
            {"user": bot, "body": "Found 0 findings", "created_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(issue_comments=comments), [])

    def test_author_comment_after_the_summary_answers_it(self):
        bot = user("rabbit[bot]", bot=True)
        comments = [
            {"user": bot, "body": "Found 1 findings", "created_at": "2026-01-01T00:00:01Z"},
            {"user": user("me"), "body": "will not fix: out of scope", "created_at": "2026-01-01T00:00:02Z"},
        ]
        self.assertEqual(self.items(issue_comments=comments), [])

    def test_bot_summary_counted_against_answered_threads(self):
        bot = user("rabbit[bot]", bot=True)
        inline = [{"id": 1, "user": bot, "body": "x", "created_at": "2026-01-01T00:00:00Z"}, {"id": 2, "user": user("me"), "body": "fixed"}]
        threads = [{"resolved": False, "path": "a.py", "line": 1, "comment_ids": [1, 2]}]
        one = [{"user": bot, "body": "Found 1 findings", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(self.items(threads=threads, inline=inline, issue_comments=one), [])
        two = [{"user": bot, "body": "Found 2 findings", "created_at": "2026-01-01T00:00:01Z"}]
        self.assertEqual(len(self.items(threads=threads, inline=inline, issue_comments=two)), 1)

    def runs(self, thread_times, summaries, bot="github-actions[bot]", replies=(), bodies=None, author_comments=()):
        """Times are seconds after 00:00:00; replies are (thread index, seconds) of later bot comments, bodies maps a
        thread index to its first comment, and author_comments are (seconds, body) on the PR."""
        bot = user(bot, bot=True)
        at = lambda t: "2026-01-01T00:%02d:%02dZ" % divmod(t, 60)
        inline = [{"id": i, "user": bot, "body": (bodies or {}).get(i, "x"), "created_at": at(t)} for i, t in enumerate(thread_times)]
        inline += [{"id": 100 + k, "user": bot, "body": "y", "created_at": at(t)} for k, (_, t) in enumerate(replies)]
        threads = [{"resolved": True, "path": "a.py", "line": i,
                    "comment_ids": [i] + [100 + k for k, (n, _) in enumerate(replies) if n == i]} for i in range(len(thread_times))]
        comments = [{"user": bot, "body": body, "created_at": at(t)} for t, body in summaries]
        comments += [{"user": user("me"), "body": body, "created_at": at(t)} for t, body in author_comments]
        comments.sort(key=lambda c: c["created_at"])
        return self.items(threads=threads, inline=inline, issue_comments=comments)

    def test_threads_answered_for_an_earlier_push_do_not_answer_the_latest_summary(self):
        self.assertEqual(self.runs([1], [(2, "Found 1 findings"), (300, "Found 1 findings")]), [
            "bot summary (github-actions[bot]) reports 1 finding(s) in all, 0 answered inline: Found 1 findings",
        ])
        self.assertEqual(self.runs([1, 298], [(2, "Found 1 findings"), (300, "Found 1 findings")]), [])

    def test_a_thread_answers_the_summaries_within_the_run_window_after_it(self):
        self.assertEqual(self.runs([240], [(300, "Found 1 findings")]), [])
        self.assertEqual(self.runs([300], [(300, "Found 1 findings")]), [])
        self.assertEqual(len(self.runs([239], [(300, "Found 1 findings")])), 1)
        self.assertEqual(len(self.runs([301], [(300, "Found 1 findings")])), 1)

    def test_the_overlapping_run_of_the_other_kind_does_not_take_the_thread(self):
        code = "1 `ask:`, 0 `IMO:`, 0 `nits:`"
        self.assertEqual(self.runs([1], [(3, "Security review: 0 findings"), (4, code)]), [])
        self.assertEqual(self.runs([1, 2], [(3, "Security review: 1 findings"), (35, code)]), [])
        self.assertEqual(self.runs([1, 180], [(4, code), (200, "Security review: 1 findings")]), [])

    def test_a_thread_of_a_summary_answered_on_the_pr_does_not_answer_a_later_one(self):
        bot = user("github-actions[bot]", bot=True)
        inline = [{"id": 1, "user": bot, "body": "x", "created_at": "2026-01-01T00:00:01Z"}]
        threads = [{"resolved": True, "path": "a.py", "line": 1, "comment_ids": [1]}]
        comments = [
            {"user": bot, "body": "1 `ask:`, 0 `IMO:`, 0 `nits:`", "created_at": "2026-01-01T00:00:02Z"},
            {"user": user("me"), "body": "fixed", "created_at": "2026-01-01T00:00:10Z"},
            {"user": bot, "body": "Security review: 1 findings", "created_at": "2026-01-01T00:05:00Z"},
        ]
        self.assertEqual(len(self.items(threads=threads, inline=inline, issue_comments=comments)), 1)

    def test_a_summary_left_from_an_earlier_push_is_compared_with_its_own_threads(self):
        summaries = [(3, "Security review: 1 findings"), (30, "2 `ask:`, 0 `IMO:`, 0 `nits:`"), (300, "2 `ask:`, 0 `IMO:`, 0 `nits:`")]
        self.assertEqual(self.runs([1, 25, 26], summaries), [
            "bot summary (github-actions[bot]) reports 2 finding(s) in all, 0 answered inline: 2 `ask:`, 0 `IMO:`, 0 `nits:`",
        ])
        self.assertEqual(self.runs([1, 280, 290], summaries), [])

    def test_summaries_within_the_run_window_of_each_other_are_one_push(self):
        code = "2 `ask:`, 0 `IMO:`, 0 `nits:`"
        self.assertEqual(self.runs([1, 2], [(3, code), (63, "Security review: 1 findings")]), [
            f"bot summary (github-actions[bot]) reports 3 finding(s) in all, 2 answered inline: {code}",
            "bot summary (github-actions[bot]) reports 3 finding(s) in all, 2 answered inline: Security review: 1 findings",
        ])
        self.assertEqual(self.runs([1, 2], [(3, code), (64, "Security review: 1 findings")]), [
            "bot summary (github-actions[bot]) reports 1 finding(s) in all, 0 answered inline: Security review: 1 findings",
        ])

    def test_pushes_are_split_in_time_order(self):
        summaries = [(3, "Security review: 2 findings"), (300, "1 `ask:`, 0 `IMO:`, 0 `nits:`")]
        self.assertEqual(self.runs([1, 2, 290], summaries), [])
        self.assertEqual(self.runs([1, 295], [(3, "Security review: 2 findings"), (300, "1 `ask:`, 0 `IMO:`, 0 `nits:`")]), [
            "bot summary (github-actions[bot]) reports 2 finding(s) in all, 1 answered inline: Security review: 2 findings",
        ])
        code = "1 `ask:`, 0 `IMO:`, 0 `nits:`"
        self.assertEqual(self.runs([95, 96], [(1, code), (100, "Security review: 2 findings"), (400, code)]), [
            f"bot summary (github-actions[bot]) reports 1 finding(s) in all, 0 answered inline: {code}",
        ])

    def test_a_code_review_thread_does_not_answer_the_security_summary(self):
        code, sec = "1 `ask:`, 0 `IMO:`, 0 `nits:`", "Security review: 1 findings"
        left = [f"bot summary (github-actions[bot]) reports 1 finding(s) in all, 0 answered inline: {sec}"]
        labeled = {0: "ask: x", 1: "IMO: y"}
        self.assertEqual(self.runs([1, 298], [(3, code), (20, sec), (300, code)], bodies=labeled), left)
        self.assertEqual(self.runs([1], [(3, code), (20, sec)], bodies={0: "IMO: x"}, author_comments=[(10, "fixed")]), left)
        self.assertEqual(self.runs([1], [(3, code), (20, sec)], bodies={0: "x, as in ask: y"}, author_comments=[(10, "fixed")]), [])
        self.assertEqual(self.runs([1], [(3, code), (20, sec)], bodies={0: "asking: x"}, author_comments=[(10, "fixed")]), [])
        self.assertEqual(self.runs([1], [(3, code), (20, sec)], bodies={0: "Nits: x"}, author_comments=[(10, "fixed")]), left)
        self.assertEqual(self.runs([1], [(3, code), (20, sec)], bodies={0: "nit: x"}, author_comments=[(10, "fixed")]), left)

    def test_a_code_review_thread_answers_the_code_summary(self):
        code = "2 `ask:`, 0 `IMO:`, 0 `nits:`"
        self.assertEqual(self.runs([1, 2], [(3, code), (20, "Security review: 0 findings")], bodies={0: "ask: x", 1: "IMO: y"}), [])
        self.assertEqual(self.runs([1, 2], [(3, "1 `ask:`, 0 `IMO:`, 0 `nits:`"), (20, "Security review: 1 findings")], bodies={0: "ask: x"}), [])

    def test_a_later_bot_comment_in_an_old_thread_does_not_move_it(self):
        self.assertEqual(len(self.runs([1], [(2, "Found 1 findings"), (300, "Found 1 findings")], replies=[(0, 290)])), 1)

    def test_other_bots_count_every_answered_thread(self):
        self.assertEqual(self.runs([1, 2, 280], [(3, "Found 2 findings"), (300, "Found 3 findings")], bot="rabbit[bot]"), [])
        self.assertEqual(len(self.runs([1, 2], [(3, "Found 2 findings"), (300, "Found 3 findings")], bot="rabbit[bot]")), 1)
        self.assertEqual(len(self.runs([1, 2, 280], [(3, "1 `ask:`, 1 `IMO:`, 0 `nits:`"), (300, "Found 3 findings")], bot="rabbit[bot]")), 2)

    def test_a_resolved_thread_without_its_comments_does_not_crash(self):
        threads = [{"resolved": True, "path": "a.py", "line": 1, "comment_ids": [99]}]
        self.assertEqual(self.items(threads=threads), [])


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


class WaitForReviewChecks(unittest.TestCase):
    def test_coderabbit_counts_even_without_review_in_the_name(self):
        checks = [("CodeRabbit", "PENDING", "2026-01-01T00:00:00Z", None)]
        with mock.patch.object(por, "review_checks", return_value=checks), mock.patch.object(por, "WAIT_LIMIT_SECONDS", -1), \
                mock.patch.object(por.time, "sleep"):
            message, skipped = por.wait_for_review_checks("o/r", 1)
        self.assertEqual((message, skipped), ("gave up waiting for: CodeRabbit", False))

    def test_skipped_review_checks(self):
        checks = [("claude-review", "SKIPPED", "2026-01-01T00:00:00Z", None), ("lint", "DONE", "2026-01-01T00:00:00Z", None)]
        with mock.patch.object(por, "review_checks", return_value=checks):
            self.assertEqual(por.wait_for_review_checks("o/r", 1), ("review checks skipped, so nothing reviewed the PR: claude-review", True))


class Gh(unittest.TestCase):
    def test_error_carries_stderr(self):
        err = por.subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404: Not Found\n")
        with mock.patch.object(por.subprocess, "run", side_effect=err), self.assertRaises(por.GhError) as e:
            por.gh(["api", "repos/o/r"])
        self.assertIn("HTTP 404: Not Found", str(e.exception))
        self.assertEqual(e.exception.stderr, "HTTP 404: Not Found\n")

    def test_timeout_is_cut_to_the_time_left(self):
        with mock.patch.object(por, "STARTED", por.time.time() - por.DEADLINE_SECONDS + 10), \
                mock.patch.object(por.subprocess, "run", return_value=mock.Mock(stdout="x")) as r:
            por.gh(["api", "repos/o/r"])
        self.assertLessEqual(r.call_args.kwargs["timeout"], 10)
        self.assertGreater(r.call_args.kwargs["timeout"], 5)

    def test_timeout_becomes_gh_error(self):
        with mock.patch.object(por.subprocess, "run", side_effect=por.subprocess.TimeoutExpired(["gh"], 1)), \
                self.assertRaises(por.GhError) as e:
            por.gh(["api", "repos/o/r"])
        self.assertIn("timed out", str(e.exception))

    def test_a_timeout_cut_by_the_deadline_is_out_of_time(self):
        with mock.patch.object(por, "STARTED", por.time.time() - por.DEADLINE_SECONDS + 10), \
                mock.patch.object(por.subprocess, "run", side_effect=por.subprocess.TimeoutExpired(["gh"], 1)), \
                self.assertRaises(por.GhError) as e:
            por.gh(["api", "repos/o/r"])
        self.assertIn("out of time", str(e.exception))

    def test_refuses_after_the_deadline(self):
        with mock.patch.object(por, "STARTED", 0), mock.patch.object(por.subprocess, "run") as r, self.assertRaises(por.GhError):
            por.gh(["api", "repos/o/r"])
        r.assert_not_called()


if __name__ == "__main__":
    unittest.main()
