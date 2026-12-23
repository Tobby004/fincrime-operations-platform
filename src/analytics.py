"""Manager analytics for the FinCrime Operations Platform.

Educational purpose only, fictional operational data. Every number is
computed live from the lab database so the page stays honest as cases move.
"""

from datetime import date, timedelta

SLA_DAYS = {'high': 3, 'medium': 7, 'low': 14}


def _rows(connection, sql, parameters=()):
    try:
        return [dict(row) for row in connection.execute(sql, parameters)]
    except Exception:
        return []


def _one(connection, sql, parameters=()):
    try:
        row = connection.execute(sql, parameters).fetchone()
        return dict(row) if row else {}
    except Exception:
        return {}


def _bar(label, value, maximum, tone="blue"):
    return {
        "label": label,
        "value": value,
        "width": round(value / maximum * 100) if maximum else 0,
        "tone": tone,
    }


def build_analytics(connection, today=None):
    today = today or date.today().isoformat()
    alerts = _rows(connection, "SELECT * FROM alerts")
    today_date = date.fromisoformat(today)
    def is_open(alert):
        return alert["status"] in ("new", "in_review")
    def due(alert):
        try:
            created = date.fromisoformat(alert["created_at"][:10])
        except Exception:
            created = today_date
        return created + timedelta(days=SLA_DAYS.get(alert["severity"], 5))
    totals = {
        "total": len(alerts),
        "open_alerts": sum(1 for a in alerts if is_open(a)),
        "closed": sum(1 for a in alerts if a["status"] == "closed"),
        "escalated": sum(1 for a in alerts if a["status"] == "escalated"),
        "open_high": sum(1 for a in alerts if is_open(a) and a["severity"] == "high"),
        "overdue": sum(1 for a in alerts if is_open(a) and due(a) < today_date),
        "due_soon": sum(
            1 for a in alerts
            if is_open(a) and today_date <= due(a) <= today_date + timedelta(days=2)
        ),
        "unassigned": sum(1 for a in alerts if is_open(a) and not a["assigned_to"]),
    }

    severity = _rows(
        connection,
        "SELECT severity, COUNT(*) AS n FROM alerts "
        "WHERE status IN ('new', 'in_review') GROUP BY severity",
    )
    severity_map = {row["severity"]: row["n"] for row in severity}
    severity_bars = [
        _bar("High", severity_map.get("high", 0), max(severity_map.values() or [1]), "red"),
        _bar("Medium", severity_map.get("medium", 0), max(severity_map.values() or [1]), "amber"),
        _bar("Low", severity_map.get("low", 0), max(severity_map.values() or [1]), "green"),
    ]

    ageing_values = [0, 0, 0, 0]
    for alert in alerts:
        if not is_open(alert):
            continue
        try:
            created = date.fromisoformat(alert["created_at"][:10])
        except Exception:
            created = today_date
        age = max(0, (today_date - created).days)
        if age <= 3:
            ageing_values[0] += 1
        elif age <= 7:
            ageing_values[1] += 1
        elif age <= 14:
            ageing_values[2] += 1
        else:
            ageing_values[3] += 1
    ageing_bars = [
        _bar(label, value, max(ageing_values or [1]), tone)
        for label, value, tone in zip(
            ["0–3 days", "4–7 days", "8–14 days", "15+ days"],
            ageing_values,
            ["green", "blue", "amber", "red"],
        )
    ]

    rules = _rows(
        connection,
        """
        SELECT rule_name, COUNT(*) AS total,
          SUM(status IN ('new', 'in_review')) AS open_alerts,
          SUM(severity = 'high') AS high_alerts,
          ROUND(AVG(score)) AS avg_score
        FROM alerts GROUP BY rule_code, rule_name ORDER BY total DESC
        """,
    )
    rule_max = max([row["total"] for row in rules] or [1])
    for row in rules:
        row["width"] = round(row["total"] / rule_max * 100)

    workload_map = {}
    for alert in alerts:
        if not is_open(alert):
            continue
        owner = alert["assigned_to"] or "Unassigned"
        row = workload_map.setdefault(
            owner, {"owner": owner, "open_alerts": 0, "high_alerts": 0, "overdue": 0}
        )
        row["open_alerts"] += 1
        row["high_alerts"] += 1 if alert["severity"] == "high" else 0
        row["overdue"] += 1 if due(alert) < today_date else 0
    workload = sorted(workload_map.values(), key=lambda r: -r["open_alerts"])
    stages = _rows(
        connection,
        "SELECT stage, COUNT(*) AS n FROM alert_workflow GROUP BY stage ORDER BY n DESC",
    )
    qa = _one(
        connection,
        """
        SELECT SUM(qa_status = 'pending') AS pending,
               SUM(qa_status = 'approved') AS approved,
               SUM(qa_status = 'returned') AS returned
        FROM alert_workflow
        """,
    )
    for key in ("pending", "approved", "returned"):
        qa[key] = qa.get(key) or 0

    operations = {
        "kyc_overdue": _one(
            connection,
            "SELECT COUNT(*) AS n FROM customer_kyc_profiles "
            "WHERE next_review_date < ?",
            (today,),
        ).get("n", 0),
        "kyc_outstanding_docs": _one(
            connection,
            "SELECT COUNT(*) AS n FROM kyc_documents WHERE status != 'verified'",
        ).get("n", 0),
        "rfi_open": _one(
            connection,
            "SELECT COUNT(*) AS n FROM rfis WHERE status IN ('open','waiting','overdue')",
        ).get("n", 0),
        "screening_potential": _one(
            connection,
            "SELECT COUNT(*) AS n FROM screening_hits WHERE status = 'potential'",
        ).get("n", 0),
        "sar_drafts": _one(
            connection,
            "SELECT COUNT(*) AS n FROM sar_reports WHERE status = 'draft'",
        ).get("n", 0),
        "sar_approved": _one(
            connection,
            "SELECT COUNT(*) AS n FROM sar_reports WHERE status = 'approved'",
        ).get("n", 0),
    }

    insights = []
    if totals["overdue"]:
        insights.append(
            "{} open alerts are overdue; {} are unassigned. Assign overdue "
            "high-severity work first.".format(totals["overdue"], totals["unassigned"])
        )
    if rules:
        insights.append(
            "Noisiest rule is {} with {} alerts ({} high). Backtest a "
            "threshold change in Rule studio before changing it.".format(
                rules[0]["rule_name"], rules[0]["total"], rules[0]["high_alerts"])
        )
    if qa["pending"]:
        insights.append("{} case(s) are waiting for senior QA.".format(qa["pending"]))
    if operations["screening_potential"]:
        insights.append(
            "{} screening hits still need a decision.".format(
                operations["screening_potential"])
        )
    if not insights:
        insights.append("Queues are under control in the fictional lab.")

    return {
        "today": today,
        "totals": totals,
        "severity_bars": severity_bars,
        "ageing_bars": ageing_bars,
        "rules": rules,
        "workload": workload,
        "stages": stages,
        "qa": qa,
        "operations": operations,
        "insights": insights,
    }
