"""Web application for the FinCrime Operations Platform (educational lab).

Functional pages: login with role-based access, dashboard, searchable alert
queue, alert investigation, customers, reports with CSV export, analyst
profile, and a system/case audit view for senior, manager and auditor roles.
Every analyst action is audited. All people and data are fictional.

Run:
    python src/app.py
Then open:
    http://127.0.0.1:5001
"""

import csv
import functools
import io
import math
import os
import secrets
import sqlite3
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

sys.path.insert(0, str(Path(__file__).resolve().parent))

from customer_risk import build_customer_360
from kyc import completeness, ensure_kyc_tables, get_customer_kyc
from screening import ensure_screening_tables, get_customer_screening, run_screening, screen_name
from detect_alerts import RULE_CATALOG, run_detection
from network import build_network
from cases import ensure_case_tables, get_workflow
from sar import REPORT_FIELDS, ensure_sar_tables, generate_draft, render_case_pack
from rule_studio import RULES as STUDIO_RULES, ensure_rule_tables, run_backtest, save_version
from analytics import build_analytics
from ingestion import ensure_ingestion_tables, ingest_transaction
from transactions import explore_transactions
from timeline import customer_timeline
from notifications import (
    ensure_notification_tables, notify, smart_assign, unread_count, workload,
)
from qa_sampling import (
    VERDICTS as QA_VERDICTS,
    decided_alerts,
    draw_sample,
    ensure_qa_sampling_tables,
    qa_stats,
    sample_rows,
)
from auth import (
    DEMO_USERS,
    add_system_audit,
    authenticate,
    ensure_auth_tables,
    get_user_by_id,
    get_user_by_username,
    has_permission,
    hash_password,
    list_assignable_users,
    role_label,
)


BASE_DIR = Path(__file__).resolve().parent.parent
_default_db = (
    "/tmp/fincrime-triage.db" if os.environ.get("VERCEL")
    else BASE_DIR / "data" / "triage.db"
)
DB_PATH = Path(os.environ.get("FINCRIME_DB_PATH", _default_db))


def _bootstrap_demo_database():
    """Build the fictional demo DB atomically on serverless cold start."""
    if DB_PATH.exists():
        try:
            check = sqlite3.connect(str(DB_PATH), timeout=30)
            count = check.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
            check.close()
            if count:
                return
        except sqlite3.Error:
            pass
    import init_db
    import tempfile

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix="fincrime-", suffix=".db", dir=str(DB_PATH.parent)
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        init_db.main(temp_path)
        connection = sqlite3.connect(str(temp_path), timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            run_detection(connection)
        finally:
            connection.close()
        os.replace(str(temp_path), str(DB_PATH))
    finally:
        if temp_path.exists():
            temp_path.unlink()


if os.environ.get("VERCEL"):
    _bootstrap_demo_database()

app = Flask(
    __name__,
    template_folder=str(Path(__file__).resolve().parent / "templates"),
    static_folder=str(Path(__file__).resolve().parent / "static"),
)
# Set SECRET_KEY in the hosting environment. The fallback is for local demo use.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 86400
@app.context_processor
def _today_context():
    return {"today_iso": date.today().isoformat(),
            "due_iso": (date.today() + timedelta(days=7)).isoformat()}


app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)


def get_db():
    if not DB_PATH.exists():
        raise RuntimeError(
            "Database not found. Run python3 src/init_db.py, "
            "then python3 src/detect_alerts.py"
        )
    connection = sqlite3.connect(str(DB_PATH), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    _ensure_schema_once(connection)
    return connection


_initialized_db_paths = set()
_schema_lock = threading.Lock()


def _ensure_schema_once(connection):
    """Seed/check schema once per database per process, not per request.

    Screening and KYC seeding scan every customer; running them on every
    page load made the hosted demo sluggish.
    """
    key = str(Path(DB_PATH).resolve())
    if key in _initialized_db_paths:
        return
    with _schema_lock:
        if key in _initialized_db_paths:
            return
        ensure_note_tables(connection)
        ensure_case_tables(connection)
        ensure_auth_tables(connection)
        ensure_kyc_tables(connection)
        ensure_screening_tables(connection)
        ensure_sar_tables(connection)
        ensure_rule_tables(connection)
        ensure_ingestion_tables(connection)
        ensure_qa_sampling_tables(connection)
        ensure_notification_tables(connection)
        _initialized_db_paths.add(key)


def ensure_note_tables(connection):
    """Create notes/audit tables if the CLI stage was not run yet."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS case_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL,
            analyst TEXT NOT NULL,
            note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER NOT NULL,
            analyst TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES alerts(id)
        )
        """
    )
    connection.commit()


@app.template_filter("money")
def money(value):
    return "EUR {:,.2f}".format(value)


SLA_DAYS = {"high": 3, "medium": 7, "low": 14}
DEMO_TODAY = date.today()  # demo dates anchor to today


