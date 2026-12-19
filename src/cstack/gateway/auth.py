"""Dual-factor local browser pairing authentication (HttpOnly cookie + in-memory header proof)."""

from __future__ import annotations

import hmac
import secrets
import time
from http.cookies import SimpleCookie
from typing import Optional

COOKIE_NAME = "cstack_session"
PROOF_HEADER = "X-Cstack-Session"


class PairingAuth:
    """Issues one-time pairing codes and validates dual-factor cookie + header sessions.

    Neither the cookie nor the header token alone grants access to operator routes.
    """

    def __init__(self, *, session_ttl_seconds: int = 8 * 3600, pairing_code: Optional[str] = None) -> None:
        self.session_ttl_seconds = session_ttl_seconds
        self._pairing_code = pairing_code or secrets.token_urlsafe(12)
        self._pairing_used = False
        self._sessions: dict[str, tuple[str, float]] = {}  # cookie_id -> (proof_token, expires_at)

    @property
    def pairing_code(self) -> str:
        return self._pairing_code

    def pair(self, submitted_code: str, *, allow_reuse: bool = False) -> Optional[tuple[str, str]]:
        """Exchange pairing code for (cookie_id, proof_token)."""
        if not submitted_code:
            return None
        if self._pairing_used and not allow_reuse:
            return None
        if not hmac.compare_digest(submitted_code, self._pairing_code):
            return None
        if not allow_reuse:
            self._pairing_used = True
        cookie_id = secrets.token_urlsafe(24)
        proof_token = secrets.token_urlsafe(24)
        self._sessions[cookie_id] = (proof_token, time.time() + self.session_ttl_seconds)
        return cookie_id, proof_token

    def verify(self, cookie_header: Optional[str], proof_header: Optional[str]) -> bool:
        """Require both valid HttpOnly cookie AND matching X-Cstack-Session proof header."""
        if not cookie_header or not proof_header:
            return False
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except Exception:  # noqa: BLE001
            return False
        morsel = cookie.get(COOKIE_NAME)
        if morsel is None:
            return False
        cookie_id = morsel.value
        record = self._sessions.get(cookie_id)
        if record is None:
            return False
        expected_proof, expires_at = record
        if time.time() >= expires_at:
            self._sessions.pop(cookie_id, None)
            return False
        return hmac.compare_digest(proof_header, expected_proof)

    def revoke(self, cookie_header: Optional[str]) -> None:
        if not cookie_header:
            return
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except Exception:  # noqa: BLE001
            return
        morsel = cookie.get(COOKIE_NAME)
        if morsel is not None:
            self._sessions.pop(morsel.value, None)
