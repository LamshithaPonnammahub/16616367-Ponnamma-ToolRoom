import json
import os
import secrets
import threading
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from db import (
    get_db, init_schema, seed_if_empty, TODAY_IST,
    audit_hash, backfill_audit_hashes, verify_audit_chain,
)
from util import normalize_code, now_iso, today_ist, calibration_status, is_reservation_blocking, safe_json

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "3000"))

db_lock = threading.Lock()
sessions = {}  # token -> user dict


def json_response(handler, status, payload):
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def read_json(handler):
    length = int(handler.headers.get("Content-Length", 0) or 0)
    raw = handler.rfile.read(length) if length else b""
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {}


def get_auth_user(handler):
    auth = handler.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if not token:
        return None
    return sessions.get(token)


def require_role(handler, roles):
    user = get_auth_user(handler)
    if not user or user.get("role") not in roles:
        json_response(handler, 401, {"error": "Login required (keeper/supervisor/quality PIN)."})
        return None
    return user


def row_to_dict(row):
    return dict(row) if row is not None else None


def rows_to_dicts(rows):
    return [dict(r) for r in rows]


def get_item_by_code(conn, code):
    n = normalize_code(code)
    if not n:
        return None
    for item in conn.execute("SELECT * FROM items").fetchall():
        if normalize_code(item["id"]) == n or normalize_code(item["serial"] or "") == n:
            return item
    return None


def get_operator_by_code(conn, code):
    n = normalize_code(code)
    if not n:
        return None
    for op in conn.execute("SELECT * FROM users WHERE role='operator'").fetchall():
        if normalize_code(op["id"]) == n:
            return op
    return None


def find_operators_by_name(conn, name):
    q = str(name or "").strip().lower()
    if not q:
        return []
    return rows_to_dicts(conn.execute(
        "SELECT id,name,active,left_at FROM users WHERE role='operator' AND lower(name) LIKE ? ORDER BY name",
        (f"%{q}%",),
    ).fetchall())


def get_job_by_code(conn, code):
    n = normalize_code(code)
    if not n:
        return None
    for j in conn.execute("SELECT * FROM jobs").fetchall():
        if normalize_code(j["id"]) == n:
            return j
    return conn.execute("SELECT * FROM jobs WHERE id=?", (str(code or "").strip(),)).fetchone()