def enrich_alert(row):
    """Return an alert dict with educational SLA/ageing indicators."""
    alert = dict(row)
    try:
        created = datetime.strptime(alert["created_at"][:10], "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError):
        created = DEMO_TODAY
    today = max(date.today(), DEMO_TODAY)
    due = created + timedelta(days=SLA_DAYS.get(alert["severity"], 5))
    alert["age_days"] = max(0, (today - created).days)
    alert["due_date"] = due.isoformat()
    if alert["status"] in ("closed", "escalated"):
        alert["sla_state"] = "complete"
        alert["sla_label"] = "Decision recorded"
    elif due < today:
        alert["sla_state"] = "overdue"
        alert["sla_label"] = "Overdue by {}d".format((today - due).days)
    elif due <= today + timedelta(days=1):
        alert["sla_state"] = "due_soon"
        alert["sla_label"] = "Due {}".format(due.isoformat())
    else:
        alert["sla_state"] = "on_track"
        alert["sla_label"] = "Due {}".format(due.isoformat())
    return alert


def current_user():
    """Return the logged-in fictional user for this request, or None."""
    if "current_user" in g:
        return g.current_user
    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return None
    try:
        connection = get_db()
        try:
            g.current_user = get_user_by_id(connection, user_id)
        finally:
            connection.close()
    except RuntimeError:
        g.current_user = None
    if g.current_user is None:
        session.pop("user_id", None)
    return g.current_user


def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_current_analyst():
    user = current_user()
    unread = 0
    if user:
        try:
            conn = get_db()
            try:
                unread = unread_count(conn, user["username"])
            finally:
                conn.close()
        except Exception:
            unread = 0
    return {
        "unread_notifications": unread,
        "current_analyst": user,
        "current_user": user,
        "csrf_token": csrf_token,
        "can": lambda permission: has_permission(user, permission),
    }


PUBLIC_ENDPOINTS = {"login", "static", "api_health", "api_ingest_transaction", "api_alert_summary"}


@app.before_request
def require_login_and_csrf():
    if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
        if request.method == "POST" and request.endpoint == "login":
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token", "")
            if not expected or not secrets.compare_digest(expected, supplied):
                abort(400, "Invalid or missing CSRF token. Reload the page and try again.")
        return None
    if current_user() is None:
        return redirect(url_for("login", next=request.full_path.rstrip("?")))
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        supplied = request.form.get("csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            abort(400, "Invalid or missing CSRF token. Reload the page and try again.")
    return None


def require_permission(permission):
    """Server-side permission check. Hiding a button is never the control."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not has_permission(user, permission):
                try:
                    connection = get_db()
                    try:
                        add_system_audit(
                            connection,
                            user["username"] if user else "anonymous",
                            "PERMISSION_DENIED",
                            "Role {} tried {} without permission {}.".format(
                                user["role"] if user else "none",
                                request.path,
                                permission,
                            ),
                        )
                    finally:
                        connection.close()
                except RuntimeError:
                    pass
                return render_template(
                    "forbidden.html", permission=permission
                ), 403
            return view(*args, **kwargs)
        return wrapped
    return decorator


def safe_next_url(value):
    if not value:
        return url_for("dashboard")
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
        return url_for("dashboard")
    if parsed.path == "/login":
        return url_for("dashboard")
    return value


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user() is not None and request.method == "GET":
        return redirect(url_for("dashboard"))
    demo_accounts = [
        {
            "username": username,
            "display_name": display_name,
            "role_label": role_label(role),
            "password": password,
        }
        for username, display_name, role, password in DEMO_USERS
    ]
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        connection = get_db()
        try:
            user = authenticate(connection, username, password)
            if user is None:
                add_system_audit(
                    connection, username or "anonymous", "LOGIN_FAILED",
                    "Failed login attempt for fictional lab account.",
                )
                flash("Invalid username or password. Use one of the fictional demo accounts below.", "error")
                return render_template("login.html", demo_accounts=demo_accounts), 401
            add_system_audit(
                connection, user["username"], "LOGIN",
                "Logged in as {} ({}).".format(user["display_name"], user["role_label"]),
            )
        finally:
            connection.close()
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        csrf_token()
        flash("Welcome, {}. You are signed in as {}.".format(user["display_name"], user["role_label"]))
        return redirect(safe_next_url(request.args.get("next") or request.form.get("next")))
    return render_template("login.html", demo_accounts=demo_accounts)


@app.route("/logout", methods=["POST"])
def logout():
    user = current_user()
    if user:
        connection = get_db()
        try:
            add_system_audit(connection, user["username"], "LOGOUT", "Logged out.")
        finally:
            connection.close()
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for("login"))


@app.route("/")
@require_permission("dashboard:view")
def dashboard():
    connection = get_db()
    try:
        stats = connection.execute(
            """
            SELECT
                COUNT(*) AS total,
                COALESCE(SUM(severity = 'high'), 0) AS high,
                COALESCE(SUM(status = 'new'), 0) AS new,
                COALESCE(SUM(status = 'in_review'), 0) AS in_review,
                COALESCE(SUM(status = 'escalated'), 0) AS escalated,
                COALESCE(SUM(status = 'closed'), 0) AS closed,
                COALESCE(SUM(status IN ('new', 'in_review') AND assigned_to IS NULL), 0) AS unassigned
            FROM alerts
            """
        ).fetchone()

        priority_alerts = connection.execute(
            """
            SELECT a.*, c.full_name
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            WHERE a.status IN ('new', 'in_review')
            ORDER BY a.score DESC, a.id
            LIMIT 5
            """
        ).fetchall()

        rule_counts = connection.execute(
            """
            SELECT rule_name, COUNT(*) AS total,
                   COALESCE(SUM(status IN ('new', 'in_review')), 0) AS open_total
            FROM alerts
            GROUP BY rule_name
            ORDER BY total DESC, rule_name
            """
        ).fetchall()

        open_alerts = connection.execute(
            "SELECT * FROM alerts WHERE status IN ('new', 'in_review')"
        ).fetchall()
        sla_counts = {"overdue": 0, "due_soon": 0, "on_track": 0}
        for row in open_alerts:
            sla_counts[enrich_alert(row)["sla_state"]] += 1

        recent_activity = connection.execute(
            """
            SELECT audit_log.*, customers.full_name
            FROM audit_log
            JOIN alerts ON alerts.id = audit_log.alert_id
            JOIN customers ON customers.id = alerts.customer_id
            ORDER BY audit_log.id DESC
            LIMIT 6
            """
        ).fetchall()
    finally:
        connection.close()

    return render_template(
        "index.html",
        stats=stats,
        priority_alerts=[enrich_alert(row) for row in priority_alerts],
        sla_counts=sla_counts,
        rule_counts=rule_counts,
        recent_activity=recent_activity,
    )


@app.route("/alerts")
@require_permission("queue:view")
def alert_queue():
    query_text = request.args.get("q", "").strip()
    selected_status = request.args.get("status", "")
    selected_severity = request.args.get("severity", "")
    selected_owner = request.args.get("owner", "")
    selected_view = request.args.get("view", "")
    selected_sort = request.args.get("sort", "score_desc")
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 10

    statuses = ["new", "in_review", "escalated", "closed"]
    severities = ["high", "medium", "low"]
    views = ["my_queue", "unassigned", "high_new", "sla_risk"]
    sort_options = {
        "score_desc": "a.score DESC, a.id",
        "score_asc": "a.score ASC, a.id",
        "newest": "a.created_at DESC, a.id DESC",
        "oldest": "a.created_at ASC, a.id",
        "customer": "c.full_name ASC, a.score DESC",
    }
    if selected_status not in statuses:
        selected_status = ""
    if selected_severity not in severities:
        selected_severity = ""
    if selected_view not in views:
        selected_view = ""
    if selected_sort not in sort_options:
        selected_sort = "score_desc"

    analyst = current_user()

    where = ["1 = 1"]
    parameters = []
    if query_text:
        where.append(
            "(c.full_name LIKE ? OR a.rule_name LIKE ? OR a.rule_code LIKE ? "
            "OR CAST(a.id AS TEXT) = ? OR a.assigned_to LIKE ?)"
        )
        like_value = "%{}%".format(query_text)
        parameters.extend([like_value, like_value, like_value, query_text, like_value])
    if selected_status:
        where.append("a.status = ?")
        parameters.append(selected_status)
    if selected_severity:
        where.append("a.severity = ?")
        parameters.append(selected_severity)
    if selected_owner == "unassigned":
        where.append("a.assigned_to IS NULL")
    elif selected_owner:
        where.append("a.assigned_to = ?")
        parameters.append(selected_owner)

    if selected_view == "my_queue":
        where.append("a.assigned_to = ? AND a.status IN ('new', 'in_review')")
        parameters.append(analyst["username"])
    elif selected_view == "unassigned":
        where.append("a.assigned_to IS NULL AND a.status IN ('new', 'in_review')")
    elif selected_view == "high_new":
        where.append("a.severity = 'high' AND a.status = 'new'")

    base_query = """
        FROM alerts AS a
        JOIN customers AS c ON c.id = a.customer_id
        WHERE {}
    """.format(" AND ".join(where))

    connection = get_db()
    try:
        owners = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT assigned_to FROM alerts "
                "WHERE assigned_to IS NOT NULL ORDER BY assigned_to"
            )
        ]
        assignable_users = list_assignable_users(connection)
        rows = connection.execute(
            "SELECT a.*, c.full_name " + base_query +
            " ORDER BY " + sort_options[selected_sort],
            parameters,
        ).fetchall()
    finally:
        connection.close()

    alerts = [enrich_alert(row) for row in rows]
    if selected_view == "sla_risk":
        alerts = [a for a in alerts if a["sla_state"] in ("overdue", "due_soon")]
        alerts.sort(key=lambda a: (0 if a["sla_state"] == "overdue" else 1, -a["score"]))

    total = len(alerts)
    total_pages = max(1, int(math.ceil(total / float(per_page))))
    page = min(page, total_pages)
    start = (page - 1) * per_page
    page_alerts = alerts[start:start + per_page]

    return render_template(
        "queue.html",
        alerts=page_alerts,
        total=total,
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        owners=owners,
        statuses=statuses,
        severities=severities,
        query_text=query_text,
        selected_status=selected_status,
        selected_severity=selected_severity,
        selected_owner=selected_owner,
        selected_view=selected_view,
        selected_sort=selected_sort,
        assignable_users=assignable_users,
    )


@app.route("/alerts/bulk-assign", methods=["POST"])
@require_permission("case:bulk_assign")
def bulk_assign_alerts():
    analyst = clean_required(request.form.get("analyst"), "Assignee", 3)
    alert_ids = []
    for value in request.form.getlist("alert_ids"):
        try:
            alert_ids.append(int(value))
        except ValueError:
            pass
    if analyst is None or not alert_ids:
        flash("Select at least one open alert to assign.", "error")
        return redirect(url_for("alert_queue"))

    connection = get_db()
    assigned = 0
    skipped = 0
    try:
        valid_assignees = {u["username"] for u in list_assignable_users(connection)}
        if analyst not in valid_assignees:
            flash("Choose an active analyst/investigator to assign work to.", "error")
            return redirect(url_for("alert_queue"))
        for alert_id in alert_ids:
            alert = connection.execute(
                "SELECT * FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            if alert is None or alert["status"] in FINAL_STATUSES:
                skipped += 1
                continue
            connection.execute(
                "UPDATE alerts SET assigned_to = ?, status = 'in_review' WHERE id = ?",
                (analyst, alert_id),
            )
            add_audit(
                connection, alert_id, current_user()["username"], "ASSIGNED",
                "Bulk assigned to {} by {} and moved to in_review.".format(
                    analyst, current_user()["username"]
                ),
            )
            assigned += 1
        if assigned and analyst != current_user()["username"]:
            notify(connection, analyst, "assignment",
                   "{} alert(s) assigned to you".format(assigned),
                   "Bulk assigned by {}.".format(current_user()["username"]),
                   "/alerts?view=my_queue")
        connection.commit()
    finally:
        connection.close()

    flash(
        "Assigned {} alert(s) to {}.{} ".format(
            assigned, analyst,
            " Skipped {} final alert(s).".format(skipped) if skipped else "",
        ).strip()
    )
    return redirect(url_for("alert_queue", view="my_queue"))


@app.route("/search")
@require_permission("queue:view")
def global_search():
    query_text = request.args.get("q", "").strip()
    customers = []
    alerts = []
    counterparties = []
    if query_text:
        like_value = "%{}%".format(query_text)
        connection = get_db()
        try:
            customers = connection.execute(
                """
                SELECT c.*, COUNT(a.id) AS alert_count
                FROM customers AS c
                LEFT JOIN alerts AS a ON a.customer_id = c.id
                WHERE c.full_name LIKE ? OR c.occupation LIKE ?
                GROUP BY c.id ORDER BY c.full_name LIMIT 10
                """,
                (like_value, like_value),
            ).fetchall()
            alert_rows = connection.execute(
                """
                SELECT a.*, c.full_name
                FROM alerts AS a
                JOIN customers AS c ON c.id = a.customer_id
                WHERE c.full_name LIKE ? OR a.rule_name LIKE ?
                   OR CAST(a.id AS TEXT) = ?
                ORDER BY a.score DESC LIMIT 10
                """,
                (like_value, like_value, query_text),
            ).fetchall()
            alerts = [enrich_alert(row) for row in alert_rows]
            counterparties = connection.execute(
                """
                SELECT counterparty_name, counterparty_country,
                       COUNT(*) AS transaction_count,
                       SUM(amount_eur) AS total_amount
                FROM transactions
                WHERE counterparty_name LIKE ?
                GROUP BY counterparty_name, counterparty_country
                ORDER BY transaction_count DESC LIMIT 10
                """,
                (like_value,),
            ).fetchall()
        finally:
            connection.close()

    return render_template(
        "search.html",
        query_text=query_text,
        customers=customers,
        alerts=alerts,
        counterparties=counterparties,
    )



@app.route("/transactions")
@require_permission("customers:view")
def transactions():
    connection = get_db()
    try:
        result = explore_transactions(connection, request.args)
        customers = connection.execute(
            "SELECT id, full_name FROM customers ORDER BY full_name"
        ).fetchall()
    finally:
        connection.close()
    query = "&".join(
        "{}={}".format(key, value)
        for key, value in request.args.items() if key != "page"
    )
    return render_template(
        "transactions.html", result=result, customers=customers,
        args=request.args, query=query,
    )


@app.route("/customers")
@require_permission("customers:view")
def customers():
    query_text = request.args.get("q", "").strip()
    query = """
        SELECT
            c.*,
            COUNT(a.id) AS alert_count,
            COALESCE(SUM(a.status IN ('new', 'in_review')), 0) AS open_alerts,
            MAX(a.score) AS highest_score
        FROM customers AS c
        LEFT JOIN alerts AS a ON a.customer_id = c.id
    """
    parameters = []
    if query_text:
        query += """
            WHERE c.full_name LIKE ?
               OR c.occupation LIKE ?
               OR c.residence_country LIKE ?
        """
        like_value = "%{}%".format(query_text)
        parameters.extend([like_value, like_value, like_value])
    query += """
        GROUP BY c.id
        ORDER BY open_alerts DESC, highest_score DESC, c.full_name
    """

    connection = get_db()
    try:
        customer_rows = connection.execute(query, parameters).fetchall()
    finally:
        connection.close()

    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 12
    total = len(customer_rows)
    total_pages = max(1, int(math.ceil(total / float(per_page))))
    page = min(page, total_pages)
    start = (page - 1) * per_page
    return render_template(
        "customers.html",
        customers=customer_rows[start:start + per_page],
        query_text=query_text,
        total=total,
        page=page,
        total_pages=total_pages,
    )


@app.route("/customers/<int:customer_id>")
@require_permission("customers:view")
def customer_detail(customer_id):
    connection = get_db()
    try:
        customer = connection.execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        if customer is None:
            abort(404)

        alerts = connection.execute(
            """
            SELECT * FROM alerts
            WHERE customer_id = ?
            ORDER BY score DESC, id
            """,
            (customer_id,),
        ).fetchall()
        transactions = connection.execute(
            """
            SELECT * FROM transactions
            WHERE customer_id = ?
            ORDER BY txn_date DESC, id DESC
            """,
            (customer_id,),
        ).fetchall()
        timeline = customer_timeline(connection, customer_id)
        kyc = get_customer_kyc(connection, customer_id)
        screening_hits = get_customer_screening(connection, customer_id)
    finally:
        connection.close()

    return render_template(
        "customer_detail.html",
        customer=customer,
        alerts=[enrich_alert(row) for row in alerts],
        transactions=transactions,
        customer360=build_customer_360(customer, transactions, alerts),
        kyc=kyc,
        screening_hits=screening_hits,
        timeline=timeline,
    )


@app.route("/kyc")
@require_permission("kyc:view")
def kyc_queue():
    query_text = request.args.get("q", "").strip()
    selected_level = request.args.get("level", "")
    selected_type = request.args.get("type", "")
    selected_status = request.args.get("status", "")
    if selected_level not in ("CDD", "EDD"):
        selected_level = ""
    if selected_type not in ("individual", "business"):
        selected_type = ""
    if selected_status not in ("complete", "incomplete", "overdue", "due_soon"):
        selected_status = ""
    connection = get_db()
    try:
        rows = connection.execute(
            """
            SELECT c.id, c.full_name, c.occupation, c.risk_rating,
                   p.customer_type, p.due_diligence_level, p.review_status,
                   p.next_review_date,
                   COUNT(DISTINCT d.id) AS document_count,
                   COALESCE(SUM(d.status = 'verified'), 0) AS verified_count,
                   COALESCE(SUM(d.status != 'verified'), 0) AS missing_count,
                   (SELECT COUNT(*) FROM rfis r WHERE r.customer_id = c.id
                      AND r.status IN ('open', 'waiting', 'overdue')) AS open_rfis
            FROM customers c
            JOIN customer_kyc_profiles p ON p.customer_id = c.id
            LEFT JOIN kyc_documents d ON d.customer_id = c.id
            GROUP BY c.id
            ORDER BY missing_count DESC, p.next_review_date, c.full_name
            """
        ).fetchall()
        stats = connection.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM customer_kyc_profiles WHERE due_diligence_level = 'EDD') AS edd,
              (SELECT COUNT(*) FROM customer_kyc_profiles WHERE customer_type = 'business') AS business,
              (SELECT COUNT(*) FROM customer_kyc_profiles WHERE review_status = 'overdue') AS overdue_reviews,
              (SELECT COUNT(*) FROM kyc_documents WHERE status != 'verified') AS missing_documents,
              (SELECT COUNT(*) FROM rfis WHERE status IN ('open', 'waiting', 'overdue')) AS open_rfis
            """
        ).fetchone()
    finally:
        connection.close()
    customers = []
    for row in rows:
        item = dict(row)
        item["completeness"] = (
            round(item["verified_count"] / item["document_count"] * 100)
            if item["document_count"] else 0
        )
        if query_text and query_text.lower() not in (
            item["full_name"] + " " + item["occupation"]
        ).lower():
            continue
        if selected_level and item["due_diligence_level"] != selected_level:
            continue
        if selected_type and item["customer_type"] != selected_type:
            continue
        if selected_status == "complete" and item["missing_count"]:
            continue
        if selected_status == "incomplete" and not item["missing_count"]:
            continue
        if selected_status in ("overdue", "due_soon") and item["review_status"] != selected_status:
            continue
        customers.append(item)
    return render_template(
        "kyc_queue.html", customers=customers, stats=stats,
        query_text=query_text, selected_level=selected_level,
        selected_type=selected_type, selected_status=selected_status,
    )


@app.route("/customers/<int:customer_id>/kyc/documents/<int:document_id>", methods=["POST"])
@require_permission("kyc:write")
def update_kyc_document(customer_id, document_id):
    status = request.form.get("status", "")
    if status not in ("verified", "missing", "expired", "requested"):
        flash("Choose a valid document status.", "error")
        return redirect(url_for("customer_detail", customer_id=customer_id) + "#kyc")
    connection = get_db()
    try:
        document = connection.execute(
            "SELECT * FROM kyc_documents WHERE id = ? AND customer_id = ?",
            (document_id, customer_id),
        ).fetchone()
        if document is None:
            abort(404)
        user = current_user()
        connection.execute(
            """
            UPDATE kyc_documents
            SET status = ?, verified_by = ?, verified_at = ?
            WHERE id = ?
            """,
            (
                status,
                user["username"] if status == "verified" else None,
                date.today().isoformat() if status == "verified" else None,
                document_id,
            ),
        )
        connection.commit()
        add_system_audit(
            connection, user["username"], "KYC_DOCUMENT_UPDATED",
            "Customer {} document {} marked {}.".format(
                customer_id, document["label"], status
            ),
        )
    finally:
        connection.close()
    flash("Document marked {}.".format(status))
    return redirect(url_for("customer_detail", customer_id=customer_id) + "#kyc")


@app.route("/rfis")
@require_permission("kyc:view")
def rfi_list():
    selected_status = request.args.get("status", "")
    if selected_status not in ("open", "waiting", "received", "overdue", "closed"):
        selected_status = ""
    connection = get_db()
    try:
        query = """
            SELECT r.*, c.full_name
            FROM rfis r JOIN customers c ON c.id = r.customer_id
        """
        parameters = []
        if selected_status:
            query += " WHERE r.status = ?"
            parameters.append(selected_status)
        query += " ORDER BY r.due_date, r.id"
        rfis = connection.execute(query, parameters).fetchall()
        stats = connection.execute(
            """
            SELECT COUNT(*) AS total,
              COALESCE(SUM(status IN ('open', 'waiting', 'overdue')), 0) AS open_total,
              COALESCE(SUM(status = 'overdue'), 0) AS overdue,
              COALESCE(SUM(status = 'received'), 0) AS received
            FROM rfis
            """
        ).fetchone()
    finally:
        connection.close()
    return render_template(
        "rfi_list.html", rfis=rfis, stats=stats, selected_status=selected_status
    )


@app.route("/customers/<int:customer_id>/rfis", methods=["POST"])
@require_permission("rfi:write")
def create_rfi(customer_id):
    subject = clean_required(request.form.get("subject"), "RFI subject", 5)
    question = clean_required(request.form.get("question"), "RFI question", 15)
    priority = request.form.get("priority", "medium")
    due_date = request.form.get("due_date") or (date.today() + timedelta(days=7)).isoformat()
    if priority not in ("low", "medium", "high"):
        priority = "medium"
    if subject is None or question is None:
        return redirect(url_for("customer_detail", customer_id=customer_id) + "#kyc")
    connection = get_db()
    try:
        customer = connection.execute(
            "SELECT id FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        if customer is None:
            abort(404)
        user = current_user()
        cursor = connection.execute(
            """
            INSERT INTO rfis (
                customer_id, subject, question, status, priority, due_date, created_by
            ) VALUES (?, ?, ?, 'waiting', ?, ?, ?)
            """,
            (customer_id, subject, question, priority, due_date, user["username"]),
        )
        connection.commit()
        add_system_audit(
            connection, user["username"], "RFI_CREATED",
            "RFI #{} created for customer {}: {}".format(
                cursor.lastrowid, customer_id, subject
            ),
        )
    finally:
        connection.close()
    flash("RFI created and marked waiting for customer response.")
    return redirect(url_for("customer_detail", customer_id=customer_id) + "#kyc")


@app.route("/rfis/<int:rfi_id>/respond", methods=["POST"])
@require_permission("rfi:write")
def respond_rfi(rfi_id):
    response = clean_required(request.form.get("response"), "Customer response", 10)
    if response is None:
        return redirect(url_for("rfi_list"))
    connection = get_db()
    try:
        rfi = connection.execute("SELECT * FROM rfis WHERE id = ?", (rfi_id,)).fetchone()
        if rfi is None:
            abort(404)
        if rfi["status"] == "closed":
            flash("Closed RFIs cannot be changed.", "error")
            return redirect(url_for("rfi_list"))
        user = current_user()
        connection.execute(
            """
            UPDATE rfis SET status = 'received', response = ?, responded_at = date('now')
            WHERE id = ?
            """,
            (response, rfi_id),
        )
        connection.commit()
        add_system_audit(
            connection, user["username"], "RFI_RESPONSE_RECORDED",
            "Response recorded for RFI #{} (customer {}).".format(rfi_id, rfi["customer_id"]),
        )
    finally:
        connection.close()
    flash("RFI response recorded.")
    return redirect(url_for("rfi_list", status="received"))


@app.route("/rfis/<int:rfi_id>/close", methods=["POST"])
@require_permission("rfi:write")
def close_rfi(rfi_id):
    connection = get_db()
    try:
        rfi = connection.execute("SELECT * FROM rfis WHERE id = ?", (rfi_id,)).fetchone()
        if rfi is None:
            abort(404)
        if rfi["status"] != "received":
            flash("Record a customer response before closing the RFI.", "error")
            return redirect(url_for("rfi_list"))
        user = current_user()
        connection.execute("UPDATE rfis SET status = 'closed' WHERE id = ?", (rfi_id,))
        connection.commit()
        add_system_audit(
            connection, user["username"], "RFI_CLOSED",
            "RFI #{} closed for customer {}.".format(rfi_id, rfi["customer_id"]),
        )
    finally:
        connection.close()
    flash("RFI closed.")
    return redirect(url_for("rfi_list", status="closed"))


@app.route("/screening")
@require_permission("screening:view")
def screening_queue():
    selected_status = request.args.get("status", "")
    selected_type = request.args.get("type", "")
    adhoc_name = request.args.get("q", "").strip()
    if selected_status not in ("potential", "false_positive", "confirmed", "escalated"):
        selected_status = ""
    if selected_type not in ("sanctions", "pep", "adverse_media"):
        selected_type = ""
    connection = get_db()
    try:
        query = """
            SELECT h.*, w.full_name AS watchlist_name, w.entry_type,
                   w.country AS entry_country, w.birth_year AS entry_birth_year
            FROM screening_hits h
            JOIN watchlist_entries w ON w.id = h.watchlist_id
            WHERE 1 = 1
        """
        parameters = []
        if selected_status:
            query += " AND h.status = ?"
            parameters.append(selected_status)
        if selected_type:
            query += " AND w.entry_type = ?"
            parameters.append(selected_type)
        query += " ORDER BY h.confidence_score DESC, h.id"
        hits = connection.execute(query, parameters).fetchall()
        stats = connection.execute(
            """
            SELECT COUNT(*) AS total,
              COALESCE(SUM(h.status = 'potential'), 0) AS potential,
              COALESCE(SUM(h.status = 'false_positive'), 0) AS false_positive,
              COALESCE(SUM(h.status IN ('confirmed', 'escalated')), 0) AS escalated,
              (SELECT COUNT(*) FROM watchlist_entries) AS watchlist_size
            FROM screening_hits h
            """
        ).fetchone()
        adhoc_results = screen_name(connection, adhoc_name) if adhoc_name else []
    finally:
        connection.close()
    return render_template(
        "screening.html", hits=hits, stats=stats,
        selected_status=selected_status, selected_type=selected_type,
        adhoc_name=adhoc_name, adhoc_results=adhoc_results,
    )


@app.route("/screening/run", methods=["POST"])
@require_permission("screening:decide")
def screening_run():
    connection = get_db()
    try:
        created = run_screening(connection)
        add_system_audit(
            connection, current_user()["username"], "SCREENING_RUN",
            "Screening re-run created {} new potential hit(s).".format(created),
        )
    finally:
        connection.close()
    flash(
        "Screening complete: {} new potential hit(s). Existing decisions kept.".format(created)
    )
    return redirect(url_for("screening_queue"))


@app.route("/watchlist")
@require_permission("screening:view")
def watchlist_manager():
    connection = get_db()
    try:
        entries = connection.execute(
            """
            SELECT w.*, COUNT(h.id) AS hit_count,
                   COALESCE(SUM(h.status = 'potential'), 0) AS potential_count
            FROM watchlist_entries w
            LEFT JOIN screening_hits h ON h.watchlist_id = w.id
            GROUP BY w.id ORDER BY w.active DESC, w.entry_type, w.full_name
            """
        ).fetchall()
    finally:
        connection.close()
    return render_template("watchlist.html", entries=entries)


def _watchlist_form():
    name = request.form.get("full_name", "").strip()
    aliases = request.form.get("aliases", "").strip()
    entry_type = request.form.get("entry_type", "")
    country = request.form.get("country", "").strip().upper()
    birth_year_raw = request.form.get("birth_year", "").strip()
    notes = request.form.get("notes", "").strip()
    if len(name) < 3:
        return None, "Enter a full name (at least 3 characters)."
    if entry_type not in ("sanctions", "pep", "adverse_media"):
        return None, "Choose a valid entry type."
    if len(country) != 2 or not country.isalpha():
        return None, "Country must be a 2-letter code, e.g. LT."
    birth_year = None
    if birth_year_raw:
        try:
            birth_year = int(birth_year_raw)
        except ValueError:
            return None, "Birth year must be a number, e.g. 1980."
        if not 1900 <= birth_year <= 2026:
            return None, "Birth year looks wrong."
    return (name, aliases, entry_type, country, birth_year, notes), None


@app.route("/watchlist/add", methods=["POST"])
@require_permission("watchlist:manage")
def watchlist_add():
    values, error = _watchlist_form()
    if error:
        flash(error, "error")
        return redirect(url_for("watchlist_manager"))
    connection = get_db()
    try:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO watchlist_entries
                (full_name, aliases, entry_type, country, birth_year, notes, source, updated_by)
            VALUES (?, ?, ?, ?, ?, ?, 'Added in lab (fictional)', ?)
            """,
            values + (current_user()["username"],),
        )
        if cursor.rowcount == 0:
            flash("That name and type already exist on the watchlist.", "error")
        else:
            created = run_screening(connection)
            add_system_audit(connection, current_user()["username"], "WATCHLIST_ADDED",
                             "Added fictional watchlist entry {}; re-screening created {} new hit(s).".format(values[0], created))
            connection.commit()
            flash("Entry added and customers re-screened: {} new potential hit(s).".format(created))
    finally:
        connection.close()
    return redirect(url_for("watchlist_manager"))


@app.route("/watchlist/<int:entry_id>/toggle", methods=["POST"])
@require_permission("watchlist:manage")
def watchlist_toggle(entry_id):
    connection = get_db()
    try:
        row = connection.execute("SELECT * FROM watchlist_entries WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            abort(404)
        new_active = 0 if row["active"] else 1
        connection.execute(
            "UPDATE watchlist_entries SET active = ?, updated_by = ? WHERE id = ?",
            (new_active, current_user()["username"], entry_id),
        )
        created = run_screening(connection) if new_active else 0
        add_system_audit(connection, current_user()["username"], "WATCHLIST_TOGGLED",
                         "{} fictional watchlist entry {}.".format("Reactivated" if new_active else "Deactivated", row["full_name"]))
        connection.commit()
        flash("{} {}. Existing hits and decisions are kept.".format(
            row["full_name"], "reactivated" if new_active else "deactivated"))
    finally:
        connection.close()
    return redirect(url_for("watchlist_manager"))


@app.route("/watchlist/import", methods=["POST"])
@require_permission("watchlist:manage")
def watchlist_import():
    text = request.form.get("csv_text", "").strip()
    if not text:
        flash("Paste CSV rows first.", "error")
        return redirect(url_for("watchlist_manager"))
    added = skipped = 0
    connection = get_db()
    try:
        for row in csv.reader(text.splitlines()):
            if len(row) < 3 or row[0].strip().lower() == "full_name":
                skipped += 1
                continue
            name, entry_type, country = row[0].strip(), row[1].strip(), row[2].strip().upper()
            aliases = row[3].strip() if len(row) > 3 else ""
            birth_year = None
            if len(row) > 4 and row[4].strip().isdigit():
                birth_year = int(row[4].strip())
            notes = row[5].strip() if len(row) > 5 else ""
            if len(name) < 3 or entry_type not in ("sanctions", "pep", "adverse_media") or len(country) != 2:
                skipped += 1
                continue
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO watchlist_entries
                    (full_name, aliases, entry_type, country, birth_year, notes, source, updated_by)
                VALUES (?, ?, ?, ?, ?, ?, 'CSV import in lab (fictional)', ?)
                """,
                (name, aliases, entry_type, country, birth_year, notes, current_user()["username"]),
            )
            added += cursor.rowcount
            skipped += 0 if cursor.rowcount else 1
        created = run_screening(connection)
        add_system_audit(connection, current_user()["username"], "WATCHLIST_IMPORTED",
                         "CSV import added {} fictional entries ({} skipped); re-screening created {} new hit(s).".format(added, skipped, created))
        connection.commit()
    finally:
        connection.close()
    flash("Import complete: {} added, {} skipped, {} new potential hit(s).".format(added, skipped, created))
    return redirect(url_for("watchlist_manager"))


@app.route("/screening/hits/<int:hit_id>")
@require_permission("screening:view")
def screening_hit_detail(hit_id):
    connection = get_db()
    try:
        hit = connection.execute(
            """
            SELECT h.*, w.full_name AS watchlist_name, w.aliases, w.entry_type,
                   w.country AS entry_country, w.birth_year AS entry_birth_year,
                   w.source, w.notes AS entry_notes,
                   p.birth_year AS subject_birth_year, p.nationality AS subject_country
            FROM screening_hits h
            JOIN watchlist_entries w ON w.id = h.watchlist_id
            LEFT JOIN customer_screening_profiles p ON p.customer_id = h.customer_id
            WHERE h.id = ?
            """,
            (hit_id,),
        ).fetchone()
    finally:
        connection.close()
    if hit is None:
        abort(404)
    return render_template("screening_hit.html", hit=hit)


@app.route("/screening/hits/<int:hit_id>/decide", methods=["POST"])
@require_permission("screening:decide")
def screening_decide(hit_id):
    decision = request.form.get("decision", "")
    rationale = clean_required(request.form.get("rationale"), "Decision rationale", 15)
    if decision not in ("false_positive", "confirmed", "escalated"):
        flash("Choose a valid screening decision.", "error")
        return redirect(url_for("screening_hit_detail", hit_id=hit_id))
    if rationale is None:
        return redirect(url_for("screening_hit_detail", hit_id=hit_id))
    if decision == "confirmed" and "screening:confirm" not in current_user()["permissions"]:
        flash("Only L2 Investigators and Senior/QA can confirm a screening match.", "error")
        return redirect(url_for("screening_hit_detail", hit_id=hit_id))
    connection = get_db()
    try:
        hit = connection.execute(
            "SELECT * FROM screening_hits WHERE id = ?", (hit_id,)
        ).fetchone()
        if hit is None:
            abort(404)
        user = current_user()
        connection.execute(
            """
            UPDATE screening_hits
            SET status = ?, rationale = ?, decided_by = ?, decided_at = date('now')
            WHERE id = ?
            """,
            (decision, rationale, user["username"], hit_id),
        )
        connection.commit()
        add_system_audit(
            connection, user["username"], "SCREENING_DECISION",
            "Screening hit #{} ({}) marked {}: {}".format(
                hit_id, hit["subject_name"], decision, rationale
            ),
        )
    finally:
        connection.close()
    flash("Screening hit marked {}.".format(decision.replace("_", " ")))
    return redirect(url_for("screening_queue", status=decision))


@app.route("/rules")
@require_permission("queue:view")
def rule_library():
    connection = get_db()
    try:
        counts = {
            row["rule_code"]: dict(row)
            for row in connection.execute(
                """
                SELECT rule_code, COUNT(*) AS total,
                  COALESCE(SUM(severity = 'high'), 0) AS high_count,
                  COALESCE(SUM(status IN ('new', 'in_review')), 0) AS open_count
                FROM alerts GROUP BY rule_code
                """
            )
        }
    finally:
        connection.close()
    rules = []
    for rule in RULE_CATALOG:
        item = dict(rule)
        item.update(counts.get(rule["code"], {"total": 0, "high_count": 0, "open_count": 0}))
        rules.append(item)
    return render_template("rules.html", rules=rules)


@app.route("/network")
@require_permission("queue:view")
def network_graph():
    try:
        customer_id = int(request.args.get("customer_id", "15"))
    except ValueError:
        customer_id = 15
    connection = get_db()
    try:
        network = build_network(connection, customer_id)
        if network is None:
            abort(404)
        customers = connection.execute(
            """
            SELECT c.id, c.full_name,
              (SELECT COUNT(*) FROM alerts a WHERE a.customer_id = c.id
                 AND a.status IN ('new', 'in_review')) AS open_alerts
            FROM customers c ORDER BY open_alerts DESC, c.full_name
            """
        ).fetchall()
    finally:
        connection.close()
    return render_template("network.html", network=network, customers=customers)


@app.route("/reports")
@require_permission("reports:view")
def reports():
    connection = get_db()
    try:
        by_status = connection.execute(
            """
            SELECT status, COUNT(*) AS total
            FROM alerts GROUP BY status ORDER BY total DESC
            """
        ).fetchall()
        by_severity = connection.execute(
            """
            SELECT severity, COUNT(*) AS total
            FROM alerts GROUP BY severity ORDER BY total DESC
            """
        ).fetchall()
        by_rule = connection.execute(
            """
            SELECT rule_name, COUNT(*) AS total,
                   COALESCE(SUM(status = 'escalated'), 0) AS escalated,
                   COALESCE(SUM(status = 'closed'), 0) AS closed
            FROM alerts GROUP BY rule_name ORDER BY total DESC, rule_name
            """
        ).fetchall()
        totals = connection.execute(
            """
            SELECT COUNT(*) AS alerts,
                   (SELECT COUNT(*) FROM customers) AS customers,
                   (SELECT COUNT(*) FROM transactions) AS transactions,
                   (SELECT COUNT(*) FROM audit_log) AS audit_events
            FROM alerts
            """
        ).fetchone()
    finally:
        connection.close()

    return render_template(
        "reports.html",
        by_status=by_status,
        by_severity=by_severity,
        by_rule=by_rule,
        totals=totals,
    )


@app.route("/reports/alerts.csv")
@require_permission("reports:export")
def export_alerts_csv():
    connection = get_db()
    try:
        rows = connection.execute(
            """
            SELECT a.id, c.full_name, a.rule_code, a.rule_name,
                   a.severity, a.score, a.status, a.assigned_to,
                   a.created_at, a.reason, a.evidence
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            ORDER BY a.score DESC, a.id
            """
        ).fetchall()
    finally:
        connection.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "alert_id", "customer", "rule_code", "rule_name", "severity",
            "score", "status", "assigned_to", "created_at", "reason", "evidence",
        ]
    )
    for row in rows:
        writer.writerow([row[key] for key in row.keys()])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=alert-triage-report.csv"
        },
    )


