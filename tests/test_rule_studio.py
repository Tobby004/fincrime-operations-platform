"""Tests for Day 11 rule studio backtesting."""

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
from rule_studio import RULES, run_backtest  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class RuleStudioTests(unittest.TestCase):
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

    def backtest(self, code, params):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return run_backtest(connection, code, params)
        finally:
            connection.close()

    def test_defaults_reproduce_current_alert_customers(self):
        for code, rule in RULES.items():
            params = {key: value[1] for key, value in rule["params"].items()}
            result = self.backtest(code, params)
            self.assertEqual(result["delta"], 0, code)
            self.assertFalse(result["control_hit"], code)

    def test_raising_country_threshold_cuts_hits(self):
        result = self.backtest("HIGH_RISK_COUNTRY", {"min_amount": 5000})
        self.assertLess(result["hit_count"], result["current_customers"])
        self.assertEqual(result["hit_count"], 13)

    def test_backtest_creates_no_alerts(self):
        connection0 = sqlite3.connect(str(self.db_path))
        alerts_before = connection0.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        connection0.close()
        before = self.backtest("STRUCTURING", {
            "min_count": 3, "min_amount": 8000,
            "max_amount": 10000, "window_days": 7,
        })
        connection = sqlite3.connect(str(self.db_path))
        count = connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        connection.close()
        self.assertEqual(count, alerts_before)
        self.assertEqual(before["hit_count"], 9)

    def test_l1_can_view_but_not_run(self):
        alex = self.login("alex.morgan", "Demo-L1-2026!")
        page = alex.get("/rule-studio")
        self.assertEqual(page.status_code, 200)
        token = csrf_from(page.get_data(as_text=True))
        response = alex.post(
            "/rule-studio",
            data={"csrf_token": token, "rule_code": "STRUCTURING",
                  "action": "backtest"},
        )
        self.assertEqual(response.status_code, 403)

    def test_senior_saves_shadow_version_and_activates(self):
        sam = self.login("sam.okafor", "Demo-QA-2026!")
        token = csrf_from(
            sam.get("/rule-studio?rule_code=HIGH_RISK_COUNTRY").get_data(as_text=True)
        )
        sam.post(
            "/rule-studio",
            data={
                "csrf_token": token, "rule_code": "HIGH_RISK_COUNTRY",
                "action": "save", "min_amount": "5000",
                "rationale": "Backtest cuts 21 customers to 13, reducing noise.",
            },
        )
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        versions = connection.execute("SELECT * FROM rule_versions").fetchall()
        self.assertEqual(len(versions), 1)
        self.assertEqual(versions[0]["status"], "shadow")
        self.assertEqual(versions[0]["backtest_hits"], 13)
        token = csrf_from(sam.get("/rule-studio").get_data(as_text=True))
        sam.post(
            "/rule-studio/{}/activate".format(versions[0]["id"]),
            data={"csrf_token": token},
        )
        status = connection.execute(
            "SELECT status FROM rule_versions WHERE id = ?", (versions[0]["id"],)
        ).fetchone()[0]
        connection.close()
        self.assertEqual(status, "active")


if __name__ == "__main__":
    unittest.main()
