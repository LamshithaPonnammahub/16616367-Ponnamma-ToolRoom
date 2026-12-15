import json
import re
from datetime import datetime, timedelta, timezone
from db import TODAY_IST

IST = timezone(timedelta(hours=5, minutes=30))


def normalize_code(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").strip().upper())


def now_iso():
    # Real system timestamp, expressed as local offset string
    return datetime.now().astimezone().isoformat(timespec="seconds")


def today_ist():
    return TODAY_IST


def days_between(from_date, to_date):
    a = datetime.strptime(from_date, "%Y-%m-%d")
    b = datetime.strptime(to_date, "%Y-%m-%d")
    return (b - a).days


def calibration_status(calibrated_until, today=None):
    today = today or today_ist()
    if not calibrated_until:
        return {"status": "NOT_APPLICABLE", "valid": True, "dueSoon": False, "expired": False, "dueToday": False, "daysUntil": None}
    days_until = days_between(today, calibrated_until)
    expired = calibrated_until < today  # valid through end of calibrated_until day
    due_today = calibrated_until == today
    due_soon = (not expired) and days_until <= 7
    if expired:
        status = "EXPIRED"
    elif due_today:
        status = "DUE_TODAY"
    elif due_soon:
        status = "DUE_SOON"
    else:
        status = "OK"
    return {"status": status, "valid": (not expired), "dueSoon": due_soon, "expired": expired, "dueToday": due_today, "daysUntil": days_until}


def parse_iso(ts):
    # Handle +05:30 offsets
    return datetime.fromisoformat(ts)


def is_reservation_blocking(reservation, now, operator_id=None):
    from_dt = parse_iso(reservation["from_ts"])
    to_dt = parse_iso(reservation["to_ts"])
    active_window = from_dt <= now <= to_dt
    starts_soon = now < from_dt <= (now + timedelta(hours=24))
    different_operator = (reservation["operator_id"] != operator_id) if operator_id else True
    blocks = different_operator and (active_window or starts_soon)
    return {"activeWindow": active_window, "startsSoon": starts_soon, "blocks": blocks}


def safe_json(obj):
    try:
        return json.dumps(obj)
    except Exception:
        return None
