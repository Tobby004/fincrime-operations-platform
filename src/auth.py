"""Authentication and role-based access control for the FinCrime Ops Lab.

Educational purpose only. Every account below is fictional and exists so the
learner can practise how AML operations teams separate duties:
L1 triage, L2 investigation, senior QA, operations management, and audit.

Passwords are stored only as Werkzeug hashes in SQLite. The plain-text demo
passwords in DEMO_USERS are public teaching credentials for a local fictional
lab - they must never be reused for a real account or a public deployment
without changing them and setting a strong SECRET_KEY.
"""

from werkzeug.security import check_password_hash, generate_password_hash


# Werkzeug defaults to scrypt, but some macOS Python 3.9 builds do not expose
# hashlib.scrypt (AttributeError on Tobby's Mac, 2026-12-21). PBKDF2-SHA256 is
# supported everywhere Flask runs and is the portable choice for this lab.
PASSWORD_HASH_METHOD = "pbkdf2:sha256"


def hash_password(password):
    return generate_password_hash(password, method=PASSWORD_HASH_METHOD)


# ---------------------------------------------------------------------------
# Roles and permissions
# ---------------------------------------------------------------------------
# Permission names use "area:action" so later modules (KYC, screening, SAR,
# rule studio) can add permissions without changing the checking code.

ROLES = {
    "l1_analyst": {
        "label": "L1 Analyst",
        "description": "Triages alerts, assigns work to self, adds notes, closes or escalates with a rationale.",
        "permissions": {
            "dashboard:view",
            "queue:view",
            "customers:view",
            "reports:view",
            "case:write",
            "case:decide",
            "kyc:view",
            "screening:view",
            "screening:decide",
            "kyc:write",
            "rfi:write",
            "sar:view",
            "rules:view",
            "profile:write",
        },
    },
    "l2_investigator": {
        "label": "L2 Investigator",
        "description": "Investigates escalated/complex cases, bulk-assigns work, and records decisions.",
        "permissions": {
            "dashboard:view",
            "queue:view",
            "customers:view",
            "reports:view",
            "case:write",
            "case:decide",
            "case:bulk_assign",
            "screening:confirm",
            "kyc:view",
            "screening:view",
            "screening:decide",
            "kyc:write",
            "rfi:write",
            "sar:view",
            "sar:write",
            "rules:view",
            "rules:run",
            "analytics:view",
            "profile:write",
        },
    },
    "senior_qa": {
        "label": "Senior Analyst / QA",
        "description": "Reviews analyst work, exports reports, and inspects the audit trail.",
        "permissions": {
            "dashboard:view",
            "queue:view",
            "customers:view",
            "reports:view",
            "reports:export",
            "case:write",
            "case:decide",
            "case:bulk_assign",
            "case:qa",
            "screening:confirm",
            "kyc:view",
            "screening:view",
            "screening:decide",
            "kyc:write",
            "rfi:write",
            "audit:view",
            "sar:view",
            "sar:write",
            "sar:approve",
            "rules:view",
            "rules:run",
            "rules:save",
            "watchlist:manage",
            "analytics:view",
            "profile:write",
        },
    },
    "operations_manager": {
        "label": "Operations Manager",
        "description": "Owns queues, workload, SLA and reporting. Does not record case decisions (separation of duties).",
        "permissions": {
            "dashboard:view",
            "queue:view",
            "customers:view",
            "reports:view",
            "reports:export",
            "case:bulk_assign",
            "case:qa",
            "kyc:view",
            "screening:view",
            "audit:view",
            "sar:view",
            "sar:approve",
            "rules:view",
            "rules:run",
            "rules:save",
            "watchlist:manage",
            "analytics:view",
            "profile:write",
        },
    },
    "auditor": {
        "label": "Auditor (read-only)",
        "description": "Can view everything and export evidence, but cannot change a case.",
        "permissions": {
            "dashboard:view",
            "queue:view",
            "customers:view",
            "reports:view",
            "reports:export",
            "kyc:view",
            "screening:view",
            "audit:view",
            "sar:view",
            "rules:view",
            "analytics:view",
            "profile:write",
        },
    },
}


