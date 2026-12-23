"""Tests for Day 12 manager analytics."""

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
from analytics import build_analytics  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "triage-test.db"
        shutil.copy2(str(PROJECT_ROOT / "data" / "triage.db"), str(self.db_path))
        self.original_db_path = app_module.DB_PATH
        app_module.DB_PATH = self.db_path
        app_module.app.config["TESTING"] = True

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

    def test_metrics_match_database(self):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        analytics = build_analytics(connection, "2026-12-21")
        total = connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        open_high = connection.execute(
            "SELECT COUNT(*) FROM alerts WHERE severity = 'high' "
            "AND status IN ('new', 'in_review')"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(analytics["totals"]["total"], total)
        self.assertGreaterEqual(total, 112)
        # Live lab state changes as cases are decided (e.g. Maria escalated
        # leaves 25 open high), so compare against the database itself.
        self.assertEqual(analytics["totals"]["open_high"], open_high)
        self.assertEqual(
            sum(bar["value"] for bar in analytics["ageing_bars"]),
            analytics["totals"]["open_alerts"],
        )
        self.assertEqual(analytics["rules"][0]["rule_name"],
                         "High-risk country transaction")

    def test_manager_can_view_analytics(self):
        manager = self.login("maria.garcia", "Demo-Mgr-2026!")
        page = manager.get("/analytics")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Queue health at a glance", html)
        self.assertIn("Rule performance", html)
        self.assertIn("Manager insights", html)

    def test_l1_cannot_view_analytics(self):
        alex = self.login("alex.morgan", "Demo-L1-2026!")
        self.assertEqual(alex.get("/analytics").status_code, 403)


if __name__ == "__main__":
    unittest.main()
