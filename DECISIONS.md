# DECISIONS — Tool Room Gauge & Cutting-Tool Manager

## Top summary

### What works
- Scan-first single-page UI with one always-focused input (code + Enter) and manual typing fallback.
- Code normalization resolves item ID/serial and badge in mixed formats (`G-001`, `g001`, `VC2231`, `mm 0412`, `B-0101`). Name lookup returns exact operator matches and requires selecting a badge before issue.
- PIN sign-in for keeper/supervisor/quality (Lakshmi/Ramesh/Devraj). Operators are badge-only (no operator login).
- Gauge issue hard-blocks expired calibration (G-001 blocked), inactive operators, unavailable/sent-for-calibration items, and reservation conflicts. Blocked attempts are recorded in the append-only movement log.
- Cutting-tool issue enforces stock check, records job/actor, and warns on low/at-min stock.
- Gauge return supports intact/damaged/sent-for-calibration. Cutting-tool return supports partial disposition split (good / worn-scrapped / consumed) and keeps remaining quantity outstanding.
- Tamper-proof audit: movements are append-only; undo creates a `REVERSAL` event referencing the original (reason + actor + timestamp). Original remains visible.
- Double-issue protection: SQLite transaction (`BEGIN IMMEDIATE`) + conditional atomic update (`status='available'` / stock check) + custody uniqueness; duplicate nonce window (10s) absorbs double Enter.
- Compliance dashboard: expired gauges, due-within-7-days, expired-while-out, issued-to-inactive/issued-after-exit anomalies, reservations, low stock, blocked attempts, still-out list.
- Impact trace for a gauge shows movement history and jobs touched (`/api/impact/:itemId` and UI “Impact” button).
- Local SQLite persistence (`data/toolroom.db`, WAL). Seed data loads only when DB is empty.

### What partly works
- Reservation handling blocks conflicting/next-shift reservations by default. Supervisor/keeper override is supported in API (`overrideReservation` + `overrideReason`) but not exposed as a UI button.
- “Forgotten badge / typed name” works via scan box name lookup, but only for name matches; no fuzzy operator search UI beyond matches list.
- Shift-end “back or explained” is represented by the Still Out / Anomalies dashboard table (no separate printable report/export).
- Auth is simple in-memory session token (adequate for LAN single-PC demo, not production auth).

### What I did not do
- Docker Compose file (optional; not included because not tested in this environment). Run steps use local Python.
- Full admin screens for users/items/reservations.
- Reservation create/edit UI (seeded reservations are visible).
- Automated test suite beyond manual smoke checks.
- MES/ERP integration; impact trace uses local movement history only.

## ADRs

### ADR-001 — Calibration boundary and expired-gauge policy
- **Decision:** Block gauge issue when `calibrated_until < today` (IST). Treat `calibrated_until` as valid through end of that IST day. On 2026-11-10, G-003 (2026-11-10) is valid but flagged DUE TODAY; G-001 (2026-11-08) is expired and blocked.
- **Alternatives:** Allow issue with warning/override; treat due date as expired at 00:00.
- **Why:** Devraj’s hard non-conformance requirement wins over Lakshmi’s convenience. End-of-day validity avoids blocking same-day legitimate use while still flagging due-today risk.
- **Revisit if:** Quality policy defines exact expiry timestamp or allows controlled supervisor override with documented risk acceptance.

### ADR-002 — Append-only audit and undo as reversal
- **Decision:** Never update/delete `movements`. Undo creates a new `REVERSAL` movement with `reversal_of_id`, reason, actor, timestamp and applies compensating state in the same transaction.
- **Alternatives:** Delete erroneous row; mark row edited.
- **Why:** Satisfies tamper-proof audit requirement and preserves evidence of both the mistake and correction.
- **Revisit if:** Regulators require cryptographic signing/hash chaining of audit records.

### ADR-003 — Concurrency control for double issue
- **Decision:** Use SQLite `BEGIN IMMEDIATE` transaction, conditional `UPDATE ... WHERE status='available'` for gauges, conditional stock decrement for tools, UNIQUE gauge custody, and a 10-second nonce guard.
- **Alternatives:** App-level in-memory lock only; optimistic UI-only disable.
- **Why:** Handles two tabs/double scanner trigger across requests; DB remains the source of truth even if UI is bypassed.
- **Revisit if:** Moving to multi-process DB server (then use DB-native locking/serializable isolation).

### ADR-004 — Reservation conflict behavior
- **Decision:** Block issue when reservation is active or starts within 24 hours for a different operator (conservative next-shift protection). Record blocked attempt. Allow keeper/supervisor override only via explicit API fields with reason (not exposed in UI).
- **Alternatives:** Warn only; hard block only during active window.
- **Why:** Balances Ramesh’s “reserve for first-piece” need against shift-window speed; conservative default prevents accidental takeover.
- **Revisit if:** Real operation needs same-day reassignment workflow with supervisor approval UI.

### ADR-005 — Stack pivot to Python stdlib
- **Decision:** Implement backend in Python 3 stdlib (`http.server` + `sqlite3`) with vanilla HTML/CSS/JS frontend.
- **Alternatives:** Node.js + Express + better-sqlite3 (recommended in prompt).
- **Why:** Node was available, but `better-sqlite3` native module crashed on this Windows machine during startup (`node src/server.js` exited `-1073741819`; `require('better-sqlite3')` also crashed). Python stdlib had working `sqlite3` and no native package install risk, keeping the solution runnable.
- **Revisit if:** Deploying into a Node-standard environment; porting back to Express is straightforward because API/UI contract is simple.

### ADR-006 — Handling historical anomalies (G-001, G-003)
- **Decision:** Do not rewrite seeded/history records. Surface anomalies in dashboard: G-001 as expired-while-out with impact trace; G-003 as issued-to-inactive and issued-after-exit.
- **Alternatives:** Auto-fix data (return G-003, clear G-001 issue).
- **Why:** Tamper-proof audit and real-world reconciliation require visible evidence; fixes must be explicit user actions.
- **Revisit if:** A supervised “reconciliation event” workflow is added (still append-only).

## Where the AI was wrong and how I caught it
1. **Picked Node + better-sqlite3 first, but it was not runnable here.** The native module crashed with an access violation on this Windows machine (`node src/server.js` exited `-1073741819`; `require('better-sqlite3')` also crashed). I caught it by running a minimal import test before building further and pivoted to Python stdlib + sqlite3, then re-verified with smoke tests.
2. **Missed a Python import (`parse_qs`) in the HTTP handler.** The first smoke test hit `NameError: name 'parse_qs' is not defined` when calling `/api/movements?limit=...`. I caught it from the server traceback, added the import, restarted, and reran the checks.
3. **Initial smoke script used shell heredoc syntax that PowerShell rejected.** I caught the PowerShell parser error immediately and rewrote the smoke check as a Python script file invoked by `python _smoke2.py`.
4. **Risk I actively guarded against (not a failure):** an undo implementation that deletes/edits rows would violate the brief. I designed undo as a compensating `REVERSAL` row and verified by test that the original movement still exists after undo.
