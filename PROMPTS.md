# PROMPTS

Chronological log of every raw prompt sent during this assessment (including failed attempts).

## Entry 1

Timestamp: 2026-12-15 (session start)

### Raw prompt

```text
Build the “Tool Room Gauge & Cutting-Tool Manager” from scratch in this repo. Follow this brief exactly. Time budget mindset: 90 minutes, ship a rock-solid vertical slice.

## MANDATORY PROCESS (do these in order)
1. Create PROMPTS.md first and log THIS prompt as the first raw entry (chronological). From now on, log every raw prompt I send, including failed attempts.
2. Write DESIGN.md (1–2 pages) and ASSUMPTIONS.md next. Commit DESIGN.md and ASSUMPTIONS.md BEFORE creating any application code.
3. Then build the app in small, meaningful git commits.
4. Maintain DECISIONS.md with: top summary (What works / What partly works / What I did not do), ADRs (Decision / Alternatives / Why / Revisit if), and “Where the AI was wrong and how I caught it”.
5. Write README.md with exact Windows-friendly run steps, scanner simulation steps, PINs/logins, key flows, and known limitations.
6. Do not use cloud services or runtime AI calls in the app. LAN-only, single-PC tool.

## REQUIRED ROOT ARTIFACTS
README.md, DESIGN.md, ASSUMPTIONS.md, DECISIONS.md, PROMPTS.md, and docker-compose.yml only if Docker is used.

## BRIEF (only product input)
Unit-2 tool crib (LAN-only, one tool-room PC, USB keyboard-wedge barcode scanner, occasional power cuts, no cloud/runtime AI). Operators borrow serialized precision gauges (calipers, micrometers, bore gauges) and counted consumable cutting tools (drills, end mills, carbide inserts). “Today” = 2026-11-10 (IST).

### Stakeholders (conflicting)
- Lakshmi (keeper): “Scan badge, scan item, done—no multi-screen clicks. I type faded codes / operator name if badge forgotten. If gauge calibration is 1 day late I’ve looked at it and it’s fine—don't block my line. At shift end they dump 4 items at once; sometimes I scan wrong thing and need to undo. Cutting tools: take 2 drills, return 1 worn-out and 1 good (or none). Karthik left last month—no idea where his stuff is.”
- Devraj (quality): “Expired gauge is a hard non-conformance, FULL STOP. Every part measured with an out-of-calibration gauge is suspect and triggers a customer alert. An expired gauge must NEVER be issued, and if a gauge fails calibration I need to immediately see every job it touched. Auditors require tamper-proof records—no post-facto silent edits. Flag anything due for calibration within 7 days, and never rely on operator memory.”
- Ramesh (supervisor): “Half the time a gauge is marked 'issued' to someone who went home yesterday. At shift end every item must be back or explained. I need to reserve a micrometer for tomorrow's first-piece inspection so it's not gone. Don't tie operators to one machine, and allow a backup user to run the window when Lakshmi is on leave.”
- Prakash (IT): “Runs on one tool-room PC (Docker fine but not required) and must start again by itself after power cuts. USB barcode scanner types a code + Enter. New labels say 'G-001', old labels only have serials with no dash ('VC2231'), handwritten ones are lowercase ('g001' or 'mm 0412'). LAN only—supervisor and quality PCs open it in a browser.”

### Known facts / constraints
- Reference date “today”: 2026-11-10 IST. G-001 expired Nov 8, G-003 expires today, G-004 expires tomorrow.
- Two asset classes: Gauges serialized (returned intact/calibrated/damaged). Cutting tools counted consumables (returned good/worn-scrapped/consumed).
- Scanner simulation: one focused input box accepting code + Enter.

### Sample inventory (seed exactly)
| ID | Item | Type / Serial | Calibrated Until / Stock | Current Status |
| G-001 | Vernier caliper 0–150 mm | Gauge / VC-2231 | 2026-11-08 (EXPIRED) | Issued to B-0102 (no job!) |
| G-002 | Micrometer 0–25 mm | Gauge / MM-0412 | 2026-11-28 | In tool room (Reserved Nov 11) |
| G-003 | Micrometer 25–50 mm | Gauge / MM-0413 | 2026-11-10 (DUE TODAY) | Issued to B-0103 (Karthik — LEFT!) |
| G-004 | Bore gauge 18–35 mm | Gauge / BG-0077 | 2026-11-11 (DUE IN 1 DAY) | Issued to B-0101 on J-5502 |
| G-005 | Height gauge 300 mm | Gauge / HG-0150 | 2026-12-20 | In tool room |
| G-007 | Dial indicator 0.01 mm | Gauge / DI-0932 | 2026-12-05 | Sent out for calibration (Nov 5) |
| T-101 | Carbide drill 8.0 mm | Cutting Tool (Counted) | Stock: 12, Min: 4 | 2 issued to B-0101 on J-5501 |
| T-102 | End mill 10 mm, 4 flute | Cutting Tool (Counted) | Stock: 6, Min: 3 | In cupboard |
| T-103 | Insert CNMG 120408 (pcs) | Cutting Tool (Counted) | Stock: 40, Min: 20 | In cupboard |
| T-104 | Tap M10 x 1.5 | Cutting Tool (Counted) | Stock: 3, Min: 2 | 1 issued & returned by B-0102 |

### People / jobs / reservations (seed exactly)
Users: Lakshmi (PIN 1111, keeper), Ramesh (PIN 3333, supervisor), Devraj (PIN 4444, quality). Operators (badge only, no login): Ravi (B-0101, active), Meena (B-0102, active), Karthik (B-0103, INACTIVE — left 2026-10-10).
Jobs: J-5501 (M05, PN-20417), J-5502 (M09, PN-20533), J-5503 (M17, PN-20417)
History/reservations JSON:
{"history":[
 {"item":"G-001","operator":"B-0102","out":"2026-11-07T14:10:00+05:30","back":null,"job":null},
 {"item":"G-003","operator":"B-0103","out":"2026-11-04T06:15:00+05:30","back":null,"job":null},
 {"item":"G-004","operator":"B-0101","out":"2026-11-10T06:30:00+05:30","back":null,"job":"J-5502"},
 {"item":"T-101","operator":"B-0101","qty":2,"out":"2026-11-10T07:00:00+05:30","back_qty":0,"job":"J-5501"}
], "reservations":[
 {"item":"G-002","for":"B-0102","job":"J-5503","from":"2026-11-11T06:00:00+05:30","to":"2026-11-11T14:00:00+05:30"},
 {"item":"G-004","for":"B-0102","job":"J-5502","from":"2026-11-11T06:00:00+05:30","to":"2026-11-11T10:00:00+05:30"}
]}

## WHAT TO BUILD (working vertical slice)
Use a simple fast stack (recommended: Node.js + Express + SQLite + vanilla HTML/JS). No heavy frontend build unless needed.

1. Scan-first UI: one always-focused input (code + Enter). Normalize codes case-insensitively; tolerate missing dash/spaces; match item ID or serial (G-001/g001/VC2231/mm 0412) and badge.
2. Auth/roles: keeper/supervisor/quality PIN sign-in (backup user can run window). Operators identified by badge only (no operator login). Support manual code/name entry for faded label/forgotten badge (document limits).
3. Issue flow:
   - Gauge: block if not found, not available, reserved conflict, sent for calibration, operator inactive, or calibration not valid. EXPIRED GAUGE MUST NEVER BE ISSUED (hard block). Record actor/time/job.
   - Cutting tool: quantity issue, stock check, min-stock warning, record job.
4. Return flow:
   - Gauge: intact/damaged/sent-for-calibration (notes/condition).
   - Cutting tool: partial returns with disposition split good/worn-scrapped/consumed/still out.
   - Shift-end view: items still out / unexplained.
5. Tamper-proof audit + undo:
   - Append-only movement/event log (who performed, operator, when, item, qty, job, condition, result). No silent edits/deletes.
   - Undo wrong scan = compensating reversal event referencing original (reason+actor+timestamp). Original remains visible.
6. Compliance dashboard:
   - Expired gauges and blocked-issue attempts.
   - Due-for-calibration within 7 days (today=2026-11-10 IST).
   - Expired-while-out anomalies (G-001) with impact trace (jobs/history touched).
   - Issued-to-inactive-operator / issued-after-exit anomaly (G-003/Karthik).
   - Reservations and conflicts.
   - Low-stock cutting tools below min.
7. Concurrency: prevent double-issue / double scanner trigger with DB transaction + conditional atomic update (or equivalent). Two tabs/double Enter must not create two active issues for same serialized gauge.
8. Persistence/restart: local SQLite DB; survives restart. If Docker used, add docker-compose.yml with `restart: unless-stopped` and document run steps. LAN-only.

## DESIGN DECISIONS TO MAKE EXPLICIT (DESIGN.md / ASSUMPTIONS.md)
- Resolve Lakshmi vs Devraj: expired gauge issuance BLOCKED. Define calibration boundary (`calibrated_until` valid through end of that IST day unless stated otherwise; so 2026-11-10 is valid on 2026-11-10, expired on 2026-11-11). State assumption clearly.
- G-001 valid-when-issued but expired-while-out: keep history, flag anomaly, show impact trace.
- G-003 issued to inactive operator after exit: keep history, surface anomaly, require reconciliation.
- Double-issue prevention mechanism.
- Undo = reversal event (append-only), never mutation/deletion.
- Reservation behavior (block/warn/override) and justification.
- Typed name/badge fallback behavior and limits.

## ACCEPTANCE CHECKS BEFORE FINISH
- Expired gauge (G-001) cannot be issued.
- G-003 boundary handled per documented rule (today=2026-11-10 IST).
- G-002 cannot be double-issued by two quick submits/tabs.
- Undo creates reversal event; original audit record still exists.
- G-001 shows expired-while-out/impact trace; G-003 shows inactive-operator anomaly.
- Scanner input accepts G-001, g001, VC2231, mm 0412.
- Cutting tool partial return supports good/worn-scrapped/consumed split.
- App starts with documented command; data persists across restart.

Start by creating PROMPTS.md (log this prompt), then DESIGN.md and ASSUMPTIONS.md, commit them, and only then write application code.
```

