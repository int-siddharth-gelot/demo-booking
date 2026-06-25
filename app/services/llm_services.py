# ═══════════════════════════════════════════════════════════════
#  llm.py  —  The "LLM touch" layer, backed by Groq. Nothing more.
#
#  CONTRACT (read this before changing anything below):
#    • This module NEVER touches Redis, Postgres, session_store, or
#      bookings. It has no side effects at all.
#    • It NEVER decides whether a value is valid. validators.py and
#      handlers.py are still the only source of truth — every value
#      this module proposes still has to pass through the exact same
#      regex/lookup checks as before. If the LLM is wrong, the user
#      just sees the normal "invalid option" message, same as today.
#    • It fails CLOSED for normalized_value (step-local slot
#      extraction): if the API key is missing, the call times out,
#      errors, or returns garbage, normalized_value is always None
#      and the bot behaves exactly as it did before this file existed.
#    • It fails OPEN (to a cheap, dependency-free fallback) for
#      global_command ONLY: a small deterministic keyword/regex
#      matcher recognizes the most common phrasings of DEMO/FEATURES/
#      SALES/CANCEL/RESCHEDULE even with no Groq key configured. This
#      still only ever produces one of the same 5 allowed values, so
#      it's treated identically to the user typing that literal
#      keyword — same downstream code path, same validators, nothing
#      new is trusted.
#
#  Two functions are used by routes.py:
#    interpret_input(step, message)   -> understand free text  (NLU)
#    phrase_reply(canonical_reply)    -> sound like a human     (NLG)
#
#  Provider: Groq (https://console.groq.com), OpenAI-compatible API.
#  pip install groq
#  env: GROQ_API_KEY=gsk_...
#
#  UPDATE (2026-06-19):
#    • _extract_anchors() now also protects bulleted list lines
#      ("• Real-time plant monitoring") and adds a structural
#      "__BULLET_COUNT__" anchor recording how many bullet lines the
#      canonical message has. phrase_reply() checks that sentinel
#      separately from normal text anchors: if the rewrite has fewer
#      "•" characters than the original (i.e. the LLM flattened the
#      list into prose), the rewrite is rejected and the canonical,
#      already-bulleted message is returned untouched. This matters
#      for messages like MSG["features"] / MSG["welcome"], where the
#      list format itself is part of what we want users to see —
#      not just the words inside each bullet.
#    • _NLG_SYSTEM now explicitly instructs the model to preserve
#      bulleted lists as bulleted lists (same number of bullet
#      lines), so the fallback above is a safety net, not the
#      primary mechanism.
#
#  UPDATE (2026-06-19, later same day):
#    • _NLG_SYSTEM tightened. Observed failure mode: a short,
#      one-line validation error (e.g. "invalid business email")
#      was coming back from the LLM re-greeted ("Hi there...") and
#      padded with an invented justification clause ("...that way
#      I can make sure your booking goes smoothly") that wasn't in
#      the canonical text at all. The old prompt only said "don't
#      pad" in passing; it never explicitly forbade greetings on
#      non-greeting messages or invented explanations, so the model
#      treated "sound warm" as license to add both. Fixed by adding
#      explicit no-greeting / no-invented-reasons rules.
#    • phrase_reply() now also rejects a rewrite that's grown
#      significantly longer than the canonical original (>1.4x + 20
#      chars), as a hard backstop independent of the prompt — the
#      same pattern already used for bullet-count and anchor checks.
#      This catches exactly the padding behavior above even if the
#      prompt instruction alone doesn't fully stop it.
# ═══════════════════════════════════════════════════════════════

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime

from app.services.constant import IST, PROJECT_TYPES, SYSTEM_TYPES, TIME_SLOTS

log = logging.getLogger("solar_bot.llm")

try:
    from groq import Groq
    _GROQ_AVAILABLE = True
except ImportError:
    _GROQ_AVAILABLE = False
    log.warning("llm.py: 'groq' package not installed — LLM touch disabled.")

