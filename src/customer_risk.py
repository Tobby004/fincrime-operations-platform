"""Explainable Customer 360 risk model for the FinCrime Operations Platform.

Educational purpose only. This is a transparent teaching model over fictional
data - every point in the score is listed with its reason, so a learner can
explain it in an interview. It is not a real bank risk model and must not be
used for real AML/KYC decisions.
"""

from collections import defaultdict
from datetime import datetime


# Lab-only high-risk corridor list, matching detect_alerts.py.
HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}

BASE_RATING_POINTS = {"low": 5, "medium": 15, "high": 30}


def _month_key(date_text):
    return str(date_text)[:7]


def monthly_activity(transactions):
    """Aggregate credits/debits by month with chart-ready bar widths."""
    months = {}
    for txn in transactions:
        key = _month_key(txn["txn_date"])
        bucket = months.setdefault(
            key, {"month": key, "credit": 0.0, "debit": 0.0, "count": 0}
        )
        bucket[txn["direction"]] += float(txn["amount_eur"])
        bucket["count"] += 1
    rows = [months[key] for key in sorted(months)]
    peak = max([max(r["credit"], r["debit"]) for r in rows] or [0]) or 1
    for row in rows:
        row["credit_width"] = round(row["credit"] / peak * 100, 1)
        row["debit_width"] = round(row["debit"] / peak * 100, 1)
        row["net"] = round(row["credit"] - row["debit"], 2)
    return rows


def top_counterparties(transactions, limit=8):
    grouped = {}
    for txn in transactions:
        key = (txn["counterparty_name"], txn["counterparty_country"])
        item = grouped.setdefault(
            key,
            {
                "name": txn["counterparty_name"],
                "country": txn["counterparty_country"],
                "count": 0,
                "credit": 0.0,
                "debit": 0.0,
                "high_risk_country": txn["counterparty_country"] in HIGH_RISK_COUNTRIES,
            },
        )
        item["count"] += 1
        item[txn["direction"]] += float(txn["amount_eur"])
    rows = list(grouped.values())
    for row in rows:
        row["total"] = round(row["credit"] + row["debit"], 2)
    rows.sort(key=lambda r: (-r["total"], r["name"]))
    return rows[:limit]


