"""KYC/KYB, UBO, EDD, periodic review and RFI workflow.

Educational purpose only. All customers, documents, owners and requests are
fictional metadata - no real identity documents are stored or checked. The
module models the Alter Domus / Vinted style workflow: verify documents,
identify beneficial owners, apply CDD or EDD, chase missing information with
an RFI, and schedule the next periodic review.
"""

from datetime import date, timedelta


DEMO_TODAY = date.today()  # demo dates anchor to today

BUSINESS_OCCUPATIONS = {
    "Import business owner",
    "Restaurant owner",
    "Retail manager",
}

INDIVIDUAL_DOCUMENTS = [
    ("government_id", "Government ID"),
    ("proof_of_address", "Proof of address"),
    ("source_of_funds", "Source of funds evidence"),
]
BUSINESS_DOCUMENTS = [
    ("registry_extract", "Company registry extract"),
    ("articles", "Articles of association"),
    ("ubo_declaration", "UBO declaration"),
    ("director_id", "Director ID"),
    ("source_of_funds", "Source of funds evidence"),
]
EDD_DOCUMENTS = [
    ("source_of_wealth", "Source of wealth evidence"),
    ("income_evidence", "Income / tax evidence"),
]

UBO_NAMES = [
    "Laura Bennett", "Peter Novak", "Sofia Rossi", "David Meyer",
    "Anna Kowalski", "Mark Hansen", "Elena Costa", "Paul Weber",
]


def _is_business(customer):
    return customer["occupation"] in BUSINESS_OCCUPATIONS


def _due_diligence_level(connection, customer):
    high_alert = connection.execute(
        "SELECT COUNT(*) FROM alerts WHERE customer_id = ? AND severity = 'high'",
        (customer["id"],),
    ).fetchone()[0]
    if (
        customer["risk_rating"] == "high"
        or customer["pep_flag"]
        or high_alert
        or customer["occupation"] == "Import business owner"
    ):
        return "EDD"
    return "CDD"


