import os, re, shutil, sqlite3, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

class WatchlistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, "t.db")
        shutil.copy(ROOT / "data" / "triage.db", self.db)
        os.environ["FINCRIME_DB_PATH"] = self.db
        for m in list(sys.modules):
            if m in ("app","auth","screening"): del sys.modules[m]
        import app as app_module
        app_module.app.config["TESTING"] = True
        self.client = app_module.app.test_client()
    def login(self, u, p):
        r = self.client.get("/login"); token = re.search(r'name="csrf_token" value="([^"]+)"', r.get_data(as_text=True)).group(1)
        return self.client.post("/login", data={"username":u,"password":p,"csrf_token":token})
    def csrf(self, path="/watchlist"):
        r = self.client.get(path); return r, re.search(r'name="csrf_token" value="([^"]+)"', r.get_data(as_text=True)).group(1)
    def test_manager_adds_entry_and_rescreens(self):
        self.login("maria.garcia", "Demo-Mgr-2026!")
        r, token = self.csrf()
        self.assertIn("Asia Trading Company", r.get_data(as_text=True))
        r = self.client.post("/watchlist/add", data={"csrf_token":token,"full_name":"Tomas Novak","entry_type":"pep","country":"LT","birth_year":"","aliases":"","notes":"Fictional test"}, follow_redirects=True)
        self.assertIn("re-screened", r.get_data(as_text=True))
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM watchlist_entries WHERE full_name='Tomas Novak'").fetchone()[0], 1)
    def test_l1_cannot_manage(self):
        self.login("alex.morgan", "Demo-L1-2026!")
        r, token = self.csrf()
        self.assertIn("can view the watchlist", r.get_data(as_text=True))
        r = self.client.post("/watchlist/add", data={"csrf_token":token,"full_name":"Bad Actor","entry_type":"pep","country":"LT"})
        self.assertEqual(r.status_code, 403)
    def test_deactivate_and_import(self):
        self.login("sam.okafor", "Demo-QA-2026!")
        r, token = self.csrf()
        r = self.client.post("/watchlist/import", data={"csrf_token":token,"csv_text":"full_name,entry_type,country\nEva Dubois,adverse_media,FR\nBad Row,wrong,FR"}, follow_redirects=True)
        self.assertIn("1 added, 2 skipped", r.get_data(as_text=True))

if __name__ == "__main__":
    unittest.main()
