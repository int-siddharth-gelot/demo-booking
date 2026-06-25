# ═══════════════════════════════════════════════════════════════
#  session_store.py  —  Server-side session management
#
#  Uses Redis when REDIS_URL is set, otherwise falls back to a
#  thread-safe in-memory dict (single-process / dev only).
#
#  All session state lives HERE.  The client (n8n) receives only
#  a session_id and never sees or modifies raw session data.
# ═══════════════════════════════════════════════════════════════

import json
import os
import threading
import time
import logging
from typing import Any

from app.services.constant import (
    SESSION_TTL_HOURS,
    SESSION_KEY_PREFIX,
    IDEMPOTENCY_KEY_PREFIX,
    IDEMPOTENCY_TTL_SECONDS,
    BOOKING_KEY_PREFIX,
)

log = logging.getLogger("solar_bot.session")

# ── Try to import redis ───────────────────────────────────────
try:
    import redis as redis_lib
    _REDIS_AVAILABLE = True
except ImportError:
    _REDIS_AVAILABLE = False


class _InMemoryStore:
    """Thread-safe TTL key-value store for development / single-process use."""

    def __init__(self):
        self._data: dict[str, tuple[Any, float]] = {}   # key → (value, expire_at)
        self._lock = threading.Lock()

    def _purge(self):
        now = time.time()
        with self._lock:
            expired = [k for k, (_, exp) in self._data.items() if exp < now]
            for k in expired:
                del self._data[k]

    def get(self, key: str) -> Any | None:
        self._purge()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            value, exp = entry
            if time.time() > exp:
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: Any, ttl_seconds: int):
        with self._lock:
            self._data[key] = (value, time.time() + ttl_seconds)

    def delete(self, key: str):
        with self._lock:
            self._data.pop(key, None)

    def exists(self, key: str) -> bool:
        return self.get(key) is not None


class SessionStore:
    """
    Public interface used by the rest of the app.
    Transparently uses Redis or the in-memory fallback.
    """

    SESSION_TTL = SESSION_TTL_HOURS * 3600

    def __init__(self):
        redis_url = os.getenv("REDIS_URL")
        if redis_url and _REDIS_AVAILABLE:
            self._redis = redis_lib.from_url(redis_url, decode_responses=True)
            self._mem = None
            log.info("SessionStore: using Redis at %s", redis_url)
        else:
            self._redis = None
            self._mem = _InMemoryStore()
            log.warning(
                "SessionStore: Redis not configured — using in-memory store. "
                "NOT suitable for multi-process production deployment."
            )

    # ── Low-level helpers ─────────────────────────────────────

    def _get(self, key: str) -> str | None:
        if self._redis:
            return self._redis.get(key)
        return self._mem.get(key)

    def _set(self, key: str, value: str, ttl: int):
        if self._redis:
            self._redis.setex(key, ttl, value)
        else:
            self._mem.set(key, value, ttl)

    def _delete(self, key: str):
        if self._redis:
            self._redis.delete(key)
        else:
            self._mem.delete(key)

    def _exists(self, key: str) -> bool:
        if self._redis:
            return bool(self._redis.exists(key))
        return self._mem.exists(key)

    # ── Session API ───────────────────────────────────────────

    def load(self, phone: str) -> dict:
        """Load session for phone. Returns {} if not found or expired."""
        raw = self._get(SESSION_KEY_PREFIX + phone)
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def save(self, phone: str, data: dict):
        """Persist session data, resetting TTL."""
        self._set(
            SESSION_KEY_PREFIX + phone,
            json.dumps(data, ensure_ascii=False),
            self.SESSION_TTL,
        )

    def clear(self, phone: str):
        """Delete session."""
        self._delete(SESSION_KEY_PREFIX + phone)

    def touch(self, phone: str):
        """Refresh TTL without changing data (keeps active sessions alive)."""
        data = self.load(phone)
        if data:
            self.save(phone, data)

    # ── Idempotency API ───────────────────────────────────────

    def get_cached_response(self, idem_key: str) -> dict | None:
        raw = self._get(IDEMPOTENCY_KEY_PREFIX + idem_key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def cache_response(self, idem_key: str, response: dict):
        self._set(
            IDEMPOTENCY_KEY_PREFIX + idem_key,
            json.dumps(response, ensure_ascii=False),
            IDEMPOTENCY_TTL_SECONDS,
        )

    # ── Booking deduplication API ─────────────────────────────

    def get_booking(self, phone: str) -> dict | None:
        raw = self._get(BOOKING_KEY_PREFIX + phone)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def save_booking(self, phone: str, booking: dict):
        """Bookings are stored permanently (no TTL). Adjust if needed."""
        if self._redis:
            self._redis.set(
                BOOKING_KEY_PREFIX + phone,
                json.dumps(booking, ensure_ascii=False),
            )
        else:
            self._mem.set(
                BOOKING_KEY_PREFIX + phone,
                json.dumps(booking, ensure_ascii=False),
                ttl_seconds=365 * 24 * 3600,  # 1 year
            )

    def delete_booking(self, phone: str):
        self._delete(BOOKING_KEY_PREFIX + phone)

    # ── Rate limiting API ─────────────────────────────────────

    def increment_rate(self, phone: str, window_seconds: int = 60) -> int:
        """
        Increment per-phone message count in the current window.
        Returns new count. Uses Redis INCR+EXPIRE for atomicity when available.
        """
        key = f"solar:rate:{phone}"
        if self._redis:
            pipe = self._redis.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds)
            results = pipe.execute()
            return results[0]
        else:
            current = self._mem.get(key)
            if current is None:
                self._mem.set(key, 1, window_seconds)
                return 1
            new_val = current + 1
            # preserve remaining TTL approximately
            self._mem.set(key, new_val, window_seconds)
            return new_val


# ── Singleton ─────────────────────────────────────────────────
store = SessionStore()