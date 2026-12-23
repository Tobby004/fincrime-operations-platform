"""Tests for Day 3 Customer 360.

Run from the project root:
    python -m unittest discover -s tests -v
"""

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
from customer_risk import build_customer_360  # noqa: E402


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class Customer360Tests(unittest.TestCase):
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

    def login(self, username="alex.morgan", password="Demo-L1-2026!"):
        token = csrf_from(self.client.get("/login").get_data(as_text=True))
        response = self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
        )
        self.assertEqual(response.status_code, 302)

    def customer360(self, customer_id):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            customer = connection.execute(
                "SELECT * FROM customers WHERE id = ?", (customer_id,)
            ).fetchone()
            transactions = connection.execute(
                "SELECT * FROM transactions WHERE customer_id = ? ORDER BY txn_date, id",
                (customer_id,),
            ).fetchall()
            alerts = connection.execute(
                "SELECT * FROM alerts WHERE customer_id = ?", (customer_id,)
            ).fetchall()
        finally:
            connection.close()
        return build_customer_360(customer, transactions, alerts)

    def test_control_customer_scores_low(self):
        result = self.customer360(1)  # Jonas: salary/rent/groceries control case
        self.assertEqual(result["band"], "low")
        self.assertLess(result["score"], 35)
        self.assertAlmostEqual(
            result["expected_vs_actual"]["income_multiple"], 1.01, places=2
        )

    def test_structuring_customer_scores_high_with_reasons(self):
        result = self.customer360(2)  # Maria: repeated cash just below 10,000
        self.assertEqual(result["band"], "high")
        self.assertGreaterEqual(result["score"], 60)
        labels = [factor["label"] for factor in result["factors"]]
        self.assertIn("Cash intensity", labels)
        self.assertIn("Peak month vs expected income", labels)
        self.assertEqual(
            result["score"],
            min(100, sum(factor["points"] for factor in result["factors"])),
        )

    def test_customer_360_page_shows_all_sections(self):
        self.login()
        page = self.client.get("/customers/2")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for text in (
            "Customer 360",
            "Why this customer scores",
            "Expected vs actual",
            "Monthly credits and debits",
            "Who they transact with",
            "Linked alerts",
            "Maria Silva",
        ):
            self.assertIn(text, html)

    def test_auditor_can_view_customer_360(self):
        self.login("james.wilson", "Demo-Audit-2026!")
        self.assertEqual(self.client.get("/customers/1").status_code, 200)

    def test_unknown_customer_is_404(self):
        self.login()
        self.assertEqual(self.client.get("/customers/9999").status_code, 404)


if __name__ == "__main__":
    unittest.main()
