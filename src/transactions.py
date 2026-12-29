"""Transaction explorer queries for the FinCrime Ops Lab.

Educational only, fictional data. Analysts spend most of their time in
transaction data, so this module powers a searchable, filterable explorer
with summary totals that always match the current filter set.
"""

HIGH_RISK_COUNTRIES = {"AF", "IR", "KP", "MM", "SY"}
CHANNELS = ("bank_transfer", "card", "cash")
PAGE_SIZE = 25


def _filters(args):
    clauses, params = [], []
    q = (args.get("q") or "").strip()
    if q:
        clauses.append(
            "(c.full_name LIKE ? OR t.counterparty_name LIKE ? "
            "OR t.description LIKE ?)"
        )
        params += ["%{}%".format(q)] * 3
    customer = (args.get("customer") or "").strip()
    if customer.isdigit():
        clauses.append("t.customer_id = ?")
        params.append(int(customer))
    direction = args.get("direction") or ""
    if direction in ("credit", "debit"):
        clauses.append("t.direction = ?")
        params.append(direction)
    channel = args.get("channel") or ""
    if channel in CHANNELS:
        clauses.append("t.channel = ?")
        params.append(channel)
    country = (args.get("country") or "").strip().upper()
    if len(country) == 2 and country.isalpha():
        clauses.append("t.counterparty_country = ?")
        params.append(country)
    if args.get("high_risk") == "1":
        marks = ",".join("?" * len(HIGH_RISK_COUNTRIES))
        clauses.append("t.counterparty_country IN ({})".format(marks))
        params += sorted(HIGH_RISK_COUNTRIES)
    for key, op in (("min_amount", ">="), ("max_amount", "<=")):
        raw = (args.get(key) or "").strip()
        if raw:
            try:
                clauses.append("t.amount_eur {} ?".format(op))
                params.append(float(raw))
            except ValueError:
                pass
    for key, op in (("date_from", ">="), ("date_to", "<=")):
        raw = (args.get(key) or "").strip()
        if len(raw) == 10:
            clauses.append("t.txn_date {} ?".format(op))
            params.append(raw)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def explore_transactions(connection, args):
    where, params = _filters(args)
    base = "FROM transactions t JOIN customers c ON c.id = t.customer_id" + where
    summary = connection.execute(
        """
        SELECT COUNT(*) AS total,
          COALESCE(SUM(t.direction = 'credit'), 0) AS credits,
          COALESCE(SUM(t.direction = 'debit'), 0) AS debits,
          COALESCE(SUM(CASE WHEN t.direction = 'credit'
                            THEN t.amount_eur ELSE 0 END), 0) AS credit_total,
          COALESCE(SUM(CASE WHEN t.direction = 'debit'
                            THEN t.amount_eur ELSE 0 END), 0) AS debit_total,
          COALESCE(SUM(t.channel = 'cash'), 0) AS cash_count
        """ + base,
        params,
    ).fetchone()
    sort = args.get("sort") or "date_desc"
    order = {
        "date_desc": "t.txn_date DESC, t.id DESC",
        "date_asc": "t.txn_date ASC, t.id ASC",
        "amount_desc": "t.amount_eur DESC",
        "amount_asc": "t.amount_eur ASC",
    }.get(sort, "t.txn_date DESC, t.id DESC")
    try:
        page = max(1, int(args.get("page") or 1))
    except ValueError:
        page = 1
    pages = max(1, -(-summary["total"] // PAGE_SIZE))
    page = min(page, pages)
    rows = connection.execute(
        """
        SELECT t.*, c.full_name,
          (SELECT COUNT(*) FROM alerts a WHERE a.customer_id = t.customer_id
             AND a.status IN ('new', 'in_review')) AS open_alerts
        """ + base + " ORDER BY " + order + " LIMIT ? OFFSET ?",
        params + [PAGE_SIZE, (page - 1) * PAGE_SIZE],
    ).fetchall()
    enriched = []
    for row in rows:
        item = dict(row)
        item["high_risk"] = item["counterparty_country"] in HIGH_RISK_COUNTRIES
        enriched.append(item)
    return {
        "rows": enriched,
        "summary": summary,
        "page": page,
        "pages": pages,
        "sort": sort,
    }
