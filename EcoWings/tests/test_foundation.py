"""Milestone 1 foundation tests: config, DB isolation, auth/RBAC, HTTP server, and assets."""

from __future__ import annotations

import concurrent.futures
import contextlib
from datetime import datetime, timedelta, timezone
import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app import create_server
from backend import auth, config, db


class EcoWingsFoundationTests(unittest.TestCase):
    """Comprehensive verification for EcoWings Milestone 1 foundation."""

    def setUp(self) -> None:
        self._orig_env = {
            "ECOWINGS_DATA_DIR": os.environ.get("ECOWINGS_DATA_DIR"),
            "ECOWINGS_PORT": os.environ.get("ECOWINGS_PORT"),
            "ECOWINGS_AUTH_SECRET": os.environ.get("ECOWINGS_AUTH_SECRET"),
            "ECOWINGS_SENSOR_URL": os.environ.get("ECOWINGS_SENSOR_URL"),
        }
        self._temp_dir = tempfile.TemporaryDirectory(prefix="ecowings_m1_test_")
        self.temp_data_dir = Path(self._temp_dir.name) / "data"
        os.environ["ECOWINGS_DATA_DIR"] = str(self.temp_data_dir)
        os.environ.pop("ECOWINGS_AUTH_SECRET", None)
        self._default_data_existed_before = (config.BASE_DIR / "data").exists()

    def tearDown(self) -> None:
        for key, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._temp_dir.cleanup()

    def test_config_channels_presets_and_dynamic_env(self) -> None:
        channels = config.FORUM_CHANNELS
        self.assertEqual(len(channels), 37)
        national = [c for c in channels if c["type"] == "national"]
        states = [c for c in channels if c["type"] == "state"]
        uts = [c for c in channels if c["type"] == "ut"]
        self.assertEqual(len(national), 1)
        self.assertEqual(national[0]["id"], "pan-india")
        self.assertEqual(len(states), 28)
        self.assertEqual(len(uts), 8)

        ids = [c["id"] for c in channels]
        names = [c["name"] for c in channels]
        self.assertEqual(len(set(ids)), 37)
        self.assertEqual(len(set(names)), 37)
        self.assertEqual(len(config.FORUM_CHANNEL_MAP), 37)

        roles = {u["role"] for u in config.PRESET_USERS}
        self.assertEqual(roles, {"farmer", "admin", "expert", "mentor"})

        # Dynamic env var resolution without import-time caching
        alt_dir = Path(self._temp_dir.name) / "alt_data"
        os.environ["ECOWINGS_DATA_DIR"] = str(alt_dir)
        os.environ["ECOWINGS_PORT"] = "9123"
        self.assertEqual(config.get_data_dir(), alt_dir)
        self.assertEqual(config.get_port(), 9123)

        os.environ["ECOWINGS_PORT"] = ""
        self.assertEqual(config.get_port(), 8000)

    def test_db_isolation_and_delete_journal_mode(self) -> None:
        db.init_all_dbs()

        for name in ("bookings", "soil_analytics", "forum"):
            db_path = db.get_db_path(name)
            json_path = db.get_json_path(name)
            self.assertTrue(db_path.is_file(), f"Missing {db_path}")
            self.assertTrue(json_path.is_file(), f"Missing {json_path}")
            self.assertEqual(db_path.parent, self.temp_data_dir)

            with contextlib.closing(db.get_db_connection(name)) as conn:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
                self.assertEqual(str(mode).lower(), "delete")

        with self.assertRaises(ValueError):
            db.get_db_connection("nonexistent")

        # Bookings & soil_analytics start clean
        bookings_json = json.loads(db.get_json_path("bookings").read_text(encoding="utf-8"))
        soil_json = json.loads(db.get_json_path("soil_analytics").read_text(encoding="utf-8"))
        self.assertEqual(bookings_json["count"], 0)
        self.assertEqual(soil_json["count"], 0)

        # Writing to forum leaves bookings and soil_analytics untouched
        with db.db_transaction("forum") as conn:
            conn.execute(
                """
                INSERT INTO posts (
                    id, channel_id, title, body, language, crop_tag,
                    author_name, author_role, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "EW-FP-TEST-1",
                    "pan-india",
                    "Test Isolation Post",
                    "Checking forum isolation",
                    "en",
                    "Wheat",
                    "Tester",
                    "farmer",
                    db.utc_now_iso(),
                ),
            )
        db.sync_json_mirror("forum")

        bookings_json_after = json.loads(db.get_json_path("bookings").read_text(encoding="utf-8"))
        soil_json_after = json.loads(
            db.get_json_path("soil_analytics").read_text(encoding="utf-8")
        )
        self.assertEqual(bookings_json_after["count"], 0)
        self.assertEqual(soil_json_after["count"], 0)

        # Ensure ./data in project root was NOT created by running DB init
        if not self._default_data_existed_before:
            self.assertFalse((config.BASE_DIR / "data").exists())

    def test_utf8_bilingual_mirror_idempotent_seed_and_concurrency(self) -> None:
        db.init_all_dbs()
        db.seed_all_dbs()
        db.seed_all_dbs()  # Idempotent second call

        forum_raw = db.get_json_path("forum").read_text(encoding="utf-8")
        forum_payload = json.loads(forum_raw)
        self.assertEqual(forum_payload["postCount"], len(db.SEED_FORUM_POSTS))
        self.assertEqual(forum_payload["replyCount"], len(db.SEED_FORUM_REPLIES))

        # Verify Devanagari is stored unescaped in JSON mirror (ensure_ascii=False)
        self.assertIn("नैनो यूरिया", forum_raw)
        self.assertIn("मृदा स्वास्थ्य कार्ड", forum_raw)

        # Concurrent writes under per-DB RLock
        def insert_post(idx: int) -> None:
            with db.db_transaction("forum") as conn:
                conn.execute(
                    """
                    INSERT INTO posts (
                        id, channel_id, title, body, language, crop_tag,
                        author_name, author_role, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"EW-FP-CONC-{idx}",
                        "uttar-pradesh",
                        f"समवर्ती परीक्षण {idx}",
                        f"Concurrent Devanagari UTF-8 check {idx}: गेहूँ और धान",
                        "bilingual",
                        "Wheat",
                        "Ramesh Kumar",
                        "farmer",
                        db.utc_now_iso(),
                    ),
                )
            db.sync_json_mirror("forum")

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(insert_post, range(6)))

        final_forum = json.loads(db.get_json_path("forum").read_text(encoding="utf-8"))
        self.assertEqual(final_forum["postCount"], len(db.SEED_FORUM_POSTS) + 6)

    def test_auth_tokens_and_rbac(self) -> None:
        # Credential validation
        admin_user = auth.authenticate_user("ADMIN.CRM@ecowings.in", "Admin@123")
        self.assertIsNotNone(admin_user)
        assert admin_user is not None
        self.assertEqual(admin_user["role"], "admin")
        self.assertNotIn("password", admin_user)

        farmer_user = auth.authenticate_user("ramesh.farmer@ecowings.in", "Farmer@123")
        self.assertIsNotNone(farmer_user)
        assert farmer_user is not None
        self.assertEqual(farmer_user["role"], "farmer")

        self.assertIsNone(auth.authenticate_user("admin.crm@ecowings.in", "WrongPass"))
        self.assertIsNone(auth.authenticate_user("nobody@ecowings.in", "Admin@123"))
        self.assertIsNone(auth.authenticate_user("admin.crm@ecowings.in", "पासवर्ड"))
        self.assertIsNone(auth.authenticate_user("admin.crm@ecowings.in", "\ud800"))
        self.assertIsNone(auth.authenticate_user(None, "Admin@123"))  # type: ignore[arg-type]
        self.assertIsNone(auth.authenticate_user("admin.crm@ecowings.in", 123))  # type: ignore[arg-type]

        # Token creation, tampering, and expiry
        token = auth.create_token(admin_user)
        verified = auth.verify_token(token)
        self.assertEqual(verified, admin_user)

        tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
        self.assertIsNone(auth.verify_token(tampered))
        self.assertIsNone(auth.verify_token("not-a-valid-token"))

        expired = auth.create_token(admin_user, ttl_seconds=-5)
        self.assertIsNone(auth.verify_token(expired))

        # Header extraction precedence
        farmer_token = auth.create_token(farmer_user)
        extracted_bearer = auth.get_current_user(
            {
                "Authorization": f"Bearer {token}",
                "X-EcoWings-Token": farmer_token,
                "Cookie": f"{config.SESSION_COOKIE_NAME}={farmer_token}",
            }
        )
        self.assertEqual(extracted_bearer["role"], "admin")

        extracted_custom = auth.get_current_user(
            {
                "X-EcoWings-Token": farmer_token,
                "Cookie": f"{config.SESSION_COOKIE_NAME}={token}",
            }
        )
        self.assertEqual(extracted_custom["role"], "farmer")

        # Invalid explicit Authorization header must not fall back to cookie
        invalid_bearer = auth.get_current_user(
            {
                "Authorization": "Bearer invalid.token",
                "Cookie": f"{config.SESSION_COOKIE_NAME}={token}",
            }
        )
        self.assertIsNone(invalid_bearer)

        # RBAC helper
        self.assertEqual(auth.require_admin(None)[0], 401)
        self.assertEqual(auth.require_admin(farmer_user)[0], 403)
        self.assertIsNone(auth.require_admin(admin_user))

    def test_http_server_routes_rbac_assets_and_security(self) -> None:
        server = create_server(port=0)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def request_raw(
            method: str,
            path: str,
            body: bytes | None = None,
            headers: dict[str, str] | None = None,
        ) -> tuple[int, dict[str, str], bytes]:
            conn = http.client.HTTPConnection(config.HOST, port, timeout=5)
            try:
                conn.request(method, path, body=body, headers=headers or {})
                resp = conn.getresponse()
                raw = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                return resp.status, resp_headers, raw
            finally:
                conn.close()

        try:
            # 1. Health & Presets
            status, hdrs, raw = request_raw("GET", "/api/health")
            self.assertEqual(status, 200)
            self.assertIn("charset=utf-8", hdrs.get("content-type", "").lower())
            self.assertEqual(
                json.loads(raw.decode("utf-8")),
                {"status": "ok", "databases": ["bookings", "soil_analytics", "forum"]},
            )

            status, _, raw = request_raw("GET", "/api/auth/presets")
            self.assertEqual(status, 200)
            self.assertEqual(len(json.loads(raw.decode("utf-8"))["presets"]), 4)

            # 2. Auth login / me / logout round-trip
            status, _, _ = request_raw(
                "POST",
                "/api/auth/login",
                body=json.dumps({"email": "admin.crm@ecowings.in", "password": "wrong"}).encode(
                    "utf-8"
                ),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 401)

            # Non-ASCII (Hindi) password & non-string JSON inputs must return 401 cleanly (never 500)
            for bad_login_payload in (
                {"email": "admin.crm@ecowings.in", "password": "पासवर्ड"},
                {"email": None, "password": 123},
                {},
            ):
                st_bad_login, _, _ = request_raw(
                    "POST",
                    "/api/auth/login",
                    body=json.dumps(bad_login_payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json; charset=utf-8"},
                )
                self.assertEqual(st_bad_login, 401)

            st_surrogate, _, _ = request_raw(
                "POST",
                "/api/auth/login",
                body=b'{"email": "admin.crm@ecowings.in", "password": "\\ud800"}',
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            self.assertEqual(st_surrogate, 401)

            status, hdrs, raw = request_raw(
                "POST",
                "/api/auth/login",
                body=json.dumps(
                    {"email": "admin.crm@ecowings.in", "password": "Admin@123"}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            set_cookie = hdrs.get("set-cookie", "")
            self.assertIn("ecowings_session=", set_cookie)
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("SameSite=Lax", set_cookie)
            admin_token = json.loads(raw.decode("utf-8"))["token"]
            cookie_pair = set_cookie.split(";", 1)[0]

            # Me via Cookie, X-EcoWings-Token, and Bearer
            for auth_hdr in (
                {"Cookie": cookie_pair},
                {"X-EcoWings-Token": admin_token},
                {"Authorization": f"Bearer {admin_token}"},
            ):
                st, _, body = request_raw("GET", "/api/auth/me", headers=auth_hdr)
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(body.decode("utf-8"))["user"]["role"], "admin")

            # Farmer login
            status, _, raw = request_raw(
                "POST",
                "/api/auth/login",
                body=json.dumps(
                    {"email": "ramesh.farmer@ecowings.in", "password": "Farmer@123"}
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            farmer_token = json.loads(raw.decode("utf-8"))["token"]

            # Logout clears cookie and anonymous /me returns null
            status, hdrs, raw = request_raw("POST", "/api/auth/logout", body=b"{}")
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=0", hdrs.get("set-cookie", ""))
            status, _, raw = request_raw("GET", "/api/auth/me")
            self.assertEqual(status, 200)
            self.assertIsNone(json.loads(raw.decode("utf-8"))["user"])

            # 3. Create a valid booking so Admin RBAC & PATCH contract can be tested end-to-end
            future_date = (datetime.now(timezone.utc).date() + timedelta(days=3)).isoformat()
            st_book_ok, _, raw_book_ok = request_raw(
                "POST",
                "/api/bookings",
                body=json.dumps(
                    {
                        "fullName": "Foundation Smoke Farmer",
                        "phone": "9876543210",
                        "email": "smoke@ecowings.in",
                        "state": "Punjab",
                        "district": "Ludhiana",
                        "village": "Jagraon",
                        "pincode": "142026",
                        "landAreaAcres": 2.5,
                        "serviceType": "soil_testing",
                        "preferredDate": future_date,
                        "targetCrop": "Wheat",
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            self.assertEqual(st_book_ok, 201)
            created_booking_id = json.loads(raw_book_ok.decode("utf-8"))["bookingId"]

            # 4. Admin RBAC on implemented Admin/CRM & Soil Analytics routes (401 unauth, 403 farmer, 200 admin)
            patch_valid_body = json.dumps({"status": "Confirmed"}).encode("utf-8")
            for method, path, req_body in (
                ("GET", "/api/admin/bookings", None),
                ("PATCH", f"/api/admin/bookings/{created_booking_id}", patch_valid_body),
                ("GET", "/api/admin/soil-records", None),
            ):
                req_hdrs = {"Content-Type": "application/json"} if req_body is not None else {}
                st_unauth, _, _ = request_raw(method, path, body=req_body, headers=req_hdrs)
                self.assertEqual(st_unauth, 401)

                st_farmer, _, _ = request_raw(
                    method,
                    path,
                    body=req_body,
                    headers={**req_hdrs, "X-EcoWings-Token": farmer_token},
                )
                self.assertEqual(st_farmer, 403)

                st_admin, _, raw_admin = request_raw(
                    method,
                    path,
                    body=req_body,
                    headers={**req_hdrs, "X-EcoWings-Token": admin_token},
                )
                self.assertEqual(st_admin, 200)
                admin_payload = json.loads(raw_admin.decode("utf-8"))
                if path == "/api/admin/bookings":
                    self.assertIn("bookings", admin_payload)
                    self.assertIn("counts", admin_payload)
                elif path.startswith("/api/admin/bookings/"):
                    self.assertEqual(admin_payload["booking"]["status"], "Confirmed")
                else:
                    self.assertIn("summary", admin_payload)
                    self.assertIn("records", admin_payload)

            # Nonexistent booking ID enforces RBAC (401/403) before returning 404 for admin
            st_missing_unauth, _, _ = request_raw(
                "PATCH",
                "/api/admin/bookings/EW-BK-1",
                body=patch_valid_body,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st_missing_unauth, 401)
            st_missing_farmer, _, _ = request_raw(
                "PATCH",
                "/api/admin/bookings/EW-BK-1",
                body=patch_valid_body,
                headers={"Content-Type": "application/json", "X-EcoWings-Token": farmer_token},
            )
            self.assertEqual(st_missing_farmer, 403)
            st_missing_admin, _, _ = request_raw(
                "PATCH",
                "/api/admin/bookings/EW-BK-1",
                body=patch_valid_body,
                headers={"Content-Type": "application/json", "X-EcoWings-Token": admin_token},
            )
            self.assertEqual(st_missing_admin, 404)

            # Implemented public/farmer API contracts (GET 200 channels/metadata; POST {} -> 400 validation)
            st_channels, _, raw_channels = request_raw("GET", "/api/forum/channels")
            self.assertEqual(st_channels, 200)
            self.assertEqual(len(json.loads(raw_channels.decode("utf-8"))["channels"]), 37)

            st_soil_meta, _, raw_soil_meta = request_raw("GET", "/api/soil/metadata")
            self.assertEqual(st_soil_meta, 200)
            soil_meta_payload = json.loads(raw_soil_meta.decode("utf-8"))
            self.assertIn("soilTypes", soil_meta_payload)
            self.assertIn("crops", soil_meta_payload)
            self.assertIn("safeLimits", soil_meta_payload)

            for post_path in ("/api/forum/posts", "/api/bookings", "/api/soil/analyze"):
                st_empty_post, _, _ = request_raw(
                    "POST",
                    post_path,
                    body=b"{}",
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_empty_post, 400)

            # 5. All M2-M5 HTML routes return 200 with UTF-8 HTML
            for html_route in ("/", "/forum", "/booking", "/soil-dashboard"):
                st_html, hdrs_html, _ = request_raw("GET", html_route)
                self.assertEqual(st_html, 200)
                self.assertIn("text/html", hdrs_html.get("content-type", "").lower())
                self.assertIn("charset=utf-8", hdrs_html.get("content-type", "").lower())

            # 6. Static M1 CSS & JS assets served with UTF-8
            st_css, hdrs_css, raw_css = request_raw("GET", "/css/styles.css")
            self.assertEqual(st_css, 200)
            self.assertIn("text/css", hdrs_css.get("content-type", "").lower())
            self.assertIn("charset=utf-8", hdrs_css.get("content-type", "").lower())
            self.assertIn("--green-700", raw_css.decode("utf-8"))

            st_js, hdrs_js, raw_js = request_raw("GET", "/js/common.js")
            self.assertEqual(st_js, 200)
            self.assertIn("application/javascript", hdrs_js.get("content-type", "").lower())
            self.assertIn("charset=utf-8", hdrs_js.get("content-type", "").lower())
            self.assertIn("ecowingsFetch", raw_js.decode("utf-8"))

            # 7. Path traversal & malformed request hardening
            for bad_path in ("/../app.py", "/%2e%2e/app.py", "/css/../../app.py"):
                st_bad, _, _ = request_raw("GET", bad_path)
                self.assertIn(st_bad, (403, 404))

            st_404, _, _ = request_raw("GET", "/api/nonexistent")
            self.assertEqual(st_404, 404)

            st_400, _, _ = request_raw(
                "POST",
                "/api/auth/login",
                body=b"{invalid json",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st_400, 400)

            oversized = b"{" + b" " * (config.MAX_JSON_BODY_BYTES + 16) + b"}"
            for _ in range(5):
                st_413, _, _ = request_raw(
                    "POST",
                    "/api/auth/login",
                    body=oversized,
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_413, 413)

            st_patch_413, _, _ = request_raw(
                "PATCH",
                "/api/admin/bookings/EW-BK-1",
                body=oversized,
                headers={
                    "Content-Type": "application/json",
                    "X-EcoWings-Token": admin_token,
                },
            )
            self.assertEqual(st_patch_413, 413)

            # 3 MiB (> 2 * MAX_JSON_BODY_BYTES) must return 413 cleanly without WinError 10053
            oversized_3mib = b"{" + b" " * (3 * 1024 * 1024 - 2) + b"}"
            for _ in range(5):
                st_3mib_hc, _, _ = request_raw(
                    "POST",
                    "/api/auth/login",
                    body=oversized_3mib,
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_3mib_hc, 413)

                req = urllib.request.Request(
                    f"http://{config.HOST}:{port}/api/auth/login",
                    data=oversized_3mib,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 413)
                ctx.exception.close()

            # Strict ASCII-digit Content-Length parsing rejects '+5' and '1_000' with 400
            for bad_cl, sample_body in (("+5", b"12345"), ("1_000", b"{}")):
                with socket.create_connection((config.HOST, port), timeout=5) as sock:
                    raw_req = (
                        f"POST /api/auth/login HTTP/1.1\r\n"
                        f"Host: {config.HOST}:{port}\r\n"
                        f"Content-Type: application/json\r\n"
                        f"Content-Length: {bad_cl}\r\n"
                        f"Connection: close\r\n\r\n"
                    ).encode("ascii") + sample_body
                    sock.sendall(raw_req)
                    chunks: list[bytes] = []
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    raw_resp = b"".join(chunks)
                first_line = raw_resp.split(b"\r\n", 1)[0]
                self.assertIn(b"400", first_line, f"Unexpected response for Content-Length={bad_cl}: {first_line!r}")

            # 8. Confirm M1 documentation files exist
            self.assertTrue((config.BASE_DIR / "VISION_AND_MISSION.md").is_file())
            self.assertTrue((config.BASE_DIR / "TECHNOLOGIES.md").is_file())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

        if not self._default_data_existed_before:
            self.assertFalse((config.BASE_DIR / "data").exists())


if __name__ == "__main__":
    unittest.main()
