import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class TransactionExplorerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = Path(self.tmp) / "triage.db"
        shutil.copy(ROOT / "data" / "triage.db", self.db)
        os.environ["FINCRIME_DB_PATH"] = str(self.db)
        for module in list(sys.modules):
            if module in ("app", "transactions", "auth", "cases", "kyc",
                          "screening", "sar", "rule_studio", "analytics",
                          "ingestion", "network", "customer_risk",
                          "detect_alerts", "qa_sampling"):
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

    def test_explorer_lists_all_transactions(self):
        page = self.client.get("/transactions")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Transaction explorer", page.data)
        self.assertIn(b"1273", page.data)

    def test_filters_narrow_results(self):
        page = self.client.get("/transactions?customer=2&channel=cash")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Maria Silva", page.data)
        self.assertIn(b"38,400", page.data)

    def test_high_risk_filter(self):
        page = self.client.get("/transactions?high_risk=1")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"High-risk", page.data)

    def test_amount_filter_and_pagination(self):
        page = self.client.get("/transactions?min_amount=10000&sort=amount_desc")
        self.assertEqual(page.status_code, 200)
        page2 = self.client.get("/transactions?page=2")
        self.assertIn(b"Page 2 of", page2.data)


if __name__ == "__main__":
    unittest.main()
