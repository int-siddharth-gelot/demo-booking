# ═══════════════════════════════════════════════════════════════
#  handlers.py  —  One function per conversation step
#
#  Each handler receives (message, msg_upper, phone, session)
#  and returns (reply, next_step, session, is_completed, is_error)
#
#  The dispatch table at the bottom maps step name → handler.
#
#  FIX (2026-06-09):
#    • Added "welcome" to HANDLERS so an unknown/reset step no
#      longer falls through to the None-handler error branch and
#      shows a spurious welcome reset mid-booking.
#
#  FIX (2026-06-19):
#    • _get_booking() now treats a booking whose demo_date (and,
#      if today, demo_time window) has already passed as if it
#      doesn't exist. Previously a missed/expired booking would
#      permanently block DEMO with "you already have a booking"
#      and RESCHEDULE would offer to reschedule a dead slot —
#      with no way out except CANCEL. Every caller of
#      _get_booking() (DEMO/CANCEL/RESCHEDULE keywords, and the
#      "completed" step reminder) gets this for free since it's
#      the single choke point.
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations
import re
from datetime import datetime
from typing import Callable

from app.services.constant import (
    IST, MSG, PROJECT_TYPES, SYSTEM_TYPES, TIME_SLOTS,
    REQUIREMENTS_MAX_LEN, GREETINGS,
)
from app.services.validators import valid_name, valid_email, valid_capacity, validate_demo_date
from app.services import session_store as _ss

# ── Type alias ────────────────────────────────────────────────
HandlerResult = tuple[str, str, dict, bool, bool]
# (reply, next_step, session, is_completed, is_error)


# ── Shared helpers ────────────────────────────────────────────

def _err(reply: str, step: str, session: dict) -> HandlerResult:
    return reply, step, session, False, True


def _ok(reply: str, step: str, session: dict, completed: bool = False) -> HandlerResult:
    return reply, step, session, completed, False


# Matches the end-time half of a TIME_SLOTS value, e.g.
# "10:00 - 10:30 AM" -> ("10:30", "AM")  /  "12:30 - 1:00  PM" -> ("1:00", "PM")
_END_TIME_RE = re.compile(r"-\s*(\d{1,2}:\d{2})\s*([AP]M)", re.IGNORECASE)


def _booking_is_past(booking: dict) -> bool:
    """
    True if this booking's demo_date has already passed, OR it's today
    but the slot's end time has already passed. False (treat as still
    active) for anything we can't confidently parse — never block a
    legitimate booking due to a formatting quirk.
    """
    demo_date_str = (booking or {}).get("demo_date", "")
    if not demo_date_str:
        return False

    try:
        demo_date = datetime.strptime(demo_date_str, "%Y-%m-%d").date()
    except ValueError:
        return False

    now = datetime.now(IST)
    today = now.date()

    if demo_date < today:
        return True
    if demo_date > today:
        return False

    # Same day — only count it as past once the slot's end time has gone by.
    demo_time_str = (booking or {}).get("demo_time", "")
    match = _END_TIME_RE.search(demo_time_str)
    if not match:
        return False  # can't parse precisely — don't block today's booking

    try:
        end_dt = datetime.strptime(
            f"{demo_date_str} {match.group(1)} {match.group(2).upper()}",
            "%Y-%m-%d %I:%M %p",
        ).replace(tzinfo=IST)
    except ValueError:
        return False

    return now > end_dt


def _get_booking(phone: str, active_booking: dict | None = None) -> dict | None:
    """
    Check for an existing, still-relevant booking.

    Priority:
      1. In-memory / Redis store  (fastest, always up-to-date for live sessions)
      2. active_booking passed in from n8n Postgres query
         (covers server restarts where the in-memory store is empty)

    active_booking is the row returned by "Postgres: get active booking" in n8n.
    It is {} (empty dict) when no active booking exists in Postgres.

    A booking whose date/time has already passed (missed demo) is treated
    as if it doesn't exist — and, if found in the in-memory store, is
    cleaned up so it doesn't keep blocking future requests. The Postgres
    row itself isn't touched here; n8n/Postgres status should still be
    updated separately if you want it marked "missed" for reporting.
    """
    # 1. Check in-memory / Redis first
    stored = _ss.store.get_booking(phone)
    if stored:
        if _booking_is_past(stored):
            _ss.store.delete_booking(phone)
            return None
        return stored

    # 2. Fall back to the Postgres row n8n already fetched
    if active_booking and active_booking.get("demo_date"):
        if _booking_is_past(active_booking):
            return None
        # Warm the in-memory store so subsequent calls in this
        # request chain don't re-hit this fallback path.
        _ss.store.save_booking(phone, active_booking)
        return active_booking

    return None