@app.route("/profile", methods=["GET", "POST"])
@require_permission("profile:write")
def profile():
    user = current_user()
    if request.method == "POST":
        action = request.form.get("action", "display_name")
        connection = get_db()
        try:
            if action == "password":
                row = get_user_by_username(connection, user["username"])
                current_password = request.form.get("current_password", "")
                new_password = request.form.get("new_password", "")
                confirm_password = request.form.get("confirm_password", "")
                if row is None or not check_password_hash(row["password_hash"], current_password):
                    flash("Current password is incorrect.", "error")
                    return redirect(url_for("profile"))
                if len(new_password) < 10:
                    flash("New password must be at least 10 characters.", "error")
                    return redirect(url_for("profile"))
                if new_password != confirm_password:
                    flash("New password and confirmation do not match.", "error")
                    return redirect(url_for("profile"))
                connection.execute(
                    "UPDATE users SET password_hash = ? WHERE id = ?",
                    (hash_password(new_password), user["id"]),
                )
                connection.commit()
                add_system_audit(connection, user["username"], "PASSWORD_CHANGED", "Demo account password changed.")
                flash("Password changed. Use the new password next time you log in.")
                return redirect(url_for("profile"))

            name = clean_required(request.form.get("name"), "Display name", 3)
            if name is None:
                return redirect(url_for("profile"))
            connection.execute(
                "UPDATE users SET display_name = ? WHERE id = ?",
                (name, user["id"]),
            )
            connection.commit()
            add_system_audit(
                connection, user["username"], "PROFILE_UPDATED",
                "Display name changed to {}. Role remains {}.".format(name, user["role_label"]),
            )
        finally:
            connection.close()
        g.pop("current_user", None)
        flash("Profile updated. Your role and permissions are set by the lab and cannot be self-changed.")
        return redirect(url_for("profile"))

    return render_template("profile.html")


