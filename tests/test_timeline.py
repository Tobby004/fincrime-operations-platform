import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Path(self.tmp) / "triage.db"
        shutil.copy(ROOT / "data" / "triage.db", self.db)
        os.environ["FINCRIME_DB_PATH"] = str(self.db)
        for module in list(sys.modules):
            if module in ("app", "transactions", "auth", "cases", "kyc",
                          "screening", "sar", "rule_studio", "analytics",
                          "ingestion", "network", "customer_risk",
                          "detect_alerts", "qa_sampling", "notifications",
                          "timeline"):
                del sys.modules[module]
        import app as app_module

        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()
        page = self.client.get("/login")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        self.client.post("/login", data={
            "csrf_token": token, "username": "alex.morgan",
            "password": "Demo-L1-2026!",
        })

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_maria_timeline_merges_sources(self):
        page = self.client.get("/customers/2")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Case timeline", page.data)
        self.assertIn(b"Possible structuring", page.data)
        self.assertIn(b"Account opened", page.data)
        self.assertIn(b"RFI", page.data)

    def test_timeline_sorted_newest_first(self):
        from timeline import customer_timeline
        import sqlite3

        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        events = customer_timeline(conn, 2)
        whens = [e["when"] for e in events]
        self.assertEqual(whens, sorted(whens, reverse=True))
        kinds = {e["kind"] for e in events}
        self.assertTrue({"alert", "transaction", "account"} <= kinds)

    def test_control_customer_timeline_loads(self):
        page = self.client.get("/customers/1")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Case timeline", page.data)

    def test_timeline_renders_in_body_after_account_activity(self):
        # Regression: the timeline section was once placed inside the
        # {% block title %} block, so it landed in <title> and never
        # showed on the page even though the text was in the HTML.
        page = self.client.get("/customers/2")
        self.assertEqual(page.status_code, 200)
        html = page.data.decode("utf-8")
        title_end = html.index("</title>")
        self.assertNotIn("Case timeline", html[:title_end])
        self.assertGreater(html.index('id="timeline"'), title_end)
        self.assertGreater(html.index('id="timeline"'),
                           html.index("Account activity"))


if __name__ == "__main__":
    unittest.main()
