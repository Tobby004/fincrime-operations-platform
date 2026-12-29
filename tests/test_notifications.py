import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class NotificationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Path(self.tmp) / "triage.db"
        shutil.copy(ROOT / "data" / "triage.db", self.db)
        os.environ["FINCRIME_DB_PATH"] = str(self.db)
        for module in list(sys.modules):
            if module in ("app", "transactions", "auth", "cases", "kyc",
                          "screening", "sar", "rule_studio", "analytics",
                          "ingestion", "network", "customer_risk",
                          "detect_alerts", "qa_sampling", "notifications"):
                del sys.modules[module]
        import app as app_module

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self, username, password):
        page = self.client.get("/login")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        self.client.post("/login", data={
            "csrf_token": token, "username": username, "password": password,
        })
        page = self.client.get("/notifications")
        match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        return page, (match.group(1).decode() if match else token)

    def test_inbox_and_welcome(self):
        page, _ = self.login("alex.morgan", "Demo-L1-2026!")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Welcome to FinCrime Ops", page.data)

    def test_smart_assignment_distributes_and_notifies(self):
        page, token = self.login("maria.garcia", "Demo-Mgr-2026!")
        response = self.client.post("/notifications/smart-assign", data={
            "csrf_token": token, "batch": "25",
        }, follow_redirects=True)
        self.assertIn(b"Smart assignment complete: 25", response.data)
        conn = sqlite3.connect(self.db)
        assigned = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE assigned_to IS NOT NULL "
            "AND status = 'in_review'"
        ).fetchone()[0]
        self.assertGreaterEqual(assigned, 25)
        notes = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE kind = 'assignment'"
        ).fetchone()[0]
        self.assertGreaterEqual(notes, 1)
        # High severity must not land on the L1 analyst.
        bad = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE severity = 'high' "
            "AND assigned_to = 'alex.morgan' AND status = 'in_review'"
        ).fetchone()[0]
        self.assertEqual(bad, 0)

    def test_l1_cannot_smart_assign(self):
        page, token = self.login("alex.morgan", "Demo-L1-2026!")
        response = self.client.post("/notifications/smart-assign", data={
            "csrf_token": token, "batch": "10",
        })
        self.assertEqual(response.status_code, 403)

    def test_transaction_dates_anchored_on_fresh_init(self):
        import init_db

        fresh = Path(self.tmp) / "fresh.db"
        init_db.main(fresh)
        conn = sqlite3.connect(fresh)
        newest = conn.execute("SELECT MAX(txn_date) FROM transactions").fetchone()[0]
        expected = (date.today() - timedelta(days=1)).isoformat()
        self.assertEqual(newest, expected)


if __name__ == "__main__":
    unittest.main()
