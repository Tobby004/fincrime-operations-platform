"""Create the Financial Crime Alert Triage Lab database.

All customers and transactions in this file are fictional and were created
only for learning and portfolio demonstration.
"""

import sqlite3
from datetime import date, timedelta
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"


CUSTOMERS = [
    # id, full_name, residence_country, occupation, risk_rating,
    # pep_flag, account_opened, expected_monthly_income_eur
    (1, "Jonas Petrauskas", "LT", "Teacher", "low", 0, "2023-04-12", 1800),
    (2, "Maria Silva", "LT", "Shop assistant", "medium", 0, "2024-02-03", 1400),
    (3, "Tomas Novak", "LT", "Freelance designer", "medium", 0, "2024-06-18", 2200),
    (4, "Elena Petrova", "LT", "Retired", "low", 0, "2021-09-01", 900),
    (5, "Ahmed Khan", "LT", "Import business owner", "high", 0, "2023-11-20", 6000),
    (6, "Viktor Petrov", "LT", "Consultant", "medium", 0, "2024-01-15", 3500),
]


TRANSACTIONS = [
    # customer_id, txn_date, direction, amount_eur, counterparty_name,
    # counterparty_country, channel, description
    # Customer 1: normal salary and living expenses.
    (1, "2026-11-01", "credit", 1820, "Vilnius School", "LT", "bank_transfer", "Monthly salary"),
    (1, "2026-11-03", "debit", 650, "Landlord", "LT", "bank_transfer", "Rent"),
    (1, "2026-11-10", "debit", 120, "Supermarket", "LT", "card", "Groceries"),

    # Customer 2: repeated cash deposits just below 10,000 EUR.
    (2, "2026-11-04", "credit", 9500, "Cash deposit", "LT", "cash", "Cash deposit"),
    (2, "2026-11-05", "credit", 9800, "Cash deposit", "LT", "cash", "Cash deposit"),
    (2, "2026-11-07", "credit", 9200, "Cash deposit", "LT", "cash", "Cash deposit"),
    (2, "2026-11-09", "credit", 9900, "Cash deposit", "LT", "cash", "Cash deposit"),

    # Customer 3: large amount received and sent onward the next day.
    (3, "2026-11-12", "credit", 25000, "North Studio Ltd", "GB", "bank_transfer", "Project payment"),
    (3, "2026-11-13", "debit", 24500, "Quick Transfer Services", "DE", "bank_transfer", "Onward payment"),

    # Customer 4: long inactivity, then a large transaction.
    (4, "2024-01-15", "credit", 850, "Pension Office", "LT", "bank_transfer", "Pension"),
    (4, "2026-11-15", "credit", 18000, "Unknown Sender", "LT", "bank_transfer", "Family support"),

    # Customer 5: payment connected to a high-risk country in this lab.
    (5, "2026-11-18", "debit", 7500, "Asia Trading Company", "KP", "bank_transfer", "Supplier payment"),
    (5, "2026-11-20", "credit", 6200, "Local Retail Client", "LT", "bank_transfer", "Sales income"),

    # Customer 6: normal-looking income; the name will be used later
    # for a fictional sanctions/PEP fuzzy-matching exercise.
    (6, "2026-11-01", "credit", 3400, "Consulting Client", "LT", "bank_transfer", "Consulting fee"),
    (6, "2026-11-06", "debit", 900, "Landlord", "LT", "bank_transfer", "Rent"),
]


# ---------------------------------------------------------------------------
# Phase 1 realistic synthetic dataset
# Educational purpose only: every generated customer and transaction below is
# fictional. A fixed random seed makes the demo reproducible for learning.
# ---------------------------------------------------------------------------
import random

