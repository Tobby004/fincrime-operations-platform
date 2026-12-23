"""Tests for Day 7 counterparty network graph."""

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
from network import build_network  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class NetworkTests(unittest.TestCase):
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

    def network(self, customer_id):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return build_network(connection, customer_id)
        finally:
            connection.close()

    def test_high_alert_customer_has_shared_connections(self):
        network = self.network(15)  # Wiktor Weber
        self.assertTrue(network["parties"])
        self.assertTrue(network["shared"])
        self.assertGreaterEqual(network["shared"][0]["open_alerts"], 4)
        kinds = {node["kind"] for node in network["nodes"]}
        self.assertEqual(kinds, {"customer", "counterparty", "shared_customer"})

    def test_ahmed_network_flags_asia_trading(self):
        network = self.network(5)
        asia = [
            party for party in network["parties"]
            if party["counterparty_name"] == "Asia Trading Company"
        ][0]
        self.assertTrue(asia["high_risk_country"])

    def test_control_customer_has_no_shared_risk_connections(self):
        network = self.network(1)  # Jonas Petrauskas
        self.assertEqual(network["shared"], [])

    def test_network_page_renders_svg_and_insights(self):
        self.login()
        page = self.client.get("/network?customer_id=15")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Wiktor Weber", html)
        self.assertIn("network-svg", html)
        self.assertIn("Investigator insights", html)
        self.assertIn("Shared-customer connections", html)

    def test_unknown_customer_is_404(self):
        self.login()
        self.assertEqual(
            self.client.get("/network?customer_id=9999").status_code, 404
        )


if __name__ == "__main__":
    unittest.main()
