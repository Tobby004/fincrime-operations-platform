# FinCrime Operations Platform — Educational Lab

> **Educational purpose only.** Every customer, transaction, watchlist entry,
> document and analyst in this project is fictional. It must never be used
> for real AML/KYC decisions, real sanctions screening, or real SAR/STR
> filing, and it is not professional AML employment experience.

An end-to-end financial-crime operations platform built to learn how AML
teams actually work: onboard and verify → risk-rate → screen → monitor
transactions → investigate → escalate → report → tune the rules.

**Live demo:** https://fincrime-operations-platform.vercel.app/
(sign in with any fictional demo account below; demo data resets when a new
server instance starts, and demo dates anchor to today so SLA/ageing always
look current).

## What it does

- **Login and role-based access** — L1 Analyst, L2 Investigator, Senior/QA,
  Operations Manager, Auditor. Server-side permissions, CSRF protection,
  hashed passwords, full system audit trail.
- **Customer 360** — explainable risk score with per-factor points,
  expected-vs-actual activity, monthly chart, top counterparties, linked
  alerts with SLA state.
- **KYC/KYB** — CDD/EDD, document checklists, UBO ownership for business
  customers, periodic reviews, RFI tracker (close only after a response).
- **Screening lab** — fictional sanctions/PEP/adverse-media watchlist, fuzzy
  name matching with transliteration variants, confidence adjusted by birth
  year and country, disambiguation pages, rationale-required decisions.
  L1 can clear or escalate; only L2/Senior can confirm a match.
- **Transaction monitoring** — 12 explainable typologies: structuring, rapid
  in-and-out, dormant reactivation, high-risk country, name match, income
  mismatch, cash intensity, velocity spike, funnel account, large cluster,
  geographic spread, counterparty concentration.
- **Network graph** — counterparty connections and shared-customer links.
- **Investigation workflow** — severity-dependent evidence checklist gating
  decisions, L1 → L2 escalation, senior QA queue, four-eyes approval
  (proposer cannot approve their own case), return for rework.
- **SAR-style reports** — auto-generated fictional drafts
  (`LAB-SAR-2026-####`), editable narrative, four-eyes approval, markdown
  case-pack export. Never filed.
- **Rule studio** — shadow-mode threshold backtesting with delta vs today,
  proxy precision and a control-customer false-positive check; versioned
  rules with rationale and activation.
- **Manager analytics** — SLA, ageing, severity mix, workload, QA outcomes,
  control queues, rule performance, manager insights.
- **API ingestion** — authenticated, validated, idempotent transaction
  ingestion (`POST /api/transactions`) with a UI simulator.
- **Transaction Explorer** — search/filter all 1,273 transactions by
  customer, amount, country, channel, counterparty and date, with summary
  totals that always match the filters.
- **Notifications + smart assignment** — analyst inbox with unread badges;
  managers auto-assign unassigned alerts by severity routing (high severity
  never lands on L1) and lightest current workload.
- **QA sampling + analyst feedback** — managers draw a stratified sample of
  decided cases, score decision/evidence/rationale quality, and analysts
  receive and acknowledge feedback. Four-eyes: nobody reviews their own work.
- **Case timeline** — every customer page ends with one chronological feed
  merging account opening, large transactions, alerts, audit actions, notes,
  KYC, RFIs, screening, QA reviews and SAR-style reports, filterable by type.
- **Watchlist manager** — add, deactivate/reactivate or CSV-import fictional
  watchlist entries; adding an entry re-screens all customers and
  counterparties immediately while keeping existing decisions.

Fictional dataset: 60 customers, 1,273 transactions, 112 alerts (a fresh demo
starts with 94 awaiting decision, 15 closed and 3 escalated so QA sampling
has completed work to review), including a clean control customer who must
never alert.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python src/init_db.py
python src/detect_alerts.py
export FINCRIME_API_KEY="choose-a-local-lab-key"
python src/app.py
```

Open http://127.0.0.1:5001 and sign in with a fictional demo account, e.g.
`alex.morgan` / `Demo-L1-2026!` (L1), `priya.shah` / `Demo-L2-2026!` (L2),
`sam.okafor` / `Demo-QA-2026!` (Senior/QA),
`maria.garcia` / `Demo-Mgr-2026!` (Manager),
`james.wilson` / `Demo-Audit-2026!` (Auditor).
These are public teaching credentials for the local lab only.

## Run with Docker

```bash
export SECRET_KEY="$(openssl rand -hex 32)"
export FINCRIME_API_KEY="$(openssl rand -hex 32)"
docker compose up --build
```

Then open http://127.0.0.1:5001.

## Tests

```bash
python -m unittest discover -s tests -v
```

81 tests. CI runs the same suite on every push (`.github/workflows/ci.yml`).

## API

```bash
curl -X POST http://127.0.0.1:5001/api/transactions \
  -H "X-API-Key: <your-lab-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"external_id":"bank-txn-1001","customer_id":2,
       "txn_date":"2026-12-21","direction":"credit",
       "amount_eur":9500,"counterparty_name":"Cash deposit",
       "counterparty_country":"LT","channel":"cash"}'
```

Responses: `201` created, `200` duplicate ignored (idempotency key),
`401` unauthorised, `422` validation failed with per-field errors.
Set `FINCRIME_API_KEY` and `SECRET_KEY` in the environment outside the lab.

## Architecture

Python 3.9+ / Flask / SQLite, server-rendered templates, no black-box ML:
every score and alert explains its factors. Deployed on Vercel as a
resettable demo (SQLite in `/tmp`, rebuilt atomically on cold start).
See `docs/ARCHITECTURE.md` and `docs/DEMO_SCRIPT.md`.

## Honest scope

This is a learning project that models real AML workflows with fictional
data. It demonstrates controls thinking — separation of duties, four-eyes
approval, audit trails, explainable detection, backtesting before rule
changes — not production compliance.
