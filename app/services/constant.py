# ═══════════════════════════════════════════════════════════════
#  constants.py  —  All static data, option maps, and copy
#  Edit this file to update options, slots, or message text.
#  No logic lives here.
#
#  UPDATE (2026-06-19):
#    • "welcome", "invalid_choice", and "features" now use a
#      consistent "• " bullet style instead of bare lines / manual
#      "|" separators, so the menu and the feature list both render
#      as clean WhatsApp lists.
#    • Removed stale "← add this" / "← add REPORT" comments that
#      were left over from an unfinished 4th menu option.
#
#  UPDATE (2026-06-19, later same day):
#    • Added "invalid_email". Previously handlers.py built this
#      error string inline instead of pulling it from MSG, which
#      made it the only validation-error message in the whole file
#      not centralized here. Functionally harmless (phrase_reply()
#      still ran on it either way), but it meant updating copy for
#      "bad email" required editing handlers.py instead of just
#      this file, like every other message in the bot.
# ═══════════════════════════════════════════════════════════════

from zoneinfo import ZoneInfo

# ── Timezone ──────────────────────────────────────────────────
IST = ZoneInfo("Asia/Kolkata")

# ── Session config ────────────────────────────────────────────
SESSION_TTL_HOURS       = 24      # Expire idle sessions after N hours
SESSION_KEY_PREFIX      = "solar:session:"
IDEMPOTENCY_KEY_PREFIX  = "solar:idem:"
IDEMPOTENCY_TTL_SECONDS = 120     # Cache response for retry safety
BOOKING_KEY_PREFIX      = "solar:booking:"
MAX_FUTURE_DAYS         = 7       # Do not allow demo dates beyond 7 days out
RATE_LIMIT_PER_MINUTE   = 20      # Max messages per phone per minute
REQUIREMENTS_MAX_LEN    = 1000

# ── Steps ─────────────────────────────────────────────────────
LATE_STEPS = {
    "confirmation",
    "awaiting_demo_date",
    "awaiting_demo_time",
    "awaiting_reschedule_date",
    "awaiting_reschedule_time",
    "reschedule_confirmation",
    "completed",
}

# ── Keyword sets ──────────────────────────────────────────────
GREETINGS = {
    "HI", "HII", "HIII", "HIIII",
    "HELLO", "HEY", "HELO",
    "NAMASTE", "NAMASKAR",
    "START", "BEGIN", "MENU", "HELP",
    "GOOD MORNING", "GOOD AFTERNOON", "GOOD EVENING",
}

# ── Selection maps ────────────────────────────────────────────
PROJECT_TYPES: dict[str, str] = {
    "1": "Residential",
    "2": "Commercial",
    "3": "Industrial",
    "4": "Utility Scale",
    "5": "EPC Company",
    "6": "Solar Developer",
}

SYSTEM_TYPES: dict[str, str] = {
    "1": "On-Grid",
    "2": "Off-Grid",
    "3": "Hybrid",
    "4": "Floating Solar",
    "5": "Rooftop Solar",
    "6": "Ground-Mounted",
}

TIME_SLOTS: dict[str, str] = {
    "1":  "10:00 - 10:30 AM",
    "2":  "10:30 - 11:00 AM",
    "3":  "11:00 - 11:30 AM",
    "4":  "11:30 - 12:00 AM",
    "5":  "12:00 - 12:30 PM",
    "6":  "12:30 - 1:00  PM",
    "7":  "1:00 - 1:30 PM",
    "8":  "1:30 - 2:00 PM",
    "9":  "2:00 - 2:30 PM",
    "10": "2:30 - 3:00 PM",
    "11": "3:00 - 3:30 PM",
}

