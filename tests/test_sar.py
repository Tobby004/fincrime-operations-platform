"""Tests for Day 10 fictional SAR-style report builder."""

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


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class SarTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "triage-test.db"
        shutil.copy2(str(PROJECT_ROOT / "data" / "triage.db"), str(self.db_path))
        self.original_db_path = app_module.DB_PATH
        app_module.DB_PATH = self.db_path
        app_module.app.config["TESTING"] = True
        # Simulate Maria's case reaching QA-review SAR escalation.
        # Clear any existing report in the test copy only (a used lab may
        # already hold LAB-SAR-2026-0001 approved); real data is untouched.
        connection = sqlite3.connect(str(self.db_path))
        exists = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sar_reports'"
        ).fetchone()
        if exists:
            connection.execute("DELETE FROM sar_reports WHERE alert_id = 1")
            connection.execute(
                "DELETE FROM sqlite_sequence WHERE name = 'sar_reports'"
            )
        connection.execute(
            "UPDATE alerts SET status = 'escalated' WHERE id = 1"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_workflow (
                alert_id INTEGER PRIMARY KEY, stage TEXT, disposition TEXT,
                decision_rationale TEXT, decided_by TEXT, qa_status TEXT,
                qa_by TEXT, qa_note TEXT, updated_at TEXT
            )
            """
        )
        connection.execute(
            "INSERT OR REPLACE INTO alert_workflow VALUES "
            "(1, 'qa_review', 'proposed_escalate_sar', 'Unexplained cash.', "
            "'priya.shah', 'pending', NULL, NULL, CURRENT_TIMESTAMP)"
        )
        connection.commit()
        connection.close()

    def tearDown(self):
        app_module.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir)

    def login(self, username, password):
        client = app_module.app.test_client()
        token = csrf_from(client.get("/login").get_data(as_text=True))
        client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
        )
        return client

    def query(self, sql):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute(sql).fetchall()
        finally:
            connection.close()

    def generate_as_priya(self):
        priya = self.login("priya.shah", "Demo-L2-2026!")
        token = csrf_from(priya.get("/sar").get_data(as_text=True))
        response = priya.post(
            "/sar/generate/1", data={"csrf_token": token}, follow_redirects=True
        )
        self.assertEqual(response.status_code, 200)
        return priya, response.get_data(as_text=True)

    def test_l2_generates_draft_with_case_facts(self):
        _priya, html = self.generate_as_priya()
        self.assertIn("LAB-SAR-2026-0001", html)
        self.assertIn("Maria Silva", html)
        self.assertIn("38,400", html)
        reports = self.query("SELECT * FROM sar_reports")
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["status"], "draft")
        self.assertIn("structuring", reports[0]["red_flags"].lower())

    def test_generate_is_idempotent(self):
        priya, _html = self.generate_as_priya()
        token = csrf_from(priya.get("/sar").get_data(as_text=True))
        priya.post("/sar/generate/1", data={"csrf_token": token})
        self.assertEqual(len(self.query("SELECT * FROM sar_reports")), 1)

    def test_l1_cannot_generate(self):
        alex = self.login("alex.morgan", "Demo-L1-2026!")
        token = csrf_from(alex.get("/sar").get_data(as_text=True))
        response = alex.post("/sar/generate/1", data={"csrf_token": token})
        self.assertEqual(response.status_code, 403)

    def test_creator_cannot_approve_but_senior_can(self):
        priya, _html = self.generate_as_priya()
        # Priya has no approve permission at all.
        token = csrf_from(priya.get("/sar/1").get_data(as_text=True))
        self.assertEqual(
            priya.post("/sar/1/approve", data={"csrf_token": token}).status_code,
            403,
        )
        sam = self.login("sam.okafor", "Demo-QA-2026!")
        token = csrf_from(sam.get("/sar/1").get_data(as_text=True))
        sam.post("/sar/1/approve", data={"csrf_token": token})
        report = self.query("SELECT * FROM sar_reports WHERE id = 1")[0]
        self.assertEqual(report["status"], "approved")
        self.assertEqual(report["approved_by"], "sam.okafor")

    def test_export_case_pack(self):
        priya, _html = self.generate_as_priya()
        response = priya.get("/sar/1/export")
        self.assertEqual(response.status_code, 200)
        text = response.get_data(as_text=True)
        self.assertIn("LAB-SAR-2026-0001", text)
        self.assertIn("Never file this document", text)
        self.assertIn("Chronology", text)


if __name__ == "__main__":
    unittest.main()