# ═══════════════════════════════════════════════════════════════
#  Keyword handlers  (DEMO / FEATURES / SALES / CANCEL / RESCHEDULE)
# ═══════════════════════════════════════════════════════════════

def handle_demo_keyword(phone: str, session: dict,
                        active_booking: dict | None = None) -> HandlerResult:
    existing = _get_booking(phone, active_booking)
    if existing:
        reply = MSG["duplicate_booking"].format(
            demo_date=existing.get("demo_date", "N/A"),
            demo_time=existing.get("demo_time", "N/A"),
        )
        return _err(reply, "welcome", {})
    return _ok(MSG["demo_start"], "awaiting_name", {})


def handle_features_keyword() -> HandlerResult:
    return _ok(MSG["features"], "welcome", {})


def handle_sales_keyword() -> HandlerResult:
    return _ok(MSG["sales"], "welcome", {})


def handle_cancel_keyword(phone: str, current_step: str, session: dict,
                          active_booking: dict | None = None) -> HandlerResult:
    store = _ss.store
    existing = _get_booking(phone, active_booking)
    if current_step == "completed" or existing:
        store.delete_booking(phone)
        store.clear(phone)
        return _ok(MSG["cancelled"], "welcome", {})
    store.clear(phone)
    return _ok(MSG["cancel_no_booking"], "welcome", {})


def handle_reschedule_keyword(phone: str, session: dict,
                              active_booking: dict | None = None) -> HandlerResult:
    existing = _get_booking(phone, active_booking)
    if not existing:
        return _err(MSG["reschedule_no_booking"], "welcome", {})

    new_session = dict(existing)
    new_session["is_reschedule"] = True
    new_session["old_date"] = existing.get("demo_date", "")
    new_session["old_time"] = existing.get("demo_time", "")
    new_session["demo_date"] = ""
    new_session["demo_time"] = ""

    reply = MSG["reschedule_start"].format(
        demo_date=existing.get("demo_date", "N/A"),
        demo_time=existing.get("demo_time", "N/A"),
    )
    return _ok(reply, "awaiting_reschedule_date", new_session)


# ═══════════════════════════════════════════════════════════════
#  Per-step handlers
# ═══════════════════════════════════════════════════════════════

def handle_awaiting_choice(message: str, msg_upper: str,
                           phone: str, session: dict) -> HandlerResult:
    """
    Handles both 'welcome' and 'awaiting_choice' steps.
    Any unrecognised input → prompt the menu again.
    """
    return _err(MSG["invalid_choice"], "awaiting_choice", session)


def handle_awaiting_name(message: str, msg_upper: str,
                         phone: str, session: dict) -> HandlerResult:
    if not valid_name(message):
        reply = (
            "Please enter your full name using letters only (2–80 characters).\n\n"
            "Example: Ravi Kumar"
        )
        return _err(reply, "awaiting_name", session)
    session["full_name"] = message.strip()
    return _ok(MSG["ask_email"].format(name=message.strip()), "awaiting_email", session)


def handle_awaiting_email(message: str, msg_upper: str,
                          phone: str, session: dict) -> HandlerResult:
    if not valid_email(message):
        return _err(MSG["invalid_email"], "awaiting_email", session)
    session["email"] = message.strip().lower()
    session["phone_number"] = phone
    return _ok(MSG["ask_company"], "awaiting_company", session)


def handle_awaiting_company(message: str, msg_upper: str,
                            phone: str, session: dict) -> HandlerResult:
    if len(message.strip()) < 2:
        return _err("Please enter your company name.", "awaiting_company", session)
    session["company_name"] = message.strip()
    return _ok(MSG["ask_designation"], "awaiting_designation", session)


def handle_awaiting_designation(message: str, msg_upper: str,
                                phone: str, session: dict) -> HandlerResult:
    if len(message.strip()) < 2:
        return _err("Please enter your designation.", "awaiting_designation", session)
    session["designation"] = message.strip()
    return _ok(MSG["ask_location"], "awaiting_location", session)


def handle_awaiting_location(message: str, msg_upper: str,
                             phone: str, session: dict) -> HandlerResult:
    if len(message.strip()) < 3:
        return _err(
            "Please enter your city and location.\n\nExample: Surat, Gujarat, India",
            "awaiting_location", session,
        )
    session["location"] = message.strip()
    return _ok(MSG["ask_project_type"], "awaiting_project_type", session)


def handle_awaiting_project_type(message: str, msg_upper: str,
                                 phone: str, session: dict) -> HandlerResult:
    ptype = PROJECT_TYPES.get(message.strip())
    if not ptype:
        return _err(MSG["invalid_project_type"], "awaiting_project_type", session)
    session["project_type"] = ptype
    return _ok(MSG["ask_system_type"], "awaiting_system_type", session)