@app.route("/audit")
@require_permission("audit:view")
def audit_trail():
    connection = get_db()
    try:
        system_rows = connection.execute(
            "SELECT * FROM system_audit_log ORDER BY id DESC LIMIT 100"
        ).fetchall()
        case_rows = connection.execute(
            """
            SELECT audit_log.*, customers.full_name
            FROM audit_log
            JOIN alerts ON alerts.id = audit_log.alert_id
            JOIN customers ON customers.id = alerts.customer_id
            ORDER BY audit_log.id DESC LIMIT 100
            """
        ).fetchall()
        users = connection.execute(
            "SELECT username, display_name, role, is_active, last_login_at FROM users ORDER BY display_name"
        ).fetchall()
    finally:
        connection.close()
    users = [dict(row, role_label=role_label(row["role"])) for row in users]
    return render_template(
        "audit.html", system_rows=system_rows, case_rows=case_rows, users=users
    )


@app.route("/alerts/<int:alert_id>")
@require_permission("queue:view")
def alert_detail(alert_id):
    connection = get_db()
    try:
        alert = connection.execute(
            """
            SELECT a.*, c.full_name, c.residence_country, c.occupation,
                   c.risk_rating, c.pep_flag, c.account_opened,
                   c.expected_monthly_income_eur
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
            WHERE a.id = ?
            """,
            (alert_id,),
        ).fetchone()

        if alert is None:
            abort(404)

        transactions = connection.execute(
            """
            SELECT * FROM transactions
            WHERE customer_id = ?
            ORDER BY txn_date, id
            """,
            (alert["customer_id"],),
        ).fetchall()

        notes = connection.execute(
            """
            SELECT * FROM case_notes
            WHERE alert_id = ?
            ORDER BY id
            """,
            (alert_id,),
        ).fetchall()

        audit_rows = connection.execute(
            """
            SELECT * FROM audit_log
            WHERE alert_id = ?
            ORDER BY id
            """,
            (alert_id,),
        ).fetchall()
        case_workflow = get_workflow(connection, alert)
    finally:
        connection.close()

    return render_template(
        "alert_detail.html",
        alert=alert,
        transactions=transactions,
        notes=notes,
        audit_rows=audit_rows,
        case_workflow=case_workflow,
    )


