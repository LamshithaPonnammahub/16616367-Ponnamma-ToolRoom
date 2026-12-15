# DECISIONS — Tool Room Gauge & Cutting-Tool Manager

This file is the honest record of what shipped, where I bent the brief, and what I changed my mind about.

## Top summary

### What works

- The scan box accepts item IDs, serials, badges, jobs and typed names in mixed formats. `G-001`, `g001`, `VC2231` and `mm 0412` all resolve.
- Staff sign in with PINs; operators stay badge-only. Ramesh and Devraj can run the window when Lakshmi is away.
- Gauge issue blocks expired calibration, inactive operators, unavailable items and reservation conflicts. Blocked tries are written to the audit log.
- Cutting-tool issue checks stock and warns at the minimum. Returns split into good, worn/scrapped and consumed, with the rest still outstanding.
- Undo appends a reversal event; the original row is never touched.
- Two quick submits or two tabs cannot double-issue the same gauge. The check lives in the database transaction, not just the UI.
- The dashboard shows expired, due-soon, expired-while-out, inactive-holder, after-exit, reservations, low stock, blocked attempts and still-out items.
- Impact trace shows every movement and job a gauge touched.
- Audit rows are hash-chained. The UI can verify the chain and export the full log as CSV.
- Reservations can be created and cancelled from the dashboard; conflicts are blocked by default.
- Shift-end still-out data can be downloaded as CSV.
- SQLite persistence survives restarts.

### What partly works

- Reservation override exists in the API for keeper/supervisor with a reason, but there is no dedicated UI button. Normal UI flow is create/cancel.
- Name lookup is exact/substring matching only. There is no fuzzy search screen.
- The still-out CSV is a practical hand-off, not a polished formal report.
- PIN sessions are in-memory tokens. Good enough for a LAN demo, not a production auth system.

### What I did not do

- No Docker Compose file. Docker was optional and the tested path is local Python.
- No admin screens for users, items or job creation.
- No editing of an existing reservation window. Cancel and create again.
- No automated test suite. I used manual API smoke checks and repeatable scripts during development.
- No MES or ERP integration. Impact trace is local audit data only.
- No API key, cloud service or runtime AI call, because the brief forbids them.

## ADRs

### ADR-001 — Calibration boundary and expired gauges

- **Decision:** Block issue when `calibrated_until < today` in IST. Treat the due date as valid through the end of that day. On 2026-11-10, G-003 is valid and due today; G-001 is expired and blocked.
- **Alternatives:** Let Lakshmi override after visual inspection; treat the due date as expired from 00:00.
- **Why:** Devraj's non-conformance rule wins. End-of-day validity avoids blocking legitimate same-day work but still flags the risk.
- **Revisit if:** Quality defines a precise expiry time or approves a controlled, audited override path.

### ADR-002 — Append-only audit and undo

- **Decision:** Never update or delete movement rows. Undo appends a `REVERSAL` row with `reversal_of_id`, reason, actor and timestamp, and applies the compensating state change in the same transaction.
- **Alternatives:** Delete the mistaken row; add an "edited" flag to it.
- **Why:** Auditors need evidence of both the mistake and the correction. Silent edits destroy that evidence.
- **Revisit if:** A regulator requires external signing or notarised timestamps. The local hash chain is a first layer, not a notary.

### ADR-003 — Concurrency and double issue

- **Decision:** Use `BEGIN IMMEDIATE`, conditional status/stock updates, unique gauge custody and a 10-second nonce guard.
- **Alternatives:** UI-only disable; in-memory lock without database checks.
- **Why:** A second tab or double scanner trigger must fail even if it bypasses the UI. SQLite remains the source of truth.
- **Revisit if:** The app moves to a multi-process database server with different isolation semantics.

### ADR-004 — Reservation behaviour

- **Decision:** Block issue when a reservation for another operator is active or starts within 24 hours. Allow keeper/supervisor override through the API with a required reason. Show create/cancel in the UI.
- **Alternatives:** Warn only; block only during the exact active window.
- **Why:** Ramesh's reserved first-piece gauge should not be taken by someone else. The conservative window is cheap compared with a missed inspection.
- **Revisit if:** Real shifts need same-day reassignment with an approval screen.

### ADR-005 — Stack pivot to Python standard library

- **Decision:** Build the working app on Python 3 stdlib (`http.server` + `sqlite3`) with plain HTML/CSS/JS.
- **Alternatives:** Node.js + Express + `better-sqlite3`, as recommended in the brief.
- **Why:** Node was available, but the native SQLite module crashed on this Windows machine. Python had a working `sqlite3` module and no install risk, so the app actually runs.
- **Revisit if:** Deploying into a Node-standard environment. The API and UI contract is small enough to port back.

### ADR-006 — Historical anomalies stay visible

- **Decision:** Do not repair seeded history automatically. Surface G-001 as expired-while-out and G-003 as inactive/after-exit with an impact trace.
- **Alternatives:** Auto-return the gauges or clear the old custody rows.
- **Why:** Tamper-proof audit means evidence comes first. Fixes must be explicit user actions.
- **Revisit if:** A supervised reconciliation workflow is added, still using append-only events.

### ADR-007 — Audit hash chain and exports

- **Decision:** Add `prev_hash` and `entry_hash` to each movement, verify the chain on request, and export audit and still-out data as CSV.
- **Alternatives:** Treat the append-only table alone as enough; keep reports inside the UI only.
- **Why:** Append-only prevents casual edits, but a hash chain makes tampering visible. CSV gives quality and supervision something they can keep outside the browser.
- **Revisit if:** Rows need digital signatures or the audit store moves to an external append-only service.

### ADR-008 — No API key anywhere

- **Decision:** Do not add an API key, `.env` secret or AI service credential to the repo or UI.
- **Alternatives:** Add a generic "AI insights" feature backed by an external API key.
- **Why:** The brief requires LAN-only operation with no cloud or runtime AI calls. A key would be unused and would weaken the compliance story.
- **Revisit if:** The product owner changes the brief and explicitly approves an external service with a documented data policy.

## Where the AI was wrong and how I caught it

1. **I chose Node + `better-sqlite3` first and it was not runnable here.** The native module crashed with an access violation on this Windows machine. I caught it with a minimal `require` test before building further, then moved to Python stdlib and re-ran the smoke checks.

2. **I missed the `parse_qs` import in the HTTP handler.** The first movements-list test raised `NameError: name 'parse_qs' is not defined`. I caught it from the server traceback, added the import, restarted and verified the endpoint again.

3. **I used shell heredoc syntax in PowerShell.** PowerShell rejected it with parser errors. I caught it immediately, switched to writing script files with the file tool, and ran them with `python`.

4. **I left stale design text after the stack pivot.** `DESIGN.md` still described Node/Express for a while. I caught it during the final documentation audit and rewrote it to describe the Python implementation that actually runs.

5. **The rebase conflict fix left a stray conflict marker in `README.md`.** The file ended with `>>>>>>> 80be31f`. I caught it by reading the whole file before finalising and replaced it with a clean README.

6. **My reservation smoke test used the inactive operator B-0103.** The API correctly refused it with "Reservation requires an active operator/badge". I caught that from the test output and reran with active badge B-0101, which also confirmed the conflict block and cancellation path.

7. **Risk I guarded against rather than got wrong:** undo could easily have been implemented as a row edit or delete. I designed it as a compensating reversal row and verified that the original movement still appears after undo.

## Before submission

The brief asks for a short typed reflection in the candidate's own words. I have not written that section here on purpose; it needs to be your own summary of what worked, what did not, and what you would improve.