def handle_awaiting_system_type(message: str, msg_upper: str,
                                phone: str, session: dict) -> HandlerResult:
    stype = SYSTEM_TYPES.get(message.strip())
    if not stype:
        return _err(MSG["invalid_system_type"], "awaiting_system_type", session)
    session["system_type"] = stype
    return _ok(MSG["ask_capacity"], "awaiting_capacity", session)


def handle_awaiting_capacity(message: str, msg_upper: str,
                             phone: str, session: dict) -> HandlerResult:
    if not valid_capacity(message):
        return _err(MSG["invalid_capacity"], "awaiting_capacity", session)
    session["capacity"] = message.strip()
    return _ok(MSG["ask_requirements"], "awaiting_message", session)


def handle_awaiting_message(message: str, msg_upper: str,
                            phone: str, session: dict) -> HandlerResult:
    session["requirements"] = (
        "" if msg_upper == "SKIP"
        else message.strip()[:REQUIREMENTS_MAX_LEN]
    )
    return _ok(MSG["ask_demo_date"], "awaiting_demo_date", session)


def handle_awaiting_demo_date(message: str, msg_upper: str,
                              phone: str, session: dict) -> HandlerResult:
    is_valid, error_key = validate_demo_date(message.strip())
    if not is_valid:
        today_str = datetime.now(IST).strftime("%Y-%m-%d")
        reply = MSG[error_key].format(today=today_str)
        return _err(reply, "awaiting_demo_date", session)
    session["demo_date"] = message.strip()
    return _ok(MSG["ask_demo_time"], "awaiting_demo_time", session)


def handle_awaiting_demo_time(message: str, msg_upper: str,
                              phone: str, session: dict) -> HandlerResult:
    selected_time = TIME_SLOTS.get(message.strip())
    if not selected_time:
        return _err(MSG["invalid_time"], "awaiting_demo_time", session)
    session["demo_time"] = selected_time
    reply = MSG["confirmation"].format(
        full_name    = session.get("full_name",    "N/A"),
        email        = session.get("email",        "N/A"),
        phone_number = session.get("phone_number", "N/A"),
        company_name = session.get("company_name", "N/A"),
        designation  = session.get("designation",  "N/A"),
        location     = session.get("location",     "N/A"),
        project_type = session.get("project_type", "N/A"),
        system_type  = session.get("system_type",  "N/A"),
        capacity     = session.get("capacity",     "N/A"),
        requirements = session.get("requirements") or "—",
        demo_date    = session.get("demo_date",    "N/A"),
        demo_time    = session.get("demo_time",    "N/A"),
    )
    return _ok(reply, "confirmation", session)


def handle_confirmation(message: str, msg_upper: str,
                        phone: str, session: dict) -> HandlerResult:
    store = _ss.store

    if msg_upper == "CONFIRM":
        booking = {
            "full_name":    session.get("full_name",    ""),
            "email":        session.get("email",        ""),
            "phone_number": session.get("phone_number", ""),
            "company_name": session.get("company_name", ""),
            "designation":  session.get("designation",  ""),
            "location":     session.get("location",     ""),
            "project_type": session.get("project_type", ""),
            "system_type":  session.get("system_type",  ""),
            "capacity":     session.get("capacity",     ""),
            "requirements": session.get("requirements", ""),
            "demo_date":    session.get("demo_date",    ""),
            "demo_time":    session.get("demo_time",    ""),
            "booked_at":    datetime.now(IST).isoformat(),
        }
        store.save_booking(phone, booking)
        store.clear(phone)
        reply = MSG["booking_success"].format(
            demo_date=booking["demo_date"],
            demo_time=booking["demo_time"],
        )
        return _ok(reply, "completed", booking, completed=True)

    elif msg_upper == "EDIT":
        store.clear(phone)
        return _ok(
            "No problem! Let's start over.\n\nWhat is your *full name*?",
            "awaiting_name", {},
        )

    else:
        return _err(MSG["invalid_confirm"], "confirmation", session)


def handle_completed(message: str, msg_upper: str, phone: str, session: dict,
                     active_booking: dict | None = None) -> HandlerResult:
    existing = _get_booking(phone, active_booking)

    # Reschedule / edit
    if msg_upper in ("RESCHEDULE", "EDIT") and existing:
        return handle_reschedule_keyword(phone, session, active_booking)

    # Greetings → welcome menu (do NOT show booking reminder)
    if msg_upper in GREETINGS:
        return _ok(MSG["welcome"], "welcome", {})

    # Main menu keywords
    if msg_upper == "DEMO":
        return handle_demo_keyword(phone, session, active_booking)
    if msg_upper == "FEATURES":
        return handle_features_keyword()
    if msg_upper == "SALES":
        return handle_sales_keyword()

    # Unrecognised input + active (still-upcoming) booking → remind them
    if existing:
        reply = MSG["already_booked"].format(
            demo_date=existing.get("demo_date", "N/A"),
            demo_time=existing.get("demo_time", "N/A"),
        )
        return _ok(reply, "completed", session)

    # No booking at all (or it already expired/was missed) → welcome
    return _ok(MSG["welcome"], "welcome", {})


