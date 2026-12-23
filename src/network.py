"""Counterparty network graph for the FinCrime Operations Platform.

Educational purpose only, fictional data. The graph answers the investigator
question a table cannot: who else is connected to this customer's
counterparties, and are those connections risky?
"""

import math


HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}
EVERYDAY_DESCRIPTIONS = {"Rent", "Groceries", "Monthly salary"}
GENERIC_PARTIES = {"Cash deposit", "Family Member", "Unknown Sender"}


def _counterparty_totals(connection, customer_id):
    rows = connection.execute(
        """
        SELECT counterparty_name, counterparty_country,
               COUNT(*) AS txn_count,
               COALESCE(SUM(CASE WHEN direction = 'credit' THEN amount_eur END), 0) AS credit,
               COALESCE(SUM(CASE WHEN direction = 'debit' THEN amount_eur END), 0) AS debit,
               SUM(amount_eur) AS total,
               GROUP_CONCAT(DISTINCT description) AS descriptions
        FROM transactions
        WHERE customer_id = ?
        GROUP BY counterparty_name, counterparty_country
        ORDER BY total DESC
        """,
        (customer_id,),
    ).fetchall()
    parties = []
    for row in rows:
        item = dict(row)
        descriptions = set((item["descriptions"] or "").split(","))
        item["everyday"] = descriptions.issubset(EVERYDAY_DESCRIPTIONS)
        item["high_risk_country"] = item["counterparty_country"] in HIGH_RISK_COUNTRIES
        parties.append(item)
    return parties


def _shared_customers(connection, customer_id, party_names):
    if not party_names:
        return []
    placeholders = ",".join("?" for _ in party_names)
    rows = connection.execute(
        """
        SELECT c.id, c.full_name, c.risk_rating,
               COUNT(DISTINCT t.counterparty_name) AS shared_parties,
               COUNT(*) AS txn_count, SUM(t.amount_eur) AS total,
               (SELECT COUNT(*) FROM alerts a WHERE a.customer_id = c.id
                  AND a.status IN ('new', 'in_review')) AS open_alerts
        FROM transactions t
        JOIN customers c ON c.id = t.customer_id
        WHERE t.customer_id != ?
          AND t.counterparty_name IN ({})
          AND t.description NOT IN ('Rent', 'Groceries', 'Monthly salary')
        GROUP BY c.id
        ORDER BY shared_parties DESC, open_alerts DESC, total DESC
        LIMIT 8
        """.format(placeholders),
        [customer_id] + list(party_names),
    ).fetchall()
    return [dict(row) for row in rows]


def build_network(connection, customer_id):
    customer = connection.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if customer is None:
        return None
    parties = _counterparty_totals(connection, customer_id)
    # Risk-relevant parties first, then everyday, top 10 for a readable graph.
    parties.sort(key=lambda p: (p["everyday"], -p["total"]))
    shown = parties[:10]
    risk_parties = [p for p in shown if not p["everyday"]]
    shared = _shared_customers(
        connection, customer_id,
        [p["counterparty_name"] for p in risk_parties
         if p["counterparty_name"] not in GENERIC_PARTIES]
    )

    # Screening hits on shown counterparties.
    screening = {}
    try:
        for row in connection.execute(
            "SELECT subject_name, status, confidence_score FROM screening_hits "
            "WHERE subject_type = 'counterparty'"
        ):
            screening[row["subject_name"]] = dict(row)
    except Exception:
        screening = {}
    for party in shown:
        party["screening"] = screening.get(party["counterparty_name"])

    # SVG layout: customer centre, counterparties inner ring,
    # shared customers outer ring.
    width, height = 960, 620
    cx, cy = width / 2, height / 2
    nodes = [{
        "kind": "customer", "label": customer["full_name"],
        "sublabel": "Customer #{} · {} risk".format(customer_id, customer["risk_rating"]),
        "x": cx, "y": cy, "r": 46, "href": "/customers/{}".format(customer_id),
        "risk": customer["risk_rating"] == "high",
    }]
    edges = []
    max_total = max([p["total"] for p in shown] or [1])
    for index, party in enumerate(shown):
        angle = (2 * math.pi * index / max(len(shown), 1)) - math.pi / 2
        x = cx + 255 * math.cos(angle)
        y = cy + 205 * math.sin(angle)
        party["x"], party["y"] = round(x, 1), round(y, 1)
        nodes.append({
            "kind": "counterparty", "label": party["counterparty_name"],
            "sublabel": "{} · EUR {:,.0f}".format(
                party["counterparty_country"], party["total"]),
            "x": party["x"], "y": party["y"],
            "r": round(24 + 22 * (party["total"] / max_total), 1),
            "href": "/search?q={}".format(party["counterparty_name"]),
            "risk": party["high_risk_country"] or bool(party["screening"]),
            "everyday": party["everyday"],
        })
        edges.append({
            "x1": cx, "y1": cy, "x2": party["x"], "y2": party["y"],
            "width": round(1 + 5 * (party["total"] / max_total), 1),
            "risk": party["high_risk_country"] or bool(party["screening"]),
            "label": "EUR {:,.0f}".format(party["total"]),
            "label_x": round((cx + party["x"]) / 2, 1),
            "label_y": round((cy + party["y"]) / 2, 1),
        })
    for index, other in enumerate(shared):
        angle = (2 * math.pi * index / max(len(shared), 1)) - math.pi / 2 + 0.35
        x = cx + 405 * math.cos(angle)
        y = cy + 265 * math.sin(angle)
        other["x"], other["y"] = round(x, 1), round(y, 1)
        nodes.append({
            "kind": "shared_customer", "label": other["full_name"],
            "sublabel": "{} shared · {} open alerts".format(
                other["shared_parties"], other["open_alerts"]),
            "x": other["x"], "y": other["y"], "r": 30,
            "href": "/network?customer_id={}".format(other["id"]),
            "risk": other["open_alerts"] >= 4,
        })
        # Edge to the first shared risk party position we know.
        anchor = risk_parties[0] if risk_parties else None
        if anchor:
            edges.append({
                "x1": anchor["x"], "y1": anchor["y"],
                "x2": other["x"], "y2": other["y"],
                "width": 1.4, "risk": False, "dashed": True,
                "label": "", "label_x": 0, "label_y": 0,
            })

    insights = []
    risky = [p for p in shown if p["high_risk_country"] or p["screening"]]
    if risky:
        insights.append(
            "{} shown counterparty(ies) are high-risk country or screening "
            "hits: {}.".format(
                len(risky), ", ".join(p["counterparty_name"] for p in risky))
        )
    if shared:
        insights.append(
            "{} other customer(s) share risk-relevant counterparties with "
            "this customer; the closest is {} ({} shared, {} open "
            "alerts).".format(
                len(shared), shared[0]["full_name"],
                shared[0]["shared_parties"], shared[0]["open_alerts"])
        )
    if shown and not shown[0]["everyday"]:
        total_shown = sum(p["total"] for p in shown) or 1
        insights.append(
            "Largest counterparty {} is {:.0f}% of shown activity.".format(
                shown[0]["counterparty_name"],
                shown[0]["total"] / total_shown * 100)
        )
    if not insights:
        insights.append("No risky shared connections in the shown network.")

    return {
        "customer": customer,
        "parties": shown,
        "shared": shared,
        "nodes": nodes,
        "edges": edges,
        "insights": insights,
        "width": width,
        "height": height,
    }
