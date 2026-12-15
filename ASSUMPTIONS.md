# ASSUMPTIONS — Tool Room Gauge & Cutting-Tool Manager

These assumptions resolve gaps/conflicts in the brief. They are explicit so they can be challenged.

## A. Policy / conflict assumptions
1. **Expired-gauge conflict (Lakshmi vs Devraj):** Devraj wins. An expired or calibration-invalid gauge is a **hard non-conformance** and MUST NOT be issued. The system blocks issuance and logs a `BLOCKED_ISSUE` event. No manual override in this 90-minute slice.
2. **Calibration boundary:** `calibrated_until` means the gauge is valid through the **end of that calendar day in IST** (23:59:59.999+05:30). Rationale: "due today" should not block same-day work unless explicitly expired. Therefore on today=2026-11-10 (IST): G-003 (`2026-11-10`) is **valid/issuable today** but flagged **DUE TODAY**; G-001 (`2026-11-08`) is expired; G-004 (`2026-11-11`) is due in 1 day.
3. **Due-for-calibration window:** "within 7 days" means calibrated_until is within [today, today+7 days] inclusive (IST), i.e. due today through 2026-11-17.
4. **Expired-while-out:** A gauge that was valid at issue but later passed calibration due date remains physically out but becomes an `EXPIRED_WHILE_OUT` compliance anomaly. It is not auto-returned; it must be returned/reconciled. All jobs it touched are shown in impact trace.
5. **Issued to inactive operator / after exit:** Existing history is never rewritten. G-003 (issued 2026-11-04 to Karthik who left 2026-10-10) is surfaced as both `ISSUED_AFTER_OPERATOR_EXIT` and `CURRENTLY_HELD_BY_INACTIVE_OPERATOR`. Reconciliation happens by normal return/check-in.
6. **Reservation rule:** A reservation blocks issue to a different operator when "now" is within the reservation window, or when issuing would conflict with a same-day/next-shift reservation starting before expected return (conservative). For this slice, G-002 reservation (2026-11-11 06:00-14:00 IST) is shown as upcoming reservation; issue is blocked by default with a warning requiring supervisor/keeper override reason. G-004 has conflicting reservation for B-0102 while currently issued to B-0101 — dashboard flags conflict.
7. **Undo:** Undo does not delete or edit audit rows. It creates a compensating `REVERSAL` event referencing the original movement. Reversing an issue returns the gauge/stock to prior available state; reversing a return re-applies the issue state. A reversal cannot itself be silently removed; reversing a reversal is disallowed in slice (must perform a new correct action).
8. **Authority:** Keeper, Supervisor, and Quality can sign in by PIN and operate the window (backup user requirement). Operators never sign in; they are identified by scanned badge. High-risk actions (reservation override / undo) require a signed-in staff actor.

## B. Data / identity assumptions
9. **Scanner normalization:** Input is trimmed, uppercased; spaces/dashes removed for matching key. Item resolves by item ID or serial. Badge resolves by badge ID. Name lookup is case-insensitive contains match over active+inactive operators but issue requires an exact selected operator (inactive operator still blocked from new issue).
10. **Faded label / forgotten badge:** The single scan box accepts typed code or name. If a name matches multiple operators, user must pick one. If badge forgotten and no unambiguous match, issue is blocked (cannot rely on memory).
11. **Sample seed:** The provided inventory/people/jobs/history/reservations are seeded exactly on first DB creation. T-104 "1 issued & returned by B-0102" is represented as historical issue+return movements (net 0 out) consistent with current stock 3.
12. **G-001 has no job:** allowed; displayed as "job not recorded" anomaly for impact trace.
13. **Statuses:** Gauge statuses used: `available`, `issued`, `sent_for_calibration`, `damaged`. Cutting tools are quantity-tracked (`stock_qty`) with custody rows for open issues.

## C. Operational assumptions
14. **Single PC / LAN:** Server runs on tool-room PC; other PCs access via browser on LAN IP:port. No internet dependency.
15. **Power cut recovery:** SQLite WAL + transactional writes; on restart app reopens DB and serves existing data. Docker (optional) uses `restart: unless-stopped`.
16. **"Today" fixed:** For acceptance/demo consistency, compliance calculations use fixed business date 2026-11-10 IST. Real event timestamps are recorded at action time.
17. **Shift-end "back or explained":** Dashboard shows all items currently out with operator, since-when, job, and anomaly flags; this is the "explained" list.
18. **No destructive admin:** No UI/API to delete movements or rewrite seeded history.

## D. Simplifications (time-boxed)
19. Session auth is a simple PIN-based server session/token (not production-grade auth). Acceptable for LAN single-PC demo.
20. No barcode hardware integration beyond keyboard-wedge simulation (same as scan box + Enter).
21. Reservation override is recorded but the default policy is block; UI may expose override only for supervisor/keeper.
22. Impact trace is based on recorded movements/jobs in this system, not external MES/ERP.
