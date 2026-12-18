"""Milestone 4 tests: service booking validation, DB isolation, and Admin/CRM RBAC."""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app import create_server
from backend import config, db


class EcoWingsBookingTests(unittest.TestCase):
    """Comprehensive API, validation, RBAC, concurrency, and DB isolation tests for M4."""

    def setUp(self) -> None:
        self._orig_env = {
            "ECOWINGS_DATA_DIR": os.environ.get("ECOWINGS_DATA_DIR"),
            "ECOWINGS_PORT": os.environ.get("ECOWINGS_PORT"),
            "ECOWINGS_AUTH_SECRET": os.environ.get("ECOWINGS_AUTH_SECRET"),
            "ECOWINGS_SENSOR_URL": os.environ.get("ECOWINGS_SENSOR_URL"),
        }
        self._temp_dir = tempfile.TemporaryDirectory(prefix="ecowings_m4_test_")
        self.temp_data_dir = Path(self._temp_dir.name) / "data"
        os.environ["ECOWINGS_DATA_DIR"] = str(self.temp_data_dir)
        os.environ.pop("ECOWINGS_AUTH_SECRET", None)
        self._default_data_existed_before = (config.BASE_DIR / "data").exists()

        self.server = create_server(port=0)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        try:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=3)
        finally:
            for key, prev in self._orig_env.items():
                if prev is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = prev
            self._temp_dir.cleanup()

        if not self._default_data_existed_before:
            self.assertFalse((config.BASE_DIR / "data").exists())

    def _request_raw(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection(config.HOST, self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, raw
        finally:
            conn.close()

    def _request_json(
        self,
        method: str,
        path: str,
        payload: Any = None,
        token: str | None = None,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        headers: dict[str, str] = {"Accept": "application/json"}
        body_bytes: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if token:
            headers["X-EcoWings-Token"] = token
        status, resp_headers, raw = self._request_raw(method, path, body=body_bytes, headers=headers)
        parsed = json.loads(raw.decode("utf-8")) if raw else {}
        return status, resp_headers, parsed

    def _login(self, email: str, password: str) -> str:
        status, _, data = self._request_json(
            "POST",
            "/api/auth/login",
            {"email": email, "password": password},
        )
        self.assertEqual(status, 200)
        return str(data["token"])

    @staticmethod
    def _future_date_str(days_ahead: int = 5) -> str:
        target = datetime.now(timezone.utc).date() + timedelta(days=days_ahead)
        return target.isoformat()

    @classmethod
    def _valid_booking_payload(cls, **overrides: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "fullName": "Harpreet Singh",
            "phone": "9876543210",
            "email": "harpreet@example.in",
            "state": "Punjab",
            "district": "Ludhiana",
            "village": "Jagraon",
            "pincode": "142026",
            "coordinates": "30.7850, 75.4730",
            "landAreaAcres": 4.5,
            "serviceType": "drone_spraying",
            "preferredDate": cls._future_date_str(7),
            "targetCrop": "Wheat",
            "notes": "Need early morning drone spray slot.",
        }
        payload.update(overrides)
        return payload

    def test_booking_pages_and_assets_served(self) -> None:
        for route in ("/booking", "/booking.html"):
            status, hdrs, raw = self._request_raw("GET", route)
            self.assertEqual(status, 200)
            self.assertIn("text/html", hdrs.get("content-type", "").lower())
            self.assertIn("charset=utf-8", hdrs.get("content-type", "").lower())
            html = raw.decode("utf-8")
            self.assertIn("Book a Service", html)
            self.assertIn("Admin / CRM Follow-Up Queue", html)
            self.assertIn("Restricted: Admin/CRM Access Required", html)

        status_js, hdrs_js, raw_js = self._request_raw("GET", "/js/booking.js")
        self.assertEqual(status_js, 200)
        self.assertIn("application/javascript", hdrs_js.get("content-type", "").lower())
        self.assertIn("syncAdminGate", raw_js.decode("utf-8"))

    def test_create_booking_anonymous_authenticated_utf8_and_server_defaults(self) -> None:
        # 1. Anonymous submission with optional fields omitted and spoofed status/crmNotes
        anon_payload = self._valid_booking_payload(
            email=None,
            coordinates=None,
            notes=None,
            state="uttar pradesh",
            status="Confirmed",
            crmNotes="Should be ignored",
            id="EW-BK-SPOOFED",
            submittedByUserId="usr-admin-1",
        )
        status, _, data = self._request_json("POST", "/api/bookings", anon_payload)
        self.assertEqual(status, 201)
        self.assertRegex(data["bookingId"], r"^EW-BK-\d{8}-[0-9A-F]{6}$")
        self.assertEqual(data["status"], "Pending")
        booking = data["booking"]
        self.assertEqual(booking["id"], data["bookingId"])
        self.assertEqual(booking["state"], "Uttar Pradesh")
        self.assertEqual(booking["status"], "Pending")
        self.assertEqual(booking["crmNotes"], "")
        self.assertEqual(booking["submittedByUserId"], "")
        self.assertEqual(booking["email"], "")
        self.assertEqual(booking["coordinates"], "")
        self.assertEqual(booking["notes"], "")
        self.assertEqual(booking["serviceLabel"], config.SERVICE_TYPES["drone_spraying"])

        # 2. Authenticated farmer with Devanagari UTF-8 text
        farmer_token = self._login("ramesh.farmer@ecowings.in", "Farmer@123")
        hindi_payload = self._valid_booking_payload(
            fullName="रमेश कुमार",
            state="Delhi",
            district="उत्तर दिल्ली",
            village="नरेला",
            targetCrop="गेहूँ",
            notes="सुबह ड्रोन छिड़काव और मृदा परीक्षण दोनों चाहिए।",
            serviceType="combo_soil_and_spray",
            landAreaAcres="2.75",
        )
        status_hi, _, data_hi = self._request_json(
            "POST", "/api/bookings", hindi_payload, token=farmer_token
        )
        self.assertEqual(status_hi, 201)
        b_hi = data_hi["booking"]
        self.assertEqual(b_hi["fullName"], "रमेश कुमार")
        self.assertEqual(b_hi["district"], "उत्तर दिल्ली")
        self.assertEqual(b_hi["village"], "नरेला")
        self.assertEqual(b_hi["targetCrop"], "गेहूँ")
        self.assertEqual(b_hi["landAreaAcres"], 2.75)
        self.assertEqual(b_hi["submittedByUserId"], "usr-farmer-1")

        # Verify bookings.json mirror preserves UTF-8 unescaped Devanagari
        raw_mirror = db.get_json_path("bookings").read_text(encoding="utf-8")
        self.assertIn("रमेश कुमार", raw_mirror)
        self.assertIn("गेहूँ", raw_mirror)
        mirror = json.loads(raw_mirror)
        self.assertEqual(mirror["count"], 2)

    def test_booking_validation_edge_cases(self) -> None:
        # Missing / empty required fields
        status, _, data = self._request_json("POST", "/api/bookings", {})
        self.assertEqual(status, 400)
        for req_field in (
            "fullName",
            "phone",
            "state",
            "district",
            "village",
            "pincode",
            "landAreaAcres",
            "serviceType",
            "preferredDate",
            "targetCrop",
        ):
            self.assertIn(req_field, data["fields"])

        # Invalid phone variants (including non-ASCII Devanagari digits & non-str)
        for bad_phone in ("5123456789", "987654321", "98765432101", "९८७६५४३२१०", "+919876543210", 9876543210):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(phone=bad_phone)
            )
            self.assertEqual(st, 400, f"Expected 400 for phone={bad_phone!r}")
            self.assertIn("phone", err["fields"])

        # Invalid email when non-empty
        for bad_email in ("not-an-email", "a@b", "user..name@example.com", 12345):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(email=bad_email)
            )
            self.assertEqual(st, 400, f"Expected 400 for email={bad_email!r}")
            self.assertIn("email", err["fields"])

        # Invalid states (Pan-India must be rejected for physical booking)
        for bad_state in ("Pan-India", "pan-india", "Atlantis", ""):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(state=bad_state)
            )
            self.assertEqual(st, 400, f"Expected 400 for state={bad_state!r}")
            self.assertIn("state", err["fields"])

        # Invalid pincodes (leading zero, wrong length, Devanagari digits)
        for bad_pin in ("011001", "11001", "1100012", "११०००१"):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(pincode=bad_pin)
            )
            self.assertEqual(st, 400, f"Expected 400 for pincode={bad_pin!r}")
            self.assertIn("pincode", err["fields"])

        # Invalid landAreaAcres (including Python bool True/False and NaN/Infinity)
        for bad_area in (0, -2.5, True, False, "abc", "", None):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(landAreaAcres=bad_area)
            )
            self.assertEqual(st, 400, f"Expected 400 for landAreaAcres={bad_area!r}")
            self.assertIn("landAreaAcres", err["fields"])

        for raw_nonfinite in ("NaN", "Infinity", "-Infinity"):
            raw_payload = self._valid_booking_payload()
            raw_payload["landAreaAcres"] = "__PLACEHOLDER__"
            raw_bytes = (
                json.dumps(raw_payload)
                .replace('"__PLACEHOLDER__"', raw_nonfinite)
                .encode("utf-8")
            )
            st, _, raw_resp = self._request_raw(
                "POST",
                "/api/bookings",
                body=raw_bytes,
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(st, 400)
            self.assertIn("landAreaAcres", json.loads(raw_resp.decode("utf-8"))["fields"])

        # Invalid serviceType
        st, _, err = self._request_json(
            "POST", "/api/bookings", self._valid_booking_payload(serviceType="unknown_service")
        )
        self.assertEqual(st, 400)
        self.assertIn("serviceType", err["fields"])

        # Invalid preferredDate (single digit month/day, calendar invalid, past UTC date)
        yesterday_utc = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        for bad_date in ("2026-1-5", "not-a-date", "2026-02-30", yesterday_utc):
            st, _, err = self._request_json(
                "POST", "/api/bookings", self._valid_booking_payload(preferredDate=bad_date)
            )
            self.assertEqual(st, 400, f"Expected 400 for preferredDate={bad_date!r}")
            self.assertIn("preferredDate", err["fields"])

        # Non-object JSON body rejected with 400
        st_arr, _, _ = self._request_raw(
            "POST",
            "/api/bookings",
            body=b"[]",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_arr, 400)

    def test_strict_rbac_and_route_boundaries(self) -> None:
        st_create, _, created = self._request_json(
            "POST", "/api/bookings", self._valid_booking_payload()
        )
        self.assertEqual(st_create, 201)
        booking_id = created["bookingId"]

        farmer_token = self._login("ramesh.farmer@ecowings.in", "Farmer@123")
        expert_token = self._login("dr.patel@ecowings.in", "Expert@123")
        mentor_token = self._login("meena.mentor@ecowings.in", "Mentor@123")
        admin_token = self._login("admin.crm@ecowings.in", "Admin@123")

        # Unauthenticated -> 401; non-admin roles -> 403
        for method, path, payload in (
            ("GET", "/api/admin/bookings", None),
            ("PATCH", f"/api/admin/bookings/{booking_id}", {"status": "Contacted"}),
        ):
            st_unauth, _, _ = self._request_json(method, path, payload=payload)
            self.assertEqual(st_unauth, 401)
            for non_admin_tok in (farmer_token, expert_token, mentor_token):
                st_forb, _, _ = self._request_json(
                    method, path, payload=payload, token=non_admin_tok
                )
                self.assertEqual(st_forb, 403)

        # Public/farmer GET on /api/bookings must never leak records (404)
        for tok in (None, farmer_token, admin_token):
            for public_get in ("/api/bookings", f"/api/bookings/{booking_id}"):
                st_get, _, _ = self._request_json("GET", public_get, token=tok)
                self.assertEqual(st_get, 404)

        # Unmatched POST/PATCH routes -> 404
        st_post_extra, _, _ = self._request_json("POST", "/api/bookings/extra", {})
        self.assertEqual(st_post_extra, 404)
        st_patch_public, _, _ = self._request_json(
            "PATCH", f"/api/bookings/{booking_id}", {"status": "Confirmed"}, token=admin_token
        )
        self.assertEqual(st_patch_public, 404)
        st_get_sub, _, _ = self._request_json(
            "GET", f"/api/admin/bookings/{booking_id}", token=admin_token
        )
        self.assertEqual(st_get_sub, 404)
        st_patch_root, _, _ = self._request_json(
            "PATCH", "/api/admin/bookings", {"status": "Confirmed"}, token=admin_token
        )
        self.assertEqual(st_patch_root, 404)

    def test_admin_filtering_counts_and_crm_updates(self) -> None:
        st1, _, b1 = self._request_json(
            "POST",
            "/api/bookings",
            self._valid_booking_payload(
                fullName="Gurpreet Gill",
                state="Punjab",
                serviceType="drone_spraying",
                targetCrop="Wheat",
            ),
        )
        self.assertEqual(st1, 201)
        st2, _, b2 = self._request_json(
            "POST",
            "/api/bookings",
            self._valid_booking_payload(
                fullName="सीता देवी",
                state="Maharashtra",
                district="नागपुर",
                village="काटोल",
                pincode="441302",
                serviceType="soil_testing",
                targetCrop="Cotton",
                notes="कपास खेत के लिए मिट्टी जांच",
            ),
        )
        self.assertEqual(st2, 201)

        admin_token = self._login("admin.crm@ecowings.in", "Admin@123")

        # Initial listing & counts
        st_list, _, list_data = self._request_json("GET", "/api/admin/bookings", token=admin_token)
        self.assertEqual(st_list, 200)
        self.assertEqual(list_data["counts"]["total"], 2)
        self.assertEqual(list_data["counts"]["filtered"], 2)
        self.assertEqual(list_data["counts"]["Pending"], 2)
        for st_name in config.BOOKING_STATUSES:
            self.assertIn(st_name, list_data["counts"])

        # Update status & UTF-8 CRM notes via PATCH
        id1 = b1["bookingId"]
        id2 = b2["bookingId"]
        st_p1, _, p1_data = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id1}",
            {"status": "Confirmed", "crmNotes": "Drone pilot assigned for 06:30 AM slot."},
            token=admin_token,
        )
        self.assertEqual(st_p1, 200)
        self.assertEqual(p1_data["booking"]["status"], "Confirmed")
        self.assertEqual(
            p1_data["booking"]["crmNotes"], "Drone pilot assigned for 06:30 AM slot."
        )

        # Notes-only PATCH keeps existing status
        st_p2, _, p2_data = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id2}",
            {"crmNotes": "किसान से फोन पर बात हुई, सैंपल कलेक्शन तय।"},
            token=admin_token,
        )
        self.assertEqual(st_p2, 200)
        self.assertEqual(p2_data["booking"]["status"], "Pending")

        # Status-only PATCH keeps existing crmNotes
        st_p2_status, _, p2_status_data = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id2}",
            {"status": "Scheduled"},
            token=admin_token,
        )
        self.assertEqual(st_p2_status, 200)
        self.assertEqual(p2_status_data["booking"]["status"], "Scheduled")
        self.assertEqual(
            p2_status_data["booking"]["crmNotes"],
            "किसान से फोन पर बात हुई, सैंपल कलेक्शन तय।",
        )

        # Query filtering: status, serviceType, state, Hindi search q
        _, _, f_status = self._request_json(
            "GET", "/api/admin/bookings?status=Confirmed", token=admin_token
        )
        self.assertEqual(len(f_status["bookings"]), 1)
        self.assertEqual(f_status["bookings"][0]["id"], id1)
        self.assertEqual(f_status["counts"]["total"], 2)
        self.assertEqual(f_status["counts"]["filtered"], 1)

        _, _, f_hindi = self._request_json(
            "GET",
            "/api/admin/bookings?state=Maharashtra&serviceType=soil_testing&q=%E0%A4%B8%E0%A5%80%E0%A4%A4%E0%A4%BE",
            token=admin_token,
        )
        self.assertEqual(len(f_hindi["bookings"]), 1)
        self.assertEqual(f_hindi["bookings"][0]["id"], id2)

        # Error cases on PATCH
        st_404, _, _ = self._request_json(
            "PATCH",
            "/api/admin/bookings/EW-BK-NOTFOUND",
            {"status": "Contacted"},
            token=admin_token,
        )
        self.assertEqual(st_404, 404)

        st_bad_status, _, err_status = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id1}",
            {"status": "BogusStatus"},
            token=admin_token,
        )
        self.assertEqual(st_bad_status, 400)
        self.assertIn("status", err_status["fields"])

        st_empty_patch, _, _ = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id1}",
            {},
            token=admin_token,
        )
        self.assertEqual(st_empty_patch, 400)

        st_bad_notes, _, err_notes = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id1}",
            {"crmNotes": 12345},
            token=admin_token,
        )
        self.assertEqual(st_bad_notes, 400)
        self.assertIn("crmNotes", err_notes["fields"])

        st_long_notes, _, err_long = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{id1}",
            {"crmNotes": "x" * 2001},
            token=admin_token,
        )
        self.assertEqual(st_long_notes, 400)
        self.assertIn("crmNotes", err_long["fields"])

    def test_concurrency_and_strict_database_isolation(self) -> None:
        def submit_one(idx: int) -> str:
            payload = self._valid_booking_payload(
                fullName=f"Farmer Concurrent {idx}",
                phone=f"987654321{idx % 10}",
            )
            st, _, data = self._request_json("POST", "/api/bookings", payload)
            self.assertEqual(st, 201)
            return str(data["bookingId"])

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(submit_one, range(8)))

        self.assertEqual(len(set(ids)), 8)

        bookings_mirror = json.loads(db.get_json_path("bookings").read_text(encoding="utf-8"))
        self.assertEqual(bookings_mirror["count"], 8)
        self.assertEqual(len(bookings_mirror["bookings"]), 8)

        # Verify soil_analytics and forum databases remain completely untouched
        soil_mirror = json.loads(db.get_json_path("soil_analytics").read_text(encoding="utf-8"))
        self.assertEqual(soil_mirror["count"], 0)
        self.assertEqual(soil_mirror["records"], [])

        forum_mirror = json.loads(db.get_json_path("forum").read_text(encoding="utf-8"))
        self.assertEqual(forum_mirror["postCount"], len(db.SEED_FORUM_POSTS))
        self.assertEqual(forum_mirror["replyCount"], len(db.SEED_FORUM_REPLIES))

    def test_regression_tiny_area_surrogates_control_and_invisible_chars(self) -> None:
        # 1. Tiny landAreaAcres that rounds to 0.0 must be rejected with 400
        for tiny_area in (0.00004, "0.00004", 0.00001):
            st, _, err = self._request_json(
                "POST",
                "/api/bookings",
                self._valid_booking_payload(landAreaAcres=tiny_area),
            )
            self.assertEqual(st, 400, f"Expected 400 for landAreaAcres={tiny_area!r}")
            self.assertIn("landAreaAcres", err["fields"])

        # Minimum representable 4-decimal positive value (0.0001) succeeds
        st_min_ok, _, min_ok = self._request_json(
            "POST",
            "/api/bookings",
            self._valid_booking_payload(landAreaAcres=0.0001),
        )
        self.assertEqual(st_min_ok, 201)
        self.assertEqual(min_ok["booking"]["landAreaAcres"], 0.0001)
        booking_id = min_ok["bookingId"]

        # 2. Lone UTF-16 surrogates (\uD800) must return 400 (never 500) on POST & PATCH
        for field_name, bad_val in (
            ("fullName", "\ud800"),
            ("district", "Ludhiana\ud800"),
            ("village", "\ud800"),
            ("targetCrop", "\ud800"),
            ("email", "\ud800@example.com"),
            ("state", "Punjab\ud800"),
            ("serviceType", "drone_spraying\ud800"),
            ("preferredDate", f"{self._future_date_str(5)}\ud800"),
            ("coordinates", "\ud800"),
            ("notes", "Test\ud800note"),
        ):
            payload = self._valid_booking_payload(**{field_name: bad_val})
            raw_bytes = json.dumps(payload, ensure_ascii=True).encode("utf-8")
            st_surr, _, raw_resp = self._request_raw(
                "POST",
                "/api/bookings",
                body=raw_bytes,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            self.assertEqual(st_surr, 400, f"Expected 400 for surrogate in {field_name}")
            err_body = json.loads(raw_resp.decode("utf-8"))
            self.assertIn(field_name, err_body["fields"])

        admin_token = self._login("admin.crm@ecowings.in", "Admin@123")
        for patch_field in ("crmNotes", "status"):
            patch_bytes = json.dumps({patch_field: "\ud800"}, ensure_ascii=True).encode("utf-8")
            st_patch_surr, _, raw_patch_resp = self._request_raw(
                "PATCH",
                f"/api/admin/bookings/{booking_id}",
                body=patch_bytes,
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "X-EcoWings-Token": admin_token,
                },
            )
            self.assertEqual(st_patch_surr, 400, f"Expected 400 for surrogate in PATCH {patch_field}")
            patch_err = json.loads(raw_patch_resp.decode("utf-8"))
            self.assertIn(patch_field, patch_err["fields"])

        # 3. Null bytes, ASCII control chars, and zero-width-only required fields return 400
        for bad_name in ("Harpreet\x00Singh", "Harpreet\x07\x1bSingh", "Harpreet\nSingh", "\u200b\u200b", " \u200b \ufeff "):
            st_bad, _, err_bad = self._request_json(
                "POST",
                "/api/bookings",
                self._valid_booking_payload(fullName=bad_name),
            )
            self.assertEqual(st_bad, 400, f"Expected 400 for fullName={bad_name!r}")
            self.assertIn("fullName", err_bad["fields"])

        for req_field in ("district", "village", "targetCrop"):
            st_zw, _, err_zw = self._request_json(
                "POST",
                "/api/bookings",
                self._valid_booking_payload(**{req_field: "\u200b\u200b"}),
            )
            self.assertEqual(st_zw, 400, f"Expected 400 for zero-width {req_field}")
            self.assertIn(req_field, err_zw["fields"])

        for opt_field in ("notes", "coordinates", "email"):
            bad_ctrl = "val\x00ue" if opt_field != "email" else "user\x00@example.com"
            st_opt, _, err_opt = self._request_json(
                "POST",
                "/api/bookings",
                self._valid_booking_payload(**{opt_field: bad_ctrl}),
            )
            self.assertEqual(st_opt, 400, f"Expected 400 for control char in {opt_field}")
            self.assertIn(opt_field, err_opt["fields"])

        st_patch_ctrl, _, err_patch_ctrl = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{booking_id}",
            {"crmNotes": "Follow-up\x00note"},
            token=admin_token,
        )
        self.assertEqual(st_patch_ctrl, 400)
        self.assertIn("crmNotes", err_patch_ctrl["fields"])

        # Legitimate multiline notes & Devanagari with ZWJ still succeed
        st_legit, _, legit_data = self._request_json(
            "POST",
            "/api/bookings",
            self._valid_booking_payload(
                fullName="अ\u200dब कुमार",
                notes="Line 1\nLine 2\tDetails",
            ),
        )
        self.assertEqual(st_legit, 201)
        st_patch_multiline, _, _ = self._request_json(
            "PATCH",
            f"/api/admin/bookings/{legit_data['bookingId']}",
            {"crmNotes": "Called farmer.\nConfirmed morning slot."},
            token=admin_token,
        )
        self.assertEqual(st_patch_multiline, 200)


if __name__ == "__main__":
    unittest.main()
