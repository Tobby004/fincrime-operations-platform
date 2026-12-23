"""Tests for running detection from the Rule library UI."""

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
from detect_alerts import run_detection  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class DetectionUiTests(unittest.TestCase):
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

    def test_run_detection_is_idempotent(self):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        # Simulate an API-ingested cash deposit changing Maria's totals:
        # evidence text changes, but no duplicate alert may be created.
        connection.execute(
            "INSERT INTO transactions (customer_id, txn_date, direction, "
            "amount_eur, counterparty_name, counterparty_country, channel, "
            "description) VALUES (2, '2026-12-21', 'credit', 9500, "
            "'Cash deposit', 'LT', 'cash', 'Simulator fictional transaction')"
        )
        connection.commit()
        before = connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        created, total = run_detection(connection)
        connection.close()
        self.assertEqual(created, 0)
        self.assertEqual(total, before)

    def test_rule_library_has_no_terminal_instruction(self):
        alex = self.login("alex.morgan", "Demo-L1-2026!")
        html = alex.get("/rules").get_data(as_text=True)
        self.assertNotIn("python src/detect_alerts.py", html)
        self.assertNotIn("Run detection", html)  # L1 cannot run it

    def test_l2_can_run_detection_from_ui(self):
        priya = self.login("priya.shah", "Demo-L2-2026!")
        page = priya.get("/rules")
        self.assertIn("Run detection", page.get_data(as_text=True))
        token = csrf_from(page.get_data(as_text=True))
        response = priya.post(
            "/rules/run", data={"csrf_token": token}, follow_redirects=True
        )
        self.assertIn(
            "no new alerts", response.get_data(as_text=True)
        )


if __name__ == "__main__":
    unittest.main()
