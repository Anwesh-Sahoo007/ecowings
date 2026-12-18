"""Tier 5 White-Box Adversarial Hardening Tests for EcoWings (M6 Phase 2).

Self-contained unittest module using only Python 3.12 stdlib and ephemeral
ECOWINGS_PORT + ECOWINGS_DATA_DIR subprocesses (never touches workspace ./data).
"""

from __future__ import annotations

import base64
import concurrent.futures
import http.client
import json
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _future_date(days: int = 5) -> str:
    return (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()


class _EphemeralAppServer:
    """Runs app.py in an isolated subprocess with ephemeral port and temp data dir."""

    def __init__(self, extra_env: dict[str, str] | None = None) -> None:
        self.extra_env = dict(extra_env or {})
        self._tmp_dir: tempfile.TemporaryDirectory[str] | None = None
        self.data_dir: Path | None = None
        self.port: int = 0
        self.proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> _EphemeralAppServer:
        self._tmp_dir = tempfile.TemporaryDirectory(prefix="ecowings_t5_")
        self.data_dir = Path(self._tmp_dir.name) / "data"
        self.port = _free_port()
        env = os.environ.copy()
        env["ECOWINGS_PORT"] = str(self.port)
        env["ECOWINGS_DATA_DIR"] = str(self.data_dir)
        env.pop("ECOWINGS_SENSOR_URL", None)
        env.update(self.extra_env)

        self.proc = subprocess.Popen(
            [sys.executable, str(PROJECT_ROOT / "app.py")],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate(timeout=2)
                raise RuntimeError(f"app.py exited early: {out}\n{err}")
            try:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.0)
                conn.request("GET", "/api/health")
                resp = conn.getresponse()
                resp.read()
                conn.close()
                if resp.status == 200:
                    return self
            except OSError:
                time.sleep(0.08)
        raise TimeoutError("Timed out waiting for ephemeral app.py server")

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.communicate(timeout=3)
            self.proc = None
        if self._tmp_dir is not None:
            self._tmp_dir.cleanup()
            self._tmp_dir = None

    def request_json(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float = 5.0,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        hdrs = dict(headers or {})
        raw_body: bytes | None = None
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(method, path, body=raw_body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
            return resp.status, resp_hdrs, parsed
        finally:
            conn.close()

    def login_token(self, email: str, password: str) -> tuple[str, str]:
        st, hdrs, data = self.request_json(
            "POST",
            "/api/auth/login",
            {"email": email, "password": password},
        )
        if st != 200:
            raise AssertionError(f"Login failed for {email}: {st} {data}")
        cookie_pair = hdrs.get("set-cookie", "").split(";", 1)[0]
        return str(data["token"]), cookie_pair


def _raw_tcp_exchange(port: int, payload: bytes, half_close: bool = False) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3.0) as sock:
        sock.sendall(payload)
        if half_close:
            sock.shutdown(socket.SHUT_WR)
        sock.settimeout(0.6)
        chunks: list[bytes] = []
        while True:
            try:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
            except (TimeoutError, OSError):
                break
        return b"".join(chunks)


class TestT5HttpServerAndConcurrency(unittest.TestCase):
    """HTTP/1.1 framing security, burst backlog, method semantics, and 3-DB concurrency."""

    def test_conflicting_duplicate_content_length_rejected_400(self) -> None:
        with _EphemeralAppServer() as srv:
            raw_req = (
                b"POST /api/bookings HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: 2\r\n"
                b"Content-Length: 99\r\n"
                b"Connection: keep-alive\r\n\r\n"
                b"{}GET /api/health HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Connection: close\r\n\r\n"
            )
            resp = _raw_tcp_exchange(srv.port, raw_req).decode("utf-8", errors="replace")
            status_lines = [line for line in resp.splitlines() if line.startswith("HTTP/")]
            self.assertEqual(len(status_lines), 1, f"Smuggled second response detected: {status_lines}")
            self.assertIn("400", status_lines[0])

    def test_transfer_encoding_chunked_rejected_without_pipeline_desync(self) -> None:
        with _EphemeralAppServer() as srv:
            raw_req = (
                b"POST /api/auth/login HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                b"Transfer-Encoding: chunked\r\n"
                b"Connection: keep-alive\r\n\r\n"
                b"37\r\n"
                b'{"email":"admin.crm@ecowings.in","password":"Admin@123"}\r\n'
                b"0\r\n\r\n"
                b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
            )
            resp = _raw_tcp_exchange(srv.port, raw_req).decode("utf-8", errors="replace")
            status_lines = [line for line in resp.splitlines() if line.startswith("HTTP/")]
            self.assertEqual(len(status_lines), 1, f"Chunked desync produced multiple responses: {status_lines}")
            self.assertTrue("400" in status_lines[0] or "501" in status_lines[0], status_lines[0])

    def test_truncated_body_shorter_than_content_length_rejected_400(self) -> None:
        with _EphemeralAppServer() as srv:
            raw_req = (
                b"POST /api/auth/logout HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: 100\r\n\r\n{}"
            )
            resp = _raw_tcp_exchange(srv.port, raw_req, half_close=True).decode("utf-8", errors="replace")
            first_line = resp.splitlines()[0] if resp else ""
            self.assertIn("400", first_line, f"Truncated body was accepted: {resp}")

    def test_burst_30_concurrent_connections_zero_drops(self) -> None:
        with _EphemeralAppServer() as srv:
            barrier = threading.Barrier(30)

            def hit(_idx: int) -> int | str:
                barrier.wait(timeout=5)
                conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=4.0)
                try:
                    conn.request("GET", "/api/health")
                    r = conn.getresponse()
                    r.read()
                    return r.status
                except Exception as exc:
                    return f"{type(exc).__name__}: {exc}"
                finally:
                    conn.close()

            with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
                results = list(pool.map(hit, range(30)))
            self.assertEqual(results.count(200), 30, f"Dropped burst connections: {results}")

    def test_concurrent_writes_all_3_databases_integrity(self) -> None:
        with _EphemeralAppServer() as srv:
            future_dt = _future_date(6)

            def write_worker(idx: int) -> tuple[int, int, int]:
                s1, _, _ = srv.request_json(
                    "POST",
                    "/api/forum/posts",
                    {
                        "channelId": "pan-india",
                        "title": f"T5 Concurrent {idx}",
                        "body": f"हिंदी समवर्ती {idx}",
                        "language": "bilingual",
                    },
                    timeout=10.0,
                )
                s2, _, _ = srv.request_json(
                    "POST",
                    "/api/bookings",
                    {
                        "fullName": f"Farmer {idx}",
                        "phone": "9876543210",
                        "state": "Punjab",
                        "district": "Ludhiana",
                        "village": "Jagraon",
                        "pincode": "142026",
                        "landAreaAcres": 2.5,
                        "serviceType": "soil_testing",
                        "preferredDate": future_dt,
                        "targetCrop": "Wheat",
                    },
                    timeout=10.0,
                )
                s3, _, _ = srv.request_json(
                    "POST",
                    "/api/soil/records",
                    {
                        "mode": "manual",
                        "soilType": "Alluvial",
                        "area": 2.0,
                        "areaUnit": "acre",
                        "targetCrop": "Wheat",
                        "nitrogen": 250,
                        "phosphorus": 18,
                        "potassium": 190,
                        "ph": 7.0,
                        "ec": 0.5,
                        "moisture": 45,
                        "humidity": 55,
                        "temperature": 25,
                    },
                    timeout=10.0,
                )
                return s1, s2, s3

            with concurrent.futures.ThreadPoolExecutor(max_workers=15) as pool:
                outcomes = list(pool.map(write_worker, range(15)))
            self.assertTrue(all(o == (201, 201, 201) for o in outcomes), f"Unexpected write status: {outcomes}")

            assert srv.data_dir is not None
            forum_json = json.loads((srv.data_dir / "forum.json").read_text(encoding="utf-8"))
            bookings_json = json.loads((srv.data_dir / "bookings.json").read_text(encoding="utf-8"))
            soil_json = json.loads((srv.data_dir / "soil_analytics.json").read_text(encoding="utf-8"))
            self.assertEqual(forum_json["postCount"], 6 + 15)
            self.assertEqual(bookings_json["count"], 15)
            self.assertEqual(soil_json["count"], 15)

    def test_head_options_put_delete_and_oversized_patch(self) -> None:
        with _EphemeralAppServer() as srv:
            conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5.0)
            try:
                conn.request("HEAD", "/api/health")
                r_head = conn.getresponse()
                body_head = r_head.read()
                self.assertEqual(r_head.status, 200)
                self.assertEqual(body_head, b"")
                self.assertGreater(int(r_head.getheader("Content-Length", "0")), 0)

                conn.request("OPTIONS", "/api/admin/bookings")
                r_opt = conn.getresponse()
                r_opt.read()
                self.assertEqual(r_opt.status, 204)
                self.assertIn("GET", r_opt.getheader("Allow", ""))

                for method in ("PUT", "DELETE"):
                    conn.request(method, "/api/admin/bookings")
                    r_bad = conn.getresponse()
                    r_bad.read()
                    self.assertEqual(r_bad.status, 405)
                    self.assertIn("GET", r_bad.getheader("Allow", ""))
            finally:
                conn.close()

            admin_tok, _ = srv.login_token("admin.crm@ecowings.in", "Admin@123")
            oversized = b'{"crmNotes":"' + (b"a" * (1_048_576 + 64)) + b'"}'
            conn2 = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5.0)
            try:
                conn2.request(
                    "PATCH",
                    "/api/admin/bookings/EW-BK-FAKE-1",
                    body=oversized,
                    headers={"Content-Type": "application/json", "X-EcoWings-Token": admin_tok},
                )
                r_413 = conn2.getresponse()
                r_413.read()
                self.assertEqual(r_413.status, 413)
            finally:
                conn2.close()