def log_movement(conn, data):
    payload = {
        "event_type": None, "item_id": None, "operator_id": None, "actor_user_id": None,
        "qty": None, "job_id": None, "condition": None, "notes": None,
        "occurred_at": now_iso(), "related_movement_id": None, "reversal_of_id": None,
        "result": "APPLIED", "payload_json": None,
    }
    payload.update(data or {})
    pj = payload.get("payload_json")
    if pj is not None and not isinstance(pj, str):
        payload["payload_json"] = safe_json(pj)
    prev_row = conn.execute("SELECT entry_hash FROM movements ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = prev_row["entry_hash"] if prev_row and prev_row["entry_hash"] else "GENESIS"
    payload["prev_hash"] = prev_hash
    payload["entry_hash"] = None
    cur = conn.execute(
        """INSERT INTO movements (event_type,item_id,operator_id,actor_user_id,qty,job_id,condition,notes,occurred_at,related_movement_id,reversal_of_id,result,payload_json,prev_hash,entry_hash)
           VALUES (:event_type,:item_id,:operator_id,:actor_user_id,:qty,:job_id,:condition,:notes,:occurred_at,:related_movement_id,:reversal_of_id,:result,:payload_json,:prev_hash,:entry_hash)""",
        payload,
    )
    movement_id = cur.lastrowid
    row = conn.execute("SELECT * FROM movements WHERE id=?", (movement_id,)).fetchone()
    entry_hash = audit_hash(row, prev_hash)
    conn.execute("UPDATE movements SET entry_hash=? WHERE id=?", (entry_hash, movement_id))
    return movement_id


def shape_item(conn, item_row):
    if item_row is None:
        return None
    item = dict(item_row)
    cal = calibration_status(item.get("calibrated_until"), today_ist()) if item["type"] == "gauge" else None
    custody = None
    tool_custody = []
    if item["type"] == "gauge":
        custody = row_to_dict(conn.execute(
            """SELECT gc.*, u.name as operator_name, u.active as operator_active, u.left_at as operator_left_at
               FROM gauge_custody gc JOIN users u ON u.id=gc.operator_id WHERE gc.item_id=?""",
            (item["id"],),
        ).fetchone())
    else:
        tool_custody = rows_to_dicts(conn.execute(
            """SELECT tc.*, u.name as operator_name FROM tool_custody tc JOIN users u ON u.id=tc.operator_id
               WHERE tc.item_id=? AND tc.qty_out > 0 ORDER BY u.name""",
            (item["id"],),
        ).fetchall())
    reservations = rows_to_dicts(conn.execute(
        """SELECT r.*, u.name as operator_name, u.active as operator_active
           FROM reservations r JOIN users u ON u.id=r.operator_id
           WHERE r.item_id=? AND r.status='active' ORDER BY r.from_ts""",
        (item["id"],),
    ).fetchall())
    item["calibration"] = cal
    item["custody"] = custody
    item["toolCustody"] = tool_custody
    item["reservations"] = reservations
    return item


def recent_nonce_seen(conn, nonce):
    if not nonce:
        return False
    row = conn.execute("SELECT nonce, created_at FROM action_nonces WHERE nonce=?", (nonce,)).fetchone()
    if not row:
        return False
    try:
        created = datetime.fromisoformat(row["created_at"])
        age = (datetime.now().astimezone() - created).total_seconds()
        return 0 <= age <= 10
    except Exception:
        return False


def remember_nonce(conn, nonce):
    if not nonce:
        return
    conn.execute(
        "INSERT OR REPLACE INTO action_nonces (nonce, created_at) VALUES (?, ?)",
        (nonce, datetime.now().astimezone().isoformat(timespec="seconds")),
    )


def evaluate_reservation_conflicts(conn, item_id, operator_id):
    now = datetime(2026, 11, 10, 12, 0, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    reservations = conn.execute(
        """SELECT r.*, u.name as operator_name FROM reservations r
           JOIN users u ON u.id=r.operator_id WHERE r.item_id=? AND r.status='active'""",
        (item_id,),
    ).fetchall()
    out = []
    for r in reservations:
        rd = dict(r)
        ev = is_reservation_blocking(rd, now, operator_id)
        rd.update(ev)
        if rd["blocks"] or rd["activeWindow"] or rd["startsSoon"]:
            out.append(rd)
    return out


def dashboard_data(conn):
    items = [shape_item(conn, r) for r in conn.execute("SELECT * FROM items ORDER BY id").fetchall()]
    expired_gauges = [i for i in items if i["type"] == "gauge" and i["calibration"] and i["calibration"]["expired"]]
    due_soon = [i for i in items if i["type"] == "gauge" and i["calibration"] and i["calibration"]["valid"] and i["calibration"]["dueSoon"]]
    expired_while_out = [i for i in items if i["type"] == "gauge" and i["status"] == "issued" and i["calibration"] and i["calibration"]["expired"]]
    issued_to_inactive = [i for i in items if i["type"] == "gauge" and i["status"] == "issued" and i["custody"] and int(i["custody"]["operator_active"]) == 0]
    issued_after_exit = rows_to_dicts(conn.execute(
        """SELECT m.*, u.name as operator_name, u.left_at, i.description as item_description, i.status as item_status
           FROM movements m
           JOIN users u ON u.id=m.operator_id
           JOIN items i ON i.id=m.item_id
           WHERE m.event_type='ISSUE_GAUGE' AND m.result='APPLIED'
             AND u.active=0 AND u.left_at IS NOT NULL AND date(m.occurred_at) > date(u.left_at)
           ORDER BY m.occurred_at DESC"""
    ).fetchall())
    still_out_gauges = [i for i in items if i["type"] == "gauge" and i["status"] == "issued"]
    still_out_tools = rows_to_dicts(conn.execute(
        """SELECT tc.*, i.description, i.min_qty, i.stock_qty, u.name as operator_name, u.active as operator_active
           FROM tool_custody tc JOIN items i ON i.id=tc.item_id JOIN users u ON u.id=tc.operator_id
           WHERE tc.qty_out > 0 ORDER BY tc.item_id, u.name"""
    ).fetchall())
    low_stock = [i for i in items if i["type"] == "cutting_tool" and int(i["stock_qty"]) <= int(i["min_qty"])]
    blocked = rows_to_dicts(conn.execute(
        """SELECT m.*, i.description as item_description, u.name as operator_name, a.name as actor_name
           FROM movements m LEFT JOIN items i ON i.id=m.item_id LEFT JOIN users u ON u.id=m.operator_id LEFT JOIN users a ON a.id=m.actor_user_id
           WHERE m.result='BLOCKED' ORDER BY m.id DESC LIMIT 50"""
    ).fetchall())
    reservations = rows_to_dicts(conn.execute(
        """SELECT r.*, i.description as item_description, u.name as operator_name, u.active as operator_active
           FROM reservations r JOIN items i ON i.id=r.item_id JOIN users u ON u.id=r.operator_id WHERE r.status='active' ORDER BY r.from_ts"""
    ).fetchall())
    recent = rows_to_dicts(conn.execute(
        """SELECT m.*, i.description as item_description, i.type as item_type, u.name as operator_name, a.name as actor_name
           FROM movements m LEFT JOIN items i ON i.id=m.item_id LEFT JOIN users u ON u.id=m.operator_id LEFT JOIN users a ON a.id=m.actor_user_id
           ORDER BY m.id DESC LIMIT 30"""
    ).fetchall())
    return {
        "today": today_ist(), "expiredGauges": expired_gauges, "dueSoon": due_soon,
        "expiredWhileOut": expired_while_out, "issuedToInactive": issued_to_inactive,
        "issuedAfterExit": issued_after_exit, "stillOutGauges": still_out_gauges,
        "stillOutTools": still_out_tools, "lowStock": low_stock, "blocked": blocked,
        "reservations": reservations, "recent": recent,
    }
# --- HTTP API handlers appended logic ---
def handle_scan(conn, body):
    code = str(body.get("code") or "")
    raw = code
    n = normalize_code(raw)
    if not n:
        return 400, {"error": "Empty scan/code."}
    item = get_item_by_code(conn, raw)
    if item:
        return 200, {"kind": "item", "normalized": n, "item": shape_item(conn, item)}
    op = get_operator_by_code(conn, raw)
    if op:
        return 200, {"kind": "operator", "normalized": n, "operator": {"id": op["id"], "name": op["name"], "active": bool(op["active"]), "left_at": op["left_at"]}}
    job = get_job_by_code(conn, raw)
    if job:
        return 200, {"kind": "job", "normalized": n, "job": row_to_dict(job)}
    name_matches = find_operators_by_name(conn, raw)
    if name_matches:
        return 200, {"kind": "operator_name_matches", "normalized": n, "matches": name_matches}
    return 404, {"kind": "unknown", "normalized": n, "error": f"No item/operator/job found for '{raw}'."}


def issue_gauge(conn, body, actor):
    item_code = body.get("itemCode")
    operator_code = body.get("operatorCode")
    job_id = body.get("jobId")
    notes = body.get("notes")
    nonce = body.get("nonce")
    override_reservation = body.get("overrideReservation")
    override_reason = body.get("overrideReason")
    if nonce and recent_nonce_seen(conn, nonce):
        return 409, {"error": "Duplicate submit detected (same nonce within 10s). Ignored."}
    conn.execute("BEGIN IMMEDIATE")
    try:
        if nonce:
            remember_nonce(conn, nonce)
        item = get_item_by_code(conn, item_code)
        operator = get_operator_by_code(conn, operator_code)
        job = get_job_by_code(conn, job_id) if job_id else None
        if not item:
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","actor_user_id":actor["userId"],"notes":f"Item not found: {item_code}","result":"BLOCKED","payload_json":{"code":item_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Item not found: {item_code}", "movementId": mid}
        if item["type"] != "gauge":
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":(operator["id"] if operator else None),"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"NOT_A_GAUGE"}})
            conn.execute("COMMIT"); return 400, {"error": f"Item {item['id']} is not a gauge (use tool issue).", "movementId": mid}
        if not operator:
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"OPERATOR_NOT_FOUND","operatorCode":operator_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Operator/badge not found: {operator_code}", "movementId": mid}
        if int(operator["active"]) != 1:
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"OPERATOR_INACTIVE","left_at":operator["left_at"]}})
            conn.execute("COMMIT"); return 409, {"error": f"Operator {operator['name']} ({operator['id']}) is inactive/left. Cannot issue.", "movementId": mid}
        if item["status"] == "sent_for_calibration":
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"SENT_FOR_CALIBRATION"}})
            conn.execute("COMMIT"); return 409, {"error": f"Gauge {item['id']} is sent for calibration and cannot be issued.", "movementId": mid}
        cal = calibration_status(item["calibrated_until"], today_ist())
        if not cal["valid"]:
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"CALIBRATION_EXPIRED","calibrated_until":item["calibrated_until"],"today":today_ist()}})
            conn.execute("COMMIT"); return 409, {"error": f"HARD BLOCK: Gauge {item['id']} calibration expired on {item['calibrated_until']} (today {today_ist()}). Expired gauge must NEVER be issued.", "movementId": mid, "calibration": cal}
        conflicts = [c for c in evaluate_reservation_conflicts(conn, item["id"], operator["id"]) if c.get("blocks")]
        if conflicts and not (override_reservation and override_reason and actor.get("role") in ("keeper","supervisor")):
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"RESERVATION_CONFLICT","conflicts":[{k:v for k,v in c.items() if k not in ('from_ts_dt','to_ts_dt')} for c in conflicts]}})
            conn.execute("COMMIT"); return 409, {"error": f"Reservation conflict for {item['id']}. Reserved for another operator/time window.", "conflicts": conflicts, "movementId": mid, "requiresOverride": True}
        if conflicts and override_reservation:
            log_movement(conn, {"event_type":"RESERVATION_OVERRIDE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":override_reason,"result":"APPLIED","payload_json":{"conflicts":[str(c.get('id')) for c in conflicts],"overrideReason":override_reason}})
        cur = conn.execute("UPDATE items SET status='issued' WHERE id=? AND type='gauge' AND status='available'", (item["id"],))
        if cur.rowcount != 1:
            fresh = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
            mid = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"NOT_AVAILABLE","current_status":(fresh["status"] if fresh else None)}})
            conn.execute("COMMIT"); return 409, {"error": f"Gauge {item['id']} is not available (status: {fresh['status'] if fresh else '?'}). Double-issue prevented.", "movementId": mid}
        occurred_at = now_iso()
        movement_id = log_movement(conn, {"event_type":"ISSUE_GAUGE","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":1,"job_id":(job["id"] if job else None),"condition":"intact","notes":notes,"occurred_at":occurred_at,"result":"APPLIED","payload_json":{"calibration":cal}})
        conn.execute("INSERT INTO gauge_custody (item_id,operator_id,job_id,issued_at,movement_id) VALUES (?,?,?,?,?)", (item["id"], operator["id"], (job["id"] if job else None), occurred_at, movement_id))
        conn.execute("COMMIT")
        fresh_item = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
        return 200, {"ok": True, "movementId": movement_id, "message": f"Issued {item['id']} to {operator['name']} ({operator['id']}).", "item": shape_item(conn, fresh_item)}
    except Exception as e:
        conn.execute("ROLLBACK")
        msg = str(e)
        if "UNIQUE" in msg or "constraint" in msg.lower():
            return 409, {"error": "Conflict: gauge already issued (double-issue prevented).", "detail": msg}
        raise


