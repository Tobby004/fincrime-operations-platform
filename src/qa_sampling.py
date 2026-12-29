"""QA sampling and analyst feedback for the FinCrime Ops Lab.

Educational only, fictional data. Real AML operations sample a percentage of
completed analyst decisions for independent quality review, score the decision,
evidence and rationale, and feed the result back to the analyst for coaching.
This module models that loop: sample -> review -> verdict -> feedback ->
analyst acknowledgement, with pass-rate reporting by analyst.
"""

import random
from datetime import date, timedelta

VERDICTS = ("pass", "needs_coaching", "fail")

# Fictional completed work seeded so a fresh demo has decisions to sample.
# (analyst, disposition, rationale)
_SEED_DECISIONS = [
    ("alex.morgan", "closed", "Salary credits match expected income; activity explained."),
    ("alex.morgan", "closed", "Rent and household spending pattern; no red flags remain."),
    ("alex.morgan", "closed", "Counterparty confirmed as employer payroll account."),
    ("priya.shah", "closed", "Source of funds evidenced by property sale documents."),
    ("priya.shah", "escalated", "Unexplained cash pattern; escalated for SAR consideration."),
    ("priya.shah", "closed", "Business turnover consistent with declared trading activity."),
    ("sam.okafor", "closed", "Name match cleared: date of birth and country differ."),
    ("sam.okafor", "escalated", "High-risk corridor with no credible explanation; escalated."),
    ("alex.morgan", "closed", "One-off inheritance credit supported by estate letter."),
    ("priya.shah", "closed", "Seasonal tourism income consistent with prior years."),
    ("alex.morgan", "closed", "Duplicate alert for activity already reviewed and closed."),
    ("sam.okafor", "closed", "Expected student funding from family, pattern stable."),
    ("priya.shah", "escalated", "Funnel pattern across unrelated senders; escalated."),
    ("alex.morgan", "closed", "Card spending abroad matches declared travel."),
    ("priya.shah", "closed", "Loan disbursement and repayments fully documented."),
    ("sam.okafor", "closed", "Dormant account reactivated for verified house purchase."),
    ("alex.morgan", "closed", "Marketplace payouts consistent with seller profile."),
    ("priya.shah", "closed", "Counterparty is a regulated payment institution; explained."),
]

# Historical QA reviews seeded so reporting has a track record on day one.
# (verdict, decision, evidence, rationale, feedback)
_SEED_REVIEWS = [
    ("pass", 5, 5, 4, "Clear rationale tied to payroll evidence. Keep this standard."),
    ("pass", 4, 4, 4, "Good review; cite the document reference next time."),
    ("needs_coaching", 3, 2, 3, "Decision reasonable but evidence checklist was thin. Check KYC before closing."),
    ("pass", 5, 4, 5, "Strong investigation and well-written conclusion."),
    ("pass", 4, 5, 4, "Escalation justified; chronology was easy to follow."),
    ("needs_coaching", 3, 3, 2, "Rationale too brief. Explain why the activity fits the profile."),
]