# ── Reschedule step handlers ──────────────────────────────────

def handle_awaiting_reschedule_date(
    message: str, msg_upper: str, phone: str, session: dict
) -> HandlerResult:
    is_valid, error_key = validate_demo_date(message.strip())
    if not is_valid:
        today_str = datetime.now(IST).strftime("%Y-%m-%d")
        reply = MSG[error_key].format(today=today_str)
        return _err(reply, "awaiting_reschedule_date", session)
    session["demo_date"] = message.strip()
    return _ok(MSG["reschedule_ask_time"], "awaiting_reschedule_time", session)


def handle_awaiting_reschedule_time(
    message: str, msg_upper: str, phone: str, session: dict
) -> HandlerResult:
    selected_time = TIME_SLOTS.get(message.strip())
    if not selected_time:
        return _err(MSG["invalid_time"], "awaiting_reschedule_time", session)
    session["demo_time"] = selected_time
    reply = MSG["reschedule_confirmation"].format(
        full_name    = session.get("full_name",    "N/A"),
        company_name = session.get("company_name", "N/A"),
        old_date     = session.get("old_date",     "N/A"),
        old_time     = session.get("old_time",     "N/A"),
        demo_date    = session.get("demo_date",    "N/A"),
        demo_time    = session.get("demo_time",    "N/A"),
    )
    return _ok(reply, "reschedule_confirmation", session)


def handle_reschedule_confirmation(
    message: str, msg_upper: str, phone: str, session: dict
) -> HandlerResult:
    store = _ss.store

    if msg_upper == "CONFIRM":
        booking = {
            "full_name":     session.get("full_name",    ""),
            "email":         session.get("email",        ""),
            "phone_number":  session.get("phone_number", ""),
            "company_name":  session.get("company_name", ""),
            "designation":   session.get("designation",  ""),
            "location":      session.get("location",     ""),
            "project_type":  session.get("project_type", ""),
            "system_type":   session.get("system_type",  ""),
            "capacity":      session.get("capacity",     ""),
            "requirements":  session.get("requirements", ""),
            "demo_date":     session.get("demo_date",    ""),
            "demo_time":     session.get("demo_time",    ""),
            "old_date":      session.get("old_date",     ""),
            "old_time":      session.get("old_time",     ""),
            "is_reschedule": True,
            "booked_at":     datetime.now(IST).isoformat(),
        }
        store.save_booking(phone, booking)
        store.clear(phone)
        reply = MSG["reschedule_success"].format(
            demo_date=booking["demo_date"],
            demo_time=booking["demo_time"],
        )
        return _ok(reply, "completed", booking, completed=True)

    elif msg_upper == "CANCEL":
        store.clear(phone)
        return _ok(
            "No problem! Your original booking is kept.\n\n"
            f"Date: {session.get('old_date')} at {session.get('old_time')} IST",
            "completed", {},
        )

    else:
        return _err(MSG["invalid_confirm"], "reschedule_confirmation", session)


# ═══════════════════════════════════════════════════════════════
#  Dispatch table
#
#  FIX: "welcome" is now mapped to handle_awaiting_choice so
#  that if n8n ever sends current_step="welcome" the handler
#  doesn't fall through to the None-handler error branch and
#  incorrectly reset a mid-booking conversation.
# ═══════════════════════════════════════════════════════════════

HANDLERS: dict[str, Callable] = {
    # ── FIX: explicit welcome entry ───────────────────────────
    "welcome":                   handle_awaiting_choice,   # ← ADDED
    # ─────────────────────────────────────────────────────────
    "awaiting_choice":           handle_awaiting_choice,
    "awaiting_name":             handle_awaiting_name,
    "awaiting_email":            handle_awaiting_email,
    "awaiting_company":          handle_awaiting_company,
    "awaiting_designation":      handle_awaiting_designation,
    "awaiting_location":         handle_awaiting_location,
    "awaiting_project_type":     handle_awaiting_project_type,
    "awaiting_system_type":      handle_awaiting_system_type,
    "awaiting_capacity":         handle_awaiting_capacity,
    "awaiting_message":          handle_awaiting_message,
    "awaiting_demo_date":        handle_awaiting_demo_date,
    "awaiting_demo_time":        handle_awaiting_demo_time,
    "confirmation":              handle_confirmation,
    "completed":                 handle_completed,
    "awaiting_reschedule_date":  handle_awaiting_reschedule_date,
    "awaiting_reschedule_time":  handle_awaiting_reschedule_time,
    "reschedule_confirmation":   handle_reschedule_confirmation,
}