def build_customer_360(customer, transactions, alerts):
    """Return summary, expected-vs-actual, monthly chart data and risk score."""
    transactions = [dict(t) for t in transactions]
    alerts = [dict(a) for a in alerts]
    expected = float(customer["expected_monthly_income_eur"] or 0)

    total_credit = sum(t["amount_eur"] for t in transactions if t["direction"] == "credit")
    total_debit = sum(t["amount_eur"] for t in transactions if t["direction"] == "debit")
    cash_credit = sum(
        t["amount_eur"]
        for t in transactions
        if t["direction"] == "credit" and t["channel"] == "cash"
    )
    months = monthly_activity(transactions)
    # Activity month = month with the highest credits: the month an analyst
    # would compare against expected income first.
    peak_month = max(months, key=lambda r: r["credit"]) if months else None
    peak_credit = peak_month["credit"] if peak_month else 0.0
    income_multiple = round(peak_credit / expected, 2) if expected else 0.0
    cash_share = round(cash_credit / total_credit * 100, 1) if total_credit else 0.0

    high_risk_txns = [
        t for t in transactions if t["counterparty_country"] in HIGH_RISK_COUNTRIES
    ]
    countries = sorted({t["counterparty_country"] for t in transactions})
    open_alerts = [a for a in alerts if a["status"] in ("new", "in_review")]
    high_alerts = [a for a in alerts if a["severity"] == "high"]

    try:
        opened = datetime.strptime(str(customer["account_opened"])[:10], "%Y-%m-%d").date()
        account_age_days = max(0, (datetime(2026, 12, 20).date() - opened).days)
    except (TypeError, ValueError):
        account_age_days = None

    # --- Explainable score: every point has a visible reason. ---
    factors = []

    def add(label, points, detail):
        factors.append({"label": label, "points": points, "detail": detail})

    base = BASE_RATING_POINTS.get(customer["risk_rating"], 15)
    add(
        "KYC risk rating",
        base,
        "Customer is rated {} at onboarding/review.".format(customer["risk_rating"]),
    )
    if customer["pep_flag"]:
        add("PEP flag", 20, "Politically exposed person flag is set; EDD expected.")
    else:
        add("PEP flag", 0, "No PEP flag on the fictional KYC profile.")

    if income_multiple >= 10:
        add("Peak month vs expected income", 25,
            "Peak credits are {:.1f}x expected monthly income.".format(income_multiple))
    elif income_multiple >= 5:
        add("Peak month vs expected income", 18,
            "Peak credits are {:.1f}x expected monthly income.".format(income_multiple))
    elif income_multiple >= 2:
        add("Peak month vs expected income", 10,
            "Peak credits are {:.1f}x expected monthly income.".format(income_multiple))
    elif income_multiple >= 1.3:
        add("Peak month vs expected income", 5,
            "Peak credits are {:.1f}x expected monthly income.".format(income_multiple))
    else:
        add("Peak month vs expected income", 0,
            "Peak credits ({:.1f}x expected) are broadly in line with profile.".format(income_multiple))

    if cash_share >= 50:
        add("Cash intensity", 15, "{:.0f}% of credits arrived as cash.".format(cash_share))
    elif cash_share >= 20:
        add("Cash intensity", 8, "{:.0f}% of credits arrived as cash.".format(cash_share))
    elif cash_credit:
        add("Cash intensity", 3, "{:.0f}% of credits arrived as cash.".format(cash_share))
    else:
        add("Cash intensity", 0, "No cash credits in the fictional activity.")

    if high_risk_txns:
        add(
            "High-risk country corridor",
            min(20, 8 + 4 * len(high_risk_txns)),
            "{} transaction(s) touch lab high-risk countries ({}).".format(
                len(high_risk_txns),
                ", ".join(sorted({t["counterparty_country"] for t in high_risk_txns})),
            ),
        )
    else:
        add("High-risk country corridor", 0, "No lab high-risk country counterparties.")

    if high_alerts:
        add("Open/high alerts", min(15, 5 + 3 * len(high_alerts)),
            "{} high-severity alert(s), {} open.".format(len(high_alerts), len(open_alerts)))
    elif alerts:
        add("Open/high alerts", 4, "{} alert(s), none high severity.".format(len(alerts)))
    else:
        add("Open/high alerts", 0, "No alerts - normal-activity control profile.")

    score = max(0, min(100, sum(f["points"] for f in factors)))
    if score >= 60:
        band, action = "high", "EDD / L2 investigation recommended in this lab"
    elif score >= 35:
        band, action = "medium", "Enhanced review: explain peak month and counterparties"
    else:
        band, action = "low", "Standard monitoring; activity broadly matches profile"

    return {
        "score": score,
        "band": band,
        "recommended_action": action,
        "factors": factors,
        "summary": {
            "transaction_count": len(transactions),
            "total_credit": round(total_credit, 2),
            "total_debit": round(total_debit, 2),
            "net": round(total_credit - total_debit, 2),
            "cash_credit": round(cash_credit, 2),
            "cash_share": cash_share,
            "countries": countries,
            "counterparty_count": len({t["counterparty_name"] for t in transactions}),
            "account_age_days": account_age_days,
            "open_alerts": len(open_alerts),
            "high_alerts": len(high_alerts),
        },
        "expected_vs_actual": {
            "expected_monthly_income": expected,
            "peak_month": peak_month["month"] if peak_month else "-",
            "peak_month_credit": round(peak_credit, 2),
            "peak_month_debit": round(peak_month["debit"], 2) if peak_month else 0.0,
            "income_multiple": income_multiple,
            "variance_eur": round(peak_credit - expected, 2),
        },
        "months": months,
        "counterparties": top_counterparties(transactions),
    }
