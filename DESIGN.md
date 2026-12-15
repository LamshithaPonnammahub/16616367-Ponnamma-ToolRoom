# DESIGN — Tool Room Gauge & Cutting-Tool Manager

This is the design I used to build the vertical slice. The goal was not to cover every tool-room feature; it was to make the important ones work end to end without slowing down the person at the window.

## 1. Scope and shape of the slice

The app is a LAN-only, single-PC web tool for Unit-2. One PC hosts it; supervisors and quality open it in a browser on the same network. A USB keyboard-wedge scanner is treated exactly like typing plus Enter.

The slice covers:

- scan-first issue and return,
- gauge and cutting-tool rules,
- role sign-in by PIN,
- append-only audit with reversal-based undo,
- reservations and conflict checks,
- compliance dashboard and impact trace,
- SQLite persistence and restart recovery,
- hash-chained audit records with verification and export.

Left out on purpose: full user/item admin, SSO, label printing, photo capture, multi-site sync and external MES integration. Those can come later without changing the core model.

## 2. Architecture

I started with Node and Express, but the native SQLite driver crashed on this Windows machine. The working implementation uses Python's standard library only:

```text
Browser on LAN
  -> Python http.server (ThreadingHTTPServer)
  -> JSON API in src/server.py
  -> validation / policy helpers in src/util.py
  -> SQLite in data/toolroom.db
  -> vanilla HTML/CSS/JS in public/
```

There is no package install step and no cloud call. The server binds to `0.0.0.0:3000` by default. The business date is fixed to `2026-11-10` IST so the sample anomalies stay reproducible; real event times still use the machine clock.

## 3. Data model

- `users` — staff with PINs and operators with badges. Operators have `active` and `left_at`.
- `items` — gauges and counted cutting tools, with serial, calibration date, stock, minimum and status.
- `jobs` — job ID, machine and part number.
- `reservations` — item, operator, job, from/to window and status.
- `movements` — the append-only audit log. Every attempt, applied or blocked, gets a row.
- `gauge_custody` — current serialized gauge issue, unique per item.
- `tool_custody` — counted quantities outstanding per item, operator and job.
- `action_nonces` — short-lived nonce window for duplicate scanner triggers.

`movements` is the source of truth. The custody tables are fast transactional projections used for atomic guards and quick "what is out" queries. They are never hand-edited.

For audit integrity, each movement stores `prev_hash` and `entry_hash`. The hash covers the event fields plus the previous hash, so changing an old row breaks the chain. Verification walks the table and reports any mismatch.

## 4. Main flows

### Scan normalization

The scan box accepts mixed formats. Codes are trimmed, uppercased and matched with spaces/dashes ignored. `G-001`, `g001` and `G001` all resolve to the same gauge. `VC2231`, `vc-2231`, `MM 0412` and `mm0412` resolve through serial matching. Badges and job IDs work the same way. Typed names return exact matches; the operator must pick the badge before an issue is allowed.

### Gauge issue

A gauge can be issued only when it is available, its calibration is valid, the operator is active, and no reservation blocks the window. Expired calibration is a hard block with no override. `sent_for_calibration` and damaged gauges are also blocked. The actor, operator, job and time are written with the movement.

### Gauge return

Returns record `intact`, `damaged` or `sent for calibration`, plus notes and optional job. The custody projection is cleared in the same transaction as the movement insert.

### Cutting-tool issue and return

Tools are counted, not serialized. Issue checks available stock, decrements it atomically, and warns at or below the minimum. Return splits the quantity into good, worn/scrapped and consumed. Good stock goes back; worn and consumed do not. Anything not returned stays outstanding under the operator/job custody row.

### Reservations

Reservations can be created and cancelled from the dashboard. A reservation for a different operator blocks issue while active and for 24 hours before it starts. This is conservative on purpose: Ramesh's first-piece gauge should not disappear. Keeper and supervisor can override through the API with a reason, but the normal UI path is create/cancel, not override.

### Undo

Undo never edits or deletes the original row. It appends a `REVERSAL` row with `reversal_of_id`, reason, actor and timestamp, and applies the compensating state change in the same transaction. A reversal cannot itself be reversed.

## 5. Conflict decisions

- **Lakshmi vs Devraj:** Devraj wins. An expired gauge is never issued. The blocked attempt is logged.
- **Calibration boundary:** `calibrated_until` is valid through the end of that IST day. On 2026-11-10, G-003 is due today but valid; G-001 is expired.
- **Expired while out:** G-001's history stays untouched. The dashboard flags it and the impact trace shows the jobs/history it touched.
- **Inactive or after-exit holder:** G-003 history stays untouched. The dashboard flags inactive holder and issue-after-exit anomalies.
- **Reservation conflict:** blocked by default, with the reservation details shown to the user.
- **Forgotten badge or faded label:** typed codes and names are supported; ambiguity is resolved by picking the exact badge.

## 6. Concurrency

Two tabs or a double scanner trigger must not create two active issues. Issue and return handlers use `BEGIN IMMEDIATE`, then conditional updates:

- gauge: `UPDATE items SET status='issued' WHERE id=? AND status='available'`, plus a unique custody row;
- tool: `UPDATE items SET stock_qty=stock_qty-? WHERE id=? AND stock_qty>=?`.

If the conditional update changes zero rows, the second request gets a conflict response and no movement is applied. A 10-second nonce guard absorbs a duplicate Enter before it reaches the deeper check.

## 7. API surface

- `POST /api/login`, `POST /api/logout`, `GET /api/me`
- `POST /api/scan`
- `POST /api/gauges/issue`, `POST /api/gauges/return`
- `POST /api/tools/issue`, `POST /api/tools/return`
- `POST /api/movements/:id/undo`
- `POST /api/reservations`, `POST /api/reservations/:id/cancel`
- `GET /api/items`, `GET /api/operators`, `GET /api/jobs`, `GET /api/reservations`
- `GET /api/dashboard`, `GET /api/movements`, `GET /api/impact/:itemId`
- `GET /api/audit/verify`, `GET /api/audit.csv`, `GET /api/stillout.csv`
- `GET /api/health`

## 8. UI

Single page, scan-first. The big input stays focused except when the user is filling a specific form. Status colours are simple: red for hard problems, amber for warnings, green for OK.

The lower half of the page is the compliance console: alert cards, calibration and still-out tables, reservation management, low stock, inventory, and the audit trail with undo, chain verification and exports.

## 9. Persistence and restart

SQLite WAL mode is used with transactional writes. The file survives restarts and power cuts. Seed data loads only when the items table is empty, so normal restarts keep the current state. Docker was optional and is not used here; the Windows run steps are in `README.md`.

## 10. Acceptance mapping

| Check | How it is satisfied |
|---|---|
| Expired G-001 cannot be issued | calibration hard block plus `BLOCKED_ISSUE` audit row |
| G-003 boundary | valid through end of 2026-11-10 IST, flagged due today |
| G-002 no double issue | `BEGIN IMMEDIATE`, conditional status update, unique custody, nonce |
| Undo reversal, original remains | append-only movements with `reversal_of_id` |
| G-001 expired-while-out/impact | dashboard anomaly and `/api/impact/:itemId` |
| G-003 inactive/after-exit anomaly | dashboard flags from custody and seeded history |
| Scan accepts `G-001`, `g001`, `VC2231`, `mm 0412` | normalization and serial lookup |
| Cutting-tool partial return | good / worn-scrapped / consumed split with outstanding balance |
| Persists across restart | SQLite file in `data/` |
| Tamper evidence | hash chain, verify endpoint, CSV export |
| Shift-end explanation | still-out table and CSV export |
