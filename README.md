# Tool Room Gauge & Cutting-Tool Manager

A small, fast tool-crib app for Unit-2. It runs on one Windows PC, is reachable from other PCs on the same LAN, and keeps everything in a local SQLite file. There is no cloud dependency and no AI call at runtime.

I kept the workflow deliberately scan-first: the operator badge and the item are resolved with one focused box and **Enter**. The compliance rules then run quietly in the background so Lakshmi can keep moving, while Devraj still gets the hard stops and evidence he needs.

## What you get in this slice

- Scan-first issue and return for serialized gauges and counted cutting tools.
- PIN sign-in for Lakshmi, Ramesh and Devraj; operators use badges only.
- Expired calibration is a hard block. No override, no exceptions.
- Due-today and due-within-7-days warnings.
- Append-only audit log with compensating reversal for undo.
- Hash-chained audit records, a one-click chain check, and CSV export.
- Reservation create/cancel from the UI, plus conflict blocking on issue.
- Shift-end "still out" table with a CSV download.
- Impact trace showing the jobs and movements touched by a gauge.
- Double-issue protection backed by SQLite transactions.
- Local persistence that survives a restart or power cut.

## Before you start

You need:

- Windows 10 or 11
- Python 3.10 or newer (tested on 3.13)

No `pip install` step is needed. Everything uses the Python standard library.

### API keys — read this part

**There is no place to add an API key in this application.** Do not create one, do not paste one into the UI, and do not add a `.env` file. The brief says LAN-only with no cloud or runtime AI calls, so an API key would be unused and would break the compliance story.

The only secrets here are the three staff PINs listed below. GitHub pushing uses your own Git/GitHub login; that token belongs in your Git credential manager, never in this repo.

## Run it on Windows

Open PowerShell in the project folder and run:

```powershell
python src/server.py
```

Then open this on the tool-room PC:

```text
http://localhost:3000
```

From another PC on the same LAN:

```text
http://<TOOL-ROOM-PC-IP>:3000
```

The server listens on `0.0.0.0:3000`. To use another port:

```powershell
$env:PORT=8080
python src/server.py
```

Press `Ctrl+C` in the PowerShell window to stop it.

## Data and reset

The database lives at:

```text
data/toolroom.db
```

It is created on first run and seeded only when empty. To return to a clean demo state, stop the server first, then run:

```powershell
Remove-Item data\toolroom.db*
python src/server.py
```

The business date is fixed to **2026-11-10 IST** for the assessment. Real event timestamps are recorded when you click, but compliance checks use that fixed date.

## Sign in

Use the PIN box at the top right:

| Person | Role | PIN |
|---|---|---|
| Lakshmi | Keeper | `1111` |
| Ramesh | Supervisor | `3333` |
| Devraj | Quality | `4444` |

Operators never sign in. They are identified by badge.

## Simulate the scanner

A USB keyboard-wedge scanner just types characters and presses Enter, so the big box at the top behaves the same way.

1. Make sure the scan box is focused. It is focused automatically on load.
2. Type or scan the code.
3. Press **Enter**.

These all resolve correctly:

- Item IDs: `G-001`, `g001`, `G001`
- Old serial labels: `VC2231`, `vc-2231`, `MM 0412`, `mm0412`
- Badges: `B-0101`, `b0101`
- Jobs: `J-5501`
- Names: `Ravi`, `Meena`, `Karthik`

Name matches show up as buttons. Pick the exact badge before issuing. Inactive operators can be found, but they are blocked from new issues.

## Everyday flows

### Issue a gauge

1. Scan the operator badge, for example `B-0101`.
2. Scan the gauge ID or serial, for example `G-002` or `mm 0412`.
3. Add a job if you have one, for example `J-5503`.
4. Click **Issue**.

`G-001` will be refused because its calibration expired on 2026-11-08. The refusal is written to the audit log as a blocked attempt. `G-003` is due today but still valid today, so it can be issued and is flagged in the dashboard.

### Issue a cutting tool

1. Scan the operator badge.
2. Scan or type the tool ID, for example `T-101`.
3. Enter the quantity.
4. Add a job if needed.
5. Click **Issue**.

Stock is checked before the issue is committed. If stock is at or below the minimum, the message warns you.

### Return a gauge

1. Scan the gauge.
2. Pick `intact`, `damaged`, or `sent for calibration`.
3. Add notes and a job if useful.
4. Click **Return Gauge**.

### Return a cutting tool

1. Scan the operator badge and the tool.
2. Fill in the returned good, worn/scrapped, and consumed quantities.
3. Click **Return Cutting Tool**.

Partial returns are normal here. Whatever you did not return stays outstanding against that operator and job.

### Undo a wrong scan

1. Find the movement in the Audit Trail.
2. Click **Undo** on an applied movement.
3. Give a reason when prompted.

Nothing is deleted. A new `REVERSAL` row is appended, pointing back to the original row, with the actor and timestamp.

### Reserve a gauge

1. Under **Reservations**, click **+ New reservation**.
2. Enter the gauge, operator badge, job, and the from/to times in IST.
3. Click **Create reservation**.

A reservation for another operator blocks issue during its window and for the 24 hours before it starts. Click **Cancel** on an active reservation to end it; the reason goes into the audit log.

### Check the audit

- **Verify chain** checks the hash chain over every movement row.
- **Download CSV** gives you the full append-only log, including hashes.
- **Impact** on a still-out gauge shows every job and movement that gauge touched.
- **Download shift-end CSV** exports the still-out/anomaly list for Ramesh.

## Dashboard

The dashboard shows expired gauges, due-soon gauges, blocked attempts, expired-while-out anomalies, inactive-holder and after-exit anomalies, reservations, low stock, and everything still out.

## Known limitations

- There is no Docker Compose file. Docker was optional, and the tested path is local Python.
- There are no admin screens for adding users or items. The seeded data is the demo dataset.
- Reservations can be created and cancelled, but not edited; create a new one instead.
- Reservation override is available through the API for keeper/supervisor with a reason, but there is no UI button for it.
- Authentication is a simple in-memory token, fine for a LAN demo and not for production.
- There is no automated test suite. Acceptance was checked with manual API smoke tests.
- Impact trace uses local movement history only; there is no MES or ERP connection.
- No API key is used anywhere. See the API keys note above.

## Files

- `src/server.py` — HTTP API and static file server.
- `src/db.py` — SQLite schema, seed data, audit hash helpers.
- `src/util.py` — code normalization, calibration, reservation helpers.
- `public/index.html`, `public/styles.css`, `public/app.js` — scan-first UI.
- `DESIGN.md`, `ASSUMPTIONS.md`, `DECISIONS.md`, `PROMPTS.md` — assessment notes.

## One thing left for you

The brief asks for a short typed reflection in the candidate's own words. I have deliberately not written that one for you. Add it yourself before submission: what worked, what did not, and what you would improve next.
