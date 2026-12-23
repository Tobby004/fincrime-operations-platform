"""Tests for Week 2 Day 6: 12 transaction-monitoring typologies."""

import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import app as app_module  # noqa: E402
import detect_alerts  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class TypologyTests(unittest.TestCase):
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

    def login(self):
        token = csrf_from(self.client.get("/login").get_data(as_text=True))
        self.client.post(
            "/login",
            data={
                "username": "alex.morgan",
                "password": "Demo-L1-2026!",
                "csrf_token": token,
            },
        )

    def new_alerts(self):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        alerts = []
        try:
            cursor = connection.cursor()
            for customer in detect_alerts.get_customers(cursor):
                transactions = detect_alerts.get_transactions(cursor, customer["id"])
                for detector in detect_alerts.NEW_DETECTORS:
                    alerts.extend(detector(customer, transactions))
        finally:
            connection.close()
        return alerts

    def test_catalog_has_twelve_unique_rules(self):
        codes = [rule["code"] for rule in detect_alerts.RULE_CATALOG]
        self.assertEqual(len(codes), 12)
        self.assertEqual(len(set(codes)), 12)

    def test_every_new_typology_fires_on_fictional_data(self):
        counts = Counter(alert["rule_code"] for alert in self.new_alerts())
        for code in (
            "INCOME_MISMATCH", "CASH_INTENSITY", "VELOCITY_SPIKE",
            "FUNNEL_ACCOUNT", "LARGE_CLUSTER", "GEOGRAPHIC_SPREAD",
            "COUNTERPARTY_CONCENTRATION",
        ):
            self.assertGreaterEqual(counts[code], 1, code)
        self.assertEqual(sum(counts.values()), 40)

    def test_control_customer_has_no_new_alerts_and_maria_has_two(self):
        alerts = self.new_alerts()
        self.assertEqual([a for a in alerts if a["customer_id"] == 1], [])
        maria_codes = {a["rule_code"] for a in alerts if a["customer_id"] == 2}
        self.assertEqual(maria_codes, {"INCOME_MISMATCH", "CASH_INTENSITY"})

    def test_new_alert_evidence_is_unique_for_deduplication(self):
        keys = [
            (a["customer_id"], a["rule_code"], a["evidence"])
            for a in self.new_alerts()
        ]
        self.assertEqual(len(keys), len(set(keys)))

    def test_rule_library_page_lists_all_typologies(self):
        self.login()
        page = self.client.get("/rules")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("12 typologies", html)
        for rule in detect_alerts.RULE_CATALOG:
            self.assertIn(rule["name"], html)


if __name__ == "__main__":
    unittest.main()