# ── Config (env vars — nothing hardcoded) ──────────────────────
# llama-3.1-8b-instant: ~560 tok/s, $0.05/$0.08 per 1M tokens — fast and
# cheap, which is what a per-message NLU/NLG classifier wants. Swap to
# llama-3.3-70b-versatile via LLM_MODEL if you want more nuance at the
# cost of latency/price.
LLM_MODEL           = os.getenv("LLM_MODEL", "llama-3.1-8b-instant")
LLM_NLU_ENABLED      = os.getenv("LLM_NLU_ENABLED", "true").lower() == "true"
LLM_NLG_ENABLED      = os.getenv("LLM_NLG_ENABLED", "true").lower() == "true"
LLM_TIMEOUT_SECONDS  = float(os.getenv("LLM_TIMEOUT_SECONDS", "6"))

# How much longer (proportionally + flat chars) a rewrite is allowed to
# grow versus the canonical original before phrase_reply() rejects it
# and reverts. Catches re-greetings / invented justification clauses
# that the prompt alone doesn't always stop. Tune if canonical messages
# in MSG are typically very short (tighten) or long (loosen).
_NLG_MAX_GROWTH_RATIO = 1.4
_NLG_MAX_GROWTH_FLAT  = 20

# Only the top-level routing keywords your routes.py already
# special-cases outside the handler dispatch table. CONFIRM/EDIT/
# SKIP/CANCEL-at-reschedule are step-local vocabulary and are
# returned as normalized_value instead, never as global_command.
_GLOBAL_COMMANDS = {"DEMO", "FEATURES", "SALES", "CANCEL", "RESCHEDULE"}

_client = None
if _GROQ_AVAILABLE and os.getenv("GROQ_API_KEY"):
    _client = Groq(
        api_key=os.getenv("GROQ_API_KEY"),
        timeout=LLM_TIMEOUT_SECONDS,
    )
else:
    log.warning(
        "llm.py: GROQ_API_KEY not set or SDK missing — running in pure "
        "deterministic mode (identical to before this file existed)."
    )


# ═══════════════════════════════════════════════════════════════
#  Low-level call — never raises, never returns partial garbage
# ═══════════════════════════════════════════════════════════════

def _call_llm(system: str, user: str, json_mode: bool = False) -> str | None:
    if _client is None:
        return None
    try:
        kwargs = {}
        if json_mode:
            # Groq's older JSON mode — requires the word "JSON" to appear
            # somewhere in the prompt, which our system prompts already do.
            kwargs["response_format"] = {"type": "json_object"}

        resp = _client.chat.completions.create(
            model=LLM_MODEL,
            max_tokens=300,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **kwargs,
        )
        return (resp.choices[0].message.content or "").strip()
    except Exception as exc:  # noqa: BLE001 — intentionally broad, this must never bubble up
        log.warning("llm.py: Groq call failed (%s) — falling back to deterministic path", exc)
        return None


def _parse_json(raw: str | None) -> dict:
    if not raw:
        return {}
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ═══════════════════════════════════════════════════════════════
#  Deterministic intent fallback
#
#  A cheap, dependency-free keyword/regex matcher for global_command
#  ONLY. Used whenever the LLM path is unavailable, disabled, or
#  returns nothing usable for this message. It never tries to guess
#  step-local normalized_value (dates, capacity, names, etc.) — that
#  stays LLM-only, fail-closed, exactly as before.
#
#  Deliberately conservative: matches on clear phrasing only. Order
#  matters — more specific intents (CANCEL/RESCHEDULE/SALES/DEMO) are
#  checked before the broader FEATURES patterns to avoid a generic
#  "what/how" question accidentally winning over a more specific ask.
# ═══════════════════════════════════════════════════════════════

_INTENT_PATTERNS: dict[str, list[str]] = {
    "CANCEL": [
        r"\bcancel\b.{0,20}\b(booking|demo|appointment|slot)\b",
        r"\b(booking|demo|appointment|slot)\b.{0,20}\bcancel\b",
        r"^\s*cancel\b",
    ],
    "RESCHEDULE": [
        r"\breschedule\b",
        r"\b(change|move|shift)\b.{0,20}\b(booking|demo|appointment|time|date|slot)\b",
    ],
    "SALES": [
        r"\b(talk|speak|connect)\b.{0,15}\b(sales|human|someone|agent|person|rep|representative)\b",
        r"\bcontact\b.{0,10}\bsales\b",
        r"\bsales\s*team\b",
    ],
    "DEMO": [
        r"\b(book|schedule|want|need|get|set\s*up)\b.{0,20}\bdemo\b",
        r"\bdemo\b.{0,20}\b(book|schedule|please)\b",
        r"^\s*demo\s*(please)?\s*$",
    ],
    "FEATURES": [
        r"\bwhat\b.{0,40}\b(do|does|offer|offers|provide|provides)\b",
        r"\bfeatures?\b",
        r"\bwhat\s+is\s+intellisolar\b",
        r"\bwhat'?s\s+intellisolar\b",
        r"\babout\b.{0,25}\b(product|platform|service|solar|company)\b",
        r"\btell\s+me\s+(about|more)\b",
        r"\bwhat\s+can\s+you\s+do\b",
        r"\bwhat\s+services?\b",
    ],
}


