# ASSUMPTIONS — Tool Room Gauge & Cutting-Tool Manager

The brief leaves a few gaps. These are the calls I made so the app behaves consistently. They are written down so they can be challenged rather than discovered by accident.

## Policy calls

1. **Expired gauge versus convenience.** Devraj wins. If calibration is not valid, the gauge cannot be issued. Lakshmi gets a clear message and the attempt is logged as blocked. There is no UI override in this slice.

2. **What `calibrated_until` means.** I treat the date as valid through the end of that calendar day in IST. With today fixed to 2026-11-10, G-003 (2026-11-10) is valid today and flagged DUE TODAY. G-001 (2026-11-08) is expired. G-004 (2026-11-11) is due in one day. This avoids blocking same-day legitimate work while still surfacing the risk.

3. **Due-within-7-days.** This includes today through 2026-11-17 inclusive. "Due today" is shown separately so it does not get lost in the count.

4. **Expired while out.** G-001 was issued before it expired. I do not rewrite that history. The dashboard flags it as expired-while-out, and the impact trace shows the jobs and movements involved. Returning it is a normal explicit action.

5. **Inactive or after-exit holder.** G-003 was issued to Karthik after he left. I keep the movement and custody data as evidence, then surface both anomalies on the dashboard. Reconciliation happens through a normal return or an explicit correction later, never a silent edit.

6. **Reservations.** A reservation for someone else blocks the issue while active and during the 24 hours before it starts. This is stricter than "warn only" because a promised first-piece gauge should not be taken by mistake. Keeper and supervisor can override through the API with a reason; the UI supports create and cancel instead.

7. **Undo.** Undo is a compensating event, not an edit. The original movement stays visible. The reversal carries the reason, actor and timestamp. Reversing a reversal is not allowed in this slice.

8. **Who can operate the window.** Lakshmi, Ramesh and Devraj sign in with PINs. Operators never log in; the badge is their identity. This covers Ramesh's backup-user requirement.

## Data and identity calls

9. **Scanner input.** Codes are trimmed, uppercased and compared without spaces or dashes. Item IDs and serials both resolve. Badges and job IDs resolve through the same box.

10. **Faded labels and forgotten badges.** Typed names are searched case-insensitively. If a name matches, the user must pick the exact badge. Inactive operators can be found but cannot receive new issues. If nothing matches, the issue cannot proceed.

11. **Seed data.** The sample inventory, people, jobs, history and reservations are loaded on first run only. `stock_qty` means on-hand stock in the cupboard; quantities in `tool_custody` are separate and shown as outstanding. That is why T-101 can show stock 12 with 2 still out.

12. **G-001 has no job.** That is allowed and shown as a gap in the still-out/impact view.

13. **Statuses.** Gauges use `available`, `issued`, `sent_for_calibration` and `damaged`. Cutting tools use quantity with a minimum threshold.

## Operational calls

14. **Single PC, LAN access.** The host binds all interfaces on port 3000. Other LAN PCs use the host IP. No internet is needed.

15. **Power cuts.** SQLite WAL plus transactions keep writes consistent. Docker was optional; I did not use it, so there is no `docker-compose.yml` to maintain.

16. **Business date.** Compliance uses the fixed date 2026-11-10 IST. Actual user actions get real timestamps. This split keeps the demo repeatable without pretending the sample events happened today.

17. **Shift end.** "Back or explained" is the still-out table with operator, job, issue time and anomaly flags. I added a CSV download so it can be handed off or printed.

18. **No destructive admin.** There is no route to delete movements or rewrite seeded history.

## Simplifications

19. PIN sessions are in-memory tokens. They are fine for this LAN demo and are not a production identity system.

20. The scanner is a keyboard-wedge simulation: one input box plus Enter. No serial-port integration is attempted.

21. Audit tamper evidence is a SHA-256 hash chain over movement rows. It detects accidental or deliberate edits to stored rows; it is not a signed external notary service.

22. No API key is required or used anywhere. Adding one would imply a cloud or AI dependency that the brief forbids.

23. Reservation create/cancel is in the UI, but editing an existing window is not. Cancel and create again instead.

24. Impact trace uses local audit data only. There is no MES or ERP lookup.
