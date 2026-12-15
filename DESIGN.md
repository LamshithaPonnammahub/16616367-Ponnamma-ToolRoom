# DESIGN — Tool Room Gauge & Cutting-Tool Manager

## 1. Goal and vertical slice (90-minute scope)
A LAN-only, single-PC web app for Unit-2 tool crib that makes the shift window fast and auditable.
**Slice delivered:** scan-first issue/return for serialized gauges and counted cutting tools, hard calibration compliance, append-only audit with reversal-based undo, reservation/conflict visibility, compliance/anomaly dashboard, SQLite persistence, and concurrency-safe issue.

Out of scope (documented, not built): full user admin UI, SSO, label printing, multi-site sync, photo capture, rich reporting exports.

## 2. Architecture
- **Runtime:** Node.js + Express (single process) serving API + static vanilla HTML/JS UI.
- **DB:** SQLite (`data/toolroom.db`, WAL mode) for local persistence and restart/power-cut recovery.
- **Network:** binds `0.0.0.0` on LAN port (default 3000). No cloud services, no runtime AI calls.
- **Time model:** business "today" is fixed to `2026-11-10` (IST) for deterministic evaluation; timestamps for events use real system time in ISO-8601 with offset when recorded (seeded history keeps given +05:30 timestamps).

```
Browser (keeper/supervisor/quality PC)
  -> Express static UI (scan-first single page)
  -> /api/* JSON endpoints
      -> service layer (validation, policy, normalization)
      -> SQLite (transactions, constraints)
```

## 3. Data model
- `users(id, name, role, pin, active, left_at)` — keeper/supervisor/quality have PIN; operators have badge id, no login, `active/left_at`.
- `items(id, description, type[gauge|cutting_tool], serial, calibrated_until, stock_qty, min_qty, status[available|issued|sent_for_calibration|damaged|retired])`.
- `jobs(id, machine, part_no)`.
- `reservations(id, item_id, operator_id, job_id, from_ts, to_ts, status)`.
- `movements(id PK autoincrement, event_type, item_id, operator_id, actor_user_id, qty, job_id, condition, notes, occurred_at, related_movement_id, reversal_of_id, result, payload_json)` — **append-only audit log**.
- `gauge_custody(item_id UNIQUE, operator_id, job_id, issued_at, movement_id)` — current open gauge issue (derived helper table for atomicity).
- `tool_custody(item_id, operator_id, job_id, qty_out, PRIMARY KEY(item_id,operator_id,job_id))` — open cutting-tool quantities.

`movements` is the source of truth for audit. Custody tables are transactional projections for fast "what is out now" queries and atomic guards; they are never hand-edited, only updated by issue/return/reversal transactions.

## 4. Key workflows / state
### Scan normalization
`normalize(code)`: trim, uppercase, collapse spaces, remove non-alphanumerics for matching key. Resolve by exact item ID, serial, operator badge, or known name (case-insensitive). Examples: `G-001`, `g001`, `g 001`, `VC2231`, `vc-2231`, `MM 0412`, `mm0412`, `B-0102`.

### Gauge state machine
`available -> issued` (issue) -> `available|damaged|sent_for_calibration` (return). 
`available -> sent_for_calibration` (send out). `sent_for_calibration -> available` (calibrated/returned).
Rules: cannot issue unless status is available AND calibration valid AND operator active AND no blocking reservation conflict. Expired calibration is a hard block.

### Cutting tool flow
Counted stock, not serialized custody. Issue: `stock_qty -= qty` (must remain >=0). Return records disposition split: `good` returns to stock (`stock_qty += good`), `worn_scrapped` removed, `consumed` removed, `still_out` remains outstanding. Partial returns allowed.

