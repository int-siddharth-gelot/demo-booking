# ═══════════════════════════════════════════════════════════════
#  validators.py  —  All input validation functions
# ═══════════════════════════════════════════════════════════════

import re
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.services.constant import IST, MAX_FUTURE_DAYS


def valid_name(v: str) -> bool:
    """Allow letters, spaces, apostrophes, hyphens, dots. 2–80 chars."""
    return bool(re.match(r"^[A-Za-z\s'\-\.]{2,80}$", v.strip()))


def valid_email(v: str) -> bool:
    """Basic RFC-compliant email check with length cap."""
    s = v.strip()
    if len(s) > 254:
        return False
    return bool(re.match(r'^[\w.+\-]+@[\w\-]+\.[\w.]+$', s))


def valid_phone(v: str) -> bool:
    """E.164-ish: optional +, 10–15 digits."""
    return bool(re.match(r'^\+?\d{10,15}$', v.strip()))


def valid_capacity(v: str) -> bool:
    """
    Accepts: 100, 100 kW, 2.5 MW, 500kWp etc.
    Rejects: abc, 100abc, 0kW (zero not valid).
    """
    m = re.match(
        r'^(\d{1,6}(\.\d{1,3})?)\s*(kW|kWp|MW|kw|kwp|mw)?$',
        v.strip(),
        re.IGNORECASE,
    )
    if not m:
        return False
    return float(m.group(1)) > 0


def validate_demo_date(v: str) -> tuple[bool, str]:
    """
    Returns (is_valid, error_key).
    error_key maps to MSG dict:
        'invalid_date_format' | 'invalid_date_past' |
        'invalid_date_weekend' | 'invalid_date_too_far'

    Blocked days: Sunday (weekday == 6).
    Mon–Sat are accepted; only Sunday is blocked per business rules.
    Change `== 6` to `>= 5` to also block Saturday.
    """
    if not re.match(r'^\d{4}-\d{2}-\d{2}$', v.strip()):
        return False, "invalid_date_format"
    try:
        chosen = date.fromisoformat(v.strip())
    except ValueError:
        return False, "invalid_date_format"

    today = _today_ist()

    if chosen < today:
        return False, "invalid_date_past"

    # Block Sunday only (weekday 6).
    # To also block Saturday change `== 6` to `>= 5`.
    if chosen.weekday() == 6:
        return False, "invalid_date_weekend"

    if chosen > today + timedelta(days=MAX_FUTURE_DAYS):
        return False, "invalid_date_too_far"

    return True, ""


def _today_ist() -> date:
    from datetime import datetime
    return datetime.now(IST).date()