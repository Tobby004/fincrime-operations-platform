"""Tests for login, CSRF and role-based access control.

Run from the project root:
    python -m unittest discover -s tests -v

The tests copy the fictional demo database to a temporary file, so they never
change the learner's local case history.
"""

import os
import re
import shutil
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
        raise AssertionError("CSRF token not found in page")
    return match.group(1)


class AuthRbacTests(unittest.TestCase):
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

    def login(self, username, password):
        page = self.client.get("/login")
        self.assertEqual(page.status_code, 200)
        token = csrf_from(page.get_data(as_text=True))
        return self.client.post(
            "/login",
            data={"username": username, "password": password, "csrf_token": token},
            follow_redirects=False,
        )

    def test_unauthenticated_user_is_redirected_to_login(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_wrong_password_is_rejected(self):
        response = self.login("alex.morgan", "wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertIn("Invalid username or password", response.get_data(as_text=True))

    def test_l1_can_work_cases_but_cannot_export_or_view_audit(self):
        response = self.login("alex.morgan", "Demo-L1-2026!")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/alerts").status_code, 200)
        self.assertEqual(self.client.get("/reports/alerts.csv").status_code, 403)
        self.assertEqual(self.client.get("/audit").status_code, 403)

    def test_auditor_is_read_only(self):
        self.login("james.wilson", "Demo-Audit-2026!")
        self.assertEqual(self.client.get("/audit").status_code, 200)
        self.assertEqual(self.client.get("/reports/alerts.csv").status_code, 200)
        page = self.client.get("/alerts/1")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Read-only for Auditor", page.get_data(as_text=True))
        token = csrf_from(self.client.get("/profile").get_data(as_text=True))
        response = self.client.post(
            "/alerts/1/note",
            data={"csrf_token": token, "note": "Auditor must not be able to write this note."},
        )
        self.assertEqual(response.status_code, 403)

    def test_manager_can_bulk_assign_but_cannot_decide(self):
        self.login("maria.garcia", "Demo-Mgr-2026!")
        self.assertEqual(self.client.get("/audit").status_code, 200)
        token = csrf_from(self.client.get("/alerts").get_data(as_text=True))
        response = self.client.post(
            "/alerts/1/decide",
            data={
                "csrf_token": token,
                "action": "close",
                "rationale": "Manager separation-of-duties test rationale.",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_post_without_csrf_token_is_rejected(self):
        self.login("alex.morgan", "Demo-L1-2026!")
        response = self.client.post(
            "/alerts/1/note",
            data={"note": "This note has no CSRF token and must be rejected."},
        )
        self.assertEqual(response.status_code, 400)

    def test_senior_can_view_audit_and_export(self):
        self.login("sam.okafor", "Demo-QA-2026!")
        audit = self.client.get("/audit")
        self.assertEqual(audit.status_code, 200)
        self.assertIn("Login", audit.get_data(as_text=True))
        self.assertEqual(self.client.get("/reports/alerts.csv").status_code, 200)

    def test_password_hashes_use_portable_pbkdf2(self):
        # Regression test: macOS Python 3.9 may lack hashlib.scrypt, which
        # Werkzeug uses by default. Demo hashes must stay pbkdf2.
        self.login("alex.morgan", "Demo-L1-2026!")
        import sqlite3
        connection = sqlite3.connect(str(self.db_path))
        try:
            hashes = [row[0] for row in connection.execute(
                "SELECT password_hash FROM users"
            )]
        finally:
            connection.close()
        self.assertEqual(len(hashes), 5)
        for password_hash in hashes:
            self.assertTrue(password_hash.startswith("pbkdf2:sha256:"))

    def test_logout_returns_to_login(self):
        self.login("alex.morgan", "Demo-L1-2026!")
        token = csrf_from(self.client.get("/").get_data(as_text=True))
        response = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.client.get("/").status_code, 302)


if __name__ == "__main__":
    unittest.main()