def _deterministic_intent(message: str) -> str | None:
    """
    Best-effort, regex-only global_command guess. NEVER raises, NEVER
    looks at session/storage. Only fires on clearly cross-cutting intent
    phrases — short step-local answers (names, numbers, dates, emails,
    "yes"/"no") simply won't match any pattern here.
    """
    text = message.strip().lower()
    if not text or len(text) > 200:
        return None

    for command, patterns in _INTENT_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, text):
                return command
    return None


# ═══════════════════════════════════════════════════════════════
#  NLU — interpret free text into what the CURRENT step expects
# ═══════════════════════════════════════════════════════════════

def _step_context(step: str) -> str | None:
    """
    Plain-English instructions for what counts as a valid
    normalized_value at this step. Returns None for steps where
    there is nothing step-specific to extract (company/designation/
    location already accept free text as-is, welcome/awaiting_choice
    have no slot, completed has no slot).
    """
    today = datetime.now(IST).strftime("%Y-%m-%d")

    project_list = ", ".join(f"{k}={v}" for k, v in PROJECT_TYPES.items())
    system_list  = ", ".join(f"{k}={v}" for k, v in SYSTEM_TYPES.items())
    time_list    = ", ".join(f"{k}={v}" for k, v in TIME_SLOTS.items())

    date_rule = (
        f"Today is {today} (IST). If the user gave a date in any natural form "
        "(e.g. 'next Monday', 'June 20th', 'tomorrow', 'day after tomorrow'), "
        "convert it to YYYY-MM-DD. Do NOT apply weekday or range rules yourself "
        "— another part of the system checks that. If you cannot confidently "
        "resolve a date, normalized_value must be null."
    )
    time_rule = (
        f"Map the user's preferred time to ONE of these option numbers, or null "
        f"if you can't tell: {time_list}"
    )

    contexts = {
        "awaiting_name": (
            "The user is being asked for their full name. Extract just the name "
            "itself (letters, spaces, hyphens, apostrophes, dots only — no "
            "extra words like 'my name is'). If no name is identifiable, null."
        ),
        "awaiting_email": (
            "The user is being asked for a business email address. Extract just "
            "the email address itself. If none is present, null."
        ),
        "awaiting_project_type": (
            f"Map the user's project description to ONE of these option numbers, "
            f"or null if you can't tell: {project_list}"
        ),
        "awaiting_system_type": (
            f"Map the user's system description to ONE of these option numbers, "
            f"or null if you can't tell: {system_list}"
        ),
        "awaiting_capacity": (
            "The user is being asked for total system capacity. normalized_value "
            "must be a plain number followed by kW, kWp, or MW (e.g. '100 kW', "
            "'2.5 MW'). If you can't confidently determine a number+unit, null."
        ),
        "awaiting_message": (
            "The user is being asked if they have requirements/questions for the "
            "demo. If they are clearly saying they have nothing to add (e.g. "
            "'no', 'none', 'nothing', 'n/a', 'not really'), normalized_value must "
            "be 'SKIP'. Otherwise normalized_value must be null (their message "
            "will be used as-is)."
        ),
        "awaiting_demo_date":       date_rule,
        "awaiting_reschedule_date": date_rule,
        "awaiting_demo_time":       time_rule,
        "awaiting_reschedule_time": time_rule,
        "confirmation": (
            "The user is being asked to confirm booking details shown above them. "
            "If they are clearly agreeing (e.g. 'yes', 'looks good', 'correct', "
            "'go ahead', 'book it'), normalized_value must be 'CONFIRM'. If they "
            "clearly want to change a detail or start over (e.g. 'no', 'change my "
            "email', 'let me edit'), normalized_value must be 'EDIT'. Do NOT use "
            "global_command for this — 'wanting to edit a detail' is not the same "
            "as cancelling the whole interaction. Otherwise null."
        ),
        "reschedule_confirmation": (
            "The user is being asked to confirm a reschedule. If they are clearly "
            "agreeing to the NEW date/time (e.g. 'yes', 'confirm', 'that works'), "
            "normalized_value must be 'CONFIRM'. If they want to keep their OLD "
            "booking and abandon the reschedule (e.g. 'no, keep my old slot', "
            "'never mind'), normalized_value must be 'CANCEL'. Otherwise null."
        ),
    }
    return contexts.get(step)


