# Five-minute demo script

Educational lab, fictional data only. Live demo:
https://fincrime-operations-platform.vercel.app/

## 0:00 — The pitch (30 seconds)

"I built a financial-crime operations platform to learn how AML teams work
end to end: KYC, screening, transaction monitoring, investigation, QA and
reporting. Everything is fictional, and every score explains itself — no
black-box ML."

## 0:30 — Dashboard as Alex (L1)

Sign in `alex.morgan` / `Demo-L1-2026!`. Point at: 94 alerts awaiting a
decision, overdue/due-soon SLA strip, priority alerts. "Dates anchor to
today, so the queue always looks like a real working day."

## 1:00 — Maria Silva, the main case

Alert queue → Maria's structuring alert (High · 92): four cash deposits just
below EUR 10,000 totalling EUR 38,400, against EUR 1,400 expected monthly
income. Open Customer 360: risk score 63 with per-factor points,
expected-vs-actual 27.4x, EDD checklist with source of funds missing, open
RFI. Scroll to the Case timeline: deposits → alerts → screening hit → RFI,
one story.

## 2:00 — Controls, not just screens

Back on the alert: the evidence checklist gates the decision. Escalate as
Alex → lands with Priya (L2). Escalate again → Senior QA queue, not final.
"Four-eyes: the proposer cannot approve their own case. The manager cannot
record case decisions at all — separation of duties."

## 2:45 — Screening + watchlist

Screening page: Maria's adverse-media hit, confidence 76, birth year and
country differ — a false-positive exercise. Asia Trading Company, confidence
100 — escalation. As Maria Garcia, open Watchlist: add a fictional entry and
watch re-screening create new hits live.

## 3:30 — Operations depth

As Maria: Notifications → Run smart assignment (25). "High severity routes
to L2/Senior only, by lightest workload — the first batch never touches L1."
QA sampling: draw 25%, score a case, feedback lands in the analyst's inbox.

## 4:15 — Rule studio + analytics

Rule studio: raise the high-risk-country threshold to EUR 5,000 in shadow
mode — volume drops, proxy precision shown, control customer Jonas stays
clean. "Backtest before you change a live rule." Analytics: SLA, ageing,
workload, control queues.

## 4:45 — Close honestly

"81 automated tests, CI on every push, Docker, idempotent API ingestion.
It's a learning platform with fictional data — the value is the controls
thinking: explainable detection, four-eyes approval, audit trails, and
backtesting before rule changes."

## If asked

- **Why SQLite?** Right size for a lab; the schema and controls are the
  point. A hosted production version would use PostgreSQL.
- **Why does demo data reset?** Serverless demo with SQLite in /tmp, rebuilt
  atomically on cold start — acceptable for a public fictional demo.
- **Real AML experience?** No — a learning project modelling real workflows,
  built over several weeks with daily verification.