_rng = random.Random(42)
_FIRST_NAMES = [
    "Anna", "Ben", "Clara", "David", "Eva", "Felix", "Greta", "Hugo",
    "Ieva", "Jonas", "Klara", "Lukas", "Marta", "Noah", "Olga", "Paulius",
    "Rasa", "Simon", "Tina", "Ugnė", "Vera", "Wiktor", "Yara", "Zofia",
    "Adam", "Brigita", "Casper", "Dalia", "Emil", "Freya",
]
_LAST_NAMES = [
    "Novak", "Kowalski", "Petrauskas", "Silva", "Meyer", "Fischer",
    "Weber", "Costa", "Rossi", "Dubois", "Horvat", "Nagy", "Popov",
    "Ivanov", "Berg", "Larsen", "Hansen", "Müller", "Schmidt", "Klein",
]
_OCCUPATIONS = [
    ("Nurse", 2100), ("Software developer", 3800), ("Teacher", 1900),
    ("Logistics coordinator", 2400), ("Retail manager", 2300),
    ("Freelance photographer", 2600), ("Accountant", 3100),
    ("Construction supervisor", 2900), ("Restaurant owner", 4200),
    ("Delivery driver", 1800), ("Marketing specialist", 3000),
    ("Import business owner", 6500),
]
_EMPLOYERS = ["Northwind Labs", "Baltic Retail Group", "City Services", "Apex Logistics", "Blue Peak Studio"]
_LANDLORDS = ["Property Manager", "City Rentals", "Home Lease Ltd"]
_SHOPS = ["Supermarket", "City Market", "Fresh Foods"]

# Customers 37-42 are deliberate fictional fuzzy-name-match exercises.
_NAME_MATCH_CUSTOMERS = {
    37: "Ana Smirnova",
    38: "Ivan Sokolov",
    39: "Maria Petrova",
    40: "Oleg Volkov",
    41: "Elena Kozlova",
    42: "Dmitri Orlov",
}
_DORMANT_IDS = set(range(50, 56))

_generated_customers = []
_generated_transactions = []
_used_names = {customer[1] for customer in CUSTOMERS}

for customer_id in range(7, 61):
    if customer_id in _NAME_MATCH_CUSTOMERS:
        full_name = _NAME_MATCH_CUSTOMERS[customer_id]
    else:
        while True:
            full_name = "{} {}".format(
                _rng.choice(_FIRST_NAMES), _rng.choice(_LAST_NAMES)
            )
            if full_name not in _used_names:
                break
    _used_names.add(full_name)
    occupation, income = _OCCUPATIONS[(customer_id * 5) % len(_OCCUPATIONS)]
    income = int(income * _rng.uniform(0.85, 1.25))
    risk = "high" if customer_id % 11 == 0 else "medium" if customer_id % 3 == 0 else "low"
    opened = "20{}-{:02d}-{:02d}".format(
        _rng.randint(21, 24), _rng.randint(1, 12), _rng.randint(1, 28)
    )
    _generated_customers.append(
        (customer_id, full_name, "LT", occupation, risk, 0, opened, income)
    )

    if customer_id in _DORMANT_IDS:
        _generated_transactions.extend([
            (customer_id, "2024-02-10", "credit", round(income * 0.9, 2),
             _rng.choice(_EMPLOYERS), "LT", "bank_transfer", "Monthly salary"),
            (customer_id, "2026-11-16", "credit", _rng.randint(8000, 24000),
             "Family Member", "LT", "bank_transfer", "Family support"),
        ])
        continue

    # Eight months of ordinary activity: salary, rent, groceries.
    for month in range(4, 12):
        _generated_transactions.append((
            customer_id, "2026-{:02d}-01".format(month), "credit",
            round(income * _rng.uniform(0.96, 1.04), 2),
            _rng.choice(_EMPLOYERS), "LT", "bank_transfer", "Monthly salary",
        ))
        _generated_transactions.append((
            customer_id, "2026-{:02d}-04".format(month), "debit",
            round(income * _rng.uniform(0.28, 0.38), 2),
            _rng.choice(_LANDLORDS), "LT", "bank_transfer", "Rent",
        ))
        _generated_transactions.append((
            customer_id, "2026-{:02d}-12".format(month), "debit",
            round(_rng.uniform(70, 240), 2),
            _rng.choice(_SHOPS), "LT", "card", "Groceries",
        ))

    # Pattern A: possible structuring (customers 7-14).
    if 7 <= customer_id <= 14:
        for offset, amount in enumerate([9300, 9700, 9500, 9900]):
            _generated_transactions.append((
                customer_id, "2026-11-{:02d}".format(3 + offset * 2),
                "credit", amount, "Cash deposit", "LT", "cash", "Cash deposit",
            ))
        _generated_transactions.append((
            customer_id, "2026-11-18", "debit", 4200,
            "Asia Trading Company", "IR", "bank_transfer", "Supplier payment",
        ))

    # Pattern B: rapid in-and-out / pass-through behaviour (15-24).
    if 15 <= customer_id <= 24:
        for pair, day in enumerate([5, 19] if customer_id <= 19 else [8]):
            amount = _rng.randint(12000, 32000)
            _generated_transactions.append((
                customer_id, "2026-11-{:02d}".format(day), "credit", amount,
                "North Studio Ltd", "GB", "bank_transfer", "Project payment",
            ))
            _generated_transactions.append((
                customer_id, "2026-11-{:02d}".format(day + 1), "debit",
                round(amount * _rng.uniform(0.92, 0.99), 2),
                "Quick Transfer Services", "DE", "bank_transfer", "Onward payment",
            ))

    # Pattern C: lab high-risk-country counterparties (25-36).
    if 25 <= customer_id <= 36:
        for day, country in [(7, "KP"), (21, "SY")]:
            _generated_transactions.append((
                customer_id, "2026-11-{:02d}".format(day), "debit",
                _rng.randint(1800, 9500), "Asia Trading Company", country,
                "bank_transfer", "Supplier payment",
            ))