_SYSTEM_TEMPLATE = """You are a strict JSON-extraction function for a WhatsApp \
solar-demo-booking bot. You never chat, never explain, never add markdown \
fences. You respond with ONLY this JSON object, nothing else:

{{"global_command": <string or null>, "normalized_value": <string or null>}}

global_command rules:
- Set this ONLY if the user is CLEARLY trying to do one of these INSTEAD of \
answering the current question: DEMO (start a new booking), FEATURES (ask what \
the product offers), SALES (talk to a human), CANCEL (cancel an existing \
booking entirely), RESCHEDULE (change date/time of an existing booking).
- If the message is simply answering the question being asked, leave this null.
- Never guess. When unsure, null.

normalized_value rules for the CURRENT step:
{step_rule}

If there is no step rule above, normalized_value is always null — only \
consider global_command.
Respond with ONLY the JSON object."""


def interpret_input(step: str, message: str) -> dict:
    """
    Best-effort interpretation of free text. NEVER raises. NEVER touches
    storage. The caller (routes.py) decides whether/how to use the result,
    and the result still has to pass the normal validators either way.

    Tries the LLM first (if configured/enabled and confident about
    something). If the LLM path produces nothing usable — no client
    configured, NLU disabled, call failed/timed out, or it genuinely
    found nothing — falls back to a deterministic keyword/regex match
    for global_command only (see _deterministic_intent above).

    Returns: {"global_command": str|None, "normalized_value": str|None}
    """
    empty = {"global_command": None, "normalized_value": None}

    if not message.strip():
        return empty

    if LLM_NLU_ENABLED and _client is not None:
        step_rule = _step_context(step)
        system = _SYSTEM_TEMPLATE.format(step_rule=step_rule or "(none — no slot at this step)")
        user = f"Current step: {step}\nUser's raw message: {message!r}"

        data = _parse_json(_call_llm(system, user, json_mode=True))

        gc = data.get("global_command")
        gc = gc.strip().upper() if isinstance(gc, str) else None
        if gc not in _GLOBAL_COMMANDS:
            gc = None

        nv = data.get("normalized_value")
        nv = nv.strip()[:120] if isinstance(nv, str) else None
        nv = nv or None

        # Never let both fire at once — global routing takes priority.
        if gc:
            nv = None

        if gc or nv:
            return {"global_command": gc, "normalized_value": nv}
        # else: LLM ran but found nothing — fall through to deterministic path

    # LLM unavailable, disabled, or found nothing — deterministic fallback.
    # Only ever produces global_command; normalized_value (step-local slot
    # extraction) stays fail-closed and is never guessed without the LLM.
    gc = _deterministic_intent(message)
    return {"global_command": gc, "normalized_value": None}


# ═══════════════════════════════════════════════════════════════
#  NLG — rephrase a canonical reply to sound human
# ═══════════════════════════════════════════════════════════════

