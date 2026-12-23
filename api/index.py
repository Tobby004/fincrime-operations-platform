"""Vercel entry point for the educational FinCrime Ops demo.

Serverless filesystems are read-only except /tmp, so the fictional
demo database is built in /tmp on cold start. It is resettable by
design: a new instance starts again from clean fictional data.
"""

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))

DB_PATH = Path(os.environ.get("FINCRIME_DB_PATH", "/tmp/fincrime-triage.db"))
os.environ["FINCRIME_DB_PATH"] = str(DB_PATH)


def bootstrap_database():
    if DB_PATH.exists():
        return
    import init_db
    from detect_alerts import run_detection

    init_db.main(DB_PATH)
    connection = sqlite3.connect(str(DB_PATH))
    connection.row_factory = sqlite3.Row
    try:
        run_detection(connection)
    finally:
        connection.close()


bootstrap_database()

from app import app  # noqa: E402,F401
