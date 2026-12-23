"""Tests for Day 4 KYC/KYB, UBO, EDD and RFI workflow."""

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


class KycRfiTests(unittest.TestCase):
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

    def query(self, sql, parameters=()):
        connection = sqlite3.connect(str(self.db_path))
        connection.row_factory = sqlite3.Row
        try:
            return connection.execute(sql, parameters).fetchall()
        finally:
            connection.close()

    def test_kyc_queue_and_maria_edd_gap(self):
        self.login()
        page = self.client.get("/kyc?level=EDD")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("KYC / KYB queue", html)
        self.assertIn("Maria Silva", html)
        profile = self.query(
            "SELECT * FROM customer_kyc_profiles WHERE customer_id = 2"
        )[0]
        self.assertEqual(profile["due_diligence_level"], "EDD")
        missing = self.query(
            "SELECT * FROM kyc_documents WHERE customer_id = 2 AND status != 'verified'"
        )
        self.assertTrue(any(row["document_type"] == "source_of_funds" for row in missing))

    def test_jonas_control_is_complete_cdd(self):
        self.login()
        page = self.client.get("/customers/1")
        html = page.get_data(as_text=True)
        self.assertIn("100% complete", html)
        self.assertIn("CDD", html)

    def test_business_customer_has_ubo_ownership(self):
        self.login()
        # Ahmed Khan is an import business owner.
        page = self.client.get("/customers/5")
        html = page.get_data(as_text=True)
        self.assertIn("Beneficial owners (UBO)", html)
        self.assertIn("100.0% accounted for", html)
        ubos = self.query("SELECT * FROM ubos WHERE customer_id = 5")
        self.assertEqual(sum(row["ownership_percent"] for row in ubos), 100)

    def test_document_update_and_auditor_read_only(self):
        self.login()
        document = self.query(
            "SELECT * FROM kyc_documents WHERE customer_id = 2 AND document_type = 'source_of_funds'"
        )[0]
        token = csrf_from(self.client.get("/customers/2").get_data(as_text=True))
        response = self.client.post(
            "/customers/2/kyc/documents/{}".format(document["id"]),
            data={"csrf_token": token, "status": "verified"},
        )
        self.assertEqual(response.status_code, 302)
        updated = self.query(
            "SELECT * FROM kyc_documents WHERE id = ?", (document["id"],)
        )[0]
        self.assertEqual(updated["status"], "verified")
        self.assertEqual(updated["verified_by"], "alex.morgan")

        auditor = app_module.app.test_client()
        token = csrf_from(auditor.get("/login").get_data(as_text=True))
        auditor.post(
            "/login",
            data={
                "username": "james.wilson",
                "password": "Demo-Audit-2026!",
                "csrf_token": token,
            },
        )
        token = csrf_from(auditor.get("/customers/2").get_data(as_text=True))
        response = auditor.post(
            "/customers/2/kyc/documents/{}".format(document["id"]),
            data={"csrf_token": token, "status": "missing"},
        )
        self.assertEqual(response.status_code, 403)

    def test_rfi_lifecycle_create_respond_close(self):
        self.login()
        token = csrf_from(self.client.get("/customers/2").get_data(as_text=True))
        response = self.client.post(
            "/customers/2/rfis",
            data={
                "csrf_token": token,
                "subject": "Explain November cash deposits",
                "question": "Please explain the source of each November cash deposit.",
                "priority": "high",
                "due_date": "2026-12-27",
            },
        )
        self.assertEqual(response.status_code, 302)
        rfi = self.query(
            "SELECT * FROM rfis WHERE subject = 'Explain November cash deposits'"
        )[0]
        self.assertEqual(rfi["status"], "waiting")

        # Cannot close before a response is recorded.
        token = csrf_from(self.client.get("/rfis").get_data(as_text=True))
        self.client.post(
            "/rfis/{}/close".format(rfi["id"]), data={"csrf_token": token}
        )
        self.assertEqual(
            self.query("SELECT status FROM rfis WHERE id = ?", (rfi["id"],))[0]["status"],
            "waiting",
        )

        token = csrf_from(self.client.get("/rfis").get_data(as_text=True))
        self.client.post(
            "/rfis/{}/respond".format(rfi["id"]),
            data={
                "csrf_token": token,
                "response": "Fictional customer provided a signed source-of-funds statement.",
            },
        )
        self.assertEqual(
            self.query("SELECT status FROM rfis WHERE id = ?", (rfi["id"],))[0]["status"],
            "received",
        )
        token = csrf_from(self.client.get("/rfis?status=received").get_data(as_text=True))
        self.client.post(
            "/rfis/{}/close".format(rfi["id"]), data={"csrf_token": token}
        )
        self.assertEqual(
            self.query("SELECT status FROM rfis WHERE id = ?", (rfi["id"],))[0]["status"],
            "closed",
        )


if __name__ == "__main__":
    unittest.main()