FINAL_STATUSES = {"closed", "escalated"}


def get_alert_row(connection, alert_id):
    alert = connection.execute(
        "SELECT * FROM alerts WHERE id = ?", (alert_id,)
    ).fetchone()
    if alert is None:
        abort(404)
    return alert


def clean_required(value, field_name, minimum):
    cleaned = (value or "").strip()
    if len(cleaned) < minimum:
        flash(
            "{} must be at least {} characters.".format(field_name, minimum),
            "error",
        )
        return None
    return cleaned


def add_audit(connection, alert_id, analyst, action, details):
    connection.execute(
        """
        INSERT INTO audit_log (alert_id, analyst, action, details)
        VALUES (?, ?, ?, ?)
        """,
        (alert_id, analyst, action, details),
    )


def reject_if_final(alert):
    if alert["status"] in FINAL_STATUSES:
        flash(
            "Alert {} is already {} and cannot be changed.".format(
                alert["id"], alert["status"]
            ),
            "error",
        )
        return True
    return False


@app.route("/alerts/<int:alert_id>/assign", methods=["POST"])
@require_permission("case:write")
def assign_alert(alert_id):
    analyst = current_user()["username"]

    connection = get_db()
    try:
        alert = get_alert_row(connection, alert_id)
        if reject_if_final(alert):
            return redirect(url_for("alert_detail", alert_id=alert_id))

        connection.execute(
            """
            UPDATE alerts
            SET assigned_to = ?, status = 'in_review'
            WHERE id = ?
            """,
            (analyst, alert_id),
        )
        add_audit(
            connection,
            alert_id,
            analyst,
            "ASSIGNED",
            "Assigned to {} and moved to in_review.".format(analyst),
        )
        connection.commit()
    finally:
        connection.close()

    flash("Alert {} assigned to {}.".format(alert_id, analyst))
    return redirect(url_for("alert_detail", alert_id=alert_id))


