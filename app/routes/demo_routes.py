import json
import logging
from typing import Optional, Union

from fastapi import APIRouter
from pydantic import BaseModel, field_validator

from app.services.constant import GREETINGS, LATE_STEPS, MSG
from app.services.handler import (
    HANDLERS,
    handle_cancel_keyword,
    handle_demo_keyword,
    handle_features_keyword,
    handle_sales_keyword,
    handle_reschedule_keyword,
)
# ── LLM TOUCH (NEW) ─────────────────────────────────────────────
# Pure NLU + NLG helpers. They never touch storage and never decide
# validity — see app/services/llm.py for the full contract.
from app.services.llm_services import interpret_input, phrase_reply

log    = logging.getLogger("solar_bot.routes.demo")
router = APIRouter(tags=["Demo Booking"])

_GREETING_RESET_STEPS = {"welcome", "awaiting_choice"}


# ── Models ────────────────────────────────────────────────────

class StepRequest(BaseModel):
    phone:          str
    message:        str
    current_step:   Optional[str]              = "welcome"
    session_data:   Optional[Union[str, dict]] = "{}"
    active_booking: Optional[Union[str, dict]] = None

    @field_validator("phone", mode="before")
    @classmethod
    def clean_phone(cls, v):
        if not v:
            raise ValueError("phone is required")
        return str(v).strip()

    @field_validator("message", mode="before")
    @classmethod
    def clean_message(cls, v):
        return str(v).strip() if v else ""

    @field_validator("current_step", mode="before")
    @classmethod
    def clean_step(cls, v):
        return v if v else "welcome"

    @field_validator("session_data", mode="before")
    @classmethod
    def coerce_session_data(cls, v):
        if v is None:
            return "{}"
        if isinstance(v, dict):
            return json.dumps(v)
        return v

    @field_validator("active_booking", mode="before")
    @classmethod
    def coerce_active_booking(cls, v):
        if not v:
            return None
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                return parsed if parsed.get("demo_date") else None
            except Exception:
                return None
        if isinstance(v, dict):
            return v if v.get("demo_date") else None
        return None

class StepResponse(BaseModel):
    phone:        str
    reply:        str
    next_step:    str
    session_data: str
    is_completed: bool
    is_error:     bool
    full_name:    str = ""
    email:        str = ""
    company_name: str = ""
    designation:  str = ""
    location:     str = ""
    project_type: str = ""
    system_type:  str = ""
    capacity:     str = ""
    requirements: str = ""
    demo_date:    str = ""
    demo_time:    str = ""
    phone_number: str = ""


# ── Route ─────────────────────────────────────────────────────