class TestT5AuthAndCookieResilience(unittest.TestCase):
    """Cookie parsing resilience, tampered payload verification, and full RBAC matrix."""

    def test_malformed_sibling_cookie_preserves_valid_session(self) -> None:
        with _EphemeralAppServer() as srv:
            _tok, cookie_pair = srv.login_token("admin.crm@ecowings.in", "Admin@123")
            st, _, data = srv.request_json(
                "GET",
                "/api/auth/me",
                headers={"Cookie": f"other[broken]=1; {cookie_pair}"},
            )
            self.assertEqual(st, 200)
            self.assertIsNotNone(data.get("user"))
            self.assertEqual(data["user"]["role"], "admin")

    def test_tampered_payload_with_admin_role_rejected_401(self) -> None:
        with _EphemeralAppServer() as srv:
            farmer_tok, _ = srv.login_token("ramesh.farmer@ecowings.in", "Farmer@123")
            payload_b64, sig_b64 = farmer_tok.split(".", 1)
            padded = payload_b64 + ("=" * (-len(payload_b64) % 4))
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
            payload["role"] = "admin"
            forged_b64 = base64.urlsafe_b64encode(
                json.dumps(payload, separators=(",", ":")).encode("utf-8")
            ).decode("ascii").rstrip("=")
            forged_tok = f"{forged_b64}.{sig_b64}"

            st_me, _, d_me = srv.request_json("GET", "/api/auth/me", headers={"X-EcoWings-Token": forged_tok})
            self.assertEqual(st_me, 200)
            self.assertIsNone(d_me["user"])

            st_adm, _, _ = srv.request_json("GET", "/api/admin/bookings", headers={"X-EcoWings-Token": forged_tok})
            self.assertEqual(st_adm, 401)

    def test_rbac_all_roles_including_mentor_across_all_admin_endpoints(self) -> None:
        with _EphemeralAppServer() as srv:
            _, _, b_res = srv.request_json(
                "POST",
                "/api/bookings",
                {
                    "fullName": "RBAC Farmer",
                    "phone": "9876543210",
                    "state": "Punjab",
                    "district": "Ludhiana",
                    "village": "Jagraon",
                    "pincode": "142026",
                    "landAreaAcres": 2.0,
                    "serviceType": "soil_testing",
                    "preferredDate": _future_date(4),
                    "targetCrop": "Wheat",
                },
            )
            bid = b_res["bookingId"]

            non_admins = [
                ("ramesh.farmer@ecowings.in", "Farmer@123"),
                ("dr.patel@ecowings.in", "Expert@123"),
                ("meena.mentor@ecowings.in", "Mentor@123"),
            ]
            for email, pw in non_admins:
                tok, _ = srv.login_token(email, pw)
                for method, path, body in (
                    ("GET", "/api/admin/bookings", None),
                    ("PATCH", f"/api/admin/bookings/{bid}", {"status": "Confirmed"}),
                    ("GET", "/api/admin/soil-records", None),
                ):
                    st, _, _ = srv.request_json(method, path, body=body, headers={"X-EcoWings-Token": tok})
                    self.assertEqual(st, 403, f"Expected 403 for {email} on {method} {path}")