CUSTOMERS.extend(_generated_customers)
TRANSACTIONS.extend(_generated_transactions)


def main(db_path=None):
    db_path = Path(db_path) if db_path else DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(db_path))
    try:
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")

        cursor.execute("DROP TABLE IF EXISTS transactions")
        cursor.execute("DROP TABLE IF EXISTS customers")

        cursor.execute(
            """
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL,
                residence_country TEXT NOT NULL,
                occupation TEXT NOT NULL,
                risk_rating TEXT NOT NULL
                    CHECK (risk_rating IN ('low', 'medium', 'high')),
                pep_flag INTEGER NOT NULL DEFAULT 0
                    CHECK (pep_flag IN (0, 1)),
                account_opened TEXT NOT NULL,
                expected_monthly_income_eur REAL NOT NULL
            )
            """
        )

        cursor.execute(
            """
            CREATE TABLE transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                txn_date TEXT NOT NULL,
                direction TEXT NOT NULL
                    CHECK (direction IN ('credit', 'debit')),
                amount_eur REAL NOT NULL CHECK (amount_eur > 0),
                counterparty_name TEXT NOT NULL,
                counterparty_country TEXT NOT NULL,
                channel TEXT NOT NULL,
                description TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            )
            """
        )

        cursor.executemany(
            """
            INSERT INTO customers (
                id, full_name, residence_country, occupation, risk_rating,
                pep_flag, account_opened, expected_monthly_income_eur
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            CUSTOMERS,
        )

        cursor.executemany(
            """
            INSERT INTO transactions (
                customer_id, txn_date, direction, amount_eur,
                counterparty_name, counterparty_country, channel, description
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            TRANSACTIONS,
        )


        # Anchor fictional transaction dates so the newest is yesterday.
        # Done at seed time, before detection, so alert evidence dates and
        # transaction dates always agree.
        newest = cursor.execute("SELECT MAX(txn_date) FROM transactions").fetchone()[0]
        if newest:
            shift = (date.today() - timedelta(days=1) - date.fromisoformat(newest)).days
            if shift > 0:
                cursor.execute(
                    "UPDATE transactions SET txn_date = date(txn_date, ?)",
                    ("+{} days".format(shift),),
                )
        connection.commit()

        customer_count = cursor.execute(
            "SELECT COUNT(*) FROM customers"
        ).fetchone()[0]
        transaction_count = cursor.execute(
            "SELECT COUNT(*) FROM transactions"
        ).fetchone()[0]

        print("Database created: data/triage.db")
        print("Customers: {}".format(customer_count))
        print("Transactions: {}".format(transaction_count))
        print("")
        print("Customer summary:")

        rows = cursor.execute(
            """
            SELECT
                c.id,
                c.full_name,
                COUNT(t.id) AS transaction_count,
                COALESCE(SUM(CASE WHEN t.direction = 'credit'
                                  THEN t.amount_eur ELSE 0 END), 0) AS total_credit,
                COALESCE(SUM(CASE WHEN t.direction = 'debit'
                                  THEN t.amount_eur ELSE 0 END), 0) AS total_debit
            FROM customers AS c
            LEFT JOIN transactions AS t ON t.customer_id = c.id
            GROUP BY c.id, c.full_name
            ORDER BY c.id
            """
        ).fetchall()

        for customer_id, name, count, total_credit, total_debit in rows[:6]:
            print(
                "{} | {} | {} transactions | credit EUR {:,.2f} | debit EUR {:,.2f}".format(
                    customer_id, name, count, total_credit, total_debit
                )
            )
        print("... plus {} generated fictional customers".format(max(0, len(rows) - 6)))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
