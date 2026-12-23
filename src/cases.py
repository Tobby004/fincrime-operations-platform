"""L1/L2 investigation workflow, evidence checklist and senior QA.

Educational purpose only, fictional cases. The control being taught is
four-eyes: a high-severity closure or SAR escalation proposed by one person
must be approved by a different senior person before it becomes final.
"""

CHECKLIST_ITEMS = [
    ("profile_reviewed", "Customer profile and expected activity reviewed"),
    ("transactions_reviewed", "Alert transactions and account activity reviewed"),
    ("kyc_checked", "KYC/KYB documents and EDD status checked"),
    ("screening_checked", "Sanctions/PEP/adverse-media screening checked"),
    ("counterparty_checked", "Counterparties and network connections checked"),
    ("rationale_drafted", "Decision rationale drafted with evidence"),
]

REQUIRED_BY_SEVERITY = {
    "high": {key for key, _label in CHECKLIST_ITEMS},
    "medium": {
        "profile_reviewed", "transactions_reviewed", "kyc_checked",
        "screening_checked", "rationale_drafted",
    },
    "low": {"profile_reviewed", "transactions_reviewed", "rationale_drafted"},
}


def ensure_case_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS alert_workflow (
            alert_id INTEGER PRIMARY KEY,
            stage TEXT NOT NULL DEFAULT 'l1_triage'
                CHECK (stage IN ('l1_triage', 'l2_investigation', 'qa_review',
                                 'closed', 'escalated_sar')),
            disposition TEXT,
            decision_rationale TEXT,
            decided_by TEXT,
            qa_status TEXT NOT NULL DEFAULT 'not_required'
                CHECK (qa_status IN ('not_required', 'pending', 'approved', 'returned')),
            qa_by TEXT,
            qa_note TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS evidence_checklist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL,
            item_key TEXT NOT NULL,
            label TEXT NOT NULL,
            required INTEGER NOT NULL DEFAULT 1 CHECK (required IN (0, 1)),
            done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
            done_by TEXT,
            done_at TEXT,
            FOREIGN KEY (alert_id) REFERENCES alerts(id),
            UNIQUE (alert_id, item_key)
        )
        """
    )
    connection.commit()


def ensure_alert_workflow(connection, alert):
    ensure_case_tables(connection)
    stage = "l1_triage"
    if alert["status"] == "closed":
        stage = "closed"
    elif alert["status"] == "escalated":
        stage = "escalated_sar"
    connection.execute(
        "INSERT OR IGNORE INTO alert_workflow (alert_id, stage) VALUES (?, ?)",
        (alert["id"], stage),
    )
    required = REQUIRED_BY_SEVERITY.get(alert["severity"], set())
    for key, label in CHECKLIST_ITEMS:
        connection.execute(
            """
            INSERT OR IGNORE INTO evidence_checklist (
                alert_id, item_key, label, required
            ) VALUES (?, ?, ?, ?)
            """,
            (alert["id"], key, label, 1 if key in required else 0),
        )
    connection.commit()


def get_workflow(connection, alert):
    ensure_alert_workflow(connection, alert)
    workflow = connection.execute(
        "SELECT * FROM alert_workflow WHERE alert_id = ?", (alert["id"],)
    ).fetchone()
    checklist = connection.execute(
        "SELECT * FROM evidence_checklist WHERE alert_id = ? ORDER BY id",
        (alert["id"],),
    ).fetchall()
    required = [item for item in checklist if item["required"]]
    done_required = [item for item in required if item["done"]]
    return {
        "workflow": workflow,
        "checklist": checklist,
        "required_total": len(required),
        "required_done": len(done_required),
        "complete": len(done_required) == len(required),
        "missing": [item["label"] for item in required if not item["done"]],
    }
