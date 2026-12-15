import hashlib
import json
import os
import sqlite3
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "toolroom.db"
TODAY_IST = "2026-11-10"  # fixed business date per brief


def get_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_schema(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          role TEXT NOT NULL, -- keeper|supervisor|quality|operator
          pin TEXT,
          active INTEGER NOT NULL DEFAULT 1,
          left_at TEXT
        );
        CREATE TABLE IF NOT EXISTS items (
          id TEXT PRIMARY KEY,
          description TEXT NOT NULL,
          type TEXT NOT NULL, -- gauge|cutting_tool
          serial TEXT,
          calibrated_until TEXT, -- YYYY-MM-DD for gauges
          stock_qty INTEGER,     -- for cutting tools (current on-hand)
          min_qty INTEGER,
          status TEXT NOT NULL DEFAULT 'available' -- available|issued|sent_for_calibration|damaged|retired
        );
        CREATE TABLE IF NOT EXISTS jobs (
          id TEXT PRIMARY KEY,
          machine TEXT,
          part_no TEXT
        );
        CREATE TABLE IF NOT EXISTS reservations (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          item_id TEXT NOT NULL REFERENCES items(id),
          operator_id TEXT NOT NULL REFERENCES users(id),
          job_id TEXT REFERENCES jobs(id),
          from_ts TEXT NOT NULL,
          to_ts TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'active'
        );
        CREATE TABLE IF NOT EXISTS movements (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          event_type TEXT NOT NULL,
          item_id TEXT REFERENCES items(id),
          operator_id TEXT REFERENCES users(id),
          actor_user_id TEXT REFERENCES users(id),
          qty INTEGER,
          job_id TEXT REFERENCES jobs(id),
          condition TEXT,
          notes TEXT,
          occurred_at TEXT NOT NULL,
          related_movement_id INTEGER REFERENCES movements(id),
          reversal_of_id INTEGER REFERENCES movements(id),
          result TEXT NOT NULL, -- APPLIED|BLOCKED|REVERSED
          payload_json TEXT,
          prev_hash TEXT,
          entry_hash TEXT
        );
        CREATE TABLE IF NOT EXISTS gauge_custody (
          item_id TEXT PRIMARY KEY REFERENCES items(id),
          operator_id TEXT NOT NULL REFERENCES users(id),
          job_id TEXT REFERENCES jobs(id),
          issued_at TEXT NOT NULL,
          movement_id INTEGER NOT NULL REFERENCES movements(id)
        );
        CREATE TABLE IF NOT EXISTS tool_custody (
          item_id TEXT NOT NULL REFERENCES items(id),
          operator_id TEXT NOT NULL REFERENCES users(id),
          job_id TEXT,
          qty_out INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (item_id, operator_id, job_id)
        );
        CREATE TABLE IF NOT EXISTS action_nonces (
          nonce TEXT PRIMARY KEY,
          created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_movements_item ON movements(item_id);
        CREATE INDEX IF NOT EXISTS idx_movements_operator ON movements(operator_id);
        CREATE INDEX IF NOT EXISTS idx_movements_type ON movements(event_type);
        """
    )


AUDIT_FIELDS = [
    "id", "event_type", "item_id", "operator_id", "actor_user_id", "qty", "job_id",
    "condition", "notes", "occurred_at", "related_movement_id", "reversal_of_id",
    "result", "payload_json",
]


def ensure_audit_hash_columns(conn):
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(movements)").fetchall()}
    if "prev_hash" not in columns:
        conn.execute("ALTER TABLE movements ADD COLUMN prev_hash TEXT")
    if "entry_hash" not in columns:
        conn.execute("ALTER TABLE movements ADD COLUMN entry_hash TEXT")


def audit_hash(row, prev_hash):
    payload = {field: row[field] if field in row.keys() else None for field in AUDIT_FIELDS}
    payload["prev_hash"] = prev_hash or "GENESIS"
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def backfill_audit_hashes(conn):
    ensure_audit_hash_columns(conn)
    rows = conn.execute("SELECT * FROM movements ORDER BY id ASC").fetchall()
    prev = "GENESIS"
    for row in rows:
        current = row["entry_hash"]
        if not current:
            current = audit_hash(row, prev)
            conn.execute("UPDATE movements SET prev_hash=?, entry_hash=? WHERE id=?", (prev, current, row["id"]))
        prev = current


def verify_audit_chain(conn):
    ensure_audit_hash_columns(conn)
    rows = conn.execute("SELECT * FROM movements ORDER BY id ASC").fetchall()
    expected_prev = "GENESIS"
    issues = []
    checked = 0
    for row in rows:
        if not row["entry_hash"]:
            issues.append({"id": row["id"], "problem": "missing_hash"})
            expected_prev = row["entry_hash"] or expected_prev
            continue
        calculated = audit_hash(row, expected_prev)
        if row["prev_hash"] != expected_prev or row["entry_hash"] != calculated:
            issues.append({
                "id": row["id"],
                "problem": "hash_mismatch",
                "expected_entry_hash": calculated,
                "stored_entry_hash": row["entry_hash"],
                "expected_prev_hash": expected_prev,
                "stored_prev_hash": row["prev_hash"],
            })
        expected_prev = row["entry_hash"]
        checked += 1
    return {"ok": len(issues) == 0, "checked": checked, "issues": issues}


def seed_if_empty(conn):
    count = conn.execute("SELECT COUNT(*) AS c FROM items").fetchone()["c"]
    if count > 0:
        return

    conn.execute("BEGIN IMMEDIATE")
    try:
        users = [
            ("U-KEEPER", "Lakshmi", "keeper", "1111", 1, None),
            ("U-SUP", "Ramesh", "supervisor", "3333", 1, None),
            ("U-QUAL", "Devraj", "quality", "4444", 1, None),
            ("B-0101", "Ravi", "operator", None, 1, None),
            ("B-0102", "Meena", "operator", None, 1, None),
            ("B-0103", "Karthik", "operator", None, 0, "2026-10-10"),
        ]
        conn.executemany(
            "INSERT INTO users (id,name,role,pin,active,left_at) VALUES (?,?,?,?,?,?)", users
        )

        jobs = [
            ("J-5501", "M05", "PN-20417"),
            ("J-5502", "M09", "PN-20533"),
            ("J-5503", "M17", "PN-20417"),
        ]
        conn.executemany("INSERT INTO jobs (id,machine,part_no) VALUES (?,?,?)", jobs)

        items = [
            ("G-001", "Vernier caliper 0–150 mm", "gauge", "VC-2231", "2026-11-08", None, None, "issued"),
            ("G-002", "Micrometer 0–25 mm", "gauge", "MM-0412", "2026-11-28", None, None, "available"),
            ("G-003", "Micrometer 25–50 mm", "gauge", "MM-0413", "2026-11-10", None, None, "issued"),
            ("G-004", "Bore gauge 18–35 mm", "gauge", "BG-0077", "2026-11-11", None, None, "issued"),
            ("G-005", "Height gauge 300 mm", "gauge", "HG-0150", "2026-12-20", None, None, "available"),
            ("G-007", "Dial indicator 0.01 mm", "gauge", "DI-0932", "2026-12-05", None, None, "sent_for_calibration"),
            ("T-101", "Carbide drill 8.0 mm", "cutting_tool", None, None, 12, 4, "available"),
            ("T-102", "End mill 10 mm, 4 flute", "cutting_tool", None, None, 6, 3, "available"),
            ("T-103", "Insert CNMG 120408 (pcs)", "cutting_tool", None, None, 40, 20, "available"),
            ("T-104", "Tap M10 x 1.5", "cutting_tool", None, None, 3, 2, "available"),
        ]
        conn.executemany(
            """INSERT INTO items (id,description,type,serial,calibrated_until,stock_qty,min_qty,status)
               VALUES (?,?,?,?,?,?,?,?)""",
            items,
        )

        reservations = [
            ("G-002", "B-0102", "J-5503", "2026-11-11T06:00:00+05:30", "2026-11-11T14:00:00+05:30", "active"),
            ("G-004", "B-0102", "J-5502", "2026-11-11T06:00:00+05:30", "2026-11-11T10:00:00+05:30", "active"),
        ]
        conn.executemany(
            "INSERT INTO reservations (item_id,operator_id,job_id,from_ts,to_ts,status) VALUES (?,?,?,?,?,?)",
            reservations,
        )

        def ins_mv(event_type, item_id, operator_id, actor_user_id, qty, job_id, condition, notes, occurred_at, related_movement_id, reversal_of_id, result, payload_json):
            cur = conn.execute(
                """INSERT INTO movements (event_type,item_id,operator_id,actor_user_id,qty,job_id,condition,notes,occurred_at,related_movement_id,reversal_of_id,result,payload_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (event_type, item_id, operator_id, actor_user_id, qty, job_id, condition, notes, occurred_at, related_movement_id, reversal_of_id, result, payload_json),
            )
            return cur.lastrowid

        # G-001 issued to B-0102, out, no job
        mv = ins_mv("ISSUE_GAUGE", "G-001", "B-0102", "U-KEEPER", 1, None, "intact", "Seeded history: issued, no job recorded", "2026-11-07T14:10:00+05:30", None, None, "APPLIED", '{"seeded":true}')
        conn.execute("INSERT INTO gauge_custody (item_id,operator_id,job_id,issued_at,movement_id) VALUES (?,?,?,?,?)", ("G-001", "B-0102", None, "2026-11-07T14:10:00+05:30", mv))

        # G-003 issued to Karthik (inactive, left 2026-10-10) AFTER exit - anomaly
        mv = ins_mv("ISSUE_GAUGE", "G-003", "B-0103", "U-KEEPER", 1, None, "intact", "Seeded history: issued to B-0103 after operator exit (anomaly)", "2026-11-04T06:15:00+05:30", None, None, "APPLIED", '{"seeded":true,"anomaly":"issued_after_exit"}')
        conn.execute("INSERT INTO gauge_custody (item_id,operator_id,job_id,issued_at,movement_id) VALUES (?,?,?,?,?)", ("G-003", "B-0103", None, "2026-11-04T06:15:00+05:30", mv))

        # G-004 issued to B-0101 on J-5502
        mv = ins_mv("ISSUE_GAUGE", "G-004", "B-0101", "U-KEEPER", 1, "J-5502", "intact", "Seeded history", "2026-11-10T06:30:00+05:30", None, None, "APPLIED", '{"seeded":true}')
        conn.execute("INSERT INTO gauge_custody (item_id,operator_id,job_id,issued_at,movement_id) VALUES (?,?,?,?,?)", ("G-004", "B-0101", "J-5502", "2026-11-10T06:30:00+05:30", mv))

        # T-101: 2 issued to B-0101 on J-5501, back_qty 0
        ins_mv("ISSUE_TOOL", "T-101", "B-0101", "U-KEEPER", 2, "J-5501", None, "Seeded history: 2 issued", "2026-11-10T07:00:00+05:30", None, None, "APPLIED", '{"seeded":true}')
        conn.execute("INSERT INTO tool_custody (item_id,operator_id,job_id,qty_out) VALUES (?,?,?,?)", ("T-101", "B-0101", "J-5501", 2))

        # T-104: 1 issued & returned by B-0102 (net 0)
        issue_id = ins_mv("ISSUE_TOOL", "T-104", "B-0102", "U-KEEPER", 1, None, None, "Seeded history: issued then returned", "2026-11-09T09:00:00+05:30", None, None, "APPLIED", '{"seeded":true}')
        ins_mv("RETURN_TOOL", "T-104", "B-0102", "U-KEEPER", 1, None, "good", "Seeded history: returned good", "2026-11-09T15:00:00+05:30", issue_id, None, "APPLIED", '{"seeded":true,"good":1,"worn_scrapped":0,"consumed":0}')

        # G-007 sent out for calibration (Nov 5)
        ins_mv("SEND_FOR_CALIBRATION", "G-007", None, "U-KEEPER", 1, None, "sent_for_calibration", "Seeded: sent out for calibration (Nov 5)", "2026-11-05T08:00:00+05:30", None, None, "APPLIED", '{"seeded":true}')

        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