## Entry 2

Timestamp: 2026-12-15

### Raw prompt

```text
there is some issues in the terminal and push the changes directly to the github without errors
```

## Entry 3

Timestamp: 2026-12-15

### Raw prompt

```text
ok
```

## Entry 4

Timestamp: 2026-12-15

### Raw prompt

```text
i have to complete it by 4:15 pm
```

## Entry 5

Timestamp: 2026-12-15

### Raw prompt

```text
how long does it take
```

## Entry 6

Timestamp: 2026-12-15

### Raw prompt

```text
should i manually delete the readme?
```

## Entry 7

Timestamp: 2026-12-15

### Raw prompt

```text
ok
```

## Entry 8

Timestamp: 2026-12-15

### Raw prompt

```text
hurry up
```

## Entry 9

Timestamp: 2026-12-15

### Raw prompt

```text
yes as mentioned  we have to humanize the .md so make the content in the human written way
and think like a senior developer and continue adding attractive features and tell me to add the api key where exctly required
```

## Entry 10

Timestamp: 2026-12-15

### Raw prompt

```text
can i use the api key for the feature?? make it outstanding/
```

## Entry 11

Timestamp: 2026-12-15

### Raw prompt

```text
sure
```

## Entry 12

Timestamp: 2026-12-15

### Raw prompt

