# ═══════════════════════════════════════════════════════════════
#  main.py  —  App entry point
#
#  Creates the FastAPI app, registers routers, attaches the
#  global error handler. No business logic lives here.
#
#  n8n calls:  POST http://192.168.2.146:8003/step
#  Run with:   uvicorn main:app --host 0.0.0.0 --port 8003
# ═══════════════════════════════════════════════════════════════

# ── Load .env FIRST — before any app.* imports ─────────────────
#  app.routes.demo_routes -> app.services.llm reads os.getenv(
#  "GROQ_API_KEY") at MODULE IMPORT TIME (not inside a function),
#  so if load_dotenv() runs after that import, the key is invisible
#  for the lifetime of the process no matter what's in .env.
#  pip install python-dotenv
from dotenv import load_dotenv
load_dotenv()

import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.routes.demo_routes import router as demo_router

# ── Logger ────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("solar_bot")

# Sanity-check log at startup — confirms .env was actually found
# and parsed, without ever printing the key itself.
log.info(
    "GROQ_API_KEY loaded: %s",
    "yes" if os.getenv("GROQ_API_KEY") else "NO — check .env path/contents",
)

# ── App ───────────────────────────────────────────────────────
app = FastAPI(
    title="Solar Monitoring Platform — WhatsApp Agent",
    version="2.0.0",
    description=(
        "Stateless conversation engine called by n8n on every WhatsApp message.\n\n"
        "n8n owns Postgres session state. FastAPI owns step logic only."
    ),
)

# ── Routers ───────────────────────────────────────────────────
#  /step  →  demo booking conversation
app.include_router(demo_router)

#  To add more flows later:
#  from routes.support_routes import router as support_router
#  app.include_router(support_router)


# ── Global 422 handler ────────────────────────────────────────
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    try:
        raw = (await request.body()).decode("utf-8", errors="replace")
    except Exception:
        raw = "<unreadable>"
    log.error("422 on %s | body=%s | errors=%s",
               request.url.path, raw[:300], exc.errors())
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "raw_body": raw},
    )


# ── Health check ──────────────────────────────────────────────
@app.get("/health", tags=["System"])
def health():
    """Quick liveness check for n8n or load balancer."""
    return {"status": "ok", "version": "2.0.0"}