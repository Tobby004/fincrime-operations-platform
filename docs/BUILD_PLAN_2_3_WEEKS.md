# Build Plan — FinCrime Operations Platform (2–3 Weeks)

Educational only, fictional data, dummy identities. One stage at a time:
build → run on Mac → screenshot/error → verify → next stage. Code is edited
in VS Code; Terminal is for running, testing, Git and Docker. Port 5001.

## Where we are

- Phase 1 done and verified by screenshot: 60 fictional customers,
  1,273 transactions, 72 alerts, distinct dashboard/queue/customers/reports,
  global search, pagination, saved views, bulk assign, SLA indicators.
- Severity/SLA calibration zip was sent; applying it is folded into the
  Day 1–2 foundation stage below (reset rebuilds the calibrated data).
- **This stage (Day 1–2 foundation):** login, 5 roles, permissions, CSRF,
  system audit, audit page, profile/password, tests, architecture docs.

## Week 1 — Control + customer truth
- Day 1: Scope, data model, page map, typologies — `docs/ARCHITECTURE.md`
- Day 2: Login/roles/permissions/audit — this stage, screenshot checklist below
- Day 3: Customer 360 v2 — risk breakdown, expected vs actual, timeline/chart
- Day 4: KYC/KYB checklist, UBO tree, CDD/EDD, periodic review, RFI tracker
- Day 5: Screening lab — fuzzy match, disambiguation, disposition
- Buffer: fix, test, write 3 fictional customer case notes

Visible win: log in as different roles, see different powers; explain one
customer's risk in 60 seconds.

## Week 2 — Detection + investigation depth
- Day 6: Typologies 6–9 + explainable score breakdown on every alert
- Day 7: Funnel/mule/marketplace patterns + shared-signal detection
- Day 8: Network graph + counterparty investigation
- Day 9: L1/L2 states, evidence checklist, decision templates, RFI SLA pause
- Day 10: Senior QA queue, four-eyes approval, return-for-rework
- Buffer: investigate 5 fictional cases end-to-end

Visible win: alert → evidence → RFI → escalation → senior approval, no dead buttons.

## Week 3 — Reporting, tuning, publishable quality
- Day 11: Fictional SAR/STR-style report builder + case-pack export
- Day 12: Rule studio — thresholds, versions, backtesting/shadow mode
- Day 13: Manager analytics — SLA, false positives, rule precision, QA, workload
- Day 14: API ingestion simulation, tests, Docker, CI, security hardening
- Day 15: README, diagram, screenshots, demo script, CV bullets, interview Q&A
- Days 16–21 if using full 3 weeks: polish, 12 case write-ups, hosted demo,
  mock-interview walkthrough

Visible win: 5-minute demo you can explain without reading code.

## Day 1–2 screenshot checklist (this stage)

1. Login page with 5 fictional demo accounts
2. Dashboard signed in as Alex Morgan (L1 Analyst) — sidebar shows role
3. Alert queue as L1 — bulk bar says read-only, export is senior/manager/auditor only
4. Log out, sign in as Sam Okafor (Senior/QA) — Audit trail appears in sidebar
5. Audit page showing login events and the user/role table
6. Optional: sign in as James Wilson (Auditor), open an alert — read-only panel

## Definition of done for the whole project

- A visitor understands the problem in 30 seconds and runs the demo in 5 minutes
- End-to-end investigation works with no decorative controls
- Tests pass; Docker one-command run; honest limitations in README
- 12 fictional case write-ups + 5-minute demo script + interview Q&A sheet
- Presented honestly as a learning project, never as professional AML experience