@app.route("/alerts/<int:alert_id>/note", methods=["POST"])
@require_permission("case:write")
def add_note(alert_id):
    analyst = current_user()["username"]
    note = clean_required(request.form.get("note"), "Note", 10)
    if note is None:
        return redirect(url_for("alert_detail", alert_id=alert_id))

    connection = get_db()
    try:
        alert = get_alert_row(connection, alert_id)
        if reject_if_final(alert):
            return redirect(url_for("alert_detail", alert_id=alert_id))

        connection.execute(
            """
            INSERT INTO case_notes (alert_id, analyst, note)
            VALUES (?, ?, ?)
            """,
            (alert_id, analyst, note),
        )
        if alert["status"] == "new":
            connection.execute(
                "UPDATE alerts SET status = 'in_review' WHERE id = ?",
                (alert_id,),
            )
        add_audit(connection, alert_id, analyst, "NOTE_ADDED", note)
        connection.commit()
    finally:
        connection.close()

    flash("Note added to alert {}.".format(alert_id))
    return redirect(url_for("alert_detail", alert_id=alert_id))


@app.route("/alerts/<int:alert_id>/decide", methods=["POST"])
@require_permission("case:decide")
def decide_alert(alert_id):
    action = request.form.get("action")
    if action not in ("close", "escalate"):
        flash("Choose Close alert or Escalate alert.", "error")
        return redirect(url_for("alert_detail", alert_id=alert_id))

    analyst = current_user()["username"]
    rationale = clean_required(request.form.get("rationale"), "Rationale", 20)
    if rationale is None:
        return redirect(url_for("alert_detail", alert_id=alert_id))

    disposition = request.form.get("disposition", "")
    if disposition not in ("false_positive", "explained", "suspicious"):
        disposition = "explained" if action == "close" else "suspicious"

    connection = get_db()
    try:
        alert = get_alert_row(connection, alert_id)
        if reject_if_final(alert):
            return redirect(url_for("alert_detail", alert_id=alert_id))
        workflow_info = get_workflow(connection, alert)
        if not workflow_info["complete"]:
            flash(
                "Complete the required evidence checklist first. Missing: "
                + "; ".join(workflow_info["missing"]),
                "error",
            )
            return redirect(url_for("alert_detail", alert_id=alert_id))
        workflow = workflow_info["workflow"]
        if workflow["qa_status"] == "pending":
            flash("This case is waiting for senior QA. It cannot be decided again yet.", "error")
            return redirect(url_for("alert_detail", alert_id=alert_id))

        role = current_user()["role"]
        # State machine:
        # - L1 escalate -> L2 investigation (assigned to Priya), not final.
        # - High-severity close, or L2/Senior escalate -> senior QA pending.
        # - Low/medium close -> final immediately.
        if action == "escalate" and role == "l1_analyst":
            connection.execute(
                "UPDATE alerts SET status = 'in_review', assigned_to = 'priya.shah' WHERE id = ?",
                (alert_id,),
            )
            connection.execute(
                """
                UPDATE alert_workflow
                SET stage = 'l2_investigation', disposition = ?, decision_rationale = ?,
                    decided_by = ?, qa_status = 'not_required', updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                """,
                (disposition, rationale, analyst, alert_id),
            )
            message = "Alert {} escalated to L2 investigation (Priya Shah).".format(alert_id)
            audit_action = "ESCALATED_TO_L2"
        elif action == "close" and alert["severity"] != "high":
            connection.execute(
                "UPDATE alerts SET status = 'closed' WHERE id = ?", (alert_id,)
            )
            connection.execute(
                """
                UPDATE alert_workflow
                SET stage = 'closed', disposition = ?, decision_rationale = ?,
                    decided_by = ?, qa_status = 'not_required', updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                """,
                (disposition, rationale, analyst, alert_id),
            )
            message = "Alert {} closed.".format(alert_id)
            audit_action = "CLOSED"
        else:
            proposed = "proposed_close" if action == "close" else "proposed_escalate_sar"
            connection.execute(
                "UPDATE alerts SET status = 'in_review' WHERE id = ?", (alert_id,)
            )
            connection.execute(
                """
                UPDATE alert_workflow
                SET stage = 'qa_review', disposition = ?, decision_rationale = ?,
                    decided_by = ?, qa_status = 'pending', qa_by = NULL, qa_note = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                """,
                (proposed, rationale, analyst, alert_id),
            )
            message = (
                "Decision proposed for alert {}. Senior QA approval is "
                "required before it becomes final.".format(alert_id)
            )
            audit_action = "QA_REQUESTED"

        connection.execute(
            "INSERT INTO case_notes (alert_id, analyst, note) VALUES (?, ?, ?)",
            (alert_id, analyst,
             "Decision: {} ({}). Rationale: {}".format(action, disposition, rationale)),
        )
        add_audit(connection, alert_id, analyst, audit_action, rationale)
        connection.commit()
    finally:
        connection.close()

    flash(message)
    return redirect(url_for("alert_detail", alert_id=alert_id))


@app.route("/alerts/<int:alert_id>/checklist/<item_key>", methods=["POST"])
@require_permission("case:write")
def update_checklist(alert_id, item_key):
    done = request.form.get("done") == "1"
    connection = get_db()
    try:
        alert = get_alert_row(connection, alert_id)
        if reject_if_final(alert):
            return redirect(url_for("alert_detail", alert_id=alert_id))
        get_workflow(connection, alert)
        user = current_user()
        cursor = connection.execute(
            """
            UPDATE evidence_checklist
            SET done = ?, done_by = ?, done_at = ?
            WHERE alert_id = ? AND item_key = ?
            """,
            (1 if done else 0, user["username"] if done else None,
             __import__("datetime").date.today().isoformat() if done else None, alert_id, item_key),
        )
        if cursor.rowcount == 0:
            abort(404)
        add_audit(
            connection, alert_id, user["username"],
            "CHECKLIST_UPDATED",
            "Evidence item {} marked {}.".format(item_key, "done" if done else "not done"),
        )
        connection.commit()
    finally:
        connection.close()
    return redirect(url_for("alert_detail", alert_id=alert_id) + "#workflow")


@app.route("/qa")
@require_permission("case:qa")
def qa_queue():
    connection = get_db()
    try:
        rows = connection.execute(
            """
            SELECT a.*, c.full_name, w.disposition, w.decision_rationale,
                   w.decided_by, w.qa_status, w.stage
            FROM alert_workflow w
            JOIN alerts a ON a.id = w.alert_id
            JOIN customers c ON c.id = a.customer_id
            WHERE w.qa_status = 'pending'
            ORDER BY a.score DESC, a.id
            """
        ).fetchall()
        stats = connection.execute(
            """
            SELECT COUNT(*) AS pending,
              COALESCE(SUM(w.disposition = 'proposed_close'), 0) AS proposed_close,
              COALESCE(SUM(w.disposition = 'proposed_escalate_sar'), 0) AS proposed_sar
            FROM alert_workflow w WHERE w.qa_status = 'pending'
            """
        ).fetchone()
    finally:
        connection.close()
    return render_template("qa_queue.html", rows=rows, stats=stats)


