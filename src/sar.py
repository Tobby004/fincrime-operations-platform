"""Fictional SAR-style report builder.

Educational purpose only. These are teaching drafts built from fictional
cases. They are never filed anywhere and must never be used for real
suspicious-activity reporting.
"""

REPORT_FIELDS = [
    ("subject_summary", "Subject summary"),
    ("activity_summary", "Suspicious activity summary"),
    ("chronology", "Chronology"),
    ("red_flags", "Red flags / typology indicators"),
    ("customer_explanation", "Customer explanation / RFI outcome"),
    ("investigation_steps", "Investigation steps taken"),
    ("conclusion", "Conclusion and recommendation"),
]


def ensure_sar_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sar_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reference TEXT NOT NULL UNIQUE,
            alert_id INTEGER NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'approved', 'filed_lab')),
            subject_summary TEXT NOT NULL,
            activity_summary TEXT NOT NULL,
            chronology TEXT NOT NULL,
            red_flags TEXT NOT NULL,
            customer_explanation TEXT NOT NULL,
            investigation_steps TEXT NOT NULL,
            conclusion TEXT NOT NULL,
            created_by TEXT NOT NULL,
            approved_by TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
        """
    )
    connection.commit()


def _money(value):
    return "EUR {:,.2f}".format(value or 0)


def generate_draft(connection, alert_id, created_by):
    ensure_sar_tables(connection)
    existing = connection.execute(
        "SELECT * FROM sar_reports WHERE alert_id = ?", (alert_id,)
    ).fetchone()
    if existing is not None:
        return existing, False

    alert = connection.execute(
        """
        SELECT a.*, c.full_name, c.residence_country,
               c.occupation, c.risk_rating, c.pep_flag, c.account_opened,
               c.expected_monthly_income_eur
        FROM alerts a JOIN customers c ON c.id = a.customer_id
        WHERE a.id = ?
        """,
        (alert_id,),
    ).fetchone()
    if alert is None:
        return None, False

    transactions = connection.execute(
        "SELECT * FROM transactions WHERE customer_id = ? ORDER BY txn_date, id",
        (alert["customer_id"],),
    ).fetchall()
    credits = sum(t["amount_eur"] for t in transactions if t["direction"] == "credit")
    debits = sum(t["amount_eur"] for t in transactions if t["direction"] == "debit")
    cash = sum(
        t["amount_eur"] for t in transactions if t["channel"] == "cash"
    )
    chronology = "\n".join(
        "- {}: {} {} via {} with {} ({}) — {}".format(
            t["txn_date"], t["direction"], _money(t["amount_eur"]),
            t["channel"].replace("_", " "), t["counterparty_name"],
            t["counterparty_country"], t["description"],
        )
        for t in transactions[-12:]
    ) or "- No transactions recorded."

    kyc_text = "KYC profile not recorded."
    try:
        kyc = connection.execute(
            "SELECT * FROM customer_kyc_profiles WHERE customer_id = ?",
            (alert["customer_id"],),
        ).fetchone()
        if kyc is not None:
            outstanding = connection.execute(
                "SELECT COUNT(*) FROM kyc_documents WHERE customer_id = ? "
                "AND status != 'verified'",
                (alert["customer_id"],),
            ).fetchone()[0]
            kyc_text = (
                "{} review, {} documents outstanding, next periodic review {}."
                .format(kyc["due_diligence_level"], outstanding, kyc["next_review_date"])
            )
    except Exception:
        pass

    rfi_text = "No RFI recorded for this customer."
    try:
        rfis = connection.execute(
            "SELECT * FROM rfis WHERE customer_id = ? ORDER BY id",
            (alert["customer_id"],),
        ).fetchall()
        if rfis:
            rfi_text = "\n".join(
                "- RFI #{} [{}]: {}{}".format(
                    r["id"], r["status"], r["question"],
                    " Response: " + r["response"] if r["response"] else " No response recorded.",
                )
                for r in rfis
            )
    except Exception:
        pass

    screening_text = "No screening hits recorded."
    try:
        hits = connection.execute(
            "SELECT * FROM screening_hits WHERE subject_name = ? ORDER BY id",
            (alert["full_name"],),
        ).fetchall()
        if hits:
            screening_text = "; ".join(
                "{} {} hit, confidence {}, status {}".format(
                    h["list_type"], h["matched_name"],
                    h["confidence_score"], h["status"],
                )
                for h in hits
            )
    except Exception:
        pass

    notes = connection.execute(
        "SELECT analyst, note, created_at FROM case_notes WHERE alert_id = ? ORDER BY id",
        (alert_id,),
    ).fetchall()
    notes_text = "\n".join(
        "- {} ({}): {}".format(n["created_at"], n["analyst"], n["note"])
        for n in notes
    ) or "- No case notes recorded."

    workflow_text = "Workflow record not available."
    try:
        workflow = connection.execute(
            "SELECT * FROM alert_workflow WHERE alert_id = ?", (alert_id,)
        ).fetchone()
        if workflow is not None:
            workflow_text = (
                "Stage {}, QA status {}, proposed by {}, QA by {}. "
                "Analyst rationale: {}".format(
                    workflow["stage"], workflow["qa_status"],
                    workflow["decided_by"] or "not recorded",
                    workflow["qa_by"] or "not recorded",
                    workflow["decision_rationale"] or "not recorded",
                )
            )
    except Exception:
        pass

    count = connection.execute("SELECT COUNT(*) FROM sar_reports").fetchone()[0]
    reference = "LAB-SAR-2026-{:04d}".format(count + 1)
    subject = (
        "{} is a fictional customer resident in {}, occupation {}, "
        "account opened {}, KYC risk rating {}, PEP: {}. Expected monthly "
        "income {}. {}".format(
            alert["full_name"], alert["residence_country"], alert["occupation"],
            alert["account_opened"], alert["risk_rating"],
            "yes" if alert["pep_flag"] else "no",
            _money(alert["expected_monthly_income_eur"]), kyc_text,
        )
    )
    activity = (
        "Alert #{} ({}, severity {}, score {}) fired because: {} "
        "Evidence: {} Total recorded credits {}, debits {}, cash deposits {}."
        .format(
            alert["id"], alert["rule_name"], alert["severity"], alert["score"],
            alert["reason"], alert["evidence"],
            _money(credits), _money(debits), _money(cash),
        )
    )
    red_flags = (
        "- Typology: {}\n- {}\n- Activity compared with expected income "
        "requires explanation.\n- Screening: {}".format(
            alert["rule_name"], alert["evidence"], screening_text
        )
    )
    steps = (
        "Customer profile, transactions, KYC/EDD, screening and counterparty "
        "network reviewed through the evidence checklist.\n{}\nCase notes:\n{}"
        .format(workflow_text, notes_text)
    )
    conclusion = (
        "On the fictional evidence available, the activity remains "
        "unexplained and is recommended for SAR-style reporting in this "
        "educational lab only. This draft is not a real filing and must be "
        "reviewed and approved by a different senior person."
    )
    cursor = connection.execute(
        """
        INSERT INTO sar_reports (
            reference, alert_id, customer_id, subject_summary,
            activity_summary, chronology, red_flags, customer_explanation,
            investigation_steps, conclusion, created_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            reference, alert_id, alert["customer_id"], subject, activity,
            chronology, red_flags, rfi_text, steps, conclusion, created_by,
        ),
    )
    connection.commit()
    report = connection.execute(
        "SELECT * FROM sar_reports WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return report, True


def render_case_pack(report, alert, customer):
    lines = [
        "# {} — Fictional SAR-style report (educational lab only)".format(
            report["reference"]
        ),
        "",
        "> Fictional data. Not a real SAR/STR. Never file this document.",
        "",
        "- Status: {}".format(report["status"]),
        "- Alert: #{} — {}".format(alert["id"], alert["rule_name"]),
        "- Customer: {} (# {})".format(customer["full_name"], customer["id"]),
        "- Created by: {}".format(report["created_by"]),
        "- Approved by: {}".format(report["approved_by"] or "not approved yet"),
        "",
    ]
    for field, label in REPORT_FIELDS:
        lines.extend(["## {}".format(label), "", report[field], ""])
    return "\n".join(lines)
