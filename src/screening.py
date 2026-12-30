"""Sanctions / PEP / adverse-media screening lab.

Educational purpose only. The watchlist below is entirely fictional and must
never be used for real screening. The teaching point is disambiguation: a
similar name is only a *potential* hit until date of birth, country and other
identifiers are compared and an analyst records a rationale.
"""

import re
import unicodedata
from difflib import SequenceMatcher


# name, aliases, type, country, birth year (None for entities), notes
FICTIONAL_WATCHLIST = [
    ("Victor Petrov", "Viktor Petrov;V. Petrov", "sanctions", "RU", 1980,
     "Fictional sanctions entry used to teach name-variant matching."),
    ("Anna Smirnova", "Ana Smirnova", "pep", "RU", 1975,
     "Fictional PEP entry: former public official (lab scenario)."),
    ("Ivan Sokoloff", "Ivan Sokolov", "sanctions", "RU", 1968,
     "Fictional sanctions entry with transliteration variant."),
    ("Maria Petrov", "Maria Petrova", "adverse_media", "BG", 1990,
     "Fictional adverse-media entry: fraud investigation reporting."),
    ("Oleg Volkoff", "Oleg Volkov", "sanctions", "BY", 1972,
     "Fictional sanctions entry with transliteration variant."),
    ("Elena Kozlov", "Elena Kozlova", "pep", "UA", 1984,
     "Fictional PEP entry: close associate of a public official."),
    ("Dmitri Orloff", "Dmitri Orlov", "adverse_media", "RU", 1979,
     "Fictional adverse-media entry: corruption reporting."),
    ("Ahmad Khan", "Ahmed Khan", "sanctions", "AF", 1965,
     "Fictional sanctions entry; common-name false-positive exercise."),
    ("Maria Silva", "", "adverse_media", "BR", 1988,
     "Fictional adverse-media entry; very common name, DOB disambiguates."),
    ("Jonas Petrauskas", "", "pep", "LT", 1959,
     "Fictional PEP entry; exact name but different generation."),
    ("Asia Trading Company", "Asia Trading Co", "sanctions", "KP", None,
     "Fictional sanctioned-entity entry used in counterparty screening."),
    ("Baltic Logistics Group", "", "adverse_media", "LT", None,
     "Fictional adverse-media entity: customs investigation reporting."),
]

MATCH_THRESHOLD = 80