def _seed_customer(connection, customer):
    customer_id = customer["id"]
    business = _is_business(customer)
    level = _due_diligence_level(connection, customer)

    # Deterministic fictional review dates: some overdue, some due soon.
    if customer_id % 9 == 0:
        next_review = DEMO_TODAY - timedelta(days=12)
        review_status = "overdue"
    elif customer_id % 5 == 0:
        next_review = DEMO_TODAY + timedelta(days=18)
        review_status = "due_soon"
    elif level == "EDD":
        next_review = DEMO_TODAY + timedelta(days=90)
        review_status = "scheduled"
    else:
        next_review = DEMO_TODAY + timedelta(days=365)
        review_status = "scheduled"

    connection.execute(
        """
        INSERT INTO customer_kyc_profiles (
            customer_id, customer_type, due_diligence_level, review_status,
            next_review_date, source_of_funds, source_of_wealth, purpose_of_account
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            customer_id,
            "business" if business else "individual",
            level,
            review_status,
            next_review.isoformat(),
            "Business revenue" if business else "Employment income",
            "Business ownership" if business else "Savings and employment",
            "Business payments" if business else "Everyday banking and savings",
        ),
    )

    documents = list(BUSINESS_DOCUMENTS if business else INDIVIDUAL_DOCUMENTS)
    if level == "EDD":
        documents.extend(EDD_DOCUMENTS)

    for index, (doc_type, label) in enumerate(documents):
        status = "verified"
        expiry = (DEMO_TODAY + timedelta(days=540)).isoformat()
        notes = "Fictional document metadata verified in lab."
        # Deterministic gaps so the queue has real work: Maria (2) is missing
        # source of funds; every 7th customer has an expired proof/registry;
        # every 11th is missing an EDD document where applicable.
        if customer_id == 2 and doc_type == "source_of_funds":
            status, notes = "missing", "Cash deposits need source-of-funds evidence."
        elif customer_id % 7 == 0 and index == 1:
            status = "expired"
            expiry = (DEMO_TODAY - timedelta(days=30)).isoformat()
            notes = "Fictional document expired; request a current copy."
        elif customer_id % 11 == 0 and doc_type in ("source_of_wealth", "ubo_declaration"):
            status, notes = "requested", "Requested from fictional customer; awaiting response."
        connection.execute(
            """
            INSERT INTO kyc_documents (
                customer_id, document_type, label, status, expiry_date, notes,
                verified_by, verified_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                customer_id, doc_type, label, status, expiry, notes,
                "alex.morgan" if status == "verified" else None,
                "2026-12-01" if status == "verified" else None,
            ),
        )

    if business:
        first = UBO_NAMES[customer_id % len(UBO_NAMES)]
        second = UBO_NAMES[(customer_id + 3) % len(UBO_NAMES)]
        connection.executemany(
            """
            INSERT INTO ubos (
                customer_id, full_name, ownership_percent, control_type,
                country, pep_flag, verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (customer_id, first, 60, "Direct ownership", "LT", 0, 1),
                (customer_id, second, 40, "Direct ownership", "DE", 0,
                 0 if customer_id % 11 == 0 else 1),
            ],
        )


def _seed_rfis(connection):
    seeds = [
        (2, 1, "Source of funds for cash deposits",
         "Please explain the source of the four cash deposits totalling EUR 38,400 in November 2026 and provide supporting evidence.",
         "waiting", "high", (DEMO_TODAY + timedelta(days=7)).isoformat()),
        (5, None, "Supplier payment purpose",
         "Please provide invoices and the business purpose for payments to Asia Trading Company.",
         "open", "high", "2026-12-23"),
        (4, None, "Dormant account reactivation",
         "Please explain why the account became active after long inactivity and confirm the source of the EUR 18,000 credit.",
         "overdue", "medium", "2026-12-15"),
        (1, None, "Periodic review confirmation",
         "Please confirm occupation, address and expected monthly income are unchanged.",
         "received", "low", "2026-12-18"),
    ]
    for customer_id, alert_id, subject, question, status, priority, due in seeds:
        exists = connection.execute(
            "SELECT id FROM rfis WHERE customer_id = ? AND subject = ?",
            (customer_id, subject),
        ).fetchone()
        if exists:
            continue
        connection.execute(
            """
            INSERT INTO rfis (
                customer_id, alert_id, subject, question, status, priority,
                due_date, created_by, response, responded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'alex.morgan', ?, ?)
            """,
            (
                customer_id, alert_id, subject, question, status, priority, due,
                "Fictional customer confirmed details are unchanged."
                if status == "received" else None,
                "2026-12-17" if status == "received" else None,
            ),
        )


def ensure_kyc_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS customer_kyc_profiles (
            customer_id INTEGER PRIMARY KEY,
            customer_type TEXT NOT NULL CHECK (customer_type IN ('individual', 'business')),
            due_diligence_level TEXT NOT NULL CHECK (due_diligence_level IN ('CDD', 'EDD')),
            review_status TEXT NOT NULL,
            next_review_date TEXT NOT NULL,
            source_of_funds TEXT NOT NULL,
            source_of_wealth TEXT NOT NULL,
            purpose_of_account TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS kyc_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            document_type TEXT NOT NULL,
            label TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('verified', 'missing', 'expired', 'requested')),
            expiry_date TEXT,
            notes TEXT NOT NULL DEFAULT '',
            verified_by TEXT,
            verified_at TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers(id),
            UNIQUE (customer_id, document_type)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS ubos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            full_name TEXT NOT NULL,
            ownership_percent REAL NOT NULL CHECK (ownership_percent > 0 AND ownership_percent <= 100),
            control_type TEXT NOT NULL,
            country TEXT NOT NULL,
            pep_flag INTEGER NOT NULL DEFAULT 0 CHECK (pep_flag IN (0, 1)),
            verified INTEGER NOT NULL DEFAULT 0 CHECK (verified IN (0, 1)),
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS rfis (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            alert_id INTEGER,
            subject TEXT NOT NULL,
            question TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'waiting', 'received', 'overdue', 'closed')),
            priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high')),
            due_date TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            response TEXT,
            responded_at TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers(id),
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
        """
    )
    customers = connection.execute("SELECT * FROM customers ORDER BY id").fetchall()
    for customer in customers:
        exists = connection.execute(
            "SELECT customer_id FROM customer_kyc_profiles WHERE customer_id = ?",
            (customer["id"],),
        ).fetchone()
        if exists is None:
            _seed_customer(connection, customer)
    _seed_rfis(connection)
    connection.commit()


def completeness(documents):
    documents = list(documents)
    if not documents:
        return 0
    verified = sum(1 for doc in documents if doc["status"] == "verified")
    return round(verified / len(documents) * 100)


def get_customer_kyc(connection, customer_id):
    profile = connection.execute(
        "SELECT * FROM customer_kyc_profiles WHERE customer_id = ?", (customer_id,)
    ).fetchone()
    documents = connection.execute(
        "SELECT * FROM kyc_documents WHERE customer_id = ? ORDER BY id",
        (customer_id,),
    ).fetchall()
    ubos = connection.execute(
        "SELECT * FROM ubos WHERE customer_id = ? ORDER BY ownership_percent DESC",
        (customer_id,),
    ).fetchall()
    rfis = connection.execute(
        "SELECT * FROM rfis WHERE customer_id = ? ORDER BY due_date, id",
        (customer_id,),
    ).fetchall()
    return {
        "profile": profile,
        "documents": documents,
        "ubos": ubos,
        "rfis": rfis,
        "completeness": completeness(documents),
        "missing_count": sum(1 for d in documents if d["status"] != "verified"),
        "open_rfis": sum(1 for r in rfis if r["status"] in ("open", "waiting", "overdue")),
        "ubo_total": sum(float(u["ownership_percent"]) for u in ubos),
    }