def _extract_anchors(text: str) -> list[str]:
    """
    Pulls out everything in `text` that MUST survive a rewrite verbatim:
    bolded reply keywords (*CONFIRM*), numbered menu option labels,
    bulleted list items, emails, dates, and times. Used as a safety net
    after rewriting.

    Bulleted lines ("• Real-time plant monitoring") get two kinds of
    protection:
      1. Each bullet's text is added as a normal anchor (the words
         themselves should still appear somewhere in the rewrite).
      2. A structural "__BULLET_COUNT__:<n>" sentinel records how many
         bullet lines existed. phrase_reply() checks this separately —
         it's not real text to search for, it's a minimum-bullet-count
         requirement so a rewrite can't flatten the list into prose
         while technically still mentioning every word.
    """
    anchors: list[str] = []

    anchors += re.findall(r"\*([A-Z][A-Z ]{1,20})\*", text)

    for line in text.splitlines():
        m = re.match(r"^\s*\d{1,2}[\s.\-]+(.+)$", line)
        if m:
            label = m.group(1).strip()
            label = label.split(" — ")[0].split(" - ")[0].strip()
            if label:
                anchors.append(label)

    # Bulleted lines must survive as a real list, not get merged into
    # a sentence — see _NLG_SYSTEM and the bullet-count check below.
    bullet_lines = [
        line.strip()[1:].strip()
        for line in text.splitlines()
        if line.strip().startswith("•")
    ]
    if bullet_lines:
        anchors += bullet_lines
        anchors.append(f"__BULLET_COUNT__:{len(bullet_lines)}")

    anchors += re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    anchors += re.findall(r"\d{4}-\d{2}-\d{2}", text)
    anchors += re.findall(r"\d{1,2}:\d{2}\s*[AP]M", text)

    return [a for a in anchors if a]


_NLG_SYSTEM = """You rewrite WhatsApp bot messages for a solar-demo-booking \
assistant called IntelliSolar. Keep the SAME facts: names, emails, numbers, \
dates, times, menu options, and reply keywords (the words in *asterisks*). \
Change ONLY the tone — sound like a warm, helpful human agent texting on \
WhatsApp, not a form. Keep WhatsApp markdown (*bold*, _italic_), and make \
sure every underscore/asterisk pair you open is also closed. \
If the original message has a bulleted list (lines starting with •), you \
MUST keep it as a bulleted list with the same number of bullet lines — \
never merge bullets into a single sentence or paragraph, and never drop a \
bullet. \
Do NOT add a greeting (e.g. "Hi", "Hello", "Hi there") unless the original \
message already contains one — mid-conversation messages like errors, \
retries, and step prompts should not be re-greeted. \
Do NOT invent new reasons, justifications, or explanations that are not in \
the original message — rephrase only what's already there. \
Keep it concise: the rewrite must not be noticeably longer than the \
original. Do not pad with extra sentences, extra clauses, or emojis beyond \
what's already there. \
Output ONLY the rewritten message, nothing else, no preamble."""


def phrase_reply(canonical_reply: str) -> str:
    """
    Rewrites a canned reply to sound conversational. Falls back to the
    original, unchanged reply if the LLM is unavailable, errors, times out,
    or the rewrite drops anything safety-critical (a menu option, a reply
    keyword, an email, a date, etc) — including collapsing a bulleted list
    into prose, or pads the message with an unrequested greeting / invented
    justification (caught via the length-growth check below).
    """
    if not LLM_NLG_ENABLED or _client is None:
        return canonical_reply

    anchors = _extract_anchors(canonical_reply)
    rewritten = _call_llm(_NLG_SYSTEM, canonical_reply, json_mode=False)

    if not rewritten:
        return canonical_reply

    # Hard backstop, independent of the prompt: reject rewrites that grew
    # noticeably longer than the original. Catches re-greetings and
    # invented justification clauses even if the model ignores the
    # explicit instructions above.
    max_len = len(canonical_reply) * _NLG_MAX_GROWTH_RATIO + _NLG_MAX_GROWTH_FLAT
    if len(rewritten) > max_len:
        log.warning(
            "llm.py: rewrite grew from %d to %d chars (max %d) — reverting to canonical reply",
            len(canonical_reply), len(rewritten), max_len,
        )
        return canonical_reply

    lowered = rewritten.lower()
    for anchor in anchors:
        if anchor.startswith("__BULLET_COUNT__:"):
            required = int(anchor.split(":", 1)[1])
            actual = rewritten.count("•")
            if actual < required:
                log.warning(
                    "llm.py: rewrite collapsed %d bullets into %d — reverting to canonical reply",
                    required, actual,
                )
                return canonical_reply
            continue
        if anchor.lower() not in lowered:
            log.warning("llm.py: rewrite dropped %r — reverting to canonical reply", anchor)
            return canonical_reply

    return rewritten