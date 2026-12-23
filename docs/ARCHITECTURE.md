# FinCrime Operations Platform — Architecture

> Educational purpose only. Fictional customers, transactions, watchlists and
> analyst identities. Not a real bank system, not for real AML/KYC decisions,
> real sanctions screening or real SAR filing, and not professional AML
> employment experience.

## Product in one sentence

An analyst-first financial-crime operations lab that follows the real workflow:
onboard/verify → risk-rate → screen → monitor → L1 triage → L2 investigation →
RFI → senior QA → fictional SAR-style report → audit → tune rules.

## Current stack (kept deliberately simple and explainable)

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.9-compatible | Runs on the learner's Mac; readable in interviews |
| Web | Flask, server-rendered templates | No build step; every page is inspectable |
| Database | SQLite | One file, reproducible fictional demo data |
| Frontend | Separate HTML templates + `style.css` + small `app.js` | Clean structure, no single-file shortcut |
| Auth | Session cookie + Werkzeug password hashes | Standard, explainable, no external service |
| Tests | Python `unittest` | No extra dependency to learn first |
| Later | Docker, CI, migrations | Week 3 engineering-credibility stage |

Run locally on port **5001** (macOS AirPlay commonly occupies 5000).

## Modules and build order (2–3 weeks)

1. **Foundation — DONE in this stage:** login, 5 roles, server-side permissions,
   CSRF protection, system audit log, audit page, profile/password.
2. **Customer truth:** Customer 360, explainable risk score, expected vs actual,
   transaction timeline/chart.
3. **KYC/KYB + EDD — DONE Day 4:** document checklist, UBO ownership,
   CDD/EDD path, periodic review, missing-information/RFI tracker.
4. **Screening lab:** fictional sanctions/PEP/adverse-media list, fuzzy match,
   DOB/nationality disambiguation, true/false disposition, rescreening.
5. **Detection depth:** 12 typologies, explainable score breakdown per alert.
6. **Investigation depth:** counterparty/network graph, evidence checklist,
   decision templates, RFI pause/resume SLA.
7. **QA + reporting:** four-eyes approval, QA scoring, fictional SAR/STR-style
   report builder, case-pack export.
8. **Rule studio + analytics:** configurable thresholds, versions, backtesting,
   false-positive/precision metrics, manager dashboard.
9. **Engineering credibility:** API ingestion simulation, more tests, Docker,
   CI, README, architecture diagram, hosted resettable demo.

## Role matrix (enforced on the server, not just hidden buttons)

| Capability | L1 Analyst | L2 Investigator | Senior/QA | Ops Manager | Auditor |
|---|---:|---:|---:|---:|---:|
| View dashboard/queue/customers/reports | ✓ | ✓ | ✓ | ✓ | ✓ |
| Assign to self, add notes | ✓ | ✓ | ✓ | — | — |
| Close/escalate with rationale | ✓ | ✓ | ✓ | — | — |
| Bulk assign | — | ✓ | ✓ | ✓ | — |
| Export CSV | — | — | ✓ | ✓ | ✓ |
| View audit trail | — | — | ✓ | ✓ | ✓ |
| Edit own display name/password | ✓ | ✓ | ✓ | ✓ | ✓ |
| Change own role | — | — | — | — | — |

Separation-of-duties examples to explain in an interview:
- The **manager** owns workload/SLA but cannot record a case decision.
- The **auditor** can see and export evidence but cannot change a case.
- Nobody can promote their own role from the profile page.
- A denied action returns **403** and is written to the system audit log.

## Fictional demo accounts

Click-to-fill on the login page. Public teaching credentials for this local
lab only — never reuse anywhere real.

| Username | Role | Demo password |
|---|---|---|
| `alex.morgan` | L1 Analyst | `Demo-L1-2026!` |
| `priya.shah` | L2 Investigator | `Demo-L2-2026!` |
| `sam.okafor` | Senior Analyst / QA | `Demo-QA-2026!` |
| `maria.garcia` | Operations Manager | `Demo-Mgr-2026!` |
| `james.wilson` | Auditor (read-only) | `Demo-Audit-2026!` |

## Data model

### Existing
- `customers` — fictional KYC profile, risk rating, PEP flag, expected income
- `transactions` — fictional credits/debits, counterparty, channel
- `alerts` — rule, severity, explainable score, status, owner, reason, evidence
- `case_notes` — investigation notes and decision rationale
- `audit_log` — case actions (assigned, note, closed, escalated)

### Added in this stage
- `users` — fictional staff accounts, role, password hash, active flag, last login
- `system_audit_log` — login, logout, failed login, permission denied,
  profile/password changes

### Planned
- `customer_kyc_profiles`, `kyc_documents`, `ubos`, `rfis` (Day 4)
- `watchlist_entries`, `screening_hits`
- `rules`, `rule_versions`, `backtest_runs`
- `cases`, `evidence_items`, `qa_reviews`, `sar_reports`
- `api_keys`, `ingestion_events`

## Page map

| Page | Purpose | Who |
|---|---|---|
| `/login` | Sign in with a fictional role account | Public |
| `/` | Operations dashboard, SLA strip, priority alerts | All roles |
| `/alerts` | Queue: search/filter/sort/saved views/pagination/bulk assign | All view; bulk by permission |
| `/alerts/<id>` | Investigation: KYC, why it fired, transactions, actions, notes, audit | All view; actions by permission |
| `/customers`, `/customers/<id>` | Customer directory and detail | All roles |
| `/reports` | Status/severity/rule reporting | All view; CSV by permission |
| `/search` | Global search: customers, alerts, counterparties | All roles |
| `/profile` | Own role, permissions, display name, password | Own account |
| `/audit` | Users, system log, case decision log | Senior/Manager/Auditor |
| `/kyc` | KYC/KYB queue: completeness, EDD, reviews, open RFIs | All view; write by permission |
| `/rfis` | RFI tracker: respond, close only after response | All view; write by permission |
| `/screening` | Potential hits, ad-hoc name check, re-run | All view; decide by permission |
| `/screening/hits/<id>` | Disambiguation and decision rationale | L1 clear/escalate; L2/Senior confirm |
| `/rules` | 12-typology rule library with live alert counts | All roles |
| `/network` | Counterparty graph + shared-customer connections | All roles |
| `/qa` | Senior QA queue: approve or return proposed decisions | Senior/Manager |
| `/sar` | Fictional SAR-style drafts, approval, case-pack export | L2/Senior write |
| `/rule-studio` | Threshold backtesting, shadow versions, activation | L2 run, Senior save |
| `/analytics` | SLA/ageing/workload/QA/rule performance | L2/Senior/Manager/Auditor |

Planned pages: `/sar`,
`/analytics`, `/api-docs`.

## Typologies (12)

Existing: structuring, rapid in/out, dormant reactivation, high-risk country,
name match. Planned: velocity vs expected activity, funnel account,
round/just-below-threshold, income mismatch, crypto off-ramp pattern,
marketplace abuse pattern, mule-network shared signals.

Every alert must show rule version, threshold, firing transactions, score
breakdown, expected vs actual, and a plain-English “why this fired”.

## Security basics in this stage

- Passwords hashed, never stored or logged in plain text
- Session cookie: HttpOnly, SameSite=Lax, 8-hour lifetime
- CSRF token required on every POST, including login
- Server-side permission decorator on every protected route/action
- Analyst identity taken from the session, never from a form field
- Safe post-login redirect (no open-redirect to external sites)
- Permission-denied and failed-login events audited

Later: rate limiting, secure headers, audit hash chain, API keys, Docker/CI.
