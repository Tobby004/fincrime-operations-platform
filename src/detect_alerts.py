"""Run AML detection rules against the fictional lab database.

An alert means "this needs analyst review". It does not prove that a
customer committed a crime. All customers and watchlist names are fictional.
"""

import sqlite3
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"

# Lab-only list. A real institution would use current official lists and
# its own approved country-risk methodology.
HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}
FICTIONAL_WATCHLIST = [
    "Victor Petrov",
    "Anna Smirnova",
    "Ivan Sokoloff",
    "Maria Petrov",
    "Oleg Volkoff",
    "Elena Kozlov",
    "Dmitri Orloff",
]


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

    income_multiple = total / max(customer["expected_monthly_income_eur"], 1)
    score = min(94, int(72 + len(best_window) * 3 + min(income_multiple, 8)))
    return [
        make_alert(
            customer["id"],
            "STRUCTURING",
            "Possible structuring",
            score,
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
                score = min(93, int(66 + (percentage - 90) + min(credit["amount_eur"] / 2500, 12)))
                alerts.append(
                    make_alert(
                        customer["id"],
                        "RAPID_IN_OUT",
                        "Rapid in-and-out movement",
                        score,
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
            score = min(88, int(44 + min(current["amount_eur"] / 1800, 14) + min(gap_days / 180, 8)))
            alerts.append(
                make_alert(
                    customer["id"],
                    "DORMANT_REACTIVATION",
                    "Dormant account reactivation",
                    score,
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
            country_weight = {"KP": 18, "IR": 14, "SY": 12, "AF": 10, "MM": 9}
            score = min(96, int(54 + country_weight.get(txn["counterparty_country"], 8) + min(txn["amount_eur"] / 900, 12)))
            alerts.append(
                make_alert(
                    customer["id"],
                    "HIGH_RISK_COUNTRY",
                    "High-risk country transaction",
                    score,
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
            score = min(86, int(30 + similarity * 42))
            alerts.append(
                make_alert(
                    customer["id"],
                    "NAME_MATCH",
                    "Possible sanctions/PEP name match",
                    score,
                    reason,
                    evidence,
                )
            )

    return alerts


RULE_CATALOG = [
    {"code": "STRUCTURING", "name": "Possible structuring",
     "typology": "Splitting cash deposits below a reporting threshold.",
     "logic": "3+ cash deposits of EUR 9,000-9,999.99 within 7 days."},
    {"code": "RAPID_IN_OUT", "name": "Rapid in-and-out movement",
     "typology": "Pass-through / money-mule behaviour.",
     "logic": "90%+ of a EUR 10,000+ credit leaves within 2 days."},
    {"code": "DORMANT_REACTIVATION", "name": "Dormant account reactivation",
     "typology": "Account takeover or repurposed dormant account.",
     "logic": "EUR 5,000+ transaction after 365+ days without activity."},
    {"code": "HIGH_RISK_COUNTRY", "name": "High-risk country transaction",
     "typology": "Sanctions / geographic exposure.",
     "logic": "EUR 1,000+ transaction with a lab high-risk country."},
    {"code": "NAME_MATCH", "name": "Possible sanctions/PEP name match",
     "typology": "Watchlist name similarity needing disambiguation.",
     "logic": "Customer name 85%+ similar to a fictional watchlist name."},
    {"code": "INCOME_MISMATCH", "name": "Activity far above expected income",
     "typology": "Unexplained wealth / source-of-funds mismatch.",
     "logic": "Peak monthly credits at least 12x expected monthly income."},
    {"code": "CASH_INTENSITY", "name": "Cash-intensive activity",
     "typology": "Placement of physical cash into the banking system.",
     "logic": "Cash credits EUR 30,000+ and at least 50% of all credits."},
    {"code": "VELOCITY_SPIKE", "name": "Transaction velocity spike",
     "typology": "Burst activity inconsistent with the customer profile.",
     "logic": "EUR 55,000+ of transactions within any 7-day window."},
    {"code": "FUNNEL_ACCOUNT", "name": "Possible funnel account",
     "typology": "Many senders in, funds consolidated and moved out.",
     "logic": "6+ distinct credit counterparties and debits at least 70% of credits."},
    {"code": "LARGE_CLUSTER", "name": "Cluster of large transactions",
     "typology": "Layering through repeated large transfers.",
     "logic": "4+ transactions of EUR 10,000+ within 30 days."},
    {"code": "GEOGRAPHIC_SPREAD", "name": "Unusual geographic spread",
     "typology": "Cross-border layering across multiple jurisdictions.",
     "logic": "3+ counterparty countries and EUR 50,000+ non-domestic activity."},
    {"code": "COUNTERPARTY_CONCENTRATION", "name": "Counterparty concentration",
     "typology": "Dependence on one counterparty, possible front/supplier scheme.",
     "logic": "One non-household counterparty takes EUR 30,000+ and 75%+ of debits."},
]


def _evidence(transactions, limit=6):
    return "; ".join(
        "txn {}: {} {} EUR {:,.2f} {}".format(
            txn["id"], txn["txn_date"], txn["direction"],
            txn["amount_eur"], txn["counterparty_name"],
        )
        for txn in transactions[:limit]
    )


def detect_income_mismatch(customer, transactions):
    monthly = {}
    for txn in transactions:
        if txn["direction"] == "credit":
            month = txn["txn_date"][:7]
            monthly[month] = monthly.get(month, 0) + txn["amount_eur"]
    if not monthly:
        return []
    peak_month, peak = max(monthly.items(), key=lambda item: item[1])
    expected = max(customer["expected_monthly_income_eur"], 1)
    multiple = peak / expected
    if multiple < 12:
        return []
    score = min(90, int(54 + min(multiple, 30)))
    return [make_alert(
        customer["id"], "INCOME_MISMATCH",
        "Activity far above expected income", score,
        "Credits of EUR {:,.2f} in {} are {:.1f}x expected monthly income "
        "of EUR {:,.2f}. Review source of funds and whether the KYC profile "
        "needs updating.".format(peak, peak_month, multiple, expected),
        "peak month {}; credits EUR {:,.2f}; expected EUR {:,.2f}".format(
            peak_month, peak, expected),
    )]


def detect_cash_intensity(customer, transactions):
    credits = [t for t in transactions if t["direction"] == "credit"]
    cash = [t for t in credits if t["channel"] == "cash"]
    cash_total = sum(t["amount_eur"] for t in cash)
    credit_total = sum(t["amount_eur"] for t in credits)
    if cash_total < 30000 or not credit_total or cash_total / credit_total < 0.5:
        return []
    share = cash_total / credit_total * 100
    score = min(88, int(46 + share * 0.38))
    return [make_alert(
        customer["id"], "CASH_INTENSITY", "Cash-intensive activity", score,
        "Cash credits total EUR {:,.2f}, {:.0f}% of all credits. Review "
        "the origin of the cash and whether it fits the customer's "
        "occupation.".format(cash_total, share),
        _evidence(cash),
    )]


def detect_velocity_spike(customer, transactions):
    best = []
    best_total = 0
    for start, txn in enumerate(transactions):
        start_date = parse_date(txn["txn_date"])
        window = [
            item for item in transactions[start:]
            if (parse_date(item["txn_date"]) - start_date).days <= 7
        ]
        total = sum(item["amount_eur"] for item in window)
        if total > best_total:
            best, best_total = window, total
    if best_total < 55000:
        return []
    score = min(88, int(56 + min(best_total / 5000, 24)))
    return [make_alert(
        customer["id"], "VELOCITY_SPIKE", "Transaction velocity spike", score,
        "EUR {:,.2f} moved within 7 days starting {}. Compare with expected "
        "monthly income of EUR {:,.2f} and review the purpose of the "
        "burst.".format(
            best_total, best[0]["txn_date"],
            customer["expected_monthly_income_eur"]),
        _evidence(best),
    )]


def detect_funnel_account(customer, transactions):
    credits = [t for t in transactions if t["direction"] == "credit"]
    debits = [t for t in transactions if t["direction"] == "debit"]
    senders = {t["counterparty_name"] for t in credits}
    credit_total = sum(t["amount_eur"] for t in credits)
    debit_total = sum(t["amount_eur"] for t in debits)
    if len(senders) < 6 or not credit_total or debit_total / credit_total < 0.7:
        return []
    score = min(86, int(46 + len(senders) * 3 + debit_total / credit_total * 10))
    return [make_alert(
        customer["id"], "FUNNEL_ACCOUNT", "Possible funnel account", score,
        "{} distinct senders paid EUR {:,.2f} in, and EUR {:,.2f} ({:.0f}%) "
        "left the account. Review whether the account consolidates funds "
        "for third parties.".format(
            len(senders), credit_total, debit_total,
            debit_total / credit_total * 100),
        "senders: {}".format(", ".join(sorted(senders)[:8])),
    )]


def detect_large_cluster(customer, transactions):
    large = [t for t in transactions if t["amount_eur"] >= 10000]
    best = []
    for start, txn in enumerate(large):
        start_date = parse_date(txn["txn_date"])
        window = [
            item for item in large[start:]
            if (parse_date(item["txn_date"]) - start_date).days <= 30
        ]
        if len(window) > len(best):
            best = window
    if len(best) < 4:
        return []
    total = sum(t["amount_eur"] for t in best)
    score = min(87, int(48 + len(best) * 5 + min(total / 20000, 10)))
    return [make_alert(
        customer["id"], "LARGE_CLUSTER", "Cluster of large transactions", score,
        "{} transactions of EUR 10,000+ totalling EUR {:,.2f} within 30 "
        "days. Review for layering and confirm the business purpose of "
        "each transfer.".format(len(best), total),
        _evidence(best),
    )]


def detect_geographic_spread(customer, transactions):
    countries = {t["counterparty_country"] for t in transactions}
    foreign = [t for t in transactions if t["counterparty_country"] != "LT"]
    foreign_total = sum(t["amount_eur"] for t in foreign)
    if len(countries) < 3 or foreign_total < 50000:
        return []
    score = min(86, int(44 + len(countries) * 6 + min(foreign_total / 10000, 14)))
    return [make_alert(
        customer["id"], "GEOGRAPHIC_SPREAD", "Unusual geographic spread", score,
        "Activity spans {} countries ({}) with EUR {:,.2f} non-domestic. "
        "Review whether the corridors fit the customer's profile and "
        "trade.".format(
            len(countries), ", ".join(sorted(countries)), foreign_total),
        _evidence(foreign),
    )]


def detect_counterparty_concentration(customer, transactions):
    debits = [
        t for t in transactions
        if t["direction"] == "debit"
        and t["description"] not in ("Rent", "Groceries")
    ]
    total = sum(t["amount_eur"] for t in debits)
    if not total:
        return []
    by_party = {}
    for txn in debits:
        by_party[txn["counterparty_name"]] = (
            by_party.get(txn["counterparty_name"], 0) + txn["amount_eur"]
        )
    party, amount = max(by_party.items(), key=lambda item: item[1])
    share = amount / total
    if amount < 30000 or share < 0.75:
        return []
    score = min(85, int(42 + share * 30 + min(amount / 10000, 8)))
    return [make_alert(
        customer["id"], "COUNTERPARTY_CONCENTRATION",
        "Counterparty concentration", score,
        "{:.0f}% of non-household debits (EUR {:,.2f}) go to {}. Verify "
        "the relationship, invoices and whether pricing makes commercial "
        "sense.".format(share * 100, amount, party),
        _evidence([t for t in debits if t["counterparty_name"] == party]),
    )]


NEW_DETECTORS = [
    detect_income_mismatch,
    detect_cash_intensity,
    detect_velocity_spike,
    detect_funnel_account,
    detect_large_cluster,
    detect_geographic_spread,
    detect_counterparty_concentration,
]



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


def run_detection(connection):
    """Run all typologies against current transactions.

    Idempotent: aggregate rules (income mismatch, cash intensity and
    similar whole-account measures) keep one open/escalated alert per
    customer and rule, even when new activity changes the evidence
    totals. Transaction-specific rules (for example each high-risk
    country payment) may legitimately alert more than once for a
    customer and are deduplicated by their exact evidence.
    Existing decisions are never reset.
    Returns (created, total).
    """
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
        for detector in NEW_DETECTORS:
            all_alerts.extend(detector(customer, transactions))

    created = 0
    for index, alert in enumerate(all_alerts):
        aggregate_rules = {
            "INCOME_MISMATCH", "CASH_INTENSITY", "VELOCITY_SPIKE",
            "FUNNEL_ACCOUNT", "LARGE_CLUSTER", "GEOGRAPHIC_SPREAD",
            "COUNTERPARTY_CONCENTRATION", "NAME_MATCH",
        }
        if alert["rule_code"] in aggregate_rules:
            existing = cursor.execute(
                """
                SELECT id FROM alerts
                WHERE customer_id = ? AND rule_code = ?
                  AND status IN ('new', 'in_review', 'escalated')
                """,
                (alert["customer_id"], alert["rule_code"]),
            ).fetchone()
            if existing is not None:
                continue
        age_pattern = [0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 8, 10]
        created_at = (
            date(2026, 12, 20) - timedelta(days=age_pattern[index % len(age_pattern)])
        ).isoformat() + " 09:00:00"
        cursor.execute(
            """
            INSERT OR IGNORE INTO alerts (
                customer_id, rule_code, rule_name, severity,
                score, reason, evidence, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alert["customer_id"],
                alert["rule_code"],
                alert["rule_name"],
                alert["severity"],
                alert["score"],
                alert["reason"],
                alert["evidence"],
                created_at,
            ),
        )
        created += cursor.rowcount
    connection.commit()
    total = cursor.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    return created, total


def main():
    if not DB_PATH.exists():
        raise SystemExit(
            "Database not found. Run: python3 src/init_db.py"
        )
    connection = sqlite3.connect(str(DB_PATH))
    connection.row_factory = sqlite3.Row
    try:
        created, total = run_detection(connection)
        rows = connection.execute(
            """
            SELECT a.id, c.full_name, a.rule_code, a.severity,
                   a.score, a.status, a.reason
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            ORDER BY a.score DESC, a.id
            """
        ).fetchall()
        print("Detection rules finished.")
        print("Alerts created this run: {}".format(created))
        print("Total alerts in queue: {}".format(total))
        print("")
        for row in rows[:10]:
            print(
                "Alert {} | {} | {} | {} ({}) | {}".format(
                    row["id"], row["full_name"], row["rule_code"],
                    row["severity"], row["score"], row["status"],
                )
            )
            print("  {}".format(row["reason"]))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