## 5. Conflict resolutions (explicit)
- **Lakshmi vs Devraj (1-day-late gauge):** Devraj wins. Expired/not-valid calibration = **HARD BLOCK** on issue. UI shows clear reason and records a `BLOCKED_ISSUE` audit event (actor, operator, item, reason `CALIBRATION_EXPIRED`). No override path in this slice.
- **Calibration boundary:** `calibrated_until` is valid through **end of that IST calendar day** (`23:59:59.999+05:30`). On today=2026-11-10: G-003 (`2026-11-10`) is **valid today, due today**; G-001 (`2026-11-08`) is expired; G-004 (`2026-11-11`) is due in 1 day. (Documented assumption.)
- **Valid when issued, expired while out (G-001):** historical issue remains immutable. Dashboard flags `EXPIRED_WHILE_OUT` and shows impact trace: all jobs/operators/time windows touched by that gauge from movements.
- **Issued to inactive operator / after exit (G-003/Karthik):** history remains immutable. Dashboard flags `ISSUED_TO_INACTIVE_OPERATOR` and `ISSUED_AFTER_EXIT` (issue time after `left_at`). Requires reconciliation (return/acknowledge) via normal return flow; no history rewrite.
- **Reservation conflict (G-002/G-004):** issuing a reserved gauge is **blocked** when reservation is active/upcoming-for-next-shift and held for a different operator/job window; shown with reservation details. Supervisor/keeper may proceed only by creating an explicit `RESERVATION_OVERRIDE` event with reason (role-gated) — default is block.
- **Undo vs tamper-proof audit:** no update/delete of movement rows. Undo creates a new `REVERSAL` movement with `reversal_of_id`, reason, actor, timestamp; the original remains visible with status "reversed". The reversal applies compensating state change in same DB transaction.
- **Forgotten badge / faded label:** manual typed entry in same scan box; name lookup returns active matches and requires selecting exact badge before issue (no ambiguous name-based issue). If not found, blocked with message.

## 6. Concurrency / double-issue prevention
- SQLite transaction (`BEGIN IMMEDIATE`) for issue/return/undo.
- Gauge issue uses atomic guard: `UPDATE items SET status='issued' WHERE id=? AND type='gauge' AND status='available'` and checks `changes()==1`; insert custody row with UNIQUE(item_id); insert movement. Any concurrent/double-trigger attempt fails (0 rows / constraint) and returns a conflict error.
- Cutting tool issue uses atomic stock guard: `UPDATE items SET stock_qty = stock_qty - ? WHERE id=? AND type='cutting_tool' AND stock_qty >= ?` and checks `changes()==1`.
- UI disables submit while request in flight; server also rejects duplicate reversal (cannot reverse an already-reversed movement).
- Idempotency aid: client sends an action nonce; server stores recent nonce for 10s to absorb double Enter.

## 7. API surface (minimal)
- `POST /api/login` {pin} -> role session (simple signed cookie / in-memory token for LAN slice).
- `POST /api/scan` {code} -> resolves entity (item/operator/job) + normalized code.
- `POST /api/gauges/issue` {itemId, operatorBadge, jobId?, actorPin/actorId, nonce}
- `POST /api/gauges/return` {itemId, condition, notes, jobId?, actor}
- `POST /api/tools/issue` {itemId, operatorBadge, qty, jobId?, actor, nonce}
- `POST /api/tools/return` {itemId, operatorBadge, qtyGood, qtyWornScrapped, qtyConsumed, jobId?, actor}
- `POST /api/movements/:id/undo` {reason, actor} -> creates reversal.
- `GET /api/dashboard` -> alerts (expired, due-within-7, expired-while-out, inactive-operator, reservations, low-stock, blocked attempts, items still out).
- `GET /api/items`, `GET /api/movements`, `GET /api/impact/:itemId` (jobs/history touched).

## 8. UI
Single page, fast scan-first:
- top: always-focused scan/input box + mode/context indicator (current operator, current item, action).
- middle: action panel (Issue / Return / Undo last) with minimal required fields.
- bottom: dashboard tables (alerts, still out, recent audit). 
Large readable status colors (red expired/blocked, amber due-soon/reserved, green available). Works in browser over LAN.

## 9. Persistence / restart
- SQLite DB file on disk; schema created/migrated on startup; seeded only when empty.
- Docker optional: `docker-compose.yml` mounts `./data` volume, `restart: unless-stopped`.
- Non-Docker Windows run documented in README (`npm install`, `npm start`).

## 10. Acceptance mapping
| Check | How satisfied |
|---|---|
| Expired gauge (G-001) cannot be issued | calibration hard-block + BLOCKED_ISSUE audit |
| G-003 due today boundary | valid through end of IST day => issuable today, flagged due-today |
| G-002 no double issue | BEGIN IMMEDIATE + conditional status update + UNIQUE custody |
| Undo reversal, original remains | append-only movements, reversal_of_id |
| G-001 expired-while-out/impact | dashboard anomaly + /api/impact trace |
| G-003 inactive-operator anomaly | issued-after-exit/inactive-holder flags |
| Scanner accepts G-001,g001,VC2231,mm 0412 | normalize() + serial/ID lookup |
| Cutting tool partial return split | good/worn/consumed/still-out quantities |
| Persists across restart | SQLite file + restart policy |
