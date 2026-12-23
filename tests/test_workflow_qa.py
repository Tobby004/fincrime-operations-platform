"""Tests for Day 8-9 L1/L2 workflow, checklist and senior QA."""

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
from cases import CHECKLIST_ITEMS  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class WorkflowQaTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "triage-test.db"
        shutil.copy2(str(PROJECT_ROOT / "data" / "triage.db"), str(self.db_path))
        self.original_db_path = app_module.DB_PATH
        app_module.DB_PATH = self.db_path
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()
        # Normalise Alert #1 in the test copy only: on a used lab database
        # Maria's case may already be escalated/QA-approved. The real
        # database is never touched by tests.
        connection = sqlite3.connect(str(self.db_path))
        try:
            connection.execute(
                "UPDATE alerts SET status = 'new', assigned_to = NULL WHERE id = 1"
            )
            for table in ("alert_workflow", "evidence_checklist"):
                exists = connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                    (table,),
                ).fetchone()
                if exists:
                    connection.execute(
                        "DELETE FROM {} WHERE alert_id = 1".format(table)
                    )
            connection.commit()
        finally:
            connection.close()

    def tearDown(self):
        app_module.DB_PATH = self.original_db_path
        shutil.rmtree(self.temp_dir)

    def login(self, client=None, username="alex.morgan", password="Demo-L1-2026!"):
        client = client or self.client
        token = csrf_from(client.get("/login").get_data(as_text=True))
        client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
        )
        return client

    def query(self, sql, parameters=()):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute(sql, parameters).fetchall()
        finally:
            connection.close()

    def complete_checklist(self, client, alert_id):
        for key, _label in CHECKLIST_ITEMS:
            token = csrf_from(
                client.get("/alerts/{}".format(alert_id)).get_data(as_text=True)
            )
            client.post(
                "/alerts/{}/checklist/{}".format(alert_id, key),
                data={"csrf_token": token, "done": "1"},
            )

    def decide(self, client, alert_id, action):
        token = csrf_from(
            client.get("/alerts/{}".format(alert_id)).get_data(as_text=True)
        )
        return client.post(
            "/alerts/{}/decide".format(alert_id),
            data={
                "csrf_token": token,
                "action": action,
                "disposition": "suspicious" if action == "escalate" else "explained",
                "rationale": "Evidence reviewed across profile, KYC, screening and network; rationale recorded for QA.",
            },
        )

    def alert(self, alert_id=1):
        return self.query("SELECT * FROM alerts WHERE id = ?", (alert_id,))[0]

    def workflow(self, alert_id=1):
        return self.query(
            "SELECT * FROM alert_workflow WHERE alert_id = ?", (alert_id,)
        )[0]

    def test_checklist_gates_decision(self):
        self.login()
        self.decide(self.client, 1, "close")
        self.assertNotEqual(self.alert(1)["status"], "closed")

    def test_l1_escalate_goes_to_l2_not_final(self):
        self.login()
        self.complete_checklist(self.client, 1)
        self.decide(self.client, 1, "escalate")
        alert = self.alert(1)
        self.assertEqual(alert["status"], "in_review")
        self.assertEqual(alert["assigned_to"], "priya.shah")
        self.assertEqual(self.workflow(1)["stage"], "l2_investigation")

    def test_high_close_needs_qa_then_senior_approves(self):
        self.login()
        self.assertEqual(self.alert(1)["severity"], "high")
        self.complete_checklist(self.client, 1)
        self.decide(self.client, 1, "close")
        self.assertEqual(self.alert(1)["status"], "in_review")
        self.assertEqual(self.workflow(1)["qa_status"], "pending")

        sam = self.login(
            app_module.app.test_client(), "sam.okafor", "Demo-QA-2026!"
        )
        page = sam.get("/qa")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Maria Silva", page.get_data(as_text=True))
        token = csrf_from(page.get_data(as_text=True))
        sam.post(
            "/qa/1/decide",
            data={
                "csrf_token": token,
                "decision": "approve",
                "qa_note": "Checklist and rationale reviewed; closure approved.",
            },
        )
        self.assertEqual(self.alert(1)["status"], "closed")
        self.assertEqual(self.workflow(1)["qa_status"], "approved")
        self.assertEqual(self.workflow(1)["qa_by"], "sam.okafor")

    def test_qa_return_sends_case_back_for_rework(self):
        self.login()
        self.complete_checklist(self.client, 1)
        self.decide(self.client, 1, "close")
        sam = self.login(
            app_module.app.test_client(), "sam.okafor", "Demo-QA-2026!"
        )
        token = csrf_from(sam.get("/qa").get_data(as_text=True))
        sam.post(
            "/qa/1/decide",
            data={
                "csrf_token": token,
                "decision": "return",
                "qa_note": "Rationale does not address cash source; please rework.",
            },
        )
        self.assertEqual(self.alert(1)["status"], "in_review")
        self.assertEqual(self.workflow(1)["qa_status"], "returned")

    def test_four_eyes_proposer_cannot_approve_own_case(self):
        sam = self.login(
            app_module.app.test_client(), "sam.okafor", "Demo-QA-2026!"
        )
        self.complete_checklist(sam, 1)
        self.decide(sam, 1, "close")
        self.assertEqual(self.workflow(1)["qa_status"], "pending")
        token = csrf_from(sam.get("/qa").get_data(as_text=True))
        sam.post(
            "/qa/1/decide",
            data={
                "csrf_token": token,
                "decision": "approve",
                "qa_note": "Trying to approve my own proposal should fail.",
            },
        )
        self.assertNotEqual(self.alert(1)["status"], "closed")
        # Manager is the second pair of eyes.
        manager = self.login(
            app_module.app.test_client(), "maria.garcia", "Demo-Mgr-2026!"
        )
        token = csrf_from(manager.get("/qa").get_data(as_text=True))
        manager.post(
            "/qa/1/decide",
            data={
                "csrf_token": token,
                "decision": "approve",
                "qa_note": "Independent QA review complete; approved.",
            },
        )
        self.assertEqual(self.alert(1)["status"], "closed")

    def test_auditor_cannot_access_qa_queue(self):
        auditor = self.login(
            app_module.app.test_client(), "james.wilson", "Demo-Audit-2026!"
        )
        self.assertEqual(auditor.get("/qa").status_code, 403)


if __name__ == "__main__":
    unittest.main()