# QA sampling permissions (added with the QA sampling stage).
for _role in ROLES.values():
    _role["permissions"].add("qa_feedback:view")
for _role_name in ("senior_qa", "operations_manager", "auditor"):
    if _role_name in ROLES:
        ROLES[_role_name]["permissions"].add("qa_sample:view")
for _role_name in ("senior_qa", "operations_manager"):
    if _role_name in ROLES:
        ROLES[_role_name]["permissions"].add("qa_sample:write")


DEMO_USERS = [
    # username, display_name, role, demo password (fictional, local lab only)
    ("alex.morgan", "Alex Morgan", "l1_analyst", "Demo-L1-2026!"),  # ggignore - public fictional teaching credential
    ("priya.shah", "Priya Shah", "l2_investigator", "Demo-L2-2026!"),  # ggignore - public fictional teaching credential
    ("sam.okafor", "Sam Okafor", "senior_qa", "Demo-QA-2026!"),  # ggignore - public fictional teaching credential
    ("maria.garcia", "Maria Garcia", "operations_manager", "Demo-Mgr-2026!"),  # ggignore - public fictional teaching credential
    ("james.wilson", "James Wilson", "auditor", "Demo-Audit-2026!"),  # ggignore - public fictional teaching credential
]


def role_label(role):
    return ROLES.get(role, {}).get("label", role.replace("_", " ").title())


def role_description(role):
    return ROLES.get(role, {}).get("description", "")


def permissions_for(role):
    return sorted(ROLES.get(role, {}).get("permissions", set()))


def has_permission(user, permission):
    if not user:
        return False
    return permission in ROLES.get(user.get("role"), {}).get("permissions", set())


def ensure_auth_tables(connection):
    """Create users + system audit tables and seed fictional demo accounts."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            last_login_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS system_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    for username, display_name, role, password in DEMO_USERS:
        existing = connection.execute(
            "SELECT id, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO users (username, display_name, role, password_hash)
                VALUES (?, ?, ?, ?)
                """,
                (username, display_name, role, hash_password(password)),
            )
        elif str(existing["password_hash"]).startswith("scrypt:"):
            # Repair demo accounts seeded on a machine with scrypt support so
            # they still work on a Mac Python build without hashlib.scrypt.
            connection.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (hash_password(password), existing["id"]),
            )
    connection.commit()


def row_to_user(row):
    if row is None:
        return None
    user = dict(row)
    user.pop("password_hash", None)
    user["role_label"] = role_label(user["role"])
    user["role_description"] = role_description(user["role"])
    user["permissions"] = permissions_for(user["role"])
    parts = user["display_name"].split()
    user["initials"] = "".join(part[0] for part in parts[:2]).upper() or "AM"
    # Backwards-compatible keys used by existing templates.
    user["name"] = user["display_name"]
    return user


def get_user_by_id(connection, user_id):
    row = connection.execute(
        "SELECT * FROM users WHERE id = ? AND is_active = 1", (user_id,)
    ).fetchone()
    return row_to_user(row)


def get_user_by_username(connection, username):
    row = connection.execute(
        "SELECT * FROM users WHERE username = ? AND is_active = 1",
        ((username or "").strip().lower(),),
    ).fetchone()
    return row


def authenticate(connection, username, password):
    """Return the public user dict on success, otherwise None."""
    row = get_user_by_username(connection, username)
    if row is None:
        return None
    if not check_password_hash(row["password_hash"], password or ""):
        return None
    connection.execute(
        "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?",
        (row["id"],),
    )
    connection.commit()
    refreshed = connection.execute(
        "SELECT * FROM users WHERE id = ?", (row["id"],)
    ).fetchone()
    return row_to_user(refreshed)


def list_assignable_users(connection):
    """Active users who may own case work (excludes manager/auditor)."""
    rows = connection.execute(
        "SELECT * FROM users WHERE is_active = 1 ORDER BY display_name"
    ).fetchall()
    users = [row_to_user(row) for row in rows]
    return [user for user in users if has_permission(user, "case:write")]


def add_system_audit(connection, username, action, details):
    connection.execute(
        """
        INSERT INTO system_audit_log (username, action, details)
        VALUES (?, ?, ?)
        """,
        (username or "anonymous", action, details),
    )
    connection.commit()