class TestT5BookingValidationHardening(unittest.TestCase):
    """Edge-case validation on booking fields: Cf format chars, whitespace/newlines, upper bounds."""

    def _base_booking(self, **overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "fullName": "Harpreet Singh",
            "phone": "9876543210",
            "email": "harpreet@example.in",
            "state": "Punjab",
            "district": "Ludhiana",
            "village": "Jagraon",
            "pincode": "142026",
            "landAreaAcres": 3.0,
            "serviceType": "soil_testing",
            "preferredDate": _future_date(4),
            "targetCrop": "Wheat",
        }
        payload.update(overrides)
        return payload

    def test_email_rejects_invisible_cf_format_chars(self) -> None:
        with _EphemeralAppServer() as srv:
            for bad_email in ("farmer\u200b@example.com", "farmer@example.com\ufeff"):
                st, _, data = srv.request_json("POST", "/api/bookings", self._base_booking(email=bad_email))
                self.assertEqual(st, 400, f"Invisible Cf char in email {bad_email!r} should be rejected")
                self.assertIn("email", data.get("fields", {}))

    def test_structured_ascii_fields_reject_cf_format_chars(self) -> None:
        with _EphemeralAppServer() as srv:
            cases = [
                ("phone", "9876543210\u200b"),
                ("pincode", "142026\u200b"),
                ("preferredDate", f"{_future_date(4)}\ufeff"),
                ("serviceType", "soil_testing\u200b"),
            ]
            for field, bad_val in cases:
                st, _, data = srv.request_json("POST", "/api/bookings", self._base_booking(**{field: bad_val}))
                self.assertEqual(st, 400, f"Invisible Cf char in {field} should be rejected")
                self.assertIn(field, data.get("fields", {}))

    def test_single_line_fields_reject_leading_or_trailing_newlines_and_tabs(self) -> None:
        with _EphemeralAppServer() as srv:
            cases = [
                {"phone": "9876543210\n"},
                {"fullName": "\tHarpreet Singh\n"},
                {"pincode": "142026\r"},
                {"preferredDate": f"{_future_date(4)}\n"},
            ]
            for ov in cases:
                st, _, _ = srv.request_json("POST", "/api/bookings", self._base_booking(**ov))
                self.assertEqual(st, 400, f"Control char on single-line field {ov!r} must be rejected")

    def test_land_area_upper_bound_rejected(self) -> None:
        with _EphemeralAppServer() as srv:
            for bad_area in (1e308, 1_000_001.0):
                st, _, data = srv.request_json("POST", "/api/bookings", self._base_booking(landAreaAcres=bad_area))
                self.assertEqual(st, 400, f"Unbounded landAreaAcres={bad_area} should be rejected")
                self.assertIn("landAreaAcres", data.get("fields", {}))

    def test_booking_today_utc_accepted_and_yesterday_rejected(self) -> None:
        with _EphemeralAppServer() as srv:
            today_utc = datetime.now(timezone.utc).date().isoformat()
            yesterday_utc = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
            st_today, _, _ = srv.request_json("POST", "/api/bookings", self._base_booking(preferredDate=today_utc))
            self.assertEqual(st_today, 201)
            st_yest, _, _ = srv.request_json("POST", "/api/bookings", self._base_booking(preferredDate=yesterday_utc))
            self.assertEqual(st_yest, 400)


