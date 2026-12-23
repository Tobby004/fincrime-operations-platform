"""API transaction ingestion simulation.

Educational purpose only, fictional transactions. Demonstrates the controls
a real ingestion API needs: authentication handled by the route, strict
validation, and idempotency so a retried request cannot duplicate money.
"""

from datetime import date


CHANNELS = {"bank_transfer", "card", "cash"}
DIRECTIONS = {"credit", "debit"}


def ensure_ingestion_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS api_ingestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            external_id TEXT NOT NULL UNIQUE,
            transaction_id INTEGER NOT NULL,
            source TEXT NOT NULL DEFAULT 'api-simulator',
            received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (transaction_id) REFERENCES transactions(id)
        )
        """
    )
    connection.commit()


def validate_payload(connection, payload):
    errors = {}
    if not isinstance(payload, dict):
        return {"payload": "JSON object required"}

    external_id = payload.get("external_id")
    if not external_id or not isinstance(external_id, str) or len(external_id) < 4:
        errors["external_id"] = "Required, at least 4 characters (idempotency key)"

    customer_id = payload.get("customer_id")
    if not isinstance(customer_id, int):
        errors["customer_id"] = "Required integer"
    elif connection.execute(
        "SELECT id FROM customers WHERE id = ?", (customer_id,)
    ).fetchone() is None:
        errors["customer_id"] = "Customer not found"

    txn_date = payload.get("txn_date")
    try:
        date.fromisoformat(txn_date)
    except (TypeError, ValueError):
        errors["txn_date"] = "Required ISO date YYYY-MM-DD"

    if payload.get("direction") not in DIRECTIONS:
        errors["direction"] = "Must be credit or debit"

    amount = payload.get("amount_eur")
    if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
        errors["amount_eur"] = "Required positive number"
    elif amount > 1000000:
        errors["amount_eur"] = "Above lab limit of EUR 1,000,000"

    counterparty = payload.get("counterparty_name")
    if not counterparty or not isinstance(counterparty, str) or len(counterparty.strip()) < 2:
        errors["counterparty_name"] = "Required"

    country = payload.get("counterparty_country")
    if not country or not isinstance(country, str) or len(country) != 2:
        errors["counterparty_country"] = "Required 2-letter country code"

    if payload.get("channel") not in CHANNELS:
        errors["channel"] = "Must be bank_transfer, card or cash"

    return errors


def ingest_transaction(connection, payload, source="api-simulator"):
    """Insert once per external_id. Returns (status, body)."""
    ensure_ingestion_tables(connection)
    errors = validate_payload(connection, payload)
    if errors:
        return 422, {"error": "validation_failed", "fields": errors}

    existing = connection.execute(
        "SELECT transaction_id FROM api_ingestions WHERE external_id = ?",
        (payload["external_id"],),
    ).fetchone()
    if existing is not None:
        return 200, {
            "status": "duplicate_ignored",
            "external_id": payload["external_id"],
            "transaction_id": existing[0],
            "message": "Already ingested; idempotency key prevented a duplicate.",
        }

    cursor = connection.execute(
        """
        INSERT INTO transactions (
            customer_id, txn_date, direction, amount_eur,
            counterparty_name, counterparty_country, channel, description
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            payload["customer_id"],
            payload["txn_date"],
            payload["direction"],
            float(payload["amount_eur"]),
            payload["counterparty_name"].strip(),
            payload["counterparty_country"].upper(),
            payload["channel"],
            (payload.get("description") or "API-ingested fictional transaction")[:200],
        ),
    )
    transaction_id = cursor.lastrowid
    connection.execute(
        "INSERT INTO api_ingestions (external_id, transaction_id, source) "
        "VALUES (?, ?, ?)",
        (payload["external_id"], transaction_id, source),
    )
    connection.commit()
    return 201, {
        "status": "created",
        "external_id": payload["external_id"],
        "transaction_id": transaction_id,
        "message": "Fictional transaction ingested. Run detection to evaluate rules.",
    }
