import sqlite3
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template_string, request, url_for

# Development-only key for flash messages. Replace before any real deployment.
app.secret_key = "dev-only-change-me"

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "triage.db"

app = Flask(__name__)


def get_db():
    if not DB_PATH.exists():
        raise RuntimeError(
            "Database not found. Run python3 src/init_db.py, "
            "then python3 src/detect_alerts.py"
        )
    connection = sqlite3.connect(str(DB_PATH))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    ensure_case_tables(connection)
    return connection


def ensure_case_tables(connection):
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


BASE_CSS = """
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  background: #f3f5f9;
  color: #17233b;
}
header {
  background: #101d33;
  color: white;
  padding: 28px 24px;
}
header .wrap, main .wrap { max-width: 1120px; margin: 0 auto; }
header h1 { margin: 0 0 6px; font-size: 28px; }
header p { margin: 0; color: #b9c6dc; }
main { padding: 28px 24px 48px; }
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
}
.card, .panel {
  background: white;
  border: 1px solid #dde3ee;
  border-radius: 14px;
  padding: 20px;
  box-shadow: 0 2px 10px rgba(16, 29, 51, 0.05);
}
.card .number { font-size: 34px; font-weight: 750; }
.card .label { color: #64748f; margin-top: 4px; }
.filters { margin: 0 0 16px; display: flex; gap: 8px; flex-wrap: wrap; }
.filters a {
  color: #24406e;
  background: white;
  border: 1px solid #ccd6e8;
  border-radius: 999px;
  padding: 7px 14px;
  text-decoration: none;
  font-size: 14px;
}
.filters a.active { background: #24406e; color: white; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 13px 10px; border-bottom: 1px solid #e6ebf3; }
th { color: #64748f; font-size: 13px; text-transform: uppercase; letter-spacing: .04em; }
tr:last-child td { border-bottom: none; }
a { color: #1757b8; }
.badge {
  display: inline-block;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 13px;
  font-weight: 650;
}
.high { background: #fde3e3; color: #9b1c1c; }
.medium { background: #fff1cf; color: #8a5a00; }
.low { background: #dff3e4; color: #17653a; }
.status { background: #e8eef8; color: #24406e; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
  gap: 16px;
  margin-bottom: 16px;
}
.panel { margin-bottom: 16px; }
.panel h2 { margin-top: 0; font-size: 20px; }
dl { display: grid; grid-template-columns: 170px 1fr; gap: 9px 14px; margin: 0; }
dt { color: #64748f; }
dd { margin: 0; font-weight: 600; }
.muted { color: #64748f; }
.back { display: inline-block; margin-bottom: 16px; }
footer { color: #64748f; text-align: center; padding: 0 24px 32px; font-size: 14px; }
"""


DASHBOARD_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Financial Crime Alert Triage Lab</title>
  <style>{{ css }}</style>
</head>
<body>
  <header>
    <div class="wrap">
      <h1>Financial Crime Alert Triage Lab</h1>
      <p>Transaction-monitoring alerts for analyst review. Fictional data only.</p>
    </div>
  </header>

  <main>
    <div class="wrap">
      <section class="cards">
        <div class="card">
          <div class="number">{{ stats.total }}</div>
          <div class="label">Total alerts</div>
        </div>
        <div class="card">
          <div class="number">{{ stats.high }}</div>
          <div class="label">High severity</div>
        </div>
        <div class="card">
          <div class="number">{{ stats.new }}</div>
          <div class="label">New</div>
        </div>
        <div class="card">
          <div class="number">{{ stats.in_review }}</div>
          <div class="label">In review</div>
        </div>
        <div class="card">
          <div class="number">{{ stats.escalated }}</div>
          <div class="label">Escalated</div>
        </div>
        <div class="card">
          <div class="number">{{ stats.closed }}</div>
          <div class="label">Closed</div>
        </div>
      </section>

      <nav class="filters">
        <a href="/" class="{{ 'active' if not selected_status else '' }}">All</a>
        {% for status in statuses %}
          <a href="/?status={{ status }}"
             class="{{ 'active' if selected_status == status else '' }}">
            {{ status.replace('_', ' ').title() }}
          </a>
        {% endfor %}
      </nav>

      <section class="panel">
        <h2>Alert queue</h2>
        {% if alerts %}
        <table>
          <thead>
            <tr>
              <th>ID</th><th>Customer</th><th>Rule</th>
              <th>Severity</th><th>Status</th><th>Assigned to</th>
            </tr>
          </thead>
          <tbody>
            {% for alert in alerts %}
            <tr>
              <td><a href="/alerts/{{ alert.id }}">{{ alert.id }}</a></td>
              <td><a href="/alerts/{{ alert.id }}">{{ alert.full_name }}</a></td>
              <td>{{ alert.rule_name }}</td>
              <td>
                <span class="badge {{ alert.severity }}">
                  {{ alert.severity }} ({{ alert.score }})
                </span>
              </td>
              <td>
                <span class="badge status">
                  {{ alert.status.replace('_', ' ') }}
                </span>
              </td>
              <td>{{ alert.assigned_to or 'Unassigned' }}</td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
        {% else %}
          <p class="muted">No alerts with this status.</p>
        {% endif %}
      </section>
    </div>
  </main>

  <footer>Learning project. An alert means review is needed, not that a crime is proven.</footer>