def return_gauge(conn, body, actor):
    item_code = body.get("itemCode")
    condition = body.get("condition")
    notes = body.get("notes")
    job_id = body.get("jobId")
    allowed = ["intact", "damaged", "sent_for_calibration"]
    if condition not in allowed:
        return 400, {"error": f"Condition must be one of: {', '.join(allowed)}"}
    conn.execute("BEGIN IMMEDIATE")
    try:
        item = get_item_by_code(conn, item_code)
        if not item or item["type"] != "gauge":
            mid = log_movement(conn, {"event_type":"RETURN_GAUGE","actor_user_id":actor["userId"],"notes":f"Gauge not found: {item_code}","result":"BLOCKED","payload_json":{"itemCode":item_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Gauge not found: {item_code}", "movementId": mid}
        custody = conn.execute("SELECT * FROM gauge_custody WHERE item_id=?", (item["id"],)).fetchone()
        if not custody:
            mid = log_movement(conn, {"event_type":"RETURN_GAUGE","item_id":item["id"],"actor_user_id":actor["userId"],"condition":condition,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"NOT_ISSUED"}})
            conn.execute("COMMIT"); return 409, {"error": f"Gauge {item['id']} is not currently issued.", "movementId": mid}
        new_status = "damaged" if condition == "damaged" else ("sent_for_calibration" if condition == "sent_for_calibration" else "available")
        conn.execute("UPDATE items SET status=? WHERE id=?", (new_status, item["id"]))
        conn.execute("DELETE FROM gauge_custody WHERE item_id=?", (item["id"],))
        movement_id = log_movement(conn, {"event_type":"RETURN_GAUGE","item_id":item["id"],"operator_id":custody["operator_id"],"actor_user_id":actor["userId"],"qty":1,"job_id":job_id or custody["job_id"],"condition":condition,"notes":notes,"occurred_at":now_iso(),"related_movement_id":custody["movement_id"],"result":"APPLIED","payload_json":{"newStatus":new_status}})
        conn.execute("COMMIT")
        fresh_item = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
        return 200, {"ok": True, "movementId": movement_id, "message": f"Returned {item['id']} ({condition}).", "item": shape_item(conn, fresh_item)}
    except Exception:
        conn.execute("ROLLBACK")
        raise
def issue_tool(conn, body, actor):
    item_code = body.get("itemCode")
    operator_code = body.get("operatorCode")
    job_id = body.get("jobId")
    notes = body.get("notes")
    nonce = body.get("nonce")
    try:
        qty = int(body.get("qty"))
    except Exception:
        return 400, {"error": "Quantity must be a positive integer."}
    if qty <= 0:
        return 400, {"error": "Quantity must be a positive integer."}
    if nonce and recent_nonce_seen(conn, nonce):
        return 409, {"error": "Duplicate submit detected (same nonce within 10s). Ignored."}
    conn.execute("BEGIN IMMEDIATE")
    try:
        if nonce:
            remember_nonce(conn, nonce)
        item = get_item_by_code(conn, item_code)
        operator = get_operator_by_code(conn, operator_code)
        job = get_job_by_code(conn, job_id) if job_id else None
        if not item:
            mid = log_movement(conn, {"event_type":"ISSUE_TOOL","actor_user_id":actor["userId"],"qty":qty,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"ITEM_NOT_FOUND","itemCode":item_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Item not found: {item_code}", "movementId": mid}
        if item["type"] != "cutting_tool":
            mid = log_movement(conn, {"event_type":"ISSUE_TOOL","item_id":item["id"],"actor_user_id":actor["userId"],"qty":qty,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"NOT_CUTTING_TOOL"}})
            conn.execute("COMMIT"); return 400, {"error": f"Item {item['id']} is not a cutting tool.", "movementId": mid}
        if not operator:
            mid = log_movement(conn, {"event_type":"ISSUE_TOOL","item_id":item["id"],"actor_user_id":actor["userId"],"qty":qty,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"OPERATOR_NOT_FOUND","operatorCode":operator_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Operator/badge not found: {operator_code}", "movementId": mid}
        if int(operator["active"]) != 1:
            mid = log_movement(conn, {"event_type":"ISSUE_TOOL","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":qty,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"OPERATOR_INACTIVE"}})
            conn.execute("COMMIT"); return 409, {"error": f"Operator {operator['name']} ({operator['id']}) is inactive/left. Cannot issue.", "movementId": mid}
        cur = conn.execute("UPDATE items SET stock_qty = stock_qty - ? WHERE id=? AND type='cutting_tool' AND stock_qty >= ?", (qty, item["id"], qty))
        if cur.rowcount != 1:
            fresh = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
            mid = log_movement(conn, {"event_type":"ISSUE_TOOL","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":qty,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"INSUFFICIENT_STOCK","stock_qty":(fresh["stock_qty"] if fresh else None)}})
            conn.execute("COMMIT"); return 409, {"error": f"Insufficient stock for {item['id']}. Available: {fresh['stock_qty'] if fresh else '?'}, requested: {qty}.", "movementId": mid}
        movement_id = log_movement(conn, {"event_type":"ISSUE_TOOL","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":qty,"job_id":(job["id"] if job else None),"notes":notes,"occurred_at":now_iso(),"result":"APPLIED","payload_json":{"stock_before":item["stock_qty"],"stock_after":item["stock_qty"]-qty}})
        existing = conn.execute("SELECT * FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (item["id"], operator["id"], (job["id"] if job else None), (job["id"] if job else None))).fetchone()
        if existing:
            conn.execute("UPDATE tool_custody SET qty_out = qty_out + ? WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (qty, item["id"], operator["id"], (job["id"] if job else None), (job["id"] if job else None)))
        else:
            conn.execute("INSERT INTO tool_custody (item_id,operator_id,job_id,qty_out) VALUES (?,?,?,?)", (item["id"], operator["id"], (job["id"] if job else None), qty))
        conn.execute("COMMIT")
        fresh = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
        low = int(fresh["stock_qty"]) <= int(fresh["min_qty"])
        return 200, {"ok": True, "movementId": movement_id, "message": f"Issued {qty} x {item['id']} to {operator['name']} ({operator['id']}).", "warning": (f"Low stock: {fresh['stock_qty']} remaining (min {fresh['min_qty']})." if low else None), "item": shape_item(conn, fresh)}
    except Exception:
        conn.execute("ROLLBACK")
        raise


def return_tool(conn, body, actor):
    item_code = body.get("itemCode")
    operator_code = body.get("operatorCode")
    notes = body.get("notes")
    job_id = body.get("jobId")
    try:
        good = int(body.get("qtyGood") or 0)
        worn = int(body.get("qtyWornScrapped") or 0)
        consumed = int(body.get("qtyConsumed") or 0)
    except Exception:
        return 400, {"error": "Quantities must be non-negative integers."}
    for v in (good, worn, consumed):
        if v < 0:
            return 400, {"error": "Quantities must be non-negative integers."}
    total = good + worn + consumed
    if total <= 0:
        return 400, {"error": "Return total must be > 0."}
    conn.execute("BEGIN IMMEDIATE")
    try:
        item = get_item_by_code(conn, item_code)
        operator = get_operator_by_code(conn, operator_code)
        job = get_job_by_code(conn, job_id) if job_id else None
        if not item or item["type"] != "cutting_tool":
            mid = log_movement(conn, {"event_type":"RETURN_TOOL","actor_user_id":actor["userId"],"qty":total,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"ITEM_NOT_FOUND","itemCode":item_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Cutting tool not found: {item_code}", "movementId": mid}
        if not operator:
            mid = log_movement(conn, {"event_type":"RETURN_TOOL","item_id":item["id"],"actor_user_id":actor["userId"],"qty":total,"notes":notes,"result":"BLOCKED","payload_json":{"reason":"OPERATOR_NOT_FOUND","operatorCode":operator_code}})
            conn.execute("COMMIT"); return 404, {"error": f"Operator not found: {operator_code}", "movementId": mid}
        custody = conn.execute("SELECT * FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (item["id"], operator["id"], (job["id"] if job else None), (job["id"] if job else None))).fetchone()
        if not custody:
            custody = conn.execute("SELECT * FROM tool_custody WHERE item_id=? AND operator_id=? ORDER BY qty_out DESC", (item["id"], operator["id"])).fetchone()
        if not custody or int(custody["qty_out"]) < total:
            out = int(custody["qty_out"]) if custody else 0
            mid = log_movement(conn, {"event_type":"RETURN_TOOL","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":total,"job_id":(job["id"] if job else None),"notes":notes,"result":"BLOCKED","payload_json":{"reason":"RETURN_EXCEEDS_OUTSTANDING","outstanding":out}})
            conn.execute("COMMIT"); return 409, {"error": f"Return qty {total} exceeds outstanding {out} for {item['id']} / {operator['id']}.", "movementId": mid}
        if good > 0:
            conn.execute("UPDATE items SET stock_qty = stock_qty + ? WHERE id=?", (good, item["id"]))
        remaining = int(custody["qty_out"]) - total
        if remaining == 0:
            conn.execute("DELETE FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (custody["item_id"], custody["operator_id"], custody["job_id"], custody["job_id"]))
        else:
            conn.execute("UPDATE tool_custody SET qty_out=? WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (remaining, custody["item_id"], custody["operator_id"], custody["job_id"], custody["job_id"]))
        movement_id = log_movement(conn, {"event_type":"RETURN_TOOL","item_id":item["id"],"operator_id":operator["id"],"actor_user_id":actor["userId"],"qty":total,"job_id":(job["id"] if job else custody["job_id"]),"condition":"split","notes":notes,"occurred_at":now_iso(),"result":"APPLIED","payload_json":{"good":good,"worn_scrapped":worn,"consumed":consumed,"still_out_after":remaining}})
        conn.execute("COMMIT")
        fresh = conn.execute("SELECT * FROM items WHERE id=?", (item["id"],)).fetchone()
        return 200, {"ok": True, "movementId": movement_id, "message": f"Returned {total} x {item['id']} (good:{good}, worn/scrapped:{worn}, consumed:{consumed}, still out:{remaining}).", "item": shape_item(conn, fresh)}
    except Exception:
        conn.execute("ROLLBACK")
        raise
def undo_movement(conn, movement_id, body, actor):
    reason = str(body.get("reason") or "").strip()
    if not reason:
        return 400, {"error": "Undo reason is required (tamper-proof audit requires reason)."}
    conn.execute("BEGIN IMMEDIATE")
    try:
        original = conn.execute("SELECT * FROM movements WHERE id=?", (movement_id,)).fetchone()
        if not original:
            conn.execute("ROLLBACK"); return 404, {"error": "Movement not found."}
        original = dict(original)
        if original["result"] != "APPLIED":
            conn.execute("ROLLBACK"); return 409, {"error": "Only APPLIED movements can be undone."}
        existing_rev = conn.execute("SELECT id FROM movements WHERE reversal_of_id=? AND result='APPLIED'", (movement_id,)).fetchone()
        if existing_rev:
            conn.execute("ROLLBACK"); return 409, {"error": f"Movement {movement_id} already reversed by movement {existing_rev['id']}."}
        if original["event_type"] in ("REVERSAL", "RESERVATION_OVERRIDE", "BLOCKED_ISSUE", "RESERVATION_CREATE", "RESERVATION_CANCEL"):
            conn.execute("ROLLBACK"); return 409, {"error": f"Cannot undo event type {original['event_type']}."}

        et = original["event_type"]
        if et == "ISSUE_GAUGE":
            custody = conn.execute("SELECT * FROM gauge_custody WHERE item_id=?", (original["item_id"],)).fetchone()
            if not custody or int(custody["movement_id"]) != int(original["id"]):
                conn.execute("ROLLBACK"); return 409, {"error": "Cannot undo: current custody does not match this issue movement (already returned or changed)."}
            conn.execute("DELETE FROM gauge_custody WHERE item_id=?", (original["item_id"],))
            conn.execute("UPDATE items SET status='available' WHERE id=?", (original["item_id"],))
        elif et == "RETURN_GAUGE":
            custody = conn.execute("SELECT * FROM gauge_custody WHERE item_id=?", (original["item_id"],)).fetchone()
            if custody:
                conn.execute("ROLLBACK"); return 409, {"error": "Cannot undo return: gauge is currently issued to someone else."}
            conn.execute("UPDATE items SET status='issued' WHERE id=?", (original["item_id"],))
            conn.execute("INSERT INTO gauge_custody (item_id,operator_id,job_id,issued_at,movement_id) VALUES (?,?,?,?,?)",
                         (original["item_id"], original["operator_id"], original["job_id"], original["occurred_at"], original["related_movement_id"] or original["id"]))
        elif et == "ISSUE_TOOL":
            custody = conn.execute("SELECT * FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)",
                                   (original["item_id"], original["operator_id"], original["job_id"], original["job_id"])).fetchone()
            if not custody or int(custody["qty_out"]) < int(original["qty"] or 0):
                conn.execute("ROLLBACK"); return 409, {"error": "Cannot undo tool issue: outstanding quantity no longer matches."}
            conn.execute("UPDATE items SET stock_qty = stock_qty + ? WHERE id=?", (original["qty"], original["item_id"]))
            remaining = int(custody["qty_out"]) - int(original["qty"])
            if remaining == 0:
                conn.execute("DELETE FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (custody["item_id"], custody["operator_id"], custody["job_id"], custody["job_id"]))
            else:
                conn.execute("UPDATE tool_custody SET qty_out=? WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)", (remaining, custody["item_id"], custody["operator_id"], custody["job_id"], custody["job_id"]))
        elif et == "RETURN_TOOL":
            p = json.loads(original["payload_json"] or "{}")
            good = int(p.get("good") or 0)
            item = conn.execute("SELECT * FROM items WHERE id=?", (original["item_id"],)).fetchone()
            if good > 0 and int(item["stock_qty"]) < good:
                conn.execute("ROLLBACK"); return 409, {"error": f"Cannot undo tool return: not enough stock to remove {good} good items returned to stock."}
            if good > 0:
                conn.execute("UPDATE items SET stock_qty = stock_qty - ? WHERE id=?", (good, original["item_id"]))
            existing = conn.execute("SELECT * FROM tool_custody WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)",
                                    (original["item_id"], original["operator_id"], original["job_id"], original["job_id"])).fetchone()
            if existing:
                conn.execute("UPDATE tool_custody SET qty_out = qty_out + ? WHERE item_id=? AND operator_id=? AND ((job_id IS NULL AND ? IS NULL) OR job_id = ?)",
                               (original["qty"], original["item_id"], original["operator_id"], original["job_id"], original["job_id"]))
            else:
                conn.execute("INSERT INTO tool_custody (item_id,operator_id,job_id,qty_out) VALUES (?,?,?,?)", (original["item_id"], original["operator_id"], original["job_id"], original["qty"]))
        elif et == "SEND_FOR_CALIBRATION":
            custody = conn.execute("SELECT * FROM gauge_custody WHERE item_id=?", (original["item_id"],)).fetchone()
            if custody:
                conn.execute("ROLLBACK"); return 409, {"error": "Cannot undo: gauge is currently issued."}
            conn.execute("UPDATE items SET status='available' WHERE id=?", (original["item_id"],))
        else:
            conn.execute("ROLLBACK"); return 400, {"error": f"Undo not supported for event type {et}."}

        reversal_id = log_movement(conn, {
            "event_type": "REVERSAL", "item_id": original["item_id"], "operator_id": original["operator_id"],
            "actor_user_id": actor["userId"], "qty": original["qty"], "job_id": original["job_id"],
            "condition": original["condition"], "notes": f"REVERSAL of movement #{original['id']}: {reason}",
            "occurred_at": now_iso(), "related_movement_id": original["id"], "reversal_of_id": original["id"],
            "result": "APPLIED", "payload_json": {"reversed_event_type": et, "reason": reason},
        })
        conn.execute("COMMIT")
        return 200, {"ok": True, "reversalId": reversal_id, "message": f"Movement #{original['id']} reversed by #{reversal_id}. Original remains in audit log."}
    except Exception:
        conn.execute("ROLLBACK")
        raise

def parse_business_timestamp(value):
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Timestamp is required.")
    raw = raw.replace(" ", "T")
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        ist = timezone(timedelta(hours=5, minutes=30))
        parsed = parsed.replace(tzinfo=ist)
    return parsed


def create_reservation(conn, body, actor):
    item_code = body.get("itemCode")
    operator_code = body.get("operatorCode")
    job_id = body.get("jobId")
    notes = body.get("notes")
    try:
        from_dt = parse_business_timestamp(body.get("fromTs"))
        to_dt = parse_business_timestamp(body.get("toTs"))
    except Exception as exc:
        return 400, {"error": f"Invalid from/to timestamp. Use ISO format like 2026-11-11T06:00:00+05:30. Detail: {exc}"}
    if from_dt >= to_dt:
        return 400, {"error": "Reservation 'from' time must be before 'to' time."}

    conn.execute("BEGIN IMMEDIATE")
    try:
        item = get_item_by_code(conn, item_code)
        operator = get_operator_by_code(conn, operator_code)
        job = get_job_by_code(conn, job_id) if job_id else None
        if not item or item["type"] != "gauge":
            conn.execute("ROLLBACK")
            return 404, {"error": f"Gauge not found: {item_code}"}
        if not operator or int(operator["active"]) != 1:
            conn.execute("ROLLBACK")
            return 409, {"error": f"Reservation requires an active operator/badge: {operator_code}"}
        overlapping = []
        for row in conn.execute("SELECT * FROM reservations WHERE item_id=? AND status='active'", (item["id"],)).fetchall():
            existing_from = parse_business_timestamp(row["from_ts"])
            existing_to = parse_business_timestamp(row["to_ts"])
            if from_dt < existing_to and to_dt > existing_from:
                overlapping.append(dict(row))
        if overlapping:
            conn.execute("ROLLBACK")
            return 409, {"error": f"Reservation overlaps an existing active reservation for {item['id']}.", "conflicts": overlapping}
        from_text = from_dt.isoformat(timespec="seconds")
        to_text = to_dt.isoformat(timespec="seconds")
        cur = conn.execute(
            "INSERT INTO reservations (item_id,operator_id,job_id,from_ts,to_ts,status) VALUES (?,?,?,?,?,'active')",
            (item["id"], operator["id"], job["id"] if job else None, from_text, to_text),
        )
        reservation_id = cur.lastrowid
        log_movement(conn, {
            "event_type": "RESERVATION_CREATE", "item_id": item["id"], "operator_id": operator["id"],
            "actor_user_id": actor["userId"], "qty": 1, "job_id": job["id"] if job else None,
            "notes": notes or f"Reserved {item['id']} for {operator['name']} ({operator['id']})",
            "occurred_at": now_iso(), "result": "APPLIED",
            "payload_json": {"reservation_id": reservation_id, "from_ts": from_text, "to_ts": to_text},
        })
        conn.execute("COMMIT")
        return 200, {"ok": True, "reservationId": reservation_id, "message": f"Reserved {item['id']} for {operator['name']} ({operator['id']})."}
    except Exception:
        conn.execute("ROLLBACK")
        raise


def cancel_reservation(conn, reservation_id, body, actor):
    reason = str(body.get("reason") or "").strip() or "Reservation cancelled"
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            return 404, {"error": "Reservation not found."}
        if row["status"] != "active":
            conn.execute("ROLLBACK")
            return 409, {"error": f"Reservation is already {row['status']}."}
        conn.execute("UPDATE reservations SET status='cancelled' WHERE id=?", (reservation_id,))
        log_movement(conn, {
            "event_type": "RESERVATION_CANCEL", "item_id": row["item_id"], "operator_id": row["operator_id"],
            "actor_user_id": actor["userId"], "qty": 1, "job_id": row["job_id"],
            "notes": f"Cancelled reservation #{reservation_id}: {reason}",
            "occurred_at": now_iso(), "result": "APPLIED",
            "payload_json": {"reservation_id": reservation_id, "reason": reason},
        })
        conn.execute("COMMIT")
        return 200, {"ok": True, "message": f"Reservation #{reservation_id} cancelled. Audit entry added."}
    except Exception:
        conn.execute("ROLLBACK")
        raise


class Handler(BaseHTTPRequestHandler):
    server_version = "ToolRoom/1.0"

    def log_message(self, fmt, *args):
        # quieter console
        pass

    def _send_static(self, path):
        # prevent path traversal
        target = (PUBLIC / path.lstrip("/")).resolve()
        if PUBLIC.resolve() not in target.parents and target != PUBLIC.resolve():
            json_response(self, 403, {"error": "Forbidden"})
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.exists():
            if path.startswith("/api/"):
                json_response(self, 404, {"error": "Not found"})
            else:
                index = PUBLIC / "index.html"
                data = index.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            return
        ctype = "text/plain; charset=utf-8"
        if target.suffix == ".html": ctype = "text/html; charset=utf-8"
        elif target.suffix == ".css": ctype = "text/css; charset=utf-8"
        elif target.suffix == ".js": ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".json": ctype = "application/json; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/health":
            return json_response(self, 200, {"ok": True, "today": TODAY_IST})
        if path == "/api/me":
            return json_response(self, 200, {"user": get_auth_user(self), "today": TODAY_IST})
        if path == "/api/items":
            with db_lock:
                items = [shape_item(conn, r) for r in conn.execute("SELECT * FROM items ORDER BY id").fetchall()]
            return json_response(self, 200, {"today": TODAY_IST, "items": items})
        if path == "/api/operators":
            with db_lock:
                ops = rows_to_dicts(conn.execute("SELECT id,name,active,left_at FROM users WHERE role='operator' ORDER BY id").fetchall())
            return json_response(self, 200, {"operators": ops})
        if path == "/api/jobs":
            with db_lock:
                jobs = rows_to_dicts(conn.execute("SELECT * FROM jobs ORDER BY id").fetchall())
            return json_response(self, 200, {"jobs": jobs})
        if path == "/api/reservations":
            with db_lock:
                rows = rows_to_dicts(conn.execute("""SELECT r.*, i.description as item_description, u.name as operator_name
                    FROM reservations r JOIN items i ON i.id=r.item_id JOIN users u ON u.id=r.operator_id ORDER BY r.from_ts""").fetchall())
            return json_response(self, 200, {"reservations": rows})
        if path == "/api/movements":
            qs = parse_qs(parsed.query)
            try:
                limit = min(int(qs.get("limit", ["100"])[0]), 500)
            except Exception:
                limit = 100
            with db_lock:
                rows = rows_to_dicts(conn.execute("""
                    SELECT m.*, i.description as item_description, i.type as item_type, u.name as operator_name, a.name as actor_name
                    FROM movements m
                    LEFT JOIN items i ON i.id=m.item_id
                    LEFT JOIN users u ON u.id=m.operator_id
                    LEFT JOIN users a ON a.id=m.actor_user_id
                    ORDER BY m.id DESC LIMIT ?""", (limit,)).fetchall())
            return json_response(self, 200, {"movements": rows})
        if path == "/api/dashboard":
            with db_lock:
                data = dashboard_data(conn)
            return json_response(self, 200, data)
        if path == "/api/audit/verify":
            with db_lock:
                result = verify_audit_chain(conn)
            return json_response(self, 200, result)
        if path == "/api/audit.csv":
            with db_lock:
                rows = rows_to_dicts(conn.execute("""
                    SELECT m.*, i.description as item_description, u.name as operator_name, a.name as actor_name
                    FROM movements m
                    LEFT JOIN items i ON i.id=m.item_id
                    LEFT JOIN users u ON u.id=m.operator_id
                    LEFT JOIN users a ON a.id=m.actor_user_id
                    ORDER BY m.id ASC""").fetchall())
            import csv
            import io
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=[
                "id", "occurred_at", "event_type", "item_id", "item_description", "operator_id",
                "operator_name", "actor_user_id", "actor_name", "qty", "job_id", "condition",
                "notes", "result", "reversal_of_id", "prev_hash", "entry_hash",
            ])
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in writer.fieldnames})
            body = buf.getvalue().encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="toolroom-audit.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/stillout.csv":
            import csv
            import io
            with db_lock:
                data = dashboard_data(conn)
            rows = []
            for i in data["stillOutGauges"]:
                custody = i.get("custody") or {}
                flags = []
                if int(custody.get("operator_active") or 0) == 0:
                    flags.append("INACTIVE_HOLDER")
                if i.get("calibration") and i["calibration"].get("expired"):
                    flags.append("EXPIRED_WHILE_OUT")
                if not custody.get("job_id"):
                    flags.append("NO_JOB")
                rows.append({
                    "item_id": i["id"], "description": i["description"], "type": "gauge",
                    "qty_out": 1, "operator_id": custody.get("operator_id") or "",
                    "operator_name": custody.get("operator_name") or "",
                    "job_id": custody.get("job_id") or "", "issued_at": custody.get("issued_at") or "",
                    "flags": ", ".join(flags) or "OK",
                })
            for t in data["stillOutTools"]:
                rows.append({
                    "item_id": t["item_id"], "description": t.get("description") or "",
                    "type": "cutting_tool", "qty_out": t["qty_out"],
                    "operator_id": t["operator_id"], "operator_name": t.get("operator_name") or "",
                    "job_id": t.get("job_id") or "", "issued_at": "",
                    "flags": "INACTIVE_HOLDER" if int(t.get("operator_active") or 0) == 0 else "STILL_OUT",
                })
            buf = io.StringIO()
            fieldnames = ["item_id", "description", "type", "qty_out", "operator_id", "operator_name", "job_id", "issued_at", "flags"]
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
            body = buf.getvalue().encode("utf-8-sig")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="toolroom-still-out.csv"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/api/impact/"):
            item_id = path.split("/api/impact/", 1)[1]
            with db_lock:
                item = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if not item:
                    return json_response(self, 404, {"error": "Item not found."})
                movements = rows_to_dicts(conn.execute("""
                    SELECT m.*, u.name as operator_name, a.name as actor_name, j.machine, j.part_no
                    FROM movements m
                    LEFT JOIN users u ON u.id=m.operator_id
                    LEFT JOIN users a ON a.id=m.actor_user_id
                    LEFT JOIN jobs j ON j.id=m.job_id
                    WHERE m.item_id=? ORDER BY m.occurred_at ASC, m.id ASC""", (item_id,)).fetchall())
                jobs_touched = rows_to_dicts(conn.execute("""
                    SELECT DISTINCT m.job_id, j.machine, j.part_no, MIN(m.occurred_at) as first_touched, MAX(m.occurred_at) as last_touched
                    FROM movements m LEFT JOIN jobs j ON j.id=m.job_id
                    WHERE m.item_id=? AND m.job_id IS NOT NULL
                    GROUP BY m.job_id, j.machine, j.part_no""", (item_id,)).fetchall())
                payload = {"item": shape_item(conn, item), "movements": movements, "jobsTouched": jobs_touched}
            return json_response(self, 200, payload)

        # static / SPA
        if path == "/":
            return self._send_static("/index.html")
        return self._send_static(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            body = read_json(self)
        except Exception:
            return json_response(self, 400, {"error": "Invalid JSON body."})

        if path == "/api/login":
            pin = str(body.get("pin") or "").strip()
            with db_lock:
                user = conn.execute("SELECT * FROM users WHERE role IN ('keeper','supervisor','quality') AND pin=? AND active=1", (pin,)).fetchone()
            if not user:
                return json_response(self, 401, {"error": "Invalid PIN."})
            token = secrets.token_hex(16)
            sessions[token] = {"userId": user["id"], "role": user["role"], "name": user["name"]}
            return json_response(self, 200, {"token": token, "user": {"id": user["id"], "name": user["name"], "role": user["role"]}})

        if path == "/api/logout":
            token = self.headers.get("Authorization", "").replace("Bearer ", "").strip()
            if token:
                sessions.pop(token, None)
            return json_response(self, 200, {"ok": True})

        if path == "/api/scan":
            with db_lock:
                status, payload = handle_scan(conn, body)
            return json_response(self, status, payload)

        if path == "/api/gauges/issue":
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            with db_lock:
                status, payload = issue_gauge(conn, body, actor)
            return json_response(self, status, payload)

        if path == "/api/gauges/return":
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            with db_lock:
                status, payload = return_gauge(conn, body, actor)
            return json_response(self, status, payload)

        if path == "/api/tools/issue":
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            with db_lock:
                status, payload = issue_tool(conn, body, actor)
            return json_response(self, status, payload)

        if path == "/api/tools/return":
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            with db_lock:
                status, payload = return_tool(conn, body, actor)
            return json_response(self, status, payload)

        if path.startswith("/api/movements/") and path.endswith("/undo"):
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            try:
                movement_id = int(path.split("/api/movements/")[1].split("/undo")[0])
            except Exception:
                return json_response(self, 400, {"error": "Invalid movement id."})
            with db_lock:
                status, payload = undo_movement(conn, movement_id, body, actor)
            return json_response(self, status, payload)

        if path == "/api/reservations":
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            with db_lock:
                status, payload = create_reservation(conn, body, actor)
            return json_response(self, status, payload)

        if path.startswith("/api/reservations/") and path.endswith("/cancel"):
            actor = require_role(self, ["keeper", "supervisor", "quality"])
            if not actor: return
            try:
                reservation_id = int(path.split("/api/reservations/")[1].split("/cancel")[0])
            except Exception:
                return json_response(self, 400, {"error": "Invalid reservation id."})
            with db_lock:
                status, payload = cancel_reservation(conn, reservation_id, body, actor)
            return json_response(self, status, payload)

        return json_response(self, 404, {"error": "Not found"})


def run():
    global conn
    conn = get_db()
    init_schema(conn)
    seed_if_empty(conn)
    backfill_audit_hashes(conn)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Tool Room app running on http://{HOST}:{PORT}")
    print(f"LAN access: http://<this-pc-ip>:{PORT}")
    print(f"Business today (IST): {TODAY_IST}")
    print("Press Ctrl+C to stop.")
    server.serve_forever()


if __name__ == "__main__":
    run()
