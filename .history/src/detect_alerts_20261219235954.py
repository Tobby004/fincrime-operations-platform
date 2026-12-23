"""Run AML detection rules against the fictional lab database.

An alert means "this needs analyst review". It does not prove that a
customer committed a crime. All customers and watchlist names are fictional.
"""

import sqlite3
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"

# Lab-only list. A real institution would use current official lists and
# its own approved country-risk methodology.
HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}
FICTIONAL_WATCHLIST = ["Victor Petrov"]


def parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def severity_for(score):
    if score >= 80:
        return "high"
    if score >= 60:
        return "medium"
    return "low"


def make_alert(customer_id, rule_code, rule_name, score, reason, evidence):
    return {
        "customer_id": customer_id,
        "rule_code": rule_code,
        "rule_name": rule_name,
        "severity": severity_for(score),
        "score": score,
        "reason": reason,
        "evidence": evidence,
    }


def get_customers(cursor):
    return cursor.execute(
        "SELECT * FROM customers ORDER BY id"
    ).fetchall()


def get_transactions(cursor, customer_id):
    return cursor.execute(
        """
        SELECT * FROM transactions
        WHERE customer_id = ?
        ORDER BY txn_date, id
        """,
        (customer_id,),
    ).fetchall()


def detect_structuring(customer, transactions):
    """Three or more cash deposits of EUR 9,000-9,999.99 within 7 days."""
    cash_deposits = [
        txn for txn in transactions
        if txn["direction"] == "credit"
        and txn["channel"] == "cash"
        and 9000 <= txn["amount_eur"] < 10000
    ]

    best_window = []
    for start in range(len(cash_deposits)):
        start_date = parse_date(cash_deposits[start]["txn_date"])
        window = [
            txn for txn in cash_deposits[start:]
            if (parse_date(txn["txn_date"]) - start_date).days <= 7
        ]
        if len(window) > len(best_window):
            best_window = window

    if len(best_window) < 3:
        return []

    total = sum(txn["amount_eur"] for txn in best_window)
    evidence = "; ".join(
        "txn {}: {} EUR {:,.2f}".format(
            txn["id"], txn["txn_date"], txn["amount_eur"]
        )
        for txn in best_window
    )
    reason = (
        "{} cash deposits below EUR 10,000 within 7 days, totalling "
        "EUR {:,.2f}. Review for possible structuring and compare with "
        "the customer's expected income of EUR {:,.2f} per month."
    ).format(
        len(best_window), total, customer["expected_monthly_income_eur"]
    )

    return [
        make_alert(
            customer["id"],
            "STRUCTURING",
            "Possible structuring",
            85,
            reason,
            evidence,
        )
    ]


def detect_rapid_in_out(customer, transactions):
    """At least 90% of a large credit leaves within 2 days."""
    alerts = []
    credits = [
        txn for txn in transactions
        if txn["direction"] == "credit" and txn["amount_eur"] >= 10000
    ]
    debits = [txn for txn in transactions if txn["direction"] == "debit"]

    for credit in credits:
        credit_date = parse_date(credit["txn_date"])
        for debit in debits:
            days_between = (parse_date(debit["txn_date"]) - credit_date).days
            percentage = debit["amount_eur"] / credit["amount_eur"] * 100

            if 0 <= days_between <= 2 and percentage >= 90:
                reason = (
                    "EUR {:,.2f} was received and EUR {:,.2f} ({:.1f}%) "
                    "left {} day(s) later. Review the source of funds, "
                    "the business purpose, and whether the account is "
                    "being used as a pass-through."
                ).format(
                    credit["amount_eur"],
                    debit["amount_eur"],
                    percentage,
                    days_between,
                )
                evidence = (
                    "credit txn {}: {} EUR {:,.2f} from {}; "
                    "debit txn {}: {} EUR {:,.2f} to {}"
                ).format(
                    credit["id"],
                    credit["txn_date"],
                    credit["amount_eur"],
                    credit["counterparty_name"],
                    debit["id"],
                    debit["txn_date"],
                    debit["amount_eur"],
                    debit["counterparty_name"],
                )
                alerts.append(
                    make_alert(
                        customer["id"],
                        "RAPID_IN_OUT",
                        "Rapid in-and-out movement",
                        80,
                        reason,
                        evidence,
                    )
                )

    return alerts


def detect_dormant_reactivation(customer, transactions):
    """Large transaction after more than 365 days without activity."""
    alerts = []

    for previous, current in zip(transactions, transactions[1:]):
        gap_days = (
            parse_date(current["txn_date"]) - parse_date(previous["txn_date"])
        ).days

        if gap_days > 365 and current["amount_eur"] >= 5000:
            reason = (
                "No transactions for {} days, then a {} of EUR {:,.2f}. "
                "Review why the account became active, verify the "
                "customer's current circumstances, and check the source "
                "of funds."
            ).format(gap_days, current["direction"], current["amount_eur"])
            evidence = (
                "previous txn {}: {} EUR {:,.2f}; "
                "current txn {}: {} EUR {:,.2f} from/to {}"
            ).format(
                previous["id"],
                previous["txn_date"],
                previous["amount_eur"],
                current["id"],
                current["txn_date"],
                current["amount_eur"],
                current["counterparty_name"],
            )
            alerts.append(
                make_alert(
                    customer["id"],
                    "DORMANT_REACTIVATION",
                    "Dormant account reactivation",
                    75,
                    reason,
                    evidence,
                )
            )

    return alerts


