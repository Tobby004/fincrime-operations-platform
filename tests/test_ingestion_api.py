"""Tests for Days 13-14 API ingestion."""

import re
import shutil
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import app as app_module  # noqa: E402

os.environ["FINCRIME_API_KEY"] = "test-only-lab-key"  # ggignore
API_KEY = {"X-API-Key": "test-only-lab-key"}
PAYLOAD = {
    "external_id": "test-txn-001",
    "customer_id": 2,
    "txn_date": "2026-12-21",
    "direction": "credit",
    "amount_eur": 9500,
    "counterparty_name": "Cash deposit",
    "counterparty_country": "LT",
    "channel": "cash",
}


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    if not match:
        raise AssertionError("CSRF token not found")
    return match.group(1)


class IngestionApiTests(unittest.TestCase):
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

    def txn_count(self):
        connection = sqlite3.connect(str(self.db_path))
        count = connection.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        connection.close()
        return count

    def test_health_is_public(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["fictional_data"])

    def test_missing_api_key_rejected(self):
        response = self.client.post("/api/transactions", json=PAYLOAD)
        self.assertEqual(response.status_code, 401)

    def test_ingest_then_duplicate_ignored(self):
        before = self.txn_count()
        created = self.client.post(
            "/api/transactions", json=PAYLOAD, headers=API_KEY
        )
        self.assertEqual(created.status_code, 201)
        duplicate = self.client.post(
            "/api/transactions", json=PAYLOAD, headers=API_KEY
        )
        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.get_json()["status"], "duplicate_ignored")
        self.assertEqual(self.txn_count(), before + 1)

    def test_validation_errors_are_per_field(self):
        bad = dict(PAYLOAD, external_id="test-txn-bad", amount_eur=-5,
                   channel="pigeon", customer_id=9999)
        response = self.client.post(
            "/api/transactions", json=bad, headers=API_KEY
        )
        self.assertEqual(response.status_code, 422)
        fields = response.get_json()["fields"]
        self.assertIn("amount_eur", fields)
        self.assertIn("channel", fields)
        self.assertIn("customer_id", fields)

    def test_summary_requires_key_and_counts(self):
        self.assertEqual(self.client.get("/api/alerts/summary").status_code, 401)
        response = self.client.get("/api/alerts/summary", headers=API_KEY)
        self.assertEqual(response.status_code, 200)
        connection = sqlite3.connect(str(self.db_path))
        expected = connection.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
        connection.close()
        self.assertEqual(response.get_json()["total"], expected)

    def test_manager_can_open_api_docs(self):
        token = csrf_from(self.client.get("/login").get_data(as_text=True))
        self.client.post(
            "/login",
            data={"username": "maria.garcia", "password": "Demo-Mgr-2026!",
                  "csrf_token": token},
        )
        page = self.client.get("/api-docs")
        self.assertEqual(page.status_code, 200)
        self.assertIn("idempotent", page.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
