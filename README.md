# Tool Room Gauge & Cutting-Tool Manager

LAN-only tool crib application for Unit-2. Built as a 90-minute vertical slice with:
- Scan-first issue/return for serialized gauges and counted cutting tools.
- Hard calibration compliance (expired gauges are never issued).
- Append-only audit trail with reversal-based undo.
- Reservations, still-out view, anomalies, low stock, and impact trace.
- Local SQLite persistence; no cloud services and no runtime AI calls.

## Requirements

- Windows 10/11
- Python 3.10+ (tested with Python 3.13)

No third-party Python packages are required.

## Run on Windows

Open PowerShell in this repo folder:

```powershell
python src/server.py
```

Then open in a browser:

```text
http://localhost:3000
```

From another PC on the same LAN:

```text
http://<TOOL-ROOM-PC-IP>:3000
```

The server binds to `0.0.0.0` by default. To change port/host:

```powershell
$env:PORT=8080
python src/server.py
```

Stop the server with `Ctrl+C`.

## Data / persistence

Database file:

```text
data/toolroom.db
```

- The database is created automatically on first run.
- Sample inventory/jobs/history/reservations are seeded only when the DB is empty.
- To reset back to the seed state while the server is stopped:

```powershell
Remove-Item data\toolroom.db*
python src/server.py
```

## Sign-in PINs

Use the PIN box at the top right:

- Lakshmi (keeper): `1111`
- Ramesh (supervisor): `3333`
- Devraj (quality): `4444`

Operators do not log in. They are identified by badge scan/typing.

## Scanner simulation

The keyboard-wedge scanner is simulated by the large input at the top:

1. Click/focus the scan box (it is auto-focused on load).
2. Type or scan a code.
3. Press **Enter**.

Examples that resolve correctly:

- Item ID: `G-001`, `g001`, `G001`
- Serial: `VC2231`, `vc-2231`, `MM 0412`, `mm0412`
- Badge: `B-0101`, `b0101`
- Job: `J-5501`
- Operator name fallback: `Ravi`, `Meena`, `Karthik`

Name lookups show matching operators. Select the exact badge before issuing; inactive operators are blocked from new issues.

## Key flows

### Issue a gauge
1. Scan/type operator badge (e.g. `B-0101`).
2. Scan/type gauge ID or serial (e.g. `G-002` or `mm 0412`).
3. Optional: enter job (`J-5503`).
4. Click **Issue**.

Expired gauges (`G-001`) are hard-blocked and the blocked attempt is logged. Due-today (`G-003`) and due-soon gauges are issuable if otherwise valid but flagged in the dashboard.

### Issue a cutting tool
1. Scan/type operator badge.
2. Scan/type tool ID (e.g. `T-101`).
3. Enter quantity.
4. Optional job.
5. Click **Issue**.

Low/at-min stock shows a warning.

### Return a gauge
1. Scan/type gauge.
2. Select condition: intact / damaged / sent for calibration.
3. Optional notes/job.
4. Click **Return Gauge**.

### Return a cutting tool
1. Scan/type operator badge and tool.
2. Enter good / worn-scrapped / consumed quantities.
3. Click **Return Cutting Tool**.

Partial returns are supported. Quantities not returned remain outstanding.

### Undo a wrong scan
1. In the Audit Trail table, click **Undo** on an APPLIED movement.
2. Enter a reason when prompted (required).
3. The original movement remains visible; a new `REVERSAL` movement is appended.

## Dashboard / compliance

The dashboard shows:
- Expired gauges.
- Due for calibration within 7 days.
- Expired-while-out anomalies (G-001).
- Issued-to-inactive / issued-after-exit anomalies (G-003 / Karthik).
- Reservations.
- Low stock.
- Blocked attempts.
- Still-out gauges and cutting tools.
- Recent audit events.

Click **Impact** on a still-out gauge to see every movement/job it touched.

## Known limitations

- Reservations cannot be created/edited in the UI; seeded reservations are displayed.
- Reservation override exists in the API for keeper/supervisor with a required reason, but there is no UI button.
- Auth is a simple in-memory token for LAN demo, not production-grade identity management.
- No Docker Compose file is included (Docker was optional).
- No automated test suite; acceptance checks were manually smoke-tested.

## Files

- `src/server.py` â€” HTTP API + static file server.
- `src/db.py` â€” SQLite schema + seed data.
- `src/util.py` â€” normalization, calibration, time helpers.
- `public/index.html`, `public/styles.css`, `public/app.js` â€” scan-first UI.
- `DESIGN.md`, `ASSUMPTIONS.md`, `DECISIONS.md`, `PROMPTS.md` â€” assessment artifacts.
>>>>>>> 80be31f (docs: add README, decisions log, and prompt log update)