</body>
</html>
"""


DETAIL_TEMPLATE = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Alert {{ alert.id }} - {{ alert.full_name }}</title>
  <style>{{ css }}</style>
</head>
<body>
  <header>
    <div class="wrap">
      <h1>Alert {{ alert.id }}: {{ alert.rule_name }}</h1>
      <p>{{ alert.full_name }} &middot; {{ alert.severity }} severity ({{ alert.score }})
         &middot; {{ alert.status.replace('_', ' ') }}</p>
    </div>
  </header>

  <main>
    <div class="wrap">
      <a class="back" href="/">&larr; Back to alert queue</a>

      <div class="grid">
        <section class="panel">
          <h2>Customer profile</h2>
          <dl>
            <dt>Name</dt><dd>{{ alert.full_name }}</dd>
            <dt>Residence</dt><dd>{{ alert.residence_country }}</dd>
            <dt>Occupation</dt><dd>{{ alert.occupation }}</dd>
            <dt>Risk rating</dt><dd>{{ alert.risk_rating }}</dd>
            <dt>PEP</dt><dd>{{ 'Yes' if alert.pep_flag else 'No' }}</dd>
            <dt>Account opened</dt><dd>{{ alert.account_opened }}</dd>
            <dt>Expected income</dt>
            <dd>{{ alert.expected_monthly_income_eur | money }} / month</dd>
            <dt>Assigned to</dt><dd>{{ alert.assigned_to or 'Unassigned' }}</dd>
          </dl>
        </section>

        <section class="panel">
          <h2>Why this alert fired</h2>
          <p>{{ alert.reason }}</p>
          <h2>Evidence</h2>
          <p>{{ alert.evidence }}</p>
        </section>
      </div>

      <section class="panel">
        <h2>Customer transactions</h2>
        <table>
          <thead>
            <tr>
              <th>Date</th><th>Direction</th><th>Amount</th>
              <th>Counterparty</th><th>Channel</th><th>Description</th>
            </tr>
          </thead>
          <tbody>
            {% for txn in transactions %}
            <tr>
              <td>{{ txn.txn_date }}</td>
              <td>{{ txn.direction }}</td>
              <td>{{ txn.amount_eur | money }}</td>
              <td>{{ txn.counterparty_name }} ({{ txn.counterparty_country }})</td>
              <td>{{ txn.channel }}</td>
              <td>{{ txn.description }}</td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </section>

      <div class="grid">
        <section class="panel">
          <h2>Case notes</h2>
          {% if notes %}
            {% for note in notes %}
              <p><strong>{{ note.analyst }}</strong>
                 <span class="muted">{{ note.created_at }} UTC</span><br>
                 {{ note.note }}</p>
            {% endfor %}
          {% else %}
            <p class="muted">No case notes yet. Analyst action forms come in the next step.</p>
          {% endif %}
        </section>

        <section class="panel">
          <h2>Audit trail</h2>
          {% if audit_rows %}
            {% for row in audit_rows %}
              <p><strong>{{ row.action }}</strong>
                 <span class="muted">{{ row.created_at }} UTC</span><br>
                 {{ row.analyst }}: {{ row.details }}</p>
            {% endfor %}
          {% else %}
            <p class="muted">No analyst actions yet.</p>
          {% endif %}
        </section>
      </div>
    </div>
  </main>

  <footer>Learning project. Fictional customer and transaction data only.</footer>
</body>
</html>
"""


@app.route("/")
def dashboard():
    selected_status = request.args.get("status", "")
    statuses = ["new", "in_review", "escalated", "closed"]
    if selected_status not in statuses:
        selected_status = ""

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
                COALESCE(SUM(status = 'closed'), 0) AS closed
            FROM alerts
            """
        ).fetchone()

        query = """
            SELECT a.*, c.full_name
            FROM alerts AS a
            JOIN customers AS c ON c.id = a.customer_id
        """
        parameters = []
        if selected_status:
            query += " WHERE a.status = ?"
            parameters.append(selected_status)
        query += " ORDER BY a.score DESC, a.id"

        alerts = connection.execute(query, parameters).fetchall()
    finally:
        connection.close()

    return render_template_string(
        DASHBOARD_TEMPLATE,
        css=BASE_CSS,
        stats=stats,
        alerts=alerts,
        statuses=statuses,
        selected_status=selected_status,
    )


@app.route("/alerts/<int:alert_id>")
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
    finally:
        connection.close()

    return render_template_string(
        DETAIL_TEMPLATE,
        css=BASE_CSS,
        alert=alert,
        transactions=transactions,
        notes=notes,
        audit_rows=audit_rows,
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)