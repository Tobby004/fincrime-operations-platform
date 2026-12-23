# Financial Crime Alert Triage Lab — Educational Product Blueprint

> **Educational purpose only.** This is a learning and portfolio project using fictional customers, transactions, watchlist names, and analyst identities. It is not a real bank system, must not be used for real AML/KYC decisions, real sanctions screening, or real SAR filing, and does not represent professional AML employment experience. “Investor-grade” here means product thinking, engineering quality, and explainability — not a claim that this is a production financial-crime platform.

## Product thesis

Financial-crime teams do not suffer from a lack of alerts. They suffer from alert fatigue, fragmented customer context, inconsistent analyst decisions, and weak audit evidence.

This product is an analyst-first transaction-monitoring workbench that turns raw alerts into explainable, auditable investigations. It is currently a synthetic-data learning/portfolio product, not a regulated production AML system.

## Primary users

- AML/KYC analyst: triages alerts, reviews customer context, documents decisions.
- Senior analyst / MLRO delegate: reviews escalations and quality-checks rationales.
- Operations manager: monitors queues, SLA risk, analyst workload, and rule performance.
- Auditor: verifies who did what, when, and why.

## Core value proposition

1. Prioritise by explainable risk, not just arrival order.
2. Put KYC profile, transactions, evidence, notes, and decision history in one case view.
3. Require a written rationale for closure/escalation.
4. Preserve an immutable-style audit trail for every action.
5. Show managers which rules create useful alerts and which create noise.

## Current foundation

- Python, Flask, SQLite, separate HTML templates and CSS.
- Five detection rules: structuring, rapid in/out, dormant reactivation, high-risk country, name match.
- Dashboard, alert queue, customer directory/detail, reports, CSV export, dummy analyst profile.
- Assign, note, close, escalate workflow with audit log.
- Clean synthetic demo reset with dummy analyst Alex Morgan.

## What still makes it feel static

- Only six customers and five alerts; no realistic queue volume.
- No login, roles, permissions, or session security story.
- No SLA timers, assignment rules, bulk actions, saved views, or notifications.
- No transaction timeline/chart, counterparty network, or customer risk trend.
- Rules are hard-coded; no rule configuration, backtesting, or false-positive feedback.
- No case documents, evidence attachments, SAR-style report generation, or approval workflow.
- No API, automated tests, Docker, CI, observability, or deployment architecture.
- Dashboard explains counts, but not operational risk or analyst productivity.

## Build roadmap

### Phase 1 — Make every control real

- Verify v3 pages are installed and distinct.
- Global search across customers, alerts, counterparties.
- Queue pagination, saved filters, bulk assign, priority/SLA indicators.
- Toast feedback, empty/loading/error states, keyboard shortcuts.
- Larger realistic synthetic dataset: 60 customers, 1,500 transactions, 80 alerts.

### Phase 2 — Analyst-grade case management

- Login with analyst, senior analyst, manager, auditor roles.
- Role-based permissions and four-eyes approval for escalations.
- Case timeline, evidence attachments, document checklist.
- Customer 360: KYC, expected vs actual activity, transaction chart, counterparty graph.
- Decision templates and quality scoring for rationales.

### Phase 3 — Detection intelligence

- Configurable rule thresholds with version history.
- Rule backtesting against synthetic scenarios.
- False-positive/true-positive feedback and rule precision metrics.
- Explainable risk score breakdown per alert.
- Sanctions/PEP screening simulation with match-confidence review.

### Phase 4 — Reporting and governance

- SAR-style investigation report generator (fictional data only).
- Management dashboard: SLA breaches, ageing, workload, outcomes by rule/analyst.
- Audit export, data-retention controls, access logs.
- API endpoints and webhook-style alert ingestion simulation.

### Phase 5 — Engineering credibility

- Automated unit/integration tests.
- Docker and one-command local setup.
- CI checks, linting, database migrations.
- README with architecture diagram, screenshots, demo script, limitations.
- Hosted read-only demo with resettable synthetic data.

## Investor demo story

1. A high-risk structuring alert arrives.
2. The dashboard prioritises it above lower-risk work.
3. The analyst opens one case view and sees KYC expectations versus actual cash deposits.
4. The system explains exactly why the rule fired.
5. The analyst assigns the case, adds evidence notes, and escalates with a rationale.
6. A senior analyst approves the escalation.
7. Management sees SLA, workload, and rule-quality impact immediately.
8. An auditor can replay the full decision trail.

## CV/GitHub readiness bar

Do not publish as a flagship project until a visitor can, without explanation:

- understand the problem in 30 seconds;
- run the demo in under five minutes;
- complete an end-to-end investigation;
- see tests passing;
- read honest limitations and synthetic-data disclosure;
- identify the engineering decisions and trade-offs.
