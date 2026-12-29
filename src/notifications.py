"""Notifications and smart assignment for the FinCrime Ops Lab.

Educational only, fictional data. Analysts get an inbox for assignments,
QA outcomes and feedback; managers can distribute unassigned alerts by
severity routing and current workload instead of leaving them unowned.
"""

from datetime import date, timedelta

# Severity routing: high-severity work goes to experienced staff first.
ROUTING = {
    "high": ("priya.shah", "sam.okafor"),
    "medium": ("alex.morgan", "priya.shah"),
    "low": ("alex.morgan", "priya.shah"),
}
ANALYSTS = ("alex.morgan", "priya.shah", "sam.okafor")


def ensure_notification_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            body TEXT NOT NULL DEFAULT '',
            link TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            read_at TEXT
        )
        """
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS demo_meta (key TEXT PRIMARY KEY, value TEXT)"
    )
    _seed_welcome(connection)
    connection.commit()


def _anchor_transaction_dates(connection):
    """Shift fictional transaction dates so the newest is yesterday.

    Runs once per database; preserves every gap in the story while stopping
    the demo data looking months old.
    """
    done = connection.execute(
        "SELECT value FROM demo_meta WHERE key = 'txn_dates_anchored'"
    ).fetchone()
    if done:
        return
    row = connection.execute("SELECT MAX(txn_date) FROM transactions").fetchone()
    if not row or not row[0]:
        return
    newest = date.fromisoformat(row[0])
    target = date.today() - timedelta(days=1)
    shift = (target - newest).days
    if shift > 0:
        connection.execute(
            "UPDATE transactions SET txn_date = date(txn_date, ?)",
            ("+{} days".format(shift),),
        )
    connection.execute(
        "INSERT INTO demo_meta (key, value) VALUES ('txn_dates_anchored', ?)",
        (date.today().isoformat(),),
    )


def _seed_welcome(connection):
    count = connection.execute("SELECT COUNT(*) FROM notifications").fetchone()[0]
    if count:
        return
    for username in ANALYSTS + ("maria.garcia", "james.wilson"):
        notify(
            connection, username, "welcome",
            "Welcome to FinCrime Ops",
            "Assignments, QA outcomes and feedback will appear here.",
            "/notifications",
        )


def notify(connection, username, kind, title, body="", link=""):
    if not username:
        return
    connection.execute(
        "INSERT INTO notifications (username, kind, title, body, link) "
        "VALUES (?, ?, ?, ?, ?)",
        (username, kind, title, body, link),
    )


def unread_count(connection, username):
    try:
        return connection.execute(
            "SELECT COUNT(*) FROM notifications "
            "WHERE username = ? AND read_at IS NULL",
            (username,),
        ).fetchone()[0]
    except Exception:
        return 0


def workload(connection):
    rows = connection.execute(
        """
        SELECT assigned_to, COUNT(*) AS open_count FROM alerts
        WHERE status IN ('new', 'in_review') AND assigned_to IS NOT NULL
        GROUP BY assigned_to
        """
    ).fetchall()
    counts = {name: 0 for name in ANALYSTS}
    for row in rows:
        if row[0] in counts:
            counts[row[0]] = row[1]
    return counts


def smart_assign(connection, actor, batch_size):
    """Distribute unassigned open alerts by severity + lightest workload.

    Returns (assigned_total, per_analyst_counts). Each analyst gets one
    summary notification rather than one per alert.
    """
    unassigned = connection.execute(
        """
        SELECT a.id, a.severity, a.rule_name, c.full_name
        FROM alerts a JOIN customers c ON c.id = a.customer_id
        WHERE a.status IN ('new', 'in_review') AND a.assigned_to IS NULL
        ORDER BY CASE a.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1
                 ELSE 2 END, a.score DESC, a.id
        LIMIT ?
        """,
        (batch_size,),
    ).fetchall()
    loads = workload(connection)
    per_analyst = {name: 0 for name in ANALYSTS}
    for alert in unassigned:
        candidates = ROUTING.get(alert["severity"], ANALYSTS)
        chosen = min(candidates, key=lambda name: loads[name])
        connection.execute(
            "UPDATE alerts SET assigned_to = ?, status = 'in_review' WHERE id = ?",
            (chosen, alert["id"]),
        )
        connection.execute(
            "INSERT INTO audit_log (alert_id, analyst, action, details) "
            "VALUES (?, ?, 'SMART_ASSIGNED', ?)",
            (alert["id"], actor,
             "Smart assignment to {} ({} severity, workload {})".format(
                 chosen, alert["severity"], loads[chosen])),
        )
        loads[chosen] += 1
        per_analyst[chosen] += 1
    for username, count in per_analyst.items():
        if count:
            notify(
                connection, username, "assignment",
                "{} new alert(s) assigned to you".format(count),
                "Smart assignment by {} balanced severity and workload.".format(actor),
                "/alerts?view=my_queue",
            )
    connection.commit()
    return len(unassigned), per_analyst
