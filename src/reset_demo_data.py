"""Reset the lab to clean fictional demo data for GitHub/hosting.

What this does, in order:
1. Copies the current database to a timestamped backup in data/
   (so your local test history is never lost).
2. Deletes data/triage.db and rebuilds it from src/init_db.py
   (60 fictional customers, 1,273 fictional transactions).
3. Runs src/detect_alerts.py to recreate the 112 educational alerts, all "new"
   and unassigned.
4. Verifies the result and scans every text value in the database
   for personal names, printing CLEAN only if none are found.

Run it from the project root:
    python3 src/reset_demo_data.py

The backup file and the database itself should not be committed to
GitHub - the .gitignore in the project root covers both.
"""

import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"

# Names that must never appear in the public demo data.
PERSONAL_NAMES = ["taiwo", "tobi", "fasuyi"]


def backup_current_database():
    if not DB_PATH.exists():
        print("No existing database found - nothing to back up.")
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = DB_PATH.parent / "triage-backup-{}.db".format(stamp)
    shutil.copy2(str(DB_PATH), str(backup_path))
    print("Backup saved: data/{}".format(backup_path.name))
    return backup_path


def run_script(name):
    result = subprocess.run(
        [sys.executable, str(BASE_DIR / "src" / name)],
        cwd=str(BASE_DIR),
    )
    if result.returncode != 0:
        raise SystemExit("{} failed - reset stopped.".format(name))


def verify():
    connection = sqlite3.connect(str(DB_PATH))
    try:
        counts = {}
        for table in ("customers", "transactions", "alerts"):
            counts[table] = connection.execute(
                "SELECT COUNT(*) FROM {}".format(table)
            ).fetchone()[0]

        not_new = connection.execute(
            "SELECT COUNT(*) FROM alerts WHERE status != 'new'"
        ).fetchone()[0]
        assigned = connection.execute(
            "SELECT COUNT(*) FROM alerts WHERE assigned_to IS NOT NULL"
        ).fetchone()[0]

        notes = 0
        audit = 0
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "case_notes" in tables:
            notes = connection.execute(
                "SELECT COUNT(*) FROM case_notes"
            ).fetchone()[0]
        if "audit_log" in tables:
            audit = connection.execute(
                "SELECT COUNT(*) FROM audit_log"
            ).fetchone()[0]

        # Scan every text value in every table for personal names.
        hits = []
        for table in sorted(tables):
            columns = [
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info({})".format(table)
                )
            ]
            for row in connection.execute(
                "SELECT * FROM {}".format(table)
            ):
                for column, value in zip(columns, row):
                    if isinstance(value, str):
                        lowered = value.lower()
                        for name in PERSONAL_NAMES:
                            if name in lowered:
                                hits.append(
                                    "{}.{}: {}".format(table, column, value)
                                )
    finally:
        connection.close()

    print("")
    print("Verification")
    print("  Customers:    {} (expected 60)".format(counts["customers"]))
    print("  Transactions: {} (expected 1273)".format(counts["transactions"]))
    print("  Alerts:       {} (expected 112)".format(counts["alerts"]))
    print("  Alerts not 'new': {}".format(not_new))
    print("  Alerts assigned:  {}".format(assigned))
    print("  Case notes: {} | Audit events: {}".format(notes, audit))

    ok = (
        counts == {"customers": 60, "transactions": 1273, "alerts": 112}
        and not_new == 0
        and assigned == 0
        and notes == 0
        and audit == 0
        and not hits
    )
    if hits:
        print("  Personal names found:")
        for hit in hits:
            print("    - {}".format(hit))
    print("")
    if ok:
        print("CLEAN - educational demo data verified. Dummy analyst: Alex Morgan.")
    else:
        print("NOT CLEAN - check the lines above before publishing.")
        raise SystemExit(1)


def main():
    backup_current_database()
    if DB_PATH.exists():
        DB_PATH.unlink()
        print("Old database removed.")
    run_script("init_db.py")
    run_script("detect_alerts.py")
    verify()


if __name__ == "__main__":
    main()