def normalize_name(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    return " ".join(sorted(text.split()))


def name_similarity(left, right):
    """Explainable fuzzy score: sequence similarity + token overlap."""
    left_norm = normalize_name(left)
    right_norm = normalize_name(right)
    if not left_norm or not right_norm:
        return 0
    sequence = SequenceMatcher(None, left_norm, right_norm).ratio()
    left_tokens = set(left_norm.split())
    right_tokens = set(right_norm.split())
    token_overlap = len(left_tokens & right_tokens) / max(
        len(left_tokens), len(right_tokens)
    )
    return round((sequence * 0.85 + token_overlap * 0.15) * 100)


def best_name_score(subject_name, entry):
    """Score against the canonical entry name.

    A known alias/transliteration variant adds a small boost, but does not
    turn a fuzzy variant into a perfect score - the analyst should still see
    that Viktor/Victor or Sokolov/Sokoloff are variants, not exact names.
    """
    score = name_similarity(subject_name, entry["full_name"])
    aliases = [
        alias.strip() for alias in (entry["aliases"] or "").split(";") if alias.strip()
    ]
    if normalize_name(subject_name) in [normalize_name(alias) for alias in aliases]:
        if normalize_name(subject_name) != normalize_name(entry["full_name"]):
            score = min(97, score + 3)
            return score, "{} (known variant)".format(entry["full_name"])
    return score, entry["full_name"]


def confidence(subject, entry, name_score):
    """Adjust name score with identifier agreement; return score + reasons."""
    score = name_score
    reasons = ["Name similarity {}%".format(name_score)]
    subject_dob = subject.get("birth_year")
    entry_dob = entry["birth_year"]
    if subject_dob and entry_dob:
        if int(subject_dob) == int(entry_dob):
            score += 5
            reasons.append("Birth year matches ({})".format(entry_dob))
        else:
            score -= 18
            reasons.append(
                "Birth year differs (subject {} vs entry {})".format(
                    subject_dob, entry_dob
                )
            )
    else:
        reasons.append("Birth year not comparable")
    subject_country = subject.get("country")
    if subject_country and entry["country"]:
        if subject_country == entry["country"]:
            score += 5
            reasons.append("Country matches ({})".format(entry["country"]))
        else:
            score -= 6
            reasons.append(
                "Country differs (subject {} vs entry {})".format(
                    subject_country, entry["country"]
                )
            )
    return max(0, min(100, score)), reasons


def ensure_screening_tables(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS watchlist_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            aliases TEXT NOT NULL DEFAULT '',
            entry_type TEXT NOT NULL CHECK (entry_type IN ('sanctions', 'pep', 'adverse_media')),
            country TEXT NOT NULL,
            birth_year INTEGER,
            source TEXT NOT NULL DEFAULT 'Lab watchlist v1 (fictional)',
            notes TEXT NOT NULL DEFAULT '',
            UNIQUE (full_name, entry_type)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS customer_screening_profiles (
            customer_id INTEGER PRIMARY KEY,
            birth_year INTEGER NOT NULL,
            nationality TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS screening_hits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER,
            subject_name TEXT NOT NULL,
            subject_type TEXT NOT NULL CHECK (subject_type IN ('customer', 'counterparty')),
            watchlist_id INTEGER NOT NULL,
            matched_name TEXT NOT NULL,
            name_score INTEGER NOT NULL,
            confidence_score INTEGER NOT NULL,
            match_reasons TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'potential'
                CHECK (status IN ('potential', 'false_positive', 'confirmed', 'escalated')),
            rationale TEXT,
            decided_by TEXT,
            decided_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (customer_id) REFERENCES customers(id),
            FOREIGN KEY (watchlist_id) REFERENCES watchlist_entries(id),
            UNIQUE (subject_type, subject_name, watchlist_id)
        )
        """
    )
    columns = [r[1] for r in connection.execute("PRAGMA table_info(watchlist_entries)")]
    if "active" not in columns:
        connection.execute("ALTER TABLE watchlist_entries ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    if "updated_by" not in columns:
        connection.execute("ALTER TABLE watchlist_entries ADD COLUMN updated_by TEXT")
    for name, aliases, entry_type, country, birth_year, notes in FICTIONAL_WATCHLIST:
        connection.execute(
            """
            INSERT OR IGNORE INTO watchlist_entries (
                full_name, aliases, entry_type, country, birth_year, notes
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, aliases, entry_type, country, birth_year, notes),
        )
    # Deterministic fictional birth years. Viktor Petrov (6) intentionally
    # shares the watchlist birth year so one hit needs real escalation;
    # Jonas (1) and Maria (2) intentionally differ for false-positive work.
    special_years = {1: 1998, 2: 1995, 5: 1992, 6: 1980}
    customers = connection.execute("SELECT * FROM customers ORDER BY id").fetchall()
    for customer in customers:
        birth_year = special_years.get(
            customer["id"], 1970 + (customer["id"] * 7) % 35
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO customer_screening_profiles (
                customer_id, birth_year, nationality
            ) VALUES (?, ?, ?)
            """,
            (customer["id"], birth_year, customer["residence_country"]),
        )
    connection.commit()
    run_screening(connection)


def _subjects(connection):
    subjects = []
    for row in connection.execute(
        """
        SELECT c.id, c.full_name, c.residence_country, p.birth_year, p.nationality
        FROM customers c
        JOIN customer_screening_profiles p ON p.customer_id = c.id
        ORDER BY c.id
        """
    ):
        subjects.append(
            {
                "customer_id": row["id"],
                "name": row["full_name"],
                "type": "customer",
                "country": row["nationality"],
                "birth_year": row["birth_year"],
            }
        )
    for row in connection.execute(
        """
        SELECT DISTINCT counterparty_name, counterparty_country
        FROM transactions ORDER BY counterparty_name
        """
    ):
        subjects.append(
            {
                "customer_id": None,
                "name": row["counterparty_name"],
                "type": "counterparty",
                "country": row["counterparty_country"],
                "birth_year": None,
            }
        )
    return subjects


def screen_name(connection, subject_name, country=None, birth_year=None):
    """Ad-hoc screening of one typed name against the fictional watchlist."""
    results = []
    for entry in connection.execute("SELECT * FROM watchlist_entries WHERE active = 1 ORDER BY id"):
        score, matched = best_name_score(subject_name, entry)
        if score < 60:
            continue
        subject = {"country": country, "birth_year": birth_year}
        conf, reasons = confidence(subject, entry, score)
        results.append(
            {
                "entry": entry,
                "matched_name": matched,
                "name_score": score,
                "confidence_score": conf,
                "reasons": reasons,
            }
        )
    results.sort(key=lambda item: -item["confidence_score"])
    return results


def run_screening(connection):
    """Screen customers + counterparties; idempotent, keeps analyst decisions."""
    entries = connection.execute("SELECT * FROM watchlist_entries WHERE active = 1 ORDER BY id").fetchall()
    created = 0
    for subject in _subjects(connection):
        for entry in entries:
            score, matched = best_name_score(subject["name"], entry)
            if score < MATCH_THRESHOLD:
                continue
            conf, reasons = confidence(subject, entry, score)
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO screening_hits (
                    customer_id, subject_name, subject_type, watchlist_id,
                    matched_name, name_score, confidence_score, match_reasons
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    subject["customer_id"], subject["name"], subject["type"],
                    entry["id"], matched, score, conf, "; ".join(reasons),
                ),
            )
            created += cursor.rowcount
    connection.commit()
    return created


def get_customer_screening(connection, customer_id):
    return connection.execute(
        """
        SELECT h.*, w.full_name AS watchlist_name, w.entry_type, w.country AS entry_country,
               w.birth_year AS entry_birth_year, w.notes AS entry_notes
        FROM screening_hits h
        JOIN watchlist_entries w ON w.id = h.watchlist_id
        WHERE h.customer_id = ?
        ORDER BY h.confidence_score DESC, h.id
        """,
        (customer_id,),
    ).fetchall()
