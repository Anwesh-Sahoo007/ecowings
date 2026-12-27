"""Zero-dependency HTTP server, static/clean-route serving, and API routing."""

from __future__ import annotations

import json
import mimetypes
import re
import socket
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from backend import auth, routes_booking, routes_contact, routes_forum, routes_soil
from backend.config import FRONTEND_DIR, MAX_JSON_BODY_BYTES

CLEAN_HTML_ROUTES: dict[str, str] = {
    "/": "index.html",
    "/index.html": "index.html",
    "/forum": "forum.html",
    "/forum.html": "forum.html",
    "/booking": "booking.html",
    "/booking.html": "booking.html",
    "/soil-dashboard": "soil-dashboard.html",
    "/soil-dashboard.html": "soil-dashboard.html",
    "/contact": "contact.html",
    "/contact.html": "contact.html",
}

CONTENT_TYPE_MAP: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}


class EcoWingsHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server configured for local EcoWings execution."""

    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128


class _PayloadTooLargeError(Exception):
    pass


class _BadJsonRequestError(Exception):
    pass


def _normalize_path(raw_path: str) -> tuple[str, dict[str, list[str]]]:
    parsed = urllib.parse.urlparse(raw_path)
    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
    return path, query


def _matches_prefix(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


_EXACT_API_ALLOWED_METHODS: dict[str, str] = {
    "/api/health": "GET, HEAD, OPTIONS",
    "/api/auth/presets": "GET, HEAD, OPTIONS",
    "/api/auth/me": "GET, HEAD, OPTIONS",
    "/api/auth/login": "POST, OPTIONS",
    "/api/auth/logout": "POST, OPTIONS",
    "/api/forum/channels": "GET, HEAD, OPTIONS",
    "/api/forum/posts": "GET, HEAD, POST, OPTIONS",
    "/api/bookings": "POST, OPTIONS",
    "/api/admin/bookings": "GET, HEAD, OPTIONS",
    "/api/inquiries": "POST, OPTIONS",
    "/api/admin/inquiries": "GET, HEAD, OPTIONS",
    "/api/soil/metadata": "GET, HEAD, OPTIONS",
    "/api/soil/sensor-reading": "GET, HEAD, OPTIONS",
    "/api/soil/analyze": "POST, OPTIONS",
    "/api/soil/records": "POST, OPTIONS",
    "/api/admin/soil-records": "GET, HEAD, OPTIONS",
}

_EXACT_POST_ROUTES: frozenset[str] = frozenset(
    {
        "/api/auth/login",
        "/api/auth/logout",
        "/api/forum/posts",
        "/api/bookings",
        "/api/inquiries",
        "/api/soil/analyze",
        "/api/soil/records",
    }
)

_FORUM_SINGLE_POST_RE = re.compile(r"^/api/forum/posts/([^/]+)$")
_FORUM_POST_REPLIES_RE = re.compile(r"^/api/forum/posts/([^/]+)/replies$")
_ADMIN_BOOKING_ITEM_RE = re.compile(r"^/api/admin/bookings/([^/]+)$")
_ADMIN_INQUIRY_ITEM_RE = re.compile(r"^/api/admin/inquiries/([^/]+)$")


def _resolve_static_candidate(path: str) -> tuple[str, Path | None]:
    """Resolve a path under FRONTEND_DIR, returning ('ok'|'forbidden'|'missing', Path|None)."""
    unquoted = urllib.parse.unquote(path)
    if "\x00" in unquoted:
        return "forbidden", None
    rel_path = unquoted.lstrip("/")
    if not rel_path:
        return "missing", None
    frontend_root = FRONTEND_DIR.resolve()
    candidate = (FRONTEND_DIR / rel_path).resolve()
    if not candidate.is_relative_to(frontend_root):
        return "forbidden", None
    if not candidate.is_file():
        return "missing", None
    return "ok", candidate


def _get_allowed_methods(path: str) -> str | None:
    """Return the Allow header string for known HTML/static/API routes, or None if unknown."""
    if path in CLEAN_HTML_ROUTES:
        return "GET, HEAD, OPTIONS"

    exact = _EXACT_API_ALLOWED_METHODS.get(path)
    if exact is not None:
        return exact

    if _FORUM_POST_REPLIES_RE.fullmatch(path):
        return "POST, OPTIONS"
    if _FORUM_SINGLE_POST_RE.fullmatch(path):
        return "GET, HEAD, OPTIONS"
    if _ADMIN_BOOKING_ITEM_RE.fullmatch(path) or _ADMIN_INQUIRY_ITEM_RE.fullmatch(path):
        return "PATCH, OPTIONS"

    if _matches_prefix(path, "/api"):
        return None

    static_status, _ = _resolve_static_candidate(path)
    if static_status == "ok":
        return "GET, HEAD, OPTIONS"
    return None


def _is_known_route(path: str) -> bool:
    """Return True if path corresponds to a known HTML, static, or API route."""
    return _get_allowed_methods(path) is not None


def _is_supported_post_route(path: str) -> bool:
    """Return True if path is a supported POST route."""
    return path in _EXACT_POST_ROUTES or bool(_FORUM_POST_REPLIES_RE.fullmatch(path))


def _is_supported_patch_route(path: str) -> bool:
    """Return True if path is a supported PATCH route."""
    return bool(
        _ADMIN_BOOKING_ITEM_RE.fullmatch(path) or _ADMIN_INQUIRY_ITEM_RE.fullmatch(path)
    )


class EcoWingsRequestHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving static frontend assets and JSON API routes."""

    protocol_version = "HTTP/1.1"

    def _send_bytes(
        self,
        status_code: int,
        data: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
        cache_control: str | None = None,
    ) -> None:
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_json(
        self,
        status_code: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(
            status_code,
            body,
            "application/json; charset=utf-8",
            extra_headers=extra_headers,
            cache_control="no-store",
        )

    def _send_html(self, status_code: int, html: str) -> None:
        self._send_bytes(
            status_code,
            html.encode("utf-8"),
            "text/html; charset=utf-8",
            cache_control="no-cache",
        )

    def _send_error_and_close(
        self,
        status_code: int,
        message: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """Send an error response with Connection: close, half-close WR, and drain unread body."""
        self.close_connection = True
        headers = dict(extra_headers or {})
        headers["Connection"] = "close"
        self._send_json(
            status_code,
            {"error": message},
            extra_headers=headers,
        )
        try:
            self.wfile.flush()
        except OSError:
            return
        try:
            self.connection.shutdown(socket.SHUT_WR)
        except (AttributeError, OSError):
            pass
        try:
            deadline = time.monotonic() + 0.35
            drained = 0
            max_drain = 16 * MAX_JSON_BODY_BYTES
            while time.monotonic() < deadline and drained < max_drain:
                remaining_time = deadline - time.monotonic()
                self.connection.settimeout(max(0.05, min(0.25, remaining_time)))
                chunk = self.connection.recv(min(65536, max_drain - drained))
                if not chunk:
                    break
                drained += len(chunk)
        except (AttributeError, OSError, TimeoutError):
            pass

    def _read_json_body(self) -> dict[str, Any]:
        if "transfer-encoding" in self.headers or self.headers.get_all("Transfer-Encoding"):
            raise _BadJsonRequestError("Transfer-Encoding is not supported")

        cl_headers = self.headers.get_all("Content-Length") or []
        if not cl_headers:
            return {}
        stripped_cls = [val.strip() for val in cl_headers]
        if len(set(stripped_cls)) > 1:
            raise _BadJsonRequestError("Conflicting Content-Length headers")
        raw_len = stripped_cls[0]
        if not raw_len or not (raw_len.isascii() and raw_len.isdigit()):
            raise _BadJsonRequestError("Invalid Content-Length header")
        content_length = int(raw_len)
        if content_length > MAX_JSON_BODY_BYTES:
            raise _PayloadTooLargeError("Request payload exceeds 1 MiB limit")
        if content_length == 0:
            return {}

        raw_bytes = self.rfile.read(content_length)
        if len(raw_bytes) != content_length:
            raise _BadJsonRequestError("Incomplete request body")
        try:
            decoded = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise _BadJsonRequestError("Request body must be valid UTF-8") from exc
        try:
            parsed = json.loads(decoded)
        except json.JSONDecodeError as exc:
            raise _BadJsonRequestError("Malformed JSON request body") from exc
        if not isinstance(parsed, dict):
            raise _BadJsonRequestError("JSON request body must be an object")
        return parsed

    def _serve_file(self, file_path: Path) -> None:
        ext = file_path.suffix.lower()
        content_type = CONTENT_TYPE_MAP.get(ext)
        if not content_type:
            guessed, _ = mimetypes.guess_type(str(file_path))
            content_type = guessed or "application/octet-stream"
        data = file_path.read_bytes()
        self._send_bytes(200, data, content_type, cache_control="no-cache")

    def _handle_static_or_html(self, path: str) -> None:
        if path in CLEAN_HTML_ROUTES:
            target_file = (FRONTEND_DIR / CLEAN_HTML_ROUTES[path]).resolve()
            frontend_root = FRONTEND_DIR.resolve()
            if target_file.is_relative_to(frontend_root) and target_file.is_file():
                self._serve_file(target_file)
                return
            self._send_html(
                404,
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<title>EcoWings - Page Not Ready</title></head>"
                "<body><h1>404 - Page Not Found</h1>"
                "<p>This EcoWings page has not been built yet or does not exist.</p>"
                "</body></html>",
            )
            return

        status, candidate = _resolve_static_candidate(path)
        if status == "forbidden":
            self._send_json(403, {"error": "Forbidden path"})
            return
        if status == "missing" or candidate is None:
            self._send_html(404, "<h1>404 - Not Found</h1>")
            return
        self._serve_file(candidate)

    def do_GET(self) -> None:  # noqa: N802
        try:
            path, query = _normalize_path(self.path)
            user = auth.get_current_user(self.headers)

            if path == "/api/health":
                self._send_json(
                    200,
                    {"status": "ok", "databases": ["bookings", "soil_analytics", "forum"]},
                )
                return
            if path == "/api/auth/presets":
                status, payload = auth.handle_presets()
                self._send_json(status, payload)
                return
            if path == "/api/auth/me":
                status, payload = auth.handle_me(user)
                self._send_json(status, payload)
                return
            if _matches_prefix(path, "/api/forum"):
                result = routes_forum.handle_get(self, path, query, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return
            if _matches_prefix(path, "/api/bookings") or _matches_prefix(
                path, "/api/admin/bookings"
            ):
                result = routes_booking.handle_get(self, path, query, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return
            if path == "/api/admin/inquiries":
                status, payload = routes_contact.handle_admin_list_inquiries(query, user)
                self._send_json(status, payload)
                return
            if _matches_prefix(path, "/api/soil") or _matches_prefix(
                path, "/api/admin/soil-records"
            ):
                result = routes_soil.handle_get(self, path, query, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return
            if _matches_prefix(path, "/api"):
                self._send_json(404, {"error": "API endpoint not found"})
                return

            self._handle_static_or_html(path)
        except Exception:
            self._send_json(500, {"error": "Internal server error"})

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_OPTIONS(self) -> None:  # noqa: N802
        try:
            path, _query = _normalize_path(self.path)
            allowed = _get_allowed_methods(path)
            if allowed is None and not _matches_prefix(path, "/api"):
                static_status, _ = _resolve_static_candidate(path)
                if static_status == "forbidden":
                    self._send_error_and_close(403, "Forbidden path")
                    return
            allow_header = allowed or "GET, HEAD, POST, PATCH, OPTIONS"
            self.send_response(204)
            self.send_header("Allow", allow_header)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
        except Exception:
            self._send_json(500, {"error": "Internal server error"})

    def _handle_unsupported_write_method(self) -> None:
        try:
            path, _query = _normalize_path(self.path)
            allowed = _get_allowed_methods(path)
            if _is_known_route(path) and allowed is not None:
                self._send_error_and_close(
                    405,
                    "Method not allowed",
                    extra_headers={"Allow": allowed},
                )
                return
            if not _matches_prefix(path, "/api"):
                static_status, _ = _resolve_static_candidate(path)
                if static_status == "forbidden":
                    self._send_error_and_close(403, "Forbidden path")
                    return
            self._send_error_and_close(404, "Not found")
        except Exception:
            self._send_error_and_close(500, "Internal server error")

    def do_PUT(self) -> None:  # noqa: N802
        self._handle_unsupported_write_method()

    def do_DELETE(self) -> None:  # noqa: N802
        self._handle_unsupported_write_method()

    def do_POST(self) -> None:  # noqa: N802
        try:
            path, _query = _normalize_path(self.path)
            if not _is_supported_post_route(path):
                allowed = _get_allowed_methods(path)
                if _is_known_route(path) and allowed is not None:
                    self._send_error_and_close(
                        405,
                        "Method not allowed",
                        extra_headers={"Allow": allowed},
                    )
                    return
                if not _matches_prefix(path, "/api"):
                    static_status, _ = _resolve_static_candidate(path)
                    if static_status == "forbidden":
                        self._send_error_and_close(403, "Forbidden path")
                        return
                self._send_error_and_close(404, "API endpoint or resource not found")
                return

            user = auth.get_current_user(self.headers)

            try:
                body = self._read_json_body()
            except _PayloadTooLargeError as exc:
                self._send_error_and_close(413, str(exc))
                return
            except _BadJsonRequestError as exc:
                self._send_error_and_close(400, str(exc))
                return

            if path == "/api/auth/login":
                status, payload, extra_headers = auth.handle_login(body)
                self._send_json(status, payload, extra_headers=extra_headers)
                return
            if path == "/api/auth/logout":
                status, payload, extra_headers = auth.handle_logout()
                self._send_json(status, payload, extra_headers=extra_headers)
                return
            if _matches_prefix(path, "/api/forum"):
                result = routes_forum.handle_post(self, path, body, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return
            if _matches_prefix(path, "/api/bookings"):
                result = routes_booking.handle_post(self, path, body, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return
            if path == "/api/inquiries":
                status, payload = routes_contact.handle_create_inquiry(body, user)
                self._send_json(status, payload)
                return
            if _matches_prefix(path, "/api/soil"):
                result = routes_soil.handle_post(self, path, body, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return

            m_inq = _ADMIN_INQUIRY_ITEM_RE.fullmatch(path)
            if m_inq:
                status, payload = routes_contact.handle_admin_update_inquiry(
                    m_inq.group(1), body, user
                )
                self._send_json(status, payload)
                return

            self._send_json(404, {"error": "API endpoint not found"})
        except Exception:
            self._send_json(500, {"error": "Internal server error"})

    def do_PATCH(self) -> None:  # noqa: N802
        try:
            path, _query = _normalize_path(self.path)
            if not _is_supported_patch_route(path):
                if path == "/api/admin/bookings":
                    self._send_error_and_close(404, "API endpoint or resource not found")
                    return
                allowed = _get_allowed_methods(path)
                if _is_known_route(path) and allowed is not None:
                    self._send_error_and_close(
                        405,
                        "Method not allowed",
                        extra_headers={"Allow": allowed},
                    )
                    return
                if not _matches_prefix(path, "/api"):
                    static_status, _ = _resolve_static_candidate(path)
                    if static_status == "forbidden":
                        self._send_error_and_close(403, "Forbidden path")
                        return
                self._send_error_and_close(404, "API endpoint or resource not found")
                return

            user = auth.get_current_user(self.headers)

            try:
                body = self._read_json_body()
            except _PayloadTooLargeError as exc:
                self._send_error_and_close(413, str(exc))
                return
            except _BadJsonRequestError as exc:
                self._send_error_and_close(400, str(exc))
                return

            if _matches_prefix(path, "/api/bookings") or _matches_prefix(
                path, "/api/admin/bookings"
            ):
                result = routes_booking.handle_patch(self, path, body, user)
                if result is None:
                    self._send_json(404, {"error": "API endpoint not found"})
                else:
                    self._send_json(result[0], result[1])
                return

            m_inq = _ADMIN_INQUIRY_ITEM_RE.fullmatch(path)
            if m_inq:
                status, payload = routes_contact.handle_admin_update_inquiry(
                    m_inq.group(1), body, user
                )
                self._send_json(status, payload)
                return

            self._send_json(404, {"error": "API endpoint not found"})
        except Exception:
            self._send_json(500, {"error": "Internal server error"})
