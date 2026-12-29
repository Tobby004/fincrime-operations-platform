import os
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class QaSamplingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Path(self.tmp) / "triage.db"
        shutil.copy(ROOT / "data" / "triage.db", self.db)
        os.environ["FINCRIME_DB_PATH"] = str(self.db)
        for module in list(sys.modules):
            if module in ("app", "qa_sampling", "auth", "cases", "kyc", "screening", "sar", "rule_studio", "analytics", "ingestion", "network", "customer_risk", "detect_alerts"):
                del sys.modules[module]
        import app as app_module

        self.app_module = app_module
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
        page = self.client.get("/qa-sampling")
        match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
        return page, (match.group(1).decode() if match else token)

    def test_seeded_decisions_and_reviews_exist(self):
        page, _ = self.login("maria.garcia", "Demo-Mgr-2026!")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"QA sampling", page.data)
        conn = sqlite3.connect(self.db)
        decided = conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE status IN ('closed','escalated')"
        ).fetchone()[0]
        reviewed = conn.execute(
            "SELECT COUNT(*) FROM qa_samples WHERE status='reviewed'"
        ).fetchone()[0]
        self.assertGreaterEqual(decided, 18)
        self.assertGreaterEqual(reviewed, 6)

    def test_draw_review_acknowledge_flow(self):
        page, token = self.login("maria.garcia", "Demo-Mgr-2026!")
        response = self.client.post("/qa-sampling/draw", data={
            "csrf_token": token, "rate": "25",
        }, follow_redirects=True)
        self.assertIn(b"QA sample drawn", response.data)
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        sample = conn.execute(
            "SELECT * FROM qa_samples WHERE status='pending' LIMIT 1"
        ).fetchone()
        self.assertIsNotNone(sample)
        page = self.client.get("/qa-sampling")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        response = self.client.post(
            "/qa-sampling/{}/review".format(sample["id"]),
            data={
                "csrf_token": token, "verdict": "pass",
                "decision_score": "5", "evidence_score": "4",
                "rationale_score": "4",
                "feedback": "Solid decision with clear evidence trail.",
            }, follow_redirects=True)
        self.assertIn(b"QA review submitted", response.data)
        # Analyst sees feedback and acknowledges it.
        page = self.client.get("/qa-sampling")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        self.client.post("/logout", data={"csrf_token": token})
        passwords = {
            "alex.morgan": "Demo-L1-2026!",
            "priya.shah": "Demo-L2-2026!",
            "sam.okafor": "Demo-QA-2026!",
        }
        page, token = self.login(sample["analyst"], passwords[sample["analyst"]])
        self.assertIn(b"Solid decision with clear evidence trail.", page.data)
        response = self.client.post(
            "/qa-sampling/{}/acknowledge".format(sample["id"]),
            data={"csrf_token": token}, follow_redirects=True)
        self.assertIn(b"Feedback acknowledged", response.data)

    def test_l1_cannot_draw_sample(self):
        page, token = self.login("alex.morgan", "Demo-L1-2026!")
        self.assertEqual(page.status_code, 200)  # feedback view allowed
        response = self.client.post("/qa-sampling/draw", data={
            "csrf_token": token, "rate": "25",
        })
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