def ensure_qa_sampling_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS qa_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL REFERENCES alerts(id),
            analyst TEXT NOT NULL,
            sampled_by TEXT NOT NULL,
            sampled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'pending',
            verdict TEXT,
            decision_score INTEGER,
            evidence_score INTEGER,
            rationale_score INTEGER,
            feedback TEXT,
            reviewed_by TEXT,
            reviewed_at TEXT,
            acknowledged_at TEXT
        )
        """
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS qa_sample_meta (key TEXT PRIMARY KEY, value TEXT)"
    )
    _seed_completed_work(connection)
    connection.commit()


def _seed_completed_work(connection):
    """Seed fictional decided cases + historical QA reviews exactly once."""
    done = connection.execute(
        "SELECT value FROM qa_sample_meta WHERE key = 'seeded'"
    ).fetchone()
    if done:
        return
    # Pick low/medium alerts (never Maria's high structuring case) to complete.
    rows = connection.execute(
        """
        SELECT id FROM alerts
        WHERE status = 'new' AND severity IN ('low', 'medium')
        ORDER BY score ASC, id ASC LIMIT ?
        """,
        (len(_SEED_DECISIONS),),
    ).fetchall()
    if len(rows) < 6:
        return  # not enough alerts yet (detection not run); try again later
    today = date.today()
    for index, (row, (analyst, status, rationale)) in enumerate(
        zip(rows, _SEED_DECISIONS)
    ):
        alert_id = row[0]
        decided = (today - timedelta(days=1 + index % 9)).isoformat()
        connection.execute(
            "UPDATE alerts SET status = ?, assigned_to = ? WHERE id = ?",
            (status, analyst, alert_id),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO alert_workflow
                (alert_id, stage, disposition, decision_rationale, decided_by,
                 qa_status, updated_at)
            VALUES (?, ?, ?, ?, ?, 'not_required', ?)
            """,
            (
                alert_id,
                "closed" if status == "closed" else "escalated_sar",
                "proposed_close" if status == "closed" else "proposed_escalate_sar",
                rationale,
                analyst,
                decided,
            ),
        )
    # Historical reviewed samples on the first seeded decisions.
    for index, (verdict, d, e, r, feedback) in enumerate(_SEED_REVIEWS):
        alert_id = rows[index][0]
        analyst = _SEED_DECISIONS[index][0]
        reviewer = "sam.okafor" if analyst != "sam.okafor" else "maria.garcia"
        reviewed = (today - timedelta(days=1 + index)).isoformat()
        connection.execute(
            """
            INSERT INTO qa_samples
                (alert_id, analyst, sampled_by, status, verdict, decision_score,
                 evidence_score, rationale_score, feedback, reviewed_by,
                 reviewed_at, acknowledged_at)
            VALUES (?, ?, 'maria.garcia', 'reviewed', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (alert_id, analyst, verdict, d, e, r, feedback, reviewer,
             reviewed, reviewed),
        )
    connection.execute(
        "INSERT INTO qa_sample_meta (key, value) VALUES ('seeded', '1')"
    )


def decided_alerts(connection):
    """Alerts with a recorded analyst decision, eligible for sampling."""
    return connection.execute(
        """
        SELECT a.id, a.severity, a.rule_name, a.status, c.full_name,
               w.decided_by AS analyst, w.decision_rationale
        FROM alerts a
        JOIN customers c ON c.id = a.customer_id
        JOIN alert_workflow w ON w.alert_id = a.id
        WHERE a.status IN ('closed', 'escalated')
          AND w.decided_by IS NOT NULL AND w.decided_by != ''
        ORDER BY a.id
        """
    ).fetchall()


def draw_sample(connection, sampled_by, rate_percent, rng=None):
    """Randomly sample decided alerts not already pending review.

    Returns (sampled_count, eligible_count). Stratified lightly: every
    analyst with eligible work gets at least one case when the sample is
    large enough, mirroring how QA programmes avoid blind spots.
    """
    rng = rng or random.Random()
    eligible = [
        row for row in decided_alerts(connection)
        if row["analyst"] != sampled_by  # never sample your own decisions
    ]
    pending_ids = {
        r[0] for r in connection.execute(
            "SELECT alert_id FROM qa_samples WHERE status = 'pending'"
        )
    }
    pool = [row for row in eligible if row["id"] not in pending_ids]
    if not pool:
        return 0, len(eligible)
    target = max(1, round(len(pool) * rate_percent / 100))
    target = min(target, len(pool))
    rng.shuffle(pool)
    chosen, seen_analysts = [], set()
    for row in pool:  # first pass: one per analyst
        if len(chosen) >= target:
            break
        if row["analyst"] not in seen_analysts:
            chosen.append(row)
            seen_analysts.add(row["analyst"])
    for row in pool:  # fill the rest randomly
        if len(chosen) >= target:
            break
        if row not in chosen:
            chosen.append(row)
    for row in chosen:
        connection.execute(
            "INSERT INTO qa_samples (alert_id, analyst, sampled_by) VALUES (?, ?, ?)",
            (row["id"], row["analyst"], sampled_by),
        )
    connection.commit()
    return len(chosen), len(eligible)


def sample_rows(connection, status=None):
    query = """
        SELECT s.*, a.rule_name, a.severity, a.status AS alert_status,
               c.full_name, w.decision_rationale
        FROM qa_samples s
        JOIN alerts a ON a.id = s.alert_id
        JOIN customers c ON c.id = a.customer_id
        LEFT JOIN alert_workflow w ON w.alert_id = a.id
    """
    params = ()
    if status:
        query += " WHERE s.status = ?"
        params = (status,)
    query += " ORDER BY s.id DESC"
    return connection.execute(query, params).fetchall()


def qa_stats(connection):
    row = connection.execute(
        """
        SELECT COUNT(*) AS reviewed,
          COALESCE(SUM(verdict = 'pass'), 0) AS passed,
          COALESCE(SUM(verdict = 'needs_coaching'), 0) AS coaching,
          COALESCE(SUM(verdict = 'fail'), 0) AS failed,
          ROUND(AVG(decision_score), 1) AS avg_decision,
          ROUND(AVG(evidence_score), 1) AS avg_evidence,
          ROUND(AVG(rationale_score), 1) AS avg_rationale
        FROM qa_samples WHERE status = 'reviewed'
        """
    ).fetchone()
    pending = connection.execute(
        "SELECT COUNT(*) FROM qa_samples WHERE status = 'pending'"
    ).fetchone()[0]
    by_analyst = connection.execute(
        """
        SELECT analyst, COUNT(*) AS reviewed,
          COALESCE(SUM(verdict = 'pass'), 0) AS passed,
          ROUND(AVG((decision_score + evidence_score + rationale_score) / 3.0), 1)
            AS avg_score
        FROM qa_samples WHERE status = 'reviewed'
        GROUP BY analyst ORDER BY avg_score DESC
        """
    ).fetchall()
    return {"summary": row, "pending": pending, "by_analyst": by_analyst}