class TestT5SoilSensorAndAgronomy(unittest.TestCase):
    """Remote sensor redirect SSRF/timeout, malformed payloads, provenance, and agronomy bounds."""

    def test_remote_sensor_3xx_redirect_blocked_and_falls_back(self) -> None:
        class RedirHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                if self.path.startswith("/sensor"):
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/internal")
                    self.end_headers()
                else:
                    body = json.dumps({
                        "nitrogen": 444, "phosphorus": 22, "potassium": 222, "ph": 7.0,
                        "ec": 0.4, "moisture": 50, "humidity": 55, "temperature": 25,
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

        mock = ThreadingHTTPServer(("127.0.0.1", 0), RedirHandler)
        t = threading.Thread(target=mock.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{mock.server_port}/sensor"
            with _EphemeralAppServer(extra_env={"ECOWINGS_SENSOR_URL": url}) as srv:
                st, _, data = srv.request_json("GET", "/api/soil/sensor-reading")
                self.assertEqual(st, 200)
                self.assertEqual(data["source"], "simulated", "Remote sensor must NOT follow HTTP 302 redirects")
        finally:
            mock.shutdown()
            mock.server_close()
            t.join(timeout=2)

    def test_remote_sensor_slow_redirect_respects_timeout_budget(self) -> None:
        class SlowRedirHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                time.sleep(1.1)
                if self.path.startswith("/hop1"):
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/hop2")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"{}")

        mock = ThreadingHTTPServer(("127.0.0.1", 0), SlowRedirHandler)
        t = threading.Thread(target=mock.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{mock.server_port}/hop1"
            with _EphemeralAppServer(extra_env={"ECOWINGS_SENSOR_URL": url}) as srv:
                t0 = time.monotonic()
                st, _, data = srv.request_json("GET", "/api/soil/sensor-reading", timeout=10.0)
                elapsed = time.monotonic() - t0
                self.assertEqual(st, 200)
                self.assertEqual(data["source"], "simulated")
                self.assertLessEqual(elapsed, 2.0, f"Redirect chain exceeded timeout budget: {elapsed:.2f}s")
        finally:
            mock.shutdown()
            mock.server_close()
            t.join(timeout=2)

    def test_remote_sensor_malformed_and_oversized_payload_fallback(self) -> None:
        payloads = [
            b"[]",
            json.dumps({"nitrogen": 250, "phosphorus": 15}).encode("utf-8"),
            json.dumps({
                "nitrogen": "NaN", "phosphorus": 15, "potassium": 180,
                "ph": 7.0, "ec": 0.4, "moisture": 45, "humidity": 55, "temperature": 25,
            }).encode("utf-8"),
            json.dumps({
                "nitrogen": True, "phosphorus": 15, "potassium": 180,
                "ph": 7.0, "ec": 0.4, "moisture": 45, "humidity": 55, "temperature": 25,
            }).encode("utf-8"),
            b'{"padding":"' + (b"x" * 70_000) + b'"}',
        ]
        idx_holder = {"idx": 0}

        class BadPayloadHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                raw = payloads[idx_holder["idx"]]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        mock = ThreadingHTTPServer(("127.0.0.1", 0), BadPayloadHandler)
        t = threading.Thread(target=mock.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{mock.server_port}/sensor"
            with _EphemeralAppServer(extra_env={"ECOWINGS_SENSOR_URL": url}) as srv:
                for i in range(len(payloads)):
                    idx_holder["idx"] = i
                    st, _, data = srv.request_json("GET", "/api/soil/sensor-reading")
                    self.assertEqual(st, 200)
                    self.assertEqual(data["source"], "simulated", f"Payload index {i} should fall back")
        finally:
            mock.shutdown()
            mock.server_close()
            t.join(timeout=2)

    def test_soil_records_rejects_mismatched_mode_and_sensor_source(self) -> None:
        with _EphemeralAppServer() as srv:
            base = {
                "soilType": "Alluvial",
                "area": 2.0,
                "areaUnit": "acre",
                "targetCrop": "Wheat",
                "nitrogen": 250,
                "phosphorus": 18,
                "potassium": 190,
                "ph": 7.0,
                "ec": 0.5,
                "moisture": 45,
                "humidity": 55,
                "temperature": 25,
            }
            for mode, sensor_source in (("manual", "remote"), ("manual", "simulated"), ("sensor", "manual")):
                payload = dict(base, mode=mode, sensorSource=sensor_source)
                st, _, data = srv.request_json("POST", "/api/soil/records", payload)
                self.assertEqual(st, 400, f"Expected 400 for mode={mode}, sensorSource={sensor_source}")
                self.assertIn("error", data)

    def test_agronomy_exact_min_max_bounds_and_out_of_range_400(self) -> None:
        with _EphemeralAppServer() as srv:
            base = {
                "mode": "manual",
                "soilType": "Alluvial",
                "area": 1_000_000.0,
                "areaUnit": "hectare",
                "targetCrop": "Sugarcane",
                "nitrogen": 0.0,
                "phosphorus": 0.0,
                "potassium": 0.0,
                "ph": 0.0,
                "ec": 100.0,
                "moisture": 100.0,
                "humidity": 0.0,
                "temperature": -10.0,
            }
            st_ok, _, d_ok = srv.request_json("POST", "/api/soil/analyze", base)
            self.assertEqual(st_ok, 200)
            for val in d_ok["recommendations"]["fertilizers"].values():
                if isinstance(val, (int, float)):
                    self.assertTrue(math.isfinite(val))

            for bad_patch in (
                {"area": 1_000_001.0},
                {"nitrogen": 10_001.0},
                {"phosphorus": 5_001.0},
                {"potassium": 10_001.0},
                {"ec": 100.1},
                {"temperature": -10.1},
                {"temperature": 65.1},
                {"moisture": 100.1},
            ):
                p = dict(base)
                p.update(bad_patch)
                st_bad, _, _ = srv.request_json("POST", "/api/soil/analyze", p)
                self.assertEqual(st_bad, 400, f"Expected 400 for {bad_patch}")


class TestT5FrontendContractsAndStaticAudit(unittest.TestCase):
    """White-box source/contract checks for CSS contrast/ribbons, JS state, and E2E date rot."""

    def test_landing_css_ribbon_boxes_preserve_tint_and_kicker_contrast(self) -> None:
        css = (PROJECT_ROOT / "frontend" / "css" / "landing.css").read_text(encoding="utf-8")
        box_block = re.search(r"\.ew-landing-ribbon-box\s*\{([^}]*)\}", css)
        self.assertIsNotNone(box_block)
        assert box_block is not None
        self.assertNotIn(
            "background-color: var(--bg-primary)",
            box_block.group(1),
            ".ew-landing-ribbon-box must not override .ew-ribbon--* background tint to solid white",
        )
        kicker_block = re.search(r"\.ew-landing-section-kicker\s*\{([^}]*)\}", css)
        self.assertIsNotNone(kicker_block)
        assert kicker_block is not None
        self.assertIn(
            "var(--green-900)",
            kicker_block.group(1),
            ".ew-landing-section-kicker should use --green-900 for WCAG AA >= 4.5:1 contrast",
        )

    def test_common_js_avoids_session_storage_cookie_logout_desync(self) -> None:
        js = (PROJECT_ROOT / "frontend" / "js" / "common.js").read_text(encoding="utf-8")
        self.assertNotIn(
            "global.sessionStorage.setItem(TOKEN_STORAGE_KEY",
            js,
            "common.js should not shadow HttpOnly cookie with per-tab sessionStorage X-EcoWings-Token",
        )
        self.assertNotIn(
            "sessionStorage",
            js,
            "common.js should rely on shared HttpOnly ecowings_session cookie across tabs",
        )

    def test_soil_dashboard_js_handles_sensor_override_and_admin_filter_auto_apply(self) -> None:
        js = (PROJECT_ROOT / "frontend" / "js" / "soil-dashboard.js").read_text(encoding="utf-8")
        self.assertRegex(
            js,
            r"admin-filter-crop.*addEventListener\(\s*['\"]change['\"]",
            "Admin soil filter dropdowns should auto-apply on change",
        )
        self.assertIn(
            "Manual Override",
            js,
            "Editing parameters while in sensor mode should visibly indicate manual override / switch mode",
        )
        self.assertIn(
            "sensorFetchSeq",
            js,
            "soil-dashboard.js must guard fetchSensorReading() against stale async responses",
        )
        self.assertIn(
            "analysisSeq",
            js,
            "soil-dashboard.js must guard runAnalysis() against stale async responses",
        )

    def test_soil_dashboard_proto_tag_contrast_and_technologies_docs(self) -> None:
        html = (PROJECT_ROOT / "frontend" / "soil-dashboard.html").read_text(encoding="utf-8")
        self.assertIn("#115E59", html, ".ew-source-proto must use #115E59 for >=4.5:1 WCAG AA contrast")
        self.assertNotIn("color: #0F766E", html)

        tech = (PROJECT_ROOT / "TECHNOLOGIES.md").read_text(encoding="utf-8")
        self.assertIn("ecowings_session", tech)
        self.assertIn("test_tier5_adversarial.py", tech)
        self.assertIn("e2e/", tech)

    def test_e2e_booking_dates_are_dynamic_not_hardcoded_2026(self) -> None:
        harness_src = (PROJECT_ROOT / "tests" / "e2e" / "harness.py").read_text(encoding="utf-8")
        cdp_src = (PROJECT_ROOT / "tests" / "e2e" / "verify_rendered_e2e.mjs").read_text(encoding="utf-8")
        self.assertNotIn('"2026-12-20"', harness_src, "harness.py must use dynamic future date")
        self.assertNotIn('"2026-12-25"', cdp_src, "verify_rendered_e2e.mjs must use dynamic future date")

    def test_test_foundation_requires_200_for_html_routes(self) -> None:
        src = (PROJECT_ROOT / "tests" / "test_foundation.py").read_text(encoding="utf-8")
        self.assertNotIn("assertIn(st_html, (200, 404))", src)


class TestT5SoilSensorRaceBrowserCDP(unittest.TestCase):
    """Live headless Chrome CDP regression test for delayed-sensor vs manual edit/switch race."""

    def test_delayed_remote_sensor_does_not_overwrite_manual_override_or_manual_entry(self) -> None:
        chrome_path = os.environ.get(
            "ECOWINGS_CHROME_PATH",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        )
        if not Path(chrome_path).is_file():
            self.skipTest(f"Chrome executable not found at {chrome_path}")

        gate_lock = threading.Lock()
        gate_state: dict[str, Any] = {
            "armed": False,
            "arrived": threading.Event(),
            "release": threading.Event(),
        }

        class GatedSensorHandler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/control/wait-arrived"):
                    arrived = gate_state["arrived"].wait(timeout=5.0)
                    self._send_json(200, {"arrived": arrived})
                    return

                if self.path.startswith("/sensor"):
                    should_gate = False
                    with gate_lock:
                        if gate_state["armed"]:
                            gate_state["armed"] = False
                            should_gate = True
                    if should_gate:
                        gate_state["arrived"].set()
                        gate_state["release"].wait(timeout=1.2)
                    self._send_json(
                        200,
                        {
                            "nitrogen": 111,
                            "phosphorus": 22,
                            "potassium": 150,
                            "ph": 6.8,
                            "ec": 0.42,
                            "moisture": 48,
                            "humidity": 56,
                            "temperature": 26,
                            "soilType": "Alluvial",
                            "capturedAt": "2026-12-17T12:00:00Z",
                        },
                    )
                    return

                self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length > 0:
                    self.rfile.read(length)
                if self.path.startswith("/control/arm"):
                    with gate_lock:
                        gate_state["arrived"].clear()
                        gate_state["release"].clear()
                        gate_state["armed"] = True
                    self._send_json(200, {"armed": True})
                    return
                if self.path.startswith("/control/release"):
                    gate_state["release"].set()
                    self._send_json(200, {"released": True})
                    return
                self._send_json(404, {"error": "not found"})

        mock_srv = ThreadingHTTPServer(("127.0.0.1", 0), GatedSensorHandler)
        mock_thread = threading.Thread(target=mock_srv.serve_forever, daemon=True)
        mock_thread.start()

        node_script = r"""
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const baseUrl = process.env.ECOWINGS_BASE_URL;
const mockCtrl = process.env.ECOWINGS_MOCK_CTRL;
const chromePath = process.env.ECOWINGS_CHROME_PATH;
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "ecowings_t5_chrome_"));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

function killTree(pid) {
  if (!pid) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], { stdio: "ignore" });
  } else {
    try { process.kill(pid, "SIGKILL"); } catch {}
  }
}

class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }
  async connect() {
    await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error("WS connect timeout")), 10000);
      this.ws.addEventListener("open", () => { clearTimeout(t); resolve(); });
      this.ws.addEventListener("error", (e) => { clearTimeout(t); reject(new Error(String(e.message || e))); });
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(typeof ev.data === "string" ? ev.data : String(ev.data));
      if (msg.id !== undefined) {
        const entry = this.pending.get(msg.id);
        if (entry) {
          this.pending.delete(msg.id);
          if (msg.error) entry.reject(new Error(JSON.stringify(msg.error)));
          else entry.resolve(msg.result || {});
        }
      } else if (msg.method) {
        for (const fn of (this.listeners.get(msg.method) || [])) fn(msg.params || {});
      }
    });
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}, timeoutMs = 15000) {
    const id = this.id++;
    return new Promise((resolve, reject) => {
      const t = setTimeout(() => { this.pending.delete(id); reject(new Error(`Timeout: ${method}`)); }, timeoutMs);
      this.pending.set(id, {
        resolve: (v) => { clearTimeout(t); resolve(v); },
        reject: (e) => { clearTimeout(t); reject(e); },
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evaluate(expr) {
    const res = await this.send("Runtime.evaluate", {
      expression: `(async () => (${expr}))()`,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) throw new Error(`Eval error: ${JSON.stringify(res.exceptionDetails)}`);
    return res.result ? res.result.value : undefined;
  }
  close() { try { this.ws.close(); } catch {} }
}

const chrome = spawn(chromePath, [
  "--headless=new",
  "--no-sandbox",
  "--disable-gpu",
  "--disable-crash-reporter",
  "--no-first-run",
  "--no-default-browser-check",
  "--remote-debugging-port=0",
  "--window-size=1280,900",
  `--user-data-dir=${tmpDir}`,
  "about:blank",
], { stdio: ["ignore", "pipe", "pipe"] });

let cdp = null;
try {
  const wsBrowserUrl = await new Promise((resolve, reject) => {
    let buf = "";
    const t = setTimeout(() => reject(new Error(`Chrome startup timeout: ${buf}`)), 15000);
    chrome.stderr.on("data", (d) => {
      buf += d.toString("utf8");
      const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) { clearTimeout(t); resolve(m[1]); }
    });
    chrome.once("exit", (c) => { clearTimeout(t); reject(new Error(`Chrome exited ${c}: ${buf}`)); });
  });

  const cdpUrl = new URL(wsBrowserUrl);
  const targets = await (await fetch(`http://127.0.0.1:${cdpUrl.port}/json/list`)).json();
  const pageTarget = targets.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
  assert(pageTarget, "Missing page target");

  cdp = new CDP(pageTarget.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Network.enable");

  const waitForNextSensorResponse = () => new Promise((resolve, reject) => {
    const reqIds = new Set();
    const timer = setTimeout(() => reject(new Error("Timed out waiting for /api/soil/sensor-reading")), 10000);
    cdp.on("Network.requestWillBeSent", (p) => {
      if (p.request && p.request.url && p.request.url.includes("/api/soil/sensor-reading")) {
        reqIds.add(p.requestId);
      }
    });
    cdp.on("Network.loadingFinished", (p) => {
      if (reqIds.has(p.requestId)) {
        clearTimeout(timer);
        resolve();
      }
    });
  });

  const loadDone = new Promise((resolve) => {
    const t = setTimeout(resolve, 8000);
    cdp.on("Page.loadEventFired", () => { clearTimeout(t); resolve(); });
  });
  await cdp.send("Page.navigate", { url: `${baseUrl}/soil-dashboard` });
  await loadDone;

  // Wait for initial sensor read to complete cleanly
  const waitUntil = async (fnExpr, label) => {
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      const ok = await cdp.evaluate(fnExpr);
      if (ok) return;
      await sleep(50);
    }
    throw new Error(`Timed out waiting for: ${label}`);
  };

  await waitUntil(
    `!document.getElementById("btn-read-sensor").disabled && document.getElementById("sensor-source-badge").textContent === "Remote Sensor Live"`,
    "initial Remote Sensor Live load"
  );

  // Case A: While gated remote sensor fetch is in flight, user edits #param-nitrogen to 777 -> Manual Override
  await fetch(`${mockCtrl}/control/arm`, { method: "POST" });
  const respPromiseA = waitForNextSensorResponse();
  await cdp.evaluate(`(() => { document.getElementById("btn-mode-sensor").click(); return true; })()`);

  const arrivedA = await (await fetch(`${mockCtrl}/control/wait-arrived`)).json();
  assert(arrivedA.arrived, "Mock sensor did not observe in-flight /sensor request for Case A");

  const loadingBadge = await cdp.evaluate(`document.getElementById("sensor-source-badge").textContent`);
  assert(loadingBadge === "Reading Sensor...", `Expected loading badge 'Reading Sensor...', got '${loadingBadge}'`);

  const duringRace = await cdp.evaluate(`(() => {
    const nEl = document.getElementById("param-nitrogen");
    nEl.value = "777";
    nEl.dispatchEvent(new Event("input", { bubbles: true }));
    nEl.dispatchEvent(new Event("change", { bubbles: true }));
    return {
      n: nEl.value,
      badge: document.getElementById("sensor-source-badge").textContent,
      ribbon: document.getElementById("ribbon-mode-badge").textContent,
    };
  })()`);
  assert(duringRace.n === "777", `Expected n=777 during race, got ${JSON.stringify(duringRace)}`);
  assert(duringRace.badge === "Manual Override", `Expected Manual Override during race, got ${JSON.stringify(duringRace)}`);

  await fetch(`${mockCtrl}/control/release`, { method: "POST" });
  await respPromiseA;
  await sleep(120);

  const afterRaceA = await cdp.evaluate(`({
    n: document.getElementById("param-nitrogen").value,
    badge: document.getElementById("sensor-source-badge").textContent,
    ribbon: document.getElementById("ribbon-mode-badge").textContent,
    btnDisabled: document.getElementById("btn-read-sensor").disabled,
  })`);
  assert(afterRaceA.n === "777", `Stale sensor response overwrote nitrogen: ${JSON.stringify(afterRaceA)}`);
  assert(afterRaceA.badge === "Manual Override", `Stale sensor response reverted badge: ${JSON.stringify(afterRaceA)}`);
  assert(afterRaceA.ribbon === "Manual Override Mode", `Stale sensor response reverted ribbon: ${JSON.stringify(afterRaceA)}`);

  // Save record and confirm persisted recordId
  await cdp.evaluate(`(() => { document.getElementById("btn-save-record").click(); return true; })()`);
  await waitUntil(
    `!document.getElementById("soil-save-feedback").hidden && /EW-SH-/.test(document.getElementById("soil-save-feedback").textContent)`,
    "save record feedback"
  );
  const saveText = await cdp.evaluate(`document.getElementById("soil-save-feedback").textContent`);
  const recordMatch = saveText.match(/EW-SH-[A-Za-z0-9_-]+/);
  assert(recordMatch, `Missing recordId in save feedback: ${saveText}`);

  // Case B: Switch back to Sensor mode (verify still functional), then switch explicitly via #btn-mode-manual mid-flight
  await cdp.evaluate(`(() => { document.getElementById("btn-mode-sensor").click(); return true; })()`);
  await waitUntil(
    `!document.getElementById("btn-read-sensor").disabled && document.getElementById("sensor-source-badge").textContent === "Remote Sensor Live"`,
    "sensor mode recovery"
  );

  await fetch(`${mockCtrl}/control/arm`, { method: "POST" });
  const respPromiseB = waitForNextSensorResponse();
  await cdp.evaluate(`(() => { document.getElementById("btn-mode-sensor").click(); return true; })()`);

  const arrivedB = await (await fetch(`${mockCtrl}/control/wait-arrived`)).json();
  assert(arrivedB.arrived, "Mock sensor did not observe in-flight /sensor request for Case B");

  await cdp.evaluate(`(() => {
    document.getElementById("btn-mode-manual").click();
    const nEl = document.getElementById("param-nitrogen");
    nEl.value = "888";
    nEl.dispatchEvent(new Event("input", { bubbles: true }));
    nEl.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  })()`);

  await fetch(`${mockCtrl}/control/release`, { method: "POST" });
  await respPromiseB;
  await sleep(120);

  const afterRaceB = await cdp.evaluate(`({
    n: document.getElementById("param-nitrogen").value,
    badge: document.getElementById("sensor-source-badge").textContent,
    ribbon: document.getElementById("ribbon-mode-badge").textContent,
    sensorCtrlHidden: document.getElementById("sensor-controls").hidden,
  })`);
  assert(afterRaceB.n === "888", `Stale sensor response overwrote manual entry nitrogen: ${JSON.stringify(afterRaceB)}`);
  assert(afterRaceB.badge === "Manual Entry", `Stale sensor response reverted Manual Entry badge: ${JSON.stringify(afterRaceB)}`);
  assert(afterRaceB.ribbon === "Manual Entry Mode", `Stale sensor response reverted Manual Entry Mode ribbon: ${JSON.stringify(afterRaceB)}`);
  assert(afterRaceB.sensorCtrlHidden === true, "Sensor controls should stay hidden in manual mode");

  console.log(JSON.stringify({ status: "PASS", recordId: recordMatch[0], afterRaceA, afterRaceB }));
} finally {
  if (cdp) {
    try { await Promise.race([cdp.send("Browser.close", {}, 1500), sleep(1500)]); } catch {}
    cdp.close();
  }
  killTree(chrome.pid);
  try { chrome.stdout?.destroy(); } catch {}
  try { chrome.stderr?.destroy(); } catch {}
  await sleep(200);
  try { fs.rmSync(tmpDir, { recursive: true, force: true, maxRetries: 15, retryDelay: 150 }); } catch {}
}
"""

        try:
            mock_url = f"http://127.0.0.1:{mock_srv.server_port}/sensor"
            mock_ctrl = f"http://127.0.0.1:{mock_srv.server_port}"
            with _EphemeralAppServer(extra_env={"ECOWINGS_SENSOR_URL": mock_url}) as srv:
                env = os.environ.copy()
                env["ECOWINGS_BASE_URL"] = f"http://127.0.0.1:{srv.port}"
                env["ECOWINGS_MOCK_CTRL"] = mock_ctrl
                env["ECOWINGS_CHROME_PATH"] = chrome_path
                proc = subprocess.run(
                    ["node", "--input-type=module", "-"],
                    input=node_script,
                    cwd=str(PROJECT_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=45,
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"Chrome CDP race regression failed ({proc.returncode}).\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
                )
                result = json.loads(proc.stdout.strip())
                self.assertEqual(result["status"], "PASS")
                record_id = result["recordId"]

                assert srv.data_dir is not None
                soil_json = json.loads((srv.data_dir / "soil_analytics.json").read_text(encoding="utf-8"))
                saved = next((r for r in soil_json["records"] if r["id"] == record_id), None)
                self.assertIsNotNone(saved, f"Saved record {record_id} missing from soil_analytics.json")
                assert saved is not None
                self.assertEqual(saved["nitrogen"], 777.0)
                self.assertEqual(saved["mode"], "manual")
                self.assertEqual(saved["sensor_source"], "manual")
        finally:
            mock_srv.shutdown()
            mock_srv.server_close()
            mock_thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
