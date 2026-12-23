"""Tests for Day 5 screening lab."""

import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import app as app_module  # noqa: E402
from screening import name_similarity  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class ScreeningTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "triage-test.db"
        shutil.copy2(str(PROJECT_ROOT / "data" / "triage.db"), str(self.db_path))
        self.original_db_path = app_module.DB_PATH
        app_module.DB_PATH = self.db_path
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        app_module.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir)

    def login(self, client=None, username="alex.morgan", password="Demo-L1-2026!"):
        client = client or self.client
        token = csrf_from(client.get("/login").get_data(as_text=True))
        response = client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)
        return client

    def query(self, sql, parameters=()):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute(sql, parameters).fetchall()
        finally:
            connection.close()

    def hit_for(self, subject):
        self.login()
        self.client.get("/screening")
        return self.query(
            "SELECT * FROM screening_hits WHERE subject_name = ?", (subject,)
        )[0]

    def test_fuzzy_name_variants_score_high_but_not_perfect(self):
        self.assertGreaterEqual(name_similarity("Viktor Petrov", "Victor Petrov"), 80)
        self.assertLess(name_similarity("Viktor Petrov", "Victor Petrov"), 100)
        self.assertEqual(name_similarity("Maria Silva", "Maria Silva"), 100)
        self.assertLess(name_similarity("Jonas Petrauskas", "Maria Silva"), 60)

    def test_screening_queue_and_expected_hits(self):
        self.login()
        page = self.client.get("/screening")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Potential hits need disambiguation", html)
        self.assertIn("Asia Trading Company", html)
        self.assertIn("Viktor Petrov", html)
        asia = self.query(
            "SELECT * FROM screening_hits WHERE subject_name = 'Asia Trading Company'"
        )[0]
        self.assertEqual(asia["confidence_score"], 100)
        viktor = self.query(
            "SELECT * FROM screening_hits WHERE subject_name = 'Viktor Petrov'"
        )[0]
        self.assertGreaterEqual(viktor["confidence_score"], 85)
        maria = self.query(
            "SELECT * FROM screening_hits WHERE subject_name = 'Maria Silva'"
        )[0]
        self.assertLess(maria["confidence_score"], viktor["confidence_score"])

    def test_adhoc_name_check(self):
        self.login()
        page = self.client.get("/screening?q=Ahmed+Khan")
        html = page.get_data(as_text=True)
        self.assertIn("Ad-hoc check", html)
        self.assertIn("Ahmad Khan", html)

    def test_l1_can_clear_false_positive_but_not_confirm(self):
        maria = self.hit_for("Maria Silva")
        token = csrf_from(
            self.client.get("/screening/hits/{}".format(maria["id"])).get_data(as_text=True)
        )
        self.client.post(
            "/screening/hits/{}/decide".format(maria["id"]),
            data={
                "csrf_token": token,
                "decision": "confirmed",
                "rationale": "Attempting to confirm as L1 should be blocked.",
            },
        )
        self.assertEqual(
            self.query("SELECT status FROM screening_hits WHERE id = ?", (maria["id"],))[0]["status"],
            "potential",
        )
        token = csrf_from(
            self.client.get("/screening/hits/{}".format(maria["id"])).get_data(as_text=True)
        )
        self.client.post(
            "/screening/hits/{}/decide".format(maria["id"]),
            data={
                "csrf_token": token,
                "decision": "false_positive",
                "rationale": "Birth year and country differ; Maria Silva is a very common name.",
            },
        )
        updated = self.query(
            "SELECT * FROM screening_hits WHERE id = ?", (maria["id"],)
        )[0]
        self.assertEqual(updated["status"], "false_positive")
        self.assertEqual(updated["decided_by"], "alex.morgan")

    def test_l2_can_confirm_and_auditor_cannot_decide(self):
        viktor = self.hit_for("Viktor Petrov")
        auditor = self.login(
            app_module.app.test_client(), "james.wilson", "Demo-Audit-2026!"
        )
        token = csrf_from(
            auditor.get("/screening/hits/{}".format(viktor["id"])).get_data(as_text=True)
        )
        response = auditor.post(
            "/screening/hits/{}/decide".format(viktor["id"]),
            data={
                "csrf_token": token,
                "decision": "false_positive",
                "rationale": "Auditor attempt should be rejected by permission check.",
            },
        )
        self.assertEqual(response.status_code, 403)

        l2 = self.login(app_module.app.test_client(), "priya.shah", "Demo-L2-2026!")
        token = csrf_from(
            l2.get("/screening/hits/{}".format(viktor["id"])).get_data(as_text=True)
        )
        l2.post(
            "/screening/hits/{}/decide".format(viktor["id"]),
            data={
                "csrf_token": token,
                "decision": "escalated",
                "rationale": "Name variant and birth year agree; escalate for senior review.",
            },
        )
        self.assertEqual(
            self.query("SELECT status FROM screening_hits WHERE id = ?", (viktor["id"],))[0]["status"],
            "escalated",
        )

    def test_rescreening_is_idempotent_and_keeps_decisions(self):
        maria = self.hit_for("Maria Silva")
        token = csrf_from(
            self.client.get("/screening/hits/{}".format(maria["id"])).get_data(as_text=True)
        )
        self.client.post(
            "/screening/hits/{}/decide".format(maria["id"]),
            data={
                "csrf_token": token,
                "decision": "false_positive",
                "rationale": "Identifiers differ and the name is common in this lab.",
            },
        )
        before = self.query("SELECT COUNT(*) AS n FROM screening_hits")[0]["n"]
        token = csrf_from(self.client.get("/screening").get_data(as_text=True))
        self.client.post("/screening/run", data={"csrf_token": token})
        after = self.query("SELECT COUNT(*) AS n FROM screening_hits")[0]["n"]
        self.assertEqual(before, after)
        self.assertEqual(
            self.query("SELECT status FROM screening_hits WHERE id = ?", (maria["id"],))[0]["status"],
            "false_positive",
        )


if __name__ == "__main__":
    unittest.main()
