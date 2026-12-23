import argparse
import sqlite3
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"
FINAL_STATUSES = {"closed", "escalated"}


def connect():
    if not DB_PATH.exists():
        raise SystemExit(
            "Database not found. Run python3 src/init_db.py, "
            "then python3 src/detect_alerts.py"
        )

    connection = sqlite3.connect(str(DB_PATH))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def create_case_tables(cursor):
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS case_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL,
            analyst TEXT NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL,
            analyst TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
    """
    )


def get_alert(cursor, alert_id):
    alert = cursor.execute(
        """
        SELECT
            a.*,
            c.full_name,
            c.residence_country,
            c.occupation,
            c.risk_rating,
            c.pep_flag,
            c.account_opened,
            c.expected_monthly_income_eur
        FROM alerts AS a
        JOIN customers AS c ON c.id = a.customer_id
        WHERE a.id = ?
        """,
        (alert_id,),
    ).fetchone()

    if alert is None:
        raise SystemExit("Alert {} does not exist.".format(alert_id))

    return alert


def require_open(alert):
    if alert["status"] in FINAL_STATUSES:
        raise SystemExit(
            "Alert {} is already {} and cannot be changed.".format(
                alert["id"], alert["status"]
            )
        )


def require_text(value, field_name, minimum=3):
    cleaned = value.strip()
    if len(cleaned) < minimum:
        raise SystemExit(
            "{} must be at least {} characters.".format(field_name, minimum)
        )
    return cleaned


def add_audit(cursor, alert_id, analyst, action, details):
    cursor.execute(
        """
        INSERT INTO audit_log (alert_id, analyst, action, details)
        VALUES (?, ?, ?, ?)
        """,
        (alert_id, analyst, action, details),
    )


def command_list(cursor, args):
    if args.status:
        rows = cursor.execute(
            """
            SELECT a.id, c.full_name, a.rule_code, a.severity,
                   a.score, a.status, a.assigned_to
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            WHERE a.status = ?
            ORDER BY a.score DESC, a.id
            """,
            (args.status,),
        ).fetchall()
    else:
        rows = cursor.execute(
            """
            SELECT a.id, c.full_name, a.rule_code, a.severity,
                   a.score, a.status, a.assigned_to
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            ORDER BY a.score DESC, a.id
            """
        ).fetchall()

    if not rows:
        print("No alerts found.")
        return

    for row in rows:
        assigned = row["assigned_to"] or "unassigned"
        print(
            "Alert {} | {} | {} | {} ({}) | {} | {}".format(
                row["id"],
                row["full_name"],
                row["rule_code"],
                row["severity"],
                row["score"],
                row["status"],
                assigned,
            )
        )


def command_show(cursor, args):
    alert = get_alert(cursor, args.alert_id)

    print("Alert {}: {}".format(alert["id"], alert["rule_name"]))
    print("Customer: {} ({})".format(
        alert["full_name"], alert["residence_country"]
    ))
    print("Occupation: {}".format(alert["occupation"]))
    print("Risk rating: {}".format(alert["risk_rating"]))
    print("PEP flag: {}".format("yes" if alert["pep_flag"] else "no"))
    print("Account opened: {}".format(alert["account_opened"]))
    print(
        "Expected monthly income: EUR {:,.2f}".format(
            alert["expected_monthly_income_eur"]
        )
    )
    print(
        "Severity: {} ({})".format(alert["severity"], alert["score"])
    )
    print("Status: {}".format(alert["status"]))
    print("Assigned to: {}".format(alert["assigned_to"] or "unassigned"))
    print("")
    print("Reason:")
    print(alert["reason"])
    print("")
    print("Evidence:")
    print(alert["evidence"])

    transactions = cursor.execute(
        """
        SELECT * FROM transactions
        WHERE customer_id = ?
        ORDER BY txn_date, id
        """,
        (alert["customer_id"],),
    ).fetchall()

    print("")
    print("Customer transactions:")
    for txn in transactions:
        print(
            "  txn {} | {} | {} EUR {:,.2f} | {} ({}) | {} | {}".format(
                txn["id"],
                txn["txn_date"],
                txn["direction"],
                txn["amount_eur"],
                txn["counterparty_name"],
                txn["counterparty_country"],
                txn["channel"],
                txn["description"],
            )
        )

    notes = cursor.execute(
        """
        SELECT * FROM case_notes
        WHERE alert_id = ?
        ORDER BY id
        """,
        (alert["id"],),
    ).fetchall()

    print("")
    print("Case notes:")
    if not notes:
        print("  No notes yet.")
    for note in notes:
        print(
            "  [{}] {}: {}".format(
                note["created_at"], note["analyst"], note["note"]
            )
        )

    audit_rows = cursor.execute(
        """
        SELECT * FROM audit_log
        WHERE alert_id = ?
        ORDER BY id
        """,
        (alert["id"],),
    ).fetchall()

    print("")
    print("Audit trail:")
    if not audit_rows:
        print("  No analyst actions yet.")
    for row in audit_rows:
        print(
            "  [{}] {} | {} | {}".format(
                row["created_at"],
                row["analyst"],
                row["action"],
                row["details"],
            )
        )


def command_assign(cursor, args):
    alert = get_alert(cursor, args.alert_id)
    require_open(alert)
    analyst = require_text(args.analyst, "Analyst name")

    cursor.execute(
        """
        UPDATE alerts
        SET assigned_to = ?, status = 'in_review'
        WHERE id = ?
        """,
        (analyst, alert["id"]),
    )
    add_audit(
        cursor,
        alert["id"],
        analyst,
        "ASSIGNED",
        "Assigned to {} and moved to in_review.".format(analyst),
    )
    print(
        "Alert {} assigned to {} and moved to in_review.".format(
            alert["id"], analyst
        )
    )


def command_note(cursor, args):
    alert = get_alert(cursor, args.alert_id)
    require_open(alert)
    analyst = require_text(args.analyst, "Analyst name")
    note = require_text(args.note, "Note", minimum=10)

    cursor.execute(
        """
        INSERT INTO case_notes (alert_id, analyst, note)
        VALUES (?, ?, ?)
        """,
        (alert["id"], analyst, note),
    )

    if alert["status"] == "new":
        cursor.execute(
            "UPDATE alerts SET status = 'in_review' WHERE id = ?",
            (alert["id"],),
        )

    add_audit(cursor, alert["id"], analyst, "NOTE_ADDED", note)
    print("Note added to alert {}.".format(alert["id"]))


def command_decide(cursor, args, new_status, action):
    alert = get_alert(cursor, args.alert_id)
    require_open(alert)
    analyst = require_text(args.analyst, "Analyst name")
    rationale = require_text(args.rationale, "Rationale", minimum=20)

    cursor.execute(
        """
        INSERT INTO case_notes (alert_id, analyst, note)
        VALUES (?, ?, ?)
        """,
        (
            alert["id"],
            analyst,
            "Decision: {}. Rationale: {}".format(new_status, rationale),
        ),
    )
    cursor.execute(
        "UPDATE alerts SET status = ? WHERE id = ?",
        (new_status, alert["id"]),
    )
    add_audit(cursor, alert["id"], analyst, action, rationale)
    print("Alert {} {}.".format(alert["id"], new_status))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Analyst case queue for fictional AML alerts."
    )
    subparsers = parser.add_subparsers(dest="command")

    list_parser = subparsers.add_parser("list", help="List alerts")
    list_parser.add_argument(
        "--status",
        choices=["new", "in_review", "closed", "escalated"],
        help="Only show alerts with this status",
    )

    show_parser = subparsers.add_parser("show", help="Show one alert")
    show_parser.add_argument("alert_id", type=int)

    assign_parser = subparsers.add_parser("assign", help="Assign an alert")
    assign_parser.add_argument("alert_id", type=int)
    assign_parser.add_argument("analyst")

    note_parser = subparsers.add_parser("note", help="Add a case note")
    note_parser.add_argument("alert_id", type=int)
    note_parser.add_argument("analyst")
    note_parser.add_argument("note")

    close_parser = subparsers.add_parser(
        "close", help="Close an alert with a rationale"
    )
    close_parser.add_argument("alert_id", type=int)
    close_parser.add_argument("analyst")
    close_parser.add_argument("rationale")

    escalate_parser = subparsers.add_parser(
        "escalate", help="Escalate an alert with a rationale"
    )
    escalate_parser.add_argument("alert_id", type=int)
    escalate_parser.add_argument("analyst")
    escalate_parser.add_argument("rationale")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 2

    connection = connect()
    try:
        cursor = connection.cursor()
        create_case_tables(cursor)

        if args.command == "list":
            command_list(cursor, args)
        elif args.command == "show":
            command_show(cursor, args)
        elif args.command == "assign":
            command_assign(cursor, args)
        elif args.command == "note":
            command_note(cursor, args)
        elif args.command == "close":
            command_decide(cursor, args, "closed", "CLOSED")
        elif args.command == "escalate":
            command_decide(cursor, args, "escalated", "ESCALATED")

        connection.commit()
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())