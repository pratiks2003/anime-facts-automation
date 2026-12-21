"""pipeline/upkeep.py: notice what is wearing out and route it to whoever can fix it (21 Dec 2026)."""

import datetime as dt
import unittest

from pipeline import upkeep


def run(name, conclusion, i):
    return {"id": i, "name": name, "status": "completed", "conclusion": conclusion, "html_url": f"https://x/{i}"}


class StreakTest(unittest.TestCase):
    def test_three_failures_in_a_row_is_a_breakage(self):
        runs = [run("Generate Reel", "failure", 3), run("Generate Reel", "failure", 2),
                run("Generate Reel", "failure", 1), run("Episode desk", "success", 0)]
        found = upkeep.failure_streaks(runs, lambda r: "KnowledgeValidationError: duplicate id")
        self.assertEqual(["Workflow failing: Generate Reel"], [f.title for f in found])
        self.assertEqual("code", found[0].kind)
        self.assertIn("duplicate id", found[0].details)

    def test_one_bad_run_between_good_ones_is_not(self):
        runs = [run("Generate Reel", "failure", 3), run("Generate Reel", "success", 2), run("Generate Reel", "failure", 1)]
        self.assertEqual([], upkeep.failure_streaks(runs, lambda r: ""))

    def test_error_excerpt_keeps_the_cause(self):
        log = ("2026 [reel] FAILED KnowledgeValidationError: 6 knowledge problem(s):\n"
               "noise\n##[error]Process completed with exit code 1.")
        self.assertIn("FAILED KnowledgeValidationError", upkeep.error_excerpt(log))
        self.assertNotIn("exit code", upkeep.error_excerpt(log))


class WarningTest(unittest.TestCase):
    def test_deprecation_warning_becomes_one_code_request(self):
        a = {"annotation_level": "warning", "message": "Node.js 24 actions are deprecated. Please update."}
        found = upkeep.deprecation_warnings([a, dict(a), {"annotation_level": "warning", "message": "cache miss"}])
        self.assertEqual(1, len(found))
        self.assertEqual("code", found[0].kind)


class LoginAndVersionTest(unittest.TestCase):
    def test_revoked_youtube_login_tells_the_owner(self):
        def refused():
            raise RuntimeError("HTTP 400 invalid_grant")
        found = upkeep.youtube_login(refused)
        self.assertEqual(["owner"], [f.kind for f in found])

    def test_network_blip_is_not_an_alarm(self):
        def blip():
            raise TimeoutError("timed out")
        self.assertEqual([], upkeep.youtube_login(blip))

    def test_api_version_is_flagged_after_18_months_only(self):
        self.assertEqual([], upkeep.graph_version_age(dt.date(2027, 6, 1)))
        self.assertEqual(1, len(upkeep.graph_version_age(dt.date(2028, 6, 1))))


class ReenableTest(unittest.TestCase):
    def test_only_workflows_github_disabled_for_inactivity_are_turned_on(self):
        calls = []

        def api(method, path):
            calls.append((method, path))
            if method == "GET":
                return {"workflows": [{"id": 1, "name": "Metrics", "state": "disabled_inactivity"},
                                      {"id": 2, "name": "Old", "state": "disabled_manually"},
                                      {"id": 3, "name": "Reel", "state": "active"}]}
        self.assertEqual(["Metrics"], upkeep.reenable_workflows(api))
        self.assertIn(("PUT", "actions/workflows/1/enable"), calls)
        self.assertNotIn(("PUT", "actions/workflows/2/enable"), calls)


class RouteTest(unittest.TestCase):
    def test_open_request_is_not_filed_twice(self):
        class SF:
            def __init__(self, open_titles):
                self.open, self.posted = open_titles, []

            def query(self, soql):
                return [{"Id": "x"}] if any(t in soql for t in self.open) else []

            def request(self, method, path, body):
                self.posted.append(body)
        sf = SF({"Workflow failing: A"})
        upkeep.route(sf, [upkeep.Finding("code", "Workflow failing: A", "d"),
                          upkeep.Finding("owner", "YouTube login expired", "d")])
        self.assertEqual(["YouTube login expired"], [b["Name"] for b in sf.posted])
        self.assertTrue(sf.posted[0]["Needs_Owner__c"])


if __name__ == "__main__":
    unittest.main()