@router.post("/step", response_model=StepResponse)
async def process_step(req: StepRequest):

    phone          = req.phone
    message        = req.message
    msg_upper      = message.upper()
    current_step   = req.current_step or "welcome"
    active_booking = req.active_booking  # dict | None — from Postgres via n8n

    log.info("← phone=…%s  step=%-22s  msg=%r  has_booking=%s",
             phone[-4:], current_step, message[:50], bool(active_booking))

    # ── Parse session ─────────────────────────────────────────
    try:
        raw     = req.session_data
        session = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:
        log.warning("Could not parse session_data — defaulting to {}")
        session = {}

    # ── Empty / media message ─────────────────────────────────
    if not message:
        return _build(phone, MSG["empty_message"], current_step, session, False, True)

    # ── LLM TOUCH #1 — understand free text (NEW) ──────────────
    # interpret_input ONLY proposes a value. It cannot write to the
    # DB/session and it never overrides a validator. Everything below
    # this block runs through the EXACT same code path as before:
    #   - global_command (if any) becomes msg_upper, so "I'd like to
    #     cancel my booking" hits the same handle_cancel_keyword
    #     branch as someone typing "CANCEL" literally.
    #   - normalized_value (if any) becomes message/msg_upper, so
    #     "I'd say residential, around 100kW" still has to pass
    #     PROJECT_TYPES.get(...) / valid_capacity(...) exactly as if
    #     you'd typed "1" / "100 kW" yourself.
    # If the LLM is down, disabled, or unsure, both are None and
    # behavior is byte-for-byte identical to before this block existed.
    nlu = interpret_input(current_step, message)
    global_command   = nlu.get("global_command")
    normalized_value = nlu.get("normalized_value")

    if global_command:
        msg_upper = global_command
    elif normalized_value:
        message   = normalized_value
        msg_upper = normalized_value.upper()
    # ── END LLM TOUCH #1 ────────────────────────────────────────

    # ── CANCEL ────────────────────────────────────────────────
    if msg_upper == "CANCEL" and current_step != "completed":
        reply, next_step, session, done, err = \
            handle_cancel_keyword(phone, current_step, session, active_booking)
        return _build(phone, reply, next_step, session, done, err)

    # ── RESCHEDULE ────────────────────────────────────────────
    if msg_upper == "RESCHEDULE":
        reply, next_step, session, done, err = \
            handle_reschedule_keyword(phone, session, active_booking)
        return _build(phone, reply, next_step, session, done, err)

    # ── DEMO / FEATURES / SALES ───────────────────────────────
    if msg_upper in ("DEMO", "FEATURES", "SALES") and current_step not in LATE_STEPS:
        if msg_upper == "DEMO":
            reply, next_step, session, done, err = \
                handle_demo_keyword(phone, session, active_booking)
        elif msg_upper == "FEATURES":
            reply, next_step, session, done, err = handle_features_keyword()
        else:
            reply, next_step, session, done, err = handle_sales_keyword()
        return _build(phone, reply, next_step, session, done, err)

    # ── Greeting restart ──────────────────────────────────────
    if current_step in _GREETING_RESET_STEPS and msg_upper in GREETINGS:
        return _build(phone, MSG["welcome"], "awaiting_choice", {}, False, False)

    # ── Step dispatch ─────────────────────────────────────────
    handler = HANDLERS.get(current_step)

    if handler is None:
        log.error("Unknown step '%s' for phone=…%s — resetting", current_step, phone[-4:])
        return _build(phone, MSG["welcome"], "awaiting_choice", {}, False, True)

    reply, next_step, session, done, err = handler(message, msg_upper, phone, session)
    log.info("→ next=%-22s  completed=%s  error=%s", next_step, done, err)
    return _build(phone, reply, next_step, session, done, err)


# ── Builder ───────────────────────────────────────────────────

def _build(phone, reply, next_step, session, completed, is_error):
    # ── LLM TOUCH #2 — sound human (NEW) ────────────────────────
    # Single choke point: every reply this API ever sends passes
    # through here, so this is the only place phrase_reply needs to
    # be called. It rewrites tone only; if it can't verify every
    # menu option / keyword / email / date survived the rewrite, it
    # silently returns `reply` unchanged. Disable anytime by setting
    # LLM_NLG_ENABLED=false — nothing else in this function changes.
    reply = phrase_reply(reply)
    # ── END LLM TOUCH #2 ─────────────────────────────────────────

    return StepResponse(
        phone        = phone,
        reply        = reply,
        next_step    = next_step,
        session_data = json.dumps(session, ensure_ascii=False),
        is_completed = completed,
        is_error     = is_error,
        full_name    = session.get("full_name",    ""),
        email        = session.get("email",        ""),
        company_name = session.get("company_name", ""),
        designation  = session.get("designation",  ""),
        location     = session.get("location",     ""),
        project_type = session.get("project_type", ""),
        system_type  = session.get("system_type",  ""),
        capacity     = session.get("capacity",     ""),
        requirements = session.get("requirements", ""),
        demo_date    = session.get("demo_date",    ""),
        demo_time    = session.get("demo_time",    ""),
        phone_number = session.get("phone_number", phone),
    )