@app.route("/qa/<int:alert_id>/decide", methods=["POST"])
@require_permission("case:qa")
def qa_decide(alert_id):
    decision = request.form.get("decision", "")
    note = clean_required(request.form.get("qa_note"), "QA note", 10)
    if decision not in ("approve", "return") or note is None:
        return redirect(url_for("qa_queue"))
    connection = get_db()
    try:
        alert = get_alert_row(connection, alert_id)
        workflow_info = get_workflow(connection, alert)
        workflow = workflow_info["workflow"]
        if workflow["qa_status"] != "pending":
            flash("This case is not waiting for QA.", "error")
            return redirect(url_for("qa_queue"))
        user = current_user()
        if workflow["decided_by"] == user["username"]:
            flash(
                "Four-eyes control: you proposed this decision, so a different "
                "senior person must QA it.",
                "error",
            )
            return redirect(url_for("qa_queue"))
        if decision == "approve":
            final_status = "closed" if workflow["disposition"] == "proposed_close" else "escalated"
            stage = "closed" if final_status == "closed" else "escalated_sar"
            connection.execute(
                "UPDATE alerts SET status = ? WHERE id = ?", (final_status, alert_id)
            )
            connection.execute(
                """
                UPDATE alert_workflow
                SET stage = ?, qa_status = 'approved', qa_by = ?, qa_note = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                """,
                (stage, user["username"], note, alert_id),
            )
            audit_action = "QA_APPROVED"
            message = "QA approved. Alert {} is now {}.".format(alert_id, final_status)
        else:
            return_stage = "l2_investigation" if workflow["disposition"] == "proposed_escalate_sar" else "l1_triage"
            connection.execute(
                "UPDATE alerts SET status = 'in_review' WHERE id = ?", (alert_id,)
            )
            connection.execute(
                """
                UPDATE alert_workflow
                SET stage = ?, qa_status = 'returned', qa_by = ?, qa_note = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE alert_id = ?
                """,
                (return_stage, user["username"], note, alert_id),
            )
            audit_action = "QA_RETURNED"
            message = "QA returned alert {} for rework.".format(alert_id)
        connection.execute(
            "INSERT INTO case_notes (alert_id, analyst, note) VALUES (?, ?, ?)",
            (alert_id, user["username"], "QA {}: {}".format(decision, note)),
        )
        add_audit(connection, alert_id, user["username"], audit_action, note)
        connection.commit()
    finally:
        connection.close()
    flash(message)
    return redirect(url_for("qa_queue"))




@app.route("/qa-sampling")
@require_permission("qa_feedback:view")
def qa_sampling():
    connection = get_db()
    try:
        user = current_user()
        pending = sample_rows(connection, "pending")
        my_feedback = [
            row for row in sample_rows(connection, "reviewed")
            if row["analyst"] == user["username"]
        ]
        stats = qa_stats(connection)
        eligible = len(decided_alerts(connection))
    finally:
        connection.close()
    return render_template(
        "qa_sampling.html", pending=pending, my_feedback=my_feedback,
        stats=stats, eligible=eligible,
    )


@app.route("/qa-sampling/draw", methods=["POST"])
@require_permission("qa_sample:write")
def qa_sampling_draw():
    try:
        rate = int(request.form.get("rate", "25"))
    except ValueError:
        rate = 25
    rate = max(1, min(100, rate))
    connection = get_db()
    try:
        user = current_user()
        sampled, eligible = draw_sample(connection, user["username"], rate)
        connection.execute(
            "INSERT INTO system_audit_log (username, action, details) VALUES (?, ?, ?)",
            (user["username"], "QA_SAMPLE_DRAWN",
             "{}% sample: {} of {} decided cases".format(rate, sampled, eligible)),
        )
        connection.commit()
    finally:
        connection.close()
    if sampled:
        flash("QA sample drawn: {} case(s) from {} eligible decisions.".format(sampled, eligible), "success")
    else:
        flash("No new cases to sample — everything eligible is already pending or yours.", "error")
    return redirect(url_for("qa_sampling"))


@app.route("/qa-sampling/<int:sample_id>/review", methods=["POST"])
@require_permission("qa_sample:write")
def qa_sampling_review(sample_id):
    verdict = request.form.get("verdict", "")
    feedback = clean_required(request.form.get("feedback"), "Feedback", 10)
    try:
        scores = [int(request.form.get(k, "")) for k in
                  ("decision_score", "evidence_score", "rationale_score")]
    except ValueError:
        scores = []
    if verdict not in QA_VERDICTS or feedback is None or len(scores) != 3 \
            or any(not 1 <= score <= 5 for score in scores):
        flash("Give a verdict, three scores from 1 to 5, and feedback of at least 10 characters.", "error")
        return redirect(url_for("qa_sampling"))
    connection = get_db()
    try:
        sample = connection.execute(
            "SELECT * FROM qa_samples WHERE id = ?", (sample_id,)
        ).fetchone()
        user = current_user()
        if sample is None or sample["status"] != "pending":
            flash("That sample is not waiting for review.", "error")
            return redirect(url_for("qa_sampling"))
        if sample["analyst"] == user["username"]:
            flash("You cannot QA your own decision.", "error")
            return redirect(url_for("qa_sampling"))
        connection.execute(
            """
            UPDATE qa_samples SET status = 'reviewed', verdict = ?,
                decision_score = ?, evidence_score = ?, rationale_score = ?,
                feedback = ?, reviewed_by = ?, reviewed_at = date('now')
            WHERE id = ?
            """,
            (verdict, scores[0], scores[1], scores[2], feedback,
             user["username"], sample_id),
        )
        notify(connection, sample["analyst"], "qa_feedback",
               "QA feedback on alert #{}".format(sample["alert_id"]),
               "Verdict: {}. {}".format(verdict.replace("_", " "), feedback),
               "/qa-sampling")
        add_audit(connection, sample["alert_id"], user["username"],
                  "QA_SAMPLE_REVIEWED",
                  "{} for {}: {}".format(verdict, sample["analyst"], feedback))
        connection.commit()
    finally:
        connection.close()
    flash("QA review submitted. Feedback is now in {}'s inbox.".format(sample["analyst"]), "success")
    return redirect(url_for("qa_sampling"))


@app.route("/qa-sampling/<int:sample_id>/acknowledge", methods=["POST"])
@require_permission("qa_feedback:view")
def qa_sampling_acknowledge(sample_id):
    connection = get_db()
    try:
        user = current_user()
        cursor = connection.execute(
            """
            UPDATE qa_samples SET acknowledged_at = date('now')
            WHERE id = ? AND analyst = ? AND status = 'reviewed'
              AND acknowledged_at IS NULL
            """,
            (sample_id, user["username"]),
        )
        connection.commit()
        if cursor.rowcount:
            flash("Feedback acknowledged.", "success")
    finally:
        connection.close()
    return redirect(url_for("qa_sampling"))



@app.route("/notifications")
@require_permission("dashboard:view")
def notifications():
    connection = get_db()
    try:
        user = current_user()
        rows = connection.execute(
            "SELECT * FROM notifications WHERE username = ? ORDER BY id DESC LIMIT 50",
            (user["username"],),
        ).fetchall()
        unread = unread_count(connection, user["username"])
        unassigned = connection.execute(
            "SELECT COUNT(*) FROM alerts WHERE status IN ('new', 'in_review') "
            "AND assigned_to IS NULL"
        ).fetchone()[0]
        loads = workload(connection)
    finally:
        connection.close()
    return render_template(
        "notifications.html", rows=rows, unread=unread,
        unassigned=unassigned, loads=loads,
    )


@app.route("/notifications/<int:notification_id>/read", methods=["POST"])
@require_permission("dashboard:view")
def notification_read(notification_id):
    connection = get_db()
    try:
        connection.execute(
            "UPDATE notifications SET read_at = CURRENT_TIMESTAMP "
            "WHERE id = ? AND username = ?",
            (notification_id, current_user()["username"]),
        )
        connection.commit()
    finally:
        connection.close()
    return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@require_permission("dashboard:view")
def notifications_read_all():
    connection = get_db()
    try:
        connection.execute(
            "UPDATE notifications SET read_at = CURRENT_TIMESTAMP "
            "WHERE username = ? AND read_at IS NULL",
            (current_user()["username"],),
        )
        connection.commit()
    finally:
        connection.close()
    flash("All notifications marked read.", "success")
    return redirect(url_for("notifications"))


@app.route("/notifications/smart-assign", methods=["POST"])
@require_permission("case:bulk_assign")
def notifications_smart_assign():
    try:
        batch = int(request.form.get("batch", "25"))
    except ValueError:
        batch = 25
    batch = max(1, min(500, batch))
    connection = get_db()
    try:
        total, per_analyst = smart_assign(
            connection, current_user()["username"], batch)
    finally:
        connection.close()
    if total:
        summary = ", ".join(
            "{}: {}".format(name, count)
            for name, count in per_analyst.items() if count
        )
        flash("Smart assignment complete: {} alert(s) distributed ({}).".format(
            total, summary), "success")
    else:
        flash("No unassigned open alerts to distribute.", "error")
    return redirect(url_for("notifications"))


@app.route("/sar")
@require_permission("sar:view")
def sar_list():
    connection = get_db()
    try:
        reports = connection.execute(
            """
            SELECT r.*, a.rule_name, a.severity, a.score, c.full_name
            FROM sar_reports r
            JOIN alerts a ON a.id = r.alert_id
            JOIN customers c ON c.id = r.customer_id
            ORDER BY r.id DESC
            """
        ).fetchall()
        eligible = connection.execute(
            """
            SELECT a.*, c.full_name, w.stage, w.qa_status, w.disposition
            FROM alerts a
            JOIN customers c ON c.id = a.customer_id
            LEFT JOIN alert_workflow w ON w.alert_id = a.id
            LEFT JOIN sar_reports r ON r.alert_id = a.id
            WHERE r.id IS NULL
              AND (
                a.status = 'escalated'
                OR w.disposition = 'proposed_escalate_sar'
                OR w.stage IN ('qa_review', 'escalated_sar')
              )
            ORDER BY a.score DESC, a.id
            LIMIT 20
            """
        ).fetchall()
    finally:
        connection.close()
    return render_template("sar_list.html", reports=reports, eligible=eligible)


@app.route("/sar/generate/<int:alert_id>", methods=["POST"])
@require_permission("sar:write")
def sar_generate(alert_id):
    connection = get_db()
    try:
        get_alert_row(connection, alert_id)
        report, created = generate_draft(
            connection, alert_id, current_user()["username"]
        )
        if report is None:
            abort(404)
        if created:
            add_audit(
                connection, alert_id, current_user()["username"],
                "SAR_DRAFT_CREATED",
                "Fictional SAR-style draft {} generated.".format(report["reference"]),
            )
            connection.commit()
    finally:
        connection.close()
    flash("Fictional SAR-style draft {} ready.".format(report["reference"]))
    return redirect(url_for("sar_detail", report_id=report["id"]))


