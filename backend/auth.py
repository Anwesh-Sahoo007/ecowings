"""HMAC-SHA256 authentication, session extraction, and Admin/CRM RBAC helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.cookies
import json
import os
import secrets
import threading
import time
from collections.abc import Mapping
from typing import Any

from backend.config import (
    PRESET_USERS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    get_data_dir,
)

_SECRET_LOCK = threading.Lock()
_SECRET_CACHE: dict[str, bytes] = {}


def _sanitize_user(user: Mapping[str, Any]) -> dict[str, str]:
    return {
        "id": str(user["id"]),
        "name": str(user["name"]),
        "email": str(user["email"]),
        "role": str(user["role"]),
        "state": str(user["state"]),
    }


def _get_secret_key() -> bytes:
    env_secret = os.environ.get("ECOWINGS_AUTH_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")

    data_dir = get_data_dir().resolve()
    secret_path = data_dir / ".auth_secret"
    cache_key = str(secret_path)

    with _SECRET_LOCK:
        cached = _SECRET_CACHE.get(cache_key)
        if cached is not None and secret_path.exists():
            return cached

        if secret_path.exists():
            raw = secret_path.read_text(encoding="utf-8").strip()
            if raw:
                key_bytes = raw.encode("utf-8")
                _SECRET_CACHE[cache_key] = key_bytes
                return key_bytes

        data_dir.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        tmp_path = data_dir / f".auth_secret.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write(generated + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, secret_path)
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise
        key_bytes = generated.encode("utf-8")
        _SECRET_CACHE[cache_key] = key_bytes
        return key_bytes


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(encoded: str) -> bytes:
    padded = encoded + ("=" * (-len(encoded) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def create_token(user: Mapping[str, Any], ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
    """Create an HMAC-SHA256 signed session token for the given user."""
    now = int(time.time())
    payload = {
        "uid": str(user["id"]),
        "email": str(user["email"]),
        "role": str(user["role"]),
        "name": str(user["name"]),
        "state": str(user["state"]),
        "iat": now,
        "exp": now + int(ttl_seconds),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(_get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = _b64url_encode(sig)
    return f"{payload_b64}.{sig_b64}"


def verify_token(token: str) -> dict[str, str] | None:
    """Verify an HMAC-SHA256 signed session token and return sanitized user info or None."""
    if not token or not isinstance(token, str) or token.count(".") != 1:
        return None
    payload_b64, sig_b64 = token.split(".", 1)
    if not payload_b64 or not sig_b64:
        return None
    try:
        expected_sig = hmac.new(
            _get_secret_key(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        expected_sig_b64 = _b64url_encode(expected_sig)
        if not hmac.compare_digest(sig_b64, expected_sig_b64):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = int(payload.get("exp", 0))
        if exp <= int(time.time()):
            return None
        for required_key in ("uid", "email", "role", "name", "state"):
            if not payload.get(required_key):
                return None
        return {
            "id": str(payload["uid"]),
            "name": str(payload["name"]),
            "email": str(payload["email"]),
            "role": str(payload["role"]),
            "state": str(payload["state"]),
        }
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None


def authenticate_user(email: str, password: str) -> dict[str, str] | None:
    """Validate preset credentials using constant-time password comparison."""
    if not isinstance(email, str) or not isinstance(password, str):
        return None
    normalized_email = email.strip().lower()
    if not normalized_email or not password:
        return None

    for user in PRESET_USERS:
        if user["email"].lower() == normalized_email:
            try:
                password_bytes = password.encode("utf-8")
            except UnicodeEncodeError:
                return None
            if hmac.compare_digest(password_bytes, user["password"].encode("utf-8")):
                return _sanitize_user(user)
            return None
    return None


def _get_header(headers: Mapping[str, str] | Any, target_name: str) -> str | None:
    if headers is None:
        return None
    if hasattr(headers, "get"):
        val = headers.get(target_name)
        if val is not None:
            return str(val)
    target_lower = target_name.lower()
    for key in headers:
        if str(key).lower() == target_lower:
            return str(headers[key])
    return None


def _extract_cookie_fallback(cookie_header: str, cookie_name: str) -> str:
    """Extract a specific cookie value from semicolon-delimited pairs when SimpleCookie fails."""
    for part in cookie_header.split(";"):
        name, sep, value = part.strip().partition("=")
        if not sep:
            continue
        if name.strip() == cookie_name:
            cleaned = value.strip()
            if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
                cleaned = cleaned[1:-1]
            return cleaned
    return ""


def get_current_user(headers: Mapping[str, str] | Any) -> dict[str, str] | None:
    """Extract and verify user from Authorization Bearer, X-EcoWings-Token, or session cookie."""
    auth_header = _get_header(headers, "Authorization")
    if auth_header is not None and auth_header.strip():
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return verify_token(parts[1].strip())
        return None

    custom_token = _get_header(headers, "X-EcoWings-Token")
    if custom_token is not None and custom_token.strip():
        return verify_token(custom_token.strip())

    cookie_header = _get_header(headers, "Cookie")
    if cookie_header:
        cookies: http.cookies.SimpleCookie = http.cookies.SimpleCookie()
        token_value = ""
        try:
            cookies.load(cookie_header)
            morsel = cookies.get(SESSION_COOKIE_NAME)
            if morsel is not None and morsel.value:
                token_value = morsel.value
        except http.cookies.CookieError:
            token_value = ""
        if not token_value:
            token_value = _extract_cookie_fallback(cookie_header, SESSION_COOKIE_NAME)
        if token_value:
            return verify_token(token_value)

    return None


def handle_presets() -> tuple[int, dict[str, Any]]:
    """Return preset showcase accounts for one-click role switching."""
    return 200, {"presets": [dict(u) for u in PRESET_USERS]}


def handle_login(body: dict[str, Any]) -> tuple[int, dict[str, Any], dict[str, str] | None]:
    """Authenticate preset user, issue HMAC-signed token and HttpOnly session cookie."""
    email = body.get("email")
    password = body.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return 401, {"error": "Invalid email or password"}, None
    user = authenticate_user(email, password)
    if user is None:
        return 401, {"error": "Invalid email or password"}, None

    token = create_token(user)
    cookie_val = (
        f"{SESSION_COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; "
        f"Path=/; Max-Age={SESSION_TTL_SECONDS}"
    )
    return 200, {"token": token, "user": user}, {"Set-Cookie": cookie_val}


def handle_logout() -> tuple[int, dict[str, Any], dict[str, str]]:
    """Clear the session cookie."""
    cookie_val = f"{SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
    return 200, {"ok": True}, {"Set-Cookie": cookie_val}


def handle_me(user: dict[str, str] | None) -> tuple[int, dict[str, Any]]:
    """Return current authenticated user or null."""
    return 200, {"user": user}


def require_admin(user: dict[str, str] | None) -> tuple[int, dict[str, str]] | None:
    """Enforce Admin/CRM role, returning (401|403, error_payload) or None if authorized."""
    if user is None:
        return 401, {"error": "Authentication required"}
    if user.get("role") != "admin":
        return 403, {"error": "Admin/CRM access required"}
    return None