# ── WhatsApp message templates ────────────────────────────────
MSG = {
    "welcome": (
        "Welcome to *IntelliSolar Monitoring Platform*!\n\n"
        "I can help you with:\n\n"
        "• *DEMO* — Book a product demo\n"
        "• *FEATURES* — Explore what we offer\n"
        "• *SALES* — Talk to our sales team\n\n"
        "Please reply with *DEMO*, *FEATURES*, or *SALES*."
    ),
    "invalid_choice": (
        "Invalid option. Please reply with one of:\n\n"
        "• *DEMO* — Book a product demo\n"
        "• *FEATURES* — Explore what we offer\n"
        "• *SALES* — Talk to our sales team"
    ),
    "demo_start": (
        "Great! Let's schedule your demo.\n\n"
        "What is your *full name*?\n\n"
        "_(Type *CANCEL* at any time to exit)_"
    ),
    "features": (
        "*Solar Monitoring Platform — Features*\n\n"
        "• Real-time plant monitoring\n"
        "• Remote inverter monitoring\n"
        "• Revenue & PR ratio analytics\n"
        "• Portal notifications\n\n"
        "Reply *DEMO* to book a demo or *SALES* to talk to us."
    ),
    "sales": (
        "*Talk to Sales*\n\n"
        "Our team will reach out to you shortly.\n\n"
        "sales@solarplatform.com\n\n"
        "Reply *DEMO* to book a demo instead."
    ),
    "ask_email":       "Thank you, {name}.\n\nPlease provide your *business email address*.",
    "invalid_email": (
        "Invalid email address. Please enter a valid *business email*.\n\n"
        "Example: ravi@company.com"
    ),
    "ask_company":     "Thank you.\n\nPlease provide your *company name*.",
    "ask_designation": (
        "Thank you.\n\nWhat is your *designation or job title*?\n\n"
        "Examples: Founder · Director · CEO · Plant Manager · Engineer"
    ),
    "ask_location": (
        "Please provide your *city and location*.\n\n"
        "Example: Surat, Gujarat, India"
    ),
    "ask_project_type": (
        "Please select your *project type*:\n\n"
        "1 Residential — Home solar systems\n"
        "2 Commercial — Office & retail\n"
        "3 Industrial — Factories & warehouses\n"
        "4 Utility Scale — Large scale plants\n"
        "5 EPC Company\n"
        "6 Solar Developer\n\n"
        "Reply with the number (1–6)."
    ),
    "invalid_project_type": (
        "Invalid option. Please reply with a number 1–6:\n\n"
        "1  Residential\n"
        "2  Commercial\n"
        "3  Industrial\n"
        "4  Utility Scale\n"
        "5  EPC Company\n"
        "6  Solar Developer\n\n"
        "Reply with the number (1–6)."
    ),
    "ask_system_type": (
        "Please select your *solar system type*:\n\n"
        "1  On-Grid\n"
        "2  Off-Grid\n"
        "3  Hybrid\n"
        "4  Floating Solar\n"
        "5  Rooftop Solar\n"
        "6  Ground-Mounted\n\n"
        "Reply with the number (1–6)."
    ),
    "invalid_system_type": (
        "Invalid option. Please reply with a number 1–6:\n\n"
        "1  On-Grid\n"
        "2  Off-Grid\n"
        "3  Hybrid\n"
        "4  Floating Solar\n"
        "5  Rooftop Solar\n"
        "6  Ground-Mounted\n\n"
        "Reply with the number (1–6)."
    ),
    "ask_capacity": (
        "What is the *total system capacity*?\n\n"
        "Please enter a number followed by the unit.\n"
        "Examples: *100 kW*  ·  *2.5 MW*  ·  *500 kWp*"
    ),
    "invalid_capacity": (
        "Invalid format. Please enter a number followed by the unit.\n\n"
        "Examples:\n"
        "• 100 kW\n"
        "• 2.5 MW\n"
        "• 500 kWp\n\n"
        "What is the total system capacity?"
    ),
    "ask_requirements": (
        "Please share a *brief message* about your requirements "
        "or any specific questions for the demo.\n\n"
        "_(Or type *SKIP* to continue.)_"
    ),
    "ask_demo_date": (
        "What *date* would you prefer for the demo?\n\n"
        "Please enter in *YYYY-MM-DD* format.\n"
        "Example: 2026-06-20\n\n"
        "_(Mon–Sat only. Up to 7 days ahead.)_"
    ),
    "invalid_date_format": (
        "Invalid date format. Please use *YYYY-MM-DD*.\n\n"
        "Example: 2026-06-20"
    ),
    "invalid_date_past": (
        "That date has already passed.\n"
        "Today is *{today}*. Please choose a future date.\n\n"
        "Example: 2026-06-20"
    ),
    "invalid_date_weekend": (
        "That falls on a Sunday. Please choose a *weekday* (Mon–Sat).\n\n"
        "Example: 2026-06-20"
    ),
    "invalid_date_too_far": (
        "Please choose a date within the next 7 days.\n\n"
        "Example: 2026-06-20"
    ),
    "ask_demo_time": (
        "What *time* would you prefer? *(IST)*\n\n"
        "1   10:00 AM\n"
        "2   10:30 AM\n"
        "3   11:00 AM\n"
        "4   11:30 AM\n"
        "5   12:00 PM\n"
        "6   12:30 PM\n"
        "7   1:00 PM\n"
        "8   1:30 PM\n"
        "9   2:00 PM\n"
        "10  2:30 PM\n"
        "11  3:00 PM\n\n"
        "Reply with the number (1–11)."
    ),
    "invalid_time": (
        "Invalid option. Please reply with a number 1–11:\n\n"
        "1  10:00 AM   2  10:30 AM   3  11:00 AM\n"
        "4  11:30 AM   5  12:00 PM   6  12:30 PM\n"
        "7   1:00 PM   8   1:30 PM   9   2:00 PM\n"
        "10  2:30 PM   11  3:00 PM\n\n"
        "Reply with the number (1–11)."
    ),
    "confirmation": (
        "*Please confirm your details:*\n\n"
        "Name: {full_name}\n"
        "Email: {email}\n"
        "Phone: {phone_number}\n"
        "Company: {company_name}\n"
        "Role: {designation}\n"
        "Location: {location}\n"
        "Project Type: {project_type}\n"
        "System Type: {system_type}\n"
        "Capacity: {capacity}\n"
        "Requirements: {requirements}\n"
        "Demo Date: {demo_date}\n"
        "Demo Time: {demo_time} IST\n\n"
        "Reply *CONFIRM* to book or *EDIT* to restart."
    ),
    "invalid_confirm": (
        "Please reply with one of:\n\n"
        "*CONFIRM* — to book the demo\n"
        "*EDIT* — to restart and change your details"
    ),
    "booking_success": (
        "*Demo Booked Successfully!*\n\n"
        "{demo_date} at {demo_time} IST\n\n"
        "You will receive a confirmation email shortly.\n"
        "Our team will contact you before the demo. Thank you! 🙏"
    ),
    "already_booked": (
        "Your demo is already booked!\n\n"
        "{demo_date} at {demo_time} IST\n\n"
        "Reply *RESCHEDULE* to change the date/time.\n"
        "Reply *CANCEL* to cancel your booking."
    ),
    "duplicate_booking": (
        "You already have a demo scheduled.\n\n"
        "{demo_date} at {demo_time} IST\n\n"
        "Reply *CANCEL* to cancel your existing booking and book a new one."
    ),
    "cancelled": (
        "Your booking has been cancelled.\n\n"
        "Type *DEMO* to schedule a new demo anytime."
    ),
    "cancel_no_booking": (
        "You don't have any active booking to cancel.\n\n"
        "Type *DEMO* to start booking a demo."
    ),
    "empty_message": (
        "I can only process text messages.\n\n"
        "Please type your reply to continue."
    ),
    "rate_limited": (
        "You're sending messages too quickly. Please wait a moment and try again."
    ),
    "session_expired": (
        "Your session has expired after 24 hours of inactivity.\n\n"
        "Welcome back! Reply *DEMO*, *FEATURES*, or *SALES* to start again."
    ),
    "error_fallback": (
        "Something went wrong on our end. Please try again in a moment.\n\n"
        "If the issue persists, contact us at support@solarplatform.com"
    ),
    "reschedule_no_booking": (
        "You don't have an active booking to reschedule.\n\n"
        "Type *DEMO* to book a new demo."
    ),
    "reschedule_start": (
        "Let's reschedule your demo.\n\n"
        "Your current booking:\n"
        "Date: {demo_date}\n"
        "Time: {demo_time} IST\n\n"
        "What *new date* would you prefer?\n"
        "Please enter in *YYYY-MM-DD* format.\n"
        "Example: 2026-06-20\n\n"
        "_(Mon–Sat only. Up to 7 days ahead. Type *CANCEL* to keep existing booking.)_"
    ),
    "reschedule_ask_time": (
        "What *new time* would you prefer? *(IST)*\n\n"
        "1   10:00 AM\n"
        "2   10:30 AM\n"
        "3   11:00 AM\n"
        "4   11:30 AM\n"
        "5   12:00 PM\n"
        "6   12:30 PM\n"
        "7   1:00 PM\n"
        "8   1:30 PM\n"
        "9   2:00 PM\n"
        "10  2:30 PM\n"
        "11  3:00 PM\n\n"
        "Reply with the number (1–11)."
    ),
    "reschedule_confirmation": (
        "*Please confirm your reschedule:*\n\n"
        "Name: {full_name}\n"
        "Company: {company_name}\n\n"
        "Previous date: {old_date} at {old_time} IST\n"
        "New date: {demo_date} at {demo_time} IST\n\n"
        "Reply *CONFIRM* to reschedule or *CANCEL* to keep your existing booking."
    ),
    "reschedule_success": (
        "*Demo Rescheduled Successfully!*\n\n"
        "New slot: {demo_date} at {demo_time} IST\n\n"
        "A new confirmation email has been sent.\n"
        "Our team will contact you before the demo. Thank you! 🙏"
    ),
}