```text
make sure every features as mentioned in the rule book used and are working smoothly and additionally think like a senior develop and add the additional features that makes it outstanding
```

## Entry 13

Timestamp: 2026-12-15

### Raw prompt

```text
and make the UI attractive as well and make sure that all the highlighted features are working well
```

## Entry 14

Timestamp: 2026-12-15

### Raw prompt

```text
whether every feature is interactive and working smoothly? make sure everything is working properly
```

## Entry 15

Timestamp: 2026-12-15

### Raw prompt

```text
do i need to use the api key???? for any
```

## Entry 16

Timestamp: 2026-12-15

### Raw prompt

```text
on the top is it required to mention Unit 2
```

## Entry 17

Timestamp: 2026-12-15

### Raw prompt

```text
let it just be Tool Room and is there any feature that i can add as additional just to standout from rest participants think like professional senior developer and do accordingly
```

## Entry 18

Timestamp: 2026-12-15

### Raw prompt

```text
make sure that everything is pushed  to github
```

## Entry 19

Timestamp: 2026-12-15

### Raw prompt

```text
whether everything pushed upto date and make sure that this is platform friendly that is responsive design and add one option of day and dark screen and make sure that everything is working smoothly and pushed aswell
```

## Entry 20

Timestamp: 2026-12-15

### Raw prompt

```text
make sure that layouts and everything are in proper allignment and maintaing the pushes upto date
```

## Entry 21

Timestamp: 2026-12-15

### Raw prompt

```text
still the topmost tool room header is shorter than other and make sure that all the buttons are interactive and all the features and working smoothly
```