def detect_high_risk_country(customer, transactions):
    """Transaction of at least EUR 1,000 involving a lab high-risk country."""
    alerts = []

    for txn in transactions:
        if (
            txn["counterparty_country"] in HIGH_RISK_COUNTRIES
            and txn["amount_eur"] >= 1000
        ):
            reason = (
                "A {} of EUR {:,.2f} involves counterparty country {}, "
                "which is high-risk in this lab. Review the counterparty, "
                "goods or services, documents, and sanctions exposure "
                "before deciding."
            ).format(
                txn["direction"],
                txn["amount_eur"],
                txn["counterparty_country"],
            )
            evidence = "txn {}: {} EUR {:,.2f} {} {} ({})".format(
                txn["id"],
                txn["txn_date"],
                txn["amount_eur"],
                txn["direction"],
                txn["counterparty_name"],
                txn["counterparty_country"],
            )
            alerts.append(
                make_alert(
                    customer["id"],
                    "HIGH_RISK_COUNTRY",
                    "High-risk country transaction",
                    90,
                    reason,
                    evidence,
                )
            )

    return alerts


def detect_name_match(customer):
    """Fuzzy name match against a fictional watchlist.

    A similar name is only a possible match. An analyst must compare
    identifiers such as date of birth and document details before deciding.
    """
    alerts = []
    customer_name = customer["full_name"].lower()

    for watchlist_name in FICTIONAL_WATCHLIST:
        similarity = SequenceMatcher(
            None, customer_name, watchlist_name.lower()
        ).ratio()

        if similarity >= 0.85:
            reason = (
                "Customer name '{}' is {:.0%} similar to fictional "
                "watchlist name '{}'. This is only a possible match; "
                "verify identity details before taking any action."
            ).format(customer["full_name"], similarity, watchlist_name)
            evidence = "customer name: {}; watchlist name: {}".format(
                customer["full_name"], watchlist_name
            )
            alerts.append(
                make_alert(
                    customer["id"],
                    "NAME_MATCH",
                    "Possible sanctions/PEP name match",
                    70,
                    reason,
                    evidence,
                )
            )

    return alerts


def create_alerts_table(cursor):
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            rule_code TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            severity TEXT NOT NULL
                CHECK (severity IN ('low', 'medium', 'high')),
            score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
            reason TEXT NOT NULL,
            evidence TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new', 'in_review', 'closed', 'escalated')),
            assigned_to TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (customer_id, rule_code, evidence),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
        """
    )


def main():
    if not DB_PATH.exists():
        raise SystemExit(
            "Database not found. Run: python3 src/init_db.py"
        )

    connection = sqlite3.connect(str(DB_PATH))
    connection.row_factory = sqlite3.Row

    try:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        create_alerts_table(cursor)

        all_alerts = []
        for customer in get_customers(cursor):
            transactions = get_transactions(cursor, customer["id"])
            all_alerts.extend(detect_structuring(customer, transactions))
            all_alerts.extend(detect_rapid_in_out(customer, transactions))
            all_alerts.extend(
                detect_dormant_reactivation(customer, transactions)
            )
            all_alerts.extend(
                detect_high_risk_country(customer, transactions)
            )
            all_alerts.extend(detect_name_match(customer))

        created = 0
        for alert in all_alerts:
            cursor.execute(
                """
                INSERT OR IGNORE INTO alerts (
                    customer_id, rule_code, rule_name, severity,
                    score, reason, evidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["customer_id"],
                    alert["rule_code"],
                    alert["rule_name"],
                    alert["severity"],
                    alert["score"],
                    alert["reason"],
                    alert["evidence"],
                ),
            )
            created += cursor.rowcount

        connection.commit()

        rows = cursor.execute(
            """
            SELECT
                a.id,
                c.full_name,
                a.rule_code,
                a.severity,
                a.score,
                a.status,
                a.reason
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            ORDER BY a.score DESC, a.id
            """
        ).fetchall()

        print("Detection rules finished.")
        print("Alerts created this run: {}".format(created))
        print("Total alerts in queue: {}".format(len(rows)))
        print("")

        for row in rows:
            print(
                "Alert {} | {} | {} | {} ({}) | {}".format(
                    row["id"],
                    row["full_name"],
                    row["rule_code"],
                    row["severity"],
                    row["score"],
                    row["status"],
                )
            )
            print("  {}".format(row["reason"]))
    finally:
        connection.close()


if __name__ == "__main__":
    main()