"""Case timeline for the FinCrime Ops Lab.

Educational only, fictional data. One chronological feed per customer
merging alerts, audit actions, notes, KYC documents, RFIs, screening
hits, SAR reports, QA reviews and large transactions, so an analyst can
read the whole story without opening eight pages.
"""


def _exists(connection, table):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def customer_timeline(connection, customer_id):
    events = []

    def add(when, kind, title, detail="", link=""):
        if when:
            events.append({
                "when": str(when)[:16], "kind": kind, "title": title,
                "detail": detail or "", "link": link,
            })

    customer = connection.execute(
        "SELECT * FROM customers WHERE id = ?", (customer_id,)
    ).fetchone()
    if customer:
        add(customer["account_opened"], "account", "Account opened",
            "{} · {} · expected income €{:,.0f}/month".format(
                customer["occupation"], customer["residence_country"],
                customer["expected_monthly_income_eur"]))

    for row in connection.execute(
        "SELECT * FROM transactions WHERE customer_id = ? AND amount_eur >= 9000 "
        "ORDER BY txn_date", (customer_id,)
    ):
        add(row["txn_date"], "transaction",
            "€{:,.0f} {} — {}".format(row["amount_eur"], row["direction"],
                                      row["counterparty_name"]),
            "{} · {} · {}".format(row["counterparty_country"],
                                  row["channel"].replace("_", " "),
                                  row["description"]),
            "/transactions?customer={}".format(customer_id))

    for row in connection.execute(
        "SELECT * FROM alerts WHERE customer_id = ?", (customer_id,)
    ):
        add(row["created_at"], "alert",
            "Alert #{}: {} ({} · {})".format(
                row["id"], row["rule_name"], row["severity"], row["score"]),
            row["reason"], "/alerts/{}".format(row["id"]))

    for row in connection.execute(
        """
        SELECT al.* FROM audit_log al JOIN alerts a ON a.id = al.alert_id
        WHERE a.customer_id = ?
        """, (customer_id,)
    ):
        add(row["created_at"], "audit",
            "{} by {}".format(row["action"].replace("_", " ").title(),
                              row["analyst"]),
            row["details"], "/alerts/{}".format(row["alert_id"]))

    for row in connection.execute(
        """
        SELECT n.* FROM case_notes n JOIN alerts a ON a.id = n.alert_id
        WHERE a.customer_id = ?
        """, (customer_id,)
    ):
        add(row["created_at"], "note",
            "Case note by {}".format(row["analyst"]), row["note"],
            "/alerts/{}".format(row["alert_id"]))

    if _exists(connection, "kyc_documents"):
        for row in connection.execute(
            "SELECT * FROM kyc_documents WHERE customer_id = ?", (customer_id,)
        ):
            add(row["verified_at"], "kyc",
                "KYC document {}: {}".format(row["label"], row["status"]),
                row["notes"] or "", "/customers/{}".format(customer_id))

    if _exists(connection, "rfis"):
        for row in connection.execute(
            "SELECT * FROM rfis WHERE customer_id = ?", (customer_id,)
        ):
            add(row["created_at"], "rfi",
                "RFI #{} sent: {}".format(row["id"], row["subject"]),
                row["question"], "/rfis")
            add(row["responded_at"], "rfi",
                "RFI #{} response received".format(row["id"]),
                row["response"] or "", "/rfis")

    if _exists(connection, "screening_hits"):
        for row in connection.execute(
            "SELECT * FROM screening_hits WHERE customer_id = ?", (customer_id,)
        ):
            add(row["created_at"], "screening",
                "Screening hit: {} (confidence {})".format(
                    row["matched_name"], row["confidence_score"]),
                row["match_reasons"], "/screening/hits/{}".format(row["id"]))
            add(row["decided_at"], "screening",
                "Screening decided: {}".format(row["status"].replace("_", " ")),
                row["rationale"] or "", "/screening/hits/{}".format(row["id"]))

    if _exists(connection, "sar_reports"):
        for row in connection.execute(
            "SELECT * FROM sar_reports WHERE customer_id = ?", (customer_id,)
        ):
            add(row["created_at"], "sar",
                "SAR-style report {} created ({})".format(
                    row["reference"], row["status"]),
                "Fictional educational report, never filed.",
                "/sar/{}".format(row["id"]))

    if _exists(connection, "qa_samples"):
        for row in connection.execute(
            """
            SELECT q.* FROM qa_samples q JOIN alerts a ON a.id = q.alert_id
            WHERE a.customer_id = ? AND q.reviewed_at IS NOT NULL
            """, (customer_id,)
        ):
            add(row["reviewed_at"], "qa",
                "QA review: {} (alert #{})".format(
                    (row["verdict"] or "").replace("_", " "), row["alert_id"]),
                row["feedback"] or "", "/qa-sampling")

    events.sort(key=lambda item: item["when"], reverse=True)
    return events
