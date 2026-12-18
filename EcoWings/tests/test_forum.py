"""Milestone 3 tests: Pan-India & State-Wise Bilingual Community Forum."""

from __future__ import annotations

import concurrent.futures
import http.client
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from typing import Any

from app import create_server
from backend import config, db


class EcoWingsForumTests(unittest.TestCase):
    """Comprehensive unit and HTTP integration tests for the EcoWings M3 Forum."""

    def setUp(self) -> None:
        self._orig_env = {
            "ECOWINGS_DATA_DIR": os.environ.get("ECOWINGS_DATA_DIR"),
            "ECOWINGS_PORT": os.environ.get("ECOWINGS_PORT"),
            "ECOWINGS_AUTH_SECRET": os.environ.get("ECOWINGS_AUTH_SECRET"),
            "ECOWINGS_SENSOR_URL": os.environ.get("ECOWINGS_SENSOR_URL"),
        }
        self._temp_dir = tempfile.TemporaryDirectory(prefix="ecowings_m3_test_")
        self.temp_data_dir = Path(self._temp_dir.name) / "data"
        os.environ["ECOWINGS_DATA_DIR"] = str(self.temp_data_dir)
        os.environ["ECOWINGS_AUTH_SECRET"] = "test-secret-m3-forum"
        self._default_data_existed_before = (config.BASE_DIR / "data").exists()

        self.server = None
        self.server_thread = None
        self._start_server()

    def tearDown(self) -> None:
        self._stop_server()
        for key, prev in self._orig_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._temp_dir.cleanup()
        if not self._default_data_existed_before:
            self.assertFalse(
                (config.BASE_DIR / "data").exists(),
                "Tests must never create workspace ./data directory",
            )

    def _start_server(self) -> None:
        self.server = create_server(port=0)
        self.port = self.server.server_port
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()

    def _stop_server(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.server_thread is not None:
            self.server_thread.join(timeout=3)
            self.server_thread = None

    def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
        raw_bytes: bytes | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection(config.HOST, self.port, timeout=10)
        req_headers = dict(headers or {})
        payload_bytes: bytes | None = None
        if raw_bytes is not None:
            payload_bytes = raw_bytes
        elif body is not None:
            payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json; charset=utf-8")

        try:
            conn.request(method, path, body=payload_bytes, headers=req_headers)
            resp = conn.getresponse()
            data = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_headers, data
        finally:
            conn.close()

    def _request_json(
        self,
        method: str,
        path: str,
        body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        status, _resp_headers, data = self._request(method, path, body=body, headers=headers)
        return status, json.loads(data.decode("utf-8"))

    def _login(self, email: str, password: str) -> str:
        status, payload = self._request_json(
            "POST",
            "/api/auth/login",
            body={"email": email, "password": password},
        )
        self.assertEqual(status, 200)
        return str(payload["token"])

    def test_forum_html_pages_served_utf8(self) -> None:
        for route in ("/forum", "/forum.html"):
            status, headers, raw = self._request("GET", route)
            self.assertEqual(status, 200)
            self.assertIn("text/html; charset=utf-8", headers.get("content-type", "").lower())
            html = raw.decode("utf-8")
            self.assertIn("/css/styles.css", html)
            self.assertIn("/js/common.js", html)
            self.assertIn("/js/forum.js", html)
            self.assertIn('id="ew-navbar"', html)

    def test_37_channels_and_live_post_counts(self) -> None:
        status, data = self._request_json("GET", "/api/forum/channels")
        self.assertEqual(status, 200)
        channels = data["channels"]
        self.assertEqual(len(channels), 37)

        by_id = {ch["id"]: ch for ch in channels}
        self.assertEqual(len(by_id), 37)
        self.assertEqual(sum(1 for ch in channels if ch["type"] == "national"), 1)
        self.assertEqual(sum(1 for ch in channels if ch["type"] == "state"), 28)
        self.assertEqual(sum(1 for ch in channels if ch["type"] == "ut"), 8)

        # Pre-seeded post counts
        self.assertEqual(by_id["pan-india"]["postCount"], 1)
        self.assertEqual(by_id["uttar-pradesh"]["postCount"], 1)
        self.assertEqual(by_id["punjab"]["postCount"], 1)
        self.assertEqual(by_id["maharashtra"]["postCount"], 1)
        self.assertEqual(by_id["gujarat"]["postCount"], 1)
        self.assertEqual(by_id["tamil-nadu"]["postCount"], 1)
        self.assertEqual(by_id["bihar"]["postCount"], 0)
        self.assertEqual(by_id["delhi"]["postCount"], 0)

        # Create a post in Bihar and verify only Bihar's postCount increments
        c_status, c_data = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "bihar",
                "title": "Maize irrigation scheduling in Begusarai",
                "body": "Looking for moisture sensor thresholds for winter maize.",
                "language": "en",
                "cropTag": "Maize",
            },
        )
        self.assertEqual(c_status, 201)
        self.assertEqual(c_data["post"]["channelId"], "bihar")

        status2, data2 = self._request_json("GET", "/api/forum/channels")
        self.assertEqual(status2, 200)
        by_id2 = {ch["id"]: ch for ch in data2["channels"]}
        self.assertEqual(by_id2["bihar"]["postCount"], 1)
        self.assertEqual(by_id2["pan-india"]["postCount"], 1)
        self.assertEqual(by_id2["delhi"]["postCount"], 0)

    def test_preseeded_bilingual_threads_and_reply_order(self) -> None:
        # Pan-India English seed thread
        st1, d1 = self._request_json("GET", "/api/forum/posts?channel=pan-india")
        self.assertEqual(st1, 200)
        self.assertEqual(d1["channel"], "pan-india")
        self.assertEqual(len(d1["posts"]), 1)
        seed_en = d1["posts"][0]
        self.assertEqual(seed_en["id"], "EW-FP-SEED-001")
        self.assertEqual(seed_en["language"], "en")
        self.assertEqual(seed_en["cropTag"], "Wheat")
        self.assertEqual(seed_en["authorRole"], "expert")
        self.assertEqual(len(seed_en["replies"]), 1)
        self.assertEqual(seed_en["replies"][0]["id"], "EW-FR-SEED-001")

        # Uttar Pradesh Hindi Devanagari seed thread
        st2, d2 = self._request_json("GET", "/api/forum/posts?channel=uttar-pradesh")
        self.assertEqual(st2, 200)
        self.assertEqual(len(d2["posts"]), 1)
        seed_hi = d2["posts"][0]
        self.assertEqual(seed_hi["id"], "EW-FP-SEED-002")
        self.assertEqual(seed_hi["language"], "hi")
        self.assertIn("नैनो यूरिया", seed_hi["title"])
        self.assertEqual(len(seed_hi["replies"]), 1)
        self.assertIn("मृदा स्वास्थ्य कार्ड", seed_hi["replies"][0]["body"])

        # Add two replies and verify chronological ordering (createdAt ASC, id ASC)
        r1_st, r1_data = self._request_json(
            "POST",
            "/api/forum/posts/EW-FP-SEED-001/replies",
            body={"body": "First follow-up reply", "language": "en"},
        )
        self.assertEqual(r1_st, 201)
        r2_st, r2_data = self._request_json(
            "POST",
            "/api/forum/posts/EW-FP-SEED-001/replies",
            body={"body": "Second follow-up reply", "language": "en"},
        )
        self.assertEqual(r2_st, 201)

        s_st, s_data = self._request_json("GET", "/api/forum/posts/EW-FP-SEED-001")
        self.assertEqual(s_st, 200)
        replies = s_data["post"]["replies"]
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[0]["id"], "EW-FR-SEED-001")
        reply_ids = [r["id"] for r in replies[1:]]
        self.assertIn(r1_data["reply"]["id"], reply_ids)
        self.assertIn(r2_data["reply"]["id"], reply_ids)
        created_times = [r["createdAt"] for r in replies]
        self.assertEqual(created_times, sorted(created_times))

    def test_hindi_devanagari_bilingual_roundtrip_and_json_mirror_utf8(self) -> None:
        hi_title = "गेहूँ में सिंचाई और ड्रोन छिड़काव का अनुभव"
        hi_body = "पहली सिंचाई के बाद 2% एनपीके और नैनो यूरिया का ड्रोन छिड़काव करने से पत्तियाँ हरी रहीं।"
        hi_reply = "यूरिया की सही मात्रा जानने के लिए मिट्टी की जांच अवश्य कराएं।"

        p_st, p_data = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "madhya-pradesh",
                "title": hi_title,
                "body": hi_body,
                "language": "hi",
                "cropTag": "गेहूँ (Wheat)",
                "authorName": "सुनील वर्मा",
                "authorRole": "farmer",
            },
        )
        self.assertEqual(p_st, 201)
        post = p_data["post"]
        self.assertEqual(post["title"], hi_title)
        self.assertEqual(post["body"], hi_body)
        self.assertEqual(post["authorName"], "सुनील वर्मा")

        r_st, r_data = self._request_json(
            "POST",
            f"/api/forum/posts/{post['id']}/replies",
            body={
                "body": hi_reply,
                "language": "bilingual",
                "authorName": "डॉ. शर्मा",
                "authorRole": "expert",
            },
        )
        self.assertEqual(r_st, 201)
        self.assertEqual(r_data["reply"]["body"], hi_reply)
        self.assertEqual(r_data["reply"]["language"], "bilingual")

        # Verify GET returns uncorrupted Devanagari
        g_st, g_data = self._request_json("GET", "/api/forum/posts?channel=madhya-pradesh")
        self.assertEqual(g_st, 200)
        self.assertEqual(len(g_data["posts"]), 1)
        fetched = g_data["posts"][0]
        self.assertEqual(fetched["title"], hi_title)
        self.assertEqual(fetched["body"], hi_body)
        self.assertEqual(fetched["replies"][0]["body"], hi_reply)

        # Verify forum.json mirror contains raw unescaped UTF-8 Devanagari
        forum_json_path = self.temp_data_dir / "forum.json"
        raw_text = forum_json_path.read_text(encoding="utf-8")
        self.assertIn(hi_title, raw_text)
        self.assertIn(hi_reply, raw_text)
        self.assertNotIn("\\u0917", raw_text)

    def test_search_role_language_filters_and_wildcard_safety(self) -> None:
        # Hindi substring search in uttar-pradesh
        q_hi = urllib.parse.quote("नैनो यूरिया")
        st1, d1 = self._request_json("GET", f"/api/forum/posts?channel=uttar-pradesh&q={q_hi}")
        self.assertEqual(st1, 200)
        self.assertEqual(len(d1["posts"]), 1)
        self.assertEqual(d1["posts"][0]["id"], "EW-FP-SEED-002")

        # Search across all channels for Devanagari term "ड्रोन" (matches UP & Maharashtra seeds)
        q_drone = urllib.parse.quote("ड्रोन")
        st2, d2 = self._request_json("GET", f"/api/forum/posts?channel=all&q={q_drone}")
        self.assertEqual(st2, 200)
        matched_ids = {p["id"] for p in d2["posts"]}
        self.assertIn("EW-FP-SEED-002", matched_ids)
        self.assertIn("EW-FP-SEED-004", matched_ids)

        # Search matching reply body (Barabanki FPO is only in EW-FR-SEED-001 reply)
        st3, d3 = self._request_json("GET", "/api/forum/posts?channel=all&q=barabanki%20fpo")
        self.assertEqual(st3, 200)
        self.assertEqual([p["id"] for p in d3["posts"]], ["EW-FP-SEED-001"])

        # SQL wildcard characters % and _ must NOT match unrelated threads
        st_pct, d_pct = self._request_json("GET", "/api/forum/posts?channel=all&q=%25")
        self.assertEqual(st_pct, 200)
        # Only matches posts that literally contain '%', which none of the seed titles/bodies except '%' if present
        # Verify it does not match everything (there are 6 seed posts, none contain literal '%' or wait:
        # SEED-001 has '28%', SEED-002/004? Let's verify '_' matches none)
        st_under, d_under = self._request_json("GET", "/api/forum/posts?channel=all&q=_")
        self.assertEqual(st_under, 200)
        self.assertEqual(len(d_under["posts"]), 0)
        self.assertLess(len(d_pct["posts"]), 6)

        # Role filter across all channels
        st_exp, d_exp = self._request_json("GET", "/api/forum/posts?channel=all&role=expert")
        self.assertEqual(st_exp, 200)
        self.assertTrue(len(d_exp["posts"]) >= 2)
        self.assertTrue(all(p["authorRole"] == "expert" for p in d_exp["posts"]))

        # Language filter across all channels
        st_hi, d_hi = self._request_json("GET", "/api/forum/posts?channel=all&language=hi")
        self.assertEqual(st_hi, 200)
        self.assertTrue(len(d_hi["posts"]) >= 2)
        self.assertTrue(all(p["language"] == "hi" for p in d_hi["posts"]))

        # Invalid filters -> 400
        self.assertEqual(self._request_json("GET", "/api/forum/posts?channel=atlantis")[0], 400)
        self.assertEqual(self._request_json("GET", "/api/forum/posts?role=superuser")[0], 400)
        self.assertEqual(self._request_json("GET", "/api/forum/posts?language=klingon")[0], 400)

    def test_auth_vs_guest_identity_and_anti_spoofing(self) -> None:
        farmer_token = self._login("ramesh.farmer@ecowings.in", "Farmer@123")
        expert_token = self._login("dr.patel@ecowings.in", "Expert@123")

        # Logged-in farmer tries to spoof admin name & role -> forced to farmer's identity
        p_st, p_data = self._request_json(
            "POST",
            "/api/forum/posts",
            headers={"X-EcoWings-Token": farmer_token},
            body={
                "channelId": "uttar-pradesh",
                "title": "Farmer authentic identity check",
                "body": "Testing that logged-in farmer cannot spoof admin role.",
                "language": "en",
                "authorName": "Fake Admin",
                "authorRole": "admin",
            },
        )
        self.assertEqual(p_st, 201)
        self.assertEqual(p_data["post"]["authorName"], "Ramesh Kumar")
        self.assertEqual(p_data["post"]["authorRole"], "farmer")

        # Logged-in expert replies and gets verified expert role
        r_st, r_data = self._request_json(
            "POST",
            f"/api/forum/posts/{p_data['post']['id']}/replies",
            headers={"X-EcoWings-Token": expert_token},
            body={
                "body": "Verified expert reply with session identity.",
                "language": "en",
                "authorName": "Spoofed Name",
                "authorRole": "farmer",
            },
        )
        self.assertEqual(r_st, 201)
        self.assertEqual(r_data["reply"]["authorName"], "Dr. Anand Patel")
        self.assertEqual(r_data["reply"]["authorRole"], "expert")

        # Guest with default name & valid stakeholder role
        g_st, g_data = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "delhi",
                "title": "FPO Agri-Stakeholder Logistics Question",
                "body": "How do farmer collectives schedule multi-acre drone spraying?",
                "language": "en",
                "authorRole": "stakeholder",
            },
        )
        self.assertEqual(g_st, 201)
        self.assertEqual(g_data["post"]["authorName"], "Guest Farmer")
        self.assertEqual(g_data["post"]["authorRole"], "stakeholder")

        # Guest with invalid role -> 400
        bad_st, _ = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "delhi",
                "title": "Invalid role test",
                "body": "Should fail validation",
                "authorRole": "moderator",
            },
        )
        self.assertEqual(bad_st, 400)

        # Unauthenticated guest claiming authorRole="admin" -> 400 on both posts and replies
        guest_admin_post_st, guest_admin_post_data = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "pan-india",
                "title": "Unauthorized admin spoof post",
                "body": "Guests must not impersonate EcoWings admin.",
                "authorName": "Fake Admin",
                "authorRole": "admin",
            },
        )
        self.assertEqual(guest_admin_post_st, 400)
        self.assertIn("admin", guest_admin_post_data["error"].lower())

        guest_admin_reply_st, guest_admin_reply_data = self._request_json(
            "POST",
            "/api/forum/posts/EW-FP-SEED-001/replies",
            body={
                "body": "Fake admin reply attempt",
                "authorName": "Fake Admin",
                "authorRole": "admin",
            },
        )
        self.assertEqual(guest_admin_reply_st, 400)
        self.assertIn("admin", guest_admin_reply_data["error"].lower())

        # Authenticated admin user CAN post and reply with admin role, and ?role=admin filter works
        admin_token = self._login("admin.crm@ecowings.in", "Admin@123")
        adm_post_st, adm_post_data = self._request_json(
            "POST",
            "/api/forum/posts",
            headers={"X-EcoWings-Token": admin_token},
            body={
                "channelId": "pan-india",
                "title": "Official Drone Calibration Advisory",
                "body": "Scheduled maintenance advisory for Kharif drone spraying slots.",
                "language": "en",
                "authorRole": "admin",
            },
        )
        self.assertEqual(adm_post_st, 201)
        self.assertEqual(adm_post_data["post"]["authorRole"], "admin")
        self.assertEqual(adm_post_data["post"]["authorName"], "Priya Sharma (EcoWings CRM)")

        adm_filter_st, adm_filter_data = self._request_json(
            "GET",
            "/api/forum/posts?channel=all&role=admin",
        )
        self.assertEqual(adm_filter_st, 200)
        adm_ids = {p["id"] for p in adm_filter_data["posts"]}
        self.assertIn(adm_post_data["post"]["id"], adm_ids)
        self.assertTrue(all(p["authorRole"] == "admin" for p in adm_filter_data["posts"]))

    def test_validation_and_error_codes(self) -> None:
        invalid_post_payloads = [
            {"channelId": "unknown-state", "title": "Valid", "body": "Valid"},
            {"channelId": 123, "title": "Valid", "body": "Valid"},
            {"channelId": "pan-india", "title": "   ", "body": "Valid"},
            {"channelId": "pan-india", "title": ["list"], "body": "Valid"},
            {"channelId": "pan-india", "title": "Valid", "body": "\n\t  "},
            {"channelId": "pan-india", "title": "Valid", "body": {"dict": 1}},
            {"channelId": "pan-india", "title": "x" * 201, "body": "Valid"},
            {"channelId": "pan-india", "title": "Valid", "body": "y" * 5001},
            {"channelId": "pan-india", "title": "Valid", "body": "Valid", "language": "es"},
            {"channelId": "pan-india", "title": "Valid", "body": "Valid", "language": 42},
            {"channelId": "pan-india", "title": "Valid", "body": "Valid", "cropTag": 123},
            {"channelId": "pan-india", "title": "Valid", "body": "Valid", "authorName": ["x"]},
        ]
        for payload in invalid_post_payloads:
            st, _ = self._request_json("POST", "/api/forum/posts", body=payload)
            self.assertEqual(st, 400, f"Expected 400 for payload {payload}")

        # Malformed JSON & non-object JSON -> 400
        st_bad_json, _, _ = self._request(
            "POST",
            "/api/forum/posts",
            headers={"Content-Type": "application/json"},
            raw_bytes=b"{not-valid-json",
        )
        self.assertEqual(st_bad_json, 400)

        st_array, _, _ = self._request(
            "POST",
            "/api/forum/posts",
            headers={"Content-Type": "application/json"},
            raw_bytes=b"[]",
        )
        self.assertEqual(st_array, 400)

        # Reply validation & 404 checks
        self.assertEqual(
            self._request_json(
                "POST",
                "/api/forum/posts/EW-FP-NONEXISTENT/replies",
                body={"body": "Hello"},
            )[0],
            404,
        )
        self.assertEqual(
            self._request_json(
                "POST",
                "/api/forum/posts/EW-FP-SEED-001/replies",
                body={"body": "   "},
            )[0],
            400,
        )
        self.assertEqual(
            self._request_json(
                "POST",
                "/api/forum/posts/EW-FP-SEED-001/replies",
                body={"body": "Valid", "language": "de"},
            )[0],
            400,
        )
        self.assertEqual(self._request_json("GET", "/api/forum/posts/EW-FP-NONEXISTENT")[0], 404)
        self.assertEqual(self._request_json("GET", "/api/forum/unknown")[0], 404)
        self.assertEqual(self._request_json("POST", "/api/forum/unknown", body={})[0], 404)

    def test_lone_utf16_surrogates_rejected_with_400(self) -> None:
        post_surrogate_payloads = [
            b'{"channelId": "pan-india", "title": "Bad \\uD800 title", "body": "Valid body"}',
            b'{"channelId": "pan-india", "title": "Bad \\uDFFF title", "body": "Valid body"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Bad \\uD800 body"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Bad \\uDFFF body"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Valid body", "cropTag": "Rice\\uD800"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Valid body", "authorName": "User\\uDFFF"}',
            b'{"channelId": "pan-india\\uD800", "title": "Valid title", "body": "Valid body"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Valid body", "language": "en\\uD800"}',
            b'{"channelId": "pan-india", "title": "Valid title", "body": "Valid body", "authorRole": "farmer\\uDFFF"}',
        ]
        for raw_payload in post_surrogate_payloads:
            st, _headers, resp_bytes = self._request(
                "POST",
                "/api/forum/posts",
                headers={"Content-Type": "application/json; charset=utf-8"},
                raw_bytes=raw_payload,
            )
            self.assertEqual(st, 400, f"Expected 400 for {raw_payload!r}, got {st}: {resp_bytes!r}")

        reply_surrogate_payloads = [
            b'{"body": "Bad \\uD800 reply"}',
            b'{"body": "Bad \\uDFFF reply"}',
            b'{"body": "Valid reply", "authorName": "Guest\\uD800"}',
            b'{"body": "Valid reply", "language": "hi\\uDFFF"}',
            b'{"body": "Valid reply", "authorRole": "farmer\\uD800"}',
        ]
        for raw_payload in reply_surrogate_payloads:
            st, _headers, resp_bytes = self._request(
                "POST",
                "/api/forum/posts/EW-FP-SEED-001/replies",
                headers={"Content-Type": "application/json; charset=utf-8"},
                raw_bytes=raw_payload,
            )
            self.assertEqual(st, 400, f"Expected 400 for reply {raw_payload!r}, got {st}: {resp_bytes!r}")

        # Valid UTF-16 surrogate pair in JSON (🌾 = U+1F33E = \uD83C\uDF3E) must succeed cleanly
        ok_st, _headers, ok_bytes = self._request(
            "POST",
            "/api/forum/posts",
            headers={"Content-Type": "application/json; charset=utf-8"},
            raw_bytes=b'{"channelId": "pan-india", "title": "Valid emoji \\uD83C\\uDF3E", "body": "Healthy paddy crop"}',
        )
        self.assertEqual(ok_st, 201, f"Expected 201 for valid emoji surrogate pair, got {ok_st}: {ok_bytes!r}")

    def test_persistence_across_restart_and_db_isolation(self) -> None:
        hi_title = "सरसों में सल्फर और बोरॉन का उपयोग"
        hi_body = "राजस्थान के भरतपुर क्षेत्र में सिंचित सरसों के लिए सलाह दें।"
        hi_reply = "बुवाई के समय 20 किग्रा/एकड़ सल्फर डालना लाभकारी है।"

        p_st, p_data = self._request_json(
            "POST",
            "/api/forum/posts",
            body={
                "channelId": "rajasthan",
                "title": hi_title,
                "body": hi_body,
                "language": "hi",
                "cropTag": "Mustard",
            },
        )
        self.assertEqual(p_st, 201)
        post_id = p_data["post"]["id"]

        r_st, _ = self._request_json(
            "POST",
            f"/api/forum/posts/{post_id}/replies",
            body={"body": hi_reply, "language": "hi"},
        )
        self.assertEqual(r_st, 201)

        # Restart server pointing to same ECOWINGS_DATA_DIR
        self._stop_server()
        self._start_server()

        g_st, g_data = self._request_json("GET", "/api/forum/posts?channel=rajasthan")
        self.assertEqual(g_st, 200)
        self.assertEqual(len(g_data["posts"]), 1)
        self.assertEqual(g_data["posts"][0]["title"], hi_title)
        self.assertEqual(g_data["posts"][0]["replies"][0]["body"], hi_reply)

        # Seed posts were not duplicated (6 seed + 1 created = 7 total)
        all_st, all_data = self._request_json("GET", "/api/forum/posts?channel=all")
        self.assertEqual(all_st, 200)
        self.assertEqual(len(all_data["posts"]), 7)

        # Separate DBs remain clean & isolated
        bookings_json = json.loads((self.temp_data_dir / "bookings.json").read_text(encoding="utf-8"))
        soil_json = json.loads((self.temp_data_dir / "soil_analytics.json").read_text(encoding="utf-8"))
        self.assertEqual(bookings_json["count"], 0)
        self.assertEqual(bookings_json["bookings"], [])
        self.assertEqual(soil_json["count"], 0)
        self.assertEqual(soil_json["records"], [])

    def test_concurrent_post_and_reply_burst_safety(self) -> None:
        def create_post(idx: int) -> tuple[int, str]:
            st, data = self._request_json(
                "POST",
                "/api/forum/posts",
                body={
                    "channelId": "karnataka",
                    "title": f"Concurrent post #{idx} — धान और ड्रोन",
                    "body": f"Thread body {idx} checking SQLite RLock & JSON mirror sync.",
                    "language": "bilingual",
                    "cropTag": "Rice",
                },
            )
            return st, data["post"]["id"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            post_results = list(pool.map(create_post, range(12)))

        self.assertTrue(all(st == 201 for st, _ in post_results))
        created_ids = [pid for _, pid in post_results]

        def create_reply(pid: str) -> int:
            st, _ = self._request_json(
                "POST",
                f"/api/forum/posts/{pid}/replies",
                body={"body": f"Concurrent reply for {pid}", "language": "en"},
            )
            return st

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            reply_statuses = list(pool.map(create_reply, created_ids))

        self.assertTrue(all(st == 201 for st in reply_statuses))

        g_st, g_data = self._request_json("GET", "/api/forum/posts?channel=karnataka")
        self.assertEqual(g_st, 200)
        self.assertEqual(len(g_data["posts"]), 12)
        self.assertTrue(all(len(p["replies"]) == 1 for p in g_data["posts"]))

        forum_json = json.loads((self.temp_data_dir / "forum.json").read_text(encoding="utf-8"))
        self.assertEqual(forum_json["postCount"], 6 + 12)
        self.assertEqual(forum_json["replyCount"], 6 + 12)


if __name__ == "__main__":
    unittest.main()