def get_sar_report(connection, report_id):
    report = connection.execute(
        """
        SELECT r.*, a.rule_name, a.severity, a.score, a.status AS alert_status,
               c.full_name
        FROM sar_reports r
        JOIN alerts a ON a.id = r.alert_id
        JOIN customers c ON c.id = r.customer_id
        WHERE r.id = ?
        """,
        (report_id,),
    ).fetchone()
    if report is None:
        abort(404)
    return report


@app.route("/sar/<int:report_id>")
@require_permission("sar:view")
def sar_detail(report_id):
    connection = get_db()
    try:
        report = get_sar_report(connection, report_id)
    finally:
        connection.close()
    return render_template(
        "sar_detail.html", report=report, fields=REPORT_FIELDS
    )


@app.route("/sar/<int:report_id>/update", methods=["POST"])
@require_permission("sar:write")
def sar_update(report_id):
    values = {}
    for field, label in REPORT_FIELDS:
        value = clean_required(request.form.get(field), label, 20)
        if value is None:
            return redirect(url_for("sar_detail", report_id=report_id))
        values[field] = value
    connection = get_db()
    try:
        report = get_sar_report(connection, report_id)
        if report["status"] != "draft":
            flash("Only draft reports can be edited.", "error")
            return redirect(url_for("sar_detail", report_id=report_id))
        assignments = ", ".join("{} = ?".format(field) for field, _ in REPORT_FIELDS)
        connection.execute(
            "UPDATE sar_reports SET {}, updated_at = CURRENT_TIMESTAMP WHERE id = ?"
            .format(assignments),
            [values[field] for field, _ in REPORT_FIELDS] + [report_id],
        )
        add_audit(
            connection, report["alert_id"], current_user()["username"],
            "SAR_DRAFT_UPDATED",
            "Fictional SAR-style draft {} edited.".format(report["reference"]),
        )
        connection.commit()
    finally:
        connection.close()
    flash("Draft saved.")
    return redirect(url_for("sar_detail", report_id=report_id))


@app.route("/sar/<int:report_id>/approve", methods=["POST"])
@require_permission("sar:approve")
def sar_approve(report_id):
    connection = get_db()
    try:
        report = get_sar_report(connection, report_id)
        user = current_user()
        if report["created_by"] == user["username"]:
            flash(
                "Four-eyes control: the report creator cannot approve it.",
                "error",
            )
            return redirect(url_for("sar_detail", report_id=report_id))
        if report["status"] != "draft":
            flash("Only draft reports can be approved.", "error")
            return redirect(url_for("sar_detail", report_id=report_id))
        connection.execute(
            """
            UPDATE sar_reports
            SET status = 'approved', approved_by = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (user["username"], report_id),
        )
        add_audit(
            connection, report["alert_id"], user["username"], "SAR_APPROVED",
            "Fictional SAR-style report {} approved in lab.".format(report["reference"]),
        )
        connection.commit()
    finally:
        connection.close()
    flash("Report approved in the lab. It is fictional and is not filed anywhere.")
    return redirect(url_for("sar_detail", report_id=report_id))


@app.route("/sar/<int:report_id>/export")
@require_permission("sar:view")
def sar_export(report_id):
    connection = get_db()
    try:
        report = get_sar_report(connection, report_id)
        alert = get_alert_row(connection, report["alert_id"])
        customer = connection.execute(
            "SELECT * FROM customers WHERE id = ?", (report["customer_id"],)
        ).fetchone()
    finally:
        connection.close()
    content = render_case_pack(report, alert, customer)
    return Response(
        content,
        mimetype="text/markdown",
        headers={
            "Content-Disposition": "attachment; filename={}.md".format(
                report["reference"]
            )
        },
    )



def _studio_params(rule_code, source):
    params = {}
    for key, (_label, default) in STUDIO_RULES[rule_code]["params"].items():
        raw = source.get(key, default)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            value = float(default)
        params[key] = int(value) if float(value).is_integer() else value
    return params


@app.route("/rule-studio", methods=["GET", "POST"])
@require_permission("rules:view")
def rule_studio():
    rule_code = request.values.get("rule_code", "STRUCTURING")
    if rule_code not in STUDIO_RULES:
        rule_code = "STRUCTURING"
    result = None
    connection = get_db()
    try:
        if request.method == "POST":
            if not has_permission(current_user(), "rules:run"):
                abort(403)
            params = _studio_params(rule_code, request.form)
            result = run_backtest(connection, rule_code, params)
            if request.form.get("action") == "save":
                if not has_permission(current_user(), "rules:save"):
                    abort(403)
                rationale = clean_required(
                    request.form.get("rationale"), "Rationale", 15
                )
                if rationale is not None:
                    _version_id, version = save_version(
                        connection, rule_code, params, result["hit_count"],
                        rationale, current_user()["username"],
                    )
                    flash(
                        "Rule {} version {} saved in shadow mode.".format(
                            rule_code, version
                        )
                    )
        else:
            params = _studio_params(rule_code, {})
            result = run_backtest(connection, rule_code, params)
        versions = connection.execute(
            "SELECT * FROM rule_versions ORDER BY id DESC LIMIT 15"
        ).fetchall()
    finally:
        connection.close()
    return render_template(
        "rule_studio.html",
        rules=STUDIO_RULES,
        rule_code=rule_code,
        params=result["params"],
        result=result,
        versions=versions,
    )


@app.route("/rule-studio/<int:version_id>/activate", methods=["POST"])
@require_permission("rules:save")
def rule_version_activate(version_id):
    connection = get_db()
    try:
        row = connection.execute(
            "SELECT * FROM rule_versions WHERE id = ?", (version_id,)
        ).fetchone()
        if row is None:
            abort(404)
        connection.execute(
            "UPDATE rule_versions SET status = 'retired' "
            "WHERE rule_code = ? AND status = 'active'",
            (row["rule_code"],),
        )
        connection.execute(
            "UPDATE rule_versions SET status = 'active' WHERE id = ?",
            (version_id,),
        )
        connection.commit()
    finally:
        connection.close()
    flash("Rule version activated in the lab. Existing alerts are unchanged; new detection runs would use it after deployment.")
    return redirect(url_for("rule_studio", rule_code=row["rule_code"]))



@app.route("/analytics")
@require_permission("analytics:view")
def analytics_page():
    connection = get_db()
    try:
        analytics = build_analytics(
            connection, max(date.today(), DEMO_TODAY).isoformat()
        )
    finally:
        connection.close()
    return render_template("analytics.html", analytics=analytics)



def _api_authorised():
    expected = os.environ.get("FINCRIME_API_KEY", "")
    supplied = request.headers.get("X-API-Key", "")
    return secrets.compare_digest(expected, supplied)


@app.route("/api/health")
def api_health():
    return jsonify({
        "status": "ok",
        "service": "FinCrime Operations Platform (educational lab)",
        "fictional_data": True,
    })


@app.route("/api/transactions", methods=["POST"])
def api_ingest_transaction():
    if not _api_authorised():
        return jsonify({"error": "unauthorised", "message": "Valid X-API-Key required."}), 401
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify({"error": "invalid_json"}), 400
    connection = get_db()
    try:
        status, body = ingest_transaction(connection, payload)
    finally:
        connection.close()
    return jsonify(body), status


@app.route("/api/alerts/summary")
def api_alert_summary():
    if not _api_authorised():
        return jsonify({"error": "unauthorised"}), 401
    connection = get_db()
    try:
        row = connection.execute(
            """
            SELECT COUNT(*) AS total,
              SUM(status IN ('new', 'in_review')) AS open_alerts,
              SUM(severity = 'high' AND status IN ('new', 'in_review')) AS open_high
            FROM alerts
            """
        ).fetchone()
    finally:
        connection.close()
    return jsonify(dict(row))


@app.route("/api-docs", methods=["GET", "POST"])
@require_permission("analytics:view")
def api_docs():
    result = None
    connection = get_db()
    try:
        if request.method == "POST":
            try:
                customer_id = int(request.form.get("customer_id", "2"))
                amount = float(request.form.get("amount_eur", "9500"))
            except ValueError:
                customer_id, amount = 2, 9500
            payload = {
                "external_id": request.form.get("external_id") or "sim-demo-001",
                "customer_id": customer_id,
                "txn_date": request.form.get("txn_date") or date.today().isoformat(),
                "direction": request.form.get("direction") or "credit",
                "amount_eur": amount,
                "counterparty_name": request.form.get("counterparty_name") or "Cash deposit",
                "counterparty_country": request.form.get("counterparty_country") or "LT",
                "channel": request.form.get("channel") or "cash",
                "description": "Simulator fictional transaction",
            }
            status, body = ingest_transaction(connection, payload, source="ui-simulator")
            result = {"status": status, "body": body, "payload": payload}
        recent = connection.execute(
            "SELECT * FROM api_ingestions ORDER BY id DESC LIMIT 10"
        ).fetchall()
        customers = connection.execute(
            "SELECT id, full_name FROM customers ORDER BY full_name"
        ).fetchall()
    finally:
        connection.close()
    return render_template("api_docs.html", result=result, recent=recent, customers=customers)



@app.route("/rules/run", methods=["POST"])
@require_permission("rules:run")
def rules_run():
    connection = get_db()
    try:
        created, total = run_detection(connection)
    finally:
        connection.close()
    if created:
        flash("Detection finished: {} new alert(s) created, {} total.".format(created, total))
    else:
        flash("Detection finished: no new alerts. {} total, existing decisions kept.".format(total))
    return redirect(url_for("rule_library"))


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5001")), debug=False)
