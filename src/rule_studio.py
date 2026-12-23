"""Rule studio: threshold backtesting in shadow mode.

Educational purpose only, fictional transactions. Backtests never create
alerts; they show what a threshold change would have done so an analyst can
judge the false-positive cost before proposing a rule version.
"""

import json
from collections import defaultdict
from datetime import date, timedelta


HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}

RULES = {
    "STRUCTURING": {
        "label": "Possible structuring",
        "params": {
            "min_count": ("Minimum cash deposits", 3),
            "min_amount": ("Minimum deposit EUR", 8000),
            "max_amount": ("Maximum deposit EUR (below reporting threshold)", 10000),
            "window_days": ("Window days", 7),
        },
    },
    "INCOME_MISMATCH": {
        "label": "Activity far above expected income",
        "params": {
            "multiple": ("Peak month multiple of expected income", 12),
        },
    },
    "CASH_INTENSITY": {
        "label": "Cash-intensive activity",
        "params": {
            "min_cash": ("Minimum cash credits EUR", 30000),
            "min_share": ("Minimum cash share of credits %", 50),
        },
    },
    "VELOCITY_SPIKE": {
        "label": "Transaction velocity spike",
        "params": {
            "min_total": ("Minimum total EUR in window", 55000),
            "window_days": ("Window days", 7),
        },
    },
    "HIGH_RISK_COUNTRY": {
        "label": "High-risk country transaction",
        "params": {
            "min_amount": ("Minimum transaction EUR", 1000),
        },
    },
}


def ensure_rule_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS rule_versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_code TEXT NOT NULL,
            version INTEGER NOT NULL,
            params_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'shadow'
                CHECK (status IN ('shadow', 'active', 'retired')),
            backtest_hits INTEGER NOT NULL,
            rationale TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (rule_code, version)
        )
        """
    )
    connection.commit()


def _parse_date(value):
    return date.fromisoformat(value)


def _hits_structuring(txns, params):
    deposits = [
        t for t in txns
        if t["direction"] == "credit" and t["channel"] == "cash"
        and params["min_amount"] <= t["amount_eur"] < params["max_amount"]
    ]
    deposits.sort(key=lambda t: t["txn_date"])
    for index, start in enumerate(deposits):
        window = [
            t for t in deposits[index:]
            if _parse_date(t["txn_date"])
            <= _parse_date(start["txn_date"]) + timedelta(days=params["window_days"])
        ]
        if len(window) >= params["min_count"]:
            return sum(t["amount_eur"] for t in window), (
                "{} cash deposits totalling EUR {:,.0f}".format(
                    len(window), sum(t["amount_eur"] for t in window))
            )
    return None


def _hits_income(customer, txns, params):
    monthly = defaultdict(float)
    for t in txns:
        if t["direction"] == "credit":
            monthly[t["txn_date"][:7]] += t["amount_eur"]
    if not monthly:
        return None
    peak = max(monthly.values())
    multiple = peak / customer["expected_monthly_income_eur"]
    if multiple >= params["multiple"]:
        return peak, "Peak month EUR {:,.0f} = {:.1f}x expected".format(peak, multiple)
    return None


def _hits_cash(txns, params):
    credits = [t for t in txns if t["direction"] == "credit"]
    total = sum(t["amount_eur"] for t in credits)
    cash = sum(t["amount_eur"] for t in credits if t["channel"] == "cash")
    if total and cash >= params["min_cash"] and cash / total * 100 >= params["min_share"]:
        return cash, "Cash EUR {:,.0f} = {:.0f}% of credits".format(
            cash, cash / total * 100)
    return None


def _hits_velocity(txns, params):
    ordered = sorted(txns, key=lambda t: t["txn_date"])
    best = 0
    for index, start in enumerate(ordered):
        total = sum(
            t["amount_eur"] for t in ordered[index:]
            if _parse_date(t["txn_date"])
            <= _parse_date(start["txn_date"]) + timedelta(days=params["window_days"])
        )
        best = max(best, total)
    if best >= params["min_total"]:
        return best, "EUR {:,.0f} within {} days".format(best, params["window_days"])
    return None


def _hits_country(txns, params):
    risky = [
        t for t in txns
        if t["counterparty_country"] in HIGH_RISK_COUNTRIES
        and t["amount_eur"] >= params["min_amount"]
    ]
    if risky:
        total = sum(t["amount_eur"] for t in risky)
        return total, "{} high-risk-country transactions, EUR {:,.0f}".format(
            len(risky), total)
    return None


def run_backtest(connection, rule_code, params):
    customers = connection.execute("SELECT * FROM customers ORDER BY id").fetchall()
    by_customer = defaultdict(list)
    for txn in connection.execute("SELECT * FROM transactions ORDER BY txn_date, id"):
        by_customer[txn["customer_id"]].append(txn)

    hits = []
    for customer in customers:
        txns = by_customer[customer["id"]]
        if rule_code == "STRUCTURING":
            result = _hits_structuring(txns, params)
        elif rule_code == "INCOME_MISMATCH":
            result = _hits_income(customer, txns, params)
        elif rule_code == "CASH_INTENSITY":
            result = _hits_cash(txns, params)
        elif rule_code == "VELOCITY_SPIKE":
            result = _hits_velocity(txns, params)
        elif rule_code == "HIGH_RISK_COUNTRY":
            result = _hits_country(txns, params)
        else:
            result = None
        if result:
            amount, detail = result
            hits.append({
                "customer_id": customer["id"],
                "full_name": customer["full_name"],
                "risk_rating": customer["risk_rating"],
                "amount": amount,
                "detail": detail,
            })
    hits.sort(key=lambda h: -h["amount"])

    current = connection.execute(
        "SELECT COUNT(DISTINCT customer_id) FROM alerts WHERE rule_code = ?",
        (rule_code,),
    ).fetchone()[0]
    # Proxy quality: share of hits who already carry a high-severity alert.
    # Labelled as a proxy in the UI; it is not ground truth.
    high_customers = {
        row[0] for row in connection.execute(
            "SELECT DISTINCT customer_id FROM alerts WHERE severity = 'high'"
        )
    }
    overlap = sum(1 for h in hits if h["customer_id"] in high_customers)
    control_hit = any(h["customer_id"] == 1 for h in hits)  # Jonas control
    return {
        "rule_code": rule_code,
        "label": RULES[rule_code]["label"],
        "params": params,
        "hits": hits,
        "hit_count": len(hits),
        "current_customers": current,
        "delta": len(hits) - current,
        "proxy_precision": round(overlap / len(hits) * 100) if hits else 0,
        "overlap_high": overlap,
        "control_hit": control_hit,
    }


def save_version(connection, rule_code, params, hits, rationale, created_by):
    ensure_rule_tables(connection)
    version = connection.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 FROM rule_versions WHERE rule_code = ?",
        (rule_code,),
    ).fetchone()[0]
    cursor = connection.execute(
        """
        INSERT INTO rule_versions (
            rule_code, version, params_json, backtest_hits, rationale, created_by
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (rule_code, version, json.dumps(params), hits, rationale, created_by),
    )
    connection.commit()
    return cursor.lastrowid, version
